"""Field ownership, validation and recovery for the two LVS option grammars."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


REPORT = "LVS REPORT OPTION"
NAMES = "LVS NON USER NAME"
INVALID = "semantic.directive.invalid_value"


class LvsOptionsTests(CrossParserChecks):
    def test_legacy_report_option_forms(self):
        # The legacy validator accepted these two forms. A typed directive must
        # retain NONE as a field and emit only one diagnostic for each bad form.
        for tail in ("NONE", "A B C D S EC"):
            with self.subTest(tail=tail):
                src = REPORT + " " + tail + "\n"
                self.check(src)
                self.check(src, strict=False)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, REPORT.split())
                self.assertEqual([f.kind for f in node.arguments], tail.split())
                self.assertEqual([f.source_text for f in node.arguments], tail.split())
        for tail, bad in (("NONE A", "A"), ("UNKNOWN", "UNKNOWN")):
            with self.subTest(tail=tail):
                src = REPORT + " " + tail + "\n"
                self.check(src, INVALID, bad)
                self.check(src, INVALID, bad, strict=False)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, REPORT.split())
                self.assertEqual(node.arguments[-1].source_text, bad)

    def test_report_flag_spelling_and_locations(self):
        flags = ["av", "bPe", "E1", "eErc", "lPw", "Mc", "nsc", "Pg", "SPE", "xr", "Y"]
        for gap in (" ", "/* NONE */", " // next\r\n "):
            with self.subTest(gap=gap):
                src = gap.join(["lVs", "REPORT", "option", *flags])
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, REPORT.split())
                self.assertEqual(node.source_text, src)
                start = len(gap.join(["lVs", "REPORT", "option"])) + len(gap)
                for f, spelling in zip(node.arguments, flags, strict=True):
                    self.assertIsInstance(f, ast.GeometryOption)
                    self.assertEqual((f.kind, f.arguments), (spelling.upper(), []))
                    self.assertEqual((f.start_offset, f.end_offset), (start, start + len(spelling)))
                    start += len(spelling) + len(gap)

    def test_name_patterns_preserve_case_and_quoting(self):
        patterns = ['pArA', '"tap.*(Stub|Hold)"', 'LineKey', '"PORT"', '012']
        for selector in ("Net", "iNStance", "PORT"):
            with self.subTest(selector=selector):
                src = "lvs non\nuser name /* kind */ " + selector + "\n  " + " // more\n  ".join(patterns)
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, NAMES.split())
                self.assertEqual(node.source_text, src)
                target, *fields = node.arguments
                self.assertIsInstance(target, ast.GeometryOption)
                self.assertEqual((target.kind, target.arguments, target.source_text),
                                 (selector.upper(), [], selector))
                for field, raw in zip(fields, patterns, strict=True):
                    self.assertEqual(field.source_text, raw)
                    if raw.startswith('"'):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual(field.value, raw[1:-1])
                    else:
                        self.assertIsInstance(field, ast.TraceName)
                        self.assertEqual(field.name, raw)

    def test_repeated_statements_and_none(self):
        src = "\n".join([REPORT + " nOne", REPORT + " C Y", REPORT + " C",
                         NAMES + ' NET "One"', NAMES + ' NET "Two"'])
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([s.keywords for s in tree.statements], [REPORT.split()] * 3 + [NAMES.split()] * 2)
        flag, = tree.statements[0].arguments
        self.assertIsInstance(flag, ast.GeometryOption)
        self.assertEqual((flag.kind, flag.arguments, flag.source_text), ("NONE", [], "nOne"))

    def test_statement_boundaries(self):
        prefix = "LAYER Metal 1\nLAYER Via 2\n"
        for row in (REPORT + " D MC", NAMES + ' PORT "Pad" CaseKey'):
            for tail in ("A = COPY Metal", '"NET" { COPY Via }', "Metal AND Via", "VARIABLE Count 3",
                         "PORT DEPTH ALL", "LVS REPORT MAXIMUM 42", "LVS REPORT OPTION NONE"):
                for gap in (" ", " // end\r\n"):
                    with self.subTest(row=row, following=tail, gap=gap):
                        src = prefix + row + gap + tail
                        tree, _ = self.trees(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))
                        self.check(src)

    def test_report_filename_is_not_an_option(self):
        for value in ('"OPTION"', 'OPTION-part', 'OPTION/part'):
            with self.subTest(value=value):
                src = "LVS REPORT " + value
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.arguments), (["LVS", "REPORT"], [value.strip('"')]))

    def test_invalid_values_are_located(self):
        self.check(REPORT, "semantic.directive.missing_argument", REPORT)
        for tail, site in (("NONE E1", "E1"), ("av none", "none"), ("NONE NONE", "NONE"),
                           ("A UnknownFlag R", "UnknownFlag"), ('"MC"', '"MC"')):
            with self.subTest(tail=tail):
                self.check(REPORT + " " + tail, INVALID, site)
        self.check(NAMES + ' NET Good ""', INVALID, '""')

    def test_missing_or_malformed_fields(self):
        for src, site in ((NAMES, ""), (NAMES + " PORT", ""), (NAMES + " WIRE key", "WIRE"),
                          (NAMES + ' "NET" key', '"NET"'), (NAMES + " NET tap*", "*"),
                          (REPORT + " MC,AV", ","), (REPORT + " 17", "17")):
            with self.subTest(site=site):
                self.check(src, "validation.parse_error", site)

    def test_recovery_keeps_following_declaration(self):
        following = "LAYER Keep 7"
        for bad, site in ((NAMES + " NET", "LAYER"), (NAMES + ' WIRE "Bad"', "WIRE"),
                          (NAMES + " PORT tap[2]", "["), (REPORT + " MC,AV", ",")):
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
