"""Quoted layer names in PERC current-density constraints."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class PercReferenceCases(CrossParserChecks):
    def test_current_density_layer_requires_closing_quote(self):
        for scope, quote in (("", '"'), ("Chip::", "'")):
            with self.subTest(scope=scope):
                prefix = f"LAYER {scope}Rail 7\nPERC LDL CD {scope}"
                field = quote + "Rail"
                tail = "\nCONSTRAINT VALUE 3\nLAYER Keep 8"
                valid = prefix + field + quote + tail
                self.trees(valid)
                self.check(valid)

                src = prefix + field + tail
                self.check(src, "validation.parse_error", field)
                tree, _ = parse_with_diagnostics(src)
                _, error, following = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(following.source_text, "LAYER Keep 8")
