import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


OPS = ("DFM STADIUM ANALYZE", "DFM TEARDROP ANALYZE")


class DfmShapeTests(CrossParserChecks):
    def test_modes_and_vertex_flag(self):
        for op in OPS:
            for flags in ((), ("CENTER",), ("RING",), ("BY VERTEX",),
                          ("CENTER", "BY VERTEX"), ("RING", "BY VERTEX")):
                with self.subTest(op=op, flags=flags):
                    body = " ".join((op.lower(), "TraceA", *(k.lower() for k in flags)))
                    src = "LAYER TraceA 7\nHits = " + body
                    tree, _ = self.trees(src)
                    self.check(src)
                    n = tree.statements[-1].expression
                    self.assertIsInstance(n, ast.DRCOp)
                    self.assertEqual((n.op, n.source_text, n.constraints), (op, body, []))
                    layer, = n.operands
                    self.assertIsInstance(layer, ast.LayerRef)
                    self.assertEqual((layer.name, layer.source_text), ("TRACEA", "TraceA"))
                    self.assertEqual(tuple(m.kind for m in n.modifiers), flags)
                    for m in n.modifiers:
                        self.assertIsInstance(m, ast.GeometryOption)
                        self.assertEqual((m.arguments, m.source_text), ([], m.kind.lower()))
                    self.assertEqual(SvrfPrinter().emit(tree).splitlines()[-1], "HITS = " + body.upper())

    def test_wrapped_phrases_and_layer_expressions(self):
        sep = "\r\n// split\r\n "
        for op in OPS:
            for body, flag in (
                (sep.join([*op.split(), "TraceA", "Ring", "bY", "Vertex"]), "bY" + sep + "Vertex"),
                (op + "\nTraceA BY VERTEX", "BY VERTEX"),
                (op + " Scope::Ring\nCENTER BY VERTEX", "BY VERTEX"),
                (op + " (TraceA OR TraceB)\nBY VERTEX", "BY VERTEX"),
            ):
                with self.subTest(body=body):
                    src = "Hits = " + body + "\nRING = TraceB"
                    tree, _ = self.trees(src)
                    hits, following = tree.statements
                    n = hits.expression
                    self.assertEqual((n.source_text, following.name), (body, "RING"))
                    last = n.modifiers[-1]
                    self.assertEqual((last.kind, last.source_text), ("BY VERTEX", flag))
                    self.assertEqual(src[last.start_offset:last.end_offset], flag)
            self.check("Hits = " + op + " MissingTrace RING BY VERTEX",
                       "semantic.reference.undefined", "MissingTrace")

    def test_option_words_at_statement_boundaries(self):
        for op in OPS:
            with self.subTest(op=op):
                src = ("Hits = " + op + " TraceA RING BY VERTEX OR TraceB\n"
                       "More = " + op + " TraceA\nCENTER OR TraceB\n"
                       "Last = " + op + " TraceA CENTER\nBY = TraceA\n"
                       "Fine = " + op + " TraceA\nRING { COPY TraceB }")
                tree, _ = self.trees(src)
                hits, more, union, last, by, fine, rule = tree.statements
                self.assertEqual((hits.expression.op, hits.expression.left.modifiers[-1].kind), ("OR", "BY VERTEX"))
                self.assertEqual((more.expression.modifiers, union.op, union.left.name), ([], "OR", "CENTER"))
                self.assertEqual((last.expression.modifiers[0].kind, by.name), ("CENTER", "BY"))
                self.assertEqual(fine.expression.modifiers, [])
                self.assertIsInstance(rule, ast.RuleCheckBlock)

    def test_invalid_phrases_preserve_next_assignment(self):
        tails = ("", "CENTER", "RING BY VERTEX", "BY\nVERTEX", "(TraceA OR TraceB",
                 "TraceA TraceB", "TraceA CENTER RING", "TraceA RING CENTER", "TraceA CENTER CENTER",
                 "TraceA RING\nRING\nBY\nVERTEX", "TraceA BY", "TraceA BY\nCORNER", "TraceA VERTEX",
                 "TraceA BY\n3", 'TraceA BY\n"VERTEX"', "TraceA BY\nBY VERTEX",
                 "TraceA BY VERTEX CENTER", "TraceA RING BY VERTEX\nBY VERTEX", "TraceA CENTER 2",
                 "TraceA BY VERTEX > 3", "TraceA [BadField = 1]")
        for op in OPS:
            for tail in tails:
                with self.subTest(op=op, tail=tail):
                    src = "Broken = " + op + " " + tail + "\nKeep = TraceB"
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                    broken, following = tree.statements
                    self.assertIsInstance(broken, ast.ErrorNode)
                    self.assertEqual(following.name, "KEEP")
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.native(src, "--strict", "--ast", rc=1)
                        bad, keep = json.loads(self.native(src, "--ast"))["statements"]
                        self.assertEqual((bad["type"], keep["name"]), ("ErrorNode", "KEEP"))

    def test_incomplete_phrase_does_not_take_vertex_definition(self):
        for op in OPS:
            src = "Broken = " + op + " TraceA BY\nVERTEX = TraceB"
            tree, errors = parse_with_diagnostics(src)
            self.assertEqual([e.code for e in errors], ["parser.parse_error"])
            broken, following = tree.statements
            self.assertIsInstance(broken, ast.ErrorNode)
            self.assertEqual(following.name, "VERTEX")
