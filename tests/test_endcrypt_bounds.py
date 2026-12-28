"""The enclosing grammar owns tokens after the protected block terminator."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class EndcryptBoundsTests(CrossParserChecks):
    def test_declaration_after_closed_property_and_wrapper(self):
        src = "[PROPERTY P\nP = 1\n]\n#ENCRYPT\nLAYER Inner 2\n#ENDCRYPT LAYER Outer 3"
        self.check(src)
        tree, _ = self.trees(src)
        prop, block, layer = tree.statements
        self.assertIsInstance(prop, ast.PropertyBlock)
        self.assertEqual(block.body[0].name, "INNER")
        self.assertEqual(block.end_offset, src.index("#ENDCRYPT") + len("#ENDCRYPT"))
        self.assertIsInstance(layer, ast.LayerDef)
        self.assertEqual((layer.name, layer.start_offset), ("OUTER", src.index("LAYER Outer")))

    def test_enclosing_delimiters(self):
        for head, close in (("[PROPERTY P", " ]"), ("RuleA {", "}")):
            with self.subTest(head=head):
                src = head + "\n#DECRYPT legacy\n#ENDCRYPT" + close + "\nLAYER Next 4"
                tree, _ = self.trees(src)
                owner, layer = tree.statements
                block, = owner.body
                self.assertEqual((block.directive, block.content), ("#DECRYPT", " legacy"))
                self.assertEqual(block.source_text, "#DECRYPT legacy\n#ENDCRYPT")
                self.assertEqual(owner.end_offset, src.index("\nLAYER"))
                self.assertEqual(layer.name, "NEXT")

    def test_conditional_boundaries(self):
        src = ("#IFDEF Flag\n#ENCRYPT #ENDCRYPT #ELSE\n"
               "#DECRYPT\nLAYER Other 5\n#ENDCRYPT #ENDIF")
        tree, _ = self.trees(src)
        branch, = tree.statements
        first, = branch.then_body
        second, = branch.else_body
        self.assertEqual(first.content, "")
        self.assertEqual(second.body[0].name, "OTHER")

    def test_opaque_bytes_and_comments(self):
        payload = "\x00\x1f|#ENDCRYPT|\r\n#ENDCRYPT_more"
        wrapper = "#ENCRYPT\r\n" + payload + "\r\n\t#eNdCrYpT"
        for separator in (" // ignored\r\n", " /* ignored */ "):
            with self.subTest(separator=separator):
                src = wrapper + separator + "LAYER After 6"
                tree, _ = self.trees(src)
                block, layer = tree.statements
                self.assertEqual((block.parse_status, block.content), ("opaque", payload))
                self.assertEqual(block.source_text, wrapper)
                self.assertEqual(layer.start_offset, src.index("LAYER"))
