import itertools
import random
import tempfile
import unittest
from pathlib import Path

from svrf_parser import validate_svrf, validate_svrf_file


class ConnectivityModelTests(unittest.TestCase):
    layers = "".join(f"LAYER {name} {i}\n" for i, name in enumerate("ABCDUVWX", 1))

    def check(self, text, expected=()):
        source = self.layers + text
        result = validate_svrf(source, strict=True, follow_includes=False)
        self.assertEqual(sorted((d.code, source[d.start_offset:d.end_offset]) for d in result.diagnostics),
                         sorted(("semantic.connect." + code, name) for code, name in expected))

    def test_equal_priority_convergence_and_forward_hard_root(self):
        rows = ["SCONNECT A B BY V", "SCONNECT A C BY V", "SCONNECT B D BY W", "SCONNECT C D BY W"]
        for order in itertools.permutations(rows):
            self.check("\n".join((*order, "CONNECT A")))

    def test_different_depths_cycles_and_self_loop(self):
        self.check("CONNECT A\nSCONNECT A B\nSCONNECT B C\nSCONNECT A C", [("chain_priority", "C")])
        self.check("CONNECT A\nSCONNECT A B\nSCONNECT B C\nSCONNECT C B", [("chain_priority", "B")])
        self.check("SCONNECT A A", [("chain_priority", "A")])
        self.check("SCONNECT B C\nSCONNECT C B", [("chain_priority", "B")])
        self.check("CONNECT A\nSCONNECT A B C BY V\nSCONNECT B D BY W\nSCONNECT C D BY W")

    def test_contact_levels_and_hard_contact_sharing(self):
        self.check("CONNECT A\nSCONNECT A B BY V\nSCONNECT B C BY V", [("contact_priority", "V")])
        self.check("CONNECT A X BY V\nSCONNECT X B BY V")
        self.check("CONNECT A X BY V\nSCONNECT X B\nSCONNECT B C BY V", [("contact_priority", "V")])

    def test_hard_lower_and_contact_are_incompatible_roles(self):
        self.check("SCONNECT A B\nCONNECT B A", [("lower_role", "B")])
        self.check("CONNECT A\nSCONNECT A B BY B", [("lower_role", "B")])
        self.check("CONNECT A\nSCONNECT A B BY V\nSCONNECT A V", [("lower_role", "V")])
        self.check("CONNECT A X BY V\nSCONNECT A V", [("lower_role", "V")])
        self.check("CONNECT A\nSCONNECT A B\nSCONNECT A C BY B", [("lower_role", "B")])

    def test_missing_upper_and_branch_exclusion(self):
        self.check("SCONNECT A B", [("upper_unconnected", "A")])
        self.check("SCONNECT A B\nCONNECT A")
        self.check("#IFNDEF FLAG\nCONNECT A\n#ELSE\nSCONNECT A B\n#ENDIF", [("upper_unconnected", "A")])
        self.check("CONNECT A\n#IFDEF FLAG\nSCONNECT A B BY V\n#ELSE\nSCONNECT A V BY B\n#ENDIF")
        self.check("CONNECT A\n#IFDEF F\nSCONNECT A B BY V\n#IFDEF G\nSCONNECT B C BY V\n#ENDIF\n#ENDIF",
                   [("contact_priority", "V")])
        self.check("#IFDEF F\nSCONNECT B C BY V\n#ENDIF\nSCONNECT A B BY V\nCONNECT A", [("contact_priority", "V")])

    def test_only_known_input_can_prove_a_missing_upper(self):
        self.check("INCLUDE external_rules\nSCONNECT A B")
        self.check("#ENCRYPT\n| opaque |\n#ENDCRYPT\nSCONNECT A B")
        self.check("#ENCRYPT\nCONNECT A\n#ENDCRYPT\nSCONNECT A B")
        self.check("CONNECT A\n#ENCRYPT\nSCONNECT A B\n#ENDCRYPT\nSCONNECT B C")
        self.check("LAYER \"Rail A\" 10\nSCONNECT \"Rail A\" B\nCONNECT \"Rail A\"")
        self.check("LAYER Lib::N 11\nCONNECT Lib::N\nSCONNECT Lib::N B")

    def test_branch_coverage_and_severity(self):
        tail = "\nSCONNECT A B"
        one = "#IFDEF F\nCONNECT A\n#ENDIF" + tail
        two = "#IFDEF F\nCONNECT A\n#ELSE\n#IFDEF G\nCONNECT A\n#ELSE\nCONNECT A\n#ENDIF\n#ENDIF" + tail
        self.check(two)
        for strict in (False, True):
            diag, = validate_svrf(self.layers+one, strict=strict, follow_includes=False).diagnostics
            self.assertEqual((diag.code, diag.snippet, diag.severity),
                             ("semantic.connect.upper_conditional", "A", "error" if strict else "warning"))
        self.check("#IFDEF F\nINCLUDE external_rules\n#ELSE\nCONNECT A\n#ENDIF" + tail)

    def test_logical_guards_across_different_nesting(self):
        def arm(test, body):
            return test + "\n" + body + "\n#ENDIF"
        hard, soft = "CONNECT A", "SCONNECT A B"
        f, no_f, g, no_g = "#IFDEF F", "#IFNDEF F", "#IFDEF G", "#IFNDEF G"
        self.check(arm(f, hard) + "\n" + arm(g, arm(f, soft)))
        self.check(arm(g, arm(f, hard)) + "\n" + arm(no_f, soft), [("upper_unconnected", "A")])
        self.check(arm(g, arm(f, hard)) + "\n" + arm(f, soft), [("upper_conditional", "A")])
        self.check(arm(g, arm(f, hard)) + "\n" + arm(f, arm(no_g, hard)) + "\n" + arm(f, soft))
        self.check(arm(g, arm(no_f, soft)) + "\n" + arm(f, "INCLUDE unseen"), [("upper_unconnected", "A")])
        self.check(arm(f, "INCLUDE unseen") + "\n" + arm(g, arm(no_f, soft)))  # The include may change F.
        # The three guards cover all four combinations, in different orders.
        self.check("\n".join([arm(f, hard), arm(no_f, arm(g, hard)), arm(no_g, hard), soft]))

    def test_presence_literal_and_expression_tests(self):
        def under(test, row):
            return test + "\n" + row + "\n#ENDIF\n"
        hard, soft = "CONNECT A", "SCONNECT A B"
        self.check(under("#IFDEF MODE red", hard) + under("#IFDEF MODE RED", soft))
        self.check(under("#IFDEF MODE", hard) + under("#IFDEF MODE red", soft))
        self.check(under("#IFDEF MODE red", hard) + under("#IFDEF MODE blue", soft), [("upper_unconnected", "A")])
        self.check(under("#IFDEF MODE red", hard) + under("#IFNDEF MODE", soft), [("upper_unconnected", "A")])
        self.check(under("#IFDEF MODE", hard) + under('#IFDEF_EXP MODE "^red"', soft))
        self.check(under('#IFDEF_EXP MODE "^red"', hard) + under('#IFDEF_EXP MODE "^Red"', soft),
                   [("upper_conditional", "A")])
        self.check(under("#IFDEF MODE", hard) + under("#IFDEF_EXP MODE", soft))
        self.check(under("#IFNDEF MODE red", hard) + under("#IFDEF MODE", hard) + soft)

    def test_guarded_donors_against_explicit_configurations(self):
        rng = random.Random(983)
        names = ("F", "G", "H", "MODE", "MODE red", "MODE BLUE")
        configs = [(*flags, mode is not None, mode == "red", mode == "blue")
                   for flags in itertools.product((False, True), repeat=3) for mode in (None, "red", "blue", "other")]

        def term():
            return [(i, rng.choice((False, True))) for i in rng.sample(range(6), rng.randint(0, 4))]

        def emit(literals, row):
            for i, side in reversed(literals):
                row = ("#IFDEF " if side else "#IFNDEF ") + names[i] + "\n" + row + "\n#ENDIF"
            return row

        def active(literals):
            return {i for i, cfg in enumerate(configs) if all(cfg[k] == sign for k, sign in literals)}

        for case in range(96):
            donors = [term() for _ in range(rng.randint(1, 4))]
            use = term()
            needed = active(use)
            available = set().union(*(active(donor) for donor in donors))
            wanted = [] if needed <= available else [("upper_conditional" if needed & available else "upper_unconnected", "A")]
            with self.subTest(case=case):
                self.check("\n".join([*(emit(d, "CONNECT A") for d in donors), emit(use, "SCONNECT A B")]), wanted)

    def test_repeated_guards_and_mutations(self):
        a = "#IFDEF F\nCONNECT A\n#ENDIF\n"
        self.check(a + "#IFDEF F\nSCONNECT A B\n#ENDIF")
        self.check(a + "#IFDEF G\n#UNDEFINE F\n#ELSE\n#IFDEF F\nSCONNECT A B\n#ENDIF\n#ENDIF")
        self.check(a + "#DEFINE OTHER 1\n#IFDEF F\nSCONNECT A B\n#ENDIF")
        self.check(a + "#IFNDEF F\nSCONNECT A B\n#ENDIF", [("upper_unconnected", "A")])
        self.check(a + "#IFNDEF F\nCONNECT A\n#ENDIF\nSCONNECT A B")
        self.check(a + "#DEFINE F 1\n#IFDEF F\nSCONNECT A B\n#ENDIF", [("upper_conditional", "A")])
        self.check("CONNECT A\n#IFDEF F\nSCONNECT A B BY V\n#ENDIF\n#IFDEF F\nSCONNECT B C BY V\n#ENDIF",
                   [("contact_priority", "V")])
        self.check("CONNECT A\n#IFDEF F\n#IFNDEF F\nSCONNECT A B BY B\n#ENDIF\n#ENDIF")
        self.check('CONNECT A\n#IFDEF_EXP F "^on"\nSCONNECT A B BY V\n#ENDIF\n'
                   '#IFDEF_EXP F "^on"\nSCONNECT B C BY V\n#ENDIF', [("contact_priority", "V")])

    def test_generated_rooted_networks_against_level_propagation(self):
        rng = random.Random(731)
        for case in range(64):
            # Every layer is reachable from A. Independently propagate levels
            # along directed edges and compare them at every incoming contact.
            names = "ABCDUX"
            edges = [(rng.choice(names[:i]), names[i], rng.choice(("", "", "V", "W"))) for i in range(1, len(names))]
            for _ in range(case % 4):
                edges.append((rng.choice(names), rng.choice(names), rng.choice(("", "V", "W"))))
            levels, contacts, valid = {"A": 0}, {}, True
            for upper, lower, via in edges:
                level = levels[upper]+1
                if levels.setdefault(lower, level) != level or via and contacts.setdefault(via, level) != level:
                    valid = False
            rng.shuffle(edges)
            body = self.layers + "\n".join(f"SCONNECT {u} {v}" + (" BY "+c if c else "") for u, v, c in edges) + "\nCONNECT A"
            with self.subTest(case=case):
                result = validate_svrf(body, strict=True, follow_includes=False)
                self.assertEqual(result.valid, valid)
                self.assertTrue(all(d.code.startswith("semantic.connect.") for d in result.diagnostics))

    def test_independently_guarded_role_and_rank_conflicts(self):
        base = "CONNECT A\nSCONNECT A B\n"
        for first, second, code, name in (
            ("SCONNECT A C BY V", "SCONNECT B D BY V", "conditional_contact_priority", "V"),
            ("SCONNECT A C", "SCONNECT B C", "conditional_chain_priority", "C"),
            ("SCONNECT A C BY V", "SCONNECT A V", "conditional_lower_role", "V"),
        ):
            for strict in (False, True):
                src = self.layers + base + "#IFDEF F\n"+first+"\n#ENDIF\n#IFDEF G\n"+second+"\n#ENDIF"
                diag, = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                self.assertEqual((diag.code, diag.snippet, diag.start_offset, diag.severity),
                                 ("semantic.connect."+code, name, src.rindex(" "+name)+1, "error" if strict else "warning"))
            self.check(base+"#IFDEF F\n"+first+"\n#ELSE\n"+second+"\n#ENDIF")
            self.check(base+"#IFDEF F red\n"+first+"\n#ENDIF\n#IFDEF F blue\n"+second+"\n#ENDIF")
        self.check(base+"#IFDEF F\nSCONNECT B C BY V\n#ENDIF\n#IFDEF G\nSCONNECT B D BY V\n#ENDIF")

    def test_include_places_priority_conflict_on_the_supplied_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "deck"
            child = Path(tmp) / "fragment"
            child.write_bytes(b'// via\r\n"V"')
            root.write_bytes((self.layers+"CONNECT A\nSCONNECT A B BY V\nSCONNECT B C BY\nINCLUDE fragment\n").encode())
            d, = validate_svrf_file(root, strict=True, run_directory=tmp).diagnostics
            self.assertEqual((d.code, d.filename, d.include_stack, d.line, d.col, d.snippet),
                             ("semantic.connect.contact_priority", str(child), (str(root),), 2, 1, '"V"'))
