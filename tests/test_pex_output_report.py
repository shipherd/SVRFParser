"""Standalone PEX report operands, naming requirements and head boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_output_report, typed_directives
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX REPORT"
COUPLING = HEAD + " COUPLING CAPACITANCE"
PRIMARY = "SOURCE PRIMARY CoreA"
SOURCE = "PEX REPORT Results.Rpt SOURCENAMES"
LAYOUT = "PEX REPORT Results.Rpt LAYOUTNAMES"
NEEDS_SOURCE = "semantic.pex.report_source"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class PexOutputReportTests(CrossParserChecks):
    def test_coupling_options_and_scalar_spans(self):
        for path in ("Caps.Rpt", '"Out A"', "Number/Out"):
            with self.subTest(path=path):
                parts = ["NUMBER (2+3)", "SPLIT_NET", "THRESHOLD .125", "LAYOUT"]
                row = COUPLING + " " + path + "\n " + "\n ".join(parts)
                src = LAYOUT + "\n" + row
                tree, _ = self.trees(src)
                self.check(src)
                standalone, report = tree.statements
                self.assertEqual((standalone.source_text, report.source_text), (LAYOUT, row))
                self.assertEqual(report.keywords, COUPLING.split())
                name, *options = report.arguments
                self.assertIsInstance(name, ast.StringLiteral if path.startswith('"') else ast.TraceName)
                self.assertEqual(name.source_text, path)
                for option, text in zip(options, parts, strict=True):
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.source_text), (text.split()[0], text))
                    start = src.index(text, report.start_offset)
                    self.assertEqual((option.start_offset, option.end_offset), (start, start + len(text)))
                    self.assertEqual([v.source_text for v in option.arguments], text.split()[1:])

    def test_coupling_number_and_threshold(self):
        for fields in ("", " NUMBER 0", " NUMBER 2000000000", " NUMBER MaxItems",
                       " SPLIT_NET", " THRESHOLD (MaxItems - 3) / 7 SOURCE"):
            with self.subTest(fields=fields):
                src = "VARIABLE MaxItems 4\n" + COUPLING + " Out" + fields
                self.trees(src)
                self.check(src)
        self.check(COUPLING, MISSING, COUPLING)
        self.check(COUPLING + ' ""', "semantic.directive.invalid_value", '""')
        for value in ("-2", ".5", "2000000001", "(5 / 2)"):
            self.check(COUPLING + " Out NUMBER " + value, "semantic.directive.invalid_value", value)
        for key in ("NUMBER", "THRESHOLD"):
            self.check(COUPLING + " Out " + key + " Missing", "semantic.reference.scalar_undefined", "Missing")
            self.check(COUPLING + " Out " + key + " (1 / 0)", "semantic.numeric.domain", "(1 / 0)")

    def test_report_numeric_range_is_not_an_unknown_variable(self):
        for prefix in (COUPLING + " Out THRESHOLD", "PEX REPORT NETSUMMARY Out SCALE", "PEX NETLIST LINEWRAP"):
            for expr in ("+1e999", "1e500 * 0", "1e300 * 1e300", "2 ^ -2000"):
                with self.subTest(prefix=prefix, expr=expr):
                    self.check(prefix + " " + expr, "semantic.directive.invalid_value", expr)
            self.check(prefix + " Missing * 2", "semantic.reference.scalar_undefined", "Missing")
            self.check(prefix + " (2 / 0)", "semantic.numeric.domain", "(2 / 0)")

    def test_coupling_command_boundaries(self):
        for tail in ("SOURCE PATH Model.Spi", "LAYOUT PRIMARY Core", "THRESHOLD = COPY 2",
                     "SPLIT_NET::Key = COPY 3", "LAYOUT = COPY 4", "SOURCE::Bus = COPY 1"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    row = COUPLING + " Out NUMBER 2"
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, tail))

    def test_parenthesized_arithmetic_is_not_a_layer_statement(self):
        for tail in ("(1) + 3", "(1) BY 3"):
            self.check(LAYOUT + "\n" + tail, SYNTAX, "(")

    def test_optional_name_before_reserved_rhs(self):
        for suffix in ("YES", "DSPF"):
            row = "PEX NETLIST Out DSPF SOURCENAMES ChipA"
            tail = "AND " + suffix
            tree, _ = self.trees(row + " " + tail)
            self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_missing_limit_preserves_postfix_selection(self):
        for name in ("LINEWRAP", "NODE PREFIX", "CAPACITANCE UNIT"):
            row = "PEX NETLIST " + name
            for tail in ('1 NET "p"', "1 WITH WIDTH < 5"):
                with self.subTest(name=name, tail=tail):
                    src = row + "\n" + tail
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])
                    self.check(src, MISSING, row)

    def test_coupling_bad_options(self):
        for fields, site in (("NUMBER", "NUMBER"), ("NUMBER THRESHOLD 5", "NUMBER"),
                             ("THRESHOLD .1 NUMBER 2", "NUMBER"), ("NUMBER 4 NUMBER 8", "NUMBER"),
                             ("SPLIT_NET SPLIT_NET", "SPLIT_NET"), ("THRESHOLD 1 THRESHOLD 2", "THRESHOLD"),
                             ("SOURCE LAYOUT", "LAYOUT"), ("SOURCE SOURCE", "SOURCE")):
            with self.subTest(fields=fields):
                self.check(COUPLING + " Out " + fields, SYNTAX, site)

    def test_literal_paths_and_selectors(self):
        self.assertEqual(pex_output_report.HEADS, {("PEX", "REPORT"), ("PEX", "REPORT", "COUPLING", "CAPACITANCE")})
        for raw in ('"Run A/Mixed.Rpt"', '"SOURCENAMES"', '"OPENS"', "Reports/Run-5.Rpt.gz",
                    "${OUT}/Diag/BatchA.Rpt", "Layer/Data", "layoutNames::Out", "SourceNames-log",
                    "FS3::Log", "NetSummary:Daily", "Opens/BatchA", "Shorts-Run", "Point2Point.Report"):
            for mode in ("LayoutNames", "sourceNames"):
                with self.subTest(path=raw, mode=mode):
                    prefix = PRIMARY + "\n" if mode.upper() == "SOURCENAMES" else ""
                    start = "pEx\nrePort // file\r\n  "
                    row = start + raw + "\n " + mode
                    src = prefix + row
                    tree, _ = self.trees(src)
                    self.check(src)
                    node = tree.statements[-1]
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (len(prefix), len(src)))
                    name, selector = node.arguments
                    first = len(prefix + start)
                    self.assertEqual((name.start_offset, name.end_offset), (first, first + len(raw)))
                    self.assertEqual(name.source_text, raw)
                    if raw.startswith('"'):
                        self.assertIsInstance(name, ast.StringLiteral)
                        self.assertEqual(name.value, raw[1:-1])
                    else:
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertEqual(name.name, raw)
                    self.assertIsInstance(selector, ast.GeometryOption)
                    self.assertEqual((selector.kind, selector.arguments), (mode.upper(), []))
                    self.assertEqual((selector.start_offset, selector.end_offset), (len(src) - len(mode), len(src)))

    def test_longer_commands_keep_their_own_fields(self):
        for tail in ('FS3 "Out.Fs"', "NETSUMMARY Totals.Rpt", "POINT2POINT Pairs.Res SOURCENAMES",
                     "OPENS Open.Rpt", "SHORTS Short.Rpt"):
            with self.subTest(tail=tail):
                row = HEAD + " " + tail
                src = LAYOUT + "\n" + row
                tree, _ = self.trees(src)
                self.check(src)
                standalone, subcommand = tree.statements
                self.assertEqual((standalone.source_text, subcommand.source_text), (LAYOUT, row))
                family = typed_directives.family_for(tuple(subcommand.keywords), subcommand.arguments)
                word, path, *_ = tail.split()
                if word == "FS3":
                    self.assertEqual(subcommand.keywords, HEAD.split())
                    self.assertEqual(subcommand.arguments[0], word)
                    self.assertIsNone(family)
                else:
                    self.assertEqual(subcommand.keywords, [*HEAD.split(), word])
                    self.assertIsNotNone(family)
                    self.assertIsInstance(subcommand.arguments[0], ast.TraceName)
                    self.assertEqual(subcommand.arguments[0].name, path)

    def test_source_primary_in_either_order_and_conditional_paths(self):
        for src in (PRIMARY + "\n" + SOURCE, SOURCE + " " + PRIMARY,
                    "#IFDEF USED\n" + SOURCE + "\n" + PRIMARY + "\n#ENDIF",
                    "#IFDEF USED\n" + PRIMARY + "\n#ELSE\nSOURCE PRIMARY CoreB\n#ENDIF\n" + SOURCE):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src)
        for other in ("", "LAYOUT PRIMARY CoreA", "SOURCE PATH Model.Spi", "SOURCE PRIMARY", 'SOURCE PRIMARY ""'):
            self.check(other + "\n" + SOURCE, NEEDS_SOURCE, "SOURCENAMES")
        self.check("#IFDEF USED\n" + PRIMARY + "\n#ELSE\n" + SOURCE + "\n#ENDIF",
                   NEEDS_SOURCE, "SOURCENAMES", strict=False)
        partial = "#IFDEF USED\n" + PRIMARY + "\n#ENDIF\n" + SOURCE
        self.check(partial, NEEDS_SOURCE, "SOURCENAMES", strict=False, severity="warning")
        self.check(partial, NEEDS_SOURCE, "SOURCENAMES")

    def test_adjacent_statements(self):
        for tail in ("LAYOUTNAMES = COPY 1", "SourceNames::Bus = COPY 2", "Opens { COPY 3 }",
                     "LAYER Kept 8", "1 AND 2", "(1) AND 2", "AND 1 2", "COPY 2", PRIMARY, LAYOUT):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    src = LAYOUT + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (LAYOUT, tail))
                    self.assertEqual((first.end_offset, second.start_offset), (len(LAYOUT), len(LAYOUT + gap)))

    def test_missing_and_empty_filename(self):
        self.check(HEAD, MISSING, HEAD)
        self.check(HEAD + ' "" LAYOUTNAMES', "semantic.directive.invalid_value", '""')
        for tail in ("Opens = COPY 1", "FS3::Name { COPY 2 }", "LAYOUTNAMES = COPY 4",
                     "LAYER Kept 8", "1 AND 2", LAYOUT):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    src = HEAD + gap + tail
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [(MISSING, "error", 0, len(HEAD))])
                    first, second = tree.statements
                    self.assertEqual((first.arguments, second.source_text), ([], tail))

    def test_selector_grammar(self):
        for fields, site in (("x.rep", ""), ("LAYOUTNAMES", "LAYOUTNAMES"), ("SOURCENAMES Out", "SOURCENAMES"),
                             ("Out UNKNOWN", "UNKNOWN"), ('Out "LAYOUTNAMES"', '"LAYOUTNAMES"'),
                             ("Out SOURCENAMES::A", "SOURCENAMES"), ("Out layoutnames/run", "layoutnames"),
                             ("Out LAYOUTNAMES\nSOURCENAMES", "SOURCENAMES"), ("Out SOURCENAMES Other", "Other"),
                             ("Out LAYOUTNAMES LAYOUTNAMES", "LAYOUTNAMES"), ("Out, LAYOUTNAMES", ",")):
            with self.subTest(fields=fields):
                self.check(HEAD + " " + fields, SYNTAX, site)

    def test_recovery_keeps_following_statement(self):
        for bad, site in (("COUPLING CAPACITANCE Out NUMBER", "NUMBER"),
                          ("COUPLING CAPACITANCE Out THRESHOLD", "THRESHOLD"),
                          ("Out", None), ("Out\nUnknown", "Unknown"), ("Out LAYOUTNAMES\nextra", "extra"),
                          ("[ Inner = COPY 2 ] LAYOUTNAMES", "["), ("Out LAYOUTNAMES\nSOURCENAMES", "SOURCENAMES"),
                          ("Lane::", "::")):
            row = HEAD + " " + bad
            for tail, kind in (("Keep = COPY 1", "LayerAssignment"), ("RC { COPY 2 }", "RuleCheckBlock"),
                               ("LAYER Track 7", "LayerDef"), ("1 AND 2", "BinaryOp"), (LAYOUT, "Directive")):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        token = site or tail.split()[0]
                        start = row.index(site) if site else len(row + gap)
                        self.check_diagnostics(src, [(SYNTAX, "error", start, start + len(token))])
                        tree, ds = parse_with_diagnostics(src)
                        diagnostic, = ds
                        self.assertEqual((diagnostic.code, diagnostic.start_offset, diagnostic.end_offset),
                                         ("parser.parse_error", start, start + len(token)))
                        roots = [tree.to_dict()]
                        if os.getenv("SVRF_NATIVE_EXE"):
                            roots.append(json.loads(self.native(src, "--ast", "--spans")))
                        for root in roots:
                            error, kept = root["statements"]
                            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(row))))
                            self.assertEqual((kept["type"], offsets(kept)), (kind, (len(row + gap), len(src))))
