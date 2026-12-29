"""Configuration traversal, validation lifetime and diagnostic order."""

import unittest
from unittest.mock import patch

from svrf_parser import ast, configuration_index, parse, typed_directives
from svrf_parser.configuration_index import ConfigurationIndex
from svrf_parser.preprocessor_guards import GuardIndex, configuration_rows
from svrf_parser.semantic import validate_semantics
from svrf_parser.semantic_symbols import build_symbol_table


def count_walks():
    return patch.object(configuration_index, "_walk_rows", wraps=configuration_index._walk_rows)


class ConfigurationIndexTests(unittest.TestCase):
    def test_resolve_extends_exact_prefix_even_when_unreachable(self):
        tail = ast.IfDef("TAIL")
        nested = ast.IfDef("MODE", then_body=[tail])
        outer = ast.IfDef("MODE", then_body=[nested])
        guards = GuardIndex([outer])
        path = [(id(outer), True)]
        yes = guards.resolve(path)
        expected = guards.arm(yes, id(tail), True)
        with patch.object(guards, "arm", wraps=guards.arm) as arm:
            path.append((id(nested), False))
            self.assertIsNone(guards.resolve(path))
            self.assertIsNone(guards.resolve([(id(tail), True), *path]))
            self.assertEqual(arm.call_count, 2)
            path[-1] = (id(nested), True)
            self.assertIs(guards.resolve(path), yes)
            self.assertIs(guards.resolve([(id(tail), True), *path]), expected)
            self.assertEqual(arm.call_count, 4)

    def test_expansion_preserves_occurrences_regions_and_certainty(self):
        shared, unreachable = ast.Directive(), ast.Directive()
        include = ast.Include()
        runtime = ast.IfExpr(then_body=[shared], elseifs=[(None, [include])], else_body=[shared])
        nested = ast.IfDef("MODE", then_body=[shared], else_body=[unreachable])
        choice = ast.IfDef("MODE", then_body=[nested, runtime], else_body=[shared])
        opaque = ast.EncryptedBlock(body=[unreachable])
        rule = ast.RuleCheckBlock(body=[unreachable])
        statements = [ast.TvfScript(body=[ast.EncryptedBlock(body=[choice], parse_status="plaintext")]),
                      opaque, rule]
        guards = GuardIndex(statements)
        yes = guards.arm(guards.root, id(choice), True)
        no = guards.arm(guards.root, id(choice), False)
        expected = [(shared, yes, True), (shared, yes, False), (include, yes, False),
                    (shared, yes, False), (shared, no, True), (opaque, guards.root, True),
                    (rule, guards.root, True)]
        with ConfigurationIndex(statements, guards) as index, count_walks() as walk:
            self.assertEqual(list(index), statements)
            walk.assert_not_called()
            first = configuration_rows(index, guards)
            self.assertEqual(next(first), expected[0])
            self.assertEqual(list(configuration_rows(index, guards)), expected)
            self.assertEqual(list(first), expected[1:])
            self.assertEqual(walk.call_count, 1)

            # A nested call starting in an existing region is not a root query.
            self.assertEqual(list(configuration_rows(index, guards, no)),
                             [(shared, no, True), (opaque, no, True), (rule, no, True)])
            other = GuardIndex(statements)
            self.assertEqual(list(configuration_rows(index, other)), list(configuration_rows(statements, other)))

    def test_unused_and_over_limit_views_do_not_cache(self):
        with count_walks() as walk:
            self.assertEqual(validate_semantics(parse("LAYER Wire 1")), [])
            walk.assert_not_called()

        rows = parse("DRC CHECK TEXT ALL\nLAYOUT PRESERVE CASE NO\nDRC CHECK TEXT NONE").statements
        families = {typed_directives.drc_check_text, typed_directives.layout_preserve_case}
        for statements in (rows, [ast.TvfScript(body=rows)]):
            guards = GuardIndex(statements)
            expected = list(configuration_rows(statements, guards))
            with patch.object(configuration_index, "_ROW_LIMIT", 2):
                with ConfigurationIndex(statements, guards) as index:
                    self.assertEqual(index.directive_views(families), {})
                with ConfigurationIndex(statements, guards) as index, count_walks() as walk:
                    for _ in range(2):
                        self.assertEqual(list(configuration_rows(index, guards)), expected)
                    self.assertEqual(walk.call_count, 2)

    def test_exception_releases_cached_rows(self):
        statements = [ast.Directive()]
        guards = GuardIndex(statements)
        index = ConfigurationIndex(statements, guards)
        with self.assertRaises(RuntimeError), index:
            self.assertEqual(list(configuration_rows(index, guards)), [(statements[0], guards.root, True)])
            raise RuntimeError("interrupted check")
        statements.clear()
        self.assertEqual(list(configuration_rows(index, guards)), [])

    def test_revalidation_with_the_same_symbol_table_reads_current_statements(self):
        program = parse("DRC CHECK TEXT ALL\nLAYOUT PRESERVE CASE NO")
        table, _ = build_symbol_table(program.statements)
        self.assertEqual(validate_semantics(program, symbol_table=table), [])
        program.statements.append(program.statements[0])
        duplicate, = validate_semantics(program, symbol_table=table)
        self.assertEqual(duplicate.code, "semantic.results.duplicate")
        program.statements.pop()
        self.assertEqual(validate_semantics(program, symbol_table=table), [])

    def test_mixed_checks_share_a_walk_without_reordering_diagnostics(self):
        program = parse("""Wide = SIZE 1 BY 2
DRC RESULTS DATABASE out.ascii ASCII
DRC CHECK TEXT ALL
LAYOUT PRESERVE CASE YES
DRC MAGNIFY DENSITY 1
DRC RESULTS DATABASE other.ascii ASCII
DRC CHECK TEXT RFI
LAYOUT PRESERVE CASE NO
DRC MAGNIFY DENSITY 0
""", strict=True)
        with patch.object(configuration_index, "_ROW_LIMIT", 0), count_walks() as walk:
            streamed = validate_semantics(program)
            self.assertEqual(walk.call_count, 5)
        with count_walks() as walk:
            indexed = validate_semantics(program)
            self.assertEqual(walk.call_count, 1)
        self.assertEqual(indexed, streamed)
        self.assertEqual([d.line for d in indexed], [9, 6, 9, 7, 8])

    def test_directive_selections_keep_interleaved_heads_and_partial_coverage(self):
        program = parse("""DRC CHECK TEXT ALL
ERC CHECK TEXT ALL
#IFDEF MODE
LAYOUT PRESERVE CASE NO
ERC CHECK TEXT NONE
#ENDIF
DRC CHECK TEXT NONE
LAYOUT PRESERVE NET CASE YES
ERC CHECK TEXT RFI
""", strict=True)
        with patch.object(configuration_index, "_ROW_LIMIT", 0):
            expected = validate_semantics(program)
        visited = []

        def observe(statements, guards):
            for row in configuration_rows(statements, guards):
                visited.append(row[0].line)
                yield row

        with patch.object(typed_directives.drc_check_text, "configuration_rows", observe), \
                patch.object(typed_directives.layout_preserve_case, "configuration_rows", observe):
            diagnostics = validate_semantics(program)
        self.assertEqual(visited, [1, 2, 5, 7, 9, 4, 8])
        self.assertEqual(diagnostics, expected)
        self.assertEqual([(d.line, d.severity) for d in diagnostics],
                         [(5, "error"), (7, "error"), (9, "error"), (8, "warning")])

    def test_local_program_has_separate_rows_and_finishes_first(self):
        program = parse("DRC CHECK TEXT ALL\nLAYOUT PRESERVE CASE NO\nDRC CHECK TEXT NONE")
        body = parse("LAYOUT PRESERVE CASE NO\nDRC CHECK TEXT ALL\nLAYOUT PRESERVE CASE YES").statements
        program.statements.insert(1, ast.LocalSvrf(body=body))
        with count_walks() as walk:
            diagnostics = validate_semantics(program)
        self.assertEqual(walk.call_count, 2)
        self.assertEqual([d.code for d in diagnostics],
                         ["semantic.layout_preserve_case.duplicate", "semantic.results.duplicate"])
