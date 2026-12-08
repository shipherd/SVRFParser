import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf, validate_svrf_file
from svrf_parser.printer import SvrfPrinter


class TracePropertyTests(unittest.TestCase):
    def test_distinct_property_and_tolerance_parameters(self):
        s = ('TRACE PROPERTY Dev(Kind) src(wire) "layout name"(Width) 0 (below) '
             'limit(above) ABSOLUTE CELL LIST groupA SCALE 2 UNITS "m V"')
        t = parse(s, strict=True)
        n, = t.statements
        self.assertEqual(n.device, "Dev(Kind)")
        self.assertEqual([f.kind for f in n.args],
                         ["SOURCE", "LAYOUT", "TOLERANCE1", "TOLERANCE2", "ABSOLUTE", "CELL LIST", "SCALE", "UNITS"])
        self.assertEqual([f.parameter.name for f in n.args[:4]], ["wire", "Width", "below", "above"])
        self.assertEqual(n.args[2].value.value, 0)
        self.assertIsInstance(n.args[3].value, ast.VarRef)
        self.assertEqual(n.args[3].value.name, "limit")
        self.assertEqual(n.args[1].value.value, "layout name")
        self.assertEqual(n.args[7].value.value, "m V")
        for f, spelling in zip(n.args[:4], ("src(wire)", '"layout name"(Width)', "0 (below)", "limit(above)")):
            self.assertEqual(s[f.start_offset:f.end_offset], spelling)
            self.assertEqual(f.parameter.source_text, f.parameter.name)
        self.assertFalse(validate_svrf(s, strict=True).diagnostics)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))

    def test_disable_string_and_computation(self):
        body = '[\n PROPERTY a b  // keep spacing\n if (a) { f("]"); g([b]); }\n]'
        s = 'TRACE PROPERTY NO\nTRACE PROPERTY X a b STRING NO CELL LIST ex\nTRACE PROPERTY Y '+body+' CELL LIST inList'
        t = parse(s, strict=True)
        off, strings, program = t.statements
        self.assertEqual((off.device, off.args), ("NO", []))
        self.assertEqual(strings.args[-1].kind, "NO CELL LIST")
        self.assertEqual((program.args[0].kind, program.args[0].value), ("COMPUTATION", body))
        self.assertIn(body, SvrfPrinter().emit(t))
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        self.assertFalse(validate_svrf(s, strict=True).diagnostics)

    def test_multiline_and_following_statement_boundaries(self):
        s = ('TRACE PROPERTY Dev\n src ( p )\n dst\n 1 (low)\n 2 (high)\n ABSOLUTE\n'
             ' CELL LIST cases\n SCALE 5 UNITS "x" GROUP g item\nA = COPY B\n')
        t = parse(s, strict=True)
        n, group, layer = t.statements
        self.assertEqual(n.args[-1].source_text, 'UNITS "x"')
        self.assertIsInstance(group, ast.Group)
        self.assertIsInstance(layer, ast.LayerAssignment)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        quoted = parse('TRACE PROPERTY X\n"TRACE" "PROPERTY"\nTRACE PROPERTY NO', strict=True)
        self.assertEqual([f.value.value for f in quoted.statements[0].args], ["TRACE","PROPERTY"])
        self.assertEqual(quoted.statements[1].device, "NO")

    def test_static_contracts_at_the_offending_field(self):
        cases = [
            ("NO other", "disabled_args", "other"),
            ("X a b 1 STRING", "string", "STRING"),
            ("X a(P) b STRING", "string", "STRING"),
            ("X a b ABSOLUTE", "absolute", "ABSOLUTE"),
            ("X a b -2", "number", "-2"),
            ("X a b 1 NO CELL LIST excluded", "no_cell", "NO CELL LIST excluded"),
            ("X a b 1 2 3", "extra", "3"),
            ('X a b SCALE 0 UNITS "V"', "number", "0"),
            ("X a b SCALE 2", "scale_units", "SCALE 2"),
            ("X a b SCALE 1 UNITS mV", "units", "mV"),
            ('X a b UNITS "V" SCALE 2', "order", "SCALE 2"),
            ("X a b CELL LIST one CELL LIST two", "duplicate", "CELL LIST two"),
            ("X [ a ] NO CELL LIST one", "computation_option", "NO CELL LIST one"),
            ("X(y) [ a ]", "computation_subtype", "[ a ]"),
        ]
        for tail, code, site in cases:
            s = "TRACE PROPERTY "+tail
            with self.subTest(tail=tail):
                ds = validate_svrf(s, strict=True).diagnostics
                self.assertIn(("semantic.trace_property."+code, site),
                              [(d.code, s[d.start_offset:d.end_offset]) for d in ds])

    def test_malformed_field_recovers_at_the_next_trace(self):
        for bad in ("X a b 2 (oops", "X a b CELL other", "X [ unclosed", "X a b UNITS", "X [ /* empty */ ]"):
            s = "TRACE PROPERTY "+bad+"\nTRACE PROPERTY NO\n"
            t, ds = parse_with_diagnostics(s)
            self.assertTrue(ds)
            self.assertIsInstance(t.statements[-1], ast.TraceProperty)
            self.assertEqual(t.statements[-1].device, "NO")

    def test_included_unit_label_diagnostic(self):
        with TemporaryDirectory() as d:
            root, child = Path(d)/"root", Path(d)/"trace"
            root.write_text('INCLUDE "trace"')
            s = "TRACE PROPERTY DeviceA a b SCALE 2 UNITS unquoted"
            child.write_text(s)
            err, = validate_svrf_file(root, strict=True, run_directory=Path(d)).errors
            self.assertEqual(err.code, "semantic.trace_property.units")
            self.assertEqual(Path(err.filename).name, "trace")
            self.assertEqual(s[err.start_offset:err.end_offset], "unquoted")
