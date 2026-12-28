"""Threshold roles, bounds and statement ownership for PEX reductions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


RES = "PEX REDUCE MINRES"
MUTUAL = "PEX REDUCE MINMUTUAL"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class PexReduceTests(CrossParserChecks):
    def test_ordered_fields_and_spans(self):
        for command, fields in (
            (RES, ("cOmbine", "+2.75e-2", "layerWise")),
            (RES, ("Short", "0", "fixedNodes")),
            (RES, ("COMBINE", "12")),
            (RES, ("SHORT", ".125")),
            (MUTUAL, ("9.99e-1",)),
        ):
            for gap in (" ", " // field\r\n  "):
                with self.subTest(fields=fields, gap=gap):
                    src = gap.join([*command.lower().split(), *fields])
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    for i, (arg, word) in enumerate(zip(node.arguments, fields, strict=True)):
                        start = src.index(word)
                        self.assertEqual((arg.start_offset, arg.end_offset), (start, start + len(word)))
                        if i == (1 if command == RES else 0):
                            if word.startswith("+"):
                                self.assertIsInstance(arg, ast.UnaryOp)
                                self.assertEqual(arg.op, "+")
                                arg = arg.operand
                            self.assertIsInstance(arg, ast.NumberLiteral)
                            self.assertEqual(arg.value, float(word))
                        else:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (word.upper(), []))

    def test_both_modes_and_adjacent_directives(self):
        rows = [RES + " SHORT 0.875", RES + " COMBINE 0 LAYERWISE", MUTUAL + " 1 / 8"]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            self.check(src)
            tree, _ = self.trees(src)
            self.assertEqual([s.source_text for s in tree.statements], rows)
            self.assertIsInstance(tree.statements[-1].arguments[0], ast.BinaryOp)

    def test_numeric_domains(self):
        for command, values in ((RES + " COMBINE", ["-0.001"]), (RES + " SHORT", ["-3"]),
                                (MUTUAL, ["0", "-.25", "1", "+1.0", "1.01", "(3 * .5)"])):
            for field in values:
                with self.subTest(command=command, field=field):
                    src = command + "\n" + field
                    self.trees(src)
                    self.check(src, INVALID, field)
                    self.check(src, INVALID, field, strict=False)
        self.check(MUTUAL + " 1 / 0", "semantic.numeric.domain", "1 / 0")

    def test_numeric_variables(self):
        src = ("VARIABLE Short::limit .375\n" + RES + " COMBINE\nShort::limit LAYERWISE\n"
               + MUTUAL + " Short::limit")
        tree, _ = self.trees(src)
        self.check(src)
        _, res, mutual = tree.statements
        for ref in (res.arguments[1], mutual.arguments[0]):
            self.assertIsInstance(ref, ast.LayerRef)
            self.assertEqual((ref.name, ref.source_text), ("SHORT::LIMIT", "Short::limit"))
        for value, row, field in (("-2", RES + " SHORT", "budget"), ("1", MUTUAL, "budget"),
                                  (".125", MUTUAL, "budget * 8")):
            with self.subTest(value=value, row=row):
                src = f"VARIABLE budget {value}\n{row} {field}"
                self.trees(src)
                self.check(src, INVALID, field)
        self.check(MUTUAL + " unknownGain", "semantic.reference.scalar_undefined", "unknownGain")
        self.check(RES + " SHORT gain\nVARIABLE GAIN .25",
                   "semantic.variable.before_definition", "gain")

    def test_adjacent_statements(self):
        prefix = "LAYER Metal 9\nLAYER Via 10\n"
        for row in (RES + " COMBINE 2", RES + " SHORT .25", MUTUAL + " .875"):
            for tail in ("LAYERWISE = COPY Metal", "FixedNodes { COPY Via }",
                         "LAYERWISE::result = COPY Via", "FixedNodes::rule { COPY Metal }",
                         "Metal AND Via", "LAYER Keep 11"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = prefix + row + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        directive, kept = tree.statements[2:]
                        self.assertEqual((directive.source_text, kept.source_text), (row, tail))
                        self.assertEqual((directive.end_offset, kept.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))

    def test_missing_threshold(self):
        for suffix in ("", " LAYER Keep 7", "\nLAYER Keep 7"):
            src = MUTUAL + suffix
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[0].arguments, [])
            self.check(src, MISSING, MUTUAL)
            self.check(src, MISSING, MUTUAL, strict=False)
        for src in (RES, RES + " SHORT", RES + "\nCOMBINE"):
            self.check(src, SYNTAX, "")

    def test_bad_fields(self):
        for row, site in (
            (RES + " 4", "4"), (RES + ' "SHORT" 2', '"SHORT"'),
            (RES + " COMBINE LAYERWISE", "LAYERWISE"), (RES + " SHORT FIXEDNODES", "FIXEDNODES"),
            (RES + " SHORT COMBINE .5", "COMBINE"), (RES + " COMBINE 2 SHORT 5", "SHORT"),
            (RES + " COMBINE 1 FIXEDNODES", "FIXEDNODES"), (RES + " SHORT 2\nLAYERWISE", "LAYERWISE"),
            (RES + " COMBINE 8 LAYERWISE\nLAYERWISE", "LAYERWISE"),
            (RES + " SHORT .25 FIXEDNODES FIXEDNODES", "FIXEDNODES"),
            (RES + " SHORT .25 FIXEDNODES 42", "42"), (RES + " COMBINE 3 surplus", "surplus"),
            (MUTUAL + ' ".125"', '".125"'), (MUTUAL + " SHORT 3", "SHORT"),
            (MUTUAL + " .25\n.75", ".75"), (MUTUAL + " .25 LAYERWISE", "LAYERWISE"),
            (MUTUAL + " .25 , .75", ","),
        ):
            with self.subTest(row=row):
                self.check(row, SYNTAX, site)

    def test_bad_field_recovery(self):
        for bad in (RES, RES + "\nCOMBINE", RES + " SHORT .125\nLAYERWISE",
                    MUTUAL + " .125 extra", RES + " SHORT 2 FIXEDNODES\nFIXEDNODES\nLAYERWISE",
                    MUTUAL + " .125 [ bogus = COPY M1 ]"):
            for following in ("LAYER Keep 13", "LAYERWISE = COPY M1", "FixedNodes { COPY M1 }",
                              "1 AND M2", MUTUAL + " .875"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, following=following, gap=gap):
                        src = bad + gap + following
                        tree, diagnostics = parse_with_diagnostics(src)
                        diagnostic, = diagnostics
                        self.assertEqual(diagnostic.code, "parser.parse_error")
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            error, kept = root["statements"]
                            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((kept["type"], offsets(kept)),
                                             (type(tree.statements[1]).__name__, (len(bad + gap), len(src))))

    def test_dangling_qualifier(self):
        for row in (RES + " COMBINE Layerwise::", MUTUAL + " group::limit:"):
            src = row + "\nKeep = COPY M1"
            self.check(src, SYNTAX, "::" if row.endswith("::") else ":")
            tree, _ = parse_with_diagnostics(src)
            error, kept = tree.statements
            self.assertEqual((error.source_text, kept.name), (row, "KEEP"))
            if os.getenv("SVRF_NATIVE_EXE"):
                root = json.loads(self.native(src, "--ast", "--spans"))
                self.assertEqual([offsets(n) for n in root["statements"]], [(0, len(row)), (len(row)+1, len(src))])
