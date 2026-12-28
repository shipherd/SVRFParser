"""Conductor order, shielding and boundaries in parasitic extraction."""

import json
import os
from itertools import permutations, product

from svrf_parser import ast, parse
from tests.parser_checks import CrossParserChecks, check_matrix


LAYERS = ("Lower", "Low", "High", "Upper")
BASE = "".join(f"LAYER {name} {i}\n" for i, name in enumerate((*LAYERS, "Hole"), 1))
ORDER = "CAPACITANCE ORDER "
CODE = "semantic.capacitance."


class CapacitanceTests(CrossParserChecks):
    def test_conductors_and_shields_require_polygon_layers(self):
        for expr in ("INTERNAL 31 < 2", "ANGLE 31 == 45"):
            for command in ('ORDER "Target"', 'INTRINSIC Low INSIDE OF "Target"',
                            'CROSSOVER "Target" High'):
                with self.subTest(expr=expr, command=command):
                    src = BASE + f"Target = {expr}\nCAPACITANCE {command}"
                    self.check(src, "semantic.pex.polygon", '"Target"')

    def test_shield_positions(self):
        cases = []
        for order in permutations(LAYERS):
            a, b, c, d = map(order.index, ("Low", "High", "Lower", "Upper"))
            for calc, shields, ok in (
                ("INTRINSIC Low", "Lower", a < c),
                ("INTRINSIC Low High", "Lower", a < c and b < c),
                ("CROSSOVER Low High", "Lower", (a < c) == (b < c)),
                ("CROSSOVER Low High", "Lower Upper", c < a < d and c < b < d),
            ):
                clause = "INSIDE OF " + shields
                src = BASE + "CAPACITANCE " + calc + " " + clause + "\n" + ORDER + " ".join(order)
                start = src.index(clause)
                cases.append((src, [] if ok else [(CODE + "shield_order", "error", start, start+len(clause))]))
        check_matrix(self, cases, strict=True)

    def test_name_boundaries(self):
        for gap in (" ", "\n"):
            src = gap.join(("CONNECT Low High BY Hole", 'CAPACITANCE INTRINSIC "Low" INSIDE OF High',
                            "CAPACITANCE ORDER Low High", "Out = COPY Low"))
            tree, _ = self.trees(src)
            connect, calc, stack, assignment = tree.statements
            self.assertEqual(connect.layers, ["LOW", "HIGH"])
            self.assertEqual(calc.arguments[-1].kind, "INSIDE OF")
            self.assertEqual(calc.arguments[-1].source_text, "INSIDE OF High")
            self.assertEqual(stack.arguments[-1].source_text, "High")
            self.assertEqual(assignment.name, "OUT")
            self.check(BASE + src)
        tree, _ = self.trees('CAPACITANCE ORDER Tech::Low\n"metal top"\nLow AND High')
        self.assertEqual(len(tree.statements), 2)
        self.assertIsInstance(tree.statements[1], ast.BinaryOp)
        self.assertEqual(tree.statements[0].arguments[0].name, "TECH::LOW")
        tree, _ = self.trees('CONNECT Low "CAPACITANCE" Order::Wire\nCAPACITANCE = COPY High')
        self.assertEqual(len(tree.statements[0].layers), 3)
        self.assertEqual(tree.statements[1].name, "CAPACITANCE")

    def test_named_layers_and_vias(self):
        self.check(BASE + ORDER + "Low Missing", "semantic.reference.undefined", "Missing")
        self.check(BASE + ORDER + 'Low "low"', CODE + "duplicate_layer", '"low"')
        self.check(BASE + ORDER + 'Low ""', "semantic.directive.invalid_value", '""')
        self.check(BASE + "CONNECT Low High BY Hole\n" + ORDER + "Low Hole High", CODE + "via_layer", "Hole")
        self.check(BASE + "CAPACITANCE CROSSOVER Low", "semantic.directive.argument_shape",
                   "CAPACITANCE CROSSOVER Low")
        self.check(BASE + "CAPACITANCE INTRINSIC Low INSIDE OF Missing", "semantic.reference.undefined", "Missing")

    def test_order_guards(self):
        self.check(BASE + "#IFDEF Mode\n" + ORDER + "High Low\n#ELSE\n" + ORDER + "Low High\n#ENDIF\n"
                   "#IFNDEF Mode\nCAPACITANCE INTRINSIC Low INSIDE OF High\n#ENDIF")
        self.check(BASE + ORDER + "High Low\n" + ORDER + "High Low", CODE + "duplicate_order", ORDER + "High Low")
        self.check(BASE + "#IFDEF Mode\nCONNECT Low High BY Hole\n#ELSE\n" + ORDER + "Low Hole High\n#ENDIF")

    def test_malformed_name_preserves_next_rule(self):
        for tail in ("ORDER Low::", "INTRINSIC Low INSIDE OF", "ORDER"):
            src = "CAPACITANCE " + tail + "\nKeep { COPY Low }"
            tree = parse(src)
            self.assertEqual(tree.statements[-1].name, "KEEP")
            self.assertIsInstance(tree.statements[0], ast.ErrorNode)
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(tree.to_dict(False), json.loads(self.native(src, "--ast")))

    def test_guarded_connectivity_boundaries(self):
        first = ORDER + "Low High\n"
        second = ORDER + "High Low"
        enabled = BASE + "DRC INCREMENTAL CONNECT YES\n"
        self.check(enabled + first + "DISCONNECT\n" + second)
        self.check(enabled + first + "#IFDEF A\nDISCONNECT\n#ENDIF\n#IFDEF A\n" + second + "\n#ENDIF")
        self.check(enabled + first + "#IFDEF A\nDISCONNECT\n#ENDIF\n#IFNDEF A\n" + second + "\n#ENDIF",
                   CODE + "duplicate_order", second)
        self.check(enabled + first + "#IFDEF A\nDISCONNECT\n#ELSE\nDISCONNECT\n#ENDIF\n" + second)
        src = BASE + first + "DISCONNECT\n" + second
        stop, last = src.index("DISCONNECT"), src.index(second)
        self.check_diagnostics(src, [
            ("semantic.connect.disconnect_inactive", "warning", stop, stop + len("DISCONNECT")),
            (CODE + "duplicate_order", "error", last, len(src)),
        ], False)

    def test_order_disconnect_matrix(self):
        # Evaluate the four external configurations independently of the parser.
        guards = {
            "": lambda a, b: True,
            "#IFDEF A": lambda a, b: a, "#IFNDEF A": lambda a, b: not a,
            "#IFDEF B": lambda a, b: b, "#IFNDEF B": lambda a, b: not b,
        }

        def row(guard, body):
            return f"{guard}\n{body}\n#ENDIF\n" if guard else body + "\n"

        cases = []
        second = ORDER + "High Low"
        for first, stop, last in product(guards, repeat=3):
            src = (BASE + "DRC INCREMENTAL CONNECT YES\n" + row(first, ORDER + "Low High")
                   + row(stop, "DISCONNECT") + row(last, second))
            conflict = any(guards[first](a, b) and guards[last](a, b) and not guards[stop](a, b)
                           for a, b in product((True, False), repeat=2))
            start = src.index(second)
            issue = (CODE + "duplicate_order", "error", start, start + len(second))
            cases.append((src, [issue] if conflict else []))
        check_matrix(self, cases, strict=True)
