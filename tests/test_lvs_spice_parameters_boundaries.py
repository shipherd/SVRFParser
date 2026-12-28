"""SPICE parameter continuations, statement ownership and rename coverage."""

from svrf_parser import parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


IGNORE = "LVS SPICE IGNORE PARAMETER"
RENAME = "LVS SPICE RENAME PARAMETER"
INVALID = "semantic.directive.invalid_value"
CONFLICT = "semantic.lvs_spice.conflicting_rename"


class SpiceParameterBoundaries(CrossParserChecks):
    def test_numeric_and_keyword_operands(self):
        for bad in ("-3.5e-2", "+.75", '"+4E3"', "RIGHT", "OPTIONS"):
            for pair in ((bad, "To7"), ("From7", bad)):
                with self.subTest(bad=bad, pair=pair):
                    row = "\n".join((RENAME, *pair, "M", "LEFT"))
                    src = row + "\n" + RENAME + " From7 To8 M"
                    self.check(src, INVALID, bad)
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertEqual(first.source_text, row)
                    self.assertEqual([arg.source_text for arg in first.arguments[:2]], list(pair))
                    self.assertEqual(second.start_offset, len(row) + 1)

    def test_operations_after_wrapped_fields(self):
        for row in (IGNORE + ' Flag7\n"RIGHT"', RENAME + ' "OPTIONS" AREA',
                    RENAME + " From7 To7\nM(Kind7)", RENAME + " From7 To7 LEFT\nSOURCE"):
            for op in ("13 AREA > 2", "13 COPY", "13 SIZE BY 2", "(13) LENGTH > 2",
                       "13 AND > 2", "13 NET Net7", "AND 13 > 2", "NOT AND 13 17"):
                for gap in (" ", " // wrap\r\n"):
                    with self.subTest(row=row, op=op, gap=gap):
                        src = row + gap + op
                        self.check(src)
                        tree, _ = self.trees(src)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, op))

    def test_area_operation_does_not_complete_a_missing_pair(self):
        row = RENAME + " From7"
        op = "AREA 13 > 2"
        src = row + "\n" + op
        self.check(src, "semantic.directive.missing_argument", row)
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements], [row, op])

    def test_wrapped_order_before_complete_prefix(self):
        for flags, site in (("RIGHT\nLEFT", "LEFT"), ("COMMENT\nSOURCE", "SOURCE"),
                            ("LEFT\nPARAM", "PARAM")):
            row = RENAME + " From7 To7 " + flags
            src = row + " NOT AND 13 17"
            self.check(src, "validation.parse_error", site)
            tree, _ = parse_with_diagnostics(src)
            self.assertEqual([n.source_text for n in tree.statements], [row, "NOT AND 13 17"])

    def test_broken_wrapped_qualifier_before_statement(self):
        for row in (IGNORE + " Flag7 ::", RENAME + " From7 To7 :"):
            for following in ("LAYER Keep7 13", "Keep7 = COPY 13", "Keep7 { COPY 13 }"):
                src = row + "\n" + following
                self.check(src, "validation.parse_error", row.split()[-1])
                tree, _ = parse_with_diagnostics(src)
                self.assertEqual([n.source_text for n in tree.statements], [row, following])

    def test_mixed_conflict_paths(self):
        for first, second in (("Flag7 To7 X", "flag7 To8 X"),
                              ("flag7 To7 X SOURCE", "flag7 To8 X LAYOUT")):
            src = (f"#IFDEF Switch7\n{RENAME} {first}\n#ELSE\n{RENAME} {second}\n#ENDIF\n"
                   f"{RENAME} Flag7 To9 X")
            self.check(src, CONFLICT, "Flag7", strict=False)
            self.check("LAYOUT CASE YES\nSOURCE CASE YES\n" + src,
                       CONFLICT if first.startswith("Flag7") else None, "Flag7",
                       strict=False, severity="warning")
