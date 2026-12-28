"""Operand ownership and numeric restrictions for property sizing."""

from tests.parser_checks import CrossParserChecks


class DfmSizeContracts(CrossParserChecks):
    def test_wrapped_input_and_mask_before_infix(self):
        for side in ("INSIDE", "OUTSIDE"):
            src = ("LAYER Src::A 1\nLAYER B 2\nR {\n"
                   "Out = DFM SIZE\nSrc::\nA BY\n"
                   f"Tag::delta {side} OF B\nSrc::A AND B\n}}")
            with self.subTest(side=side):
                tree, _ = self.trees(src)
                self.check(src)
                out, following = tree.statements[-1].body
                op = out.expression
                self.assertEqual(op.operands[0].name, "SRC::A")
                by, mask = op.modifiers
                self.assertEqual((by.kind, by.arguments[0].name), ("BY", "Tag::delta"))
                self.assertEqual((mask.kind, mask.arguments[0].name), (side+" OF", "B"))
                self.assertEqual((following.op, following.left.name), ("AND", "SRC::A"))

    def test_infix_does_not_supply_missing_operand(self):
        for tail in ("", " A BY", " A BY P STEP"):
            with self.subTest(tail=tail):
                src = "R {\nOut = DFM SIZE"+tail+"\nSrc::A INSIDE B\n}"
                self.check(src, "validation.parse_error", "Src")

    def test_merge_selector_or_following_layer(self):
        for word in ("MIN", "MAX", "AVG"):
            src = (f"LAYER A 1\nLAYER {word} 2\nR {{\n"
                   f"X = DFM SIZE A BY P OVERUNDER\n{word}\n"
                   f"Y = DFM SIZE A BY P OVERUNDER\n{word} AND A\n}}")
            with self.subTest(word=word):
                tree, _ = self.trees(src)
                self.check(src)
                x, y, following = tree.statements[-1].body
                selector, = x.expression.modifiers[-1].arguments
                self.assertEqual(selector.kind, word)
                self.assertEqual(y.expression.modifiers[-1].arguments, [])
                self.assertEqual((following.op, following.left.name), ("AND", word))

    def test_named_numeric_operands(self):
        prefix = "VARIABLE Delta -2\nVARIABLE Inc 1\nOut = DFM SIZE 1 BY "
        for tail, code, site in (
            ("Inc STEP 0", "property", "Inc"),
            ("2 STEP Inc", "property", "2"),
            ("P STEP (delta)", "step", "(delta)"),
            ("Delta STEP P UNDEROVER", "distance", "Delta"),
            ("Delta STEP P OVERUNDER AVG", "distance", "Delta"),
        ):
            with self.subTest(tail=tail):
                self.check(prefix+tail, "semantic.dfm_size."+code, site)
        self.check(prefix+'("Delta") STEP Inc OVERUNDER MIN')
        self.check(prefix+'Inc STEP "Delta"')
        self.check(prefix+"Delta STEP P INSIDE OF 2")
        self.check("Out = DFM SIZE 1 BY Inc\nVARIABLE Inc 1")
