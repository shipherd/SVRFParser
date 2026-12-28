"""Pin correspondence between LVS DEVICE TYPE and extracted DEVICE declarations."""

from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER SeedPad 1\nLAYER WireA 2\nLAYER WireB 3\n"
LAYOUT = "LAYOUT SYSTEM GDSII"
DEVICE = "DEVICE Petal(Acorn) SeedPad WireA(Lo) WireB(Hi)"
MAPPING = "LVS DEVICE TYPE RESISTOR Petal [POS=Hi NEG=Gone]"
IMPLICIT = "LVS DEVICE TYPE DIODE Petal"
EXPLICIT_ERROR = "semantic.lvs_device.missing_user_pin"
IMPLICIT_WARNING = "semantic.lvs_device.missing_builtin_pin"


def deck(*rows):
    return LAYERS + "\n".join(rows)


def branch(flag, yes, no=None):
    other = "" if no is None else "\n#ELSE\n" + no
    return "#IFDEF " + flag + "\n" + yes + other + "\n#ENDIF"


class LvsPinChecks(CrossParserChecks):
    def test_forward_quoted_names(self):
        src = deck('LVS DEVICE TYPE CAPACITOR "Twin Petal" [NEG=Spoke POS="AXIS PEG"] LAYOUT SOURCE',
                   'DEVICE "Twin Petal"(Bud) SeedPad WireA("axis peg") WireB(sPoke)',
                   'LAYOUT SYSTEM OA "22.60"')
        tree, _ = self.trees(src)
        rule, device, _ = tree.statements[-3:]
        self.assertEqual((device.device_type, device.device_name), ("Twin Petal", "BUD"))
        self.assertEqual(device.pins, [("WIREA", "axis peg"), ("WIREB", "SPOKE")])
        self.assertEqual(rule.arguments[2].items[1].user_pin.source_text, '"AXIS PEG"')
        self.check(src)

    def test_explicit_mapping_errors(self):
        for rows in ((LAYOUT, DEVICE, MAPPING), (MAPPING + " LAYOUT", DEVICE, LAYOUT),
                     (MAPPING + " LAYOUT SOURCE", LAYOUT, DEVICE)):
            with self.subTest(rows=rows):
                self.check(deck(*rows), EXPLICIT_ERROR, "Gone", strict=False)
        self.check(deck(LAYOUT, DEVICE, MAPPING.replace("Gone", '"other pin"')),
                   EXPLICIT_ERROR, '"other pin"')
        src = deck(LAYOUT, DEVICE, "DEVICE Twig SeedPad WireA(Lo) WireB(Hi)",
                   "LVS DEVICE TYPE RESISTOR Petal Twig [NEG=Night POS=Day]")
        self.check_diagnostics(src, [(EXPLICIT_ERROR, "error", src.index(pin), src.index(pin)+len(pin))
                                    for pin in ("Night", "Day")])

    def test_implicit_warning_per_user_and_strict_promotion(self):
        src = deck(LAYOUT, DEVICE, "DEVICE Twig SeedPad WireA(neg) WireB(POS)",
                   "LVS DEVICE TYPE DIODE Twig Petal Absent")
        self.check(src, IMPLICIT_WARNING, "Petal", strict=False, severity="warning")
        self.check(src, IMPLICIT_WARNING, "Petal")

    def test_explicit_pin_names_are_literal_even_with_implicit_aliases(self):
        decl = 'DEVICE "Petal" SeedPad WireA(p) WireB(n)'
        self.check(deck(LAYOUT, decl, IMPLICIT))
        self.check(deck(LAYOUT, decl, IMPLICIT + " [POS=p NEG=Neg]"), EXPLICIT_ERROR, "Neg")
        case = "LVS COMPARE CASE TYPES"
        self.check(deck(LAYOUT, decl, IMPLICIT + " [POS=P NEG=N]", case))
        self.check(deck(LAYOUT, decl, MAPPING.replace("Petal", "petal"), case))

    def test_required_and_optional_pins(self):
        for kind, roles, extra in (("BIPOLAR", ("E", "c", "B"), "S"),
                                   ("ENHANCEMENT", ("g", "D", "S"), "B"),
                                   ("LDDDEPL", ("D", "s", "G"), "B")):
            with self.subTest(kind=kind):
                pins = " ".join(f"WireA({r})" for r in roles)
                decl = "DEVICE Prism SeedPad " + pins
                rule = "LVS DEVICE TYPE " + kind + " Prism"
                self.check(deck(LAYOUT, decl, rule))
                self.check(deck(LAYOUT, decl.rsplit(" ", 1)[0], rule),
                           IMPLICIT_WARNING, "Prism", strict=False, severity="warning")
                mappings = " ".join(f"{r}={r}" for r in roles)
                self.check(deck(LAYOUT, decl, f"{rule} [{mappings} {extra}=Spare]"), EXPLICIT_ERROR, "Spare")

    def test_requires_geometric_primary_layout(self):
        for fmt in ("", "SPICE", "CNET", "MFG"):
            with self.subTest(fmt=fmt):
                self.check(deck("LAYOUT SYSTEM " + fmt if fmt else "", DEVICE, MAPPING))
        for fmt in ("GDS", "GDS2", "AUTO", "ASCII", "OASIS", "LEFDEF", "OPENACCESS"):
            with self.subTest(fmt=fmt):
                self.check(deck("LAYOUT SYSTEM " + fmt, DEVICE, MAPPING), EXPLICIT_ERROR, "Gone")

    def test_matches_the_element_not_the_model_or_pin_layer(self):
        self.check(deck(LAYOUT, MAPPING))
        self.check(deck(LAYOUT, "DEVICE Twig(Petal) SeedPad WireA(Lo) WireB(Hi)", MAPPING))
        self.check(deck(LAYOUT, DEVICE, MAPPING + " SOURCE"))
        self.check(deck(LAYOUT, DEVICE, IMPLICIT + " SOURCE"))
        self.check(deck(LAYOUT, DEVICE, MAPPING.replace("Gone", "WireA")), EXPLICIT_ERROR, "WireA")
        self.check(deck(LAYOUT, DEVICE, MAPPING.replace("Petal", "Absent pEtAl")), EXPLICIT_ERROR, "Gone")

    def test_ambiguous_or_incomplete_declarations(self):
        for decl in ("DEVICE Petal SeedPad WireA WireB(Hi)",
                     "DEVICE Petal SeedPad WireA(hI) WireB(Hi)",
                     "DMACRO Part { }\nDEVICE Petal SeedPad WireA(Hi) CMACRO Part",
                     "DMACRO Spare {\n" + DEVICE + "\n}"):
            with self.subTest(decl=decl):
                self.check(deck(LAYOUT, decl, MAPPING))
        self.check(deck(LAYOUT, DEVICE, "DEVICE Petal(Stem) SeedPad WireA(Gone) WireB(Hi)", MAPPING))
        self.check(deck(LAYOUT, DEVICE, "DEVICE Petal(Stem) SeedPad WireA WireB(Hi)", IMPLICIT))

    def test_guards_must_coexist(self):
        for rows in (
            (LAYOUT, branch("Amber", MAPPING, DEVICE)),
            (branch("Amber", LAYOUT, "LAYOUT SYSTEM SPICE"), branch("Amber", DEVICE, MAPPING)),
            (branch("Amber", LAYOUT, "LAYOUT SYSTEM SPICE"), branch("Amber", "", DEVICE), MAPPING),
            (branch("Amber", LAYOUT), DEVICE, branch("Amber", "", MAPPING)),
            (LAYOUT, branch("Amber", branch("Blue", DEVICE)), branch("Blue", "", MAPPING)),
        ):
            with self.subTest(rows=rows):
                self.check(deck(*rows))
        self.check(deck(branch("Amber", MAPPING), branch("Blue", DEVICE),
                        branch("Amber", branch("Blue", LAYOUT))), EXPLICIT_ERROR, "Gone")

    def test_branch_local_alternatives(self):
        good = DEVICE.replace("Lo", "Gone")
        choices = branch("Mask", good, DEVICE)
        self.check(deck(LAYOUT, choices, branch("Mask", MAPPING)))
        self.check(deck(LAYOUT, choices, branch("Mask", "", MAPPING)), EXPLICIT_ERROR, "Gone")
        self.check(deck(LAYOUT, choices, MAPPING), EXPLICIT_ERROR, "Gone")
        self.check(deck(branch("Mask", LAYOUT, "LAYOUT SYSTEM SPICE"), choices, MAPPING))
        self.check(deck(LAYOUT, branch("Mask", DEVICE, "DEVICE Petal SeedPad WireA WireB(Hi)"),
                        branch("Mask", IMPLICIT)), IMPLICIT_WARNING, "Petal", strict=False, severity="warning")

    def test_local_pin_error_does_not_cascade(self):
        src = deck(LAYOUT, DEVICE, "LVS DEVICE TYPE NMOS Petal [G=Stem S=Root]")
        self.check(src, "semantic.lvs_device.missing_pin", "[G=Stem S=Root]")
