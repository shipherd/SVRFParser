"""File and switch ownership for PEX open and short reports."""

from itertools import product
import json
import os
from unittest import skipUnless

from svrf_parser import ast, parse_with_diagnostics, pex_fault_reports, typed_directives
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PARENT = "PEX REPORT"
SHORTS = PARENT + " SHORTS"
OPENS = PARENT + " OPENS"
FLAGS = {SHORTS: ("MINSPACING",), OPENS: ("WEAKCONNECTIONS", "CREATESHORTS")}
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexFaultReportTests(CrossParserChecks):
    def test_switch_combinations_and_wrapped_spans(self):
        gap = " // split\r\n  "
        for head, flags in FLAGS.items():
            for modes in product((None, "yEs", "nO"), repeat=len(flags)):
                with self.subTest(head=head, modes=modes):
                    pairs = [(key.lower(), mode) for key, mode in zip(flags, modes) if mode]
                    path = '"Run B/Faults.Rpt"'
                    parts = [key + " /* mode */" + gap + mode for key, mode in pairs]
                    row = gap.join([*head.lower().split(), path, *parts])
                    src = "  " + row + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    name, *options = node.arguments
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual((name.value, name.source_text), (path[1:-1], path))
                    pos = src.index(path)
                    self.assertEqual((name.start_offset, name.end_offset), (pos, pos + len(path)))
                    fields = [("literal", name)]
                    for option, part, (key, mode) in zip(options, parts, pairs, strict=True):
                        start = src.index(part)
                        stop = start + len(part)
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.source_text), (key.upper(), part))
                        self.assertEqual((option.start_offset, option.end_offset), (start, stop))
                        switch, = option.arguments
                        self.assertIsInstance(switch, ast.GeometryOption)
                        self.assertEqual((switch.kind, switch.arguments), (mode.upper(), []))
                        self.assertEqual((switch.start_offset, switch.end_offset), (stop - len(mode), stop))
                        fields.append(("literal", switch))
                    self.assertEqual(list(pex_fault_reports.fields(node)), fields)

    def test_literal_filenames(self):
        for head, flags in FLAGS.items():
            for path in ("Layer/Run-3.Log.gz", "${REPORT_DIR}/Case.Log", "017", "Copy::Run:7",
                         flags[0].lower() + "/Daily", flags[-1] + "::Name", '"' + flags[0] + '"'):
                with self.subTest(head=head, path=path):
                    src = head + "\n  " + path + " " + flags[-1] + " NO"
                    tree, _ = self.trees(src)
                    self.check(src)
                    name, option = tree.statements[0].arguments
                    self.assertEqual((name.source_text, option.kind), (path, flags[-1]))
                    if path.startswith('"'):
                        self.assertIsInstance(name, ast.StringLiteral)
                        self.assertEqual(name.value, path[1:-1])
                    else:
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertEqual(name.name, path)

    def test_distinct_parent(self):
        self.assertEqual(pex_fault_reports.HEADS, {tuple(h.split()) for h in FLAGS})
        for path in ('"SHORTS"', "Shorts::Group", "Opens/Run", "Shorts-Run", "Opens.Log"):
            with self.subTest(path=path):
                parent = PARENT + " " + path + " LAYOUTNAMES"
                src = parent + "\n" + SHORTS + " Trip.Log " + OPENS + " Gap.Log"
                tree, _ = self.trees(src)
                self.check(src)
                basic, shorts, opens = tree.statements
                self.assertEqual((basic.keywords, basic.source_text), (PARENT.split(), parent))
                for node, head in ((shorts, SHORTS), (opens, OPENS)):
                    self.assertEqual(node.keywords, head.split())
                    self.assertIs(typed_directives.family_for(tuple(node.keywords), node.arguments), pex_fault_reports)
        for tail in ("SHORTS = COPY 1", "OPENS::Group { COPY 2 }"):
            src = PARENT + "\n" + tail
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [PARENT, tail])
            self.check(src, MISSING, PARENT)

    def test_following_statements(self):
        for head, flags in FLAGS.items():
            for row in (head, head + " Log", head + " Log " + flags[0] + " YES"):
                for gap, tail in ((" ", flags[-1] + " = COPY 1"), ("\n", flags[0] + "::Key { COPY 2 }"),
                                  (" ", flags[0] + '::"Next A" = COPY 1'), ("\n", '"Box"::"Next B" { COPY 2 }'),
                                  (" ", "1 AND 2"), ("\n", "(1) AND 2"), (" ", "AND 1 2"),
                                  (" ", "NOT INSIDE 1 2"), ("\n", "1 WITH WIDTH < 1"),
                                  ("\n", "LAYER Kept 7"), (" ", PARENT + " Other LAYOUTNAMES")):
                    with self.subTest(row=row, tail=tail):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, tail))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row + gap)))
                        self.check_diagnostics(src, [(MISSING, "error", 0, len(head))] if row == head else [])

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_copy_boundaries(self):
        for head, flags in FLAGS.items():
            for row in (head + " Log", head + " Log " + flags[0] + " YES"):
                for tail in ("1 COPY", "COPY 1"):
                    for gap in (" ", "\n"):
                        with self.subTest(row=row, tail=tail, gap=gap):
                            src = row + gap + tail
                            tree, _ = self.trees(src)
                            report, kept = tree.statements
                            self.assertEqual((report.source_text, kept.source_text), (row, tail))
                            self.check_diagnostics(src, [])

    def test_filename_diagnostics(self):
        for head, flags in FLAGS.items():
            self.check(head, MISSING, head)
            for path in ('""', "${}", '"Logs/$/File"'):
                src = head + " " + path + " " + flags[0] + " YES\nLAYER Kept 4"
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements[0].arguments), 2)
                self.check(src, INVALID, path)

    def test_bad_flags(self):
        for head, flags in FLAGS.items():
            for key in flags:
                for tail, site in ((key + " YES", key), ("Out " + key, ""), ("Out " + key + " 1", "1"),
                                   ("Out " + key + ' "NO"', '"NO"'), ("Out " + key + " YES::Flag", "YES"),
                                   ("Out " + key + "/Suffix YES", key), ('Out "' + key + '" NO', '"' + key + '"'),
                                   ("Out " + key + " NO\n" + key + " YES", key), ("Out " + key + " NO YES", "YES")):
                    with self.subTest(head=head, tail=tail):
                        self.check(head + " " + tail, SYNTAX, site)
        for head, tail, site in ((SHORTS, "WEAKCONNECTIONS YES", "WEAKCONNECTIONS"),
                                 (SHORTS, "CREATESHORTS NO", "CREATESHORTS"),
                                 (OPENS, "MINSPACING YES", "MINSPACING"),
                                 (OPENS, "CREATESHORTS NO\nWEAKCONNECTIONS YES", "WEAKCONNECTIONS"),
                                 (OPENS, "WEAKCONNECTIONS CREATESHORTS YES", "CREATESHORTS"),
                                 (OPENS, "LAYOUTNAMES", "LAYOUTNAMES")):
            self.check(head + " Out " + tail, SYNTAX, site)

    def test_malformed_recovery(self):
        for head, bad, site, gap, tail in (
            (SHORTS, "Log MINSPACING", None, " ", "YES = COPY 1"),
            (OPENS, "Log WEAKCONNECTIONS YES\nCREATESHORTS", None, "\n", "NO::Next { COPY 1 }"),
            (OPENS, "Log CREATESHORTS", None, " ", "1 AND 2"),
            (SHORTS, "Log MINSPACING", None, " ", "AND 1 2"),
            (SHORTS, "Log MINSPACING maybe", "maybe", "\n", OPENS + " Kept.Log"),
            (OPENS, "Log WEAKCONNECTIONS\nYES::", "YES", "\n", "Keep = COPY 1"),
            (SHORTS, "Log [ Inner = COPY 1 ]", "[", " ", "LAYER Kept 7"),
            (OPENS, "Log CREATESHORTS (Inner = COPY 1)", "(", " ", "Keep { COPY 1 }"),
            (SHORTS, "AreaX::", "::", "\n", "Keep = COPY 2"),
            (OPENS, "Log CREATESHORTS maybe", "maybe", " ", 'YES::"Next C" = COPY 2'),
            (OPENS, '"Unclosed', '"Unclosed', "\n", "LAYER Kept 8"),
        ):
            with self.subTest(head=head, bad=bad, tail=tail):
                row = head + " " + bad
                src = row + gap + tail
                start = row.rindex(site) if site else len(row + gap)
                stop = start + len(site or tail.split("::")[0].split()[0])
                self.check_diagnostics(src, [(SYNTAX, "error", start, stop)])
                loose = [("semantic.error_node", "error", 0, len(row)),
                         ("parser.parse_error", "warning", start, stop)]
                if tail in {"1 AND 2", "AND 1 2"}:
                    loose.append(("validation.no_svrf_constructs", "error", 0, len(src)))
                self.check_diagnostics(src, loose, strict=False)
                tree, ds = parse_with_diagnostics(src)
                diagnostic, = ds
                self.assertEqual((diagnostic.code, diagnostic.start_offset, diagnostic.end_offset),
                                 ("parser.parse_error", start, stop))
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                     [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src)))])
