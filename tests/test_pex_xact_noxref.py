"""Replacement spelling, switches and recovery for XACT NOXREF."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX XACT NOXREF"
SYNTAX = "validation.parse_error"
DUPLICATE = "semantic.pex.duplicate_xact_noxref"


class PexXactNoxrefTests(CrossParserChecks):
    def test_replacement_kinds(self):
        gap = " // wrap\r\n  "
        for suffix, prefix in (("009", "Layer-A"), ("-Zoo$5%", "%Q$-1"), ("None-2", "NOPORTS%"),
                               ("nOne", '"NONE"'), ("'Net_Prefix'", "noNE"), ('"NoPorts"', "None_2"),
                               ("And-X", "OR$Tag")):
            with self.subTest(suffix=suffix, prefix=prefix):
                body = gap.join(("pEx", "Xact", "NoxRef", "Instance_Suffix", suffix, "Net_Prefix", prefix, "noPorts"))
                src = "  " + body + " // tail"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                first, second, flag = node.arguments
                self.assertEqual((flag.kind, flag.arguments, flag.source_text), ("NOPORTS", [], "noPorts"))
                for option, key, raw in ((first, "Instance_Suffix", suffix), (second, "Net_Prefix", prefix)):
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.source_text), (key.upper(), key + gap + raw))
                    value, = option.arguments
                    self.assertEqual((value.start_offset, value.end_offset),
                                     (option.start_offset + len(key + gap), option.end_offset))
                    self.assertEqual(value.source_text, raw)
                    if raw.upper() == "NONE":
                        self.assertIsInstance(value, ast.GeometryOption)
                        self.assertEqual((value.kind, value.arguments), ("NONE", []))
                    elif raw[0] in "\"'":
                        self.assertIsInstance(value, ast.StringLiteral)
                        self.assertEqual(value.value, raw[1:-1])
                    else:
                        self.assertIsInstance(value, ast.TraceName)
                        self.assertEqual(value.name, raw)

    def test_invalid_values(self):
        for key, raw in (("INSTANCE_SUFFIX", '""'), ("INSTANCE_SUFFIX", "Bad.Name"),
                         ("NET_PREFIX", '"Two Words"'), ("NET_PREFIX", "None::Bad"),
                         ("NET_PREFIX", "001"), ("NET_PREFIX", '"4Tag"'), ("NET_PREFIX", "3Ab")):
            with self.subTest(raw=raw):
                src = f"{HEAD} {key} {raw}"
                self.trees(src)
                self.check(src, "semantic.directive.invalid_value", raw)

    def test_single_setting(self):
        a = HEAD + " NET_PREFIX StartA"
        b = HEAD + " INSTANCE_SUFFIX EndB"
        self.check(a + " " + b, DUPLICATE, b)
        self.check("#IFDEF Switch\n" + a + "\n#ELSE\n" + b + "\n#ENDIF")
        conditional = "#IFDEF Switch\n" + a + "\n#ENDIF\n" + b
        self.check(conditional, DUPLICATE, b, strict=False, severity="warning")
        self.check(conditional, DUPLICATE, b)

    def test_boundaries(self):
        row = HEAD + " INSTANCE_SUFFIX NoNe"
        for following in ("NET_PREFIX = COPY 1", "NOPORTS { COPY 2 }", "Instance_Suffix::A = COPY 1",
                          "1 AND 2", "(1) AND 2", "AND 1 2", "PEX XACT LEFDEF IGNORE WireA",
                          "PEX NETLIST NOXREF NET NAMES YES"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    src = row + gap + following
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, following])
                    self.check(src)

    def test_bad_forms(self):
        for body, site in (("", ""), ("NET_PREFIX", ""), ("NONE", "NONE"), ('"NOPORTS"', '"NOPORTS"'),
                           ("NOPORTS::Other", "NOPORTS"), ("NOPORTS Extra", "Extra"),
                           ("INSTANCE_SUFFIX NET_PREFIX X", "NET_PREFIX"), ("NET_PREFIX NOPORTS", "NOPORTS"),
                           ("NET_PREFIX A net_prefix B", "net_prefix"), ("NOPORTS noports", "noports"),
                           ("NET_PREFIX A INSTANCE_SUFFIX B", "INSTANCE_SUFFIX"), ('NET_PREFIX "Open', '"Open')):
            with self.subTest(body=body):
                self.check(HEAD + " " + body, SYNTAX, site)

    def test_recovery(self):
        for body, following, site in (
            ("NET_PREFIX", "NONE = COPY 2", "NONE"),
            ("INSTANCE_SUFFIX", "NOPORTS { COPY 1 }", "NOPORTS"),
            ("NET_PREFIX", "1 AND 2", "1"),
            ("NET_PREFIX Bad::", "Kept = COPY 2", "::"),
            ("INSTANCE_SUFFIX (Inner = COPY 1)", "LAYER Kept 8", "("),
            ("NET_PREFIX [ Inner = 1 ]", HEAD + " NET_PREFIX Good", "["),
        ):
            for gap in (" ", "\n"):
                with self.subTest(body=body, gap=gap):
                    row = HEAD + " " + body
                    src = row + gap + following
                    self.check(src, SYNTAX, site)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (row, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row + gap), len(src)))])
