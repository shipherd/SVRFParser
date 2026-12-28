"""Statement ownership and literal spelling in multiplier declarations."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "LVS SPICE MULTIPLIER NAME"


class SpiceMultiplierEdges(CrossParserChecks):
    def test_repeated_settings_keep_literal_spelling(self):
        names = (r'"Co\"unt\\Key"', r"'co\"unt\\key'", '"AND"', '"AND"', 'ScaleId', 'scaleid')
        row = HEAD + " " + " ".join(names)
        src = row + " " + row
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual(len(tree.statements), 2)
        for node in tree.statements:
            self.assertEqual([arg.source_text for arg in node.arguments], list(names))
            self.assertEqual([arg.value for arg in node.arguments[:4]],
                             ['Co"unt\\Key', 'co"unt\\key', "AND", "AND"])
            self.assertEqual([arg.name for arg in node.arguments[4:]], ["ScaleId", "scaleid"])

    def test_prefix_operations_do_not_take_the_last_name(self):
        row = HEAD + ' "NOT"'
        wrapped = "AND 31\n" + " " * (len(row)+3) + "32"
        for tail in ("NOT INTERACT 31 32", "NOT INSIDE EDGE 31 32", "NOT WITH WIDTH 31 > 2",
                     wrapped, "AND 31 LAYER::MaskId", "INSIDE EDGE 31 32", "AND 31 > 2",
                     'AND 31 "CONNECTED"', "NOT ANGLE 31 > 2"):
            with self.subTest(tail=tail):
                tree, _ = self.trees(row + " " + tail)
                self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_infix_keeps_its_left_operand(self):
        row = HEAD + " ScaleId"
        for tail in ("31 INSIDE EDGE 32", "31 NOT INSIDE EDGE 32", "31 WITH WIDTH > 2",
                     "31 NET INTERACT 32 > 1", '"ScopeId" INTERACT 32 SINGULAR ALSO',
                     '"ScopeId" TOUCH EDGE 32', "(COPY 31) WITH WIDTH > 2",
                     "31 AND 32 33", "(COPY 31) AND 32 33", "31 AND > 2",
                     '"ScopeId" AND 32 NOT CONNECTED', '"ScopeId" AND 32 CONNECTED',
                     '"ScopeId" TOUCH EDGE 32 ENDPOINT ONLY'):
            with self.subTest(tail=tail):
                tree, _ = self.trees(row + "\n" + tail)
                self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_qualified_quoted_name_before_prefix(self):
        row = HEAD + ' GainId::\n "AND"'
        tail = "AND 31 32"
        tree, _ = self.trees(row + " " + tail)
        first, second = tree.statements
        arg, = first.arguments
        self.assertIsInstance(arg, ast.TraceName)
        self.assertEqual(arg.name, 'GainId::"AND"')
        self.assertEqual((first.source_text, second.source_text), (row, tail))

    def test_dangling_separator_leaves_infix_intact(self):
        row = HEAD + " GainId::"
        tail = "31 WITH WIDTH > 2"
        src = row + "\n" + tail
        self.check(src, "validation.parse_error", "::")
        tree, _ = parse_with_diagnostics(src)
        self.assertIsInstance(tree.statements[0], ast.ErrorNode)
        self.assertEqual([n.source_text for n in tree.statements], [row, tail])
