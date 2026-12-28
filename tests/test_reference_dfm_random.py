"""Complete direct CAF examples, read only from the configured reference."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import parse_with_diagnostics
from svrf_parser.exceptions import SVRFError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


_OP = "DFM CAF"
_ASSIGNMENT = re.compile(
    r"\s*(?P<target>\w+)\s*=\s*(?P<op>DFM\s+CAF)\s+(?P<inputs>\w+(?:\s+\w+)*)\s+"
    r"(?P<mode>OPEN|SHORT)\s+R\s+(?P<radii>\d*\.\d+(?:\s+\d*\.\d+)*)"
    r"(?:\s+INSIDE\s+OF\s+LAYER\s+(?P<extent>\w+(?:\s+\w+)*))?"
    r"(?:\s+EXCLUDE\s+FAULTS\s+BETWEEN\s+\w+\s*&\s*\w+)*\s*", re.I)
_PAIR = re.compile(r"EXCLUDE\s+FAULTS\s+BETWEEN\s+(\w+)\s*(&)\s*(\w+)", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmRandom(CrossParserChecks):
    def test_complete_caf_assignments(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={_OP}))[_OP]
        # The argument discussion also contains a whole assignment with multiple extent layers.
        all_pre = dict(reference_pages(root, titles={_OP}, all_pre=True))[_OP]
        extra = [s for s in all_pre if s not in blocks and re.search(r"\bDFM\s+CAF\b", s, re.I)]
        self.assertEqual((len(blocks), len(extra)), (3, 1))
        for index, src in enumerate(blocks + extra, 1):
            with self.subTest(block=index if index <= len(blocks) else "arguments"):
                try:
                    self.check_assignment(src)
                except SVRFError as exc:
                    self.fail(f"{type(exc).__name__} at {exc.line}:{exc.col}")

    def check_assignment(self, src):
        code = re.sub(r"//[^\r\n]*|/\*.*?\*/", lambda m: " " * len(m[0]), src, flags=re.S)
        match = _ASSIGNMENT.fullmatch(code)
        self.assertIsNotNone(match)
        words = re.compile(r"\S+")
        inputs = list(words.finditer(code, *match.span("inputs")))
        radii = list(words.finditer(code, *match.span("radii")))
        extent = list(words.finditer(code, *match.span("extent"))) if match["extent"] else []
        pairs = list(_PAIR.finditer(code))
        layers = [w.span() for w in inputs + extent] + [p.span(j) for p in pairs for j in (1, 3)]
        kinds = [match["mode"].upper(), "R"]
        if extent:
            kinds.append("INSIDE OF LAYER")
        kinds.extend(["EXCLUDE FAULTS BETWEEN"] * len(pairs))

        tree, roots = self.trees(src)
        recovered, errors = parse_with_diagnostics(src)
        self.assertEqual(len(errors), 0)
        self.assertTrue(tree.structurally_equal(recovered))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertTrue(json.loads(self.native(src, "--ast")) == tree.to_dict(False))
        for root in roots:
            stmt, = root["statements"]
            end = len(code.rstrip())
            self.assertEqual((stmt["type"], offsets(stmt)), ("LayerAssignment", (match.start("target"), end)))
            self.assertTrue(stmt["name"] == match["target"].upper())
            op = stmt["expression"]
            self.assertEqual((op["type"], op["op"], offsets(op)), ("DRCOp", _OP, (match.start("op"), end)))
            self.assertEqual([offsets(n) for n in op["operands"]], [w.span() for w in inputs])
            self.assertEqual([n["kind"] for n in op["modifiers"]], kinds)
            refs = [n for n in descendants(op) if n["type"] == "LayerRef"]
            self.assertEqual([offsets(n) for n in refs], layers)
            self.assertTrue([n["name"] for n in refs] == [code[a:b].upper() for a, b in layers])
            self.assertEqual([offsets(n) for n in descendants(op) if n["type"] == "OperationClause"],
                             [p.span(2) for p in pairs])
            self.assertTrue([(n["type"], n["value"], offsets(n)) for n in op["modifiers"][1]["arguments"]]
                            == [("NumberLiteral", float(w[0]), w.span()) for w in radii])
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *span) for span in layers])
