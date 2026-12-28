"""PERC name ownership, report option accumulation and statement recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


GROUP = "PERC GROUP"
REPORT = "PERC REPORT OPTION"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"


class PercGroupsTests(CrossParserChecks):
    def test_group_names_and_spans(self):
        fields = ["Mixed::Suite", "Layer::probe.1", "ns :: Group", '"Two Words"', "012", "Layer::probe.1"]
        for gap in (" ", " /* gap */ ", " // wrapped\r\n  "):
            with self.subTest(gap=gap):
                src = gap.join(["pErC", "group", *fields])
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, GROUP.split())
                self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                start = len(gap.join(["pErC", "group"])) + len(gap)
                for arg, raw in zip(node.arguments, fields, strict=True):
                    self.assertEqual((arg.start_offset, arg.end_offset), (start, start + len(raw)))
                    self.assertEqual(arg.source_text, raw)
                    if raw.startswith('"'):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual(arg.value, raw[1:-1])
                    else:
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, raw.replace(" ", ""))
                    start += len(raw) + len(gap)

    def test_report_options_in_order(self):
        fields = ["bX", "skip_result_property", "NO_device_Pin", "BX", "track_result_subtitle"]
        for gap in (" ", "/* option */", " // field\r\n  "):
            with self.subTest(gap=gap):
                src = gap.join(["pErc", "report", "opTion", *fields])
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, REPORT.split())
                self.assertEqual(node.source_text, src)
                start = len(gap.join(["pErc", "report", "opTion"])) + len(gap)
                for arg, raw in zip(node.arguments, fields, strict=True):
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments, arg.source_text), (raw.upper(), [], raw))
                    self.assertEqual((arg.start_offset, arg.end_offset), (start, start + len(raw)))
                    start += len(raw) + len(gap)

    def test_groups_load_and_repeated_options(self):
        rows = [GROUP + ' "SweepSet" InitTest CommonProc', GROUP + " OtherSet CommonProc",
                "PERC LOAD MyLib SELECT SweepSet OtherSet", REPORT + " PREFER_NETS_FILTER",
                REPORT + " short_nets_filter PREFER_NETS_FILTER"]
        for gap in (" ", "\n"):
            with self.subTest(gap=gap):
                src = gap.join(rows)
                tree, _ = self.trees(src)
                self.check(src)
                self.assertEqual([n.source_text for n in tree.statements], rows)
                self.assertIsInstance(tree.statements[0].arguments[0], ast.StringLiteral)
                self.assertIsInstance(tree.statements[2], ast.PercLoad)

    def test_statement_boundaries(self):
        prefix = "LAYER Metal 1\nLAYER Via 2\n"
        for row in (GROUP + " Bundle Probe", REPORT + " BX"):
            for tail in ("BX = COPY Metal", "BX::out = COPY Via", "BX { COPY Metal }",
                         '"Named Rule" { COPY Via }', "Group::Test { COPY Metal }",
                         "Metal AND Via", "VARIABLE Budget 7", "PERC REPORT MAXIMUM 9"):
                for gap in (" ", " // next\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = prefix + row + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))

    def test_report_filename_not_keyword(self):
        for raw in ('"OPTION"', "OPTION-log", "OPTION/report"):
            with self.subTest(raw=raw):
                src = "PERC REPORT " + raw
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.arguments), (["PERC", "REPORT"], [raw.strip('"')]))

    def test_missing_arguments(self):
        for row in (GROUP, GROUP + " Suite", REPORT):
            for tail in ("", " LAYER Keep 7", "\nBX = COPY 1", '\n"Kept" { COPY 1 }'):
                with self.subTest(row=row, tail=tail):
                    src = row + tail
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[0].source_text, row)
                    self.check(src, MISSING, row)
                    self.check(src, MISSING, row, strict=False)

    def test_reserved_names_only_apply_to_group(self):
        for name in ("all", "PARALLEL", "selectType", "Info", "pAttern", "Unwaivable",
                     "init", "Reduction", "XFORM", "injection", "sElect", '"Select"'):
            with self.subTest(name=name):
                self.check(f"{GROUP} {name} CheckIt", INVALID, name)
                self.check(f"{GROUP} Suite {name}")
        self.check(GROUP + " Select::Suite Init::test")

    def test_literal_names_and_report_flags(self):
        for args, bad in (('"" Probe', '""'), ('Suite ""', '""'), ("Suite Suite", "Suite"),
                          ("Suite ?Bad", "?Bad"), ("Suite ns::Bad*", "ns::Bad*"),
                          ("Suite Part?ial", "Part?ial"), ('Suite "Bad*"', '"Bad*"')):
            with self.subTest(args=args):
                src = GROUP + " " + args
                self.trees(src)
                self.check(src, INVALID, bad)
        for arg in ('"BX"', "Bogus", "NONE", "BX::unknown", "BX\n::unknown"):
            with self.subTest(arg=arg):
                src = f"{REPORT} PRINT_TVF_WARNING {arg} SKIP_WAIVED_RESULT"
                self.trees(src)
                self.check(src, INVALID, arg)
                self.check(src, INVALID, arg, strict=False)

    def test_duplicate_and_cross_role_names(self):
        for args, bad in (('"Bundle" Other', '"Bundle"'), ("More Bundle", "Bundle"),
                          ("CheckOne Probe", "CheckOne")):
            with self.subTest(args=args):
                src = f"{GROUP} Bundle CheckOne\n{GROUP} {args}"
                self.trees(src)
                self.check(src, INVALID, bad)
        self.check(f"{GROUP} Top Probe\n{GROUP} Other Probe")

    def test_conflict_warnings_and_strict_promotion(self):
        for pair in (("ALL_NET_TYPE", "no_net_type"), ("MIN_MAX_VOLTAGE_ONLY", "NO_NET_VOLTAGE")):
            for first, second in (pair, pair[::-1]):
                for gap in (" ", "\n" + REPORT + " "):
                    with self.subTest(first=first, gap=gap):
                        src = REPORT + " " + first + gap + second
                        self.trees(src)
                        self.check(src, INVALID, second, strict=False, severity="warning")
                        self.check(src, INVALID, second)

    def test_mutually_exclusive_paths(self):
        src = (f"#IFDEF Choose\n{GROUP} Suite RunA\n{REPORT} ALL_NET_TYPE\n"
               f"#ELSE\n{GROUP} Suite RunB\n{REPORT} NO_NET_TYPE\n#ENDIF")
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + GROUP + " Suite Extra", INVALID, "Suite")
        self.check(src + "\n" + REPORT + " ALL_NET_TYPE", INVALID, "ALL_NET_TYPE")

    def test_bad_fields_recover_before_declaration(self):
        following = "LAYER Keep 7"
        for bad, site in ((GROUP + " Suite Run [Extra = 2]", "["), (GROUP + " Suite Run,Other", ","),
                          (REPORT + " BX (Extra)", "("), (REPORT + " BX\n 17", "17"),
                          (REPORT + " BX,SKIP_PASSED_CELL", ",")):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + following
                    self.check(src, "validation.parse_error", site)
                    tree, warnings = parse_with_diagnostics(src)
                    warning, = warnings
                    start = src.index(site)
                    self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                     ("parser.parse_error", start, start + len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertIsInstance(kept, ast.LayerDef)
                    self.assertEqual((error.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        error, kept = native["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((kept["type"], offsets(kept)), ("LayerDef", (len(bad + gap), len(src))))

    def test_dangling_qualifier_does_not_take_next_statement(self):
        bad = GROUP + " Suite Ns::"
        following = "LAYER Keep 7"
        src = bad + "\n" + following
        self.check(src, "validation.parse_error", "::")
        tree, _ = parse_with_diagnostics(src)
        self.assertEqual([n.source_text for n in tree.statements], [bad, following])
        self.check(bad + "\nMixedProc")
