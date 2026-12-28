"""Literal SPICE names and the boundary after a parameter directive."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


IGNORE = "LVS SPICE IGNORE PARAMETER"
RENAME = "LVS SPICE RENAME PARAMETER"
CONFLICT = "semantic.lvs_spice.conflicting_rename"


class SpiceParameterEdges(CrossParserChecks):
    def assert_split(self, row, following):
        for gap in (" ", " // gap\r\n"):
            with self.subTest(row=row, following=following, gap=gap):
                src = row + gap + following
                tree, _ = self.trees(src)
                first, second = tree.statements
                self.assertEqual((first.source_text, second.source_text), (row, following))
                self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))

    def test_side_before_declaration(self):
        for side, following in (("LAYOUT", "Case = COPY 13"),
                                ("SOURCE", "Primary { COPY 13 }"),
                                ("LAYOUT", 'Path::"Out 9" = COPY 13'),
                                ("SOURCE", "Case\n::NextFlag { COPY 13 }"),
                                ("LAYOUT", "TEXT DEPTH 3")):
            self.assert_split(f"{RENAME} InTag OutTag {side}", following)
        for following in ("SOURCE CASE YES", "LAYOUT PATH 'File9'", "SOURCE PRIMARY Tile9"):
            self.assert_split(f'{RENAME} "SOURCE" "LAYOUT" LEFT', following)

    def test_literal_fields_before_operations(self):
        for row in (IGNORE + r' "Flag\"9"', RENAME + ' "RIGHT" "{"', RENAME + " InTag OutTag LEFT"):
            for following in ("AND 13 17", "13 AND 17", "Stem9 AND COPY Stem8",
                              "(13 OR 17) AND 19", "(Stem9) NOT AND Stem8"):
                self.assert_split(row, following)
        for kind in ("M", "V", "X"):
            self.assert_split(f"{RENAME} InTag OutTag {kind}", "(13 OR 17) AND 19")
        self.assert_split(f'{RENAME} InTag OutTag M ("Model 9")', "AND 13 17")

    def test_quoted_punctuation_and_following_definition(self):
        for row in (IGNORE + ''' '::' "(" "}" 'SOURCE' "AND"''',
                    RENAME + ''' 'LAYOUT' ")" X("}") SOURCE'''):
            self.assert_split(row, '"Next Flag" = COPY 13')
            self.assert_split(row, '"SOURCE"::"CASE" { COPY 17 }')
            self.check(row)

    def test_wrapped_model_with_keyword_component(self):
        row = f'{RENAME} InTag OutTag X("Scope 9"::\nLAYER)'
        self.assert_split(row, "LAYER Keep9 13")
        tree, _ = self.trees(row)
        model = tree.statements[0].arguments[2].component_subtype
        self.assertEqual(model.name, '"Scope 9"::LAYER')

    def test_line_terminated_component_round_trip(self):
        for row in (IGNORE + ' Scope9::"Flag 9\nNext9',
                    RENAME + " Scope9::'Flag 9\nOutTag LEFT",
                    RENAME + ' InTag OutTag X(Scope9::"Flag 9\n) RIGHT'):
            with self.subTest(row=row):
                self.assert_split(row, "LAYER Keep9 13")
                self.check(row)

    def test_quoted_components_in_conflicts(self):
        for first, second in (('Slot9::"Tag9" To9', "slot9::tag9 To8"),
                              ("'Slot9'::Tag9 To9", '"Slot9::Tag9" To8'),
                              ('Mark9 To9 X(Chip9::"Kind 1")', 'Mark9 To8 X("Chip9::Kind 1")'),
                              (r'Box9::"a\"b" To9', r'"Box9::a\"b" To8')):
            with self.subTest(first=first):
                src = f"{RENAME} {first}\n{RENAME} {second}"
                self.trees(src)
                self.check(src, CONFLICT, second.split()[0])
        src = (f'SOURCE CASE YES\n{RENAME} "Path9"::Key9 To9 X SOURCE\n'
               f'{RENAME} path9::Key9 To8 X SOURCE')
        self.check(src)

    def test_invalid_model_does_not_match_all_models(self):
        bad = f'{RENAME} "From9" To9 X("")'
        good = f"{RENAME} From9 To8 X(Tile9)"
        for src in (bad + "\n" + good, good + "\n" + bad):
            self.check(src, "semantic.directive.invalid_value", '""')

    def test_dangling_separator_preserves_next_statement(self):
        for bad in (IGNORE + ' "Tag9"::', RENAME + " Tag9 Site9::", RENAME + " Tag9 Site9 X(Chip9::"):
            for following in ("LAYER Keep9 13", "Next9 = COPY 13", '"Rule 9" { COPY 13 }'):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, following=following, gap=gap):
                        src = bad + gap + following
                        self.check(src, "validation.parse_error", "::")
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual(len(diagnostics), 1)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual([(n["type"], offsets(n)) for n in nodes], [
                                ("ErrorNode", (0, len(bad))),
                                (type(kept).__name__, (len(bad + gap), len(src))),
                            ])
