"""Check the published DEF listings as written, without adding rules or layer declarations."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "DFM RDB DEF"
_FIELD = re.compile(r'"[^"]*"|\S+')


def _operations(src):
    # One header or option per line in the worked listings. Ignore separator comments.
    groups = []
    for line in re.finditer(r"[^\n]+", src):
        if not line[0].strip() or line[0].lstrip().startswith("//"):
            continue
        fields = list(_FIELD.finditer(src, *line.span()))
        if fields[0][0].upper() == "DFM":
            groups.append([])
        groups[-1].append(fields)
    return groups


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceRdbDef(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.examples = dict(reference_pages(root, titles={TITLE}))[TITLE]
        cls.listings = dict(reference_pages(root, titles={TITLE}, all_pre=True))[TITLE]

    def test_unwrapped_operations(self):
        for index, count in enumerate((1, 1, 2), 1):
            with self.subTest(block=index):
                src = self.examples[index-1]
                groups = _operations(src)
                self.assertEqual(len(groups), count)
                tree, _ = self.trees(src)
                recovered, ds = parse_with_diagnostics(src)
                self.assertTrue(not ds and tree.structurally_equal(recovered))
                ctx = annotate_expression_contexts(tree)
                errors = [("validation.no_svrf_constructs", "error", 0, len(src))]
                warnings = []
                for op, (header, *rows) in zip(tree.statements, groups, strict=True):
                    span = (header[0].start(), rows[-1][-1].end())
                    self.assertEqual((op.op, op.start_offset, op.end_offset), (TITLE, *span))
                    errors.append(("semantic.rdb.scope", "error", *span))
                    dest, *clauses = op.modifiers
                    self.assertEqual((dest.kind, dest.start_offset, dest.end_offset), ("FILE", *header[3].span()))
                    self.assertTrue(dest.value == header[3][0].strip('"'))
                    inputs = list(zip(op.operands, header[4:], strict=True))
                    for clause, row in zip(clauses, rows, strict=True):
                        site = (row[0].start(), row[-1].end())
                        self.assertEqual((clause.start_offset, clause.end_offset), site)
                        key = row[0][0].upper()
                        if key == "LAYERMAP":
                            inputs.append((clause.layer, row[3]))
                            literals = [(clause.output, row[1])]
                        elif key in {"VIASTACK", "NETPROPERTYNAME", "OUTPUTLEF", "SUMMARYREPORT", "RDBPATH"}:
                            self.assertEqual(clause.keywords, [key])
                            literals = zip(clause.arguments, row[1:], strict=True)
                        else:
                            self.assertTrue(clause.keywords == [m[0].upper() for m in row])
                            self.assertFalse(clause.arguments)
                            if key == "NETMODE":
                                warnings.append(("semantic.rdb.def_example_spelling", *site))
                            continue
                        for value, field in literals:
                            self.assertEqual(ctx.semantic_context_for(value), "literal")
                            self.assertEqual((value.start_offset, value.end_offset), field.span())
                            self.assertTrue(value.value == field[0].strip('"'))
                    for layer, field in inputs:
                        self.assertEqual(ctx.semantic_context_for(layer), "layer")
                        self.assertEqual((layer.start_offset, layer.end_offset), field.span())
                        self.assertTrue(layer.name == field[0].upper())
                        warnings.append(("semantic.reference.undefined", *field.span()))
                for strict in (False, True):
                    severity = "error" if strict else "warning"
                    self.check_diagnostics(src, errors + [(code, severity, a, b) for code, a, b in warnings], strict)

    def test_non_decks(self):
        # The final example illustrates via mapping, not an SVRF operation.
        # The earlier FIX illustration has a destination but no input layer.
        for src in (self.examples[3], self.listings[4]):
            with self.assertRaises(ParseError):
                parse(src, strict=True)
            tree, ds = parse_with_diagnostics(src)
            self.assertTrue(ds)
            self.assertFalse(any(isinstance(n, ast.DRCOp) and n.op == TITLE for n in tree.walk()))
            if os.getenv("SVRF_NATIVE_EXE"):
                self.native(src, "--strict", "--ast", rc=1)
                self.assertTrue(json.loads(self.native(src, "--ast")) == json.loads(json.dumps(tree.to_dict(False))))

        # Both longer illustrations omit parts of the deck with ellipses.
        for src in (self.listings[10], self.listings[11]):
            self.assertIn("\u2026", src)
            for strict in (False, True):
                result = validate_svrf(src, strict=strict, follow_includes=False)
                self.assertEqual([d.code for d in result.diagnostics], ["validation.lexer_error"])
                if os.getenv("SVRF_NATIVE_EXE"):
                    flags = ["--strict"] if strict else []
                    ds = json.loads(self.native(src, *flags, "--validate", "--no-includes", "--diagnostics", rc=1))
                    self.assertEqual([d["code"] for d in ds], ["validation.lexer_error"])
