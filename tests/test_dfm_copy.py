import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmCopyTests(unittest.TestCase):
    def checked(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree.statements

    def test_scoped_modes_and_offsets(self):
        for mode, children in (("region", ("unmerged", "snap by 0.5", "step (grid * 2)")),
                               ("region", ("tolerance 0.1",)), ("edge", ()), ("unmerged", ()),
                               ("centerline", ("cluster",)), ("tie", ("center", "cluster")),
                               ("cluster", ("layerid",)), ("outer", ()),
                               ("select", ("polygons", "multigons")), ("select", ("paths",))):
            for sep in (" ", "\n"):
                with self.subTest(mode=mode, sep=sep, children=children):
                    mode_text = sep.join((mode, *children))
                    whole = "dfm" + sep + "copy" + sep + "(A OR B)" + sep + mode_text
                    x, after = self.checked("X = " + whole + "\nAFTER = A")
                    op = x.expression
                    self.assertEqual((op.op, op.source_text, op.operands[0].op, after.name),
                                     ("DFM COPY", whole, "OR", "AFTER"))
                    f, = op.modifiers
                    self.assertEqual((f.kind, f.source_text), (mode.upper(), mode_text))
                    self.assertEqual([c.source_text for c in f.arguments], list(children))
                    self.assertTrue(all(isinstance(c, ast.GeometryOption) for c in f.arguments))

    def test_cell_list_is_literal_and_qualifiers_are_scalars(self):
        src = ("LAYER A 1\nVARIABLE grid 2\nX = DFM COPY A REGION SNAP\nBY grid STEP (grid * 2)\n"
               "cell\nlist MiX::Cells premerge uid\nY = DFM COPY A CELL LIST \"Case / Cells\"")
        x, y = self.checked(src)[-2:]
        mode, cells, pre, uid = x.expression.modifiers
        snap, step = mode.arguments
        self.assertEqual((snap.kind, snap.arguments[0].name, step.kind, step.arguments[0].op),
                         ("SNAP BY", "GRID", "STEP", "*"))
        self.assertEqual((cells.kind, cells.arguments[0].value, pre.kind, uid.kind),
                         ("CELL LIST", "MiX::Cells", "PREMERGE", "UID"))
        self.assertEqual(y.expression.modifiers[0].arguments[0].value, "Case / Cells")
        self.assertEqual([d.code for d in validate_svrf(src, strict=True, follow_includes=False).errors],
                         ["semantic.dfm_copy.layer_kind"])  # PREMERGE cannot consume this original layer.
        bad = src.replace("premerge ", "").replace("BY grid", "BY Missing")
        self.assertEqual([d.code for d in validate_svrf(bad, strict=True).errors],
                         ["semantic.reference.scalar_undefined"])

    def test_boundaries_vs_qualified_fields_and_independent_operations(self):
        rule, = self.checked("R {\nX = DFM COPY A\nregion::input\nTIE CENTER CLUSTER\n"
                             "SNAP A 2\nA AND B\nSELECT = A\n}")
        x, snap, boolean, after = rule.body
        self.assertEqual(([n.name for n in x.expression.operands], snap.op, boolean.op, after.name),
                         (["A", "REGION::INPUT"], "SNAP", "AND", "SELECT"))
        for sep in (" ", "\n"):
            src = "X = DFM COPY A REGION SNAP BY 0.5" + sep + "SNAP = A\nSELECT:R { COPY A }"
            x, after, rule = self.checked(src)
            self.assertEqual((x.expression.modifiers[0].arguments[0].source_text, after.name, rule.name),
                             ("SNAP BY 0.5", "SNAP", "SELECT:R"))
        containing, = self.checked("X = (DFM COPY (A OR B) REGION SNAP BY k) AND C")
        self.assertEqual((containing.expression.left.op, containing.expression.op), ("DFM COPY", "AND"))

    def test_documented_static_restrictions(self):
        prefix = "LAYER A 1\nLAYER B 2\nX = DFM COPY "
        cases = (("A B OUTER", "layers", "OUTER"), ("A B SELECT PATHS", "layers", "SELECT PATHS"),
                 ("A SELECT", "select", "SELECT"), ("A REGION EDGE", "mode", "EDGE"),
                 ("A REGION STEP 1 TOLERANCE 2", "approximation", "TOLERANCE 2"),
                 ("A REGION TOLERANCE 0", "value", "0"), ("A REGION STEP (1 - 2)", "value", "(1 - 2)"),
                 ("A CLUSTER LAYERID LAYERID", "duplicate", "LAYERID"), ("A UID UID", "duplicate", "UID"),
                 ("A OUTER CELL LIST \"Grp\"", "option", 'CELL LIST "Grp"'),
                 ("A SELECT POLYGONS UID", "option", "UID"), ("A PREMERGE OUTER", "option", "PREMERGE"))
        for rhs, code, fragment in cases:
            with self.subTest(rhs=rhs):
                src = prefix + rhs
                self.checked(src)
                error, = validate_svrf(src, strict=True, follow_includes=False).errors
                self.assertEqual((error.code, src[error.start_offset:error.end_offset]),
                                 ("semantic.dfm_copy." + code, fragment))

    def test_incomplete_fields_recover_at_next_definition(self):
        for rhs in ("", "A REGION SNAP BY", "A REGION STEP", 'A REGION TOLERANCE "x"',
                    "A CELL LIST", "A TIE LAYERID", "A STEP 1", "A SNAP BY 1"):
            with self.subTest(rhs=rhs):
                src = "X = DFM COPY " + rhs + "\nAFTER = A"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertTrue(errors)
                self.assertEqual(tree.statements[-1].name, "AFTER")


class DfmCopyKinds(CrossParserChecks):
    base = "LAYER Wire 1\nPolyA=SIZE Wire BY 1\nEdgeA=DFM DIRECTION Wire UP\nErrA=DRAWN ACUTE\n"
    kind = "semantic.dfm_copy.layer_kind"

    def test_conversion_inputs(self):
        for name in ("Wire", "PolyA", "EdgeA", "ErrA"):
            for mode in ("EDGE", "CENTERLINE", "CENTERLINE CLUSTER", "TIE CENTER", "TIE CENTER CLUSTER",
                         "CLUSTER LAYERID", "OUTER", "SELECT POLYGONS", "UNMERGED", "PREMERGE"):
                head = mode.split()[0]
                allowed = {"EdgeA"} if head == "CLUSTER" else {"Wire", "PolyA"} if head in {
                    "OUTER", "SELECT", "UNMERGED"} else {"ErrA"}
                with self.subTest(name=name, mode=mode):
                    src = self.base + "Out=DFM COPY " + name + " " + mode
                    self.check(src, None if name in allowed else self.kind, name)

    def test_result_types_and_consumers(self):
        for arg, mode, kind in (("Wire", "", "polygon"), ("Wire PolyA", "", "polygon"),
                ("EdgeA", "", "edge"), ("EdgeA EdgeA", "CLUSTER LAYERID", "error"),
                ("ErrA", "", "error"), ("ErrA ErrA", "EDGE", "edge"), ("ErrA", "CENTERLINE", "edge"),
                ("ErrA", "CENTERLINE CLUSTER", "error"), ("ErrA", "TIE CENTER", "edge"),
                ("ErrA", "TIE CENTER CLUSTER", "error"), ("ErrA", "REGION UNMERGED", "polygon")):
            expr = ("DFM COPY " + arg + " " + mode).rstrip()
            for site in ("Alias", "(" + expr + ")"):
                src = self.base + "Converted=" + expr + "\nAlias=Converted\n"
                with self.subTest(expr=expr, site=site):
                    use = src + "Result=SIZE " + site + " BY 1"
                    self.check(use, None if kind == "polygon" else "semantic.size.layer_kind", site)
                    use = src + "Result=COPY " + site
                    self.check(use, "semantic.copy.layer_kind" if kind == "error" else None, site)

    def test_mixed_inputs_numbers_and_scopes(self):
        for tail, site in (("Wire PolyA EdgeA", "EdgeA"), ("ErrA Wire REGION", "Wire"),
                           ("ErrA EdgeA EDGE", "EdgeA"), ("EdgeA REGION", "EdgeA"),
                           (".5 EDGE", ".5"), ("1048576", "1048576"), ("BadNum EDGE", "BadNum")):
            src = self.base + "VARIABLE BadNum .5\nRejected=DFM COPY " + tail + "\nAgain=COPY Rejected"
            self.check(src, self.kind, site)
        self.check(self.base + 'Alias="ErrA"\nEdges=DFM COPY Alias EDGE\nClusters=DFM COPY Edges CLUSTER')
        self.check(self.base + "DMACRO Local Wire { E=DFM COPY Wire EDGE }")
        choices = self.base + "#IFDEF M\nA=ErrA\n#ELSE\nA=EdgeA\n#ENDIF\n"
        self.check(choices + "Uncertain=DFM COPY A EDGE\nRetained=COPY Uncertain")
        self.check(choices + "#IFDEF M\nLocal=A\nC=DFM COPY Local CLUSTER\n#ENDIF", self.kind, "Local")
        self.check(choices + "#IFNDEF M\nLocal=A\nC=DFM COPY Local CLUSTER\n#ENDIF")

    def test_dimensional_sources(self):
        for head in ("INTERNAL", "EXTERNAL", "ENCLOSURE"):
            for source, suffix, accept, reject in (("Wire PolyA", "", "EDGE", "CLUSTER"),
                    ("[Wire] PolyA", "", "CLUSTER", "EDGE"), ("Wire (PolyA)", "", "CLUSTER", "EDGE"),
                    ("Wire PolyA", " OPPOSITE REGION", "SELECT POLYGONS", "EDGE")):
                pre = self.base + "Measured=" + head + " " + source + " < 2" + suffix + "\nC=DFM COPY Measured "
                self.check(pre + accept)
                self.check(pre + reject, self.kind, "Measured")

    def test_implicit_layers_are_not_negative_edge_outputs(self):
        for head in ("INT", "EXT", "ENC"):
            for expr in ("(ANGLE Wire == 45)", "(COPY Wire)", "(Wire OR PolyA)"):
                for inputs in (expr + " PolyA", "PolyA " + expr):
                    src = self.base + "Measured=" + head + " " + inputs + " < 2\n"
                    tree, _ = self.trees(src)
                    op = tree.statements[-1].expression
                    inner = op.operands[0 if inputs.startswith("(") else 1]
                    self.assertNotIsInstance(inner, ast.EdgeDirectedLayer)
                    self.assertEqual(inner.source_text, expr)
                    self.check(src + "Edges=DFM COPY Measured TIE")
                    self.check(src + "Clusters=DFM COPY Measured CLUSTER", self.kind, "Measured")
        for inputs, site in (("[Wire OR PolyA] PolyA", "[Wire OR PolyA]"),
                             ("[Wire] (COPY PolyA)", "(COPY PolyA)"), ("(COPY Wire) (PolyA)", "(COPY Wire)")):
            src = self.base + "Measured=ENC " + inputs + " < 2\nC=DFM COPY Measured EDGE"
            self.trees(src)
            self.check(src, "semantic.dimensional.implicit_edge_input", site)
