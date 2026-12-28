"""Input case settings for LVS BOX pin swap lists."""

from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


_DUPLICATE = "semantic.lvs_box.duplicate_pin"


class BoxPinCaseTests(CrossParserChecks):
    def test_input_settings_by_side(self):
        cases = []
        for layout, source in product((None, "NO", "YES"), repeat=2):
            settings = [f"{side} CASE {mode}" for side, mode in (("LAYOUT", layout), ("SOURCE", source)) if mode]
            both = layout == source == "YES"
            for qualifier, distinct in (("LAYOUT", layout == "YES"), ("SOURCE", source == "YES"),
                                        ("LAYOUT SOURCE", both), ("", both)):
                box = f'LVS BOX {qualifier} Unit17 (Port17 "pORT17")'
                src = "\n".join([*settings, box])
                start = src.index('"pORT17"')
                cases.append((src, [] if distinct else [(_DUPLICATE, "error", start, start + len('"pORT17"'))]))
        check_matrix(self, cases, strict=True)

    def test_qualifiers_and_later_settings(self):
        for box, side in (("LAYOUT ONLY Unit17 (Bit:7 bit:7)", "LAYOUT"),
                          ("Unit17 (Bit:7 bit:7) LAYOUT", "LAYOUT"),
                          ("TRANSFORM SOURCE Unit17 (Bit:7 bit:7)", "SOURCE"),
                          ("Unit17 (Bit:7 bit:7) SOURCE TRANSFORM", "SOURCE")):
            with self.subTest(box=box):
                src = "LVS BOX LAYOUT Unit17\nLVS BOX " + box
                other = "SOURCE" if side == "LAYOUT" else "LAYOUT"
                self.check(src + f"\n{side} CASE YES")
                self.check(src + f"\n{other} CASE YES", _DUPLICATE, "bit:7")

    def test_scope_and_unrelated_controls(self):
        self.check("LVS BOX Unit17 (Port17 Aux17) Unit18 (port17 aux17)")
        src = 'LVS BOX Unit17 (Port17 Aux17) (Aux18 "port17")'
        self.check("LVS COMPARE CASE YES\nLAYOUT PRESERVE CASE YES\n" + src, _DUPLICATE, '"port17"')
        self.check("LVS COMPARE CASE NO\nLAYOUT CASE YES\nSOURCE CASE YES\n" + src)

    def test_conditional_settings_and_exact_duplicates(self):
        case = "#IFDEF MODE17\nSOURCE CASE YES\n#ENDIF\n"
        box = "LVS BOX SOURCE Unit17 (Port17 port17)"
        self.check(case + box, _DUPLICATE, "port17", strict=False, severity="warning")
        self.check(case + box, _DUPLICATE, "port17")
        self.check(case + "#IFDEF MODE17\n" + box + "\n#ENDIF")
        self.check(case + "#IFNDEF MODE17\n" + box + "\n#ENDIF", _DUPLICATE, "port17", strict=False)
        src = case + 'LVS BOX SOURCE Unit17 (Port17 port17) ("port17" Aux17)'
        self.check_diagnostics(src, [
            (_DUPLICATE, severity, src.index(pin), src.index(pin) + len(pin))
            for pin, severity in (("port17", "warning"), ('"port17"', "error"))
        ], strict=False)
        self.check('SOURCE CASE YES\nLVS BOX SOURCE Unit17 (Port17 "Port17")', _DUPLICATE, '"Port17"')

    def test_both_sides_must_be_sensitive_together(self):
        box = "LVS BOX Unit17 (Port17 port17)"
        split = "#IFDEF MODE17\nLAYOUT CASE YES\n#ELSE\nSOURCE CASE YES\n#ENDIF\n"
        self.check(split + box, _DUPLICATE, "port17", strict=False)
        together = "#IFDEF MODE17\nLAYOUT CASE YES\nSOURCE CASE YES\n#ENDIF\n"
        self.check(together + box, _DUPLICATE, "port17", strict=False, severity="warning")
