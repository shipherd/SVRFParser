"""Typed gate tolerances, side selection and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.lvs_gate_tolerance import fields
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS RECOGNIZE GATES TOLERANCE"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
DUPLICATE = "semantic.lvs_gate_tolerance.duplicate"


class GateToleranceTests(CrossParserChecks):
    def test_numeric_and_string_forms_by_side(self):
        for clause, modes, values in (
            ("1.25", [], [1.25]),
            ("SERIES 0", ["SERIES"], [0]),
            ("PARALLEL .75", ["PARALLEL"], [.75]),
            ("SERIES 3 PARALLEL 4", ["SERIES", "PARALLEL"], [3, 4]),
            ("STRING", ["STRING"], []),
            ("STRING SERIES", ["STRING", "SERIES"], []),
            ("STRING PARALLEL", ["STRING", "PARALLEL"], []),
            ("STRING SERIES PARALLEL", ["STRING", "SERIES", "PARALLEL"], []),
        ):
            for side in ("", "LAYOUT", "SOURCE", "LAYOUT SOURCE"):
                with self.subTest(clause=clause, side=side):
                    src = f"{HEAD} mN(LoVt) dIm {clause} {side}".rstrip()
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual(node.source_text, src)
                    device, prop, *tail = node.arguments
                    self.assertIsInstance(device, ast.DeviceSelector)
                    self.assertEqual((device.component_type.name, device.component_subtype.name), ("mN", "LoVt"))
                    self.assertIsInstance(prop, ast.FilterProperty)
                    self.assertEqual((prop.property_name.name, prop.parameter, prop.constraints), ("dIm", None, []))
                    options = [a for a in tail if isinstance(a, ast.GeometryOption)]
                    self.assertEqual([a.kind for a in options], modes + side.split())
                    self.assertEqual([(role, a.value) for role, a in fields(node)], [("scalar", x) for x in values])
                    for option in options:
                        expected = int(bool(values) and option.kind in {"SERIES", "PARALLEL"})
                        self.assertEqual(len(option.arguments), expected)

    def test_qualified_and_quoted_names(self):
        selector = 'Core::Fet /* gap */\n( layout::MiXeD )'
        for letter in "wLrCaP":
            with self.subTest(letter=letter):
                name = '"Width A"\n( ' + letter + ' )'
                src = HEAD.lower().replace(" ", "\n") + " " + selector + "\n" + name + " series 1.5"
                self.check(src)
                tree, _ = self.trees(src)
                device, prop, series = tree.statements[0].arguments
                self.assertEqual((device.component_type.name, device.component_subtype.name),
                                 ("Core::Fet", "layout::MiXeD"))
                self.assertEqual((prop.property_name.value, prop.parameter.name), ("Width A", letter))
                self.assertEqual((series.kind, series.arguments[0].value), ("SERIES", 1.5))
                for field, spelling in ((device, selector), (device.component_subtype, "layout::MiXeD"),
                                        (prop, name), (prop.parameter, letter), (series, "series 1.5"),
                                        (series.arguments[0], "1.5")):
                    start = src.index(spelling) if field is not prop.parameter else src.index("( " + letter + " )") + 2
                    self.assertEqual((field.source_text, field.start_offset, field.end_offset),
                                     (spelling, start, start + len(spelling)))
        src = HEAD + ' M("Fast model") source::Tag STRING PARALLEL'
        self.check(src)
        tree, _ = self.trees(src)
        device, prop, _, _ = tree.statements[0].arguments
        self.assertEqual(device.component_subtype.value, "Fast model")
        self.assertEqual(prop.property_name.name, "source::Tag")

    def test_only_tolerances_are_numeric(self):
        row = HEAD + " mN(LoVt) Span(w) "
        for value in ("+2", "-.25"):
            tree, _ = self.trees(row + value)
            self.assertEqual(len(tree.statements), 1)
            self.assertEqual(tree.statements[0].arguments[1].parameter.name, "w")
            self.check(row + value, INVALID if value.startswith("-") else None, value)
        src = "VARIABLE Limit 5\n" + row + "SERIES (Limit / 2) PARALLEL Limit + 1 LAYOUT SOURCE"
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([(role, a.source_text) for role, a in fields(tree.statements[-1])],
                         [("scalar", "(Limit / 2)"), ("scalar", "Limit + 1")])
        self.check(row + "MissingTol", "semantic.reference.scalar_undefined", "MissingTol")
        self.check(row + "PARALLEL MissingTol", "semantic.reference.scalar_undefined", "MissingTol")
        self.check("VARIABLE Limit 2\n" + row + "SERIES Limit PARALLEL (Limit - 3)", INVALID, "(Limit - 3)")
        self.check("VARIABLE Limit -1\n" + row + "Limit", INVALID, "Limit")
        self.check(HEAD + " md Length (2 + 3)")
        qualified = 'ns::"Small Margin"'
        src = f"VARIABLE {qualified} 5\n{row}PARALLEL {qualified}"
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[1].arguments[2].arguments[0].source_text, qualified)
        self.check(row + "SERIES (STRING)", "validation.parse_error", "(")

    def test_invalid_fields(self):
        for tail, site in (
            ('"" Key 1', '""'), ('m("") Key 1', '""'), ('m "" STRING', '""'),
            ("m Key(z) 1", "z"), ("m Key(w) STRING", "w"), ("m Key -2", "-2"),
            ("m Key SERIES -.5", "-.5"), ("m Key PARALLEL", "PARALLEL"),
            ("m Key SERIES PARALLEL 1", "SERIES"), ("m Key 3 7", "7"),
            ("m Key 1 SERIES 2", "SERIES 2"), ("m Key PARALLEL 3 SERIES 4", "SERIES 4"),
            ("m Key SERIES 3 SERIES 4", "SERIES 4"), ("m Key STRING 8", "8"),
            ("m Key STRING SERIES 2", "2"), ("m Key STRING SERIES SERIES", "SERIES"),
            ("m Key STRING PARALLEL SERIES", "SERIES"), ("m Key 1 STRING", "STRING"),
            ("m Key 1 SOURCE LAYOUT", "LAYOUT"), ("m Key STRING LAYOUT SOURCE SOURCE", "SOURCE"),
        ):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src, INVALID, site)
        for tail in ("", " M", " M(model) Key", " M Key LAYOUT"):
            src = HEAD + tail
            self.check(src, SHAPE, src)

    def test_adjacent_statements(self):
        for row in (HEAD + " M(model) Key 2", HEAD + " M Key STRING SERIES LAYOUT"):
            for following in ("LAYOUT PATH Input/Case.gds", "SOURCE PRIMARY Top", "LAYER Keep 7",
                              "Parallel = COPY 1", "source::Alias = COPY 1", "Layout { COPY 1 }",
                              "Base AND Lid", "(Base) AND Lid", "Base AREA > 1", HEAD + " M OtherKey PARALLEL 3"):
                for gap in (" ", " // end\r\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        pre = "LAYER Base 1\nLAYER Lid 2\n"
                        src = pre + row + gap + following
                        self.check(src)
                        tree, _ = self.trees(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset), (len(pre+row), len(pre+row+gap)))
        for tail, code, site in ((" M Key", SHAPE, None), (" M Key SERIES", INVALID, "SERIES")):
            row = HEAD + tail
            src = row + " SOURCE PRIMARY Top"
            self.check(src, code, site or row)
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [row, "SOURCE PRIMARY Top"])
        row = HEAD + " M"
        src = row + "\nAREA 1 > 2"
        self.check(src, SHAPE, row)
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements], [row, "AREA 1 > 2"])

    def test_bad_selector_recovery(self):
        for tail, site in ((" M() Key 1", ")"), (" M(x extra) Key 1", "extra"), (" M(2) Key 1", "2"),
                           (" M Key() 1", ")"), (" M Key(a b) 1", "b"), (" M(", None),
                           (" M(model", None), (" M Key(", None), (" M Key(w", None)):
            for following in ("LAYER Keep 7", "Keep = COPY 1", "Keep { COPY 1 }"):
                with self.subTest(tail=tail, following=following):
                    row = HEAD + tail
                    src = row + "\n" + following
                    self.check(src, "validation.parse_error", site or following.split()[0])
                    tree, warnings = parse_with_diagnostics(src)
                    self.assertEqual(len(warnings), 1)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        err, next_node = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((err["type"], offsets(err)), ("ErrorNode", (0, len(row))))
                        self.assertEqual(offsets(next_node), (len(row)+1, len(src)))

    def test_property_ownership(self):
        first = HEAD + " Core(Fast) Gain(w) 2 LAYOUT"
        other = HEAD + " core(fast) gain STRING"
        for suffix in ("", " LAYOUT", " LAYOUT SOURCE"):
            self.check(first + "\n" + other + suffix, DUPLICATE, "gain")
        self.check(first + "\n" + other + " SOURCE")
        self.check(first + "\n" + HEAD + " Core Gain 3")
        self.check(first + "\n" + HEAD + " Core(Fast) OtherGain 3")
        for mode in ("TYPES", "SUBTYPES", "YES"):
            self.check(first + "\n" + other + "\nLVS COMPARE CASE " + mode)
        self.check(f"#IFDEF CHOICE\n{first}\n#ELSE\n{other}\n#ENDIF")
        optional = f"#IFDEF CHOICE\n{first}\n#ENDIF\n{other}"
        self.check(optional, DUPLICATE, "gain", strict=False, severity="warning")
        self.check(optional, DUPLICATE, "gain")
