"""Statement ownership after an LVS netlist property selector."""

from tests.parser_checks import CrossParserChecks


HEAD = "LVS NETLIST PROPERTY"


class NetlistPropertyBoundaries(CrossParserChecks):
    def test_required_property_before_prefix_boolean(self):
        for selector, prop, tail in (
            ("R", "gain", "AND 4 5"),
            ("Q(Fast)", '"Gate Rise"', "OR (4) 5"),
            ("M", "Local::Scale", "XOR 4 5"),
            ("R", "gain", "AND 4 > 1"),
            ("R", "gain", "NOT AND 4 5"),
        ):
            row = f"{HEAD} {selector} {prop}"
            for gap in (" ", " // next\r\n"):
                with self.subTest(row=row, tail=tail, gap=gap):
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    directive, operation = tree.statements
                    self.assertEqual((directive.source_text, operation.source_text), (row, tail))
                    self.assertEqual(directive.arguments[1].source_text, prop)

    def test_infix_keeps_its_input(self):
        prefix = "LAYER Strip 4\n"
        for prop, tail in (("", "Strip AND 5"), ("", "Strip AND COPY 5"), ("", "4 AND 5 6"),
                           ("", "Strip AND 5 CONNECTED"), (" gain", "Strip OR 5 6")):
            with self.subTest(prop=prop, tail=tail):
                row = HEAD + " R" + prop
                src = prefix + row + " " + tail
                tree, _ = self.trees(src)
                self.check(src, None if prop else "semantic.directive.missing_argument", row)
                _, directive, operation = tree.statements
                self.assertEqual((directive.source_text, operation.source_text), (row, tail))

    def test_compound_boolean_head(self):
        prefix = "SegA = INSIDE EDGE 1 2\nSegB = INSIDE EDGE 3 4\n"
        for prop, tail in (("", "SegA OR EDGE SegB"), (" gain", "OR EDGE SegA SegB")):
            with self.subTest(tail=tail):
                row = HEAD + " R" + prop
                src = prefix + row + " " + tail
                tree, _ = self.trees(src)
                self.check(src, None if prop else "semantic.directive.missing_argument", row)
                directive, operation = tree.statements[-2:]
                self.assertEqual((directive.source_text, operation.source_text), (row, tail))
