"""DFM ASSERT operand boundaries and recovery after malformed fields."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class DfmAssertContracts(CrossParserChecks):
    def test_qualified_postfix_inputs(self):
        for fields in ("LAYERS [EDGE] EDGE::a", "NUMBER [GRID] 1 + GRID::a", "SCOPE GLOBAL"):
            for following in ("LOCAL::b AREA > 1", "NUMBER::b WITH WIDTH > 1", "EDGE::b COPY"):
                for gap in (" ", "\n"):
                    with self.subTest(fields=fields, following=following, gap=gap):
                        first = "DFM ASSERT " + fields
                        tree, _ = self.trees(first + gap + following)
                        self.assertEqual([n.source_text for n in tree.statements], [first, following])

    def test_function_name_as_qualifier(self):
        for value in ("ABS::n", "2 * ABS::n"):
            first = "DFM ASSERT NUMBER [INTEGER] " + value
            following = "(COPY a) AND b"
            tree, _ = self.trees(first + " " + following)
            node, op = tree.statements
            self.assertEqual(node.arguments[0].arguments[-1].source_text, value)
            self.assertEqual(op.source_text, following)

    def test_no_geometry_or_bracket_fields_inside_numbers(self):
        for value, site in (("([2])", "["), ("MAX(1, [2])", "["),
                            ("(2 ALSO)", "ALSO"), ("(1\nSINGULAR)", "SINGULAR")):
            with self.subTest(value=value):
                self.check("DFM ASSERT NUMBER [INTEGER] " + value, "validation.parse_error", site)
        self.trees("DFM ASSERT NUMBER [INTEGER] (2 + ALSO::n) MAX(1, n::SINGULAR)")

    def test_recover_whole_operand_list(self):
        for fields, site in (("LAYERS [EDGE eDge] a::COPY", "eDge"),
                             ("NUMBER [GRID INTEGER grid] 2 + a::LAYER", "grid"),
                             ("NUMBER (1 + ) 2", ")"), ("NUMBER MAX(1,) a::COPY", ")")):
            bad = "DFM ASSERT " + fields
            self.check(bad, "validation.parse_error", site)
            for gap in (" ", "\n"):
                for following in ("DFM ASSERT SCOPE GLOBAL", "b::COPY AND c", "LAYER d 3", "b::c AREA > 1"):
                    with self.subTest(fields=fields, following=following, gap=gap):
                        src = bad + gap + following
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))
