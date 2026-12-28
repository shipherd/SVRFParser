"""Connection and copy setup blocks from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


_BLOCKS = {
    "STAMP": 2,
    "RESISTANCE CONNECTION": 4,
    "LVS RECON SELECT CONNECTS": 1,
    "CONNECT": 5,
}
_CONNECT = re.compile(
    r"[ \t]*(?P<statement>CONNECT\s+(?P<left>\w+)\s+(?P<right>\w+)(?:\s+BY\s+(?P<via>\w+))?)[ \t]*",
    re.I,
)
_COPY = re.compile(
    r"[ \t]*(?P<statement>(?P<target>\w+)\s*=\s*(?P<expr>COPY\s+(?P<input>\w+)))[ \t]*(?://.*)?",
    re.I,
)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceSetupConnect(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=_BLOCKS))
        cls.sources = {title: pages[title][index - 1] for title, index in _BLOCKS.items()}

    def rows(self, src, pattern):
        rows = []
        for line in re.finditer(r"[^\r\n]+", src):
            match = pattern.fullmatch(src, *line.span())
            self.assertIsNotNone(match)
            rows.append(match)
        return rows

    def check_references(self, src, missing):
        self.check_diagnostics(src, [(code, "error", *row.span(key)) for code, row, key in missing])
        names = dict.fromkeys(row[key].upper() for _, row, key in missing)
        prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1))
        self.check_diagnostics(prefix + src, [])

    def check_connections(self, title, via_presence):
        src = self.sources[title]
        rows = self.rows(src, _CONNECT)
        self.assertEqual([bool(row["via"]) for row in rows], via_presence)
        _, roots = self.trees(src)
        for root in roots:
            for stmt, row in zip(root["statements"], rows, strict=True):
                self.assertEqual((stmt["type"], stmt["soft"], offsets(stmt)),
                                 ("Connect", False, row.span("statement")))
                self.assertEqual(stmt["layers"], [row["left"].upper(), row["right"].upper()])
                self.assertEqual(stmt["via_layer"], row["via"].upper() if row["via"] else None)

        missing = []
        for row in rows:
            for key in ("left", "right"):
                missing.append(("semantic.connect.unknown_layer", row, key))
            if row["via"]:
                missing.append(("semantic.connect.unknown_via", row, "via"))
        self.check_references(src, missing)

    def test_stamp(self):
        self.check_connections("STAMP", [False])

    def test_resistance_connection(self):
        self.check_connections("RESISTANCE CONNECTION", [True, True])

    def test_lvs_recon_select_connects(self):
        self.check_connections("LVS RECON SELECT CONNECTS", [False, True, True])

    def test_connect_copy_chain(self):
        src = self.sources["CONNECT"]
        first, second = self.rows(src, _COPY)
        self.assertEqual(second["input"].upper(), first["target"].upper())
        _, roots = self.trees(src)
        for root in roots:
            for stmt, row in zip(root["statements"], (first, second), strict=True):
                self.assertEqual((stmt["type"], stmt["name"], offsets(stmt)),
                                 ("LayerAssignment", row["target"].upper(), row.span("statement")))
                expr = stmt["expression"]
                self.assertEqual((expr["type"], expr["op"], offsets(expr)),
                                 ("UnaryOp", "COPY", row.span("expr")))
                ref = expr["operand"]
                self.assertEqual((ref["type"], ref["name"], offsets(ref)),
                                 ("LayerRef", row["input"].upper(), row.span("input")))
        self.check_references(src, [("semantic.reference.undefined", first, "input")])
