"""Quotation, continuation and error sites for literal-only controls."""

from svrf_parser import parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks


HEADS = (
    "SVRF ERROR", "SVRF MESSAGE", "SVRF VERSION", "SVRF DBDIFF OPTIONS", "SVRF FDI OPTIONS",
    "PEX REPORT FS3", "LVS WRITE SOURCE NETLIST", "LVS WRITE INJECTED SOURCE NETLIST",
)
INVALID = "semantic.directive.invalid_value"


class QuotedDirectiveTests(CrossParserChecks):
    def test_wrapped_literal_and_legacy_fields(self):
        for command in HEADS:
            with self.subTest(command=command):
                literal = "v2021.2_5.719" if command == "SVRF VERSION" else "MiXeD Option"
                src = command.lower().replace(" ", "\n") + ' // continued\n"' + literal + '"'
                tree, _ = self.trees(src + " Kept = COPY 1")
                node, kept = tree.statements
                self.assertEqual(node.source_text, src)
                self.assertEqual(kept.source_text, "Kept = COPY 1")
                n = 2 if command in ("SVRF ERROR", "PEX REPORT FS3") else 1
                self.assertEqual(node.keywords, command.split()[:n])
                self.assertEqual(node.arguments[:-1], command.split()[n:])
                self.assertIsInstance(node.arguments[-1], QuotedScalar)
                self.assertEqual(node.arguments[-1], literal)
                self.check(src)

    def test_required_operand_and_boundary(self):
        for command in HEADS:
            with self.subTest(command=command):
                for suffix in ("", "\nNextA = COPY 1", " NextA { COPY 1 }", "\nLAYOUT PRIMARY TopA"):
                    self.check(command + suffix, "semantic.directive.missing_argument", command)
                self.check(command + "\nUnquotedName", INVALID, "UnquotedName")
                self.check(command + ' 77', INVALID, '77')
                two = command + ' "a" "b"'
                self.check(two, "semantic.directive.argument_shape", two)

    def test_quote_closure_and_recovery(self):
        for command in HEADS:
            self.check(command + ' "trailing\\', "validation.parse_error", '"trailing\\')
            for value in ('"unfinished', '"escaped\\"'):
                with self.subTest(command=command, value=value):
                    broken = command + "\n" + value
                    src = broken + "\nKept = COPY 1"
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    self.check(src, "validation.parse_error", value)
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    bad, following = tree.statements
                    self.assertEqual((bad.source_text, following.source_text), (broken, "Kept = COPY 1"))
        for value in ('"a \\"quoted\\" word"', '"escaped\\\\"', '"two\\\r\nlines"'):
            self.trees("SVRF MESSAGE " + value)
            self.check("SVRF MESSAGE " + value)

    def test_version_shape(self):
        for version in ("v2017.1_1.1", "v2026.4_012.98765"):
            self.check(f'SVRF VERSION "{version}"')
        for version in ("", "V2020.2_1.2", "v2020.22_1.2", "v222.1_1.3", "v2020.1_2.",
                        "v2020.2_.3", "v2020.2_1.2suffix", "v2020.1-2.4"):
            with self.subTest(version=version):
                value = f'"{version}"'
                self.check("SVRF VERSION " + value, INVALID, value)

    def test_empty_strings(self):
        for command in HEADS:
            with self.subTest(command=command):
                if command in {"SVRF MESSAGE", "SVRF ERROR"}:
                    self.check(command + ' ""')
                else:
                    self.check(command + ' "  "', INVALID, '"  "')
