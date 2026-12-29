"""Physical source locations and traversal costs for unchanged inputs."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from svrf_parser import ast, validate_svrf
from svrf_parser.expression_contexts import (
    LAYER_EXPRESSION, SCALAR_EXPRESSION, annotate_expression_contexts,
)
from svrf_parser.include_resolver import expand_includes, parse_document
from svrf_parser.source_map import SourceFile, SourceMap


_SITES = ("_layer_sites", "_via_site", "_member_sites", "_invalid_targets",
          "_field_sites", "_cmacro_sites", "_argument_sites", "_modifier_sites")


def hidden_sites(program):
    for index, node in enumerate(program.walk()):
        for field in _SITES:
            sites = getattr(node, field, None)
            if not sites:
                continue
            if isinstance(sites, ast.AstNode):
                sites = (sites,)
            items = sites.items() if isinstance(sites, dict) else enumerate(sites)
            for key, site in items:
                yield index, field, key, site.to_dict()


class SourceIdentityTests(unittest.TestCase):
    def check_identity(self, text):
        # Two contiguous segments of one occurrence force the ordinary remap.
        source = SourceFile("<deck>", text)
        mapping = SourceMap()
        mapping.append(text[:1], source, 0, (), 1)
        mapping.append(text[1:], source, 1, (), 1)
        mapping.finish()
        doc, errors = parse_document(text, source.filename, strict=True)
        self.assertEqual(errors, [])
        mapping.remap_program(doc.program, source)

        with patch.object(SourceMap, "_span", side_effect=AssertionError("unexpected identity remap")):
            result = validate_svrf(text, source.filename, strict=True, follow_includes=False)
        self.assertEqual(result.program.to_dict(), doc.program.to_dict())
        self.assertEqual(list(hidden_sites(result.program)), list(hidden_sites(doc.program)))
        return result.program

    def test_hidden_operands_and_inherited_destination(self):
        text = ("// leading trivia\r\nLAYER WireQ 1 2\r\nLAYER ViaQ 3\r\n"
                "CONNECT WireQ MissQ BY ViaQ\r\nATTACH TextQ WireQ\r\n"
                "GROUP GroupQ RuleQ\r\nLABEL ORDER WireQ TextQ\r\n"
                "DEVICE KITE WireQ ReedQ(TipQ) <PetalQ> CMACRO SproutQ PetalQ\r\n"
                "RuleQ { DFM RDB WireQ }\r\nOutQ = PUSH WireQ LOCATE TextQ LIGHT\r\n"
                "LAYER MAP 1 TEXTTYPE 0 1048576 65536\r\n"
                'LAYER Raw "Source" -3 Missing\r\n// trailing trivia\r\n')
        program = self.check_identity(text)
        self.assertEqual({field for _, field, _, _ in hidden_sites(program)}, set(_SITES))
        site, = (node for node in program.walk() if isinstance(node, ast.RdbDestination))
        self.assertEqual((site.filename, site.source_text, site.start_offset),
                         ("<deck>", "", text.index(" }")))

    def test_protected_and_split_tvf_spans(self):
        self.check_identity("#DECRYPT\r\nLAYER InQ 1\r\nPartQ { COPY InQ }\r\n#ENDCRYPT\r\n"
                            "#ENCRYPT opaque\r\n#ENDCRYPT\r\n")
        self.check_identity("#!tvf\r\ntvf::VERBATIM {LAYER WireQ 1}\r\n"
                            "tvf::VERBATIM {OutQ = SIZE WireQ}; # outside\r\ntvf::VERBATIM {BY 2}\r\n")

    def test_no_include_has_one_line_index_and_no_tree_walk(self):
        text = "// header\rLAYER WireQ 1\r\nRuleQ { COPY WireQ }\n// tail"
        expansion = expand_includes(text, "<deck>")
        root = expansion.sources["<deck>"]
        self.assertIs(expansion.source_map._line_starts, root.line_starts)
        doc, errors = parse_document(text, root.filename, strict=True)
        self.assertEqual(errors, [])
        with patch.object(ast.Program, "walk", side_effect=AssertionError("unnecessary tree walk")):
            expansion.source_map.remap_program(doc.program, root)
        self.assertEqual(doc.program.span, ((1, 1), (4, 8)))
        self.assertEqual(doc.program.source_text, text)

    def test_only_child_retains_include_stack_and_hidden_sites(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            child = directory / "child"
            middle = directory / "middle"
            child.write_bytes(b"// file\r\nCONNECT FirstQ SecondQ BY ViaQ\r\n")
            middle.write_bytes(b"INCLUDE child\r\n")
            text = "INCLUDE middle\r\n"
            result = validate_svrf(text, "<deck>", strict=True, run_directory=directory,
                                   classify_external=False)
            self.assertEqual(result.program.source_text, text)
            connect, = result.program.statements
            for site in (connect, *connect._layer_sites, connect._via_site):
                self.assertEqual((site.filename, site.include_stack), (str(child), ("<deck>", str(middle))))
                self.assertEqual(site.line, 2)
            self.assertEqual(connect._via_site.source_text, "ViaQ")


class ContextTraversalTests(unittest.TestCase):
    def test_nested_queries_are_pruned_per_role_not_across_invocations(self):
        visits = []

        class CountedRef(ast.LayerRef):
            def iter_fields(self, include_position=False):
                visits.append(self.name)
                yield from super().iter_fields(include_position)

        leaf = CountedRef("WireQ")
        shared = ast.BinaryOp("+", leaf, ast.StringLiteral("QuotedQ"))
        expr = ast.DRCOp("SIZE", operands=[shared], modifiers=[("BY", shared)])
        for _ in range(80):
            expr = ast.DRCOp("SIZE", operands=[expr], modifiers=[("BY", ast.NumberLiteral(1))])
        tree = ast.Program([ast.LayerAssignment("OutQ", expr)])
        for name in ("WireQ", "OtherQ"):
            leaf.name = name
            visits.clear()
            contexts = annotate_expression_contexts(tree)
            self.assertEqual(contexts.get(shared), {LAYER_EXPRESSION, SCALAR_EXPRESSION})
            self.assertEqual(contexts.grid_layer_names, {name.upper(), "QUOTEDQ"})
            self.assertEqual(contexts.scalar_bound_names, {name.upper(), "QUOTEDQ"})
            self.assertLessEqual(len(visits), 2)
        self.assertEqual([n for n in tree.walk() if n is leaf], [leaf, leaf])
