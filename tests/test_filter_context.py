"""Layout-dependent LVS filter checks and diagnostic locations."""

from tests.parser_checks import CrossParserChecks


SPICE = "semantic.lvs_filter.mask_spice"
STRING = "semantic.lvs_filter.mask_string"
SUFFIX = 'LVS FILTER Jet Rate("l") OPEN'
TEXT = 'LVS FILTER Coil Grade == "pale" OPEN'


class FilterContextTests(CrossParserChecks):
    def test_geometric_formats_and_forward_setup(self):
        for fmt in ("GDS", "GDS2", "GDSII", "AUTO", "OASIS", "LEFDEF", "ASCII", "OA", 'OPENACCESS "22.50"'):
            with self.subTest(fmt=fmt):
                self.check(SUFFIX + "\nLAYOUT SYSTEM " + fmt, SPICE, '"l"', strict=False)

    def test_component_list_and_string_interval(self):
        src = ('LVS FILTER COMPONENTS Jet Beam PROPERTY "Hue" >= "cool" < "warm"\r\n'
               'LAYOUT SOURCE SHORT tap tip\r\nLAYOUT SYSTEM OA "22.60"')
        self.trees(src)
        self.check(src, STRING, '"cool"')
        self.check("LAYOUT SYSTEM GDS\nLVS FILTER COMPONENTS Jet Beam PROPERTY Cost(r) > 1 SHORT",
                   SPICE, "r")

    def test_layout_side_before_or_after_action(self):
        prefix = 'LAYOUT SYSTEM OASIS\nLVS FILTER Jet(Blue) Rate != "hot" '
        for action in ("OPEN", "OPEN LAYOUT", "LAYOUT SHORT a b", "OPEN LAYOUT SOURCE", "LAYOUT SOURCE OPEN"):
            with self.subTest(action=action):
                self.check(prefix + action, STRING, '"hot"')
        for action in ("OPEN SOURCE", "SOURCE SHORT a b"):
            with self.subTest(action=action):
                self.check(prefix + action)
        self.check("LAYOUT SYSTEM OASIS\n" + SUFFIX + " SOURCE")

    def test_no_implicit_geometric_mode(self):
        for setup in ("", "LAYOUT SYSTEM SPICE", "LAYOUT SYSTEM CNET", "LAYOUT SYSTEM MFG",
                      'LAYOUT PATH "chip.gds"', 'LAYOUT SYSTEM2 OASIS\nLAYOUT PRIMARY2 "unit"\nLAYOUT PATH2 "aux"'):
            with self.subTest(setup=setup):
                self.check("\n".join((setup, SUFFIX, TEXT)))
        self.check('LAYOUT SYSTEM "GDS"\n' + SUFFIX, "semantic.directive.invalid_value", '"GDS"')
        self.check('LAYOUT SYSTEM OA "bad"\n' + TEXT, "semantic.directive.invalid_value", '"bad"')
        self.check("LAYOUT SYSTEM GDS\nLAYOUT SYSTEM SPICE\n" + TEXT,
                   "semantic.layout_input.duplicate", "LAYOUT SYSTEM SPICE")

    def test_no_device_or_property_inference(self):
        src = ('LAYOUT SYSTEM GDSII\nINCLUDE "definitions"\nVARIABLE floorVal 3\n'
               'LVS FILTER "Coil" "Color" > floorVal SHORT "SOURCE" endPin\n'
               'LVS FILTER Jet Status OPEN\nLVS FILTER Beam SHORT\n'
               'LVS FILTER UNUSED OPTION AB PROPERTY Cost > 1 DEVICES Core(A) Coil')
        self.check(src)
        self.check("LAYOUT SYSTEM GDS\nDMACRO Optional {\n" + TEXT + "\n}")

    def test_parameter_with_string_already_has_a_local_diagnostic(self):
        src = 'LAYOUT SYSTEM GDS\nLVS FILTER Coil Color(p) == "light" OPEN'
        param, value = src.index("(p)") + 1, src.index('"light"')
        self.check_diagnostics(src, [
            (SPICE, "error", param, param + 1),
            ("semantic.lvs_filter.spice_value", "error", value, value + len('"light"')),
        ])

    def test_matching_and_disjoint_guards(self):
        setup = "#IFDEF Geo\nLAYOUT SYSTEM OASIS\n#ELSE\nLAYOUT SYSTEM SPICE\n#ENDIF"
        filters = "#IFDEF Geo\n" + TEXT + "\n#ELSE\n" + SUFFIX + "\n#ENDIF"
        self.check(filters + "\n" + setup, STRING, '"pale"', strict=False)
        self.check(setup + "\n#IFNDEF Geo\n" + SUFFIX + "\n#ENDIF")
        self.check("#IFDEF Format geo\nLAYOUT SYSTEM GDSII\n#ENDIF\n#IFDEF Format net\n" + TEXT + "\n#ENDIF")

    def test_partial_and_exhaustive_coverage(self):
        first = "#IFDEF Geo\nLAYOUT SYSTEM GDS2\n"
        partial = first + "#ENDIF\n" + SUFFIX
        self.check(partial, SPICE, '"l"', strict=False, severity="warning")
        self.check(partial, SPICE, '"l"')
        self.check(first + "#ELSE\nLAYOUT SYSTEM CNET\n#ENDIF\n" + TEXT,
                   STRING, '"pale"', strict=False, severity="warning")
        self.check(first + "#ELSE\nLAYOUT SYSTEM OASIS\n#ENDIF\n" + TEXT,
                   STRING, '"pale"', strict=False)
