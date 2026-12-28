"""RECON selectors, adjacent statements and ordinary DRC selection."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


NAMES = ("DRC RECON ADD CHECK", "DRC RECON REMOVE CHECK")
LAYERS = tuple(head + " BY LAYER" for head in NAMES)


class DrcReconTests(CrossParserChecks):
    def test_exact_heads(self):
        for head in NAMES + LAYERS:
            prefix, last = head.rsplit(" ", 1)
            for token in (f'"{last}"', last + "S", last + "::Sel", last + ":Sub", last + "-Name",
                          last + " = COPY 1", last + " { COPY 1 }"):
                with self.subTest(head=head, token=token):
                    hit = match_tokens(list(Lexer(prefix + " " + token).tokens()), 0)
                    want = head.removesuffix(" BY LAYER") if head in LAYERS else None
                    self.assertEqual(hit[0].name if hit else None, want)
        for head in NAMES:
            for suffix in ('"BY" "LAYER"', "BY LAYER::Pin", "BY LAYER-Top", "BY::Pin"):
                tree, _ = self.trees(head + " " + suffix)
                stmt, = tree.statements
                self.assertEqual(stmt.keywords, head.split())
                self.assertEqual([arg.source_text for arg in stmt.arguments], suffix.split())

    def test_check_and_group_names_are_literal(self):
        names = ('"Mixed Group"', "Match?AND", "Gate-B/Path", "003.2:1.5V", "BY::Fine",
                 '"LAYER"', '"BY"', "NODAL", "SVDB", "009")
        for head in NAMES:
            for gap in (" ", " /* wrap */\r\n "):
                with self.subTest(head=head, gap=gap):
                    row = gap.join((*head.lower().split(), *names))
                    src = "  " + row + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(row)))
                    for field, raw in zip(node.arguments, names, strict=True):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual((field.value, field.source_text), (raw.strip('"'), raw))
                        self.assertEqual((field.start_offset, field.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_original_layer_fields(self):
        prefix = "LAYER Wire 2\nLAYER Tape 3\n"
        names = ('Wire', '"Tape"', '"Future*"', 'Stack::"Inner Net"')
        for head in LAYERS:
            row = head.lower().replace(" ", "\n") + " " + "\n".join(names)
            src = prefix + row
            tree, _ = self.trees(src)
            self.check(src)
            node = tree.statements[-1]
            self.assertEqual((node.keywords, node.source_text), (head.split(), row))
            wire, tape, pattern, qualified = node.arguments
            self.assertEqual((wire.name, tape.value, pattern.value, qualified.name),
                             ("WIRE", "Tape", "Future*", "STACK::Inner Net"))
            for field, raw in zip(node.arguments, names, strict=True):
                self.assertEqual(field.source_text, raw)
                self.assertEqual((field.start_offset, field.end_offset), (src.rindex(raw), src.rindex(raw)+len(raw)))

    def test_missing_and_invalid_selectors(self):
        for head in NAMES + LAYERS:
            for tail in ("", " LAYER Keep 3", "\nNext::Wire = COPY 1", " 1 AND 2"):
                self.check(head + tail, "semantic.directive.missing_argument", head)
            self.check(head + ' "open', "validation.parse_error", '"open')
        for head in NAMES:
            self.check(head + ' Fine ""', "semantic.rule_selection.empty_name", '""')
        for head in LAYERS:
            prefix = "LAYER Wire 2\nDerived = COPY Wire\n" + head + " Wire "
            for raw in ("7", "+02", "-1", "*", "W*", '""'):
                self.check(prefix + raw, "semantic.rule_selection.layer_name", raw)
            for raw in ("Derived", '"Derived"'):
                self.check(prefix + raw, "semantic.rule_selection.original_layer", raw)
            self.check(prefix + "Absent", "semantic.reference.undefined", "Absent")

    def test_statement_boundaries(self):
        for head in NAMES + LAYERS:
            row = head + " Pick"
            for gap in (" ", " // end\n"):
                for following in ("DRC SELECT CHECK Pick", "DRC RECON REMOVE CHECK Pick", "LAYER Wire 5",
                                  "Next::Keep = COPY 1", "Next.1:0.8V { COPY 1 }", "COPY 3",
                                  "A AND B", "A::Sub AND B", "(1 AND 2) AND 3"):
                    with self.subTest(head=head, gap=gap, following=following):
                        tree, _ = self.trees(row + gap + following)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))

    def test_bad_field_recovery(self):
        for head in NAMES + LAYERS:
            for tail, token in ((" Pick,\nOther", ","), (" [name = 2]", "["), (" Pick ...", ".")):
                for gap, kept in ((" ", "Next::Keep = COPY 1"), ("\n", "LAYER Wire 2")):
                    row = head + tail
                    src = row + gap + kept
                    start = row.index(token)
                    self.check_diagnostics(src, [("validation.parse_error", "error", start, start+1)])
                    tree, diagnostics = parse_with_diagnostics(src)
                    error, = diagnostics
                    self.assertEqual((error.code, error.start_offset, error.end_offset),
                                     ("parser.parse_error", start, start+1))
                    bad, following = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, following.source_text), (row, kept))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        bad, following = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((bad["type"], offsets(bad)), ("ErrorNode", (0, len(row))))
                        self.assertEqual(offsets(following), (len(row+gap), len(src)))

    def test_detached_qualifier_after_by_layer(self):
        for head in LAYERS:
            for sep in (":", "::"):
                with self.subTest(head=head, sep=sep):
                    bad = head + " " + sep + "Bad"
                    src = bad + "\nKeep = COPY 7"
                    self.check(src, "validation.parse_error", sep)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual(len(diagnostics), 1)
                    error, kept = tree.statements
                    self.assertEqual((error.source_text, kept.name), (bad, "KEEP"))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        error, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(kept["name"], "KEEP")
                    tree, _ = self.trees(bad + " = COPY 3")
                    self.assertEqual(tree.statements[-1].name, "LAYER" + sep + "BAD")

    def test_selection_context(self):
        code = "semantic.drc_recon.not_selected"
        for head in NAMES:
            row = head + ' Pick "Mixed"'
            self.check(row + "\nDRC SELECT CHECK PICK\nDRC SELECT CHECK mixed")
            self.check("DRC SELECT CHECK Pick\n" + row, code, '"Mixed"')
            self.check(row + " DRC UNSELECT CHECK MIXED", code, '"Mixed"')
            self.check("GROUP SetA Pick Mixed\nDRC SELECT CHECK SetA\n" + row)
            self.check("DRC SELECT CHECK P* M*\n" + row)
            cond = "#IFDEF Flag\nDRC SELECT CHECK Pick\n#ENDIF\n"
            self.check(cond + row, code, '"Mixed"', strict=False, severity="warning")
            self.check(cond + "#IFNDEF Flag\n" + row + "\n#ENDIF")
        self.check("LAYER Wire 1\nDRC SELECT CHECK Pick\n" + LAYERS[0] + " Wire")
        self.check("\n".join(head + " Pick" for head in (*NAMES, *NAMES)))
