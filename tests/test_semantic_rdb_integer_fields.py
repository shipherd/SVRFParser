import unittest

from tests.parser_checks import check_matrix


ROUNDED = "7.00000000000000001"
RULE = "LAYER M 1\nR { DFM RDB "


class RdbIntegerFieldsTests(unittest.TestCase):
    def test_maximum(self):
        invalid = "semantic.rdb.maximum"
        rounded = f"VARIABLE Cap {ROUNDED}\n"
        cases = []
        for defs, field, code in (
            ("", ROUNDED, invalid),
            ("", "+1.0", None),
            ("", "0", invalid),
            ("", "2.5", invalid),
            (rounded, "Cap", invalid),
            (rounded + "VARIABLE Alias -Cap\n", "-Alias", invalid),
            ("VARIABLE Cap 0\n", "Cap", invalid),
            ("VARIABLE Cap 3\n", "-Cap", invalid),
            ("VARIABLE Cap -3\n", "-Cap", None),
            ("VARIABLE Cap 1.5\n", "+Cap", invalid),
            ("VARIABLE Cap 1.5\n", "(Cap * 2)", None),
            ("VARIABLE Cap 3\n", "(Cap / 2)", invalid),
            (rounded, "(Cap + 1)", None),
            ("", "(5 / 2)", invalid),
            ("#IFDEF Flag\nVARIABLE Cap 0\n#ELSE\nVARIABLE Cap 2\n#ENDIF\n", "Cap", None),
            ("", "Missing", "semantic.reference.scalar_undefined"),
        ):
            prefix = defs + RULE + "M out MAXIMUM "
            want = [(code, "error", len(prefix), len(prefix) + len(field))] if code else []
            cases.append((prefix + field + " }", want))
        cases.append(("VARIABLE Cap 0\nDMACRO Write M Cap { DFM RDB M out MAXIMUM Cap }", []))
        check_matrix(self, cases, strict=True)

    def test_layer_mapping(self):
        cases = []
        for prefix, suffix in (("GDS out M ", " 0"), ("OASIS out M 0 ", "")):
            start = RULE + prefix
            for field, valid in (("0", True), ("+7.0", True), ("-1", False), ("1.5", False),
                                 ("+" + ROUNDED, False)):
                want = [] if valid else [("semantic.rdb.layer_mapping", "error", len(start), len(start) + len(field))]
                cases.append((start + field + suffix + " }", want))
        check_matrix(self, cases, strict=True)
