"""Ownership of literal names, text layers, hierarchy bounds and cell filters."""
import tempfile
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf, validate_svrf_file
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts, LAYER_EXPRESSION, LITERAL_STRING, SCALAR_EXPRESSION
from svrf_parser.printer import SvrfPrinter

DEFS = "LAYER Wire 1\nLAYER Labels 2\nVARIABLE Lim 3\n"


class TextSelectionTests(unittest.TestCase):
    def tree(self, src):
        t = parse(src, strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        return t

    def test_prefix_and_infix_own_fields_across_lines(self):
        for op in ("WITH TEXT", "NOT WITH TEXT"):
            for prefix in (True, False):
                for sep in (" ", "\n  "):
                    for label, kind in (("TextNames", ast.LayerRef), ("?MiX?", ast.StringLiteral)):
                        head = op+" Wire" if prefix else "Wire "+op
                        pieces = [label, "Labels", "DEPTH", ">=", "(Lim + 1)", "<", "8", "CASE", "SENSITIVE"]
                        if op == "WITH TEXT":
                            pieces.append("UNIQUE")
                        pieces += ["INSIDE", "OF", "CELL", "CellNames"]
                        s = DEFS+"A = "+head+sep+sep.join(pieces)+"\nNext { COPY Wire }"
                        with self.subTest(op=op, prefix=prefix, sep=sep, label=label):
                            t = self.tree(s)
                            n = t.statements[-2].expression
                            layer, name, text_layer = n.operands
                            depth, case, *other = n.modifiers
                            cell = other[-1]
                            self.assertEqual((n.op, layer.name, text_layer.name, n.constraints),
                                             (op, "WIRE", "LABELS", []))
                            self.assertIsInstance(name, kind)
                            self.assertEqual((name.source_text, depth.kind, case.kind, cell.kind),
                                             (label, "DEPTH", "CASE SENSITIVE", "INSIDE OF CELL"))
                            self.assertEqual([c.op for c in depth.arguments], [">=", "<"])
                            self.assertEqual([c.value.source_text for c in depth.arguments], ["(Lim + 1)", "8"])
                            self.assertEqual(case.source_text, "CASE"+sep+"SENSITIVE")
                            self.assertEqual(cell.arguments[0].name, "CellNames")
                            self.assertEqual(cell.end_offset, n.end_offset)
                            self.assertEqual([f.kind for f in other[:-1]], ["UNIQUE"] if op=="WITH TEXT" else [])
                            ctx = annotate_expression_contexts(t)
                            for child in (layer, text_layer):
                                self.assertIn(LAYER_EXPRESSION, ctx.get(child))
                            for child in (name, cell.arguments[0]):
                                self.assertIn(LITERAL_STRING, ctx.get(child))
                            self.assertIn(SCALAR_EXPRESSION, ctx.get(depth.arguments[0].value))
                            self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_genuine_inside_operator_and_following_statements(self):
        lead = "Wire WITH TEXT Tag"
        for outer in ("INSIDE Mask", "NOT INSIDE Mask"):
            n = self.tree("X = "+lead+" "+outer).statements[0].expression
            self.assertEqual((n.op, n.left.op, len(n.left.operands)), (outer.rsplit(" ",1)[0], "WITH TEXT", 2))
        s = ('X = '+lead+'\nINSIDE OF CELL "!/Top.*"\nCASE = COPY Wire\n'
             'UNIQUE AND Wire\nPRIMARY { COPY Wire }\nTEXT DEPTH PRIMARY')
        n, other, binary, check, directive = self.tree(s).statements
        self.assertEqual((n.expression.modifiers[0].arguments[0].value, other.name, binary.op, check.name,
                          directive.keywords[:2]), ("!/Top.*", "CASE", "AND", "PRIMARY", ["TEXT", "DEPTH"]))
        src = "A = "+lead+"\nLabels INSIDE OF CELL CaseVar"
        n = self.tree(src).statements[0].expression
        self.assertEqual((n.operands[2].name, n.modifiers[0].arguments[0].name), ("LABELS", "CaseVar"))
        n = self.tree("X = WITH TEXT\n Wire\n Text\n Labels\n PRIMARY\n ONLY").statements[0].expression
        self.assertEqual((n.operands[1].name, n.modifiers[0].kind), ("Text", "PRIMARY ONLY"))
        for sep in (" ", "\n"):
            n = self.tree("X = Wire WITH TEXT Pin"+sep+"Mask"+sep+"PRIMARY ONLY").statements[0].expression
            self.assertEqual((n.operands[2].name, n.modifiers[0].kind), ("MASK","PRIMARY ONLY"))
        incomplete, directive = self.tree("X = Wire WITH TEXT\nTEXT DEPTH PRIMARY").statements
        self.assertEqual((len(incomplete.expression.operands), directive.keywords[:2]), (1,["TEXT","DEPTH"]))
        s = "A = Wire NOT WITH TEXT ? Labels\nB = (A WITH TEXT Case::Label) AND Wire"
        a, b = self.tree(s).statements
        self.assertEqual((a.expression.operands[1].value, b.expression.left.operands[1].name), ("?", "Case::Label"))

    def test_diagnostics_point_to_the_field(self):
        cases = [
            ('Wire WITH TEXT "12" 11 PRIMARY ONLY CASE SENSITIVE UNIQUE INSIDE OF CELL "Foo*"', None, None),
            ("Wire NOT WITH TEXT NumName Labels DEPTH >= Lim", None, None),
            ("Wire WITH TEXT UNIQUE UNIQUE", None, None),
            ("Wire WITH TEXT MisspelledText INSIDE OF CELL UndeclaredCell", None, None),
            ("Wire WITH TEXT 12", "semantic.text_filter.numeric_name", "12"),
            ("Wire WITH TEXT Tag MissingLayer", "semantic.reference.undefined", "MissingLayer"),
            ("Wire WITH TEXT Tag (Wire OR Labels)", "semantic.text_filter.text_layer", "(Wire OR Labels)"),
            ("Wire WITH TEXT Tag DEPTH > Missing", "semantic.reference.scalar_undefined", "Missing"),
            ("Wire NOT WITH TEXT Tag UNIQUE", "semantic.text_filter.unique", "UNIQUE"),
            ("Wire WITH TEXT Tag PRIMARY ONLY DEPTH <= 3", "semantic.text_filter.hierarchy", "DEPTH <= 3"),
            ("Wire WITH TEXT Tag CASE SENSITIVE PRIMARY ONLY", "semantic.text_filter.order", "PRIMARY ONLY"),
            ("Wire WITH TEXT Tag UNIQUE UNIQUE", "semantic.text_filter.duplicate", "UNIQUE"),
            ("Wire WITH TEXT Tag INSIDE OF CELL Inner*", "semantic.text_filter.cell_pattern", "Inner*"),
            ('Wire WITH TEXT Tag INSIDE OF CELL "!/^Pad$/"', "semantic.text_filter.regex_delimiter", '"!/^Pad$/"'),
            ('Wire WITH TEXT Tag INSIDE OF CELL "/Top/Cells"', None, None),
            ("Wire WITH TEXT", "semantic.drc.with_text.missing_filter", "Wire WITH TEXT"),
        ]
        for expr, code, site in cases:
            with self.subTest(expr=expr):
                s = DEFS+"X = "+expr
                self.tree(s)
                ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
                self.assertEqual([(d.code, d.start_offset, s[d.start_offset:d.end_offset]) for d in ds],
                                 [(code, s.rindex(site), site)] if code else [])

    def test_layout_place_cell_order_and_conditional_availability(self):
        setting = 'LAYOUT PLACE CELL "placement.gds" Top EMPTY\n'
        select = "X = Wire WITH TEXT Pin DEPTH <= 3\n"
        for src, level in ((select+setting,"error"), (setting+select,"error"),
                           ("#IFDEF F\n"+select+"#ELSE\n"+setting+"#ENDIF\n",None),
                           ("#IFDEF F\n"+setting+"#ENDIF\n"+select,"warning"),
                           ("#IFDEF F\n"+setting+"#ELSE\n"+setting+"#ENDIF\n"+select,"error"),
                           (setting+select.replace("DEPTH <= 3","PRIMARY ONLY"),None)):
            with self.subTest(src=src):
                src = DEFS+src
                self.tree(src)
                for strict in (False,True):
                    ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                    self.assertEqual([(d.code,d.severity,src[d.start_offset:d.end_offset]) for d in ds],
                                     [("semantic.text_filter.place_cell","error" if strict else level,"DEPTH <= 3")] if level else [])

    def test_original_text_layer_respects_scopes_and_branches(self):
        select = 'X = Wire WITH TEXT "pin" Mark\n'
        derived = "Mark = Wire OR Labels\n"
        original = "LAYER Mark 11 12\n"
        cases = [
            (select+original, None), (select+derived, "error"),
            ('X = (Wire OR Labels) WITH TEXT "pin" Labels', None),
            ("#IFDEF F\n"+derived+"#ELSE\n"+original+"#ENDIF\n"+select,"warning"),
            ("#IFDEF F\n"+derived+"#ELSE\n"+original+select+"#ENDIF\n",None),
            (derived+"DMACRO Filter Mark {\n"+select+"}\n",None),
            (original+"First {\n"+derived+select+"}\nSecond {\n"+select+"}\n","error"),
            (original+"First {\n"+derived+"COPY Mark\n}\n"+select,None),
        ]
        for deck, level in cases:
            with self.subTest(deck=deck):
                s = DEFS+deck
                self.tree(s)
                ds = [d for d in validate_svrf(s,follow_includes=False).diagnostics if d.code=="semantic.text_filter.text_layer"]
                self.assertEqual([(d.severity, s[d.start_offset:d.end_offset]) for d in ds], [(level,"Mark")] if level else [])

    def test_recovery_and_source_independent_printer(self):
        for tail in ("DEPTH", "DEPTH >=", "CASE", "PRIMARY", "INSIDE OF CELL"):
            with self.subTest(tail=tail):
                src = "Bad = Wire WITH TEXT Pin "+tail+"\nNext { COPY Wire }"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.assertEqual(parse(src).statements[-1].name, "NEXT")
        t = self.tree('X = Wire NOT WITH TEXT pin DEPTH >= 1 INSIDE OF CELL "/Cell"')
        depth, cell = t.statements[0].expression.modifiers
        depth.arguments[0].value.value = 2
        cell.arguments[0].value = "Other*"
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))

    def test_included_option_uses_physical_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, child = Path(tmp,"main"), Path(tmp,"selection")
            root.write_bytes(b"LAYER Wire 1\nINCLUDE selection\n")
            src = b'X = Wire NOT WITH TEXT "abc"\r\n UNIQUE'
            child.write_bytes(src)
            d, = validate_svrf_file(root, strict=True, run_directory=Path(tmp)).diagnostics
            self.assertEqual((d.code, d.start_offset, d.end_offset, Path(d.filename), d.include_stack),
                             ("semantic.text_filter.unique", src.index(b"UNIQUE"), len(src), child, (str(root),)))
