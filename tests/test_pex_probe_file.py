"""Filename, option and statement ownership for PEX PROBE FILE."""

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks


HEAD = "PEX PROBE FILE"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexProbeFileTests(CrossParserChecks):
    def test_filename_and_flags(self):
        for raw, flags in (("Mix.In", ()), ('"Run A/Points.In"', ("Protect",)),
                           ("Layer/Set-3", ("probePort",)), ("Protect::In", ("Protect", "ProbePort")),
                           ("ProbePort/Set", ()), ('"PROBEPORT"', ("Protect",)),
                           ('"protect"', ("ProbePort",)), ("${INPUT}/Run-1", ("protect", "probeport"))):
            with self.subTest(raw=raw, flags=flags):
                row = " // wrap\r\n  ".join(["pEx", "probe", "File", raw, *flags])
                tree, _ = self.trees(row)
                self.check(row)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (HEAD.split(), row))
                name, *options = node.arguments
                start = row.index(raw)
                self.assertEqual((name.start_offset, name.end_offset), (start, start + len(raw)))
                if raw.startswith('"'):
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, raw[1:-1])
                else:
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual(name.name, raw)
                for opt, flag in zip(options, flags, strict=True):
                    self.assertIsInstance(opt, ast.GeometryOption)
                    self.assertEqual((opt.kind, opt.arguments), (flag.upper(), []))
                    self.assertEqual((opt.start_offset, opt.end_offset), (row.rindex(flag), row.rindex(flag)+len(flag)))

    def test_false_heads(self):
        for tail in ("FILES", '"FILE"', "FILE::Aux", "FILE = COPY 1", "FILE { COPY 2 }"):
            self.assertIsNone(match_tokens(Lexer("PEX PROBE " + tail).tokens(), 0))

    def test_adjacent_statements(self):
        for row in (HEAD, HEAD + " Input", HEAD + ' "In" PROTECT PROBEPORT'):
            for gap, tail in ((" ", "PROTECT = COPY 1"), ("\n", "PROBEPORT::Aux { COPY 2 }"),
                              (" ", "1 AND 2"), ("\n", "(1) AND 2"), (" ", "AND 1 2"),
                              (" ", "NOT INSIDE 1 2"), ("\n", "1 WITH WIDTH < 1"),
                              (" ", "LAYER Kept 9"), ("\n", HEAD + " Next.In")):
                with self.subTest(row=row, tail=tail):
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    first, kept = tree.statements
                    self.assertEqual((first.source_text, kept.source_text), (row, tail))
                    self.check_diagnostics(src, [(MISSING, "error", 0, len(HEAD))] if row == HEAD else [])

    def test_invalid_fields(self):
        self.check(HEAD, MISSING, HEAD)
        for name in ('""', "${}", '"Batch/$/In"'):
            src = HEAD + " " + name + " PROTECT"
            self.trees(src)
            self.check(src, INVALID, name)
        for fields, site in (("PROTECT", "PROTECT"), ("PROBEPORT", "PROBEPORT"),
                             ("Data PROTECT PROTECT", "PROTECT"), ("Data PROBEPORT\nPROBEPORT", "PROBEPORT"),
                             ("Data PROBEPORT PROTECT", "PROTECT"), ('Data "PROTECT"', '"PROTECT"'),
                             ("Data PROBE PORT", "PROBE"), ("Data Protect/Other", "Protect"), ("Data More", "More")):
            with self.subTest(fields=fields):
                self.check(HEAD + " " + fields, SYNTAX, site)

    def test_recovery(self):
        for bad, site, gap, tail in (('"Open', '"Open', "\n", "LAYER Kept 2"),
                                     ("Data::", "::", "\n", "Keep = COPY 1"),
                                     ("Data PROTECT::", "PROTECT", "\n", "Keep { COPY 1 }"),
                                     ("Data [ inner = COPY 1 ]", "[", " ", "LAYER Kept 2"),
                                     ("Data PROBEPORT PROTECT", "PROTECT", " ", "PROTECT = COPY 1")):
            with self.subTest(bad=bad):
                row = HEAD + " " + bad
                src = row + gap + tail
                start = row.rindex(site)
                self.check_diagnostics(src, [(SYNTAX, "error", start, start + len(site))])
                self.check_diagnostics(src, [("semantic.error_node", "error", 0, len(row)),
                                             ("parser.parse_error", "warning", start, start + len(site))], strict=False)
                tree, _ = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
