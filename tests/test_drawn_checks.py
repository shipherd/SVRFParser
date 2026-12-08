"""Original-layout checks: exact heads, error-layer consumers and source boundaries."""

import json
import os
import re
import unittest
from pathlib import Path

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


WORDS = ("ACUTE", "ANGLED", "OFFGRID", "SKEW")


class DrawnChecks(CrossParserChecks):
    def check_atom(self, node, op, source):
        self.assertIsInstance(node, ast.DRCOp)
        self.assertEqual((node.op, node.operands, node.constraints, node.modifiers, node.source_text),
                         (op, [], [], [], source))

    def test_heads_and_neighbors(self):
        for word in WORDS:
            for sep in (" ", "\r\n", " /* between */ "):
                source = "drawn" + sep + word.lower()
                op = "DRAWN " + word
                deck = "LAYER Wire 1\nR { " + source + " COPY Wire\nWire AND Wire }\nQ=" + source
                with self.subTest(word=word, sep=sep):
                    tree, _ = self.trees(deck)
                    _, rule, assigned = tree.statements
                    first, copy, both = rule.body
                    self.check_atom(first, op, source)
                    self.check_atom(assigned.expression, op, source)
                    self.assertEqual((copy.op, both.op, first.start_offset), ("COPY", "AND", deck.index(source)))
                    self.check(deck)
                    lone, = self.trees(source)[0].statements
                    self.check_atom(lone, op, source)

    def test_extra_fields_and_recovery(self):
        for word in WORDS:
            for extra, token in (("Metal", "Metal"), ("2", "2"), ('"Mixed"', '"Mixed"'), ("(1)", "("),
                                 ("$Grid", "$"), (">= 1", ">="), ("[p=[1]]", "["), ("[p=1", "[")):
                deck = "E=DRAWN " + word + " " + extra + "\nFollowing { DRAWN SKEW }"
                with self.subTest(word=word, extra=extra):
                    with self.assertRaises(ParseError):
                        parse(deck, strict=True)
                    tree, ds = parse_with_diagnostics(deck)
                    bad, following = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual(following.name, "FOLLOWING")
                    i = deck.index(extra)
                    self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                     [("parser.parse_error", i, i + len(token))])
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.assertEqual(json.loads(self.native(deck, "--ast")), tree.to_dict(False))
                        self.native(deck, "--strict", "--ast", rc=1)
        deck = "R { DRAWN ACUTE [field=1] COPY Wire }"
        tree, ds = parse_with_diagnostics(deck)
        self.assertEqual(len(ds), 1)
        bad, following = tree.statements[0].body
        self.assertEqual((type(bad), following.op), (ast.ErrorNode, "COPY"))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(deck, "--ast")), tree.to_dict(False))
        for prefix in ("", "DMACRO Call { ", "R { "):
            src = prefix + "DRAWN SKEW Wire" + (" }" if prefix else "")
            self.assertTrue(parse_with_diagnostics(src)[1])
            if os.getenv("SVRF_NATIVE_EXE"):
                self.native(src, "--strict", "--ast", rc=1)

    def test_names_are_not_partial_heads(self):
        for word in WORDS:
            for name in (word, word + ":Tagged", word + "::Tagged"):
                src = "LAYER DRAWN 1\nA=drawn\n" + name + " = COPY DRAWN\nB=DRAWN::Mask"
                tree, _ = self.trees(src)
                _, alias, other, qualified = tree.statements
                self.assertEqual((alias.expression.name, other.name, other.expression.operand.name, qualified.expression.name),
                                 ("DRAWN", name.upper(), "DRAWN", "DRAWN::MASK"))
                tree, _ = self.trees("LAYER DRAWN 1\nA=drawn\n" + name + "\n{ COPY DRAWN }")
                self.assertEqual((tree.statements[1].expression.name, tree.statements[2].name), ("DRAWN", name.upper()))

    def test_error_layer_consumers(self):
        for word in WORDS:
            op = "DRAWN " + word
            base = "LAYER Wire 1\nE=" + op + "\nAlias=E\n"
            self.check(base + "Result=SIZE E BY 1", "semantic.size.layer_kind", "E")
            self.check(base + "Result=COPY Alias", "semantic.copy.layer_kind", "Alias")
            self.check(base + "Broken=COPY Alias\nResult=COPY Broken", "semantic.copy.layer_kind", "Alias")
            self.check(base + "R { Alias COPY }", "semantic.copy.layer_kind", "Alias")
            for arg in (op, "(" + op + ")", "Alias"):
                src = base + "Result=DFM COPY " + arg + " EDGE"
                tree, _ = self.trees(src)
                copy = tree.statements[-1].expression
                self.assertEqual((copy.op, len(copy.operands), copy.modifiers[0].kind), ("DFM COPY", 1, "EDGE"))
                self.check(src)
            self.check(base + "P=" + op + " < 3 AREA", "semantic.polygon_selection.layer_kind", op)
        self.check("LAYER W 1\nE=DFM DIRECTION W UP\nA=COPY W\nB=COPY E")
        self.check("LAYER W 1\n#IFDEF Opt\nA=DRAWN SKEW\n#ELSE\nA=W\n#ENDIF\nR { COPY A }")
        self.check("LAYER W 1\nA=DRAWN ACUTE\nDMACRO Local A { X=COPY A }")

    def test_protected_geometry(self):
        for word in WORDS:
            op = "DRAWN " + word
            src = "R {\n#ENCRYPT\n" + op + "\n#ENDCRYPT\n}"
            tree, _ = self.trees(src)
            block, = tree.statements[0].body
            self.assertEqual(block.parse_status, "plaintext")
            self.check_atom(block.body[0], op, op)
            self.assertEqual(block.body[0].start_offset, src.index(op))
            for marker in ("#ENCRYPT", "#DECRYPT"):
                src = marker + "\n" + op + "\n#ENDCRYPT"
                block, = self.trees(src)[0].statements
                self.assertEqual(block.parse_status, "plaintext")
                self.check_atom(block.body[0], op, op)
                self.assertEqual(block.body[0].start_offset, src.index(op))
        for text in ("DRAWN", "DRAWN SKEW Extra", "DRAWN SKEW\nUnrelatedName"):
            src = "#ENCRYPT\n" + text + "\n#ENDCRYPT"
            block, = self.trees(src)[0].statements
            self.assertEqual((block.parse_status, block.body), ("opaque", []))

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
    def test_complete_manual_rules(self):
        seen = set()
        for head, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if head not in {"DRAWN " + word for word in WORDS}:
                continue
            self.assertEqual(len(blocks), 1)
            src, = blocks
            match = re.search(r"(?im)^\s*([\w.]+)\s*\{\s*(" + head + r")\s*\}", src)
            self.assertIsNotNone(match)
            tree, _ = self.trees(src)
            rule, = tree.statements
            check, = rule.body
            self.check_atom(check, head, match[2])
            self.assertEqual((rule.name, check.start_offset, check.end_offset),
                             (match[1].upper(), *match.span(2)))
            self.check(src)
            seen.add(head)
        self.assertEqual(seen, {"DRAWN " + word for word in WORDS})
