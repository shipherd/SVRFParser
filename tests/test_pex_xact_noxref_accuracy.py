"""Literal choices and statement ownership at the end of XACT NOXREF."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX XACT NOXREF"


class PexXactNoxrefAccuracyTests(CrossParserChecks):
    def test_optional_fields_with_quoted_keywords(self):
        fields = ('INSTANCE_SUFFIX "Net_Prefix"', "NET_PREFIX 'NoPorts'", "NOPORTS")
        for mask in range(1, 8):
            with self.subTest(mask=mask):
                selected = [field for i, field in enumerate(fields) if mask & (1 << i)]
                src = " // wrap\r\n".join([HEAD, *selected])
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual([arg.source_text for arg in node.arguments], selected)
                for arg in node.arguments:
                    if arg.kind == "NOPORTS":
                        self.assertEqual(arg.arguments, [])
                    else:
                        value, = arg.arguments
                        self.assertIsInstance(value, ast.StringLiteral)
                        self.assertEqual(value.value, arg.source_text.split()[1][1:-1])

    def test_operation_boundaries(self):
        for options, following in (
            ('INSTANCE_SUFFIX "None"', "AND 1 > 2"),
            ("NET_PREFIX nOnE", "NOT INSIDE 1 2"),
            ("INSTANCE_SUFFIX NONE", "NOT AREA 1 > 2"),
            ("NET_PREFIX COPY%", "INSIDE EDGE 1 2"),
            ("NET_PREFIX AND-X NOPORTS", "1 NOT INSIDE 2"),
            ("INSTANCE_SUFFIX NONE", "1 INSIDE EDGE 2"),
            ('NET_PREFIX "NOPORTS"', "1 AND 2 CONNECTED"),
            ("NOPORTS", "1 AND > 2"),
            ("NOPORTS", "1 AREA > 2"),
            ("NET_PREFIX NONE", "(1) WITH WIDTH < 2"),
            ('INSTANCE_SUFFIX "AND"', "1 COPY"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(options=options, following=following, gap=gap):
                    row = HEAD + " " + options
                    src = row + gap + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, following])

    def test_reserved_layer_is_not_an_option_or_replacement(self):
        for name, tail in (("NOPORTS", "NOT INSIDE 2"), ("NET_PREFIX", "AREA > 2"),
                           ("NOPORTS", "SIZE BY 2"), ('"NONE"', "INSIDE EDGE 2")):
            with self.subTest(name=name, tail=tail):
                layer = f"LAYER {name} 1"
                row = HEAD + " INSTANCE_SUFFIX NONE"
                following = name + " " + tail
                src = layer + "\n" + row + " " + following
                tree, _ = self.trees(src)
                self.check(src)
                self.assertEqual([n.source_text for n in tree.statements], [layer, row, following])

    def test_missing_replacement_keeps_operation(self):
        for key, following in (("NET_PREFIX", "1 NOT INSIDE 2"), ("INSTANCE_SUFFIX", "1 AREA > 2")):
            with self.subTest(key=key):
                row = HEAD + " " + key
                src = row + "\n" + following
                self.check(src, "validation.parse_error", "1")
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                bad, kept = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual((bad.source_text, kept.source_text), (row, following))
                if os.getenv("SVRF_NATIVE_EXE"):
                    first, last = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((first["type"], offsets(first)), ("ErrorNode", (0, len(row))))
                    self.assertEqual((last["type"], offsets(last)), (type(kept).__name__, (len(row)+1, len(src))))
