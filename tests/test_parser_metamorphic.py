"""Generated SVRF equivalences with grammar and diagnostic oracles for both parsers."""

from itertools import product
from operator import ge, gt, le, lt

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks, check_matrix


LAYERS = "LAYER A 1\nLAYER B 2\nLAYER C 3\n"


def boolean_forms(gap):
    a, b, c = map(ast.LayerRef, "ABC")
    for op in ("AND", "OR"):
        yield f"(A {op}{gap}B)", ast.BinaryOp(op, a, b)

    # AND binds tighter than OR; equal-precedence operators associate left.
    for first, second in product(("AND", "OR"), repeat=2):
        direct = f"A {first}{gap}B {second}{gap}C"
        if (first, second) == ("OR", "AND"):
            grouped = f"A {first}{gap}(B {second}{gap}C)"
            expected = ast.BinaryOp(first, a, ast.BinaryOp(second, b, c))
        else:
            grouped = f"(A {first}{gap}B) {second}{gap}C"
            expected = ast.BinaryOp(second, ast.BinaryOp(first, a, b), c)
        for expr in (direct, grouped):
            # Inside parentheses the next line cannot start a new statement.
            yield (f"({expr})" if "\n" in gap else expr), expected


class ParserMetamorphicTests(CrossParserChecks):
    def test_boolean_precedence_and_continuations(self):
        for gap in (" ", "\t", "\n  ", "\r\n  "):
            with self.subTest(gap=gap):
                rows = [(case(expr), expected) for expr, expected in boolean_forms(gap)
                        for case in (str.upper, str.lower, str.title)]
                src = LAYERS + "".join(f"X{i} = {expr}\n" for i, (expr, _) in enumerate(rows))
                tree, _ = self.trees(src)
                self.check(src)
                for stmt, (expr, expected) in zip(tree.statements[3:], rows, strict=True):
                    node = stmt.expression
                    self.assertEqual(src[node.start_offset:node.end_offset], expr)
                    self.assertTrue(node.structurally_equal(expected), expr)

    def test_size_option_combinations(self):
        allowed = {
            "": {"BEVEL 2", "BY POLYGON"},
            "OVERLAP ONLY": set(),
            "UNDEROVER": {"BY POLYGON"},
            "OVERUNDER": {"BY POLYGON"},
            "INSIDE OF B": {"BEVEL 2"},
            "OUTSIDE OF B": {"BEVEL 2"},
        }
        codes = {"BEVEL 2": "semantic.size.bevel_conflict",
                 "BY POLYGON": "semantic.size.polygon_conflict"}
        baseline = None
        for head, gap in product(("SIZE A", "A SIZE"), (" ", "\n  ")):
            with self.subTest(head=head, gap=gap):
                src, want = LAYERS, []
                variants = product(allowed, ("", "BEVEL 2"), ("", "BY POLYGON"))
                for i, (mode, bevel, polygon) in enumerate(variants):
                    fields = [head, "BY 1", mode, bevel, polygon]
                    src += f"X{i} = " + gap.join(field for field in fields if field) + "\n"
                    for option in (bevel, polygon):
                        if option and option not in allowed[mode]:
                            start = src.rindex(option)
                            want.append((codes[option], "error", start, start + len(option)))
                tree, _ = self.trees(src)
                self.check_diagnostics(src, want)
                if baseline is None:
                    baseline = tree
                else:
                    self.assertTrue(tree.structurally_equal(baseline))

    def test_count_bound_substitution(self):
        cases = []
        lower = ((">", gt), (">=", ge))
        upper = (("<", lt), ("<=", le))
        for (lo, above), (hi, below), limit in product(lower, upper, (2, 4, 6)):
            # All possible witnesses lie between 4 and 6, inclusive.
            valid = any(above(n, 4) and below(n, limit) for n in range(4, 7))
            for value, reverse in product(("4", "(2 + 2)", "Cutoff"), (False, True)):
                first, second = f"{lo} {value}", f"{hi} {limit}"
                if reverse:
                    first, second = second, first
                prefix = f"LAYER A 1\nVARIABLE Cutoff 4\nX = AND A {first} "
                src = prefix + second + "\nNext { COPY A }"
                want = [] if valid else [
                    ("semantic.boolean.interval", "error", len(prefix), len(prefix + second))
                ]
                cases.append((src, want))
        check_matrix(self, cases, strict=True)
