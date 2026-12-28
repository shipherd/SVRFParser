"""Split gate ratios: field ownership, scalar references and extraction checks."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.lvs_split_ratio import fields
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS SPLIT GATE RATIO"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
PREFIX = "semantic.lvs_split_ratio."


class SplitRatioTests(CrossParserChecks):
    def test_spice_letters_and_sides(self):
        for letter in ("", *"wLrCaP"):
            for side in ("", "layout", "source", "layout Source"):
                with self.subTest(letter=letter, side=side):
                    prop_text = '"Width A"' + (f" /* gap */\n( {letter} )" if letter else "")
                    row = HEAD.lower().replace(" ", "\n") + f" Core::NFet {prop_text} 1.25e-1 {side}".rstrip()
                    self.check(row)
                    tree, _ = self.trees(row)
                    node, = tree.statements
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), row))
                    device, prop, value, *options = node.arguments
                    self.assertIsInstance(device, ast.DeviceSelector)
                    self.assertEqual((device.component_type.name, device.component_subtype), ("Core::NFet", None))
                    self.assertIsInstance(prop, ast.FilterProperty)
                    self.assertEqual((prop.property_name.value, prop.constraints), ("Width A", []))
                    self.assertEqual(prop.parameter.name if prop.parameter else "", letter)
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual(value.value, .125)
                    self.assertEqual(list(fields(node)), [("scalar", value)])
                    self.assertEqual([(a.kind, a.arguments) for a in options], [(k, []) for k in side.upper().split()])
                    sites = [(device, "Core::NFet"), (device.component_type, "Core::NFet"),
                             (prop, prop_text), (prop.property_name, '"Width A"'), (value, "1.25e-1")]
                    if letter:
                        sites.append((prop.parameter, letter))
                    for field, raw in sites + list(zip(options, side.split(), strict=True)):
                        start = row.index(f"( {letter} )") + 2 if field is prop.parameter else row.index(raw)
                        self.assertEqual((field.source_text, field.start_offset, field.end_offset),
                                         (raw, start, start + len(raw)))

    def test_only_tolerance_is_numeric(self):
        row = HEAD + ' "Mixed Device" source::Gain '
        for ref in ("SeRiEs", 'ns::"Small Margin"', "layout::Limit"):
            src = f"VARIABLE {ref} 8\n{row}{ref} source"
            self.check(src)
            tree, _ = self.trees(src)
            device, prop, value, _ = tree.statements[-1].arguments
            self.assertEqual((device.component_type.value, prop.property_name.name), ("Mixed Device", "source::Gain"))
            self.assertIsInstance(value, ast.LayerRef)
            self.assertEqual(value.source_text, ref)
        for expr in ("0", "125.5", "(Limit)", "(Limit / 2)", "Limit\n+ 3"):
            self.check("VARIABLE Limit 4\n" + row + expr)
        self.check(row + "Missing", "semantic.reference.scalar_undefined", "Missing")
        self.check(row + "(Limit + 2)", "semantic.reference.scalar_undefined", "Limit")
        self.check(row + "1 / 0", "semantic.numeric.domain", "1 / 0")
        self.check("VARIABLE Limit -1\n" + row + "Limit", INVALID, "Limit")
        self.check("VARIABLE Limit 3\n" + row + "(Limit - 4)", INVALID, "(Limit - 4)")

    def test_invalid_fields(self):
        positive = HEAD + " M Key(w) +2"
        tree, _ = self.trees(positive)
        self.assertEqual(len(tree.statements), 1)
        self.assertEqual(tree.statements[0].arguments[1].parameter.name, "w")
        self.check(positive)
        for tail, site in (
            ('"" Key 2', '""'), ('M "" 2', '""'), ("M Key(z) 3", "z"), ("M Key(WL) 0", "WL"),
            ("M Key -2", "-2"), ("M Key(w) -.25", "-.25"), ("M Key 2 3", "3"),
            ("M Key 1 LAYOUT LAYOUT", "LAYOUT"), ("M Key 1 SOURCE LAYOUT", "LAYOUT"),
            ("M Key 1 LAYOUT SOURCE SOURCE", "SOURCE"),
        ):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src, INVALID, site)
        for tail in ("", " M", " M Key", " M Key(w)", " M Key SOURCE"):
            row = HEAD + tail
            src = row + " LAYER Keep 1"
            self.check(src, SHAPE, row)
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [row, "LAYER Keep 1"])

    def test_adjacent_statements(self):
        pre = "LAYER Base 1\nLAYER Lid 2\n"
        for row in (HEAD + " Mn Length 2", HEAD + " Mn Span(a) 0 LAYOUT"):
            for following in ("LAYOUT PATH In/MiX.gds", "SOURCE PATH In/Top.spi", "SOURCE PRIMARY Chip",
                              "source::Alias = COPY Base", "Layout { COPY 1 }", "LAYER Keep 7",
                              "Base AND Lid", "(Base) AND Lid", "Base AREA > 1", "AND Base Lid", HEAD + " Mn Other 2"):
                for gap in (" ", " // end\r\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = pre + row + gap + following
                        self.check(src)
                        tree, _ = self.trees(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset), (len(pre+row), len(pre+row+gap)))

    def test_false_prefix(self):
        for definition in ("RATIO = COPY 1", "RATIO::Name = COPY 1", "RATIO { COPY 1 }"):
            src = "LVS SPLIT GATE " + definition
            tree, _ = self.trees(src)
            prefix, kept = tree.statements
            self.assertNotEqual(prefix.keywords, HEAD.split())
            self.assertEqual(kept.source_text, definition)

    def test_syntax_recovery(self):
        row = HEAD + " M Key (2 + )"
        src = row + " LAYER Keep 7"
        self.check(src, "validation.parse_error", ")")
        tree, _ = parse_with_diagnostics(src)
        self.assertEqual([n.source_text for n in tree.statements], [row, "LAYER Keep 7"])
        for tail, site in (("M(model) Key 2", "("), ("M Key() 1", ")"), ("M Key(a b) 1", "b"),
                           ("M Key(", None), ("M Key(w", None), ("M Key 1 extra", "extra"),
                           ('M Key "text"', '"text"'), ("M Key 2 +", "2"), ("M::", "::")):
            for following in ("LAYER Keep 7", "Keep = COPY 1", "Keep { COPY 1 }"):
                with self.subTest(tail=tail, following=following):
                    row = HEAD + " " + tail
                    src = row + "\n" + following
                    self.check(src, "validation.parse_error", site or following.split()[0])
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        err, next_node = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((err["type"], offsets(err)), ("ErrorNode", (0, len(row))))
                        self.assertEqual(offsets(next_node), (len(row)+1, len(src)))

    def test_ownership_by_type_property_and_side(self):
        first = HEAD + " Core Gain 2 LAYOUT"
        second = HEAD + " core gain(w) 3"
        code = PREFIX + "duplicate"
        for tail in ("", " LAYOUT", " LAYOUT SOURCE"):
            self.check(first + "\n" + second + tail, code, "gain(w)")
        self.check(first + "\n" + second + " SOURCE")
        self.check(first + "\n" + HEAD + " Core Other 3")
        for mode in ("YES", "TYPES"):
            self.check(first + "\n" + second + "\nLVS COMPARE CASE " + mode)
        for mode in ("SUBTYPES", "STRICT YES"):
            self.check(first + "\n" + second + "\nLVS COMPARE CASE " + mode, code, "gain(w)")
        self.check(f"#IFDEF X\n{first}\n#ELSE\n{second}\n#ENDIF")
        optional = f"#IFDEF X\n{first}\n#ENDIF\n{second}"
        self.check(optional, code, "gain(w)", strict=False, severity="warning")
        self.check(optional, code, "gain(w)")

    def test_geometric_consistency(self):
        mask = "LAYOUT SYSTEM GDSII"
        row = HEAD + " Mixed Gain 1"
        param = HEAD + " Mixed Gain(r) 1"
        self.check(row + "\n" + mask, PREFIX + "device", "Mixed")
        self.check(param + "\n" + mask, PREFIX + "mask_spice", "r")
        self.check(param + " SOURCE\n" + mask)
        self.check("LAYOUT SYSTEM SPICE\n" + param)
        self.check(f"#IFDEF X\n{mask}\n#ELSE\n{param}\n#ENDIF")
        self.check(f"#IFDEF X\n{mask}\n#ENDIF\n{param}", PREFIX + "mask_spice", "r",
                   strict=False, severity="warning")
        pre = mask + "\nLAYER A 1\n"
        device = "DEVICE Mixed(Fast) A A(S) A(D) "
        good = device + "[PROPERTY Gain\nGain=2]\n"
        self.check(pre + good + row)
        self.check(pre + good + "LVS COMPARE CASE TYPES\n" + row)
        self.check(pre + good + "LVS COMPARE CASE TYPES\n" + HEAD + " mixed Gain 1", PREFIX + "device", "mixed")
        self.check(pre + "DEVICE MN A A(S) A(D)\n" + HEAD + " MN L 0")
        for program in ("[PROPERTY Other\nOther=1]", "[PROPERTY Gain\nOther=2]", '[PROPERTY Gain\nGain="text"]',
                        "[PROPERTY Gain\nGain=DFM_VEC_VAL(A, Key)]"):
            with self.subTest(program=program):
                bad = device.replace("Fast", "Slow") + program + "\n"
                self.check(pre + good + bad + row, PREFIX + "property", "Gain")
