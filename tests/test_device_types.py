"""LVS device classifications, pin mappings and component remapping."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class DeviceTypeTests(CrossParserChecks):
    def test_pin_mapping_nodes(self):
        src = ('lvs device type LddEnhancement Glint "Plum Coil"\r\n'
               '[ "g" = "gate lead" D=DrainTap b=wellT S=sourceTap ] Layout source')
        tree, _ = self.trees(src)
        directive, = tree.statements
        self.assertEqual(directive.keywords, ["LVS", "DEVICE", "TYPE"])
        builtin, first, second, block, layout, source = directive.arguments
        self.assertEqual((builtin.name, first.name, second.value), ("LddEnhancement", "Glint", "Plum Coil"))
        self.assertIsInstance(block, ast.BracketExpr)
        self.assertEqual(block.source_text, src[src.index("["):src.index("]")+1])
        self.assertTrue(all(isinstance(pin, ast.DevicePinMapping) for pin in block.items))
        gate, *others = block.items
        self.assertEqual((gate.builtin_pin.value, gate.user_pin.value), ("g", "gate lead"))
        self.assertEqual(gate.source_text, '"g" = "gate lead"')
        self.assertEqual([(pin.builtin_pin.name, pin.user_pin.name) for pin in others],
                         [("D", "DrainTap"), ("b", "wellT"), ("S", "sourceTap")])
        self.assertEqual([(s.kind, s.arguments) for s in (layout, source)], [("LAYOUT", []), ("SOURCE", [])])
        self.check(src)

    def test_builtin_spellings_and_required_pins(self):
        mos = ("NMOS PMOS MOS ENH enhancement DEPL Depletion LDDNMOS LDDPMOS LDDMOS "
               "LDDENH LDDENHANCEMENT LDDDEPL ldddepletion")
        declarations = [f"{kind} Leaf{i} [s=aa d=bb G=cc]" for i, kind in enumerate(mos.split())]
        declarations.extend((
            "BIPOLAR Prong [E=cap C=tip b=foot]",
            "bipolar Spur [s=pad C=leg B=rod E=ear] SOURCE",
            "RESISTOR Strip [Neg=west pOS=east] LAYOUT",
            "CAPACITOR Plate [POS=high NEG=low]",
            "Diode Dart [POS=top NEG=bottom]",
            'NMOS Grove "Fir tree" LAYOUT SOURCE',
        ))
        src = "\n".join("LVS DEVICE TYPE " + tail for tail in declarations)
        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements), len(declarations))
        self.check(src)

    def test_device_type_errors(self):
        for tail, code, site in (
            ("MN Grove", "builtin_type", "MN"),
            ("Inductor Loop [POS=x NEG=y]", "builtin_type", "Inductor"),
            ("MOS Leaf [G=x S=y D=z E=w]", "unknown_pin", "E"),
            ("BIPOLAR Fork [C=x B=y E=z D=w]", "unknown_pin", "D"),
            ('DIODE Dart [POS=x NEG=y "SUB"=w]', "unknown_pin", '"SUB"'),
            ('PMOS Leaf [S=u G=v D=w "s"=t]', "duplicate_pin", '"s"'),
            ("LDDMOS Leaf [B=a S=b D=c G=d b=e]", "duplicate_pin", "b"),
            ('RESISTOR Strip [NEG=Tap POS="tap"]', "duplicate_pin", '"tap"'),
            ("LDDDEPL Leaf [S=p G=q B=r] SOURCE", "missing_pin", "[S=p G=q B=r]"),
            ("BIPOLAR Fork [S=x E=y C=z]", "missing_pin", "[S=x E=y C=z]"),
            ("ENH Leaf [G=x D=y]", "missing_pin", "[G=x D=y]"),
        ):
            with self.subTest(tail=tail):
                self.check("LVS DEVICE TYPE " + tail, "semantic.lvs_device." + code, site)

    def test_map_selectors(self):
        src = 'LVS MAP DEVICE "Moss bank" (oldTag) Leaf("new tag") Layout SOURCE'
        tree, _ = self.trees(src)
        directive, = tree.statements
        self.assertEqual(directive.keywords, ["LVS", "MAP", "DEVICE"])
        old, new, layout, source = directive.arguments
        self.assertIsInstance(old, ast.DeviceSelector)
        self.assertIsInstance(new, ast.DeviceSelector)
        self.assertEqual((old.component_type.value, old.component_subtype.name), ("Moss bank", "oldTag"))
        self.assertEqual((new.component_type.name, new.component_subtype.value), ("Leaf", "new tag"))
        self.assertEqual((old.source_text, new.source_text), ('"Moss bank" (oldTag)', 'Leaf("new tag")'))
        self.assertEqual([(s.kind, s.arguments) for s in (layout, source)], [("LAYOUT", []), ("SOURCE", [])])
        self.check(src)

    def test_compatible_maps(self):
        src = ("LVS MAP DEVICE Coil(small) Coil LAYOUT\n"
               "LVS MAP DEVICE Port Pad(wide) SOURCE\n"
               "LVS MAP DEVICE Moss(X1) Stem(X1)\n"
               "LVS MAP DEVICE m(patch) ME(patch)\n"
               "LVS MAP DEVICE LDDN(early) ldd(late)\n"
               'LVS MAP DEVICE "q"(dawn) Q(dusk)')
        tree, _ = self.trees(src)
        self.assertIsNone(tree.statements[0].arguments[1].component_subtype)
        self.assertIsNone(tree.statements[1].arguments[0].component_subtype)
        self.check(src)

    def test_map_errors(self):
        for tail, code, site in (
            ("Coil Stem SOURCE", "missing_subtype", "Stem"),
            ('Moss(Blue) "moss" ("BLUE")', "identical_map", '"moss" ("BLUE")'),
            ("MN(Arch) mn(arch) LAYOUT", "identical_map", "mn(arch)"),
            ("C(tip) D(leg)", "incompatible_types", "D"),
            ("J(early) M(late)", "incompatible_types", "M"),
            ('V(large) "Power pad"', "incompatible_types", '"Power pad"'),
            ("UserCoil L(thin)", "incompatible_types", "L"),
            ("R(rail) Q", "incompatible_types", "Q"),
            ("Stem(cache) lddp(cache)", "incompatible_types", "lddp"),
        ):
            with self.subTest(tail=tail):
                self.check("LVS MAP DEVICE " + tail, "semantic.lvs_device." + code, site)

    def test_type_syntax_errors(self):
        for tail, site in (
            ("", ""), ("MOS", ""), ("MOS LAYOUT", "LAYOUT"), ("MOS [S=x G=y D=z]", "["),
            ("MOS Leaf []", "]"), ("MOS Leaf [G=x]", "]"), ("MOS Leaf [D=a S k]", "k"),
            ("MOS Leaf [D=a S==b]", "=="), ("MOS Leaf [D=a S=]", "]"), ("MOS Leaf [S=a G=1]", "1"),
            ("MOS Leaf [D=a S=b", "["), ("MOS Leaf [D=a S=b] [G=c B=d]", "["),
            ("MOS Leaf LAYOUT [D=a S=b]", "["), ("MOS Leaf SOURCE LAYOUT", "LAYOUT"),
            ("MOS Leaf SOURCE SOURCE", "SOURCE"),
        ):
            with self.subTest(tail=tail):
                self.check(("LVS DEVICE TYPE " + tail).rstrip(), "validation.parse_error", site)

    def test_map_syntax_errors(self):
        for tail, site in (
            ("", ""), ("Stem(red)", ""), ("Stem(red) SOURCE", "SOURCE"),
            ("Stem() Leaf", ")"), ("Stem(old Leaf", "Leaf"), ("Stem(old) Leaf(2)", "2"),
            ("Stem(old) Leaf()", ")"), ("Stem(old) Leaf(new) Branch", "Branch"),
            ("Stem(old) Leaf SOURCE LAYOUT", "LAYOUT"), ("Stem Leaf(new) LAYOUT LAYOUT", "LAYOUT"),
        ):
            with self.subTest(tail=tail):
                self.check(("LVS MAP DEVICE " + tail).rstrip(), "validation.parse_error", site)
