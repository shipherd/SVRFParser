"""Check connectivity and hierarchy statements against the external SVRF reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import chapter_blocks, reference_pages


_CELL_NAMES = {"PUSH CELL", "EXPAND CELL", "EXPAND CELL TEXT", "FLATTEN CELL", "FLATTEN INSIDE CELL"}
_CONTROLS = {
    "PUSH CELL": (1,), "EXPAND CELL": (1,), "EXPAND CELL TEXT": (1, 2, 3, 4),
    "FLATTEN CELL": (1,), "FLATTEN INSIDE CELL": (1,), "LVS FLATTEN INSIDE CELL": (1, 2, 3, 4),
    "LVS EXCLUDE HCELL": (1, 3),  # Block 2 is a cell-pair list, not statements.
    "LVS HCELL REPORT": (1,),  # Block 2 is the report itself.
    "LVS AUTO EXPAND HCELLS": (1, 2, 3, 4), "LVS AUGMENT HCELLS": (1,),
    "LVS EXPAND AMBIGUOUSLY HIGH SHORTED HCELLS": (1,),
    "DRC INCREMENTAL CONNECT": (1,),
}
_HCELL_COUNTS = {
    ("HCELL", 1): 8, ("LVS CELL LIST", 1): 2, ("LVS BOX", 5): 1,
    ("LVS APPLY UNUSED FILTER", 1): 1,
    ("LVS CONFIGURE UNUSED FILTER", 1): 3, ("LVS CONFIGURE UNUSED FILTER", 2): 3,
}
_FIELD = re.compile(r'"[^"]*"|[()]|[^\s()]+')
_GAP = re.compile(r"(?m)^[ \t]*\.\.\.[ \t]*$")


def _rows(src):
    for line in re.finditer(r"[^\r\n]+", src):
        end = line.start() + len(line[0].partition("//")[0])
        fields = list(_FIELD.finditer(src, line.start(), end))
        if fields:
            yield fields


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceConnectivityControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        titles = {*_CONTROLS, "DISCONNECT", "DRC INCREMENTAL CONNECT WARNING"}
        titles.update(title for title, _ in _HCELL_COUNTS)
        cls.pages = dict(reference_pages(cls.root, titles=titles))

    def check_directive(self, node, row, head):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
        keys = head.split()
        self.assertEqual([w[0].upper() for w in row[:len(keys)]], keys)
        self.assertEqual(node.keywords, keys)
        self.assertIsNone(node.property_block)
        if head == "LVS AUTO EXPAND":
            # REPORT owns the following threshold or keyword.
            operands = iter(row[len(keys):])
            for field in node.arguments:
                word = next(operands)
                self.assertEqual(field.start_offset, word.start())
                if isinstance(field, ast.GeometryOption):
                    self.assertEqual(field.kind, word[0].upper())
                    if field.kind == "REPORT":
                        field, = field.arguments
                        word = next(operands)
                self.assertEqual((field.start_offset, field.end_offset), word.span())
                if word[0].isdecimal():
                    self.assertEqual(field.value, int(word[0]))
                else:
                    self.assertEqual((field.kind, field.arguments), (word[0].upper(), []))
            self.assertIsNone(next(operands, None))
            return
        self.assertEqual(len(node.arguments), len(row) - len(keys))
        for value, word in zip(node.arguments, row[len(keys):], strict=True):
            raw = word[0]
            if head == "LVS FLATTEN INSIDE CELL" and raw.upper() in {"YES", "LAYOUT", "SOURCE"}:
                self.assertIsInstance(value, ast.GeometryOption)
                self.assertEqual((value.kind, value.arguments), (raw.upper(), []))
                self.assertEqual((value.start_offset, value.end_offset), word.span())
            elif head in {"LVS FLATTEN INSIDE CELL", "LVS EXCLUDE HCELL", "LVS HCELL REPORT"}:
                self.check_name(value, word)
            elif raw.startswith('"'):
                self.assertIsInstance(value, QuotedScalar)
                self.assertEqual(value, raw[1:-1])
            elif raw.isdecimal() and head not in _CELL_NAMES:
                self.assertIs(type(value), int)
                self.assertEqual(value, int(raw))
            else:
                self.assertIs(type(value), str)
                self.assertEqual(value, raw if head in _CELL_NAMES else raw.upper())

    def test_cell_and_incremental_controls(self):
        heads = {"LVS AUTO EXPAND HCELLS": "LVS AUTO EXPAND", "DRC INCREMENTAL CONNECT": "DRC INCREMENTAL CONNECT NO"}
        for title, indices in _CONTROLS.items():
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = self.pages[title][index-1]
                    tree, _ = self.trees(src)
                    rows = list(_rows(src))
                    self.assertTrue(rows)
                    for node, row in zip(tree.statements, rows, strict=True):
                        head = heads.get(title, title)
                        if title == "LVS FLATTEN INSIDE CELL" and row[0][0].upper() == "FLATTEN":
                            head = "FLATTEN INSIDE CELL"
                        self.check_directive(node, row, head)
                    self.check(src)

    def check_hcells(self, src, count):
        tree, _ = self.trees(src)
        pairs = []
        for node, row in zip(tree.statements, _rows(src), strict=True):
            if row[0][0].upper() == "HCELL":
                self.assertEqual(len(row), 3)
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, ["HCELL"])
                self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
                for name, word in zip(node.arguments, row[1:], strict=True):
                    self.check_name(name, word)
                pairs.append(tuple(word[0] for word in row[1:]))
            elif [w[0].upper() for w in row[:3]] == ["LVS", "CELL", "LIST"]:
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, ["LVS", "CELL", "LIST"])
                self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
                for name, word in zip(node.arguments, row[3:], strict=True):
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual((name.name, name.start_offset, name.end_offset), (word[0], *word.span()))
        self.assertEqual(len(pairs), count)
        return pairs

    def check_name(self, field, word):
        if word[0].startswith('"'):
            self.assertIsInstance(field, ast.StringLiteral)
            self.assertEqual(field.value, word[0][1:-1])
        else:
            self.assertIsInstance(field, ast.TraceName)
            self.assertEqual(field.name, word[0])
        self.assertEqual((field.start_offset, field.end_offset), word.span())

    def test_box_cells_and_swap_lists(self):
        for index, count in ((1, 1), (2, 2), (3, 1), (5, 2), (6, 1), (10, 1), (14, 2)):
            with self.subTest(block=index):
                src = self.pages["LVS BOX"][index-1]
                tree, _ = self.trees(src)
                self.check(src)
                rows = [r for r in _rows(src) if [w[0].upper() for w in r[:2]] == ["LVS", "BOX"]]
                boxes = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == ["LVS", "BOX"]]
                self.assertEqual(len(rows), count)
                groups = 0
                for box, row in zip(boxes, rows, strict=True):
                    self.assertEqual((box.start_offset, box.end_offset), (row[0].start(), row[-1].end()))
                    fields = iter(box.arguments)
                    i = 2
                    while i < len(row):
                        field = next(fields)
                        word = row[i][0].upper()
                        if word == "(":
                            self.assertIsInstance(field, ast.PercGroup)
                            end = next(j for j in range(i+1, len(row)) if row[j][0] == ")")
                            self.assertEqual((field.start_offset, field.end_offset), (row[i].start(), row[end].end()))
                            for pin, token in zip(field.items, row[i+1:end], strict=True):
                                self.check_name(pin, token)
                            groups += 1
                            i = end + 1
                        elif word in {"BLACK", "LAYOUT", "SOURCE"}:
                            end = i + int(word == "SOURCE" and i+1 < len(row) and row[i+1][0].upper() == "TRANSFORM")
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual(field.kind, " ".join(w[0].upper() for w in row[i:end+1]))
                            self.assertEqual(field.arguments, [])
                            self.assertEqual((field.start_offset, field.end_offset), (row[i].start(), row[end].end()))
                            i = end + 1
                        else:
                            self.check_name(field, row[i])
                            i += 1
                    self.assertIsNone(next(fields, None))
                self.assertEqual(groups, 4 if index == 5 else 0)

    def test_hcell_mappings_in_complete_blocks(self):
        for (title, index), count in _HCELL_COUNTS.items():
            with self.subTest(title=title, block=index):
                src = self.pages[title][index-1]
                self.check_hcells(src, count)
                self.check(src)

    def test_hcell_mappings_in_prose(self):
        # A one-to-many fan alone is legal. The conflict needs a second layout.
        src = chapter_blocks(self.root, "Hcell")[0]
        first, second = self.check_hcells(src, 2)
        self.assertEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])
        self.check(src)
        extra = "HCELL AnotherLayout " + second[1]
        self.check(src + "\n" + extra, "semantic.hcell.many_to_many", extra)
        self.check_hcells(chapter_blocks(self.root, "LVS Cell List")[7], 3)

    def check_connections(self, src, *, by):
        tree, roots = self.trees(src)
        rows = list(_rows(src))
        self.assertEqual(len(tree.statements), len(rows))
        self.check_directive(tree.statements[0], rows[0], "DRC INCREMENTAL CONNECT YES")
        layers = []
        for i, row in enumerate(rows):
            if row[0][0].upper() != "CONNECT":
                continue
            node = tree.statements[i]
            self.assertIsInstance(node, ast.Connect)
            self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
            self.assertEqual((node.soft, node.abut_also, node.link_name), (False, False, None))
            self.assertEqual(len(row), 5 if by else 3)
            if by:
                self.assertEqual(row[3][0].upper(), "BY")
            self.assertEqual(node.layers, [w[0].upper() for w in row[1:3]])
            self.assertEqual(node.via_layer, row[4][0].upper() if by else None)
            sites = [node.layer_site(0), node.layer_site(1)]
            if by:
                sites.append(node.via_site())
            for site, word in zip(sites, row[1:3] + row[4:], strict=True):
                self.assertIsInstance(site, ast.LayerRef)
                self.assertEqual((site.name, site.start_offset, site.end_offset), (word[0].upper(), *word.span()))
            for native in roots[1:]:
                fields = native["statements"][i]["field_spans"]
                self.assertEqual([offsets(s) for s in fields["layers"]], [w.span() for w in row[1:3]])
                self.assertEqual(fields["via_layer"] and offsets(fields["via_layer"]), row[4].span() if by else None)
            layers.extend(row[1:3])
        self.assertEqual(len(layers), 6)
        return tree, rows, layers

    def test_disconnect_with_layer_context(self):
        # Blank only standalone ellipses, retaining the printed positions of all fields.
        src, gaps = _GAP.subn(lambda m: " " * len(m[0]), self.pages["DISCONNECT"][0])
        self.assertEqual(gaps, 5)
        tree, rows, layers = self.check_connections(src, by=False)
        self.assertEqual(len(rows), 5)
        self.check_directive(tree.statements[3], rows[3], "DISCONNECT")
        self.check_diagnostics(src, [("semantic.connect.unknown_layer", "error", *w.span()) for w in layers])
        prefix = "".join(f"LAYER {w[0]} {i}\n" for i, w in enumerate(layers, 1))
        self.check(prefix + src)
        inactive = prefix + src[rows[0][-1].end():]
        self.check(inactive, "semantic.connect.disconnect_inactive", rows[3][0][0], strict=False, severity="warning")
        self.check(inactive, "semantic.connect.disconnect_inactive", rows[3][0][0])

    def test_incremental_connect_fragments(self):
        src, gaps = _GAP.subn(lambda m: " " * len(m[0]), self.pages["DRC INCREMENTAL CONNECT"][1])
        self.assertEqual(gaps, 1)
        self.check_connections(src, by=True)

        # The warning illustration also contains placeholder operands and pseudo-operations.
        block = self.pages["DRC INCREMENTAL CONNECT WARNING"][0]
        controls = "\n".join(re.findall(r"(?im)^[ \t]*DRC\b[^\r\n]*", block))
        tree, _ = self.trees(controls)
        rows = list(_rows(controls))
        self.assertEqual(len(rows), 3)
        self.check_directive(tree.statements[0], rows[0], "DRC INCREMENTAL CONNECT YES")
        for node, row in zip(tree.statements[1:], rows[1:], strict=True):
            self.check_directive(node, row, "DRC INCREMENTAL CONNECT WARNING")
        self.assertCountEqual([row[-1][0].upper() for row in rows[1:]], ["ENABLE", "DISABLE"])
        self.check(controls)
