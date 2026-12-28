"""Operation lookahead after stranded command prefixes."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class PrefixOperationEdges(CrossParserChecks):
    def test_independent_operations(self):
        for head, tail, kind in (
            ("DRC", "CELL::X OR 1", ast.BinaryOp),
            ("ERC", "CELL:X AND 2", ast.BinaryOp),
            ("LAYOUT", "MERGE::X OR 1", ast.BinaryOp),
            ("DRC MAXIMUM", "CELL::X OR 1", ast.BinaryOp),
            ("SOURCE", "X::Y AREA > 1", ast.DRCOp),
            ("ERC", "CELL::X PERIMETER < 3", ast.DRCOp),
            ("DRC", "(COPY 1)", ast.UnaryOp),
            ("ERC", "((COPY 1))", ast.UnaryOp),
            ("LAYOUT INPUT", "(1 OR 2)", ast.BinaryOp),
            ("SOURCE", "(1 AREA > 1)", ast.DRCOp),
            ("SOURCE", "(X::Y AND 2)", ast.BinaryOp),
            ("LAYOUT", "MERGE (1 OR 2)", ast.UnaryOp),
        ):
            for gap in (" ", "\n"):
                with self.subTest(head=head, tail=tail, gap=gap):
                    src = head + gap + tail
                    for strict in (False, True):
                        self.check(src, "semantic.directive.missing_argument", head, strict=strict)
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertIsInstance(first, ast.Directive)
                    self.assertEqual((first.keywords, first.arguments), (head.split(), []))
                    self.assertIsInstance(second, kind)
                    self.assertEqual((first.source_text, second.source_text), (head, tail))

    def test_fields_and_aliases(self):
        for head, field in (("DRC", "CELL::X"), ("ERC", "CELL:X"), ("LAYOUT", "MERGE::X"),
                            ("SOURCE", "(2 + 3)"), ("SOURCE", "(COPY::X)"), ("DRC PRINT", "AREA::X")):
            src = head + " " + field
            with self.subTest(src=src):
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                self.assertTrue(node.arguments)
        tree, _ = self.trees("DRC::X OR 1")
        self.assertEqual(tree.statements[0].left.name, "DRC::X")
