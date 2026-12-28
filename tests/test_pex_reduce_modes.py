"""Reduction mode options, references, netlist conflicts and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


ANALOG = "PEX REDUCE ANALOG"
DIGITAL = "PEX REDUCE DIGITAL"
CONFLICT = "semantic.pex.reduce_netlist"
SYNTAX = "validation.parse_error"
NETLIST = "PEX NETLIST Runs/MixCase.Spf DSPF LAYOUTNAMES "


class PexReduceModesTests(CrossParserChecks):
    def test_options_and_spans(self):
        delay = ("Delay_Error", "2.75e-11")
        noise = ("Noise_ERROR", ".625")
        yes, no = ("yEs",), ("No",)
        for header in (ANALOG, DIGITAL):
            forms = [(no,), (yes,), (yes, delay), (yes, noise), (yes, delay, noise)]
            if header == ANALOG:
                forms.append((("FoRce",), no))
            for form in forms:
                for gap in (" ", " // wrap\r\n  "):
                    with self.subTest(header=header, form=form, gap=gap):
                        body = gap.join([*header.lower().split(), *(w for group in form for w in group)])
                        src = "  " + body + " // trailing"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (header.split(), body))
                        self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                        for option, group in zip(node.arguments, form, strict=True):
                            key, text = group[0], gap.join(group)
                            start = src.index(key)
                            self.assertIsInstance(option, ast.GeometryOption)
                            self.assertEqual((option.kind, option.source_text), (key.upper(), text))
                            self.assertEqual((option.start_offset, option.end_offset), (start, start + len(text)))
                            if len(group) == 1:
                                self.assertEqual(option.arguments, [])
                            else:
                                value, = option.arguments
                                self.assertIsInstance(value, ast.NumberLiteral)
                                self.assertEqual((value.value, value.source_text), (float(group[1]), group[1]))
                                self.assertEqual((value.start_offset, value.end_offset),
                                                 (start + len(key + gap), option.end_offset))

    def test_scalar_references(self):
        prefix = "VARIABLE Delay_Error::Nom 1.25e-13\nVARIABLE Nbase .125\n"
        for header in (ANALOG, DIGITAL):
            with self.subTest(header=header):
                src = prefix + header + " YES DELAY_ERROR Delay_Error::Nom\n+ 1e-14 NOISE_ERROR (Nbase / 2)"
                tree, _ = self.trees(src)
                self.check(src)
                _, delay, noise = tree.statements[-1].arguments
                left, right = delay.arguments[0], noise.arguments[0]
                self.assertEqual((left.op, left.left.name, left.left.source_text),
                                 ("+", "DELAY_ERROR::NOM", "Delay_Error::Nom"))
                self.assertEqual((right.op, right.left.name, right.source_text), ("/", "NBASE", "(Nbase / 2)"))
                self.trees(header + ' YES DELAY_ERROR Bias::"Fast A" NOISE_ERROR (Limit::"Corner B" / 2)')
                self.check(header + " YES DELAY_ERROR skewX", "semantic.reference.scalar_undefined", "skewX")
                self.check(header + " YES NOISE_ERROR gainX\nVARIABLE GainX .125",
                           "semantic.variable.before_definition", "gainX")
                self.check(prefix + header + " YES NOISE_ERROR (3 / (Nbase - .125))",
                           "semantic.numeric.domain", "(3 / (Nbase - .125))")

    def test_netlist_conflicts(self):
        for header in (ANALOG, DIGITAL):
            enabled = header + " YES"
            for detail in ("MLAYER", "RLAYER", "RLENGTH", "RLOCATION", "RTHICKNESS", "RWIDTH",
                           "RWIDTH MINIMUM", "RWIDTH RMINWIDTH"):
                with self.subTest(header=header, detail=detail):
                    request = NETLIST + detail
                    self.check(request + "\n" + enabled, CONFLICT, detail, strict=False, severity="warning")
                    self.check(enabled + " " + request, CONFLICT, detail)
                    self.check(header + " NO\n" + request)
            self.check(enabled + "\n" + NETLIST + "LOCATION CLAYER RSHEET")
            request = NETLIST + "RWIDTH"
            self.check("#IFDEF Fast\n" + request + "\n#ELSE\n" + enabled + "\n#ENDIF")
            self.check("#IFDEF Fast\n" + enabled + "\n#ENDIF\n" + request,
                       CONFLICT, "RWIDTH", strict=False, severity="warning")
            self.check(enabled + "\nPEX REDUCE CC RATIO .25")
        self.check(ANALOG + " FORCE NO\n" + NETLIST + "RLAYER\nPEX REDUCE CC NO")
        src = NETLIST + "RLAYER RWIDTH MINIMUM\n" + DIGITAL + " YES"
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[0].arguments[0].name, "Runs/MixCase.Spf")
        self.assertIn("Runs/MixCase.Spf", SvrfPrinter().emit(tree))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertIn(b"Runs/MixCase.Spf", self.native(src, "--strict", "--format"))
        self.check_diagnostics(src, [(CONFLICT, "warning", src.index(k), src.index(k) + len(k))
                                     for k in ("RLAYER", "RWIDTH MINIMUM")], strict=False)

    def test_invalid_options(self):
        for header in (ANALOG, DIGITAL):
            for tail, site in (
                ("", ""), (" 1", "1"), (' "NO"', '"NO"'), (" YESTERDAY", "YESTERDAY"),
                (" NO YES", "YES"), (" YES NO", "NO"), (" NO FORCE", "FORCE"),
                (" YES FORCE NO", "FORCE"), (" DELAY_ERROR 3", "DELAY_ERROR"),
                (" NO DELAY_ERROR 3", "DELAY_ERROR"), (" NO NOISE_ERROR .2", "NOISE_ERROR"),
                (" YES DELAY_ERROR", ""), (" YES NOISE_ERROR", ""),
                (" YES DELAY_ERROR NOISE_ERROR 3", "NOISE_ERROR"), (' YES NOISE_ERROR ".5"', '".5"'),
                (" YES DELAY_ERROR (NO)", "("), (" YES DELAY_ERROR 2 NOISE_ERROR", ""),
                (" YES DELAY_ERROR 2 DELAY_ERROR 3", "DELAY_ERROR"),
                (" YES NOISE_ERROR .6\nNOISE_ERROR 0", "NOISE_ERROR"),
                (" YES NOISE_ERROR .3 DELAY_ERROR 4", "DELAY_ERROR"),
                (" YES NOISE_ERROR .2\n.4", ".4"), (" NO [ x = 1 ]", "["),
            ):
                with self.subTest(header=header, tail=tail):
                    self.check(header + tail, SYNTAX, site)
        self.check(DIGITAL + " FORCE NO", SYNTAX, "FORCE")
        self.check(ANALOG + " FORCE", SYNTAX)
        self.check(ANALOG + " FORCE YES", SYNTAX, "YES")
        self.check(ANALOG + " FORCE NO NOISE_ERROR .5", SYNTAX, "NOISE_ERROR")

    def test_false_prefix(self):
        for mode in ("ANALOG", "DIGITAL"):
            for tail in (" = COPY Track", "::Alt = COPY Track", " { COPY Track }"):
                with self.subTest(mode=mode, tail=tail):
                    tree, _ = self.trees("PEX REDUCE " + mode + tail)
                    short, kept = tree.statements
                    self.assertEqual((short.keywords, short.arguments), (["PEX", "REDUCE"], []))
                    self.assertEqual((short.source_text, kept.source_text), ("PEX REDUCE", mode + tail))
            tree, _ = self.trees("PEX REDUCE " + mode + "2 NO")
            node, = tree.statements
            self.assertEqual((node.keywords, node.arguments), (["PEX", "REDUCE"], [mode + "2", "NO"]))

    def test_adjacent_statements(self):
        for body in (ANALOG + " FORCE NO", DIGITAL + " YES", ANALOG + " YES DELAY_ERROR 4",
                     DIGITAL + " YES DELAY_ERROR 2 NOISE_ERROR .4"):
            for following in ("Delay_Error = COPY Wire", "Noise_Error::Alt = COPY Wire", "NO { COPY Wire }",
                              "DELAY_ERROR AND Via", "NOISE_ERROR OR Wire", "AND Wire Via", "Wire OR Via",
                              'LAYOUT PATH "Maps/Case.Gds"', "PEX REDUCE MINRES SHORT 0"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))
                        self.assertEqual((node.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_recovery(self):
        for body in (ANALOG, ANALOG + " FORCE", DIGITAL + " YES DELAY_ERROR",
                     ANALOG + " YES DELAY_ERROR 3 NOISE_ERROR", DIGITAL + " NO [ a = 1 ]",
                     ANALOG + " YES DELAY_ERROR 1\n+", DIGITAL + " FORCE NO"):
            for following in ("NO = COPY Wire", "Delay_Error { COPY Wire }", "Wire AND Via", "LAYER Kept 27"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        self.assert_recovery(body, gap, following)
        bad = DIGITAL + " YES NOISE_ERROR Limit::"
        self.check(bad + "\nKept = COPY Wire", SYNTAX, "::")
        self.assert_recovery(bad, "\n", "Kept = COPY Wire")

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
