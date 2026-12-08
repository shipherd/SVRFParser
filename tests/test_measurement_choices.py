"""Conditional table clauses: branch ownership, reachability, ranges and recovery."""
import itertools
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


DECL = "LAYER W 1\nLAYER B 2\nVARIABLE Delta 3\n"
HEAD = "DFM MEASURE W"


class MeasurementChoiceTests(unittest.TestCase):
    def read(self, s):
        p = parse(s, strict=True)
        self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p), strict=True)))
        return p

    def test_ownership_in_rule_assignment_macro_and_group(self):
        text = (HEAD+' WIDTH < 4\n#IFDEF OPT\n#IFNDEF BASIC\n'
                'RDB ONLY "Mixed.rpt" WINDOW Delta 2 INSIDE OF LAYER B\n'
                '#ELSE\nRDB short.rpt MAXIMUM ALL\n#ENDIF\n#ELSE\nSPACE < .4\n#ENDIF')
        for prefix, suffix in (("Result = (", "\n) AND B"), ("Check {\n", "\nCOPY W\n}"),
                               ("DMACRO Run X Y {\nY = ", "\n}"), ("#IFDEF RUN\nResult = ", "\n#ENDIF")):
            with self.subTest(prefix=prefix):
                s = DECL+prefix+text+suffix+"\nNext { COPY B }"
                p = self.read(s)
                self.assertEqual(p.statements[-1].start_offset, s.index("Next {"))
                owner = p.statements[-2]
                if isinstance(owner, ast.DMacro):
                    op = owner.body[0].expression
                elif isinstance(owner, ast.IfDef):
                    op = owner.then_body[0].expression
                elif isinstance(owner, ast.RuleCheckBlock):
                    op, following = owner.body
                    self.assertEqual(following.op, "COPY")
                else:
                    op = owner.expression.left
                self.assertEqual(op.source_text, "("+text+"\n)" if prefix.endswith("(") else text)
                width, control = op.modifiers
                self.assertEqual((width.kind, control.name, control.else_body[0].kind), ("WIDTH", "OPT", "SPACE"))
                inner, = control.then_body
                self.assertTrue(inner.negated)
                self.assertEqual(inner.name, "BASIC")
                report, = inner.then_body
                file, grid, restriction = report.arguments
                self.assertEqual((report.kind, file.value, file.source_text), ("RDB ONLY", "Mixed.rpt", '"Mixed.rpt"'))
                self.assertEqual((grid.kind, grid.values[0].name, grid.values[1].value), ("WINDOW", "DELTA", 2))
                self.assertEqual((restriction.kind, restriction.arguments[0].name), ("INSIDE OF LAYER", "B"))
                self.assertEqual(inner.else_body[0].source_text, "RDB short.rpt MAXIMUM ALL")
                self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_configurations_against_flattened_rows(self):
        configs = list(itertools.product((False,True), repeat=2))
        for second, first_report, second_report, base in itertools.product(
                ("#IFDEF X", "#IFNDEF X", "#IFDEF Y"), (False,True), (False,True), (False,True)):
            with self.subTest(second=second, outputs=(first_report, second_report), base=base):
                s = DECL+"Out = "+HEAD+(" SPACE < .5" if base else "")
                start = s.index(HEAD)
                sites = []
                for i,(control,report) in enumerate((("#IFDEF X",first_report),(second,second_report)),1):
                    s += "\n"+control+"\n"
                    value = f"RDB f{i}.rpt" if report else f"WIDTH < {i}"
                    pos = len(s)
                    s += value
                    sites.append((report, pos, len(s)))
                    s += "\n#ENDIF"
                end = len(s)
                s += "\nNext { COPY W }"
                tree = self.read(s)
                op = tree.statements[-2].expression
                controls = [m for m in op.modifiers if isinstance(m, ast.IfDef)]
                self.assertEqual([(m.then_body[0].start_offset,m.then_body[0].end_offset) for m in controls],
                                 [(a,b) for _,a,b in sites])
                seen_rows, expected = [], set()
                for x,y in configs:
                    flags = (x, {"#IFDEF X":x, "#IFNDEF X":not x, "#IFDEF Y":y}[second])
                    printed = []
                    rows, output = int(base), False
                    for enabled,(report,a,b),control in zip(flags,sites,controls):
                        if not enabled:
                            continue
                        printed.append(control.then_body[0])
                        if output:
                            code = "report_count" if report else "row_order"
                            expected.add(("semantic.measure."+code, "error", a, b))
                        output |= report
                        rows += not report
                    self.assertEqual(sum(m.kind in {"WIDTH","SPACE"} for m in printed)+int(base), rows)
                    seen_rows.append(bool(rows))
                if not any(seen_rows):
                    expected.add(("semantic.measure.rows","error",start,end))
                elif not all(seen_rows):
                    expected.add(("semantic.measure.conditional_rows","warning",start,end))
                for strict in (False,True):
                    ds = validate_svrf(s,strict=strict,follow_includes=False).diagnostics
                    self.assertCountEqual([(d.code,d.severity,d.start_offset,d.end_offset) for d in ds],
                                          [(c,"error" if strict else level,a,b) for c,level,a,b in expected])

    def test_predicates_references_and_limits(self):
        valid = ("#IFDEF Mode high\nRDB first.rpt\n#ENDIF\n"
                 "#IFDEF Mode low\nRDB other.rpt\n#ENDIF\n"
                 "#IFDEF Mode\n#IFNDEF Mode\nRDB impossible.rpt STEP Ghost\n#ENDIF\n#ENDIF")
        src = DECL+"O = "+HEAD+" SPACE < 2\n"+valid
        self.read(src)
        self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)
        cases = [
            (HEAD+" WIDTH < 2", "#IFDEF_EXP OPT yes", "RDB f MAXIMUM 0", "semantic.measure.maximum", "0"),
            (HEAD+" WIDTH < 2", "#IFDEF OPT", "RDB f WINDOW Delta BY CELL", "semantic.measure.partition", "BY CELL"),
            (HEAD+" WIDTH < 2", "#IFDEF OPT", "RDB f INSIDE OF LAYER MissingLayer", "semantic.reference.undefined", "MissingLayer"),
            (HEAD+" WIDTH < 2", "#IFDEF OPT", "RDB f MAXIMUM MissingLimit", "semantic.reference.scalar_undefined", "MissingLimit"),
            ("TDDRC W SPACE < 1", "#IFDEF OPT", "RDB bad.rpt", "semantic.measure.report", "RDB bad.rpt"),
            ("TDDRC W SPACE < 1", "#IFDEF OPT", "SPACE < 9 EXCLUDE SHIELDED 8", "semantic.measure.shield", "8"),
        ]
        for head,guard,clause,code,site in cases:
            with self.subTest(clause=clause):
                s = DECL+"R {\n"+head+"\n"+guard+"\n"+clause+"\n#ENDIF\nCOPY B\n}"
                self.read(s)
                d, = validate_svrf(s, strict=True, follow_includes=False).diagnostics
                self.assertEqual((d.code,s[d.start_offset:d.end_offset]), (code,site))

    def test_row_and_report_options_against_boolean_configurations(self):
        cases = (
            ("RDB", "WINDOW 4", "STEP Delta", "window"),
            ("RDB", "WINDOW 4", "BY CELL NOPSEUDO", "partition"),
            ("RDB", "INSIDE OF LAYER B", "BY CELL", "partition"),
            ("RDB", "INSIDE OF EXTENT", "INSIDE OF LAYER B", "report_option"),
            ("RDB", "MAXIMUM ALL", "MAXIMUM 3", "report_option"),
            ("SPACE", "OPPOSITE EXTENDED Delta", "SQUARE", "row_duplicate"),
            ("SPACE", "WIDTH1 <= 2", "WIDTH1 < Delta", "row_duplicate"),
        )
        configs = tuple(itertools.product((False, True), repeat=2))
        for second in ("#IFDEF X", "#IFNDEF X", "#IFDEF Y"):
            for kind, first, last, check in cases:
                with self.subTest(second=second, fields=(first, last)):
                    table = HEAD + " SPACE < 1" + (' RDB "Mixed.Out"' if kind == "RDB" else "")
                    text = table + "\n#IFDEF X\n" + first + "\n#ENDIF\n" + second + "\n" + last + "\n#ENDIF"
                    s = DECL + "O = (" + text + "\n) AND B\nNext { COPY W }"
                    op = self.read(s).statements[-2].expression.left
                    clause = op.modifiers[-1]
                    self.assertEqual(clause.kind, kind)
                    if kind == "RDB":
                        self.assertEqual(clause.arguments[0].value, "Mixed.Out")
                    left, right = (c.then_body[0] for c in clause.arguments[-2:])
                    self.assertEqual((left.source_text, right.source_text), (first, last))
                    site = s.index(last, left.end_offset)
                    self.assertEqual((right.start_offset, right.end_offset), (site, site + len(last)))
                    # In every configuration enabling the second option, is the first also enabled?
                    active = [x for x, y in configs
                              if {"#IFDEF X": x, "#IFNDEF X": not x, "#IFDEF Y": y}[second]]
                    code, level = None, "error"
                    if check == "window" and not all(active):
                        code = "conditional_window" if any(active) else "window"
                        level = "warning" if any(active) else "error"
                    elif check != "window" and any(active):
                        code = check
                    for strict in (False, True):
                        ds = validate_svrf(s, strict=strict, follow_includes=False).diagnostics
                        expected = [] if code is None else [("semantic.measure." + code,
                                    "error" if strict else level, site, site + len(last))]
                        self.assertEqual([(d.code, d.severity, d.start_offset, d.end_offset) for d in ds], expected)

    def test_guarded_option_context_and_dead_branch(self):
        cases = (
            (HEAD + " WIDTH < 2", "WIDTH1 <= 2", "semantic.measure.row_option", "WIDTH1 <= 2"),
            ("TDDRC W SPACE < 1", "EXCLUDE SHIELDED 6", "semantic.measure.shield", "6"),
            (HEAD + " WIDTH < 2 RDB f", "MAXIMUM Ghost", "semantic.reference.scalar_undefined", "Ghost"),
            (HEAD + " WIDTH < 2 RDB f", "INSIDE OF LAYER Miss", "semantic.reference.undefined", "Miss"),
        )
        for table, option, code, needle in cases:
            with self.subTest(table=table, option=option):
                s = DECL + "O = " + table + "\n#IFDEF X\n" + option + "\n#ENDIF"
                self.read(s)
                d, = validate_svrf(s, strict=True, follow_includes=False).diagnostics
                self.assertEqual((d.code, s[d.start_offset:d.end_offset]), (code, needle))
        s = (DECL + "O = " + HEAD + ' SPACE < 1\n#IFDEF X\nRDB "Mixed.Out"\n#IFNDEF X\n'
             "MAXIMUM Ghost\nINSIDE OF LAYER Miss\nSTEP Ghost\n#ENDIF\n#ENDIF\nNext { COPY B }")
        nested = self.read(s).statements[-2].expression.modifiers[-1].then_body[0].arguments[-1]
        self.assertEqual([f.kind for f in nested.then_body], ["MAXIMUM", "INSIDE OF LAYER", "STEP"])
        self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_nested_option_recovery_at_the_owned_directive(self):
        s = (DECL + "O = " + HEAD + ' SPACE < 1 RDB "Mixed.Out"\n#IFDEF X\n#IFDEF Y\n'
             'WINDOW "bad"\n#ENDIF\n#ELSE\nNOEMPTY\n#ENDIF\nNext { COPY W }')
        with self.assertRaisesRegex(ParseError, "WINDOW requires a dimension"):
            parse(s, strict=True)
        error, following = parse(s).statements[-2:]
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.start_offset, error.end_offset, following.start_offset),
                         (s.index("O ="), s.index("\nNext"), s.index("Next")))

    def test_mixed_empty_and_named_blocks_stay_outside(self):
        for body in ('RDB::Check { COPY W }', 'WIDTH = COPY W', 'COPY W', '', '#DEFINE USE_IT',
                     'RDB "first.rpt"\nCOPY W', 'RDB ONLY\nCOPY W', 'WIDTH W < 2',
                     'RDB "first.rpt"\n#ELSE\nCOPY W'):
            with self.subTest(body=body):
                s = DECL+"O = "+HEAD+" WIDTH < 1\n#IFDEF OPT\n"+body+"\n#ENDIF\nNext { COPY W }"
                a, ctrl, following = self.read(s).statements[-3:]
                self.assertEqual(a.expression.source_text, HEAD+" WIDTH < 1")
                self.assertIsInstance(ctrl, ast.IfDef)
                self.assertEqual(following.start_offset, s.index("Next {"))

    def test_recovery_keeps_error_site_and_next_rule(self):
        for bad in ("RDB ONLY", "RDB out MAXIMUM", "SPACE <", "WIDTH < 2 WIDTH1 >= 1",
                    "RDB out MAXIMUM ALL MAXIMUM 4", 'RDB out WINDOW "not numeric"'):
            with self.subTest(bad=bad):
                s = DECL+"O = "+HEAD+" SPACE < .2\n#IFDEF OPT\n"+bad+"\n#ELSE\nRDB ok\n#ENDIF"
                end = len(s)
                s += "\nNext { COPY W }"
                with self.assertRaises(ParseError):
                    parse(s, strict=True)
                error, following = parse(s).statements[-2:]
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.start_offset,error.end_offset,following.start_offset), (s.index("O ="),end,end+1))
