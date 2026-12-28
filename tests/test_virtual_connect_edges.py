"""Virtual connection fields adjacent to other statements."""
from tests.parser_checks import CrossParserChecks


class VirtualConnectEdgeTests(CrossParserChecks):
    def test_continued_name_before_directive(self):
        for following in ("EXPAND CELL Leaf", "DFM SELECT CHECK Sample"):
            with self.subTest(following=following):
                src = "VIRTUAL CONNECT NAME\nRail " + following
                tree, _ = self.trees(src)
                row, other = tree.statements
                self.assertEqual(row.arguments[0].name, "Rail")
                self.assertEqual(other.source_text, following)
                self.check(src)

    def test_continued_name_before_prefix_operation(self):
        src = "R {\nVIRTUAL CONNECT NAME\nRail COPY 1\n}"
        tree, _ = self.trees(src)
        row, operation = tree.statements[0].body
        self.assertEqual(row.arguments[0].name, "Rail")
        self.assertEqual(operation.source_text, "COPY 1")
        self.check(src)

    def test_missing_field_before_infix_operation(self):
        for tail, op, code, site in (
            ("NAME", "1 AND 2", "missing_net", "VIRTUAL CONNECT NAME"),
            ("BOX NAME", '"Wire" AND 2', "missing_net", "VIRTUAL CONNECT BOX NAME"),
            ("NAME Rail CELL", "M:1 AND 2", "missing_selector", "CELL"),
            ("NAME Rail CELL LIST", "1 AREA < 3", "missing_selector", "CELL LIST"),
            ("REPORT", "1 INTERACT 2", "report", "VIRTUAL CONNECT REPORT"),
        ):
            with self.subTest(tail=tail):
                row = "VIRTUAL CONNECT " + tail
                src = "LAYER Wire 1\nR {\n" + row + "\n" + op + "\n}"
                tree, _ = self.trees(src)
                first, second = tree.statements[-1].body
                self.assertEqual((first.source_text, second.source_text), (row, op))
                self.check(src, "semantic.virtual_connect." + code, site)

    def test_missing_field_before_directive(self):
        following = "VIRTUAL CONNECT DEPTH ALL"
        for tail, code, site in (
            ("NAME", "missing_net", "VIRTUAL CONNECT NAME"),
            ("NAME Rail CELL LIST", "missing_selector", "CELL LIST"),
            ("REPORT", "report", "VIRTUAL CONNECT REPORT"),
        ):
            for space in (" ", "\n"):
                with self.subTest(tail=tail, space=space):
                    row = "VIRTUAL CONNECT " + tail
                    src = row + space + following
                    tree, _ = self.trees(src)
                    self.assertEqual([s.source_text for s in tree.statements], [row, following])
                    self.check(src, "semantic.virtual_connect." + code, site)
