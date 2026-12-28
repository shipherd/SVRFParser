import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


OP = "DFM CLASSIFY"
DEFS = "LAYER Traces 2\nLAYER Vias 3\nVARIABLE Tol 0.04\n"


class DfmClassifyTests(CrossParserChecks):
    def operation(self, tail):
        src = DEFS + "Hits = " + OP + " " + tail + "\nKeep = Traces"
        tree, _ = self.trees(src)
        self.check(src)
        result, following = tree.statements[-2:]
        op = result.expression
        self.assertEqual((op.op, op.source_text, op.constraints, following.name),
                         (OP, OP + " " + tail, [], "KEEP"))
        return op

    def test_property_list_and_tolerance_spans(self):
        body = 'pRoPeRtY gapA absolute (Tol * 2) "grid Space" gain Relative 1e-4'
        op = self.operation("Traces NoHier UNique keepProps FLOATVAL DupCount\n" + body)
        layer, = op.operands
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), ("TRACES", "Traces"))
        self.assertEqual([m.kind for m in op.modifiers], ["NOHIER", "UNIQUE", "FLOATVAL", "DUPCOUNT", "PROPERTY"])
        unique = op.modifiers[1]
        keep, = unique.arguments
        self.assertEqual((unique.source_text, keep.kind, keep.source_text), ("UNique keepProps", "KEEPPROPS", "keepProps"))
        props = op.modifiers[-1]
        self.assertEqual(props.source_text, body)
        first, absolute, second, third, relative = props.arguments
        for label in (first, second, third):
            self.assertIsInstance(label, ast.DfmPropertyLabel)
        self.assertEqual([first.name, second.name, third.name], ["gapA", "grid Space", "gain"])
        self.assertEqual(second.source_text, '"grid Space"')
        self.assertEqual((absolute.kind, absolute.source_text), ("ABSOLUTE", "absolute (Tol * 2)"))
        expr, = absolute.arguments
        self.assertEqual((expr.op, expr.left.name, expr.right.value), ("*", "TOL", 2))
        self.assertEqual((relative.kind, relative.source_text, relative.arguments[0].value),
                         ("RELATIVE", "Relative 1e-4", 0.0001))
        self.assertEqual(SvrfPrinter().emit(op),
                         'DFM CLASSIFY TRACES NOHIER UNIQUE KEEPPROPS FLOATVAL DUPCOUNT '
                         'PROPERTY "gapA" ABSOLUTE (TOL * 2) "grid Space" "gain" RELATIVE 0.0001')

    def test_default_and_trailing_options(self):
        op = self.operation("Traces PROPERTY localKey")
        props, = op.modifiers
        label, = props.arguments
        self.assertEqual((props.kind, label.name), ("PROPERTY", "localKey"))
        op = self.operation('Traces PROPERTY "ALL" scope::Value RELATIVE 0\nNOHIER ALL FLOATVAL')
        self.assertEqual([m.kind for m in op.modifiers], ["PROPERTY", "NOHIER", "ALL", "FLOATVAL"])
        first, second, rel = op.modifiers[0].arguments
        self.assertEqual((first.name, second.name, rel.arguments[0].value), ("ALL", "scope::Value", 0))

    def test_wrapping_and_statement_boundaries(self):
        words = "DFM classify Mask UNIQUE KEEPPROPS PROPERTY score ABSOLUTE Tol rank RELATIVE 0.1 DUPCOUNT"
        for sep in (" ", "\n", "\r\n// wrap\r\n  "):
            with self.subTest(sep=sep):
                body = sep.join(words.split())
                src = "R {\nHits = " + body + "\nFLOATVAL = Mask\nVias OR FLOATVAL\n}"
                tree, _ = self.trees(src)
                result, next_def, union = tree.statements[0].body
                self.assertEqual((result.expression.source_text, next_def.name, union.op), (body, "FLOATVAL", "OR"))
        for suffix in (" OR Vias", "\nTraces OR Vias", "\nCOPY Vias"):
            with self.subTest(suffix=suffix):
                command = OP + " Traces PROPERTY rank"
                tree, _ = self.trees("R { " + command + suffix + " }")
                body = tree.statements[0].body
                self.assertEqual(len(body), 2 if suffix.startswith("\n") else 1)
                op = body[0].left if len(body) == 1 else body[0]
                self.assertEqual(op.source_text, command)

    def test_reference_roles(self):
        self.check(DEFS + "Hits = " + OP + " MissingLayer PROPERTY localKey",
                   "semantic.reference.undefined", "MissingLayer")
        self.check(DEFS + "Hits = " + OP + " Traces PROPERTY localKey RELATIVE MissingTol",
                   "semantic.reference.scalar_undefined", "MissingTol")

    def test_missing_tolerance_preserves_infix_line(self):
        src = "R { Broken = DFM CLASSIFY Traces PROPERTY score RELATIVE\nOther OR Vias\n}"
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, union = tree.statements[0].body
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual((union.op, union.left.name), ("OR", "OTHER"))
        if os.getenv("SVRF_NATIVE_EXE"):
            bad, kept = json.loads(self.native(src, "--ast"))["statements"][0]["body"]
            self.assertEqual((bad["type"], kept["op"], kept["left"]["name"]), ("ErrorNode", "OR", "OTHER"))

    def test_invalid_fields_recover_at_next_definition(self):
        tails = ("", "PROPERTY rank", "Traces", "Traces Vias PROPERTY rank", "Traces NOHIER",
                 "Traces ALL UNIQUE PROPERTY rank", "Traces UNIQUE PROPERTY rank ALL",
                 "Traces KEEPPROPS PROPERTY rank", "Traces ALL KEEPPROPS PROPERTY rank",
                 "Traces UNIQUE DUPCOUNT KEEPPROPS PROPERTY rank",
                 *("Traces PROPERTY " + s for s in (
                     "", '""', "3", "ABSOLUTE 2", "\nFLOATVAL", "rank 0.2", "rank RELATIVE",
                     'rank ABSOLUTE "text"', "rank RELATIVE\nNOHIER", "rank RELATIVE (Tol + 2",
                     "rank ABSOLUTE Tol + FLOATVAL", "rank RELATIVE 1 ABSOLUTE 2", "rank PROPERTY extra",
                     "rank NOHIER NOHIER", "rank NOHIER\nABSOLUTE 3", "rank DUPCOUNT 2", "rank FLOATVAL extra",
                     "rank > 3", "rank [x = 1]")))
        for tail in tails:
            with self.subTest(tail=tail):
                src = "Broken = " + OP + " " + tail + "\nKeep = Traces"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    bad, kept = json.loads(self.native(src, "--ast"))["statements"]
                    self.assertEqual((bad["type"], kept["name"]), ("ErrorNode", "KEEP"))
