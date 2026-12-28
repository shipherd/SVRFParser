"""Floating-net options, numeric operands and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_floating
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


FLOATING = "PEX EXTRACT FLOATING NETS"
DEPTH = FLOATING + " REDUCED DEPTH"
SCALE = FLOATING + " GROUNDED SCALE "
THRESHOLD = DEPTH + " MAX THRESHOLD "
SYNTAX = "validation.parse_error"


class PexFloatingTests(CrossParserChecks):
    def test_modes_and_flags(self):
        for title, modes in ((FLOATING, ("grounded", "aLL", "reDuced", "Remove")), (DEPTH, ("max", "Min"))):
            for mode in modes:
                for flags in ([], ["Ignore_Port_Text"]) if title == FLOATING else ([],):
                    suffix = [mode, *flags]
                    src = " ".join([title.lower(), *suffix])
                    with self.subTest(src=src):
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, title.split())
                        self.assertEqual(list(pex_floating.fields(node)), [])
                        for option, raw in zip(node.arguments, suffix, strict=True):
                            self.assertIsInstance(option, ast.GeometryOption)
                            self.assertEqual((option.kind, option.arguments, option.source_text), (raw.upper(), [], raw))
                            start = src.index(raw, len(title))
                            self.assertEqual((option.start_offset, option.end_offset), (start, start+len(raw)))

    def test_wrapped_settings(self):
        gap = " // next\r\n  "
        for title, mode, key, raw, flags in (
            (FLOATING, "GrOunded", "sCaLe", ".625", ["IGNORE_port_TEXT"]),
            (DEPTH, "mAx", "thResHold", "3.2e-7", []),
        ):
            body = gap.join([*title.lower().split(), mode, key, raw, *flags])
            src = "  " + body + " // done"
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertEqual(node.keywords, title.split())
            self.assertEqual((node.source_text, node.start_offset, node.end_offset), (body, 2, len(body)+2))
            first, option, *tail = node.arguments
            self.assertEqual((first.kind, first.source_text, first.arguments), (mode.upper(), mode, []))
            self.assertEqual([arg.source_text for arg in tail], flags)
            self.assertEqual((option.kind, option.source_text), (key.upper(), key + gap + raw))
            end = src.index(raw)+len(raw)
            self.assertEqual((option.start_offset, option.end_offset), (src.index(key), end))
            value, = option.arguments
            self.assertIsInstance(value, ast.NumberLiteral)
            self.assertEqual((value.value, value.source_text), (float(raw), raw))
            self.assertEqual((value.start_offset, value.end_offset), (src.index(raw), end))
            self.assertEqual(list(pex_floating.fields(node)), [("scalar", value)])

    def test_scalars(self):
        prefix = "VARIABLE Gain::Lo 3\nVARIABLE shiftN -2\n"
        for key in (SCALE, THRESHOLD):
            expr = "Gain::lo\n + shiftN"
            src = prefix + key + expr
            tree, _ = self.trees(src)
            self.check(src)
            value, = tree.statements[-1].arguments[1].arguments
            self.assertIsInstance(value, ast.BinaryOp)
            self.assertEqual((value.source_text, value.left.name, value.right.name), (expr, "GAIN::LO", "SHIFTN"))
            for raw in ('Rate::"Slow Edge"', '(Rate::"Slow Edge" / 3)', "max(3, 1)", "min(2, 1)"):
                tree, _ = self.trees(key + raw)
                value, = tree.statements[0].arguments[1].arguments
                self.assertEqual(value.source_text, raw)
            self.check(key + "miss", "semantic.reference.scalar_undefined", "miss")
            self.check(key + "later\nVARIABLE LATER 3", "semantic.variable.before_definition", "later")
            self.check(key + "6 / 0", "semantic.numeric.domain", "6 / 0")
        for raw in ("0", "-.25", "shiftN", "(Gain::Lo - 4)", "min(1, 0)"):
            self.check(prefix + SCALE + raw + " IGNORE_PORT_TEXT", "semantic.directive.invalid_value", raw)
        self.check(FLOATING + " REDUCED\n" + THRESHOLD + "0")

    def test_invalid_options(self):
        for title, tail, site in (
            (FLOATING, "", ""), (FLOATING, " IGNORE_PORT_TEXT", "IGNORE_PORT_TEXT"),
            (FLOATING, ' "ALL"', '"ALL"'), (FLOATING, " REDUCED::x", "REDUCED"),
            (FLOATING, " GROUNDED REMOVE", "REMOVE"), (FLOATING, " REMOVE SCALE .3", "SCALE"),
            (FLOATING, " ALL SCALE 2", "SCALE"), (FLOATING, " REDUCED SCALE .8", "SCALE"),
            (FLOATING, " ALL IGNORE_PORT_TEXT IGNORE_PORT_TEXT", "IGNORE_PORT_TEXT"),
            (FLOATING, " GROUNDED IGNORE_PORT_TEXT SCALE 1", "SCALE"),
            (FLOATING, " GROUNDED THRESHOLD 1", "THRESHOLD"), (FLOATING, " MAX", "MAX"),
            (DEPTH, "", ""), (DEPTH, " GROUNDED", "GROUNDED"), (DEPTH, " MIN MAX", "MAX"),
            (DEPTH, " MIN THRESHOLD 1", "THRESHOLD"), (DEPTH, " MAX SCALE 1", "SCALE"),
            (DEPTH, " MAX IGNORE_PORT_TEXT", "IGNORE_PORT_TEXT"), (DEPTH, ' "MAX"', '"MAX"'),
            (SCALE, "1 SCALE 3", "SCALE"), (THRESHOLD, "1 THRESHOLD 3", "THRESHOLD"),
        ):
            with self.subTest(title=title, tail=tail):
                self.check(title + tail, SYNTAX, site)
        for key in (SCALE, THRESHOLD):
            for bad, site in (("", ""), ("IGNORE_PORT_TEXT", "IGNORE_PORT_TEXT"), ("MIN", "MIN"),
                              ('"2"', '"2"'), ("(ALL)", "("), ("A::", "::"), ("1 2", "2"), ("[ x = 4 ]", "[")):
                with self.subTest(key=key, bad=bad):
                    self.check(key + bad, SYNTAX, site)

    def test_false_heads(self):
        for prefix, last in (("PEX EXTRACT FLOATING", "NETS"), (FLOATING + " REDUCED", "DEPTH")):
            for suffix in (last+"X", '"'+last+'"', last+":7", last+"::X", last+" = COPY Src", last+" { COPY Src }"):
                matched = match_tokens(list(Lexer(prefix + " " + suffix).tokens()), 0)
                if last == "NETS":
                    self.assertIsNone(matched)
                else:
                    self.assertEqual((matched[0].name, matched[1]), (FLOATING, 4))
            for following in (last+" = COPY Src", last+"::X = COPY Src", last+" { COPY Src }"):
                tree, _ = self.trees(prefix + " " + following)
                self.assertEqual([n.source_text for n in tree.statements], [prefix, following])

    def test_statement_boundaries(self):
        for row in (FLOATING + " GROUNDED", SCALE + "1.2 IGNORE_PORT_TEXT", DEPTH + " MAX", THRESHOLD + "(4 / 2)"):
            for following in ("SCALE = COPY Base", "THRESHOLD::X = COPY Base", "IGNORE_PORT_TEXT { COPY Base }",
                              "Base AND Other", "(Base) AND Other", "AND Base Other", 'LAYOUT PATH "MiX/File.gds"',
                              FLOATING + " REMOVE", DEPTH + " MIN"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, following))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_recovery(self):
        for body, site in ((FLOATING, None), (DEPTH, None), (SCALE.rstrip(), None), (THRESHOLD.rstrip(), None),
                           (FLOATING + " ALL SCALE .25", "SCALE"), (DEPTH + " MIN\nTHRESHOLD 2", "THRESHOLD"),
                           (SCALE + "1 +", "1"), (THRESHOLD + "[ bad = 2 ]", "[")):
            for following in ("Out::X = COPY Base", "MAX { COPY Base }", "Base AND Other", "LAYER Keep 37",
                              FLOATING + " ALL"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = body + gap + following
                        pos = body.rindex(site) if site else len(body + gap)
                        end = pos + len(site or next(iter(Lexer(following).tokens())).raw)
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, end)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, following))
                        issue, = diagnostics
                        self.assertEqual((issue.code, issue.start_offset, issue.end_offset),
                                         ("parser.parse_error", pos, end))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body + gap), len(src))))
