"""DFM extension declarations, spacing groups and field boundaries."""

import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


_HEAD = "DFM SPEC EXTEND"
_LAYERS = "LAYER WindowX 1\nLAYER Stripe 2\nLAYER FenceX 3\nLAYER Shield 4\nLAYER Other 5\n"
_BASE = _HEAD + " PlanX VERTICAL"
_SINGLE = (_BASE + " EXTEND_REGION WindowX EXTENDABLE Stripe REFERENCE Shield"
           " SPACE_C2C 2 SPACE 1 EXTEND BY 3")
_GAP = _BASE + " GAP ONLY EXTENDABLE Stripe"


def _color(color, layer, ref, n):
    return (f"COLOR_{color} EXTENDABLE {layer} REFERENCE {ref}\n"
            f"SC_SPACE_C2C {n} SC_SPACE {n+1} EXTEND BY {n+2}\n"
            f"DC_SPACE_C2C {n+3} DC_SPACE {n+4} EXTEND BY {n+5}")


_A = _color("A", "Stripe", "Shield", 1)
_B = _color("B", "FenceX", "Other", 7)
_TWO = _BASE + " EXTEND_REGION WindowX\n" + _A + "\n" + _B


class DfmSpecExtendTests(CrossParserChecks):
    def test_declaration_and_forward_lookup(self):
        for spelling, use, cls in (("Lib::Sub:PlanX", "lib::sub:planx", ast.TraceName),
                                   ('"Local Plan"', '"local plan"', ast.StringLiteral)):
            with self.subTest(spelling=spelling):
                src = f"Result = DFM EXTEND {use}\n{_HEAD} {spelling}"
                tree, _ = self.trees(src)
                spec = tree.statements[1]
                self.assertIsInstance(spec, ast.Directive)
                self.assertEqual(spec.keywords, _HEAD.split())
                name, = spec.arguments
                self.assertIsInstance(name, cls)
                self.assertEqual(name.source_text, spelling)
                self.assertEqual(name.name if cls is ast.TraceName else name.value, spelling.strip('"'))
                self.check(src)
        self.check(_HEAD, "semantic.directive.missing_argument", _HEAD)

    def test_single_layer_expressions_and_sites(self):
        src = ('DFM SPEC\nEXTEND "Plan Z" horizontal\nBLOCKER FenceX EXTEND_REGION WindowX\n'
               'EXTENDABLE\nStripe REFERENCE Shield SPACE_C2C (PitchX + 1)\n'
               'SPACE 4 EXTEND\nBY (PitchX / 2) MAXLENGTH (PitchX * 3)')
        tree, _ = self.trees(src + "\nBLOCKER = Stripe")
        spec, following = tree.statements
        self.assertEqual((spec.source_text, following.name), (src, "BLOCKER"))
        name, *options = spec.arguments
        self.assertIsInstance(name, ast.StringLiteral)
        self.assertEqual(name.value, "Plan Z")
        self.assertTrue(all(isinstance(f, ast.GeometryOption) for f in options))
        self.assertEqual([f.kind for f in options], ["HORIZONTAL", "BLOCKER", "EXTEND_REGION",
                         "EXTENDABLE", "REFERENCE", "SPACE_C2C", "SPACE", "MAXLENGTH"])
        self.assertEqual(options[0].arguments, [])
        self.assertEqual([(type(f.arguments[0]), f.arguments[0].name) for f in options[1:5]],
                         [(ast.LayerRef, n) for n in ("FENCEX", "WINDOWX", "STRIPE", "SHIELD")])
        corner, spacing, maximum = options[-3:]
        self.assertEqual(spacing.source_text, "SPACE 4 EXTEND\nBY (PitchX / 2)")
        width, extend = spacing.arguments
        self.assertIsInstance(width, ast.NumberLiteral)
        self.assertEqual(width.value, 4)
        self.assertEqual((extend.kind, extend.source_text), ("EXTEND BY", "EXTEND\nBY (PitchX / 2)"))
        for field, op in zip((corner, extend, maximum), ("+", "/", "*"), strict=True):
            value, = field.arguments
            self.assertIsInstance(value, ast.BinaryOp)
            self.assertEqual((value.op, value.left.name), (op, "PITCHX"))
        self.check(_LAYERS + "VARIABLE PitchX 7\n" + src + '\nOutX = DFM EXTEND "plan z"')

    def test_color_local_spacing_and_shared_tail(self):
        src = _TWO + "\nBLOCKER FenceX MAXLENGTH 20"
        tree, _ = self.trees(src)
        spec, = tree.statements
        name, direction, region, a, b, blocker, maximum = spec.arguments
        self.assertEqual((name.name, direction.kind, region.kind), ("PlanX", "VERTICAL", "EXTEND_REGION"))
        self.assertEqual((blocker.kind, maximum.kind), ("BLOCKER", "MAXLENGTH"))
        for group, label, body, start in ((a, "COLOR_A", _A, 1), (b, "COLOR_B", _B, 7)):
            self.assertEqual((group.kind, group.source_text), (label, body))
            self.assertEqual([f.kind for f in group.arguments], ["EXTENDABLE", "REFERENCE",
                             "SC_SPACE_C2C", "SC_SPACE", "DC_SPACE_C2C", "DC_SPACE"])
            for i in (3, 5):
                width, extend = group.arguments[i].arguments
                self.assertEqual(extend.kind, "EXTEND BY")
                self.assertEqual(extend.arguments[0].value, width.value + 1)
            self.assertEqual([n.value for n in group.walk() if isinstance(n, ast.NumberLiteral)],
                             list(range(start, start + 6)))
        self.check(_LAYERS + src + "\nOutX = DFM EXTEND PlanX COLOR_B")
        self.check(_LAYERS + src.replace("Other", "sHiElD"), "semantic.dfm_extend.reference", "sHiElD")

    def test_gap_and_boundaries(self):
        for body, kinds in (("GAP\nONLY EXTENDABLE Stripe", ["GAP ONLY", "EXTENDABLE"]),
                            ("GAP EXTENDABLE Stripe EXTEND_REGION WindowX BLOCKER FenceX",
                             ["GAP", "EXTENDABLE", "EXTEND_REGION", "BLOCKER"]),
                            ("GAP BLOCKER FenceX EXTEND_REGION WindowX EXTENDABLE Stripe",
                             ["GAP", "BLOCKER", "EXTEND_REGION", "EXTENDABLE"])):
            with self.subTest(body=body):
                src = _BASE + "\n" + body
                tree, _ = self.trees(src + "\nBLOCKER = Stripe\nEXTEND_REGION { COPY Stripe }")
                spec, assignment, rule = tree.statements
                self.assertEqual(spec.source_text, src)
                self.assertEqual([f.kind for f in spec.arguments[2:]], kinds)
                self.assertEqual(assignment.name, "BLOCKER")
                self.assertIsInstance(rule, ast.RuleCheckBlock)
                self.check(_LAYERS + src)
        tree, _ = self.trees(_GAP + "\nBLOCKER AND Stripe")
        self.assertEqual(tree.statements[1].op, "AND")

    def test_validation_sites(self):
        for value in ("0", "(2 - 4)"):
            self.check(_LAYERS + _SINGLE + " MAXLENGTH " + value, "semantic.dfm_extend.maxlength", value)
        for strict, severity in ((False, "warning"), (True, "error")):
            self.check(_GAP, "semantic.reference.undefined", "Stripe", strict, severity)
            self.check(_LAYERS + _SINGLE + " MAXLENGTH UnknownPitch",
                       "semantic.reference.scalar_undefined", "UnknownPitch", strict, severity)

    def test_wrapped_fields_and_following_commands(self):
        wrapped = "\n".join(_TWO.split())
        tree, _ = self.trees(wrapped)
        self.assertTrue(tree.structurally_equal(parse(_TWO, strict=True)))
        for following, cls in (("DFM EXTEND PlanX", ast.DRCOp), ("LAYER Blocker 2", ast.LayerDef),
                               ("BLOCKER AND Stripe", ast.BinaryOp)):
            src = _BASE + " GAP ONLY EXTENDABLE\n" + following
            tree, errors = parse_with_diagnostics(src)
            self.assertEqual([e.code for e in errors], ["parser.parse_error"])
            error, kept = tree.statements
            self.assertIsInstance(error, ast.ErrorNode)
            self.assertIsInstance(kept, cls)
            self.assertEqual(kept.source_text, following)
            if os.getenv("SVRF_NATIVE_EXE"):
                self.native(src, "--strict", "--ast", rc=1)

    def test_invalid_fields_preserve_next_assignment(self):
        cases = [
            _HEAD + ' ""', _BASE, _BASE + " HORIZONTAL", _BASE + " GAP ONLY",
            _BASE + " GAP EXTENDABLE Stripe", _GAP + " MAXLENGTH 2", _GAP + " ONLY",
            _GAP + "\nBLOCKER FenceX\nBLOCKER Shield", _GAP + " EXTEND_REGION",
            _GAP.replace("Stripe", '""'), _BASE + "\nGAP ONLY\nEXTENDABLE\nBLOCKER FenceX",
            _SINGLE.replace("SPACE 1", 'SPACE "bad"'), _SINGLE + " MAXLENGTH",
            _SINGLE + " MAXLENGTH 1 MAXLENGTH 2", _SINGLE + " Extra", _SINGLE + "\nEXTEND BY 2",
            _TWO.replace("COLOR_B", "COLOR_A"), _TWO.replace("COLOR_A", "COLOR_B"),
            _TWO.replace(_B, ""), _TWO.replace("SC_SPACE_C2C", "SPACE_C2C", 1),
            _TWO.replace("DC_SPACE 5 EXTEND BY 6", ""), _TWO.replace("REFERENCE Shield", ""),
            "\n".join(_TWO.replace("SC_SPACE 2", "SC_SPACE").split()),
        ]
        for field in ("EXTEND_REGION WindowX", "Stripe", "REFERENCE Shield", "SPACE_C2C 2",
                      "SPACE 1", "EXTEND BY", "BY", "3"):
            cases.append(_SINGLE.replace(field, ""))
        for i, body in enumerate(cases):
            with self.subTest(case=i):
                src = body + "\nKeep = Stripe"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                error, following = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
