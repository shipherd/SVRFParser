"""EXTENTS field ownership: assertions come from the input, not another parser."""
import unittest
from itertools import permutations, product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class Extents(unittest.TestCase):
    def tree(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def test_elements_in_any_order(self):
        for field, kind, value in (("", None, None), ("SQUARES", "SQUARES", None),
                                   ("CENTERS", "CENTERS", None), ("CENTERS Gap", "CENTERS", "Gap"),
                                   ("CENTERS (Step+1)", "CENTERS", "(Step+1)"),
                                   ("INSIDE OF LAYER Mask", "INSIDE OF LAYER", "Mask")):
            for row in permutations(("EXTENTS", "Wire", field) if field else ("EXTENTS", "Wire")):
                for sep in (" ", "\n"):
                    rhs = sep.join(row)
                    with self.subTest(rhs=rhs):
                        out, tail = self.tree("X="+rhs+"\nKeep=Wire").statements
                        n = out.expression
                        self.assertEqual((n.op, n.source_text, tail.name, n.constraints), ("EXTENTS", rhs, "KEEP", []))
                        layer, = n.operands
                        self.assertEqual((type(layer), layer.source_text), (ast.LayerRef, "Wire"))
                        self.assertEqual([(f.kind, f.source_text, [a.source_text for a in f.arguments]) for f in n.modifiers],
                                         [(kind, field, [value] if value else [])] if kind else [])

    def test_complete_rows_keep_their_own_elements(self):
        plans = [p for f in ("", "SQUARES", "CENTERS", "CENTERS Step", "INSIDE OF LAYER Mask")
                 for p in permutations(("EXTENTS", "Wire", f) if f else ("EXTENTS", "Wire"))]
        own = {" ".join(p): self.tree("R { "+" ".join(p)+" }").statements[0].body[0].to_dict(False) for p in plans}
        for a in own:
            src = "\n".join("R"+str(i)+" { "+a+"\n"+b+" }" for i, b in enumerate(own))
            for r, b in zip(self.tree(src).statements, own, strict=True):
                self.assertEqual([n.to_dict(False) for n in r.body], [own[a], own[b]])
                self.assertEqual([n.source_text for n in r.body], [a, b])

    def test_wrap_between_individual_words(self):
        for field in ((), ("SQUARES",), ("CENTERS",), ("CENTERS", "Gap"), ("CENTERS", "(Gap+1)"),
                      ("INSIDE", "OF", "LAYER", "Mask")):
            elements = [("EXTENTS",), ("Wire",), *([field] if field else [])]
            for order in permutations(elements):
                words = sum(order, ())
                for spaces in product((" ", "\n"), repeat=len(words)-1):
                    rhs = "".join(w+s for w, s in zip(words, (*spaces, "")))
                    rows = self.tree("X="+rhs+"\nKeep=Wire").statements
                    with self.subTest(rhs=rhs):
                        self.assertEqual(rows[-1].name, "KEEP")
                        # A finished alias and a second independently complete
                        # physical row have priority over a cross-line postfix.
                        if (len(field)==2 and field[0]=="CENTERS" and rhs.startswith("Wire\n")
                                and rhs.count("\n")==1):
                            alias, op, _ = rows
                            self.assertEqual((alias.expression.name, op.op, op.operands[0].source_text,
                                              op.modifiers[0].arguments), ("WIRE","EXTENTS",field[1],[]))
                            continue
                        a, _ = rows
                        op = a.expression
                        self.assertEqual((op.op, op.source_text, [x.source_text for x in op.operands]),
                                         ("EXTENTS", rhs, ["Wire"]))
                        if field:
                            f, = op.modifiers
                            start, end = rhs.index(field[0]), rhs.index(field[-1])+len(field[-1])
                            self.assertEqual((f.kind, f.source_text, [x.source_text for x in f.arguments]),
                                             ("INSIDE OF LAYER" if field[0]=="INSIDE" else field[0],
                                              rhs[start:end], [field[-1]] if len(field)>1 else []))
                        else:
                            self.assertEqual(op.modifiers, [])

    def test_grouped_inputs_quoted_names_and_independent_keywords(self):
        for rhs, expected in (("EXTENTS (Wire OR Other) INSIDE\nOF\nLAYER (Mask OR Extra)", "(Mask OR Extra)"),
                              ('EXTENTS "SQUARES" CENTERS "Step"', '"Step"'),
                              ("EXTENTS Lib::CENTERS INSIDE OF LAYER Lib::SQUARES", "Lib::SQUARES"),
                              ("EXTENTS Wire CENTERS -0.01", "-0.01")):
            n = self.tree("X="+rhs).statements[0].expression
            self.assertEqual(n.modifiers[0].arguments[0].source_text, expected)
        n = self.tree("X=EXTENTS Wire INSIDE Mask").statements[0].expression
        self.assertEqual((n.op, n.left.op, n.right.name), ("INSIDE", "EXTENTS", "MASK"))
        for name in ("SQUARES", "CENTERS", "EXTENTS", "INSIDE", "LAYER"):
            for tail in (name+"=Wire", name+" { COPY Wire }"):
                a, b = self.tree("X=EXTENTS Wire CENTERS\n"+tail).statements
                self.assertEqual((a.source_text, b.source_text), ("X=EXTENTS Wire CENTERS", tail))

    def test_bad_syntax_recovers_at_next_definition(self):
        for rhs in ("EXTENTS", "EXTENTS SQUARES", "EXTENTS Wire Mask", "EXTENTS Wire INSIDE OF",
                    "EXTENTS Wire INSIDE OF LAYER", "EXTENTS Wire CENTERS SQUARES",
                    "EXTENTS Wire SQUARES SQUARES", "EXTENTS Wire SQUARES 3", "EXTENTS Wire CENTERS 2 3"):
            src = "X="+rhs+"\nKeep=Wire\nTail { COPY Keep }"
            with self.subTest(rhs=rhs):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                t, ds = parse_with_diagnostics(src)
                self.assertEqual((len(ds), [n.name for n in t.statements[1:]]), (1, ["KEEP", "TAIL"]))

    def test_reference_roles_known_layer_types_and_output(self):
        defs = "LAYER Wire 1\nLAYER SetOfLayers 1 2\nVARIABLE Gap 0.01\nEd=ANGLE Wire == 0\nErr=OFFGRID Wire 1\n"
        cases = (("EXTENTS SetOfLayers SQUARES", []), ("EXTENTS Wire CENTERS Gap", []),
                 ("EXTENTS Wire CENTERS -1", []), ("EXTENTS 1048575 INSIDE OF LAYER 0", []),
                 ("EXTENTS Wire CENTERS Missing", [("semantic.reference.scalar_undefined", "Missing")]),
                 ("EXTENTS Wire INSIDE OF LAYER Missing", [("semantic.reference.undefined", "Missing")]),
                 ("EXTENTS Ed INSIDE OF LAYER Err", [("semantic.extents.layer_kind", "Ed"), ("semantic.extents.layer_kind", "Err")]),
                 ("EXTENTS 1048576 INSIDE OF LAYER 2.5", [("semantic.extents.layer_number", "1048576"), ("semantic.extents.layer_number", "2.5")]),
                 ("EXTENTS (EXTENTS Wire SQUARES) INSIDE OF LAYER SetOfLayers", []))
        for rhs, want in cases:
            src = defs+"Output="+rhs
            for strict in (False, True):
                ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], want)
        guarded = ("LAYER Wire 1\n#IFDEF Choice\nKind=ANGLE Wire == 0\nX=EXTENTS Wire INSIDE OF LAYER Kind\n"
                   "#ELSE\nKind=EXTENTS Wire\nY=EXTENTS Kind\n#ENDIF\nZ=EXTENTS Kind")
        ds = validate_svrf(guarded, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, d.line) for d in ds], [("semantic.extents.layer_kind", 4)])

    def test_output_is_merged_in_every_mode(self):
        setup = "LAYER Wire 3\nLAYER Mask 4\nU=DFM COPY Wire UNMERGED\n"
        def issues(src):
            ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
            return [(d.code, src[d.start_offset:d.end_offset]) for d in ds]
        for tail in ("", " SQUARES", " CENTERS .25", " INSIDE OF LAYER Mask"):
            src = setup+"Box=EXTENTS U"+tail+"\nAlias=COPY Box\n"
            self.assertEqual(issues(src+"X=DFM PROPERTY MERGE Alias Mask"), [("semantic.property.unmerged", "Alias")])
            self.assertEqual(issues(src+"X=DFM PROPERTY MERGE Box U"), [])
        self.assertEqual(issues(setup+"#IFDEF Choice\nBox=EXTENTS Wire\n#ELSE\nBox=COPY U\n#ENDIF\n"
                                "X=DFM PROPERTY MERGE Box"), [])
