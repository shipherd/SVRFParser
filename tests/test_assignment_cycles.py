from itertools import product

from svrf_parser import validate_svrf
from tests.parser_checks import CrossParserChecks, check_matrix


CODE = "semantic.assignment.cycle"


def expected(*sites):
    return [(CODE, "error", pos, pos + len(word)) for pos, word in sites]


class AssignmentCycleTests(CrossParserChecks):
    def test_cycle_sites_are_references_not_definitions(self):
        for name in ("Wire", "Tech::Wire", '"Wire Name"'):
            self.check(name + " = COPY " + name, CODE, name, strict=False)
        for prefix, suffix in (("", ""), ("R {\n", "\nCOPY A\n}"),
                               ("DMACRO Make Input {\n", "\nCOPY A\n}")):
            src = prefix + "A = COPY b\nB = 1 AND a\nTail = COPY A" + suffix
            self.check_diagnostics(src, expected((src.index(" b") + 1, "b"),
                                                 (src.index(" a") + 1, "a")))

    def test_only_layer_operands_in_the_same_scope_participate(self):
        for src in ("A = COPY B\nB = COPY 1", "A = NET 1 A", "A = SIZE 1 BY A",
                    "A = COPY B\nB = COPY 1\nR { B = COPY A\n COPY B }",
                    "A = COPY 1\nB = COPY 2\nR { A = COPY B\n COPY A }\nS { B = COPY A\n COPY B }",
                    "#DEFINE OFF\n#IFNDEF OFF\nA = COPY A\n#ENDIF"):
            self.check(src)

    def test_one_configuration_must_reach_the_whole_cycle(self):
        cases = []
        for flags in product(("F", "!F", "G", "!G"), repeat=3):
            src = ""
            sites = []
            for name, target, flag in zip("ABC", "BCA", flags):
                keyword = "#IFNDEF" if flag.startswith("!") else "#IFDEF"
                src += f"{keyword} {flag[-1]}\n{name} = COPY "
                sites.append((len(src), target))
                src += f"{target}\n#ELSE\n{name} = COPY 1\n#ENDIF\n"
            reachable = any(all(state[flag[-1]] == (len(flag) == 1) for flag in flags)
                            for state in (dict(F=f, G=g) for f, g in product((False, True), repeat=2)))
            cases.append((src, expected(*sites) if reachable else []))
        check_matrix(self, cases, strict=True)

    def test_edge_check_after_assignment_is_not_a_self_reference(self):
        layers = 'LAYER Metal 1\nLAYER Via 2\nLAYER Tech::Mask 3\n'
        row = 'Result = (Metal INTERACT Via) NOT Tech::Mask'
        for op in ("INSIDE", "OUTSIDE"):
            for gap in (" ", "\r\n"):
                for args in ('Result Via', 'Result "Via"', 'Result Tech::Mask', 'Result\nVia'):
                    tail = op + gap + "EDGE " + args
                    src = layers + "R {\n" + row + "\n" + tail + "\n}"
                    with self.subTest(op=op, gap=gap, args=args):
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements[-1].body], [row, tail])
                        self.check(src)
            src = layers + 'Result = Metal\n' + op + ' EDGE Via\nAfter = COPY Metal'
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[-2].expression.op, op + " EDGE")
            self.check(src)

    def test_keyword_named_last_layer_or_following_directive(self):
        src = ("LAYER Metal 1\nLAYER Mask 2\nCheck {\n"
               "    Kept = Metal NOT Mask\n    OUTSIDE EDGE Kept Mask\n}")
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[-1].body[-1].right.name, "MASK")
        self.check(src)
        src = "LAYER Metal 1\nLAYER Via 2\nCutout = Metal\nOUTSIDE EDGE Via\nLAYOUT PRIMARY Top"
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[-1].keywords, ["LAYOUT", "PRIMARY"])
        self.check(src)

    def test_deep_chain_and_shared_tail(self):
        chain = "".join(f"X{i} = COPY X{i+1}\n" for i in range(1500))
        src = chain + "X1500 = X1499 AND 1"
        self.check_diagnostics(src, expected((src.index("X1500"), "X1500"),
                                             (src.rindex("X1499"), "X1499")))
        loop = chain + "X1500 = COPY X0"
        ds = validate_svrf(loop, strict=True, follow_includes=False).diagnostics
        self.assertEqual([d.code for d in ds], [CODE] * 1501)
        guarded = "#IFDEF F\n" + loop + "\n#ENDIF"
        sites = [(guarded.index(f"COPY X{i}\n") + 5, f"X{i}") for i in range(1501)]
        check_matrix(self, [(guarded, sorted(expected(*sites)))], strict=True)
