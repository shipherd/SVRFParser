"""Synthetic comparison filters, unused-device options and local diagnostics."""

from svrf_parser import ast, parse
from svrf_parser.semantic_lvs_filter import short_signature
from tests.parser_checks import CrossParserChecks


class LvsFilterTests(CrossParserChecks):
    def test_single_selector_and_leading_side(self):
        src = 'LVS FILTER Jet(Blue) Heat(r) >= -6.5 < +4\r\nSOURCE OPEN'
        tree, _ = self.trees(src)
        directive, = tree.statements
        self.assertEqual(directive.keywords, ["LVS", "FILTER"])
        selector, prop, source, action = directive.arguments
        self.assertIsInstance(selector, ast.DeviceSelector)
        self.assertEqual((selector.component_type.name, selector.component_subtype.name), ("Jet", "Blue"))
        self.assertIsInstance(prop, ast.FilterProperty)
        self.assertEqual((prop.property_name.name, prop.parameter.name), ("Heat", "r"))
        self.assertEqual([(b.op, b.value.value, b.value.source_text) for b in prop.constraints],
                         [(">=", -6.5, "-6.5"), ("<", 4, "+4")])
        self.assertEqual([(f.kind, f.arguments) for f in (source, action)], [("SOURCE", []), ("OPEN", [])])
        self.assertIsNone(short_signature(directive))
        self.check(src)

    def test_components_and_short_groups(self):
        src = ('LVS FILTER COMPONENTS Jet(Blue) "Coil A"\r\nPROPERTY "Color" >= "ace" < "Bee" '
               'SHORT Pn "SOURCE" SHORT endA endB LAYOUT SOURCE')
        tree, _ = self.trees(src)
        directive, = tree.statements
        self.assertEqual([arg.kind for arg in directive.arguments],
                         ["COMPONENTS", "PROPERTY", "SHORT", "SHORT", "LAYOUT", "SOURCE"])
        devices, option, first, second, layout, source = directive.arguments
        left, right = devices.arguments
        self.assertEqual((left.component_subtype.name, right.component_type.value), ("Blue", "Coil A"))
        self.assertIsNone(right.component_subtype)
        prop, = option.arguments
        self.assertEqual((prop.property_name.value, prop.parameter), ("Color", None))
        self.assertEqual([b.value.value for b in prop.constraints], ["ace", "Bee"])
        self.assertEqual((first.arguments[0].name, first.arguments[1].value), ("Pn", "SOURCE"))
        self.assertEqual(second.source_text, "SHORT endA endB")
        self.assertEqual((layout.arguments, source.arguments), ([], []))
        self.check(src)

    def test_short_signature_preserves_groups(self):
        def signature(tail):
            return short_signature(parse("LVS FILTER Jet " + tail, strict=True).statements[0])

        self.assertEqual(signature("SHORT"), ())
        key = signature("SHORT pinA pinB SHORT pinC pinD")
        self.assertEqual(key, signature('SHORT pinD "pinc" SHORT PINB pinA'))
        self.assertNotEqual(key, signature("SHORT pinA pinD SHORT pinC pinB"))
        self.assertNotEqual(key, signature("SHORT pinA pinB pinC pinD"))

    def test_unused_properties_and_devices(self):
        src = ('LVS FILTER UNUSED OPTION ag PROPERTY Cost >= -1.5 "Rank" != +2 '
               'LAYOUT SOURCE DEVICES Jet("Sea") "Coil A"')
        tree, _ = self.trees(src)
        directive, = tree.statements
        self.assertEqual(directive.keywords, ["LVS", "FILTER", "UNUSED", "OPTION"])
        self.assertEqual([x.kind for x in directive.arguments], ["AG", "PROPERTY", "LAYOUT", "SOURCE", "DEVICES"])
        flag, option, layout, source, devices = directive.arguments
        self.assertEqual([x.arguments for x in (flag, layout, source)], [[], [], []])
        cost, rank = option.arguments
        self.assertEqual((cost.property_name.name, rank.property_name.value), ("Cost", "Rank"))
        self.assertEqual([(p.parameter, len(p.constraints), p.constraints[0].op, p.constraints[0].value.value)
                          for p in option.arguments], [(None, 1, ">=", -1.5), (None, 1, "!=", 2)])
        left, right = devices.arguments
        self.assertEqual((left.component_type.name, left.component_subtype.value), ("Jet", "Sea"))
        self.assertEqual((right.component_type.value, right.component_subtype), ("Coil A", None))
        self.check(src)

    def test_unused_flags(self):
        src = "LVS FILTER UNUSED OPTION AB gG q INV ZD SOURCE DEVICES custom(x) raw"
        tree, _ = self.trees(src)
        *flags, devices = tree.statements[0].arguments
        self.assertEqual([f.kind for f in flags], ["AB", "GG", "Q", "INV", "ZD", "SOURCE"])
        self.assertTrue(all(f.arguments == [] for f in flags))
        self.assertEqual((devices.kind, len(devices.arguments)), ("DEVICES", 2))
        self.check(src)

    def test_valid_forms(self):
        for tail in (
            "Jet OPEN", "Jet SHORT", "Jet(Mini) Guard OPEN LAYOUT", "Jet Flow(w) OPEN SOURCE",
            'Jet Flow("a") != -1 OPEN', "Jet Flow(P) == 1 OPEN", "Jet Flow(L) >= 5 OPEN",
            "Jet Flow(C) > -4 <= -1 OPEN", "Jet Rate < 3 >= -1 OPEN",
            'Jet Color > "Tone" <= "tone2" OPEN', 'Jet Shape == "rd" OPEN',
            "Jet LAYOUT SOURCE SHORT Left Right",
            "Jet SHORT p1 p2 p3 SHORT p4 p5 SHORT p6 p7 SHORT p8 p9",
            "COMPONENTS Jet OPEN", 'COMPONENTS "Pi*" Beam("Jet high") PROPERTY Tag SHORT',
            "COMPONENTS Jet Beam PROPERTY Gain(R) > 2 SHORT pa pb",
            "UNUSED OPTION AB PROPERTY x < -2 y <= 0 z == 4 u != 7 v > 6 w >= +1",
        ):
            with self.subTest(tail=tail):
                self.check("LVS FILTER " + tail)

    def test_short_limits_and_disjoint_pins(self):
        for tail, code, site in (
            ("SHORT a0", "short_size", "SHORT a0"),
            ("SHORT a b SHORT c LAYOUT", "short_size", "SHORT c"),
            ("SHORT SHORT", "short_count", "SHORT"),
            ("SHORT SHORT a0 b0", "short_count", "SHORT a0 b0"),
            ("SHORT a0 b0 SHORT", "short_count", "SHORT"),
            ("SHORT a0 b0 SHORT a1 b1 SHORT a2 b2 SHORT a3 b3 SHORT a4 b4", "short_count", "SHORT a4 b4"),
            ('SHORT PiN "pin"', "duplicate_pin", '"pin"'),
            ("SHORT PiN tap SHORT common Pin", "duplicate_pin", "Pin"),
        ):
            with self.subTest(tail=tail):
                self.check("LVS FILTER Coil " + tail, "semantic.lvs_filter." + code, site)

    def test_spice_parameters(self):
        for tail, code, site in (
            ("Coil Rate(Z) OPEN", "spice_parameter", "Z"),
            ('Coil Rate("rl") > 2 OPEN', "spice_parameter", '"rl"'),
            ("COMPONENTS Coil Switch PROPERTY Speed(bad) == 2 OPEN", "spice_parameter", "bad"),
            ('Coil Rate(P) != "slow" OPEN', "spice_value", '"slow"'),
            ('COMPONENTS Coil PROPERTY Speed(W) > "abc" <= "FFF" OPEN', "spice_value", '"abc"'),
        ):
            with self.subTest(tail=tail):
                self.check("LVS FILTER " + tail, "semantic.lvs_filter." + code, site)

    def test_interval_constraints(self):
        for first, second in (
            (">= 2", "<= +2"), ("< -5", "> -1"), (">= 1", "> 2"), ("<= 1", "< 2"),
            ("== 1", "< 3"), ("< 3", "!= 1"), (">= 1", '< "2"'), ('>= "a"', "< 2"),
            ('>= "PiNe"', '<= "pINe"'), ('> "Zeta"', '< "alpha"'), ('> "minty"', '< "mint"'),
        ):
            with self.subTest(first=first, second=second):
                self.check(f"LVS FILTER Coil Cost {first} {second} OPEN", "semantic.lvs_filter.interval", second)
        self.check("LVS FILTER COMPONENTS Coil Wire PROPERTY Cost > 6 < 5 SHORT",
                   "semantic.lvs_filter.interval", "< 5")

    def test_scalar_bounds(self):
        src = "VARIABLE fence 7\nLVS FILTER Beam Count >= fence < 4 OPEN"
        tree, _ = self.trees(src)
        ref = tree.statements[-1].arguments[1].constraints[0].value
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual((ref.name, ref.source_text), ("FENCE", "fence"))
        self.check(src, "semantic.lvs_filter.interval", "< 4")
        self.check("VARIABLE limit 5\nLVS FILTER COMPONENTS Jet Beam PROPERTY Speed > 6 <= limit OPEN",
                   "semantic.lvs_filter.interval", "<= limit")
        self.check("VARIABLE fence ENVIRONMENT\nLVS FILTER Beam Rate > fence < 5 OPEN")
        self.check('VARIABLE fence ENVIRONMENT\nLVS FILTER Beam Rate > fence < "Z" OPEN',
                   "semantic.lvs_filter.interval", '< "Z"')

    def test_filter_syntax(self):
        for tail, site in (
            ("", ""), ("OPEN", "OPEN"), ("Coil", ""), ("Coil() OPEN", ")"),
            ("Coil Color(r OPEN", "OPEN"), ("Coil Color == OPEN", "OPEN"),
            ("Coil Color >= 1 < 2 <= 3 OPEN", "<="), ("Coil Color > -Alpha OPEN", "-"),
            ("Coil PROPERTY Rank > 0 OPEN", "PROPERTY"), ("Coil OPEN SHORT", "SHORT"),
            ("Coil SHORT x y OPEN", "OPEN"), ("Coil OPEN SOURCE LAYOUT", "LAYOUT"),
            ("Coil SOURCE OPEN LAYOUT", "LAYOUT"), ("COMPONENTS OPEN", "OPEN"),
            ("COMPONENTS Coil PROPERTY OPEN", "OPEN"), ("COMPONENTS Coil Rank >= 1 OPEN", ">="),
            ("COMPONENTS Coil PROPERTY Rank(r) = 2 OPEN", "="),
        ):
            with self.subTest(tail=tail):
                self.check(("LVS FILTER " + tail).rstrip(), "validation.parse_error", site)

    def test_unused_syntax(self):
        for tail, site in (
            ("", ""), ("Unknown", "Unknown"), ("AB Unknown", "Unknown"),
            ("AI PROPERTY Cost == 2", "PROPERTY"), ("AB AG PROPERTY Cost > 2", "PROPERTY"),
            ("AB PROPERTY", ""), ("AB PROPERTY Cost", ""), ("AB PROPERTY Cost(w) == 2", "("),
            ('AB PROPERTY Cost == "7"', '"7"'), ("AG PROPERTY Cost < maxCost", "maxCost"),
            ("AB PROPERTY Cost >= 1 < 2", "<"), ("AB SOURCE LAYOUT", "LAYOUT"),
            ("AB DEVICES", ""), ("AB DEVICES Coil LAYOUT", "LAYOUT"),
            ("AG LAYOUT PROPERTY Cost < 2", "PROPERTY"), ("AB DEVICES Coil()", ")"),
        ):
            with self.subTest(tail=tail):
                self.check(("LVS FILTER UNUSED OPTION " + tail).rstrip(), "validation.parse_error", site)
