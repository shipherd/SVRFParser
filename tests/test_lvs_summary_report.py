"""LVS summary scripts and configuration; PERC uses the single-filename grammar."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


LVS = "LVS SUMMARY REPORT"
PERC = "PERC SUMMARY REPORT"
QUERY = "MASK SVDB DIRECTORY CompareDb QUERY"
SCRIPT = '[/*\nset result [list "Mixed Case" $Net]\nputs $result\n*/]'
MISSING = "semantic.lvs_summary.missing_query"
DUPLICATE = "semantic.results.duplicate"
SYNTAX = "validation.parse_error"


class SummaryReportTests(CrossParserChecks):
    def test_paths_and_spans(self):
        for raw in ('Mixed.Rpt', '$RunDir/Ab-5.rpt', '$' + '{Output}/3.Log', '../007.Sum', '007',
                    'LAYER/Detail.Rpt', 'LVS::Box', '"Two Words.Rpt"', "'REPORT'"):
            with self.subTest(path=raw):
                sep = " // wrapped\r\n "
                left = sep.join(("lVs", "Summary", "rEport", raw))
                right = sep.join(("Perc", "summary", "Report", raw))
                src = "  " + left + "\n" + right + "\n" + QUERY
                tree, _ = self.trees(src)
                self.check(src)
                lvs, perc, db = tree.statements
                self.assertEqual((lvs.keywords, perc.keywords), (LVS.split(), PERC.split()))
                self.assertEqual((lvs.source_text, perc.source_text, db.source_text), (left, right, QUERY))
                name, = lvs.arguments
                if raw[0] in "\"'":
                    expected = raw[1:-1]
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, expected)
                else:
                    expected = raw
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual(name.name, expected)
                self.assertEqual(perc.arguments, [expected])
                for field, start in ((name, src.index(raw)), (perc.argument_site(0), src.rindex(raw))):
                    self.assertEqual((field.start_offset, field.end_offset), (start, start+len(raw)))
                    self.assertEqual(field.source_text, raw)

    def test_verbatim_terminal_script(self):
        for gap, newline in (("", "\n"), (" // wrapped\r\n", "\r\n")):
            script = SCRIPT.replace("\n", newline)
            body = LVS + ' "Output Name"' + gap + script
            src = QUERY + "\n" + body + " // trailing\n" + PERC + " Result"
            tree, _ = self.trees(src)
            self.check(src)
            _, report, perc = tree.statements
            name, program = report.arguments
            self.assertIsInstance(name, ast.StringLiteral)
            self.assertEqual((name.value, name.source_text), ("Output Name", '"Output Name"'))
            self.assertIsInstance(program, ast.OperationClause)
            self.assertEqual((program.text, program.source_text), (script, script))
            self.assertEqual((program.start_offset, program.end_offset), (src.index(script), report.end_offset))
            self.assertEqual((report.source_text, perc.arguments), (body, ["Result"]))

    def test_missing_empty_and_extraneous_fields(self):
        for head in (LVS, PERC):
            self.check(head + "\nLAYER Next 17", "semantic.directive.missing_argument", head)
            self.check(head + ' ""', "semantic.directive.invalid_value", '""')
        for flag in ("APPEND", "HIER", "EXECUTED", "QUERY", "Another.Rpt"):
            with self.subTest(flag=flag):
                self.check(LVS + " First.Rpt " + flag, SYNTAX, flag)
                src = PERC + " First.Rpt " + flag
                self.check(src, "semantic.directive.argument_shape", src)
        self.check(PERC + " Out [/*\nputs ok\n*/]", SYNTAX, "[")
        self.check(LVS + " Out " + SCRIPT + "\nAPPEND", SYNTAX, "APPEND")
        self.check(LVS + ' "Unclosed', SYNTAX, '"Unclosed')

    def test_bad_scripts(self):
        for tail in ("[/*\nputs ok\n*/]", "Out []", "Out [expr 7]", "Out [/* inline */]",
                     "Out [/*\n*/]", "Out [ /*\nputs ok\n*/ ]", "Out [/*\nputs ok */]",
                     "Out [/* puts ok\n*/]", "Out [/*\nfirst\n*/ /*\nsecond\n*/]",
                     "Out [/*\nputs ok\n*/", "Out " + SCRIPT + "\n[/*\nputs more\n*/]"):
            with self.subTest(tail=tail):
                self.check(LVS + " " + tail, SYNTAX, "[")

    def test_adjacent_statements(self):
        for following in ("LAYER Next 17", "LVS REPORT UNITS YES", PERC + " Out.Rpt",
                          "QUERY = COPY 7", "LVS::Case { COPY 7 }", "1 AND Foil",
                          "Alpha AND Beta", "[PROPERTY\nA = 7\n]"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    for suffix in ("", " File.Rpt", " File.Rpt " + SCRIPT):
                        body = LVS + suffix
                        tree, _ = self.trees(body + gap + following)
                        report, other = tree.statements
                        self.assertEqual((report.source_text, other.source_text), (body, following))

    def test_recovery(self):
        for suffix in ("Out [inner = 7]", "Out [/* inline */]", "Out [unfinished",
                       "Out\nHIER APPEND", "Out " + SCRIPT + " [extra]"):
            for following in ("QUERY = COPY 7", "Kept::Rule { COPY 7 }", QUERY, "1 AND Foil"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, following=following, gap=gap):
                        body = LVS + " " + suffix
                        src = body + gap + following
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body+gap), len(src))))

    def test_requires_query_in_either_order(self):
        report = LVS + " Report.Rpt"
        self.check(PERC + " Other.Rpt")
        self.check(report, MISSING, report, strict=False)
        for flags in ("CCI", "XDB", "PINLOC XACT", "NETLIST"):
            self.check("MASK SVDB DIRECTORY DB " + flags + "\n" + report, MISSING, report)
        for src in (report + "\n" + QUERY, QUERY + " PINLOC XRC\n" + report):
            self.trees(src)
            self.check(src)

    def test_guarded_providers(self):
        report = LVS + " Trace.Rpt"
        split = "MASK SVDB DIRECTORY Out\n#IFDEF build\nQUERY\n#ELSE\nCCI\n#ENDIF\n"
        self.trees(split + report)
        self.check(split + report, MISSING, report, strict=False, severity="warning")
        self.check(split + report, MISSING, report)
        self.check(split + "#IFDEF build\n" + report + "\n#ENDIF")
        self.check(split + "#IFNDEF build\n" + report + "\n#ENDIF", MISSING, report, strict=False)
        self.check(report + "\n#IFDEF build\n" + QUERY + "\n#ELSE\n" + QUERY + "\n#ENDIF")

    def test_once_per_configuration(self):
        first, second = LVS + " First.Rpt", LVS + " Second.Rpt " + SCRIPT
        src = QUERY + "\n#IFDEF build\n" + first + "\n#ELSE\n" + second + "\n#ENDIF"
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + first, DUPLICATE, first, strict=False)
        self.check(QUERY + "\n" + first + " " + second, DUPLICATE, second)
        self.check(QUERY + "\n#IFDEF build\n" + first + "\n#ENDIF\n" + second, DUPLICATE, second,
                   strict=False, severity="warning")
