"""Coupled-capacitance options, scalar roles and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX REDUCE CC"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.pex.duplicate_reduce_cc"
SYNTAX = "validation.parse_error"


class PexReduceCCTests(CrossParserChecks):
    def test_options_and_spans(self):
        absolute = ("AbSolute", "1.25e-2")
        ratio = ("raTio", ".375")
        scale = ("scAle", "2.5")
        for options in ((("nO",),), (absolute,), (ratio,), (absolute, scale), (ratio, scale),
                        (absolute, ratio), (absolute, ("aNd",), ratio), (absolute, ("Or",), ratio, scale)):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(options=options, gap=gap):
                    body = gap.join(["pex", "Reduce", "cC", *(w for group in options for w in group)])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    for option, group in zip(node.arguments, options, strict=True):
                        key = group[0]
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.source_text), (key.upper(), gap.join(group)))
                        start = src.index(key)
                        self.assertEqual((option.start_offset, option.end_offset), (start, start + len(gap.join(group))))
                        if len(group) == 1:
                            self.assertEqual(option.arguments, [])
                        else:
                            child, = option.arguments
                            self.assertIsInstance(child, ast.NumberLiteral)
                            self.assertEqual((child.value, child.source_text), (float(group[1]), group[1]))
                            self.assertEqual((child.start_offset, child.end_offset),
                                             (start + len(key + gap), option.end_offset))

    def test_references_and_domains(self):
        prefix = "VARIABLE Ratio::limit .75\nVARIABLE Bias .5\n"
        src = prefix + HEAD + " ABSOLUTE Ratio::limit\n+ 1 OR RATIO Bias SCALE (Bias * 3)"
        tree, _ = self.trees(src)
        self.check(src)
        absolute, join, ratio, scale = tree.statements[-1].arguments
        self.assertEqual((absolute.arguments[0].left.name, absolute.arguments[0].left.source_text),
                         ("RATIO::LIMIT", "Ratio::limit"))
        self.assertEqual((join.kind, ratio.arguments[0].name, scale.arguments[0].op), ("OR", "BIAS", "*"))
        self.trees(HEAD + ' ABSOLUTE Ratio::"Base Cost" RATIO (Gain::"Fast A" / 2)')
        for value in ("0", "1", "+.25"):
            self.check(HEAD + " RATIO " + value)
        for fields, site in (("ABSOLUTE 0", "0"), ("ABSOLUTE -.25", "-.25"),
                             ("ABSOLUTE (Bias - .5)", "(Bias - .5)"), ("RATIO -1e-4", "-1e-4"),
                             ("RATIO 1.01", "1.01"), ("ABSOLUTE 3 RATIO Ratio::limit * 2", "Ratio::limit * 2")):
            with self.subTest(fields=fields):
                src = prefix + HEAD + " " + fields
                self.trees(src)
                self.check(src, INVALID, site)
                self.check(src, INVALID, site, strict=False)
        self.check(HEAD + " RATIO .25 SCALE (7 / 0)", "semantic.numeric.domain", "(7 / 0)")
        self.check(HEAD + " ABSOLUTE limitA", "semantic.reference.scalar_undefined", "limitA")
        self.check(HEAD + " RATIO .25 SCALE gain\nVARIABLE GAIN 2", "semantic.variable.before_definition", "gain")

    def test_once_per_configuration(self):
        first = HEAD + " ABSOLUTE 3"
        second = HEAD.lower() + " ratio .625"
        for gap in (" ", "\n"):
            src = first + gap + second
            self.trees(src)
            self.check(src, DUPLICATE, second)
            self.check(src, DUPLICATE, second, strict=False)
        branches = "#IFDEF useA\n" + first + "\n#ELSE\n" + second + "\n#ENDIF"
        self.trees(branches)
        self.check(branches)
        self.check(branches + "\n" + HEAD + " NO", DUPLICATE, HEAD + " NO")
        self.check("#IFDEF useA\n" + first + "\n#ENDIF\n" + second, DUPLICATE, second,
                   strict=False, severity="warning")
        self.check(first + "\nPEX REDUCE MINRES SHORT 0\nPEX REDUCE MINMUTUAL .5")

    def test_malformed_fields(self):
        for tail, site in (
            ("", ""), (" 4", "4"), (' "NO"', '"NO"'), (" NO NO", "NO"), (" NO SCALE 2", "SCALE"),
            (" NO RATIO .25", "RATIO"), (" SCALE 2", "SCALE"), (" ABSOLUTE", ""), (" RATIO", ""),
            (' RATIO ".2"', '".2"'), (" ABSOLUTE (NO)", "("), (" ABSOLUTE RATIO .25", "RATIO"),
            (" ABSOLUTE 2 ABSOLUTE 4", "ABSOLUTE"), (" ABSOLUTE 2 AND", ""),
            (" ABSOLUTE 2 OR SCALE 4", "SCALE"), (" ABSOLUTE 2 AND OR RATIO .25", "OR"),
            (" ABSOLUTE 2 OR RATIO", ""), (" ABSOLUTE 2 RATIO .25\nRATIO .5", "RATIO"),
            (" RATIO .25 OR ABSOLUTE 2", "OR"), (" RATIO .25 ABSOLUTE 2", "ABSOLUTE"),
            (" ABSOLUTE 2 SCALE .5 RATIO .25", "RATIO"), (" RATIO .25 SCALE", ""),
            (" RATIO .25 SCALE 2 SCALE 1", "SCALE"), (" RATIO .25\n.5", ".5"),
            (" ABSOLUTE 2 RATIO_extra .4", "RATIO_extra"), (" NO [ x = 2 ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, SYNTAX, site)

    def test_adjacent_statements(self):
        for tail in (" NO", " ABSOLUTE 2", " RATIO .25", " ABSOLUTE 3 OR RATIO .25 SCALE 2"):
            body = HEAD + tail
            for following in ("Ratio = COPY Foil", "Scale::b = COPY Foil", "OR { COPY Foil }",
                              "RATIO AND Foil", "SCALE AND Clip", "Foil OR Clip", "AND Foil Clip",
                              "LAYER Other 3", 'LAYOUT PATH "Maps/Case.Gds"', "PEX REDUCE MINRES SHORT 0"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))
                        self.assertEqual((node.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_false_prefix(self):
        for following in ("CC = COPY Foil", "CC::Alt = COPY Foil", "CC { COPY Foil }"):
            with self.subTest(following=following):
                tree, _ = self.trees("PEX REDUCE " + following)
                short, kept = tree.statements
                self.assertEqual((short.keywords, short.arguments), (["PEX", "REDUCE"], []))
                self.assertEqual((short.source_text, kept.source_text), ("PEX REDUCE", following))
        tree, _ = self.trees("PEX REDUCE CC2 NO")
        node, = tree.statements
        self.assertEqual((node.keywords, node.arguments), (["PEX", "REDUCE"], ["CC2", "NO"]))

    def test_recovery(self):
        for tail in ("", " ABSOLUTE", " ABSOLUTE 2 AND", " RATIO .25 SCALE", " NO SCALE 3",
                     " RATIO 1\n+", " NO [ a = 2 ]"):
            for following in ("SCALE = COPY Foil", "RATIO { COPY Foil }", "Foil AND Clip", "LAYER Keep 17"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        self.assert_recovery(HEAD + tail, gap, following)
        bad = HEAD + " RATIO Group::"
        self.check(bad + "\nKeep = COPY Foil", SYNTAX, "::")
        self.assert_recovery(bad, "\n", "Keep = COPY Foil")

    def assert_recovery(self, body, gap, following):
        src = body + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(body + gap), len(src))))
