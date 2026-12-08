"""Documented DENSITY grid expressions and literal output targets."""
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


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
