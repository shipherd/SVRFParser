"""Binary RDB operations parse on their own, but require a rule check to validate."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "DFM RDB GDS/OASIS"
# Match the listing's rows directly, independently of parser tokens and spans.
_ROW = re.compile(
    r'^(?P<head>DFM RDB (?:GDS|OASIS)) (?P<dest>"[^"\n]+") '
    r'(?P<layer1>\w+) (?P<number1>\d+)(?: (?P<layer2>\w+) (?P<number2>\d+))? '
    r'(?P<clause>METACELL (?P<cell>\w+))$', re.I | re.M
)


class ReferenceRdbBinaryScope(CrossParserChecks):
    def site(self, node, kind, span):
        self.assertIs(type(node), kind)
        self.assertEqual((node.start_offset, node.end_offset), span)

    def check_operations(self, tree, operations, rows, fmt):
        ctx = annotate_expression_contexts(tree)
        for op, row, count in zip(operations, rows, (1, 1, 2), strict=True):
            self.site(op, ast.DRCOp, row.span())
            self.assertEqual(row["head"].upper(), "DFM RDB " + fmt)
            self.assertEqual(op.op, row["head"].upper())
            self.assertFalse(op.constraints)
            dest, clause = op.modifiers
            self.site(dest, ast.RdbDestination, row.span("dest"))
            self.assertEqual(dest.kind, "FILE")
            self.assertTrue(dest.value == row["dest"][1:-1])
            self.site(clause, ast.DfmClause, row.span("clause"))
            self.assertEqual(clause.keywords, ["METACELL"])
            cell, = clause.arguments
            self.site(cell, ast.StringLiteral, row.span("cell"))
            self.assertTrue(cell.value == row["cell"])
            self.assertEqual(ctx.semantic_context_for(cell), "literal")

            self.assertEqual(row["layer2"] is not None, count == 2)
            self.assertEqual(len(op.operands), count)
            for i, mapping in enumerate(op.operands, 1):
                layer, number = f"layer{i}", f"number{i}"
                self.site(mapping, ast.RdbLayerMapping, (row.start(layer), row.end(number)))
                self.assertIsNone(mapping.datatype)
                self.site(mapping.layer, ast.LayerRef, row.span(layer))
                self.assertTrue(mapping.layer.name == row[layer].upper())
                self.assertEqual(ctx.semantic_context_for(mapping.layer), "layer")
                self.site(mapping.number, ast.NumberLiteral, row.span(number))
                self.assertTrue(mapping.number.value == int(row[number]))
                self.assertEqual(ctx.semantic_context_for(mapping.number), "scalar")

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_unwrapped_example_2(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src = dict(reference_pages(root, titles={TITLE}))[TITLE][1]
        rows = list(_ROW.finditer(src))
        self.assertTrue("\n".join(row[0] for row in rows) == src)
        tree, _ = self.trees(src)
        recovered, ds = parse_with_diagnostics(src)
        self.assertTrue(not ds and tree.structurally_equal(recovered))
        self.check_operations(tree, tree.statements, rows, "OASIS")

        errors = [("validation.no_svrf_constructs", "error", 0, len(src))]
        errors.extend(("semantic.rdb.scope", "error", *row.span()) for row in rows)
        for strict in (False, True):
            severity = "error" if strict else "warning"
            undefined = [("semantic.reference.undefined", severity, *row.span(field))
                         for row in rows for field in ("layer1", "layer2") if row[field]]
            self.check_diagnostics(src, errors + undefined, strict)

    def test_declared_layers_inside_rule(self):
        for fmt in ("GDS", "OASIS"):
            with self.subTest(fmt=fmt):
                src = ("LAYER SampleA 11\nLAYER SampleB 12\nLAYER SampleC 13\nLAYER SampleD 14\n"
                       "ExportCheck {\n"
                       f'DFM RDB {fmt} "sample.bin" SampleA 71 METACELL ExportMain\n'
                       f'DFM RDB {fmt} "sample.bin" SampleB 72 METACELL ExportMain\n'
                       f'DFM RDB {fmt.lower()} "sample.bin" SampleC 73 SampleD 74 METACELL ExportAlt\n'
                       "}\n")
                tree, _ = self.trees(src)
                rule = tree.statements[-1]
                self.assertIsInstance(rule, ast.RuleCheckBlock)
                self.check_operations(tree, rule.body, _ROW.finditer(src), fmt)
                for strict in (False, True):
                    self.check_diagnostics(src, [], strict)
