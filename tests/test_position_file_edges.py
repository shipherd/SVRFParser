"""Statement boundaries around a PEX netlist filename or position switch."""

from tests.parser_checks import CrossParserChecks


POSITION = "PEX NETLIST POSITION FILE"
SELECT = "PEX NETLIST SELECT FILE"


class PositionFileEdges(CrossParserChecks):
    def test_following_layer_input_is_not_a_filename(self):
        for head, code in ((POSITION, "semantic.directive.argument_shape"),
                           (SELECT, "semantic.directive.missing_argument")):
            for row in (head, head + " NO"):
                for operation in ('1 NET "N"', "1 WITH WIDTH < 2", "1 AREA < 2", "1 AND > 2",
                                  "1 COPY", "1 SIZE BY 1", "1 RECTANGLE", "1 HOLES INNER",
                                  "1 NOT DONUT", "1 WITH NEIGHBOR > 2 SPACE < 3",
                                  '1 WITH TEXT "N" PRIMARY ONLY'):
                    with self.subTest(row=row, operation=operation):
                        src = row + "\n" + operation
                        tree, _ = self.trees(src)
                        file, following = tree.statements
                        self.assertEqual((file.source_text, following.source_text), (row, operation))
                        self.check(src, code if row == head else None, head)

    def test_prefix_operation_leaves_the_value_intact(self):
        for row in (POSITION + " YES", POSITION + ' "NO"', SELECT + " Map"):
            for operation in ('NET 1 "N"', "NET 1 ?N", 'WITH TEXT 1\n"N"',
                              "WITH WIDTH 1 < 2", "NOT WITH WIDTH 1 < 2",
                              "NOT AREA 1 < 2", "AND 1 > 2", "COPY 1", "NOT RECTANGLE 1",
                              "WITH NEIGHBOR 1 > 2 SPACE < 3"):
                with self.subTest(row=row, operation=operation):
                    src = row + " " + operation
                    tree, _ = self.trees(src)
                    file, following = tree.statements
                    self.assertEqual((file.source_text, following.source_text), (row, operation))
                    self.check(src)
