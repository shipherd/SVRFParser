"""Space group fields, semantic domains and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_HEAD = "DFM SPEC FILL SPACEGROUP"
_GROUP = _HEAD + ' "Rail.Gaps" '
_INPUTS = "LAYER Rail 1\nLAYER Pad 2\nVARIABLE Gap 3\n"
_SYNTAX = "validation.parse_error"


class DfmSpecSpacegroupTests(CrossParserChecks):
    def test_ordered_rules_and_spans(self):
        rows = ["space .25 Rail", "SPACEX INTERIOR (Gap + 2) Pad", 'SpaceY 3 "Rail"',
                "SPACE BEVEL (Gap * 2) 4 (Rail OR Pad)", "SPACE EDGE INTERIOR 2 Rail"]
        declaration = 'dfm SPEC\nFill Spacegroup "Paths/MiX 7"\n' + "\n".join(rows)
        src = _INPUTS + declaration
        tree, _ = self.trees(src)
        self.check(src)
        spec = tree.statements[-1]
        self.assertIsInstance(spec, ast.Directive)
        self.assertEqual((spec.keywords, spec.source_text), (_HEAD.split(), declaration))
        name, *rules = spec.arguments
        self.assertIsInstance(name, ast.StringLiteral)
        self.assertEqual((name.value, name.source_text), ("Paths/MiX 7", '"Paths/MiX 7"'))
        self.assertTrue(all(isinstance(f, ast.GeometryOption) for f in rules))
        self.assertEqual([f.source_text for f in rules], rows)
        self.assertEqual([f.kind for f in rules], ["SPACE", "SPACEX", "SPACEY", "SPACE", "SPACE"])
        distance, layer = rules[0].arguments
        self.assertIsInstance(distance, ast.NumberLiteral)
        self.assertEqual((distance.value, distance.source_text), (.25, ".25"))
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), ("RAIL", "Rail"))
        flag, expression, pad = rules[1].arguments
        self.assertEqual((flag.kind, flag.arguments, pad.name), ("INTERIOR", [], "PAD"))
        self.assertEqual((expression.op, expression.left.name, expression.source_text), ("+", "GAP", "(Gap + 2)"))
        self.assertIsInstance(rules[2].arguments[-1], ast.StringLiteral)
        bevel, distance, combined = rules[3].arguments
        self.assertEqual((bevel.kind, bevel.source_text), ("BEVEL", "BEVEL (Gap * 2)"))
        self.assertEqual((bevel.arguments[0].op, distance.value, combined.op), ("*", 4, "OR"))
        self.assertEqual([f.kind for f in rules[4].arguments[:2]], ["EDGE", "INTERIOR"])

    def test_asymmetric_edges_and_extensions(self):
        rows = ["SPACE EDGE INSIDE BY Gap OUTSIDE BY 2 Rail",
                "SPACEXY EDGE DEANGLED Keep45 INTERIOR INSIDE BY 0 0 OUTSIDE BY 1 (Gap / 2) Pad",
                "SPACEXY DEANGLED NONE INTERIOR EXTEND BY .75 3 Gap Rail",
                "SPACEXY EDGE DEANGLED ALL 1 2 Pad"]
        src = _INPUTS + _GROUP + "\n".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        _, simple, pair, corners, symmetric = tree.statements[-1].arguments
        self.assertEqual([f.source_text for f in simple.arguments], ["EDGE", "INSIDE BY Gap", "OUTSIDE BY 2", "Rail"])
        edge, mode, interior, inside, outside, layer = pair.arguments
        self.assertEqual([f.kind for f in (edge, mode, interior, inside, outside)],
                         ["EDGE", "DEANGLED", "INTERIOR", "INSIDE BY", "OUTSIDE BY"])
        choice, = mode.arguments
        self.assertEqual((choice.kind, choice.source_text, choice.arguments), ("KEEP45", "Keep45", []))
        self.assertEqual([n.value for n in inside.arguments], [0, 0])
        self.assertEqual([n.source_text for n in outside.arguments], ["1", "(Gap / 2)"])
        self.assertEqual((outside.source_text, layer.name), ("OUTSIDE BY 1 (Gap / 2)", "PAD"))
        mode, _, extend, x, y, layer = corners.arguments
        self.assertEqual((mode.arguments[0].kind, extend.kind, extend.source_text), ("NONE", "EXTEND BY", "EXTEND BY .75"))
        self.assertEqual((extend.arguments[0].value, x.value, y.name, layer.name), (.75, 3, "GAP", "RAIL"))
        self.assertEqual(symmetric.arguments[1].arguments[0].kind, "ALL")

    def test_wrapped_and_qualified_operands(self):
        words = ['dfm', 'spec', 'fill', 'spacegroup', '"MiX"', 'SPACEXY', 'EDGE', 'DEANGLED', 'NONE',
                 'INTERIOR', 'INSIDE', 'BY', '0', '0', 'OUTSIDE', 'BY', '1', '2', 'Rail',
                 'SPACE', 'Edge::Limit', 'Space::"Field X"']
        for joiner in (" ", " // split\r\n  "):
            with self.subTest(joiner=joiner):
                src = joiner.join(words)
                tree, _ = self.trees(src)
                spec, = tree.statements
                self.assertEqual((spec.start_offset, spec.end_offset), (0, len(src)))
                name, pair, basic = spec.arguments
                self.assertEqual((name.value, pair.source_text), ("MiX", joiner.join(words[5:19])))
                self.assertEqual(pair.arguments[3].source_text, joiner.join(words[10:14]))
                value, layer = basic.arguments
                self.assertEqual((value.name, layer.name), ("EDGE::LIMIT", "SPACE::Field X"))
                self.assertEqual([value.source_text, layer.source_text], words[-2:])
        src = _GROUP + 'SPACE Gain::"Low Range"\n* 2 Rail SPACE (Gain::"High Range" / 3) Pad'
        tree, _ = self.trees(src)
        _, lower, upper = tree.statements[0].arguments
        self.assertEqual(lower.arguments[0].left.name, "GAIN::Low Range")
        self.assertEqual(upper.arguments[0].left.name, "GAIN::High Range")

    def test_value_domains(self):
        for rule, code, site in (
            ("SPACE 0 Rail", "distance", "0"), ("SPACEX (Gap - 4) Pad", "distance", "(Gap - 4)"),
            ("SPACEY -2 Pad", "distance", "-2"), ("SPACE EDGE INSIDE BY 1 OUTSIDE BY 0 Pad", "distance", "0"),
            ("SPACEXY EDGE INSIDE BY 2 0 OUTSIDE BY 3 (-1) Rail", "distance", "(-1)"),
            ("SPACEXY EXTEND BY (1 - Gap) 2 3 Pad", "distance", "(1 - Gap)"),
            ("SPACE BEVEL 0 2 Rail", "bevel", "0"), ("SPACE BEVEL (Gap / 2) 1 Pad", "bevel", "(Gap / 2)"),
            ("SPACE 4 (EXT Rail < 2)", "layer", "(EXT Rail < 2)"),
            ("SPACE INTERIOR 2 (ANGLE Rail == 90)", "interior", "INTERIOR"),
        ):
            with self.subTest(rule=rule):
                self.check(_INPUTS + _GROUP + rule, "semantic.dfm_spacegroup." + code, site)
        self.check(_INPUTS + _GROUP + "SPACE EDGE INTERIOR 2 (ANGLE Rail == 90)")
        self.check(_INPUTS + "Sides = INSIDE EDGE Rail Pad\n" + _GROUP + "SPACEY INTERIOR 2 Sides",
                   "semantic.dfm_spacegroup.interior", "INTERIOR")
        self.check(_INPUTS + _GROUP + "SPACE (Gap / 0) Rail", "semantic.numeric.domain", "(Gap / 0)")

    def test_reference_roles(self):
        for strict, severity in ((True, "error"), (False, "warning")):
            for rule, code, site in (
                ("SPACE Missing Rail", "scalar_undefined", "Missing"),
                ("SPACE BEVEL CountX 3 Pad", "scalar_undefined", "CountX"),
                ("SPACEXY EDGE INSIDE BY 0 0 OUTSIDE BY Gap D2 Rail", "scalar_undefined", "D2"),
                ("SPACEXY EXTEND BY Unseen 1 2 Pad", "scalar_undefined", "Unseen"),
                ("SPACE Gap MetalZ", "undefined", "MetalZ"), ('SPACE Gap "Metal Z"', "undefined", '"Metal Z"'),
            ):
                with self.subTest(rule=rule, strict=strict):
                    self.check(_INPUTS + _GROUP + rule, "semantic.reference." + code, site, strict, severity)

    def test_invalid_fields(self):
        for tail, site in (("", ""), ("Bare SPACE 1 Pad", "Bare"), ('"" SPACE 1 Pad', '""'), ('"Named"', "")):
            self.check(_HEAD + " " + tail, _SYNTAX, site)
        ranges = _GROUP + "SPACEX [1 2] [3] Rail"
        first = ranges.index("[")
        self.check_diagnostics(ranges, [(_SYNTAX, "error", first, first+1)])
        for rule, site in (
            ("SPACE", ""), ("SPACE 1", ""), ("SPACE 1 Rail extra", "extra"), ('SPACE 1 ""', '""'),
            ("SPACE WRAP 3 4 Rail", "WRAP"), ('SPACE "attribute" Rail', '"attribute"'),
            ("SPACE (BEVEL) Rail", "("), ('SPACE ("attr") Pad', "("), ('SPACEX 1 ("")', "("),
            ("SPACE [ inner = 4 ] Pad", "["),
            ("SPACE 1 Rail SPACEGROUP Nested", "SPACEGROUP"), ("SPACE 1 Rail\nSTEP 4", "STEP"),
            ("SPACEX EDGE 2 Rail", "EDGE"), ("SPACEY BEVEL 2 1 Pad", "BEVEL"),
            ("SPACE INTERIOR BEVEL 3 1 Rail", "BEVEL"), ("SPACE EDGE OUTSIDE BY 2 Rail", "OUTSIDE"),
            ("SPACE EDGE INSIDE 1 OUTSIDE BY 2 Pad", "1"), ("SPACE EDGE INSIDE BY 2 Pad", "Pad"),
            ("SPACE EDGE INSIDE BY 1 OUTSIDE 2 Pad", "2"), ("SPACEXY 1 Pad", ""),
            ("SPACEXY INSIDE BY 1 2 OUTSIDE BY 2 1 Rail", "INSIDE"),
            ("SPACEXY EDGE INSIDE BY 1 OUTSIDE BY 2 1 Rail", "OUTSIDE"),
            ("SPACEXY DEANGLED other 1 2 Rail", "other"), ("SPACEXY DEANGLED ALL DEANGLED NONE 1 2 Rail", "DEANGLED"),
            ("SPACEXY INTERIOR DEANGLED NONE 1 2 Rail", "DEANGLED"), ("SPACEXY EXTEND 1 2 3 Rail", "1"),
            ("SPACE 1 Rail\nSPACEX 2\nSPACEY 2 Pad", "SPACEY"),
        ):
            with self.subTest(rule=rule):
                self.check(_GROUP + rule, _SYNTAX, site)

    def test_following_statement_and_prefixes(self):
        group = _GROUP + "SPACE 1 Rail"
        for following in ("SPACE = COPY Pad", "SPACEXY { COPY Pad }", "SPACE::Dest = COPY Rail",
                          "SPACEY AND Rail", "Pad INSIDE Rail", "LAYER After 4", "DFM FILL Plan",
                          "DFM SPEC FILL ShapePlan STRIPE 1", _HEAD + ' "Next" SPACEX 2 Pad'):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    tree, _ = self.trees(group + gap + following)
                    spec, kept = tree.statements
                    self.assertEqual((spec.source_text, kept.source_text), (group, following))
        for name in ("SpacegroupX", '"SPACEGROUP"'):
            tree, _ = self.trees("DFM SPEC FILL " + name + " STRIPE 1")
            spec, = tree.statements
            self.assertIsInstance(spec, ast.DfmSpec)
            self.assertEqual((spec.kind, spec.variant), ("FILL", ""))

    def test_recovery(self):
        for body in ("SPACE 1", "SPACE 3\n+", "SPACEXY EDGE INSIDE BY 1 2\nOUTSIDE BY 3 4",
                     "SPACE [ inner = 3 ] Rail", "SPACE 2 Rail\nSPACEX INTERIOR\nSPACEY 1 Pad"):
            for following in ("LAYER Keep 4", "SPACE = COPY Rail", "EDGE { COPY Pad }", "Pad AND Rail",
                              "DFM SPEC FILL Plan STRIPE 1"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        self.assert_recovery(_GROUP + body, gap, following)
        for body in ("SPACE 1 Lib::", "SPACEXY Scope:"):
            self.assert_recovery(_GROUP + body, "\n", "Keep = COPY Rail")

    def assert_recovery(self, bad, gap, following):
        src = bad + gap + following
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad + gap), len(src))))
