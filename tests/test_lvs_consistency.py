"""Side, guard, case and ownership checks for LVS comparison rules."""

from svrf_parser.normalizer import normalize_statement_clause_cst
from tests.parser_checks import CrossParserChecks
from tests.test_normalizer import _make_clause_cst

DUPLICATE_MAP = "semantic.lvs_device.duplicate_map"
DUPLICATE_TYPE = "semantic.lvs_device.duplicate_type"
CONFLICT = "semantic.lvs_filter.conflicting_shorts"


class DeviceConsistencyTests(CrossParserChecks):
    def test_maps_overlap_only_on_shared_side_and_original_selector(self):
        first = "LVS MAP DEVICE MN(Old) MN(New) LAYOUT\n"
        self.check(first + "LVS MAP DEVICE MN(Old) MN(Other) SOURCE")
        self.check(first + "LVS MAP DEVICE MN(New) MN(Third) LAYOUT")
        self.check(first + "LVS MAP DEVICE MN MN(Third)")
        for suffix in ("", " LAYOUT", " LAYOUT SOURCE"):
            with self.subTest(suffix=suffix):
                self.check(first + "LVS MAP DEVICE mn(old) MN(Other)" + suffix, DUPLICATE_MAP, "mn(old)")

    def test_user_types_and_independent_side_pin_mappings(self):
        first = "LVS DEVICE TYPE RESISTOR Res1 Res2 [ POS=A NEG=B ] LAYOUT\n"
        self.check(first + "LVS DEVICE TYPE RESISTOR res2 [POS=P NEG=N] SOURCE")
        self.check(first + 'LVS DEVICE TYPE DIODE "Res2"', DUPLICATE_TYPE, '"Res2"')
        self.check("LVS DEVICE TYPE NMOS Foo Foo", DUPLICATE_TYPE, "Foo")
        self.check(first + "DMACRO Test {\nLVS DEVICE TYPE RESISTOR Res2\n}")

    def test_shorts_match_as_unordered_groups_not_flat_pin_sets(self):
        first = "LVS FILTER COMPONENTS Dev(X) Other SHORT A B SHORT C D SOURCE\n"
        self.check(first + "LVS FILTER Dev(X) SHORT D C SHORT B A")
        self.check(first + "LVS FILTER Dev(X) SHORT A C SHORT B D LAYOUT")
        self.check(first + "LVS FILTER Dev(Y) SHORT")
        self.check(first + "LVS FILTER Other OPEN")
        self.check(first + "LVS FILTER Dev(X) SHORT A C SHORT B D", CONFLICT, "Dev(X)")
        self.check(first + "LVS FILTER COMPONENTS Third Other SHORT", CONFLICT, "Other")

    def test_guards_cover_both_arms_and_avoid_false_positives(self):
        first = "LVS MAP DEVICE Old(A) New(B)"
        second = "LVS MAP DEVICE Old(A) Another(B)"
        one = "#IFDEF Flag\n" + first + "\n#ENDIF\n"
        both = "#IFDEF Flag\n" + first + "\n#ELSE\n" + second + "\n#ENDIF\n"
        self.check(one + "#IFNDEF Flag\n" + second + "\n#ENDIF")
        self.check(one + second, DUPLICATE_MAP, "Old(A)", strict=False, severity="warning")
        self.check(one + second, DUPLICATE_MAP, "Old(A)")
        self.check(both + first, DUPLICATE_MAP, "Old(A)", strict=False)
        self.check("#IFDEF Flag\nLVS FILTER R SHORT\n#ELSE\nLVS FILTER R SHORT A B\n#ENDIF")

    def test_case_settings_are_not_order_dependent(self):
        user = "LVS DEVICE TYPE NMOS Widget widget"
        self.check(user, DUPLICATE_TYPE, "widget")
        self.check(user + "\nLVS COMPARE CASE TYPES")
        self.check("LVS COMPARE CASE YES\nLVS MAP DEVICE Custom(M) custom(M)")
        self.check("LVS COMPARE CASE YES\nLVS MAP DEVICE MN(M) mn(M)",
                   "semantic.lvs_device.identical_map", "mn(M)")
        self.check("LVS COMPARE CASE SUBTYPES\nLVS MAP DEVICE MN(a) MN(A)")
        self.check("LVS FILTER Custom SHORT P p\nLVS COMPARE CASE NAMES")
        self.check("LVS COMPARE CASE YES\nLVS FILTER Custom SHORT P N\nLVS FILTER Custom SHORT p n",
                   CONFLICT, "Custom")
        settings = "#IFDEF Flag\nLVS COMPARE CASE TYPES\n#ENDIF\n"
        self.check(settings + user, DUPLICATE_TYPE, "widget", strict=False, severity="warning")
        self.check(settings + "#IFDEF Flag\n" + user + "\n#ENDIF")

    def test_scalar_property_uses_prior_variable_not_layer(self):
        src = "LVS FILTER COMPONENTS N1 N2 PROPERTY W > LimitX < 5 OPEN"
        self.check(src, "semantic.reference.scalar_undefined", "LimitX")
        self.check("VARIABLE LimitX 2\n" + src)
        self.check("VARIABLE LimitX 6\n" + src, "semantic.lvs_filter.interval", "< 5")
        self.check("VARIABLE LimitX 6\nLVS FILTER N1 W < 5 >= LimitX OPEN",
                   "semantic.lvs_filter.interval", ">= LimitX")

    def test_directive_owns_only_its_continuations(self):
        for row in (
            "LVS DEVICE TYPE NMOS\nPart1 Part2\n[G=gate D=dr S=src]\nLAYOUT SOURCE",
            'LVS DEVICE TYPE MOS "DEV" "LAYOUT" "SOURCE"',
            'LVS MAP DEVICE "From Name"(m1)\n"To Name"(m2) SOURCE',
            "LVS FILTER COMPONENTS Custom(AA)\nAlt PROPERTY W\n> 2 <= 6 SHORT A B",
            "LVS FILTER UNUSED OPTION AB\nPROPERTY W > 0\nL <= 5\nSOURCE DEVICES\nFoo Bar(B)",
        ):
            for suffix in ('\nSOURCE PATH "net.sp"', ' LAYOUT PRIMARY "top"', "\nNext=COPY A"):
                with self.subTest(row=row, suffix=suffix):
                    text = row + suffix
                    tree, _ = self.trees(text)
                    first, _ = tree.statements
                    self.assertEqual(first.source_text, row)
                    item = normalize_statement_clause_cst(_make_clause_cst(text))
                    self.assertTrue(item.structurally_equal(first))
                    self.assertEqual((item.start_offset, item.end_offset), (0, len(row)))
