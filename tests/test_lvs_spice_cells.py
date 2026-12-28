"""SPICE exclusion names, MOS property roles and statement ownership."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "LVS SPICE EXCLUDE CELL"
CELLS = CELL + "S"
MOS = "LVS MOS SWAPPABLE PROPERTIES"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
DUPLICATE = "semantic.lvs_property.duplicate_pair"


class LvsSpiceCellsTests(CrossParserChecks):
    def test_side_order_and_name_spelling(self):
        names = ["CellMix.2", '"*Stub*end*"', '"LAYOUT"', '"017"']
        for command in (CELL, CELLS):
            for sides in ([], ["Layout"], ["souRce"], ["layOUT", "Source"]):
                with self.subTest(command=command, sides=sides):
                    gap = " // wrap\r\n  "
                    src = gap.join([*command.lower().split(), *sides, *names])
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    pos = len(gap.join(command.lower().split())) + len(gap)
                    for arg, raw in zip(node.arguments, sides + names, strict=True):
                        self.assertEqual((arg.start_offset, arg.end_offset), (pos, pos + len(raw)))
                        self.assertEqual(arg.source_text, raw)
                        if raw in sides:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))
                        elif raw.startswith('"'):
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, raw[1:-1])
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, raw)
                        pos += len(raw) + len(gap)

    def test_variable_references_and_repeated_exclusions(self):
        src = ('VARIABLE TileName "Tile*"\nVARIABLE CellSet "One" "Two*"\n'
               + CELL + " TileName CellSet\n" + CELLS + " SOURCE TileName\n" + CELL + " TileName")
        self.check(src)
        tree, _ = self.trees(src)
        first, second, third = tree.statements[2:]
        self.assertEqual([n.name for n in first.arguments], ["TileName", "CellSet"])
        self.assertEqual(second.arguments[0].kind, "SOURCE")
        self.assertEqual(second.arguments[1].name, third.arguments[0].name)

    def test_qualified_command_words_are_names(self):
        for command, left, right in ((CELL, "Source::Chip", "Layout:Block"),
                                     (CELLS, "layout\n::Source", 'lib::"Cell A"'),
                                     (MOS, "Src::Group", "Drain : Layer")):
            with self.subTest(command=command):
                src = command + "\n" + left + " /* next */\n" + right
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, command.split())
                for field, raw in zip(node.arguments, (left, right), strict=True):
                    self.assertIsInstance(field, ast.TraceName)
                    self.assertEqual(field.source_text, raw)
                    self.assertEqual(field.name, raw.replace("\n", "").replace(" : ", ":"))

    def test_side_before_qualified_command_word(self):
        for side, name in (("SOURCE", "Primary::Top"), ("LAYOUT", "Path:Tile")):
            with self.subTest(side=side):
                src = CELL + " " + side + "\n" + name
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                option, cell = node.arguments
                self.assertEqual((option.kind, cell.name), (side, name))

    def test_source_and_drain_are_ordered_names(self):
        src = 'lvs /* gap */ mos\nswappable properties\nSourceCap // pair\n"DrainCap"'
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertEqual(node.keywords, MOS.split())
        self.assertEqual(node.source_text, src)
        source, drain = node.arguments
        self.assertIsInstance(source, ast.TraceName)
        self.assertIsInstance(drain, ast.StringLiteral)
        self.assertEqual((source.name, drain.value), ("SourceCap", "DrainCap"))
        self.assertEqual((source.start_offset, source.end_offset), (src.index("SourceCap"), src.index(" //")))
        self.assertEqual((drain.start_offset, drain.end_offset), (src.index('"'), len(src)))

    def test_property_pair_uniqueness(self):
        first = MOS + " CapSrc CapDrain"
        second = MOS + ' "capSRC" capDRAIN'
        self.check(first + "\n" + MOS + " CapSrc OtherDrain")
        self.check(first + "\n" + MOS + " OtherSrc CapDrain")
        for gap in (" ", "\nLVS COMPARE CASE YES\n"):
            src = first + gap + second
            self.trees(src)
            self.check(src, DUPLICATE, second)
            self.check(src, DUPLICATE, second, strict=False)

    def test_conditional_pair_coverage(self):
        pair = MOS + " SourceArea DrainArea"
        arms = "#IFDEF ENABLE\n" + pair + "\n#ELSE\n" + pair + "\n#ENDIF"
        self.trees(arms)
        self.check(arms)
        self.check(arms + "\n" + pair, DUPLICATE, pair, strict=False)
        possible = "#IFDEF ENABLE\n" + pair + "\n#ENDIF\n" + pair
        self.check(possible, DUPLICATE, pair, strict=False, severity="warning")
        self.check(possible, DUPLICATE, pair)

    def test_adjacent_statements(self):
        prefix = "LAYER Metal 1\nLAYER Via 2\n"
        for row in (CELL + ' SOURCE "Unit*"', CELLS + " Top\nLeafA",
                    CELLS + " LAYOUT SOURCE Top\nLeafA", MOS + " CapOne CapTwo"):
            for tail in ("Layout = COPY Metal", 'Source::Check { COPY Via }', '"Source" { COPY Via }',
                         "Metal AND Via", "(Metal OR Via) AND Metal", "(Metal) NOT AND Via",
                         "SOURCE PRIMARY Chip", 'LAYOUT PATH "test.gds"', "LVS REPORT OPTION A"):
                for gap in (" ", " // end\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = prefix + row + gap + tail
                        self.check(src)
                        tree, _ = self.trees(src)
                        directive, kept = tree.statements[2:]
                        self.assertEqual((directive.source_text, kept.source_text), (row, tail))
                        self.assertEqual((directive.end_offset, kept.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))

    def test_missing_properties_keep_legacy_diagnostic(self):
        for row in (MOS, MOS + " CapOne"):
            for tail in ("", " LAYER Keep 2", "\nNext = COPY Metal", " RuleA { COPY Metal }"):
                with self.subTest(row=row, tail=tail):
                    src = "LAYER Metal 1\n" + row + tail
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[1].source_text, row)
                    self.check(src, MISSING, row)
                    self.check(src, MISSING, row, strict=False)

    def test_invalid_names(self):
        for row, site in ((CELL + ' ""', '""'), (CELLS + ' Source ChildA ""', '""'),
                          (MOS + ' "" DrainA', '""'), (MOS + ' SrcA "2Pin"', '"2Pin"')):
            with self.subTest(row=row):
                self.trees(row)
                self.check(row, INVALID, site)

    def test_malformed_fields(self):
        for row, site in ((CELL, ""), (CELLS + " LAYOUT SOURCE", ""), (CELL + " SOURCE", ""),
                          (CELL + " *", "*"), (CELL + " Core*Stub", "*"), (CELLS + " *Tail", "*"),
                          (CELL + " 123", "123"), (CELL + " a,b", ","), (CELL + " a LAYOUT", "LAYOUT"),
                          (CELLS + " LAYOUT LAYOUT bad", "LAYOUT"), (CELL + " SOURCE LAYOUT bad", "LAYOUT"),
                          (CELL + " LAYOUT SOURCE SOURCE bad", "SOURCE"), (MOS + " One 2", "2"),
                          (MOS + " One (Two)", "("), (MOS + " One Two\nThree", "Three"),
                          (CELLS + " LAYOUT SOURCE Tile (Bad) COPY Metal", "("),
                          (CELL + " SOURCE Tile::Part:", ":"),
                          (MOS + ' One Group::"Drain"::', "::"),
                          (MOS + " One Two (Bad) AND::Other", "(")):
            with self.subTest(row=row):
                self.check(row, "validation.parse_error", site)
                with self.assertRaises(ParseError):
                    parse(row, strict=True)

    def test_recovery_stops_at_next_statement(self):
        cases = ((CELL + " LAYOUT", "Keep = COPY Metal", "Keep"),
                 (CELL + " LAYOUT", "Path = COPY Metal", "Path"),
                 (CELLS + " LAYOUT SOURCE", "Primary { COPY Metal }", "Primary"),
                 (CELL + " SOURCE", "Primary = COPY Metal", "Primary"),
                 (CELLS + " LAYOUT SOURCE Tile::\nLayer: *", "Keep = COPY Metal", ":"),
                 (CELLS + " LAYOUT SOURCE", "(Metal OR Via) AND Metal", "("),
                 (CELL + " SOURCE Leaf LAYOUT", "(Metal OR Via) AND Metal", "LAYOUT"),
                 (MOS + " One Two Three", "(Metal) NOT AND Via", "Three"),
                 (CELLS + " SOURCE", "Guard { COPY Metal }", "Guard"),
                 (CELL + " LAYOUT SOURCE", 'LAYOUT PATH "chip.gds"', "LAYOUT"),
                 (CELL + " SOURCE\nSOURCE\nBadCell", "LAYER Keep 2", "SOURCE"),
                 (CELL + " BadCell*", "RuleA { COPY Metal }", "*"),
                 (MOS + " One Two Three", "Keep = COPY Metal", "Three"),
                 (MOS + " One Two\nExtra", "SOURCE PRIMARY Chip", "Extra"))
        for bad, tail, site in cases:
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + tail
                    self.check(src, "validation.parse_error", site)
                    tree, warnings = parse_with_diagnostics(src)
                    warning, = warnings
                    pos = src.rindex(site)
                    self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                     ("parser.parse_error", pos, pos + len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        error, kept = native["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(kept), (len(bad + gap), len(src)))
