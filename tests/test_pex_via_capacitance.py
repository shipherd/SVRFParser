"""Via extraction options, field ownership and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_via_capacitance
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX VIA CAPACITANCE"
SYNTAX = "validation.parse_error"


class PexViaCapacitanceTests(CrossParserChecks):
    def test_switch_and_optional_flag(self):
        self.assertEqual(pex_via_capacitance.HEADS, {tuple(HEAD.split())})
        for mode in ("yEs", "No"):
            for flag in ([], ["DiAgOnAl"]):
                for gap in (" ", " // wrap\r\n  "):
                    with self.subTest(mode=mode, flag=flag, gap=gap):
                        body = gap.join(["PeX", "Via", "capacitance", mode, *flag])
                        src = "  " + body + " // end"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                        self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                        for field, raw in zip(node.arguments, [mode, *flag], strict=True):
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), (raw.upper(), []))
                            self.assertEqual(field.source_text, raw)
                            start = src.index(raw)
                            self.assertEqual((field.start_offset, field.end_offset), (start, start + len(raw)))

    def test_false_prefix(self):
        for tail in ("Capacitance = COPY 3", "CAPACITANCE::A = COPY 4", "capacitance { COPY 5 }"):
            with self.subTest(tail=tail):
                tree, _ = self.trees("PEX VIA " + tail)
                first, kept = tree.statements
                self.assertEqual((first.keywords, first.arguments), (["PEX"], ["VIA"]))
                self.assertEqual((first.source_text, kept.source_text), ("PEX VIA", tail))
        tree, _ = self.trees("PEX VIA Capacitances 19")
        self.assertEqual(tree.statements[0].keywords, ["PEX"])

    def test_preserves_following_statement(self):
        for suffix in (" NO", " YES DIAGONAL"):
            body = HEAD + suffix
            for tail in ("Diagonal = COPY 2", "DIAGONAL::Next = COPY 3", "DIAGONAL { COPY 4 }",
                         "Diagonal AND 7", "AND 1 2", "(1 OR 2) AND 3", "LAYER Added 9",
                         "PEX CONTACT CAPACITANCE NO", HEAD + " YES"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (body, tail))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_invalid_fields(self):
        self.check(HEAD, SYNTAX, "")
        for suffix, site in (
            ("Diagonal", "Diagonal"), ("off", "off"), ('"YES"', '"YES"'), ("YES::A", "YES"),
            ("ViaA YES", "ViaA"), ("0", "0"), ("YES no", "no"), ('NO "DIAGONAL"', '"DIAGONAL"'),
            ("YES Diagonal::A", "Diagonal"), ("NO DIAGONAL\ndiagonal", "diagonal"),
            ("YES ViaA", "ViaA"), ("NO 1.25", "1.25"), ("YES DIAGONAL\n(2 + 3)", "("),
            ("NO DIAGONAL [ Local = 3 ]", "["),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + " " + suffix, SYNTAX, site)

    def test_recovery_preserves_following_statement(self):
        for suffix in ("", " DIAGONAL", " YES\nNO", " NO 17", " YES [ Inner = COPY 2 ]", " NO Diagonal::"):
            body = HEAD + suffix
            for tail in ("YES = COPY 1", "NO::Next = COPY 2", "Diagonal { COPY 3 }", "LAYER Fresh 9",
                         "1 AND 2", HEAD + " NO"):
                for gap in (("\n",) if body.endswith("::") else (" ", "\n")):
                    with self.subTest(suffix=suffix, tail=tail, gap=gap):
                        src = body + gap + tail
                        tree, errors = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in errors], ["parser.parse_error"])
                        failed, kept = tree.statements
                        self.assertIsInstance(failed, ast.ErrorNode)
                        self.assertEqual((failed.source_text, kept.source_text), (body, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body + gap), len(src))))
