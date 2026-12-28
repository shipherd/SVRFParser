"""Fields, numeric bounds and statement ownership for MINCAP and RONLY."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


MINCAP = "PEX REDUCE MINCAP"
RONLY = "PEX REDUCE RONLY"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexMincapTests(CrossParserChecks):
    def test_fields_and_spans(self):
        for command, fields in (
            (MINCAP, ("coMbine", "3.75e-2")), (MINCAP, ("reMove", ".625")), (MINCAP, ("Remove", "nO")),
            (RONLY, ()), (RONLY, ("sParsify",)), (RONLY, ("aGgressive",)),
        ):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(command=command, fields=fields, gap=gap):
                    body = gap.join([*command.lower().split(), *fields])
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2 + len(body), body))
                    for arg, raw in zip(node.arguments, fields, strict=True):
                        pos = src.index(raw)
                        self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (pos, pos + len(raw), raw))
                        if raw.isalpha():
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))
                        else:
                            self.assertIsInstance(arg, ast.NumberLiteral)
                            self.assertEqual(arg.value, float(raw))

    def test_thresholds(self):
        prefix = "VARIABLE Remove::Cap .375\nVARIABLE factor 3\n"
        expr = "Remove::Cap\n* factor"
        src = prefix + MINCAP + " COMBINE " + expr
        tree, _ = self.trees(src)
        self.check(src)
        _, value = tree.statements[-1].arguments
        self.assertIsInstance(value, ast.BinaryOp)
        self.assertEqual((value.op, value.source_text), ("*", expr))
        self.assertEqual((value.left.name, value.left.source_text), ("REMOVE::CAP", "Remove::Cap"))
        self.assertEqual((value.right.name, value.right.source_text), ("FACTOR", "factor"))
        self.trees(MINCAP + ' REMOVE (No::"Cap Max" / 2)')
        self.check(MINCAP + " REMOVE +5e-8")
        for mode, field in (("COMBINE", "0"), ("REMOVE", "-.25"), ("REMOVE", "(factor - 3)"),
                            ("COMBINE", "Remove::Cap * -2")):
            with self.subTest(mode=mode, field=field):
                src = prefix + MINCAP + " " + mode + "\n" + field
                self.trees(src)
                self.check(src, INVALID, field)
                self.check(src, INVALID, field, strict=False)
        self.check(MINCAP + " COMBINE 2 / 0", "semantic.numeric.domain", "2 / 0")
        self.check(MINCAP + " REMOVE limitA", "semantic.reference.scalar_undefined", "limitA")
        self.check(MINCAP + " COMBINE cap\nVARIABLE CAP 3", "semantic.variable.before_definition", "cap")

    def test_reduction_heads(self):
        rows = [MINCAP + " REMOVE .125", "PEX REDUCE MINRES SHORT 0", RONLY,
                "PEX REDUCE CC RATIO .25", "PEX REDUCE MINMUTUAL .5", "PEX REDUCE STUB NO"]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual([s.source_text for s in tree.statements], rows)
            self.assertEqual([s.keywords for s in tree.statements], [s.split()[:3] for s in rows])

    def test_adjacent_statements(self):
        for body in (MINCAP + " COMBINE 1", MINCAP + " REMOVE NO", RONLY, RONLY + " SPARSIFY"):
            for following in ("Aggressive = COPY Foil", "Sparsify::Alt = COPY Foil", "Sparsify { COPY Foil }",
                              "Aggressive AND Foil", "(Foil) OR Clip", "AND Foil Clip", "LAYER Other 3",
                              'LAYOUT PATH "Maps/Case.Gds"'):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))
                        self.assertEqual((node.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_false_prefix(self):
        for word in ("MINCAP", "RONLY"):
            for tail in (" = COPY Foil", "::Alt = COPY Foil", " { COPY Foil }"):
                with self.subTest(word=word, tail=tail):
                    tree, _ = self.trees("PEX REDUCE " + word + tail)
                    short, kept = tree.statements
                    self.assertEqual((short.keywords, short.arguments), (["PEX", "REDUCE"], []))
                    self.assertEqual((short.source_text, kept.source_text), ("PEX REDUCE", word + tail))
            tree, _ = self.trees("PEX REDUCE " + word + "2 NO")
            node, = tree.statements
            self.assertEqual((node.keywords, node.arguments), (["PEX", "REDUCE"], [word + "2", "NO"]))

    def test_invalid_fields(self):
        for body, site in (
            (MINCAP, ""), (MINCAP + " COMBINE", ""), (MINCAP + "\nREMOVE", ""),
            (MINCAP + " 42", "42"), (MINCAP + ' "COMBINE" 1', '"COMBINE"'),
            (MINCAP + " COMBINE NO", "NO"), (MINCAP + " REMOVE REMOVE 1", "REMOVE"),
            (MINCAP + ' REMOVE "NO"', '"NO"'), (MINCAP + ' COMBINE ".75"', '".75"'),
            (MINCAP + " REMOVE NO 2", "2"), (MINCAP + " REMOVE 3\nNO", "NO"),
            (MINCAP + " COMBINE 3 REMOVE NO", "REMOVE"), (MINCAP + " COMBINE (NO)", "("),
            (RONLY + " YES", "YES"), (RONLY + ' "AGGRESSIVE"', '"AGGRESSIVE"'),
            (RONLY + " AGGRESSIVE\nSPARSIFY", "SPARSIFY"), (RONLY + " SPARSIFY SPARSIFY", "SPARSIFY"),
            (RONLY + " AGGRESSIVE 2", "2"),
        ):
            with self.subTest(body=body):
                self.check(body, SYNTAX, site)

    def test_recovery(self):
        for bad in (MINCAP, MINCAP + "\nREMOVE", MINCAP + " COMBINE NO", MINCAP + " REMOVE 7\n+",
                    RONLY + " SPARSIFY\nAGGRESSIVE", RONLY + " [ junk = 1 ]"):
            for following in ("NO = COPY Foil", "Sparsify { COPY Foil }", "Foil AND Clip", "LAYER Keep 7", RONLY):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, following=following, gap=gap):
                        self.assert_recovery(bad, gap, following)
        bad = MINCAP + " COMBINE Cost::"
        self.check(bad + "\nKeep = COPY Foil", SYNTAX, "::")
        self.assert_recovery(bad, "\n", "Keep = COPY Foil")

    def assert_recovery(self, bad, gap, following):
        src = bad + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad + gap), len(src))))
