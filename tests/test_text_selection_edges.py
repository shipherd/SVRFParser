"""Names and selectors at WITH TEXT statement boundaries."""

from tests.parser_checks import CrossParserChecks


class TextSelectionEdges(CrossParserChecks):
    def test_wrapped_command_words(self):
        declarations = "LAYER Mask 7\nLAYER Port 8\n"
        for head in ("WITH TEXT\nMask", "Mask NOT WITH TEXT"):
            for gap in (" ", " // wrap\r\n"):
                with self.subTest(head=head, gap=gap):
                    src = declarations + "X = " + head + gap + "DrC" + gap + "Port"
                    tree, _ = self.trees(src)
                    layer, name, labels = tree.statements[-1].expression.operands
                    self.assertEqual((layer.name, name.name, labels.name), ("MASK", "DrC", "PORT"))
                    self.check(src)

    def test_selector_owns_its_keywords(self):
        for word, selector in (("Text", "DEPTH >= 2"), ("Layout", "CASE SENSITIVE"),
                               ("Port", "DEPTH < 3"), ("Mask", "PRIMARY ONLY"),
                               ("Path", "DEPTH >= 2"), ("With", "CASE SENSITIVE")):
            for prefix, expected in (("7 WITH TEXT", word), ("NOT WITH TEXT 7 Tag", word.upper())):
                with self.subTest(word=word, prefix=prefix):
                    src = f"X = {prefix}\n{word} {selector} INSIDE OF CELL\nLvS\nK = COPY 8"
                    tree, _ = self.trees(src)
                    assignment, kept = tree.statements
                    op = assignment.expression
                    arg = op.operands[-1]
                    self.assertEqual((arg.source_text, arg.name), (word, expected))
                    option, cell = op.modifiers
                    self.assertEqual((option.source_text, cell.arguments[0].name, kept.name),
                                     (selector, "LvS", "K"))

    def test_operator_alias_as_text_layer(self):
        tree, _ = self.trees("X = 7 WITH TEXT Tag\nIn PRIMARY ONLY")
        op = tree.statements[0].expression
        self.assertEqual((op.operands[2].name, op.modifiers[0].kind), ("IN", "PRIMARY ONLY"))

    def test_qualified_names_after_wrap(self):
        src = "X = 7 NOT WITH TEXT\nText::Tag INSIDE OF CELL\nDrc::Top"
        tree, _ = self.trees(src)
        op = tree.statements[0].expression
        self.assertEqual((op.operands[1].name, op.modifiers[0].arguments[0].name),
                         ("Text::Tag", "Drc::Top"))
        self.check(src)

    def test_text_name_with_one_layer_not_coordinates(self):
        for suffix in ("", " PRIMARY ONLY"):
            src = "X = 7 WITH TEXT\nText 3" + suffix + "\nTEXT 3 4"
            tree, _ = self.trees(src)
            assignment, directive = tree.statements
            _, name, layer = assignment.expression.operands
            self.assertEqual((name.name, layer.value, directive.source_text), ("Text", 3, "TEXT 3 4"))

    def test_complete_following_statements(self):
        for tail in ("TEXT DEPTH PRIMARY", "TEXT 3 4", "LAYOUT CASE YES", "DRC CHECK TEXT ALL",
                     "Mask = COPY 8", "Port { COPY 8 }", "7 AND 8", "PATH LENGTH 7 > 2"):
            for name in ("", " Tag"):
                with self.subTest(tail=tail, name=name):
                    row = "X = 7 WITH TEXT" + name
                    tree, _ = self.trees(row + "\n" + tail)
                    self.assertEqual([s.source_text for s in tree.statements], [row, tail])
