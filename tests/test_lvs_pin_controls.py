"""LVS comparison pin controls: literal fields, boundaries and policy."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


IGNORE = "LVS IGNORE DEVICE PIN"
SWAP = "LVS BUILTIN DEVICE PIN SWAP"
PREFER_PORTS = "LVS PREFER PORT NETS"
SWAP_DUPLICATE = "semantic.lvs_pin_controls.duplicate_swap"
PORTS_DUPLICATE = "semantic.lvs_prefer.duplicate_port_nets"


class LvsPinControls(CrossParserChecks):
    def test_selector_and_ordered_pin_names(self):
        for component, model, pins in (
            ("mIx", None, ("wElL",)),
            ("pArA", '"Thin film"', ("dRiVe", '"return lead"', '"2"', "PeRp")),
            ('"Unit cell"', "dEv", ('"LAYOUT"', '"SOURCE"', '"VARIABLE"')),
        ):
            with self.subTest(model=model):
                selector = component + (f" /* model */ (\r\n {model} )" if model else "")
                row = IGNORE.lower() + " " + selector + "\n  " + " // next\r\n  ".join(pins)
                tree, _ = self.trees(row)
                directive, = tree.statements
                self.assertIsInstance(directive, ast.Directive)
                self.assertEqual(directive.keywords, IGNORE.split())
                self.assertEqual(directive.source_text, row)
                device, *names = directive.arguments
                self.assertIsInstance(device, ast.DeviceSelector)
                self.assertEqual(device.source_text, selector)
                self.assertEqual(device.start_offset, len(IGNORE) + 1)
                self.assertEqual(device.end_offset, device.start_offset + len(selector))
                self.assertEqual(device.component_subtype is None, model is None)
                fields = [device.component_type, device.component_subtype, *names]
                for field, spelling in zip(fields, (component, model, *pins), strict=True):
                    if spelling is None:
                        continue
                    if spelling.startswith('"'):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual(field.value, spelling[1:-1])
                    else:
                        self.assertIsInstance(field, ast.TraceName)
                        self.assertEqual(field.name, spelling)
                    start = row.index(spelling)
                    self.assertEqual((field.start_offset, field.end_offset), (start, start + len(spelling)))
                self.check(row)

    def test_line_breaks_between_all_fields(self):
        for gap in (" ", " /* wrapped\n */ ", " // comment\r\n"):
            with self.subTest(gap=gap):
                row = gap.join((*IGNORE.split(), "DiO", "(", "dEv", ")", "PadA", "PadB"))
                tree, _ = self.trees(row)
                node, = tree.statements
                self.assertEqual(node.source_text, row)
                dev, a, b = node.arguments
                self.assertEqual((dev.component_type.name, dev.component_subtype.name, a.name, b.name),
                                 ("DiO", "dEv", "PadA", "PadB"))
                self.check(row)

    def test_name_list_stops_before_next_statement(self):
        prefix = "LAYER Entry 2\nLAYER Lead 3\n"
        row = IGNORE + " Coil(fine) padA padB"
        for following, kind in (
            ("LeadCopy = COPY Lead", ast.LayerAssignment),
            ('"First pin" { COPY Lead }', ast.RuleCheckBlock),
            ("Entry AND Lead", ast.BinaryOp),
            ("COPY Lead", ast.UnaryOp),
            ("SOURCE PRIMARY Top", ast.Directive),
            ("LAYOUT SYSTEM GDSII", ast.Directive),
            (IGNORE + " Coil(fine) padC", ast.Directive),
            (SWAP + " NO", ast.Directive),
        ):
            for gap in (" ", " // boundary\r\n"):
                with self.subTest(following=following, gap=gap):
                    src = prefix + row + gap + following
                    tree, _ = self.trees(src)
                    first, second = tree.statements[2:]
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual((first.end_offset, second.start_offset),
                                     (len(prefix + row), len(prefix + row + gap)))
                    self.assertIsInstance(second, kind)
                    self.check(src)

    def test_ignore_syntax(self):
        for tail, site in (
            ("", ""), ("M", ""), ("Coil(fine)", ""), ("(fine) pad", "("),
            ("Coil() pad", ")"), ("Coil(red blue) pad", "blue"), ("Coil(2) pad", "2"),
            ("Coil(fine pad", "pad"), ("Coil pad (extra)", "("), ("Coil(fine) 3", "3"),
            ("Coil a, b", ","), ("Coil a >= 1", ">="), ("Coil a 9", "9"),
        ):
            with self.subTest(tail=tail):
                self.check((IGNORE + " " + tail).rstrip(), "validation.parse_error", site)

    def test_empty_names(self):
        for tail in ('"" pinA', 'Coil("") pinA', 'Coil ""', 'Coil pinA ""'):
            with self.subTest(tail=tail):
                self.check(IGNORE + " " + tail, "semantic.directive.invalid_value", '""')

    def test_recovery_keeps_neighbor(self):
        for tail, gap, following, token in (
            (" Coil", "\n", "LAYER Keep 3", "LAYER"),
            (" Coil(fine)", " ", "LAYER Keep 3", "LAYER"),
            (" Coil(fine)", "\r\n", "Saved = COPY Wire", "Saved"),
            (" Coil()", "\n", SWAP + " YES", ")"),
            (" Coil() pad", " ", "LAYER Keep 3", ")"),
            (" Coil pad\n(extra)", "\n", "LAYER Keep 3", "("),
            (" Coil pad [A=B\n C=D]", "\n", "LAYER Keep 3", "["),
        ):
            with self.subTest(tail=tail, token=token):
                bad = IGNORE + tail
                src = bad + gap + following
                tree, warnings = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (bad, following))
                start = src.index(token)
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in warnings],
                                 [("parser.parse_error", start, start + len(token))])
                self.check(src, "validation.parse_error", token)
                if os.getenv("SVRF_NATIVE_EXE"):
                    native = json.loads(self.native(src, "--ast", "--spans"))
                    self.assertEqual([(n["type"], offsets(n)) for n in native["statements"]],
                                     [("ErrorNode", (0, len(bad))), (type(kept).__name__, (len(bad + gap), len(src)))])
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_swap_closed_form(self):
        for value in ("yEs", "nO"):
            row = SWAP.lower() + " // policy\n" + value
            tree, _ = self.trees(row)
            node, = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual((node.keywords, node.arguments), (SWAP.split(), [value.upper()]))
            self.assertEqual(node.source_text, row)
            self.check(row)
        for suffix, error in (("", "missing_argument"), (" ON", "invalid_value"),
                              (' "YES"', "invalid_value"), (" YES NO", "argument_shape")):
            with self.subTest(suffix=suffix):
                self.check(SWAP + suffix, "semantic.directive." + error, SWAP + suffix)

    def test_once_per_configuration(self):
        for head, duplicate in ((SWAP, SWAP_DUPLICATE), (PREFER_PORTS, PORTS_DUPLICATE)):
            with self.subTest(head=head):
                yes, no = head + " YES", head + " NO"
                for second in (yes, no):
                    self.check(yes + "\n" + second, duplicate, second)
                disjoint = f"#IFDEF ACTIVE\n{yes}\n#ELSE\n{no}\n#ENDIF"
                self.check(disjoint)
                self.check(disjoint + "\n" + no, duplicate, no)
                possible = f"#IFDEF ACTIVE\n{yes}\n#ENDIF\n{no}"
                self.check(possible, duplicate, no, strict=False, severity="warning")
                self.check(possible, duplicate, no)

    def test_policies_have_independent_histories(self):
        swap, ports = SWAP + " YES", PREFER_PORTS + " NO"
        first = f"{swap}\n{ports}"
        self.check(first)
        self.check('LVS PREFER NETS FILTER "Signal"\n' + ports)
        disjoint = f"#IFDEF ACTIVE\n{swap}\n#ELSE\n{ports}\n#ENDIF"
        for prefix, severity in ((first, "error"), (disjoint, "warning")):
            with self.subTest(severity=severity):
                next_ports, next_swap = PREFER_PORTS.lower() + "\nyes", SWAP.lower() + " no"
                src = f"{prefix}\n{next_ports}\n{next_swap}"
                self.trees(src)
                self.check_diagnostics(src, [
                    (PORTS_DUPLICATE, severity, len(prefix) + 1, len(prefix) + 1 + len(next_ports)),
                    (SWAP_DUPLICATE, severity, len(src) - len(next_swap), len(src)),
                ], strict=False)
