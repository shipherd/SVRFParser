"""Statement ownership at PEX device delimiter fields."""

from tests.parser_checks import CrossParserChecks


HEADS = ("PEX NETLIST SMASHED_DEVICE DELIMITER", "PEX NETLIST REPLICATED_DEVICE DELIMITER")


class DelimiterFieldEdges(CrossParserChecks):
    def test_adjacent_operations(self):
        prefix = "LAYER A 1\nLAYER B 2\n"
        for head in HEADS:
            for tail in ("", r' "\\\""'):
                for following in ("(A OR B) AND B", "AND A B", "NOT INSIDE A B", "A AND B CONNECTED",
                                  "A AREA > 0", "A WITH WIDTH < 1", 'A NET "N"', "A NOT DONUT",
                                  "A COPY", "A AND > 1", "AND A > 1"):
                    with self.subTest(head=head, tail=tail, following=following):
                        row = head + tail
                        src = prefix + row + " " + following
                        tree, _ = self.trees(src)
                        self.check(src, None if tail else "semantic.directive.missing_argument", row)
                        directive, operation = tree.statements[2:]
                        self.assertEqual((directive.source_text, operation.source_text), (row, following))
                        if tail:
                            self.assertEqual(directive.arguments[0].value, '\\"')

    def test_malformed_field_stops_before_definition(self):
        for head in HEADS:
            for tail, site in (("Tag::", "::"), ('"X"::Tag:', ":"), ('"X" extra [a=2]', "extra")):
                for following in ("Keep = COPY 1", "Keep { COPY 1 }"):
                    with self.subTest(head=head, tail=tail, following=following):
                        bad = head + " " + tail
                        src = bad + "\n" + following
                        self.check(src, "validation.parse_error", site)
                        start = bad.rindex(site)
                        self.check_diagnostics(src, [
                            ("parser.parse_error", "warning", start, start + len(site)),
                            ("semantic.error_node", "error", 0, len(bad)),
                        ], strict=False)
