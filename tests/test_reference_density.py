"""DENSITY calculations and option templates from the external reference."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, VALIDATE, chapter_blocks, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDensity(CrossParserChecks):
    def test_convolution_inputs_windows_and_parameter_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"DENSITY CONVOLVE"})
        counts = {}
        for index in DECKS["DENSITY CONVOLVE"]:
            src = blocks[index-1]
            tree, _ = self.trees(src)
            heads = list(re.finditer(r"\bDENSITY\s+CONVOLVE\s+(\w+)", src, re.I))
            ops = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DENSITY CONVOLVE"]
            if ops:
                counts[index] = len(ops)
            for head, op in zip(heads, ops, strict=True):
                layer, = op.operands
                self.assertEqual((layer.start_offset, layer.end_offset), head.span(1))
                self.assertEqual(layer.source_text, head[1])
                # All six source blocks use a single dimension and a named FILE.
                row = src[head.start():]
                size = re.search(r"\bWINDOW\s+([\d.]+)", row, re.I)
                name = re.search(r"\bFILE\s+(\w+)", row, re.I)
                grid, = (m for m in op.modifiers if isinstance(m, ast.DensityDimensions))
                dest, = (m for m in op.modifiers if isinstance(m, ast.DensityFile))
                self.assertEqual([v.value for v in grid.values], [float(size[1])])
                self.assertEqual(dest.parameter_block, name[1])
                self.assertEqual((dest.start_offset, dest.end_offset),
                                 (head.start()+name.start(), head.start()+name.end()))
                self.assertTrue(op.constraints)
                self.assertEqual(sum(isinstance(m, ast.BracketExpr) for m in op.modifiers), int(index == 3))
            if index in VALIDATE["DENSITY CONVOLVE"]:
                self.check(src)
        self.assertEqual(counts, {1: 3, 2: 1, 3: 1, 5: 1, 6: 10, 12: 1})

    def test_direct_input_headers_and_result_database_consistency(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"DENSITY CONVOLVE"})
        self.assertEqual(blocks[6], blocks[8])  # The reference repeats this header.
        for index in (7, 8, 9):
            header = blocks[index-1]
            tree, _ = self.trees(header)
            path, _, _, output, last = tree.statements
            expected = re.search(r'LAYOUT\s+PATH\s+"([^"]+)"', header, re.I)
            self.assertEqual(path.arguments[0].path.value, expected[1])
            src = "\n".join([header, *blocks[9:13]])
            self.trees(src)
            if index == 8:
                self.assertEqual(output.keywords, ["LAYOUT", "PLACE", "CELL"])
                filename, fmt, cell, empty = output.arguments
                self.assertIsInstance(filename, ast.StringLiteral)
                self.assertEqual(filename.value, expected[1])
                self.assertEqual((fmt.kind, empty.kind), ("OASIS", "EMPTY"))
                self.assertIsInstance(cell, ast.TraceName)
                self.assertTrue(cell.name == header[cell.start_offset:cell.end_offset])
                self.assertEqual(last.arguments, [int(header.split()[-1])])
                self.check(src)
            else:
                self.assertEqual(output.keywords, ["DRC", "RESULTS", "DATABASE"])
                self.assertEqual(output.arguments[1].kind, "ASCII")
                self.assertEqual(last.arguments[0].kind, "ALL")
                # DRC CHECK MAP without a filename must use the global database format.
                self.check(src, "semantic.check_map.format_conflict", "OASIS")

    def test_litho_declarations_and_complete_convolution_deck(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"DENSITY CONVOLVE"})
        deck = "\n".join(blocks[9:13])
        prose, = chapter_blocks(root, "Litho File")
        for source in (prose, deck):
            tree, _ = self.trees(source)
            self.check(source)
            definition, = (n for n in tree.statements if isinstance(n, ast.Directive)
                           and n.keywords == ["LITHO", "FILE"])
            name, body = definition.arguments
            match = re.search(r"\bLITHO\s+FILE\s+([\w.]+)\s*(\[[^]]*\])", source, re.I)
            self.assertEqual((name.value, body.text), match.groups())
            self.assertEqual((name.start_offset, name.end_offset), match.span(1))
            self.assertEqual((body.start_offset, body.end_offset), match.span(2))
        first, second, _, output, rule, mapping = tree.statements
        declarations = re.findall(r"\bLAYER\s+(\w+)\s+(\d+)", blocks[9], re.I)
        self.assertEqual([(n.name, n.numbers) for n in (first, second)],
                         [(word.upper(), [int(number)]) for word, number in declarations])
        dest, = (m for m in output.expression.modifiers if isinstance(m, ast.DensityFile))
        self.assertEqual(dest.parameter_block.lower(), name.value.lower())
        self.assertEqual(output.expression.operands[0].name, first.name)
        self.assertEqual(rule.body[0].operand.name, output.name)
        self.assertEqual(mapping.keywords, ["DRC", "CHECK", "MAP"])
        target, fmt, number = mapping.arguments
        self.assertEqual(target.value.upper(), rule.name)
        self.assertEqual([fmt.kind, str(number.value)], blocks[12].upper().split()[-2:])

    def test_formula_arguments_and_spans_from_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"DENSITY"})
        found = []
        for index, src in enumerate(blocks, 1):
            tree, _ = self.trees(src)
            expected = list(re.finditer(r"\[[^]]*\]", src))
            actual = [n for n in tree.walk() if isinstance(n, ast.BracketExpr)]
            self.assertEqual([m.span() for m in expected], [(n.start_offset, n.end_offset) for n in actual])
            for match, formula in zip(expected, actual):
                calls = list(re.finditer(r"\bAREA\s*\(\s*(\w*)\s*\)", match[0], re.I))
                got = [n for n in formula.walk() if isinstance(n, ast.FuncCall)]
                self.assertEqual([(n.name, n.start_offset, n.end_offset, [a.name for a in n.args]) for n in got],
                                 [("AREA", match.start()+m.start(), match.start()+m.end(),
                                   [m[1].upper()] if m[1] else []) for m in calls])
                found.append((index, len(calls)))
        self.assertEqual(found, [(4, 3), (5, 3), (6, 3)])

    def test_complete_examples_keep_the_density_options_and_report(self):
        blocks = chapter_blocks(Path(os.environ["SVRF_MANUAL_ROOT"]), "Macros")
        objects = "LAYER metal2 1\nLAYER metal4 2\nLAYER marker 3\n"
        for offset, expected in ((11, ["WINDOW", "INSIDE OF LAYER", "GRADIENT", "BACKUP"]),
                                 (12, ["WINDOW", "INSIDE OF LAYER"])):
            src = objects + blocks[offset]
            tree, _ = self.trees(src)
            fragment, = (n for n in tree.walk() if isinstance(n, ast.DensityOptions))
            self.assertEqual([m.kind for m in fragment.modifiers], expected)
            densities = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DENSITY"]
            self.assertEqual(len(densities), 2 if offset == 11 else 1)
            for n in densities:
                self.assertIsInstance(n.modifiers[0], ast.MacroCall)
            if offset == 12:
                self.assertIsInstance(densities[0].modifiers[1], ast.DensityReport)
                self.assertEqual(densities[0].modifiers[1].destination, "dens.rdb")
            self.check(src)
