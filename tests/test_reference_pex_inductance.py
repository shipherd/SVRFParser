"""Check complete PEX rule blocks, not command lines or external control files."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_MODE = "PEX INDUCTANCE MODE"
_CAP = "PEX CAPACITANCE PARAMETERS"
_COMMAND = re.compile(r"(?im)^[ \t]*PEX\b")
_FIELD = re.compile(r'//[^\r\n]*|"([^"\r\n]*)"|\S+')


def _fields(src, start, end):
    return [m for m in _FIELD.finditer(src, start, end) if not m[0].startswith("//")]


class PexContinuations(CrossParserChecks):
    CAP = "PEX CAPACITANCE PARAMETERS ROUTE_A MAXWIDTH 2.5"
    REPORT = 'PEX REPORT COUPLING CAPACITANCE "TestReport"'

    def test_continued_fields_and_adjacent_commands(self):
        for align in ("top", "bottom"):
            cap = self.CAP + " // alignment\n  thickness_align " + align
            report = self.REPORT + "\n\nThReShOlD 1.25e-3"
            for gap in ("\n", " "):
                with self.subTest(align=align, gap=gap):
                    src = cap + gap + "LAYER ROUTE_B 17\n" + report + gap + "PEX INDUCTANCE MODE LOOP"
                    tree, _ = self.trees(src)
                    params, layer, coupling, mode = tree.statements
                    self.assertEqual(params.keywords, _CAP.split())
                    layer_name, width, alignment = params.arguments
                    self.assertEqual(layer_name.name, "ROUTE_A")
                    self.assertEqual((width.kind, width.arguments[0].value), ("MAXWIDTH", 2.5))
                    self.assertEqual((alignment.kind, alignment.arguments[0].kind), ("THICKNESS_ALIGN", align.upper()))
                    self.assertEqual((params.start_offset, params.end_offset), (0, len(cap)))
                    self.assertIsInstance(layer, ast.LayerDef)
                    self.assertEqual(layer.start_offset, src.index("LAYER"))
                    self.assertEqual(coupling.keywords, ["PEX", "REPORT", "COUPLING", "CAPACITANCE"])
                    path, limit = coupling.arguments
                    self.assertIsInstance(path, ast.StringLiteral)
                    self.assertEqual(path.value, "TestReport")
                    self.assertEqual((limit.kind, limit.arguments[0].value), ("THRESHOLD", 0.00125))
                    start = src.index(report)
                    self.assertEqual((coupling.start_offset, coupling.end_offset), (start, start + len(report)))
                    self.assertEqual(mode.start_offset, src.index(_MODE))
                    self.assertEqual(mode.keywords, _MODE.split())
                    choice, = mode.arguments
                    self.assertEqual((choice.kind, choice.arguments), ("LOOP", []))
                    self.check(src)

    def test_coupling_qualifier_after_threshold(self):
        for qualifier in ("", " LAYOUT", " SOURCE"):
            with self.subTest(qualifier=qualifier):
                text = self.REPORT + "\nTHRESHOLD 1" + qualifier
                src = text + ' SOURCE PATH "NetlistInput"'
                tree, _ = self.trees(src)
                report, source = tree.statements
                self.assertEqual([opt.kind for opt in report.arguments[1:]], ["THRESHOLD", *qualifier.split()])
                self.assertEqual(report.arguments[1].arguments[0].value, 1)
                self.assertEqual(report.end_offset, len(text))
                self.assertEqual(source.keywords, ["SOURCE", "PATH"])
                self.assertEqual(source.start_offset, len(text) + 1)
                self.check(src)

    def test_options_are_specific_to_their_directives(self):
        for base, field in ((self.CAP, "THRESHOLD 2"), (self.REPORT, "THICKNESS_ALIGN TOP")):
            with self.subTest(field=field):
                self.check(base + "\n" + field, "validation.parse_error", field.split()[0])

    def test_option_names_can_start_statements(self):
        for base, option in ((self.CAP, "THICKNESS_ALIGN"), (self.REPORT, "THRESHOLD")):
            for tail, kind in ((" = COPY ROUTE_B", ast.LayerAssignment), (" { COPY ROUTE_B }", ast.RuleCheckBlock)):
                with self.subTest(option=option, kind=kind.__name__):
                    src = base + "\n" + option + tail
                    tree, _ = self.trees(src)
                    directive, following = tree.statements
                    self.assertEqual(directive.end_offset, len(base))
                    self.assertIsInstance(following, kind)
                    self.assertEqual(following.start_offset, len(base) + 1)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexInductance(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={_MODE, _CAP}))

    def command_blocks(self, title, indices):
        blocks = {i: src for i, src in enumerate(self.pages[title], 1) if _COMMAND.search(src)}
        self.assertEqual(tuple(blocks), indices)
        return blocks.items()

    def check_directive(self, node, words):
        self.assertIsInstance(node, ast.Directive)
        self.assertIsNone(node.property_block)
        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
        tokens = [w[0].upper() for w in words]
        self.assertEqual(tokens[0], "PEX")

        # The generic PEX directives retain some command words as scalar arguments.
        head = " ".join(tokens[:3])
        if head == _CAP:
            self.assertEqual(node.keywords, tokens[:3])
            layer, *options = node.arguments
            self.assertIsInstance(layer, ast.TraceName)
            self.assertEqual(layer.name, words[3][0])
            self.assertEqual((layer.start_offset, layer.end_offset), words[3].span())
            for option, key, word in zip(options, words[4::2], words[5::2], strict=True):
                self.assertEqual((option.kind, option.start_offset, option.end_offset),
                                 (key[0].upper(), key.start(), word.end()))
                value, = option.arguments
                self.assertEqual((value.start_offset, value.end_offset), word.span())
                if option.kind == "THICKNESS_ALIGN":
                    self.assertEqual(value.kind, word[0].upper())
                else:
                    self.assertEqual(value.value, float(word[0]))
            return
        if head in {_MODE, "PEX EXTRACT INCLUDE", "PEX EXTRACT EXCLUDE"}:
            self.assertEqual(node.keywords, tokens[:3])
            for arg, word in zip(node.arguments, words[3:], strict=True):
                self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                if word[1] is not None:
                    self.assertIsInstance(arg, ast.StringLiteral)
                    self.assertEqual(arg.value, word[1])
                elif head != _MODE and word[0].upper() not in {
                    "LAYOUTNAMES", "SOURCENAMES", "TOPLEVEL", "RECURSIVE"
                }:
                    self.assertIsInstance(arg, ast.TraceName)
                    self.assertEqual(arg.name, word[0])
                else:
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
            return
        if head in {"PEX INDUCTANCE MINLENGTH", "PEX INDUCTANCE VICTIM", "PEX INDUCTANCE FREQUENCY"}:
            count = 2 if tokens[2] == "FREQUENCY" else 3
            self.assertEqual(node.keywords, tokens[:count])
            for arg, word in zip(node.arguments, words[count:], strict=True):
                self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                if word[0].upper() == "FREQUENCY":
                    self.assertEqual((arg.kind, arg.arguments), ("FREQUENCY", []))
                elif tokens[2] == "VICTIM":
                    self.assertIsInstance(arg, ast.TraceName)
                    self.assertEqual(arg.name, word[0])
                else:
                    self.assertIsInstance(arg, ast.NumberLiteral)
                    self.assertEqual(arg.value, float(word[0]))
            return
        if tokens[1] in {"POWER", "GROUND"}:
            self.assertEqual(node.keywords, tokens[:2])
            for arg, word in zip(node.arguments, words[2:], strict=True):
                self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                if word[1] is not None:
                    self.assertIsInstance(arg, ast.StringLiteral)
                    self.assertEqual(arg.value, word[1])
                elif word[0].upper() in {"LAYOUT", "SOURCE"}:
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
                else:
                    self.assertIsInstance(arg, ast.TraceName)
                    self.assertEqual(arg.name, word[0])
            return
        if head in {"PEX INDUCTANCE RETURNPATH", "PEX XACT CONTROL"}:
            count = 3
        else:
            self.assertIn(tokens[1], {"INDUCTANCE", "EXTRACT"})
            count = 1
        self.assertEqual(node.keywords, tokens[:count])
        self.assertEqual(len(node.arguments), len(words) - count)
        for i, arg in enumerate(node.arguments, count):
            word = words[i]
            if head == "PEX XACT CONTROL" and tokens[i - 1] == "FILE":
                self.assertIsInstance(arg, ast.StringLiteral)
                self.assertEqual(arg.value, word[0])
                self.assertEqual((arg.start_offset, arg.end_offset), word.span())
            elif word[1] is not None:
                self.assertIsInstance(arg, QuotedScalar)
                self.assertEqual(arg, word[1])
            elif tokens[i - 1] in {"MAXWIDTH", "MAXSPACING"}:
                self.assertIs(type(arg), float)
                self.assertEqual(arg, float(word[0]))
            else:
                self.assertIs(type(arg), str)
                self.assertEqual(arg, tokens[i])

    def test_inductance_mode_decks(self):
        for index, src in self.command_blocks(_MODE, (1, 3, 6, 9, 10, 13, 16)):
            with self.subTest(block=index):
                rows = [_fields(src, m.start(), m.end()) for m in re.finditer(r"[^\r\n]+", src)]
                rows = [row for row in rows if row]
                mode, = [row for row in rows if [w[0].upper() for w in row[:3]] == _MODE.split()]
                self.assertIn(mode[3][0].upper(), {"PEEC", "LOOP"})
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), len(rows))
                for node, row in zip(tree.statements, rows, strict=True):
                    self.check_directive(node, row)
                if index == 13:
                    self.check(src, "semantic.pex.supply_source", rows[-1][2][0])
                else:
                    self.check(src)

    def test_capacitance_parameters(self):
        for index, src in self.command_blocks(_CAP, (1, 2, 3, 4)):
            with self.subTest(block=index):
                # Alignment can continue on the next physical line of the same directive.
                words = _fields(src, 0, len(src))
                self.assertEqual([w[0].upper() for w in words[:3]], _CAP.split())
                tree, _ = self.trees(src)
                node, = tree.statements
                self.check_directive(node, words)
                self.check(src)
