"""PEX unused-device filters, literal selector spans and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX NETLIST FILTER UNUSED OPTION"
HEADS = (HEAD, HEAD + "S")
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexFilterUnusedTests(CrossParserChecks):
    def test_flags_sides_and_spelling(self):
        for head in HEADS:
            for sides in ([], ["SoUrCe"], ["layout"], ["source", "Layout"]):
                with self.subTest(head=head, sides=sides):
                    gap = " // wrap\r\n "
                    fields = ["rG", "re", "Rc", "aG", "rg", *sides]
                    row = gap.join([*head.lower().split(), *fields])
                    src = "  " + row + " // done"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    for arg, raw in zip(node.arguments, fields, strict=True):
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments, arg.source_text), (raw.upper(), [], raw))

    def test_device_list_and_model_spans(self):
        parts = ('mP(HighV)', 'R', '"Bank A" ( "Slow R" )', 'Devices::Thin(\nLayer\n)',
                 'Source:\nMix (unit::"Model A")')
        for head in HEADS:
            body = "dEvIcEs\n" + " // next\r\n ".join(parts)
            src = head + " rc AG layout " + body
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertEqual([a.kind for a in node.arguments], ["RC", "AG", "LAYOUT", "DEVICES"])
            devices = node.arguments[-1]
            self.assertIsInstance(devices, ast.GeometryOption)
            self.assertEqual((devices.source_text, devices.end_offset), (body, len(src)))
            pos = src.index(body) + len("dEvIcEs\n")
            for selector, raw in zip(devices.arguments, parts, strict=True):
                self.assertIsInstance(selector, ast.DeviceSelector)
                self.assertEqual((selector.start_offset, selector.end_offset), (pos, pos + len(raw)))
                self.assertEqual(selector.source_text, raw)
                pos += len(raw) + len(" // next\r\n ")
            first, bare, quoted, scoped, wrapped = devices.arguments
            self.assertEqual((first.component_type.name, first.component_subtype.name), ("mP", "HighV"))
            self.assertIsInstance(first.component_type, ast.TraceName)
            self.assertEqual((bare.component_type.name, bare.component_subtype), ("R", None))
            self.assertIsInstance(quoted.component_type, ast.StringLiteral)
            self.assertIsInstance(quoted.component_subtype, ast.StringLiteral)
            self.assertEqual((quoted.component_type.value, quoted.component_subtype.value), ("Bank A", "Slow R"))
            self.assertEqual(quoted.component_subtype.source_text, '"Slow R"')
            self.assertEqual((scoped.component_type.name, scoped.component_subtype.name), ("Devices::Thin", "Layer"))
            self.assertEqual((wrapped.component_type.name, wrapped.component_type.source_text), ("Source:Mix", "Source:\nMix"))
            self.assertEqual(wrapped.component_subtype.name, 'unit::"Model A"')

    def test_compatible_devices_and_repeated_filters(self):
        for flag, good, bad in (("AG", "MN", "R"), ("RC", "r", "C"), ("RE", "C", "D"), ("RG", "D", "mp")):
            prefix = HEAD + " " + flag + " DEVICES "
            row = prefix + good + "(Local) " + good + " Custom(External)"
            self.check(row + "\n" + row + "\n" + HEAD + "S " + flag)
            self.trees(row)
            self.check(prefix + good + " " + bad + "(Other)", INVALID, bad)
        self.check(HEAD + " RC RE RG DEVICES r(low) C D")
        for tail in ('""', 'R("")'):
            src = HEAD + " RC DEVICES " + tail
            self.trees(src)
            self.check(src, INVALID, '""')

    def test_missing_flags_and_false_prefixes(self):
        for head in HEADS:
            for suffix in ("", "\nLAYER Keep 9", " AG = COPY 5"):
                src = head + suffix
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].arguments, [])
                self.assertEqual(tree.statements[0].source_text, head)
                self.check(src, "semantic.directive.missing_argument", head)
        for word in ("OPT", "OPTIONAL", "OPTIONSS", '"OPTIONS"'):
            tokens = list(Lexer("PEX NETLIST FILTER UNUSED " + word + " AG").tokens())
            command, _ = match_tokens(tokens, 0)
            self.assertEqual(command.name, "PEX NETLIST FILTER")
        self.check(HEAD + " AG::Mark", SYNTAX, "AG")

    def test_secondary_keyword_does_not_reclaim_qualified_option(self):
        prefix = "PEX NETLIST FILTER UNUSED"
        for word in ("OPTION", "OPTIONS"):
            for suffix in ("::Alias", " : Alias"):
                self.check(prefix + " " + word + suffix, SYNTAX, word)
            for tail in (" = COPY 1", "::Alias = COPY 1", ":Alias { COPY 1 }"):
                with self.subTest(word=word, tail=tail):
                    tree, _ = self.trees(prefix + " " + word + tail)
                    first, following = tree.statements
                    self.assertEqual(first.source_text, prefix)
                    self.assertEqual(following.source_text, word + tail)

    def test_malformed_fields(self):
        for suffix, site in (
            ("AB", "AB"), ("RA", "RA"), ('"AG"', '"AG"'), ("SOURCE", "SOURCE"),
            ("DEVICES R", "DEVICES"), ("AG PROPERTY Cost > 0", "PROPERTY"),
            ("AG COMPONENTS Core", "COMPONENTS"), ("AG LAYOUT SOURCE", "SOURCE"),
            ("RG SOURCE SOURCE", "SOURCE"), ("AG SOURCE RE", "RE"), ("RE DEVICES", ""),
            ("RC DEVICES R SOURCE", "SOURCE"), ("RC DEVICES R DEVICES Other", "DEVICES"),
            ("RC DEVICES R, Coil", ","), ("RC DEVICES 3", "3"), ("RC DEVICES (Model)", "("),
            ("RC DEVICES R()", ")"), ("RC DEVICES R(1)", "1"), ("RC DEVICES R(Low High)", "High"),
            ("RC DEVICES R(Low)(High)", "("), ("RC DEVICES R(Low", ""), ("RC DEVICES R(Low::)", "Low"),
            ("RC DEVICES R[pin=g]", "["),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + " " + suffix, SYNTAX, site)

    def test_adjacent_statements(self):
        for tail in ("RG", "RE SOURCE", "RC DEVICES r(First) Coil"):
            row = HEAD + " " + tail
            for following in ("AG = COPY Base", "Devices::Keep = COPY Base", "Source { COPY Base }",
                              "RC AND Top", "1 AND Base", "(Base) AND Top", "LAYER Upper 9",
                              'LAYOUT PATH "Run/Keep.gds"', "SOURCE PRIMARY Top", "DEVICE M seed G D S",
                              HEAD + "S AG"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))

    def test_recovery_keeps_next_statement(self):
        for tail, site in (("AB DEVICES R", "AB"), ("RC DEVICES", None), ("RE DEVICES C(", None),
                           ("RC DEVICES R(\nLow", None), ("RC DEVICES R()\nCoil", ")"),
                           ("RC DEVICES R[pin=g]", "["), ("RG SOURCE\nSOURCE", "SOURCE"),
                           ("AG DEVICES Core::", "::"), ("RC DEVICES R(Model:", ":")):
            bad = HEAD + " " + tail
            for following in ("AG = COPY Base", "LAYER Keep 9", "1 AND Base", "LAYOUT PATH \"Next.gds\"",
                              "Check { COPY Base }", HEAD + "S AG"):
                for gap in (("\n",) if site in {":", "::"} else (" ", "\n")):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        src = bad + gap + following
                        pos = bad.rindex(site) if site else len(bad + gap)
                        stop = pos + len(site or following.split()[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, stop)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        warning, = diagnostics
                        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                         ("parser.parse_error", pos, stop))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad+gap), len(src))))
