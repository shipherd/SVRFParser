"""Exact integer fields and statement boundaries for layout objects."""

from tests.parser_checks import CrossParserChecks, check_matrix


CLONE = "LAYOUT CLONE BY POLYGON 0 0 3 4 "
TEXT = "LAYOUT TEXT Mark 1 2 "
POLYGON = "LAYOUT POLYGON 2 0 0 3 4 "
LAYERS = (
    ("LAYOUT CLONE BY LAYER ", "layout_clone.layer_number"),
    ("TEXT Mark 1 2 ", "layout_shape.layer_number"),
    ("POLYGON 0 0 3 4 ", "layout_shape.layer_number"),
    (TEXT, "layout_shape.layer_number"),
    (POLYGON, "layout_shape.layer_number"),
)
TYPES = ((TEXT + "7 ", "layout_shape.type"), (POLYGON + "7 ", "layout_shape.type"))
REQUIRED = LAYERS + ((CLONE, "layout_clone.set"),)
FRACTION = "1.00000000000000001"


def case(head, field, code=None, tail="\nLAYER Kept 8"):
    want = [("semantic." + code, "error", len(head), len(head + field))] if code else []
    return head + field + tail, want


class LayoutShapesPrecision(CrossParserChecks):
    def test_integer_literals(self):
        cases = []
        for head, code in REQUIRED + TYPES:
            for field in (FRACTION, "+ /* sign */\n" + FRACTION, "99999999999999999e-17",
                          "9007199254740992.5", "1e-400", "+\n1e310", "9" * 5000):
                cases.append(case(head, field, code))
            for field in ("+\n10e-1", "104857.5e1", "-0e-500"):
                cases.append(case(head, field))
        check_matrix(self, cases, strict=True)

    def test_ranges_and_cell_ownership(self):
        cases = []
        for head, code in REQUIRED + TYPES:
            cases.append(case(head, "1048576", code if (head, code) in LAYERS else None))
            cases.append(case(head, "-\n2.0", None if head == POLYGON + "7 " else code))
        for head, code in TYPES:
            cases.append(case(head, "- /* sign */\n" + FRACTION, code, " CellName"))
            cases.append(case(head, "+\n3.0", tail=' "4.5"'))
            cases.append(case(head, FRACTION, code, '\n1 WITH TEXT "Tag"'))
            cases.append(case(head, "3 CellName", tail='\n1 WITH TEXT "Tag"'))
            cases.append(case(head, "CellName", tail='\n(1) WITH TEXT "Tag"'))
        check_matrix(self, cases, strict=True)

    def test_real_coordinates_and_names(self):
        check_matrix(self, [
            case("LAYOUT CLONE BY POLYGON 0 0 ", FRACTION, tail=" 4 2"),
            case("LAYOUT POLYGON 2 0 0 ", FRACTION, tail=" 4 7 -2"),
            case("TEXT ", FRACTION, tail=" -2"),
            case("LAYOUT TEXT ", FRACTION, tail=" 1 2 7 CellName"),
            case("LAYOUT TEXT Mark ", FRACTION, tail=" 2 7"),
            case(TEXT, "7", tail=' "1e310"'),
            case("VARIABLE Axis ENVIRONMENT\nLAYOUT TEXT Mark Axis 2 ", "7"),
        ], strict=True)

    def test_following_operations(self):
        cases = []
        for head, code in REQUIRED + TYPES:
            cases.append(case(head, "+\n" + FRACTION, code, " AND 1 2"))
            cases.append(case(head, "7", tail=" 1 AND 2"))
            cases.append(case(head, FRACTION, code, "\n(1) SIZE BY 2"))
            cases.append(case(head, "7", tail=" 1 AREA > 2"))
            cases.append(case(head, FRACTION, code, ' WITH TEXT 1 "Tag"'))
        cases.append(case(CLONE, "7", tail=' 1 WITH TEXT "Tag" 3'))
        check_matrix(self, cases, strict=True)

    def test_malformed_fields_keep_next_directive(self):
        cases = []
        # Shape fields take signed literals, not grouped expressions.
        malformed = (("(2)", ""), ("+\n(2)", ""), ("(+ 2", ""), ("-", ""), ("+\n(", ""),
                     ("+", "\n1 SIZE BY 2"), ("(2)", "\n1 AREA > 2"))
        for head, _ in REQUIRED + TYPES:
            for field, following in malformed:
                broken = head + field
                src = broken + following + "\nPRECISION 0"
                cases.append((src, [
                    ("parser.parse_error", "warning", len(head), len(head) + 1),
                    ("semantic.directive.invalid_value", "error", src.index("PRECISION"), len(src)),
                    ("semantic.error_node", "error", 0, len(broken)),
                ]))
        check_matrix(self, cases)
