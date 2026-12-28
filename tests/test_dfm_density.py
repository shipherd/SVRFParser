import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


OP = "DFM DENSITY"
DEFS = ("LAYER TraceA 3\nLAYER TraceB 4\nLAYER ClipBox 5\n"
        "VARIABLE PitchX 4\nVARIABLE LimitX 0.25\n")


class DfmDensityTests(CrossParserChecks):
    def operation(self, tail):
        text = OP + " " + tail
        src = DEFS + "Hits = " + text + "\nKeep = TraceA"
        tree, _ = self.trees(src)
        self.check(src)
        result, following = tree.statements[-2:]
        op = result.expression
        self.assertEqual((op.op, op.source_text, following.name), (OP, text, "KEEP"))
        return op

    def test_inputs_formula_interval_and_grid(self):
        expr = "[MAX(AREA(TraceA), AREA(TraceB)) / AREA()]"
        op = self.operation("TraceA TraceB " + expr + " >= LimitX < 1\nINSIDE OF EXTENT\n"
                            "WINDOW (PitchX*3) 8 STEP PitchX 2 BACKUP CENTERS MAX")
        self.assertEqual([v.name for v in op.operands], ["TRACEA", "TRACEB"])
        self.assertEqual([c.source_text for c in op.constraints], [">= LimitX", "< 1"])
        self.assertEqual(op.constraints[0].value.name, "LIMITX")
        formula, region, window, step, backup, centers = op.modifiers
        self.assertIsInstance(formula, ast.BracketExpr)
        self.assertEqual(formula.source_text, expr)
        ratio, = formula.items
        self.assertEqual((ratio.op, ratio.left.name, ratio.right.name, ratio.right.args), ("/", "MAX", "AREA", []))
        self.assertEqual([a.args[0].name for a in ratio.left.args], ["TRACEA", "TRACEB"])
        for grid in (window, step):
            self.assertIsInstance(grid, ast.DensityDimensions)
        self.assertEqual([v.source_text for v in window.values], ["(PitchX*3)", "8"])
        self.assertEqual([v.source_text for v in step.values], ["PitchX", "2"])
        self.assertEqual([v.kind for v in (region, window, step, backup, centers)],
                         ["INSIDE OF EXTENT", "WINDOW", "STEP", "BACKUP", "CENTERS MAX"])
        self.assertEqual(centers.arguments, [])

    def test_extent_and_marker_choices(self):
        op = self.operation("TraceA < 1 >= LimitX INSIDE OF (-3) 1 PitchX 10 WINDOW 4 CENTERS 0.25")
        box, window, centers = op.modifiers
        self.assertEqual((box.kind, [v.source_text for v in box.arguments]), ("INSIDE OF", ["(-3)", "1", "PitchX", "10"]))
        self.assertEqual((window.values[0].value, centers.kind, centers.arguments[0].value), (4, "CENTERS", 0.25))
        op = self.operation("TraceA != 0 INSIDE OF LAYER\nClipBox BY POLYGON")
        region, mode = op.modifiers
        self.assertEqual((region.kind, region.arguments[0].name, mode.kind), ("INSIDE OF LAYER", "CLIPBOX", "BY POLYGON"))
        self.assertEqual(region.source_text, "INSIDE OF LAYER\nClipBox")
        self.assertEqual(self.operation("TraceA == 0").modifiers, [])

    def test_gradient_never_invents_a_bound_or_a_property_name(self):
        op = self.operation("TraceA INSIDE OF LAYER ClipBox CENTERED PitchX\n"
                            "WINDOW 8 STEP 4 CENTERS 1 GRADIENT MAX ONLY HALODEN SAME")
        self.assertEqual(op.constraints, [])
        self.assertEqual([m.kind for m in op.modifiers], [
            "INSIDE OF LAYER", "CENTERED", "WINDOW", "STEP", "CENTERS", "GRADIENT", "MAX ONLY", "HALODEN SAME"])
        self.assertEqual(op.modifiers[1].arguments[0].name, "PITCHX")
        for flag in op.modifiers[-3:]:
            self.assertIsInstance(flag, ast.GeometryOption)
            self.assertEqual((flag.source_text, flag.arguments), (flag.kind, []))
        op = self.operation("TraceA [\nSQRT(AREA(TraceA) /\nAREA())\n] GRADIENT HALODEN LimitX")
        halo = op.modifiers[-1]
        self.assertEqual((halo.kind, halo.arguments[0].name), ("HALODEN", "LIMITX"))
        self.assertEqual(self.operation("TraceA GRADIENT").modifiers[0].kind, "GRADIENT")

    def test_wrapping_and_statement_ownership(self):
        words = "DfM dEnSiTy TraceA TraceB inside of extent window 8 step 2 gradient max only haloden same"
        for sep in (" ", "\n", "\r\n // wrapped\r\n "):
            with self.subTest(sep=sep):
                text = sep.join(words.split())
                src = "R { Hits = " + text + "\nWINDOW = TraceA\nTraceB OR WINDOW\n}"
                root, _ = self.trees(src)
                hits, following, union = root.statements[0].body
                self.assertEqual((hits.expression.source_text, following.name, union.op), (text, "WINDOW", "OR"))
                self.assertEqual(hits.expression.modifiers[-1].source_text, "haloden" + sep + "same")
        for suffix in (" OR TraceB", " INSIDE TraceB", "\nTraceB OR TraceA", "\nSTEP OR TraceA"):
            with self.subTest(suffix=suffix):
                tree, _ = self.trees("R { " + OP + " TraceA >= 0 WINDOW 8" + suffix + " }")
                body = tree.statements[0].body
                self.assertEqual(body[-1].op, "INSIDE" if "INSIDE" in suffix else "OR")
                density = body[0] if suffix.startswith("\n") else body[0].left
                self.assertEqual(density.modifiers[-1].source_text, "WINDOW 8")

    def test_strict_errors_preserve_the_next_assignment(self):
        invalid = (
            "", ">= 0", "TraceA", "TraceA WINDOW 8", "TraceA >=", 'TraceA > "bad"',
            "TraceA > 0 > 1", "TraceA == 0 < 1", "TraceA > 0 < 1 <= 2",
            "TraceA [] > 0", "TraceA [AREA(TraceA) + ] > 0", "TraceA [AREA()] [1] > 0",
            "TraceA [AREA(TraceA)", "TraceA GRADIENT > 0", "TraceA GRADIENT GRADIENT",
            "TraceA GRADIENT MAX", "TraceA GRADIENT ONLY", "TraceA GRADIENT HALODEN",
            "TraceA GRADIENT HALODEN SAME HALODEN 1", "TraceA INSIDE OF LAYER ClipBox BY POLYGON GRADIENT",
            *("TraceA >= 0 " + s for s in (
                "INSIDE OF", "INSIDE OF -1 0 9 8", "INSIDE OF 1 2 3", "INSIDE OF LAYER",
                "INSIDE OF EXTENT INSIDE OF LAYER ClipBox", "INSIDE OF EXTENT CENTERED 2",
                "INSIDE OF LAYER ClipBox BY EXTENT", "INSIDE OF LAYER ClipBox BY",
                "INSIDE OF LAYER ClipBox CENTERED 1 BY POLYGON", "INSIDE OF LAYER ClipBox CENTERS MAX",
                "WINDOW", "WINDOW STEP 2", "WINDOW 4 6 8", "WINDOW 4 WINDOW 6", "STEP 1",
                "WINDOW 4 STEP", "WINDOW 4 STEP 1 STEP 2", "BACKUP BACKUP", "CENTERS", 'CENTERS "bad"',
                "CENTERS MAX CENTERS 1", "HALODEN SAME", "GRADIENT", "MAX ONLY", "TRUNCATE",
                "PRINT report", "RDB report", "WINDOW 2 RDB ONLY report")),
        )
        for tail in invalid:
            with self.subTest(tail=tail):
                src = "Broken = " + OP + " " + tail + "\nKeep = TraceA"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)

    def test_incomplete_fields_do_not_take_the_next_infix_input(self):
        for tail in (">", "> 0 WINDOW", "> 0 INSIDE OF LAYER", "GRADIENT HALODEN", "[AREA(TraceA) /"):
            with self.subTest(tail=tail):
                src = "R { Broken = " + OP + " TraceA " + tail + "\nTraceB OR TraceA\n}"
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual(len(errors), 1)
                broken, following = tree.statements[0].body
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual((following.left.name, following.op), ("TRACEB", "OR"))
                if os.getenv("SVRF_NATIVE_EXE"):
                    body = json.loads(self.native(src, "--ast"))["statements"][0]["body"]
                    self.assertEqual([n["type"] for n in body], ["ErrorNode", "BinaryOp"])
                    self.assertEqual((body[1]["left"]["name"], body[1]["op"]), ("TRACEB", "OR"))
