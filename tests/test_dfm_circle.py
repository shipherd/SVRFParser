import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


ANALYZE = "DFM CIRCLE ANALYZE"
GENERATE = "DFM CIRCLE GENERATE"
DEFS = "LAYER TraceA 3\nLAYER TraceB 4\nVARIABLE Sides 7\n"


class CircleTests(CrossParserChecks):
    def operation(self, body):
        src = DEFS + "Found = " + body + "\nKeep = TraceB"
        tree, _ = self.trees(src)
        self.check(src)
        result, following = tree.statements[-2:]
        op = result.expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.source_text, op.constraints, following.name), (body, [], "KEEP"))
        self.assertTrue(all(isinstance(m, ast.GeometryOption) for m in op.modifiers))
        return op

    def test_analysis_output_and_vertex_mode(self):
        for tail in ("", " CENTER", " RING", " BY VERTEX", " CENTER BY VERTEX", " RING BY VERTEX"):
            with self.subTest(tail=tail):
                op = self.operation(ANALYZE + " TraceA" + tail)
                layer, = op.operands
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual((op.op, layer.name, layer.source_text), (ANALYZE, "TRACEA", "TraceA"))
                expected = [k for k in ("CENTER", "RING", "BY VERTEX") if k in tail]
                self.assertEqual([(m.kind, m.source_text, m.arguments) for m in op.modifiers],
                                 [(k, k, []) for k in expected])

    def test_generation_shapes_and_count(self):
        for tail in ("", "BY VERTEX UNMERGED", "STADIUM ALIGNED", "OVAL UNMERGED ALIGNED",
                     "UNMERGED", "ALIGNED"):
            with self.subTest(tail=tail):
                op = self.operation((GENERATE + " TraceA 13 " + tail).rstrip())
                layer, count = op.operands
                self.assertIsInstance(count, ast.NumberLiteral)
                self.assertEqual((op.op, layer.name, count.value, count.source_text), (GENERATE, "TRACEA", 13, "13"))
                self.assertEqual(" ".join(m.kind for m in op.modifiers), tail)
                self.assertTrue(all(not m.arguments for m in op.modifiers))

    def test_expression_and_literal_property(self):
        op = self.operation("dfm circle generate (TraceA AND TraceB) Sides * 2 by property radX ALIGNED")
        layer, count = op.operands
        self.assertEqual((layer.op, count.op, count.left.name, count.right.value), ("AND", "*", "SIDES", 2))
        prop, aligned = op.modifiers
        label, = prop.arguments
        self.assertIsInstance(label, ast.DfmPropertyLabel)
        self.assertEqual((prop.kind, prop.source_text, label.name, label.source_text, aligned.kind),
                         ("BY PROPERTY", "by property radX", "radX", "radX", "ALIGNED"))
        self.assertEqual(SvrfPrinter().emit(op),
                         GENERATE + ' (TRACEA AND TRACEB) (SIDES * 2) BY PROPERTY "radX" ALIGNED')
        op = self.operation(GENERATE + ' TraceB Sides BY PROPERTY "Ring Width" UNMERGED')
        label, = op.modifiers[0].arguments
        self.assertEqual((label.name, label.source_text), ("Ring Width", '"Ring Width"'))

    def test_wrapped_phrases_and_spans(self):
        sep = "\r\n // split\r\n "
        body = sep.join(("DfM", "circle", "generate", "TraceA", "Sides", "By", "property", "mYRad", "aligned"))
        op = self.operation(body)
        prop, aligned = op.modifiers
        self.assertEqual(prop.source_text, sep.join(("By", "property", "mYRad")))
        self.assertEqual((prop.arguments[0].name, aligned.source_text), ("mYRad", "aligned"))
        for body in (ANALYZE + "\nTraceA BY VERTEX", ANALYZE + " TraceA\nRING BY VERTEX",
                     GENERATE + " TraceA\n8 BY VERTEX", GENERATE + " TraceA 8\nBY VERTEX"):
            with self.subTest(body=body):
                self.assertEqual(self.operation(body).modifiers[-1].kind, "BY VERTEX")

    def test_infix_and_statement_boundaries(self):
        for body in (ANALYZE + " TraceA RING", GENERATE + " TraceA 8 BY PROPERTY radX"):
            with self.subTest(body=body):
                tree, _ = self.trees("R { " + body + " OR TraceB\n" + body + "\nRING OR TraceB\nBY = TraceB\n}")
                union, op, separate, following = tree.statements[0].body
                self.assertEqual((union.op, union.left.source_text, op.source_text), ("OR", body, body))
                self.assertEqual((separate.left.name, following.name), ("RING", "BY"))

    def assert_recovery(self, body, following="Keep = TraceB"):
        src = "Broken = " + body + "\n" + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, keep = tree.statements
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual(keep.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            bad, good = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((bad["type"], good["type"], offsets(good)),
                             ("ErrorNode", type(keep).__name__, (keep.start_offset, keep.end_offset)))

    def test_missing_conflicting_and_extra_fields(self):
        invalid = {
            ANALYZE: ("", "RING", "TraceA CENTER RING", "TraceA CENTER CENTER", "TraceA BY",
                      "TraceA BY PROPERTY radX", "TraceA BY VERTEX BY VERTEX", "TraceA ALIGNED",
                      "TraceA OVAL", "TraceA UNMERGED", "TraceA 8", "TraceA > 1", "TraceA UNKNOWN"),
            GENERATE: ("", "TraceA", "TraceA OVAL", "TraceA\nBY VERTEX", 'TraceA "eight"', "TraceA (4 + 2",
                       *("TraceA 8 " + tail for tail in (
                           "CENTER", "RING", "16", "STADIUM OVAL", "OVAL BY VERTEX", "BY PROPERTY r STADIUM",
                           "BY VERTEX ALIGNED", "ALIGNED BY VERTEX", "BY VERTEX BY PROPERTY r", "OVAL OVAL",
                           "UNMERGED UNMERGED", "ALIGNED ALIGNED", "BY", "BY UNKNOWN", "BY PROPERTY",
                           'BY PROPERTY ""', "BY PROPERTY 2", "BY PROPERTY\nALIGNED", "BY PROPERTY [k = 2]"))),
        }
        for op, tails in invalid.items():
            for tail in tails:
                with self.subTest(op=op, tail=tail):
                    self.assert_recovery(op + " " + tail)

    def test_missing_fields_leave_following_statements(self):
        for body in (ANALYZE, GENERATE + " TraceA", GENERATE + " TraceA 8 BY PROPERTY"):
            for following in ("ALIGNED = TraceB", "RING { COPY TraceB }", "TraceB OR TraceA", "COPY TraceB"):
                with self.subTest(body=body, following=following):
                    self.assert_recovery(body, following)
