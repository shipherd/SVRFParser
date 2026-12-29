"""Primary operation dispatch, including the native layout of the shared trie."""

import json
import os
import unittest
from dataclasses import replace

from native.tests.check_tables import operation_tables, trie_rows
from svrf_parser.lexer import Lexer
from svrf_parser.operation_handlers import NAMED_OPERATION_PARSERS
from svrf_parser.operation_schema import OPERATION_SCHEMA_REGISTRY as REGISTRY, OperationSchemaRegistry
from svrf_parser.svrf_spec import OPERATION_SCHEMA_SPEC
from svrf_parser.tokens import TokenType as TT
from tests.parser_checks import CrossParserChecks


def resolve(text):
    tokens = Lexer("stub " + text).tokens()

    def next_word(i):
        while i < len(tokens) and tokens[i].type == TT.NEWLINE:
            i += 1
        return i

    return REGISTRY.resolve(tokens, 1, next_word)


class GrammarCompilerTests(CrossParserChecks):
    def test_primary_head_crosses_statement_window(self):
        for body, head in (
            ("DEVICE\nLAYER A", "DEVICE LAYER"),
            ("dev\r\n\r\nlayer M(N)", "DEVICE LAYER"),
            ("ENC\nRECTANGLE A", "ENC RECTANGLE"),
            ("DFM FILL\nWRAP A", "DFM FILL WRAP"),
            ("DFM\nFILL\nWRAP A", "DFM FILL WRAP"),
        ):
            with self.subTest(body=body):
                source = "LAYER A 1\nX = " + body + "\nLAYER B 2"
                tree, _ = self.trees(source)
                _, assignment, following = tree.statements
                self.assertEqual((assignment.expression.op, assignment.expression.source_text), (head, body))
                self.assertEqual(following.source_text, "LAYER B 2")
                self.check(source)

    def test_only_a_complete_primary_head_can_extend_the_window(self):
        for body, following in (
            ("ENC A", "RECTANGLE A"),
            ("DFM CREATE", "LAYER B 2"),
            ("DFM PATTERN", "FILTER = COPY A"),
            ("DFM CIRCLE", "ANALYZE { COPY A }"),
            ("DFM OTHER A", "LAYER B 2"),
            ("RET FOO A", "RECTANGLE A"),
        ):
            with self.subTest(body=body, following=following):
                tree, _ = self.trees("X = " + body + "\n" + following)
                first, second = tree.statements
                self.assertEqual((first.source_text, second.source_text), ("X = " + body, following))

    def test_dynamic_suffixes_across_lines(self):
        for body, head in (
            ("DFM\ncustom A", "DFM CUSTOM"),
            ("DFM\nPROPERTY A", "DFM PROPERTY"),
            ("RET\r\nfoo A", "RET FOO"),
            ("DFM DP\nTEST A", "DFM DP TEST"),
            ("DFM RET\nTEST A", "DFM RET TEST"),
            ("DFM\nDP\nTEST A", "DFM DP TEST"),
            ("DFM\nRET\nTEST A", "DFM RET TEST"),
        ):
            with self.subTest(body=body):
                tree, _ = self.trees("X = " + body + "\nLAYER B 2")
                assignment, following = tree.statements
                self.assertEqual((assignment.expression.op, assignment.expression.source_text), (head, body))
                self.assertEqual(following.source_text, "LAYER B 2")

    def test_voltage_variant_must_be_a_keyword(self):
        for word in ("ANALYZE", "INTERACT", "OVERRIDE"):
            for operand in (f'"{word}"', f"{word}::A"):
                with self.subTest(operand=operand):
                    body = "DFM DV " + operand
                    self.assertEqual(resolve(body).words, ("DFM", "DV"))
                    tree, _ = self.trees("X = " + body)
                    operation = tree.statements[0].expression
                    self.assertEqual(operation.op, "DFM DV")
                    self.assertEqual(operation.operands[0].source_text, operand)

    def test_dynamic_suffix_stops_at_statement_boundaries(self):
        for head, following in (
            ("RET", "FOO = COPY A"),
            ("DFM DP", "TEST { COPY A }"),
            ("DFM RET", "LAYER B 2"),
            ("DFM DV", "ANALYZE = COPY A"),
            ("DFM", "DRC MAXIMUM RESULTS ALL"),
            ("RET", "COPY 1"),
            ("DFM DP", "COPY A"),
            ("DFM", "CUSTOM::A"),
            ("RET", '"FOO"'),
        ):
            with self.subTest(head=head, following=following):
                tree, _ = self.trees("X = " + head + "\n" + following)
                first, second = tree.statements
                self.assertEqual((first.expression.op, second.source_text), (head, following))

    def test_device_layer_wraps_in_rule_but_not_top_level(self):
        tree, _ = self.trees("R { DEVICE\nLAYER A }")
        self.assertEqual(tree.statements[0].body[0].op, "DEVICE LAYER")
        tree, _ = self.trees("DEVICE\nLAYER A 1")
        self.assertEqual([s.source_text for s in tree.statements], ["DEVICE", "LAYER A 1"])

    @unittest.skipUnless(os.getenv("SVRF_NATIVE_EXE"), "Native statement boundaries")
    def test_native_device_does_not_consume_layer_declarations(self):
        # Python treats LAYER as part of the operation even with a declaration member.
        for declaration, kind in (("LAYER B 2", "LayerDef"), ("LAYER TEMPLATE 7", "LayerDef"),
                                  ("LAYER MAP 1 DATATYPE 2 3", "LayerMap")):
            with self.subTest(declaration=declaration):
                source = "X = DEVICE\n" + declaration
                first, second = json.loads(self.native(source, "--strict", "--ast"))["statements"]
                self.assertEqual((first["expression"]["op"], second["type"]), ("DEVICE", kind))

    def test_every_head_with_and_without_newlines(self):
        for entry in OPERATION_SCHEMA_SPEC.entries:
            for gap in (" ", "\n", "\r\n\n"):
                with self.subTest(head=entry.name, gap=gap):
                    text = gap.join(entry.head_prefix).lower()
                    result = resolve(text)
                    self.assertEqual(result.words, entry.head_prefix)
                    self.assertEqual(result.name, entry.name)
                    self.assertEqual(result.parse_strategy, entry.parse_strategy)
                    self.assertEqual(result.end_idx, len(Lexer("stub " + text).tokens()) - 1)

    def test_longest_terminal_and_dynamic_fallbacks(self):
        cases = (
            ("DEV LAYER input", "DEVICE LAYER", 3, "device_layer"),
            ("DFM PROP SELECT SECONDARY input", "DFM PROPERTY SELECT SECONDARY", 5, "dfm_select"),
            ("DFM PROPERTY SELECT other", "DFM PROPERTY", 3, "default"),
            ("DFM CREATE\nLAYER other", "DFM CREATE", 3, "default"),
            ('DFM OR\n"EDGE"', "DFM OR", 3, "dfm_or"),
            ("NET AREA\nother", "NET AREA", 3, "default"),
            ("NOT WITH other", "NOT", 2, "default"),
            ("DFM DV ANALYZE input", "DFM DV ANALYZE", 4, "default"),
            ("DFM RDB input", "DFM RDB", 3, "dfm_rdb"),
            ("RET\ncustom input", "RET CUSTOM", 4, "default"),
            ('"DFM" OR EDGE', '"DFM"', 2, "default"),
        )
        for text, name, end, strategy in cases:
            with self.subTest(text=text):
                result = resolve(text)
                self.assertEqual((result.name, result.end_idx, result.parse_strategy), (name, end, strategy))
        self.assertEqual(resolve("DFM PROPERTY SELECT other").modifier_family, "dfm_property")

    def test_common_prefix_is_visited_once(self):
        tokens = Lexer("DFM PROPERTY SELECT SECONDARY input").tokens()
        visited = []

        def advance(i):
            visited.append(i)
            return i

        result = REGISTRY.resolve(tokens, 0, advance)
        self.assertEqual(result.end_idx, 4)
        self.assertEqual(visited, [1, 2, 3])

    def test_native_ranges_are_sorted_disjoint_and_complete(self):
        rows = list(trie_rows(REGISTRY.heads))
        paths = [()]
        terminals = {}
        for i, (_, first, count, schema) in enumerate(rows):
            self.assertEqual(first, len(paths))
            children = [row[0] for row in rows[first:first + count]]
            self.assertEqual(len(children), count)
            self.assertEqual(children, sorted(set(children)))
            paths.extend(paths[i] + (word,) for word in children)
            if schema:
                terminals[paths[i]] = schema.name
        self.assertEqual(len(paths), len(rows))
        self.assertEqual(terminals, {e.head_prefix: e.name for e in OPERATION_SCHEMA_SPEC.entries})

    def test_native_output_is_independent_of_registration_order(self):
        reordered = OperationSchemaRegistry(reversed(REGISTRY.schemas))
        self.assertEqual(list(operation_tables(REGISTRY, NAMED_OPERATION_PARSERS)),
                         list(operation_tables(reordered, NAMED_OPERATION_PARSERS)))

    def test_invalid_specs_are_rejected(self):
        schema = REGISTRY.schemas[0]
        with self.assertRaisesRegex(ValueError, "Duplicate operation head"):
            OperationSchemaRegistry([schema, schema])
        for invalid in (replace(schema, head_prefix=()), replace(schema, family="unknown"),
                        replace(schema, name="OTHER")):
            with self.subTest(schema=invalid), self.assertRaises(ValueError):
                OperationSchemaRegistry([invalid])
        contract = OPERATION_SCHEMA_SPEC.contracts[0]
        with self.assertRaisesRegex(ValueError, "Duplicate operation contract"):
            OperationSchemaRegistry([], [contract, contract])
        with self.assertRaisesRegex(ValueError, "operand bounds"):
            OperationSchemaRegistry([], [replace(contract, min_operands=2, max_operands=1)])
        with self.assertRaisesRegex(ValueError, "alias"):
            OperationSchemaRegistry([replace(schema, name="DEV LAYER", head_prefix=("DEV", "LAYER"))])
        wide = replace(schema, head_prefix=("A", "B", "C", "D", "E"), name="A B C D E")
        with self.assertRaisesRegex(ValueError, "capacity"):
            list(operation_tables(OperationSchemaRegistry([wide]), {}))
        with self.assertRaisesRegex(ValueError, "Unreachable operation handlers"):
            list(operation_tables(REGISTRY, {"unregistered"}))
