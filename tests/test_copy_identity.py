"""Connectivity of direct and chained copies, including guarded source definitions."""

import itertools
import random
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


BASE = "LAYER U 1\nLAYER M 2\nLAYER L 3\nLAYER V 4\nLAYER W 5\nCONNECT U\n"
CONTACTS = "SCONNECT U M BY First\nSCONNECT M L BY Second"


class CopyIdentityTests(unittest.TestCase):
    def test_copy_position_and_precedence(self):
        for postfix, prefix in (("M COPY", "COPY M"), ('"001" COPY', 'COPY "001"'),
                                ("(A OR B) COPY", "COPY (A OR B)"), ("(M COPY) COPY", "COPY COPY M"),
                                ("M COPY AND N", "(COPY M) AND N"), ("F ? M COPY : N", "F ? (COPY M) : N")):
            for fmt in ("{}", "X = {}", "R {{ {} }}"):
                text = fmt.format(postfix)
                tree = parse(text, strict=True)
                self.assertTrue(tree.structurally_equal(parse(fmt.format(prefix), strict=True)), text)
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
                if postfix == "M COPY":
                    op, = (n for n in tree.walk() if isinstance(n, ast.UnaryOp))
                    self.assertEqual((op.source_text, op.operand.source_text), ("M COPY", "M"))
        self.contacts("First = V COPY\nSecond = COPY V", "contact_priority")

    def test_independent_prefix_copy_and_missing_input_recovery(self):
        tree = parse("R { COPY M\n  COPY\n // an operand follows\n N }\nX = COPY M COPY N", strict=True)
        self.assertEqual([n.operand.name for n in tree.statements[0].body], ["M", "N"])
        self.assertEqual([n.operand.name for n in (tree.statements[1].expression, tree.statements[2])], ["M", "N"])
        for delim in (" ", "\n", "\r\n"):
            src = "Bad = COPY" + delim + "Good = COPY M"
            tree, ds = parse_with_diagnostics(src)
            self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], [("parser.parse_error", "COPY")])
            self.assertEqual((tree.statements[0].skipped_text, tree.statements[1].name), ("Bad = COPY", "GOOD"))
        for sep in ("#IFDEF F\nGood = COPY M\n#ENDIF", "R { COPY M }"):
            tree, ds = parse_with_diagnostics("Bad = COPY\n" + sep)
            self.assertEqual((len(ds), len(tree.statements)), (1, 2))
        tree = parse("X = COPY M\nCOPY = COPY N\nCOPY::Sub = COPY V", strict=True)
        self.assertEqual([n.name for n in tree.statements], ["X", "COPY", "COPY::SUB"])

    def test_layer_and_scalar_diagnostic_roles(self):
        for outer in ("{}", "R {{ {} }}", "X = {}"):
            s = "LAYER Dummy 1\n" + outer.format('F ? M COPY : "001"')
            ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
            self.assertEqual([(d.code, d.snippet) for d in ds], [("semantic.reference.scalar_undefined", "F"),
                             ("semantic.reference.undefined", "M"), ("semantic.reference.undefined", '"001"')])
        s = "LAYER Dummy 1\nVARIABLE V F ? A : B"
        ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, d.snippet) for d in ds], [("semantic.reference.scalar_undefined", ch) for ch in "FAB"])
    def checks(self, source, expected):
        for strict in (False, True):
            ds = validate_svrf(source, strict=strict, follow_includes=False).diagnostics
            actual = [(d.code, d.severity, d.start_offset, d.end_offset, d.snippet)
                      for d in ds if d.code.startswith(("semantic.connect.", "semantic.attach."))]
            want = []
            for code, position, text in expected:
                severity = "warning" if not strict and ("conditional" in code) else "error"
                want.append(("semantic."+code, severity, position, position+len(text), text))
            self.assertEqual(sorted(actual), sorted(want))

    def contacts(self, defs, code=None):
        text = BASE + defs + "\n" + CONTACTS
        self.checks(text, [] if not code else [("connect."+code, text.rindex("Second"), "Second")])

    def test_copy_depth_names_and_numbers(self):
        for a, b, shared in (("V", "V", True), ("V", "0004", True), ("V", "First", False),
                             ("V", '"004"', False), ("(COPY V)", "Mid", True),
                             ("Mid", "0004", False), ('"Two Words"', "W", True),
                             ("V", "Other", False)):
            with self.subTest(a=a, b=b):
                self.contacts('LAYER "Two Words" W\nLAYER "004" W\nMid = COPY V\nOther = SIZE V BY 1\n'
                              f'First = COPY {a}\nSecond = COPY {b}', "contact_priority" if shared else None)

    def test_aliases_follow_conditions_without_crossing_arms(self):
        def choose(switch, yes, no):
            return f"#IFDEF {switch}\n{yes}\n#ELSE\n{no}\n#ENDIF\n"
        pick = choose("F", "LAYER A V", "LAYER A W")
        for switch, yes, no, expected in (
                ("F", "V", "W", "contact_priority"), ("F", "W", "V", None),
                ("G", "V", "W", "conditional_contact_priority")):
            self.contacts("First = COPY A\nSecond = COPY B\n"+pick+choose(switch, "LAYER B "+yes, "LAYER B "+no), expected)
        self.contacts("First = COPY COPY V\nSecond = COPY X\n" + choose("F", "X = COPY V", "X = COPY W"),
                      "conditional_contact_priority")
        self.contacts("First = COPY A\nSecond = COPY A\n"+pick, "contact_priority")
        self.contacts("First = COPY V\nDMACRO Local { Second = COPY V }\nDebug { Second = COPY V }")

    def test_upper_label_attach_and_lower_roles(self):
        a = BASE+"First = COPY V\n"
        for expr, shared in (("V", True), ("First", False)):
            src = a+"Second = COPY "+expr+"\nCONNECT First\n"
            for suffix, mismatch, absent in (
                    ("SCONNECT Second L", None, "connect.upper_unconnected"),
                    ("SCONNECT U Second", "connect.lower_role", None),
                    ("ATTACH M Second", None, "attach.target_not_connected"),
                    ("LABEL ORDER Second", None, "connect.label_not_connected")):
                text, code = src+suffix, mismatch if shared else absent
                self.checks(text, [] if not code else [(code, text.rindex("Second"), "Second")])

    def test_generated_aliases_against_concrete_copy_depths(self):
        rng = random.Random(1879)
        counts = set()
        for case in range(84):
            definitions, names = [], ["V", "W"]
            for i in range(6):
                branches = tuple((rng.choice(names), rng.randrange(3)) for _ in range(2))
                definitions.append((f"N{i}", rng.randrange(3), branches))
                names.append(f"N{i}")
            left, right = rng.sample(names, 2)
            def line(name, op):
                key, copies = op
                return f"{name} = " + "COPY "*copies + key if copies else f"LAYER {name} {key}"
            # Forward references are intentional. The oracle resolves a concrete
            # configuration to a base layer and a number of copy applications.
            source = f"First = COPY {left}\nSecond = COPY {right}\n"
            for name, bit, ops in reversed(definitions):
                source += f"#IFDEF F{bit}\n{line(name, ops[1])}\n#ELSE\n{line(name, ops[0])}\n#ENDIF\n"
            hits = []
            for cfg in itertools.product((0, 1), repeat=3):
                values = {s: (s, 0) for s in ("V", "W")}
                for name, bit, ops in definitions:
                    key, d = ops[cfg[bit]]
                    base, steps = values[key]
                    values[name] = base, steps+d
                hits.append(values[left] == values[right])
            status = "contact_priority" if all(hits) else "conditional_contact_priority" if any(hits) else None
            counts.add(status)
            with self.subTest(case=case):
                self.contacts(source, status)
        self.assertEqual(counts, {None, "conditional_contact_priority", "contact_priority"})
