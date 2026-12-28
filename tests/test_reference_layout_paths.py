"""Layout inputs, placements and layer settings from the optional SVRF reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.exceptions import SVRFError
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_FIELD = re.compile(r'//[^\r\n]*|"([^"\r\n]*)"|\S+')
_GAP = re.compile(r"(?m)^[ \t]*\.\.\.[ \t]*$")


def rows(src):
    # Match against the original string so even repeated fields have distinct sites.
    for line in re.finditer(r"[^\r\n]+", src):
        fields = [m for m in _FIELD.finditer(src, *line.span()) if not m[0].startswith("//")]
        if fields:
            yield fields


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutPaths(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        # Both CASE pages illustrate SPICE, not SVRF. The comparison topics exercise
        # the actual switches; the convolution topic has a complete EMPTY placement.
        titles = {"LAYOUT PATH", "LAYOUT PATH2", "LAYOUT PRIMARY2", "LAYOUT SYSTEM2", "LAYOUT BASE CELL",
                  "LAYOUT PLACE CELL", "DENSITY CONVOLVE", "LVS COMPARE CASE",
                  "LVS COMPARE CASE STRICT", "LAYOUT TOP LAYER", "LAYOUT FILL LAYER",
                  "LAYER RESOLUTION"}
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))

    def assert_span(self, node, first, last=None):
        self.assertEqual((node.start_offset, node.end_offset), (first.start(), (last or first).end()))

    def checked_rows(self, src, fields, diagnostics=()):
        try:
            tree, _ = self.trees(src)
        except SVRFError as error:
            raise self.failureException(f"Strict parse failed at {error.line}:{error.col}") from None
        self.check_diagnostics(src, diagnostics)
        self.assertEqual(len(tree.statements), len(fields))
        pairs = list(zip(tree.statements, fields, strict=True))
        for node, words in pairs:
            self.assert_span(node, words[0], words[-1])
        return pairs

    def assert_name(self, value, word):
        self.assert_span(value, word)
        if word[1] is not None:
            self.assertIsInstance(value, ast.StringLiteral)
            self.assertTrue(value.value == word[1], "Quoted input changed")
        else:
            self.assertIsInstance(value, ast.TraceName)
            self.assertTrue(value.name == word[0], "Bare input changed")

    def assert_inputs(self, pairs, suffix=""):
        (paths, files), (primary, names), (system, kind) = pairs
        for node, words, key in ((paths, files, "PATH"), (primary, names, "PRIMARY"),
                                 (system, kind, "SYSTEM")):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual([w[0].upper() for w in words[:2]], ["LAYOUT", key + suffix])
        self.assertEqual(paths.keywords, ["LAYOUT", "PATH" + suffix])
        self.assertGreater(len(files), 2)
        for entry, field in zip(paths.arguments, files[2:], strict=True):
            self.assertIsInstance(entry, ast.LayoutInputFile)
            self.assertEqual(entry.options, [])
            self.assert_span(entry, field)
            self.assert_name(entry.path, field)
        self.assertEqual(primary.keywords, ["LAYOUT", "PRIMARY" + suffix])
        cell, = primary.arguments
        name, = names[2:]
        self.assert_name(cell, name)
        self.assertEqual(system.keywords + system.arguments, [w[0].upper() for w in kind])
        if suffix:
            self.assertEqual(system.keywords, ["LAYOUT", "SYSTEM2"])
            self.assert_span(system.argument_site(0), kind[2])

    def assert_dual_inputs(self, pairs):
        self.assert_inputs(pairs[:3])
        self.assert_inputs(pairs[3:6], "2")
        bump, words = pairs[6]
        self.assertIsInstance(bump, ast.Directive)
        self.assertEqual(bump.keywords, ["LAYOUT", "BUMP2"])
        value, = bump.arguments
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual(value.value, int(words[2][0]))
        self.assert_span(value, words[2])

    def test_complete_dual_input(self):
        src = self.pages["LAYOUT SYSTEM2"][1]
        pairs = self.checked_rows(src, list(rows(src)))
        self.assertEqual(len(pairs), 7)
        self.assert_dual_inputs(pairs)

    def test_dual_input_ellipsis_adaptations(self):
        for title in ("LAYOUT PATH2", "LAYOUT PRIMARY2"):
            with self.subTest(title=title):
                block, = self.pages[title]
                src, count = _GAP.subn("", block)
                self.assertEqual(count, 1)
                pairs = self.checked_rows(src, list(rows(src)))
                self.assertEqual(len(pairs), 9)
                self.assert_dual_inputs(pairs)
                # The original database cannot supply a missing secondary setting.
                for index, key in ((3, "path2"), (4, "primary2")):
                    omitted = pairs[index][0]
                    partial = src[:omitted.start_offset] + src[omitted.end_offset:]
                    anchor = list(rows(partial))[3]
                    self.check_diagnostics(partial, [("semantic.layout_input.missing_" + key, "error",
                                                      anchor[0].start(), anchor[-1].end())])
                for rule, words in pairs[7:]:
                    name, opening, left, op, right, closing = words
                    self.assertEqual((opening[0], op[0].upper(), closing[0]), ("{", "XOR", "}"))
                    self.assertIsInstance(rule, ast.RuleCheckBlock)
                    self.assertTrue(rule.name == name[0].upper())
                    expr, = rule.body
                    self.assertIsInstance(expr, ast.BinaryOp)
                    self.assertEqual(expr.op, "XOR")
                    self.assert_span(expr, left, right)
                    for operand, field in ((expr.left, left), (expr.right, right)):
                        self.assertIsInstance(operand, ast.NumberLiteral)
                        self.assertEqual(operand.value, int(field[0]))
                        self.assert_span(operand, field)

    def test_golden_path_fragment(self):
        src, count = _GAP.subn("", self.pages["LAYOUT PATH"][4])
        self.assertEqual(count, 2)
        first, second = self.checked_rows(src, list(rows(src)))
        for (node, words), golden in ((first, False), (second, True)):
            self.assertEqual(node.keywords, ["LAYOUT", "PATH"])
            entry, = node.arguments
            self.assert_name(entry.path, words[2])
            self.assert_span(entry, words[2], words[-1])
            self.assertEqual([opt.kind for opt in entry.options], ["GOLDEN"] if golden else [])
            if golden:
                self.assert_span(entry.options[0], words[3])

    def test_case_switches_in_comparison_decks(self):
        for title, index, setting in (("LVS COMPARE CASE", 2, "YES"), ("LVS COMPARE CASE", 3, "YES"),
                                      ("LVS COMPARE CASE STRICT", 2, "NO")):
            with self.subTest(title=title, index=index):
                src = self.pages[title][index-1]
                fields = list(rows(src))
                expected = []
                if (title, index) == ("LVS COMPARE CASE STRICT", 2):
                    comparison = fields[0]
                    self.assertEqual([w[0].upper() for w in comparison], ["LVS", "COMPARE", "CASE", "YES"])
                    expected.append(("semantic.lvs_compare_case.strict", "error",
                                     comparison[0].start(), comparison[-1].end()))
                switches = []
                for node, words in self.checked_rows(src, fields, expected):
                    self.assertIsInstance(node, ast.Directive)
                    tokens = [w[0].upper() for w in words]
                    self.assertEqual(node.keywords + node.arguments, tokens)
                    if tokens[0] in ("SOURCE", "LAYOUT"):
                        self.assertEqual(node.keywords, [tokens[0], "CASE", setting])
                        self.assertEqual(node.arguments, [])
                        switches.append(tokens[0])
                self.assertEqual(switches, ["SOURCE", "LAYOUT"])

    def test_base_cell_and_layer_lists(self):
        for title, lengths in (("LAYOUT BASE CELL", [2]), ("LAYOUT TOP LAYER", [11, 2]),
                               ("LAYOUT FILL LAYER", [2])):
            with self.subTest(title=title):
                src, = self.pages[title]
                fields = list(rows(src))
                expected = []
                if title == "LAYOUT FILL LAYER":
                    expected.append(("semantic.reference.undefined", "error", *fields[0][-1].span()))
                elif title == "LAYOUT TOP LAYER":
                    expected.extend(("semantic.reference.undefined", "error", *word.span())
                                    for row in fields for word in row[3:])
                pairs = self.checked_rows(src, fields, expected)
                self.assertEqual([len(words)-3 for _, words in pairs], lengths)
                for node, words in pairs:
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual([w[0].upper() for w in words[:3]], title.split())
                    if title == "LAYOUT BASE CELL":
                        self.assertEqual(node.keywords, title.split())
                        for value, word in zip(node.arguments, words[3:], strict=True):
                            self.assert_name(value, word)
                        continue
                    if title == "LAYOUT FILL LAYER":
                        pattern, layer = node.arguments
                        self.assertEqual(node.keywords, title.split())
                        self.assertIsInstance(pattern, ast.StringLiteral)
                        self.assertIsInstance(layer, ast.LayerRef)
                        self.assertEqual(pattern.value, words[3][1])
                        self.assertEqual(layer.name, words[4][0].upper())
                        self.assert_span(pattern, words[3])
                        self.assert_span(layer, words[4])
                        continue
                    self.assertEqual(node.keywords, title.split())
                    for value, word in zip(node.arguments, words[3:], strict=True):
                        self.assertIsInstance(value, ast.LayerRef)
                        self.assert_span(value, word)
                        self.assertEqual(value.name, word[0].upper())

    def test_layer_resolution_and_missing_context(self):
        src, = self.pages["LAYER RESOLUTION"]
        fields = list(rows(src))
        precision, resolution, layer, flag = fields
        first, second, grid = layer[2:]
        missing = [("semantic.layer_resolution.unknown_layer", "error", *w.span()) for w in (first, second)]
        pairs = self.checked_rows(src, fields, missing)
        expected = [(["PRECISION"], [int(precision[1][0])]),
                    (["RESOLUTION"], [ast.NumberLiteral(int(resolution[1][0]))]),
                    (["LAYER", "RESOLUTION"], [ast.LayerRef(first[0].upper()), ast.LayerRef(second[0].upper()),
                                               ast.NumberLiteral(int(grid[0]))]),
                    ([w[0].upper() for w in flag[:2]], [ast.GeometryOption(flag[2][0].upper(), [])])]
        for (node, _), (head, args) in zip(pairs, expected, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, head)
            self.assertEqual(list(map(type, node.arguments)), list(map(type, args)))
            for value, expected_value in zip(node.arguments, args, strict=True):
                if isinstance(value, ast.AstNode):
                    self.assertTrue(value.structurally_equal(expected_value))
                else:
                    self.assertEqual(value, expected_value)
        for node, words in pairs[1:]:
            for arg, word in zip(node.arguments, words[len(node.keywords):], strict=True):
                self.assert_span(arg, word)
        prefix = "".join(f"LAYER {w[0]} {i}\n" for i, w in enumerate((first, second), 1))
        self.trees(prefix + src)
        self.check(prefix + src)

    def assert_placement(self, node, words, database):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, ["LAYOUT", "PLACE", "CELL"])
        self.assertEqual(len(node.arguments), len(words)-3)
        path, system, top = node.arguments[:3]
        self.assert_name(path, words[3])
        self.assertIsInstance(system, ast.GeometryOption)
        self.assertEqual((system.kind, system.arguments), (database, []))
        self.assert_span(system, words[4])
        self.assert_name(top, words[5])
        return node.arguments[3:]

    def test_empty_placement(self):
        src = self.pages["DENSITY CONVOLVE"][7]
        pairs = self.checked_rows(src, list(rows(src)))
        self.assert_inputs(pairs[:3])
        (node, words), (precision, scale) = pairs[3:]
        empty, = self.assert_placement(node, words, "OASIS")
        self.assertTrue(words[3][1] == pairs[0][1][2][1], "Placement input changed")
        self.assertEqual(node.arguments[2].name.upper(), "TOP")
        self.assertIsInstance(empty, ast.GeometryOption)
        self.assertEqual((empty.kind, empty.arguments), ("EMPTY", []))
        self.assert_span(empty, words[6])
        self.assertEqual(precision.keywords, ["PRECISION"])
        self.assertEqual(precision.arguments, [int(scale[1][0])])

    def test_placement_ellipsis_adaptations(self):
        blocks = self.pages["LAYOUT PLACE CELL"]
        self.assertEqual(len(blocks), 2)
        for index, block in enumerate(blocks, 1):
            for multiline in (True, False):
                with self.subTest(index=index, multiline=multiline):
                    src, count = _GAP.subn("", block)
                    self.assertEqual(count, 1)
                    fields = list(rows(src))
                    header, first, second = fields[3:]
                    self.assertEqual([len(r) for r in fields[3:]], [6, 6, 6])
                    placement = header + first + second
                    if not multiline:
                        # Exercise the same fields independently of newline continuation.
                        src = src[:header[0].start()] + " ".join(w[0] for w in placement)
                        placement = list(rows(src))[-1]
                    pairs = self.checked_rows(src, fields[:3] + [placement])
                    self.assert_inputs(pairs[:3])
                    node, _ = pairs[3]
                    values = self.assert_placement(node, placement, "GDS")
                    self.assertTrue(any(w[0] == node.arguments[0].name for w in fields[0][2:]),
                                    "Placement changed the input filename")
                    for i, (value, word) in enumerate(zip(values, placement[6:], strict=True)):
                        if i % 6 == 0:
                            self.assert_name(value, word)
                        else:
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(word[0]))
                            self.assert_span(value, word)
