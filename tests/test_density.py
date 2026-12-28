"""Documented DENSITY grid expressions and literal output targets."""
import json
import os
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import LAYER_EXPRESSION, SCALAR_EXPRESSION, annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


class DensityTests(unittest.TestCase):
    prefix = "LAYER M 1\n"

    def operation(self, suffix):
        source = self.prefix+"DENSITY M > 0 "+suffix
        program = parse(source, strict=True)
        self.assertTrue(program.structurally_equal(parse(SvrfPrinter().emit(program), strict=True)))
        return program.statements[-1]

    def findings(self, suffix):
        source = self.prefix+"DENSITY M > 0 "+suffix
        rows = []
        for strict in (False, True):
            ds = validate_svrf(source, strict=strict, follow_includes=False).diagnostics
            rows.append(sorted((d.code, source[d.start_offset:d.end_offset]) for d in ds if d.code.startswith("semantic.density.")))
            self.assertTrue(all(d.severity == "error" for d in ds if d.code.startswith("semantic.density.")))
        self.assertEqual(*rows)
        return rows[0]

    def test_two_axes_are_not_subtraction(self):
        for lhs in ("12", "W", "(W + 2)", "12 6"):
            with self.subTest(window=lhs):
                common = "WINDOW "+lhs+" STEP "
                step = self.operation(common+"4 -1").modifiers[1]
                self.assertEqual((step.kind, len(step.values), step.values[0].op), ("STEP", 1, "-"))
                step = self.operation(common+"4 (-1)").modifiers[1]
                self.assertEqual([v.value for v in step.values], [4, -1])
                self.assertEqual(step.values[1].source_text, "(-1)")
        self.assertEqual([v.name for v in self.operation("WINDOW W (H)").modifiers[0].values], ["W", "H"])
        self.assertEqual(len(self.operation("WINDOW W STEP X (-Y)").modifiers[1].values), 2)

    def test_static_axis_checks(self):
        for grid, expected in (
            ("WINDOW 12 STEP 4 -1", []), ("WINDOW 0.3 STEP 0.1", []),
            ("WINDOW 16 18 STEP 4 3", []), ("WINDOW 16 U STEP 4 V", []),
            ("STEP 4", [("window","STEP 4")]), ("WINDOW 12 STEP 4 (-1)", [("dimension","(-1)")]),
            ("WINDOW (2-2)", [("dimension","(2-2)")]), ("WINDOW (-2) 4", [("dimension","(-2)")]),
            ("WINDOW 12 10 STEP 3", [("step","3")]), ("WINDOW 12 STEP 24", [("step","24")]),
            ("WINDOW U 5 STEP 2", [("step","2")]), ("WINDOW 10 STEP (2 * 2)", [("step","(2 * 2)")]),
            ("WINDOW 8 STEP (4 / 2)", []), ("WINDOW U STEP (1 / 0)", []),
        ):
            with self.subTest(grid=grid):
                self.operation(grid)
                self.assertEqual(self.findings(grid), [("semantic.density."+code, text) for code,text in expected])

    def test_output_is_literal_and_only_is_exclusive(self):
        tail = 'BACKUP PRINT Logs/Run-A.txt RDB "Case.Out"'
        print_, db = self.operation("WINDOW 8 STEP 2 "+tail).modifiers[-2:]
        self.assertEqual((print_.kind, print_.destination, db.kind, db.destination),
                         ("PRINT", "Logs/Run-A.txt", "RDB", "Case.Out"))
        self.assertFalse(self.findings(tail))
        for first, second in (('PRINT ONLY "PIPE inert"', "RDB Mix.Db"), ("RDB ONLY Run.Db", "PRINT Log.Txt"),
                              ("PRINT Log.Txt", "RDB ONLY Run.Db")):
            self.operation(first+" "+second)
            self.assertEqual(self.findings(first+" "+second), [("semantic.density.output", second)])

    def test_newlines_headers_and_recovery(self):
        op = self.operation("WINDOW\n12\nSTEP 3\nRDB\nMixed.Db")
        self.assertEqual([m.kind for m in op.modifiers], ["WINDOW", "STEP", "RDB"])
        for head in ("WINDOW", "STEP", "PRINT", "RDB ONLY"):
            for next_unit in ("AFTER = COPY M", "AFTER { COPY M }"):
                with self.subTest(head=head, tail=next_unit):
                    source = self.prefix+"DENSITY M > 0 "+head+"\n"+next_unit
                    with self.assertRaises(ParseError):
                        parse(source, strict=True)
                    stmts = parse(source).statements
                    self.assertIsInstance(stmts[-2], ast.ErrorNode)
                    self.assertEqual(stmts[-1].name, "AFTER")
        source = self.prefix+"DENSITY M > 0 WINDOW 4\nSTEP = COPY M"
        self.assertEqual(parse(source, strict=True).statements[-1].name, "STEP")


class DensityFormulas(CrossParserChecks):
    prefix = "LAYER Metal 1\nLAYER Other 2\nVARIABLE K 3\n"

    def test_formula_positions_roles_and_ranges(self):
        formula = "[ MAX(AREA(Metal), K) /\n AREA() ]"
        for tail in (formula+" > 0 WINDOW 4", "> 0 "+formula+" WINDOW 4",
                     "> 0 WINDOW 4\n"+formula, "\n"+formula+"\n> 0 WINDOW 4"):
            src = self.prefix+"Out = DENSITY Metal "+tail+"\nNext = COPY Metal"
            with self.subTest(tail=tail):
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[-1].name, "NEXT")
                op = tree.statements[-2].expression
                self.assertEqual([a.name for a in op.operands], ["METAL"])
                self.assertEqual([c.op for c in op.constraints], [">"])
                bracket, = (m for m in op.modifiers if isinstance(m, ast.BracketExpr))
                self.assertEqual(bracket.source_text, formula)
                value, = bracket.items
                self.assertEqual((value.op, value.left.name, value.right.name, value.right.args), ("/", "MAX", "AREA", []))
                tags = annotate_expression_contexts(tree)
                self.assertIn(LAYER_EXPRESSION, tags.get(value.left.args[0].args[0]))
                self.assertIn(SCALAR_EXPRESSION, tags.get(value.left.args[1]))
                self.check(src)

    def test_formula_precedence_and_window_arithmetic(self):
        src = self.prefix+"DENSITY Metal [2 ^ 3 * 4 / 5 + !!K && ~AREA(Metal) || AREA()] > 0"
        tree, _ = self.trees(src)
        v = tree.statements[-1].modifiers[0].items[0]
        self.assertEqual((v.op, v.left.op, v.left.right.op, v.left.left.op), ("||", "&&", "~", "+"))
        x = v.left.left
        self.assertEqual((x.left.op, x.left.left.op, x.left.left.left.op), ("/", "*", "^"))
        self.assertEqual((x.right.op, x.right.operand.op), ("!", "!"))
        self.check(src)
        self.check(self.prefix+"DENSITY Metal [AREA(Metal) / 0] > 0")

    def test_function_contracts_and_input_membership(self):
        cases = []
        for tail, kind, site in (
            ("[]", "formula", "[]"), ("[1] [2]", "formula", "[2]"),
            ("[AREA(Other)]", "input", "Other"), ("[AREA(Metal + Other)]", "input", "Metal + Other"),
            ("[AREA(Metal, Other)]", "arity", "AREA(Metal, Other)"),
            ("[AREA(Metal)] INSIDE OF LAYER Other", None, ""),
            ("[AREA(metal)] INSIDE OF LAYER Metal", "input", "metal"),
            ("[COUNT(Metal)]", "function", "COUNT(Metal)"),
            ('[AREA("Metal")]', None, ""), ("[AREA()]", None, ""),
        ):
            src = self.prefix+"DENSITY Metal > 0 "+tail
            pos = src.rindex(site)
            cases.append((src, [("semantic.density."+kind, "error", pos, pos+len(site))] if kind else []))
        for name in ("SQRT", "EXP", "LOG", "SIN", "COS", "TAN", "MIN", "MAX"):
            for n in range(4):
                call = name+"("+", ".join(["K"]*n)+")"
                src = self.prefix+"DENSITY Metal ["+call+"] > 0"
                pos = src.index(call)
                valid = n == (2 if name in {"MIN", "MAX"} else 1)
                cases.append((src, [] if valid else [("semantic.density.arity", "error", pos, pos+len(call))]))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_boundary_from_reachable_macro_actual(self):
        macro = "DMACRO Boundary P { INSIDE OF LAYER P }\nDMACRO Relay X { CMACRO Boundary X }\n"
        op = "DENSITY Metal [AREA(metal)] > 0 CMACRO Relay "
        self.check(self.prefix+macro+op+"Other")
        self.check(self.prefix+macro+op+"Metal", "semantic.density.input", "metal")
        fixed = macro.replace("CMACRO Boundary X", "CMACRO Boundary Metal")
        self.check(self.prefix+fixed+op+"Other", "semantic.density.input", "metal")
        self.check(self.prefix+fixed.replace("Boundary Metal", "Boundary Other")+op+"Metal")
        macro = "DMACRO Boundary P {\n#IFDEF A\nINSIDE OF LAYER P\n#ELSE\nINSIDE OF LAYER Other\n#ENDIF\n}\n"
        src = self.prefix+macro+op.replace("Relay", "Boundary")+"Metal"
        self.check(src, "semantic.density.input", "metal", strict=False, severity="warning")
        self.check(src, "semantic.density.input", "metal")

    def test_malformed_formula_keeps_the_next_definition(self):
        for bad in ("[AREA(Metal)+]", "[AREA(Metal)", "[SQRT(,)]", "[1 2]"):
            src = self.prefix+"DENSITY Metal "+bad+" > 0\nNext = COPY Metal"
            with self.subTest(bad=bad):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                op, following = parse(src).statements[-2:]
                self.assertIsInstance(op, ast.ErrorNode)
                self.assertEqual(following.name, "NEXT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast"))["statements"][-1]["name"], "NEXT")


class DensityConvolve(CrossParserChecks):
    pre = "LAYER Metal 1\nLAYER Other 2\n"
    head = "Out = DENSITY CONVOLVE "

    def test_named_and_inline_files_are_not_layer_references(self):
        for target in ("MiXeD", '"Block-One"', "[\n // kernel\n SCALE 1 GAUSS 2\n]",
                       "[\n SCALE 1 GAUSS 2\n <SVRFSTART>\n Local = DENSITY Metal [AREA()] > 0\n <SVRFEND>\n]"):
            with self.subTest(target=target):
                src = self.pre+self.head+"Metal [1-AREA(Metal)/AREA()] > 0 WINDOW 8\n FILE "+target+"\nNext = COPY Metal"
                tree, _ = self.trees(src)
                op = tree.statements[-2].expression
                self.assertEqual(op.op, "DENSITY CONVOLVE")
                self.assertEqual([v.name for v in op.operands], ["METAL"])
                formula, grid, dest = op.modifiers
                self.assertIsInstance(formula, ast.BracketExpr)
                self.assertEqual([v.value for v in grid.values], [8])
                self.assertIsInstance(dest, ast.DensityFile)
                self.assertEqual(dest.source_text, "FILE "+target)
                if target.startswith("["):
                    self.assertEqual((dest.parameter_block, dest.inline_text), (None, target))
                else:
                    self.assertEqual((dest.parameter_block, dest.inline_text), (target.strip('"'), None))
                self.check(src)

    def test_marker_does_not_supply_area(self):
        post = " > 0 FILE [\n SCALE 1 GAUSS 2\n fill_layer 8\n]"
        for name in ("Metal", "other"):
            src = self.pre+self.head+"Metal Other [AREA("+name+")]"+post
            self.trees(src)
            self.check(src, "semantic.density.input" if name == "other" else None, name)

    def test_convolution_contracts(self):
        for tail, code, site in (
            ("Metal > 0", "file", "DENSITY CONVOLVE Metal > 0"),
            ("Metal > 0 FILE F FILE G", "file", "FILE G"),
            ("Metal Other Metal > 0 FILE F", "layers", "Metal"),
            ("Metal > 0 WINDOW 12 3 FILE F", "axes", "3"),
            ("Metal > 0 WINDOW 12 STEP 4 FILE F", "option", "STEP 4"),
            ("Metal > 0 BACKUP FILE F", "option", "BACKUP"),
            ("Metal > 0 RDB report.db FILE F", "option", "RDB report.db"),
            ("Metal [SQRT(2)] > 0 FILE F", "function", "SQRT(2)"),
            ("Metal [2^3] > 0 FILE F", "operator", "2^3"),
            ("Metal [] > 0 FILE F", "formula", "[]"),
            ("Metal > 0 GRADIENT > 1 CORNER FILE F", None, ""),
            ("Metal > 0 WRAP WINDOW 8 INSIDE OF 0 0 4 4 PRINT ONLY Mixed.db FILE F", None, ""),
        ):
            with self.subTest(tail=tail):
                src = self.pre+self.head+tail
                self.trees(src)
                self.check(src, "semantic.density."+code if code else None, site)

    def test_invalid_file_or_constraint_recovers_at_assignment(self):
        for bad in ("FILE F", "> 0 FILE", "> 0 FILE []", "> 0 FILE [ SCALE 1 GAUSS 2 ]", "> 0 FILE [\n SCALE 1 GAUSS 2",
                    "> 0 FILE [\n SCALE 1 GAUSS 2 ]", "> 0 WINDOW FILE F", "> 0 FILE WINDOW 2"):
            src = self.pre+self.head+"Metal "+bad+"\nNext = COPY Metal"
            with self.subTest(bad=bad):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.assertEqual(parse(src).statements[-1].name, "NEXT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast"))["statements"][-1]["name"], "NEXT")
