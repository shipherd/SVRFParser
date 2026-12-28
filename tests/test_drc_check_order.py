"""Rule selectors, EMPTY and statement ownership for DRC check ordering."""

import json
import os

from svrf_parser import ast, drc_check_order, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.typed_directives import argument_roles
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PRIORITY = "DRC PRIORITIZE CHECK"
TERMINATE = "DRC TERMINATE EXECUTIVE CHECK"
HEADS = (PRIORITY, TERMINATE)


class DrcCheckOrderTests(CrossParserChecks):
    def test_exact_heads(self):
        for head in HEADS:
            prefix = head.removesuffix("CHECK")
            for tail in ('"CHECK" X', "CHECKS X", "CHECK::X", "CHECK:X", "CHECK-X", "CHECK*",
                         "CHECK = COPY 2", "CHECK { COPY 2 }"):
                with self.subTest(head=head, tail=tail):
                    hit = match_tokens(list(Lexer(prefix + tail).tokens()), 0)
                    self.assertTrue(hit is None or hit[0].name != head)

    def test_literal_selectors_and_positions(self):
        names = ('"Mixed Set"', "Net?AND", "Cell*Path", "?", "*", "Case-2/Sub", "003.25:1.1V",
                 "009", "LAYER::Pick", 'Empty::"Part A"', "EMPTY*", "empty?OR", '"EMPTY"', '"DRC"')
        for head in HEADS:
            for gap in (" ", " /* gap */\r\n ", " // more\n  "):
                with self.subTest(head=head, gap=gap):
                    prefix = gap.join(head.lower().split())
                    row = prefix + gap + gap.join(("eMpTy", *names))
                    src = "  " + row + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, len(row)+2))
                    roles = argument_roles(drc_check_order, tuple(node.keywords), node)
                    self.assertEqual(list(roles), [("literal", arg) for arg in node.arguments])
                    pos = 2 + len(prefix) + len(gap)
                    for i, (arg, raw) in enumerate(zip(node.arguments, ("eMpTy", *names), strict=True)):
                        self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset),
                                         (raw, pos, pos+len(raw)))
                        if head == TERMINATE and i == 0:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), ("EMPTY", []))
                        else:
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, raw.replace('"', ""))
                        pos += len(raw) + len(gap)

    def test_empty_is_only_a_complete_unquoted_option(self):
        for raw, value in (('"empty"', "empty"), ("EMPTY:Part", "EMPTY:Part"), ("EMPTY-5", "EMPTY-5"),
                           ('EMPTY /* gap */ :: "Part A"', "EMPTY::Part A"), ("EMPTY?AND", "EMPTY?AND")):
            row = TERMINATE + " " + raw
            tree, _ = self.trees(row)
            self.check(row)
            arg, = tree.statements[0].arguments
            self.assertIsInstance(arg, ast.StringLiteral)
            self.assertEqual((arg.value, arg.source_text), (value, raw))
        for prefix in ("Pick", "EMPTY", "EMPTY Pick"):
            row = TERMINATE + " " + prefix + "\nEmPtY Other"
            self.trees(row)
            self.check(row, "semantic.rule_selection.option_order", "EmPtY")

    def test_missing_and_empty_names(self):
        for row in (*HEADS, TERMINATE + " EMPTY"):
            for tail in ("", " LAYER Keep 5", "\nNext::Wire = COPY 4", " 1 AND 2", " Empty { COPY 1 }"):
                with self.subTest(row=row, tail=tail):
                    tree, _ = self.trees(row + tail)
                    self.assertEqual(tree.statements[0].source_text, row)
                    self.check(row + tail, "semantic.directive.missing_argument", row)
            self.check(row + ' ""', "semantic.rule_selection.empty_name", '""')
        row = TERMINATE + " EMPTY empty"
        self.check_diagnostics(row, [
            ("semantic.rule_selection.option_order", "error", row.index("empty"), len(row)),
            ("semantic.directive.missing_argument", "error", 0, len(row)),
        ])

    def test_repetition_and_selection_are_independent(self):
        rows = [PRIORITY + " Bundle Whole Whole", TERMINATE + " EMPTY Whole",
                TERMINATE + " Whole", PRIORITY + " Whole", TERMINATE + " EMPTY Whole"]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.assertEqual([node.source_text for node in tree.statements], rows)
            self.check(src)
            self.check("GROUP Bundle Whole\n" + src + "\nWhole { COPY 3 }")
            self.check("DRC SELECT CHECK Other\n" + src + "\nDRC UNSELECT CHECK Whole")
            self.check(src + "\nDRC RECON ADD CHECK Other")
            self.check("#IFDEF Flag\nDRC UNSELECT CHECK Whole\n#ENDIF\n" + src)
        protected = "#DECRYPT\n#IFDEF Mode\n" + rows[0] + "\n#ELSE\n" + rows[1] + "\n#ENDIF\n#ENDCRYPT"
        self.trees(protected)
        self.check(protected)

    def test_adjacent_statements(self):
        for head in HEADS:
            row = head + " Pick"
            for gap in (" ", " // end\n"):
                for tail in ("DRC SELECT CHECK Pick", "LAYER Wire 2", "Empty::Keep = COPY 1",
                             "Empty { COPY 3 }", "Probe.7:1.2V { COPY 1 }", "COPY 7",
                             "A::B AND C", "(1 AND 2) AND 3", "AND 1 2"):
                    with self.subTest(head=head, gap=gap, tail=tail):
                        tree, _ = self.trees(row + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))

    def test_malformed_field_recovery(self):
        for head in HEADS:
            for tail, site in ((" Pick,\nOther?AND", ","), (" Pick ...", "."), (" Pick::", "::"),
                               (" [inner = 1]", "["), (" (COPY 1)", "("), (' Pick::"open', '"open')):
                row = head + tail
                start = row.index(site)
                for gap, kept in (("\n", "LAYER Keep 1"), ("\n", "Next::Wire = COPY 3"),
                                  (" ", TERMINATE + " EMPTY Next")):
                    if site.startswith('"') and gap == " ":
                        continue
                    with self.subTest(row=row, kept=kept):
                        src = row + gap + kept
                        self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(site))])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, = diagnostics
                        self.assertEqual((error.code, error.start_offset, error.end_offset),
                                         ("parser.parse_error", start, start+len(site)))
                        bad, following = tree.statements
                        self.assertIsInstance(bad, ast.ErrorNode)
                        self.assertEqual((bad.source_text, following.source_text), (row, kept))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            bad, following = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((bad["type"], offsets(bad)), ("ErrorNode", (0, len(row))))
                            self.assertEqual(offsets(following), (len(row+gap), len(src)))
