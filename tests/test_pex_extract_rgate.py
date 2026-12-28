"""Gate resistance operands, scoped validation and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_extract_rgate
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX EXTRACT RGATE"
LAYERS = 'LAYER Tx 31\nLAYER "Outer Gate" 32\n'
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
CONFLICT = "semantic.pex.rgate_device_seed"


class PexExtractRgateTests(CrossParserChecks):
    def test_selectors_and_modes(self):
        gap = " // split\r\n  "
        names = ['All::"Left Side"', "Delta:7", '"Outer Gate"', '"ALL"']
        body = gap.join(["pex", "Extract", "rGATE", *names, "sInGle", "Double", "DeLta", "posItive"])
        tree, _ = self.trees("  " + body + " // done")
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual((node.start_offset, node.end_offset), (2, len(body)+2))
        first, second, third, fourth, single, double, delta = node.arguments
        self.assertEqual([a.source_text for a in node.arguments[:4]], names)
        self.assertEqual((first.name, second.name), ("ALL::Left Side", "DELTA:7"))
        self.assertEqual((third.value, fourth.value), ("Outer Gate", "ALL"))
        self.assertEqual([(a.kind, a.arguments) for a in (single, double)], [("SINGLE", []), ("DOUBLE", [])])
        self.assertEqual((delta.kind, delta.source_text), ("DELTA", "DeLta" + gap + "posItive"))
        sign, = delta.arguments
        self.assertEqual((sign.kind, sign.source_text, sign.arguments), ("POSITIVE", "posItive", []))
        self.assertEqual(list(pex_extract_rgate.fields(node)), [("layer", a) for a in node.arguments[:4]])

    def test_all_and_vgdelta(self):
        for mode in ("", "no", "Positive", "negAtive"):
            tail = "vGdelta" + (" " + mode if mode else "")
            src = HEAD + " aLL DELTA negative Single 0.45 double 0.15 " + tail
            self.check(src)
            tree, _ = self.trees(src)
            node, = tree.statements
            all_gates, delta, single, double, vgdelta = node.arguments
            self.assertEqual((all_gates.kind, all_gates.source_text, all_gates.arguments), ("ALL", "aLL", []))
            self.assertEqual(delta.arguments[0].kind, "NEGATIVE")
            self.assertEqual((vgdelta.kind, vgdelta.source_text), ("VGDELTA", tail))
            self.assertEqual([(m.kind, m.source_text) for m in vgdelta.arguments],
                             [(mode.upper(), mode)] if mode else [])
            self.assertEqual(list(pex_extract_rgate.fields(node)),
                             [("scalar", single.arguments[0]), ("scalar", double.arguments[0])])
        for suffix in ("ALL", "ALL VGDELTA", "Tx", 'Tx "Outer Gate" SINGLE', "Tx VGDELTA NO",
                       "Tx DOUBLE DELTA SINGLE", "Tx DELTA DOUBLE VGDELTA POSITIVE",
                       "Tx NEGATIVE SINGLE", "ALL POSITIVE DOUBLE .35 -4"):
            self.trees(HEAD + " " + suffix)
            self.check(LAYERS + HEAD + " " + suffix)

    def test_scale_is_not_subtraction(self):
        for key in ("Single", "DOUBLE"):
            for gap in (" ", "\n", " // next\r\n  "):
                for first in (True, False):
                    factor = key + " .25"
                    delta = "Delta nEGATIVE"
                    a, b = (delta, factor) if first else (factor, delta)
                    src = HEAD + " Tx " + a + gap + b + gap + "-6e-1"
                    tree, _ = self.trees(src)
                    self.check(LAYERS + src)
                    node, = tree.statements
                    layer, left, right = node.arguments
                    self.assertEqual((left.source_text, right.source_text), (a, b + gap + "-6e-1"))
                    self.assertEqual((left.kind, right.kind), (a.split()[0].upper(), b.split()[0].upper()))
                    coefficient = (right if first else left).arguments[0]
                    mode = (left if first else right).arguments[0]
                    scale = right.arguments[1]
                    self.assertEqual(mode.kind, "NEGATIVE")
                    self.assertEqual((coefficient.value, coefficient.source_text), (.25, ".25"))
                    self.assertEqual((scale.value, scale.source_text, scale.end_offset), (-.6, "-6e-1", len(src)))
                    self.assertEqual(list(pex_extract_rgate.fields(node)),
                                     [("layer", layer), ("scalar", coefficient), ("scalar", scale)])
        tree, _ = self.trees(HEAD + " ALL DELTA SINGLE (9 - 3) DOUBLE 8-3")
        for opt in tree.statements[0].arguments[-2:]:
            value, = opt.arguments
            self.assertIsInstance(value, ast.BinaryOp)
            self.assertEqual(value.op, "-")
        src = HEAD + " ALL DELTA DOUBLE 3 - 1 + 2 * 4 -7"
        tree, _ = self.trees(src)
        self.check(src)
        factor, scale = tree.statements[0].arguments[-1].arguments
        self.assertEqual((factor.source_text, factor.op, factor.left.op, factor.right.op),
                         ("3 - 1 + 2 * 4", "+", "-", "*"))
        self.assertEqual((scale.source_text, scale.value), ("-7", -7))

    def test_layers_and_scalars(self):
        prefix = LAYERS + "VARIABLE Gain::Low 3\nVARIABLE shiftR -2\n"
        src = prefix + HEAD + ' Tx "Outer Gate" DELTA SINGLE Gain::low / 6 DOUBLE (Gain::Low + 2) shiftR'
        tree, _ = self.trees(src)
        self.check(src)
        single, double = tree.statements[-1].arguments[-2:]
        self.assertEqual(single.arguments[0].left.name, "GAIN::LOW")
        self.assertEqual(double.arguments[0].source_text, "(Gain::Low + 2)")
        self.assertEqual((double.arguments[1].name, double.arguments[1].source_text), ("SHIFTR", "shiftR"))
        self.trees(HEAD + ' Tx SINGLE Delta::"Low Gain" DOUBLE (Coef::"Full Scale" / 3)')
        self.check(prefix + HEAD + ' ""', INVALID, '""')
        self.check(prefix + HEAD + ' "Missing"', "semantic.reference.undefined", '"Missing"')
        self.check(prefix + HEAD + " Unknown", "semantic.reference.undefined", "Unknown",
                   strict=False, severity="warning")
        self.check(prefix + 'Side = INSIDE EDGE Tx "Outer Gate"\n' + HEAD + " Side", "semantic.pex.polygon", "Side")
        self.check(prefix + "Active = COPY Tx\n" + HEAD + " Active SINGLE 0.3")
        self.check(prefix + HEAD + " Tx SINGLE rate", "semantic.reference.scalar_undefined", "rate")
        self.check(prefix + HEAD + " Tx SINGLE later\nVARIABLE LATER 8", "semantic.variable.before_definition", "later")
        self.check(prefix + HEAD + " Tx DOUBLE 2 / 0", "semantic.numeric.domain", "2 / 0")
        for value in ("0", "+2", "Gain::Low", "(shiftR + 3)"):
            self.check(prefix + HEAD + " Tx DELTA SINGLE .6 " + value, INVALID, value)
        for tail, site in (("SINGLE .1 VGDELTA", ".1"), ("DOUBLE .2 VGDELTA NO", ".2"),
                           ("DELTA DOUBLE .4 -2 VGDELTA POSITIVE", "-2")):
            self.check(prefix + HEAD + " Tx " + tail, "semantic.directive.argument_shape", site)

    def test_configuration(self):
        row = HEAD + " Tx DOUBLE .4"
        model = "RESISTANCE DEVICE_SEED Tx [ 7 ]"
        self.check(LAYERS + row + "\n" + HEAD + " tx SINGLE 1")
        for a, b in ((row, model), (model, row)):
            self.check(LAYERS + a + "\n" + b, CONFLICT, row)
        self.check(LAYERS + "#IFDEF Mode\n" + model + "\n#ELSE\n" + row + "\n#ENDIF")
        self.check(LAYERS + "#IFDEF Mode\n" + model + "\n#ENDIF\n" + row,
                   CONFLICT, row, strict=False, severity="warning")

    def test_false_heads(self):
        for suffix in ("RGATEX Tx", '"RGATE" Tx', "RGATE:7", "RGATE::Tx", "RGATE = COPY Base",
                       "RGATE { COPY Base }", "RGATE::Tx = COPY Base"):
            self.assertIsNone(match_tokens(list(Lexer("PEX EXTRACT " + suffix).tokens()), 0))
        for following in ("RGATE = COPY Base", "RGATE { COPY Base }", "RGATE::Tx = COPY Base"):
            tree, _ = self.trees("PEX EXTRACT " + following)
            self.assertEqual([s.source_text for s in tree.statements], ["PEX EXTRACT", following])

    def test_statement_boundaries(self):
        for body in ("Tx", "ALL", "Tx SINGLE", "Tx DELTA NEGATIVE DOUBLE 2", "Tx VGDELTA NO"):
            row = HEAD + " " + body
            for following in ("SINGLE = COPY Base", "DOUBLE::Out = COPY Base", "VGDELTA { COPY Base }",
                              "Base AND Other", "AND Base Other", "(Base) AND Other", "LAYER Keep 40",
                              'LAYOUT PATH "Batch/RunA.gds"', HEAD + " ALL"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, following))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_invalid_fields(self):
        for tail, site in (
            ("", ""), (" SINGLE", "SINGLE"), (" 8", "8"), (" ALL Tx", "Tx"), (" Tx ALL", "ALL"),
            (" ALL ALL", "ALL"), (' "Open', '"Open'), (" Tx::", "::"), (" Tx, Ty", ","),
            (" Tx DELTA NO", "NO"), (" Tx DELTA POSITIVE NEGATIVE", "NEGATIVE"),
            (" Tx POSITIVE NEGATIVE", "NEGATIVE"), (" Tx NEGATIVE DELTA", "DELTA"),
            (" Tx DELTA DELTA", "DELTA"), (" Tx SINGLE 1 SINGLE", "SINGLE"),
            (" Tx DOUBLE\nDOUBLE 2", "DOUBLE"), (' Tx DOUBLE "2"', '"2"'),
            (" Tx SINGLE (DOUBLE)", "("), (" Tx DOUBLE 2 3", "3"), (" Tx DELTA SINGLE 2 -1 4", "4"),
            (" Tx VGDELTA Other", "Other"), (" Tx VGDELTA NO POSITIVE", "POSITIVE"),
            (" Tx VGDELTA NEGATIVE::X", "NEGATIVE"), (" Tx VGDELTA SINGLE", "SINGLE"),
            (" Tx SINGLE Rate:", ":"), (" Tx SINGLE [ inner = 4 ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, SYNTAX, site)

    def test_recovery(self):
        for tail, site in (("", None), (" Tx::", "::"), (" ALL Tx", "Tx"), (" Tx VGDELTA Bad", "Bad"),
                           (" Tx DOUBLE\n2 +", "2"), (" Tx DELTA NO", "NO"), (" Tx SINGLE [ inner = 7 ]", "[")):
            body = HEAD + tail
            for following in ("SINGLE = COPY Base", "Out::X = COPY Base", "ALL { COPY Tx }",
                              "Other AND Base", "LAYER Keep 62", HEAD + " Tx"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        src = body + gap + following
                        pos = body.rindex(site) if site else len(body + gap)
                        stop = pos + len(site or next(iter(Lexer(following).tokens())).raw)
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, stop)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, following))
                        issue, = diagnostics
                        self.assertEqual((issue.code, issue.start_offset, issue.end_offset),
                                         ("parser.parse_error", pos, stop))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body + gap), len(src))))
