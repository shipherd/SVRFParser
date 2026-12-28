"""Check original listings against fields located independently in the manual."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_device_fields import missing_device_layers
from tests.reference_worked import chapter_blocks, reference_pages


_MAP = "LVS PROPERTY MAP"
_INIT = "LVS PROPERTY INITIALIZE"
_NAME = r'(?:"[^"]+"|\w+)'
_ROW = re.compile(rf'(?im)^([ \t]*)(LVS PROPERTY MAP)\s+({_NAME})\s+({_NAME})\s+({_NAME})\s+(LAYOUT|SOURCE)\b')
_HEADER = re.compile(rf'(?i)LVS PROPERTY INITIALIZE\s+(({_NAME})(?:\s*\(\s*({_NAME})\s*\))?)\s*(\[)')
_DECL = re.compile(r'(?i)\bPROP(?:ERTY)?\s+(\w+(?:\s*,\s*\w+)*)')
_ASSIGN = re.compile(r'\b(\w+)\s*=(?!=)[ \t]*([^\n}\]]*?\S)(?=[ \t]*[\n}\]])')
_CALL = re.compile(r'(?i)\b(input_numeric_value|input_num_val|is_missing|sqrt)\s*\(\s*(\w+)\s*\)')


def _name(match, group):
    text = match[group]
    return ast.StringLiteral(text[1:-1]) if text.startswith('"') else ast.TraceName(text)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsPropertyMap(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={_MAP, _INIT, "PERC NETLIST"}))

    def span(self, node, expected):
        self.assertEqual((node.start_offset, node.end_offset), expected)

    def check_mapping(self, src, count):
        tree, _ = self.trees(src)
        rows = list(_ROW.finditer(src))
        nodes = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == _MAP.split()]
        self.assertEqual((len(rows), len(nodes)), (count, count))
        for row, node in zip(rows, nodes, strict=True):
            prop = ast.FilterProperty(_name(row, 5), None, [])
            expected = ast.Directive(_MAP.split(), [_name(row, 3), _name(row, 4), prop,
                                                     ast.GeometryOption(row[6].upper(), [])])
            self.assertTrue(expected.structurally_equal(node))
            self.span(node, (row.start(2), row.end(6)))
            for item, group in zip(node.arguments, (3, 4, 5, 6), strict=True):
                self.span(item, row.span(group))
            self.span(node.arguments[2].property_name, row.span(5))
        return tree

    def check_initialization(self, src, properties, assignments, branches, calls):
        tree, _ = self.trees(src)
        node, = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == _INIT.split()]
        # Replace comments with equal-length blanks so matches stay in source coordinates.
        code = re.sub(r"//[^\n]*", lambda m: " " * len(m[0]), src)
        match, = _HEADER.finditer(code)
        start, end = match.start(4), code.index("]", match.end()) + 1
        self.span(node, (match.start(), end))
        selector, original = node.arguments
        self.assertTrue(ast.DeviceSelector(_name(match, 2), _name(match, 3) if match[3] else None)
                        .structurally_equal(selector))
        self.span(selector, match.span(1))
        self.span(selector.component_type, match.span(2))
        if match[3]:
            self.span(selector.component_subtype, match.span(3))
        block = node.property_block
        self.assertIsInstance(block, ast.PropertyBlock)
        self.span(block, (start, end))
        self.assertTrue(original == src[start:end])
        decl, = block.controls
        self.assertIsInstance(decl, ast.GeometryOption)
        self.assertEqual(decl.kind, "PROPERTY")
        names = _DECL.search(code, start, end)
        self.span(decl, names.span())
        fields = list(re.compile(r"\w+").finditer(code, *names.span(1)))
        self.assertEqual(len(fields), properties)
        self.assertTrue(block.properties == [m[0].upper() for m in fields])
        for arg, m in zip(decl.arguments, fields, strict=True):
            self.assertIsInstance(arg, ast.TraceName)
            self.assertTrue(arg.name == m[0])
            self.span(arg, m.span())

        writes = [n for n in block.walk() if isinstance(n, ast.LayerAssignment)]
        functions = [n for n in block.walk() if isinstance(n, ast.FuncCall)]
        conditionals = [n for n in block.walk() if isinstance(n, ast.IfExpr)]
        self.assertEqual((len(writes), len(conditionals), len(functions)), (assignments, branches, calls))
        for stmt, m in zip(writes, _ASSIGN.finditer(code, names.end(), end), strict=True):
            self.span(stmt, m.span())
            self.span(stmt.expression, m.span(2))
            self.assertTrue(stmt.name == m[1].upper())
        for call, m in zip(functions, _CALL.finditer(code, names.end(), end), strict=True):
            self.span(call, m.span())
            self.assertEqual(call.name, m[1].upper())
            arg, = call.args
            self.span(arg, m.span(2))
            if m[2].isdecimal():
                self.assertIsInstance(arg, ast.NumberLiteral)
                self.assertEqual(arg.value, int(m[2]))
            else:
                self.assertIsInstance(arg, ast.LayerRef)
                self.assertTrue(arg.name == m[2].upper())
        for branch in conditionals:
            self.assertIsInstance(branch.condition, ast.ConstrainedExpr)
            self.assertTrue(branch.then_body and branch.else_body)
        return tree

    def test_map_examples(self):
        first, second = self.pages[_MAP]
        self.check_mapping(first, 1)
        self.check(first)
        tree = self.check_mapping(second, 2)
        _, _, _, _, reduction = tree.statements
        self.assertEqual(reduction.keywords[:2], ["LVS", "REDUCE"])
        expected = missing_device_layers(second, 2)
        self.check_diagnostics(second, expected)
        # Supply the missing layers separately; the original deck above stays unchanged.
        layers = sorted({second[start:end] for _, _, start, end in expected})
        self.check("".join(f"LAYER {name} {i}\n" for i, name in enumerate(layers, 1)) + second)

    def test_initialize_examples(self):
        for index, counts in enumerate(((3, 3, 0, 1), (1, 3, 1, 2)), 1):
            with self.subTest(block=index):
                src = self.pages[_INIT][index-1]
                self.check_initialization(src, *counts)
                self.check(src)

    def test_initialize_third_program_adapted(self):
        # The separate DEVICE TYPE prefix reverses the side order and the
        # conditional uses a printed backslash continuation, not an SVRF token.
        src = self.pages[_INIT][2]
        program = src[_HEADER.search(src).start():]
        program, joins = re.subn(r"\\\r?\n", " ", program)
        self.assertEqual(joins, 1)
        self.check_initialization(program, 3, 10, 3, 8)
        self.check(program)

    def test_descriptive_listings(self):
        mapping = chapter_blocks(self.root, "LVS Property Map")[0]
        self.check_mapping(mapping, 1)
        self.check(mapping)
        initialization = chapter_blocks(self.root, "LVS Property Initialize")[0]
        self.check_initialization(initialization, 1, 1, 0, 0)
        self.check(initialization)
        examples = chapter_blocks(self.root, "LVS Spice Replicate Devices")
        for index, counts in enumerate(((7, 7, 0, 12), (2, 2, 0, 2)), 1):
            with self.subTest(replication=index):
                self.check_initialization(examples[index-1], *counts)
                self.check(examples[index-1])

    def test_numbered_language_example_adapted(self):
        src = chapter_blocks(self.root, "Sample LVS Property Initialize Program")[0]
        program, labels = re.subn(r"(?m)^[ \t]*\d+[ \t]+", "", src)
        self.assertEqual(labels, 11)
        self.check_initialization(program, 1, 3, 1, 2)
        self.check(program)

    def test_push_mapping_excerpt(self):
        # The surrounding device definitions have placeholder fields.
        src = chapter_blocks(self.root, "LVS Push Devices")[12]
        self.assertIn("...", src)
        excerpt = "\n".join(line for line in src.splitlines() if line.lstrip().upper().startswith(_MAP))
        self.check_mapping(excerpt, 2)
        self.check(excerpt)

    def test_annotated_netlist_configuration(self):
        src = self.pages["PERC NETLIST"][3]
        tree = self.check_initialization(src, 1, 3, 1, 2)
        refs = [n for n in tree.statements[1].walk() if isinstance(n, ast.LayerRef)]
        self.assertEqual(len(refs), 2)
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", n.start_offset, n.end_offset)
                                     for n in refs])
