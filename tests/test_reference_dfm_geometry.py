"""Check complete DFM geometry examples against the optional local reference."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, validate_svrf
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import chapter_blocks, reference_pages
from tests.test_reference_property import verify_source


_COUNTS = {
    "DFM EXPAND ENCLOSURE": 5, "DFM EXTEND": 2, "DFM RECTANGLES": 4,
    "DFM EMPTY": 1, "DFM STAMP": 2, "DFM REMOVE EDGE": 1,
}
_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)"
_QUOTED = r'"[^"\r\n]+"'
_DISTANCE = re.compile(r"(LINEENDMAX|LINE|SIDE|END|SPACE|STEP|NOTCH)\s+(" + _NUMBER + r")", re.I)
_EXTERNAL = re.compile(
    r"^[ \t]*(?P<op>EXTERNAL\s+(?P<a>\w+)(?:\s+(?P<b>\w+))?\s*"
    r"(?P<bound><\s*(?P<n>" + _NUMBER + r"))(?:\s+(?P<all>MEASURE\s+ALL))?)[ \t]*(?://.*)?$", re.I | re.M)
_EXTEND = r'(?P<spec>' + _QUOTED + r')(?:\s+(?P<color>COLOR_[AB]))?'
_DIMENSION = re.compile(_QUOTED + "|" + _NUMBER)
_RECTANGLE = (
    r"(?P<layer>\w+)(?P<dims>(?:\s+(?:" + _DIMENSION.pattern + r"))*)"
    r"(?:\s+(?P<max>MAX))?(?:\s+(?P<maintain>MAINTAIN\s+SPACING\s+REGION))?"
    r"(?:\s+(?P<grid>RESGRID(?:\s+(?P<x>" + _NUMBER + r")\s+(?P<y>" + _NUMBER + r"))?))?")


def _span(node):
    return node.start_offset, node.end_offset


def _layer(m, key):
    return ast.LayerRef, m[key].upper(), m.span(key)


def _number(m, key):
    return ast.NumberLiteral, float(m[key]), m.span(key)


def _property(m, key):
    return ast.DfmPropertyLabel, m[key][1:-1], m.span(key)


def _assignments(src, title, tail):
    head = r"\s+".join(title.split())
    return list(re.finditer(r"^[ \t]*(?P<name>\w+)\s*=\s*(?P<op>" + head + r"\s+" + tail +
                            r")[ \t]*$", src, re.I | re.M))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDfmGeometry(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles=_COUNTS))

    def test_full_inventory(self):
        self.assertEqual({t: len(bs) for t, bs in self.pages.items()}, _COUNTS)
        for title, blocks in self.pages.items():
            with self.subTest(topic=title):
                chapter = chapter_blocks(self.root, "DFM " + title[4:].title())
                self.assertTrue(chapter == blocks, "Unclassified preformatted block")

    def _values(self, nodes, expected):
        self.assertEqual(len(nodes), len(expected))
        for node, (kind, value, span) in zip(nodes, expected):
            self.assertIsInstance(node, kind)
            self.assertEqual(_span(node), span)
            actual = node.name if kind in (ast.LayerRef, ast.DfmPropertyLabel) else node.value
            self.assertTrue(actual == value, "Incorrect geometry argument")

    def _operation(self, op, title, span, inputs, options=(), constraints=()):
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.op, _span(op)), (title, span))
        self._values(op.operands, inputs)
        self.assertEqual(len(op.constraints), len(constraints))
        for bound, (site, number) in zip(op.constraints, constraints):
            self.assertIsInstance(bound, ast.Constraint)
            self.assertEqual((bound.op, _span(bound)), ("<", site))
            self._values([bound.value], [number])
        self.assertEqual(len(op.modifiers), len(options))
        for opt, (kind, site, arguments) in zip(op.modifiers, options):
            self.assertIsInstance(opt, ast.GeometryOption)
            self.assertEqual((opt.kind, _span(opt)), (kind, site))
            self._values(opt.arguments, arguments)

    def _assignment(self, stmt, m, title, inputs, options=()):
        self.assertIsInstance(stmt, ast.LayerAssignment)
        self.assertTrue(stmt.name == m["name"].upper())
        self.assertEqual(_span(stmt), (m.start("name"), m.end("op")))
        self._operation(stmt.expression, title, m.span("op"), inputs, options)

    def _definitions(self, src, roots, stmt, m, count):
        self.assertIsInstance(stmt, ast.LayerAssignment)
        self.assertTrue(stmt.name == m["layer"].upper())
        for root in roots:
            self.assertEqual(verify_source(self, src, root), (1, count))
        labels = {d.name.value for d in stmt.expression.modifiers if isinstance(d, ast.DfmPropertyDefinition)}
        self.assertEqual(len(labels), count)
        return labels

    def test_expansion_distances(self):
        title = "DFM EXPAND ENCLOSURE"
        for i, src in enumerate(self.pages[title][:3], 1):
            with self.subTest(block=i):
                layers = list(re.finditer(r"^(LAYER\s+(\w+)\s+(\d+))[ \t]*$", src, re.I | re.M))
                self.assertEqual(len(layers), 2)
                rule = re.search(r"(?P<rule>(?P<name>\w+)\s*\{\s*(?P<op>DFM\s+EXPAND\s+ENCLOSURE"
                                 r"\s+(?P<via>\w+)\s+(?P<metal>\w+)\s+(?P<fields>[^{}]+?))\s*\})\s*$", src, re.I)
                self.assertIsNotNone(rule)
                options = []
                pos = rule.start("fields")
                for field in _DISTANCE.finditer(src, pos, rule.end("fields")):
                    self.assertTrue(not src[pos:field.start()].strip())
                    options.append((field[1].upper(), field.span(), [_number(field, 2)]))
                    pos = field.end()
                self.assertEqual(pos, rule.end("fields"))
                keys = ["LINEENDMAX", "LINE", "END", "SIDE", "SPACE", "STEP"]
                self.assertCountEqual([f[0] for f in options], keys + (["NOTCH"] if i > 1 else []))
                tree, _ = self.trees(src)
                first, second, block = tree.statements
                for decl, row in zip((first, second), layers):
                    self.assertIsInstance(decl, ast.LayerDef)
                    self.assertEqual(_span(decl), row.span(1))
                    self.assertTrue(decl.name == row[2].upper() and decl.numbers == [int(row[3])])
                self.assertIsInstance(block, ast.RuleCheckBlock)
                self.assertTrue(block.name == rule["name"].upper())
                self.assertEqual(_span(block), rule.span("rule"))
                self.assertEqual(len(block.body), 1)
                self._operation(block.body[0], title, rule.span("op"),
                                [_layer(rule, "via"), _layer(rule, "metal")], options)

    def test_enclosure_spacing_checks(self):
        # The final two examples compare spacings with EXTERNAL, not another expansion.
        for i, src in enumerate(self.pages["DFM EXPAND ENCLOSURE"][3:], 4):
            with self.subTest(block=i):
                rows = list(_EXTERNAL.finditer(src))
                self.assertEqual(len(rows), 2)
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), 2)
                for j, (m, op) in enumerate(zip(rows, tree.statements)):
                    with self.subTest(row=j + 1):
                        self.assertEqual((bool(m["b"]), bool(m["all"])), (j == 1, j == 1))
                        inputs = [_layer(m, "a")] + ([_layer(m, "b")] if j else [])
                        options = [("MEASURE ALL", m.span("all"), [])] if j else []
                        self._operation(op, "EXT", m.span("op"), inputs, options,
                                        [(m.span("bound"), _number(m, "n"))])

    def test_extension_outputs(self):
        title = "DFM EXTEND"
        for i, src in enumerate(self.pages[title], 1):
            with self.subTest(block=i):
                rows = _assignments(src, title, _EXTEND)
                self.assertEqual(len(rows), i)
                self.assertEqual(len({m["spec"] for m in rows}), 1)
                self.assertCountEqual([m["color"].upper() for m in rows if m["color"]],
                                      [] if i == 1 else ["COLOR_A", "COLOR_B"])
                tree, _ = self.trees(src)
                for j, (stmt, m) in enumerate(zip(tree.statements, rows, strict=True), 1):
                    with self.subTest(row=j):
                        spec = ast.StringLiteral, m["spec"][1:-1], m.span("spec")
                        options = [(m["color"].upper(), m.span("color"), [])] if m["color"] else []
                        self._assignment(stmt, m, title, [spec], options)

    def test_extension_specification_references(self):
        # The specification is external. Neither its name nor the output color is a layer.
        title = "DFM EXTEND"
        for i, src in enumerate(self.pages[title], 1):
            with self.subTest(block=i):
                sites = [m.span("spec") for m in _assignments(src, title, _EXTEND)]
                self.assertEqual(len(sites), i)
                ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
                reports = {"Python": [(d.code, _span(d)) for d in ds]}
                if os.getenv("SVRF_NATIVE_EXE"):
                    ds = json.loads(self.native(src, "--strict", "--validate", "--diagnostics", "--no-includes", rc=1))
                    reports["C"] = [(d["code"], (d["start_offset"], d["end_offset"])) for d in ds]
                for parser, report in reports.items():
                    with self.subTest(parser=parser):
                        self.assertCountEqual([site for _, site in report], sites)
                        self.assertTrue(all(code.startswith("semantic.dfm_extend.") for code, _ in report),
                                        "Expected a specification diagnostic, not a layer lookup")

    def test_rectangle_dimensions_and_grid(self):
        title = "DFM RECTANGLES"
        for i, src in enumerate(self.pages[title], 1):
            with self.subTest(block=i):
                m, = _assignments(src, title, _RECTANGLE)
                dims = list(_DIMENSION.finditer(src, *m.span("dims")))
                self.assertEqual(len(dims), (3, 0, 4, 3)[i-1])
                self.assertEqual((bool(m["max"]), bool(m["maintain"]), bool(m["grid"]), bool(m["x"])),
                                 (i == 2, i == 3, i in (2, 4), i == 4))
                tree, roots = self.trees(src)
                inputs = [_layer(m, "layer")]
                if i in (1, 3):
                    source, stmt = tree.statements
                    labels = self._definitions(src, roots, source, m, 2 if i == 1 else 4)
                    self.assertTrue({d[0][1:-1] for d in dims} == labels)
                    inputs.extend(_property(d, 0) for d in dims)
                else:
                    stmt, = tree.statements
                    inputs.extend(_number(d, 0) for d in dims)
                options = []
                if m["max"]:
                    options.append(("MAX", m.span("max"), []))
                if m["maintain"]:
                    options.append(("MAINTAIN SPACING REGION", m.span("maintain"), []))
                if m["grid"]:
                    grid = [_number(m, "x"), _number(m, "y")] if m["x"] else []
                    options.append(("RESGRID", m.span("grid"), grid))
                self._assignment(stmt, m, title, inputs, options)

    def test_stamp_property_and_output(self):
        title = "DFM STAMP"
        for i, src in enumerate(self.pages[title], 1):
            with self.subTest(block=i):
                m, = _assignments(src, title, r'(?P<layer>\w+)\s+(?P<by>BY\s+(?P<label>' + _QUOTED + '))')
                link = re.match(r"\s*(CONNECT\s+(\w+))", src, re.I)
                writer = re.search(r"(?P<rule>(\w+)\s*\{\s*(?P<op>DFM\s+RDB\s+(?P<layer>\w+)"
                                   r"\s+(?P<file>\S+)\s+(?P<flag>\w+))\s*\})\s*$", src, re.I)
                self.assertIsNotNone(link)
                self.assertIsNotNone(writer)
                tree, roots = self.trees(src)
                connect, source, stmt, block = tree.statements
                self.assertIsInstance(connect, ast.Connect)
                self.assertEqual(_span(connect), link.span(1))
                self.assertTrue(connect.layers == [link[2].upper()])
                labels = self._definitions(src, roots, source, m, i)
                self.assertTrue(m["label"][1:-1] in labels)
                self.assertIsInstance(block, ast.RuleCheckBlock)
                self.assertEqual(_span(block), writer.span("rule"))
                self.assertTrue(block.name == writer[2].upper())
                rdb, = block.body
                self.assertIsInstance(rdb, ast.DRCOp)
                self.assertEqual((rdb.op, _span(rdb)), ("DFM RDB", writer.span("op")))
                self.assertTrue(writer["layer"].upper() == m["name"].upper())
                self._values(rdb.operands, [_layer(writer, "layer")])
                dest, flag = rdb.modifiers
                self.assertIsInstance(dest, ast.RdbDestination)
                self.assertEqual((dest.kind, _span(dest)), ("FILE", writer.span("file")))
                self.assertTrue(dest.value == writer["file"])
                self.assertIsInstance(flag, ast.DfmClause)
                self.assertEqual((_span(flag), flag.arguments), (writer.span("flag"), []))
                self.assertTrue(flag.keywords == [writer["flag"].upper()])
                self._assignment(stmt, m, title, [_layer(m, "layer")], [("BY", m.span("by"), [_property(m, "label")])])

    def test_remove_edge(self):
        title = "DFM REMOVE EDGE"
        src, = self.pages[title]
        m, = _assignments(src, title, r"(?P<layer>\w+)\s+(?P<n>" + _NUMBER + r")\s+(?P<flag>NOHOLE)")
        tree, _ = self.trees(src)
        stmt, = tree.statements
        self._assignment(stmt, m, title, [_layer(m, "layer"), _number(m, "n")], [("NOHOLE", m.span("flag"), [])])

    def test_empty_selector(self):
        title = "DFM EMPTY"
        src, = self.pages[title]
        m, = _assignments(src, title, r"(?P<kind>[123])")
        tree, _ = self.trees(src)
        stmt, = tree.statements
        self._assignment(stmt, m, title, [_number(m, "kind")])

    def test_standalone_validation(self):
        for title, count in (("DFM EXPAND ENCLOSURE", 3), ("DFM EMPTY", 1)):
            for i, src in enumerate(self.pages[title][:count], 1):
                with self.subTest(topic=title, block=i):
                    self.check(src)

    def test_declared_layer_context(self):
        # Add only the original layers assumed by the examples, never their derived outputs.
        for title in ("DFM EXPAND ENCLOSURE", "DFM RECTANGLES", "DFM STAMP", "DFM REMOVE EDGE"):
            start = 4 if title == "DFM EXPAND ENCLOSURE" else 1
            for i, src in enumerate(self.pages[title][start-1:], start):
                with self.subTest(topic=title, block=i):
                    if title == "DFM EXPAND ENCLOSURE":
                        names = {m[k] for m in _EXTERNAL.finditer(src) for k in ("a", "b") if m[k]}
                    elif title == "DFM STAMP" or title == "DFM RECTANGLES" and i in (1, 3):
                        header = re.search(r"\bDFM\s+PROPERTY\s+([\w\s]+)\[", src, re.I)
                        self.assertIsNotNone(header)
                        names = set(header[1].upper().split()) - {"OVERLAP"}
                    else:
                        layer = re.search(r"\b" + title + r"\s+(\w+)", src, re.I)
                        self.assertIsNotNone(layer)
                        names = {layer[1]}
                    self.assertEqual(len(names), 2 if title in ("DFM EXPAND ENCLOSURE", "DFM STAMP") else 1)
                    declarations = "".join(f"LAYER {name} {n}\n" for n, name in enumerate(sorted(names), 1))
                    self.check(declarations + src)

    def test_empty_result_in_copy_context(self):
        # A bare numeric selector alone cannot distinguish typed handling from fallback.
        src, = self.pages["DFM EMPTY"]
        m, = _assignments(src, "DFM EMPTY", r"(?P<kind>[123])")
        modes = {"1": "SELECT POLYGONS", "2": "CLUSTER", "3": "EDGE"}
        for kind, mode in modes.items():
            with self.subTest(mode=mode):
                probe = src + "\nProbe = DFM COPY " + m["name"] + " " + mode
                if kind == m["kind"]:
                    self.check(probe)
                else:
                    self.check(probe, "semantic.dfm_copy.layer_kind", m["name"])
