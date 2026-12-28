"""TICER syntax, scalar references, netlist restrictions and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


TICER = "PEX REDUCE TICER"
NETLIST = "PEX NETLIST Runs/MixCase.Spf DSPF LAYOUTNAMES "
CONFLICT = "semantic.pex.reduce_netlist"
DEPRECATED = "semantic.pex.deprecated_ticer_global"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexTicerTests(CrossParserChecks):
    def test_options_and_spans(self):
        frequency = ("2.75e8",)
        merge = ("PortMerge",)
        interval = (*merge, ".0625")
        degree = ("mAxDeg",)
        automatic = (*degree, "AuTo")
        limit = (*degree, "7")
        for groups in ((("nO",),), (automatic,), (frequency,), (frequency, merge), (frequency, interval),
                       (frequency, degree), (frequency, limit), (frequency, automatic),
                       (frequency, merge, degree), (frequency, merge, automatic), (frequency, interval, limit)):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(groups=groups, gap=gap):
                    body = gap.join([*TICER.lower().split(), *(token for group in groups for token in group)])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TICER.split())
                    self.assertEqual((node.source_text, node.start_offset, node.end_offset), (body, 2, 2 + len(body)))
                    for arg, group in zip(node.arguments, groups, strict=True):
                        pos = src.index(group[0])
                        raw = gap.join(group)
                        self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset), (raw, pos, pos + len(raw)))
                        if group == frequency:
                            self.assertIsInstance(arg, ast.NumberLiteral)
                            self.assertEqual(arg.value, float(raw))
                            continue
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual(arg.kind, group[0].upper())
                        if len(group) == 1:
                            self.assertEqual(arg.arguments, [])
                            continue
                        value, = arg.arguments
                        self.assertEqual(value.source_text, group[1])
                        self.assertEqual((value.start_offset, value.end_offset),
                                         (pos + len(group[0] + gap), arg.end_offset))
                        if group == automatic:
                            self.assertIsInstance(value, ast.GeometryOption)
                            self.assertEqual((value.kind, value.arguments), ("AUTO", []))
                        else:
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(group[1]))

    def test_legacy_global(self):
        for tail in (" 1e7", " 8.25e6 MAXDEG AUTO"):
            src = TICER + tail + "\nGlObAl"
            tree, _ = self.trees(src)
            flag = tree.statements[0].arguments[-1]
            self.assertEqual((flag.kind, flag.arguments, flag.source_text), ("GLOBAL", [], "GlObAl"))
            self.check(src, DEPRECATED, "GlObAl", strict=False, severity="warning")
            self.check(src, DEPRECATED, "GlObAl")
        for tail in (" 7e6 PORTMERGE", " 1e7 PORTMERGE .01 MAXDEG 8"):
            self.check(TICER + tail + " GLOBAL", "semantic.directive.argument_shape", "GLOBAL", strict=False)

    def test_scalar_references(self):
        prefix = "VARIABLE MaxDeg::Freq 50\nVARIABLE tW .125\nVARIABLE Degree 5\n"
        src = prefix + TICER + " MaxDeg::Freq\n+ 2 PORTMERGE (tW / 2) MAXDEG Degree + 2"
        tree, _ = self.trees(src)
        self.check(src)
        freq, merge, degree = tree.statements[-1].arguments
        for value, expr, name in ((freq, "MaxDeg::Freq\n+ 2", "MaxDeg::Freq"),
                                  (merge.arguments[0], "(tW / 2)", "tW"),
                                  (degree.arguments[0], "Degree + 2", "Degree")):
            self.assertIsInstance(value, ast.BinaryOp)
            self.assertEqual((value.source_text, value.left.name, value.left.source_text), (expr, name.upper(), name))
            self.assertEqual((value.start_offset, value.end_offset), (src.index(expr), src.index(expr) + len(expr)))
            self.assertIn(name, SvrfPrinter().emit(tree))
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertIn(name.encode(), self.native(src, "--strict", "--format"))
        self.trees(TICER + ' Freq::"Fast C" PORTMERGE PortMerge::"Lo B" MAXDEG (D::"Hi A" / 2)')
        for start in (TICER, TICER + " 8 PORTMERGE", TICER + " 9 MAXDEG"):
            with self.subTest(start=start):
                self.check(start + " RefVal", "semantic.reference.scalar_undefined", "RefVal")
                self.check(start + " RefVal\nVARIABLE REFVAL 3", "semantic.variable.before_definition", "RefVal")
                self.check(prefix + start + " (3 / (Degree - 5))", "semantic.numeric.domain", "(3 / (Degree - 5))")

    def test_numeric_domains(self):
        prefix = "VARIABLE LimitA 4\n" + TICER + " "
        for ok in ("+1e6", "12 PORTMERGE 0 MAXDEG 2", "3 MAXDEG 12", "2 MAXDEG (LimitA * 3)"):
            self.trees(prefix + ok)
            self.check(prefix + ok)
        for key, bad in (("", "0"), ("", "-2e6"), ("", "LimitA - 4"), ("", "1.3e400"),
                         ("9 PORTMERGE ", "-.25"), ("9 PORTMERGE ", "(3 - LimitA)"),
                         ("9 MAXDEG ", "1"), ("9 MAXDEG ", "13"), ("9 MAXDEG ", "2.125"),
                         ("9 MAXDEG ", "(LimitA + .5)"), ("9 MAXDEG ", "LimitA * 4")):
            with self.subTest(key=key, bad=bad):
                self.check(prefix + key + bad, INVALID, bad)
                self.check(prefix + key + bad, INVALID, bad, strict=False)

    def test_netlist_conflicts(self):
        enabled = TICER + " 7.5e8"
        for detail in ("CLOCATION", "CLAYER", "MLAYER", "RLAYER", "RLENGTH", "RLOCATION",
                       "RTHICKNESS", "RWIDTH", "RWIDTH MINIMUM", "RWIDTH RMINWIDTH"):
            with self.subTest(detail=detail):
                request = NETLIST + detail
                self.check(request + "\n" + enabled, CONFLICT, detail, strict=False, severity="warning")
                self.check(enabled + " " + request, CONFLICT, detail)
                self.check(TICER + " NO\n" + request)
        for key in ("TOTEM", "TOTEM CALIBRATED"):
            request = NETLIST + key
            self.check(enabled + "\n" + request, CONFLICT, key, strict=False)
            self.check(TICER + " NO\n" + request)
            self.check("#IFDEF UseIt\n" + enabled + "\n#ENDIF\n" + request,
                       CONFLICT, key, strict=False, severity="warning")
        self.check(enabled + "\n" + NETLIST + "LOCATION RSHEET TCOEFF")
        request = NETLIST + "RLAYER"
        self.check("#IFDEF UseIt\n" + enabled + "\n#ELSE\n" + request + "\n#ENDIF")
        self.check("PEX REDUCE ANALOG FORCE NO\n" + enabled + "\n" + request)
        self.check("#IFDEF Safe\n" + enabled + "\nPEX REDUCE ANALOG FORCE NO\n#ENDIF\n" + request)
        self.check("#IFDEF Safe\nPEX REDUCE ANALOG FORCE NO\n#ENDIF\n" + enabled + "\n" + request,
                   CONFLICT, "RLAYER", strict=False, severity="warning")
        self.check("PEX REDUCE ANALOG NO\n" + enabled + "\n" + request, CONFLICT, "RLAYER")
        for mode in ("ANALOG", "DIGITAL"):
            self.check("PEX REDUCE " + mode + " YES\n" + enabled + "\n" + request, CONFLICT, "RLAYER")
        src = TICER + " MaxDeg Auto " + request + " CLOCATION"
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[1].arguments[0].name, "Runs/MixCase.Spf")
        self.assertIn("Runs/MixCase.Spf", SvrfPrinter().emit(tree))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertIn(b"Runs/MixCase.Spf", self.native(src, "--strict", "--format"))
        self.check_diagnostics(src, [(CONFLICT, "warning", src.index(k), src.index(k) + len(k))
                                     for k in ("RLAYER", "CLOCATION")], strict=False)

    def test_invalid_fields(self):
        for tail, site in (
            ("", ""), (" YES", "YES"), (' "NO"', '"NO"'), (" AUTO", "AUTO"), (" (NO)", "("),
            (" PORTMERGE .1", "PORTMERGE"), (" MAXDEG", ""), (" MAXDEG 6", "6"),
            (" NO 8", "8"), (" NO PORTMERGE", "PORTMERGE"), (" NO MAXDEG AUTO", "MAXDEG"),
            (" 12 NO", "NO"), (" 12\n3", "3"), (" 12 PORTMERGE AUTO", "AUTO"),
            (" 12 PORTMERGE .1 PORTMERGE", "PORTMERGE"), (' 12 PORTMERGE ".1"', '".1"'),
            (" 12 MAXDEG (AUTO)", "("), (' 12 MAXDEG "AUTO"', '"AUTO"'), (" 12 MAXDEG AUTO 9", "9"),
            (" 12 MAXDEG AUTO\nMAXDEG 5", "MAXDEG"), (" 12 MAXDEG 5 PORTMERGE", "PORTMERGE"),
            (" 12 PORTMERGE .1 MAXDEG 4 AUTO", "AUTO"), (" 12 GLOBAL GLOBAL", "GLOBAL"),
            (" 12 NOISE_ERROR .1", "NOISE_ERROR"), (" 12 [ x = 1 ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(TICER + tail, SYNTAX, site)

    def test_false_prefix(self):
        for tail in (" = COPY Wire", "::Alt = COPY Wire", " { COPY Wire }"):
            with self.subTest(tail=tail):
                tree, _ = self.trees(TICER + tail)
                short, kept = tree.statements
                self.assertEqual((short.keywords, short.arguments), (["PEX", "REDUCE"], []))
                self.assertEqual((short.source_text, kept.source_text), ("PEX REDUCE", "TICER" + tail))
        tree, _ = self.trees(TICER + "2 NO")
        node, = tree.statements
        self.assertEqual((node.keywords, node.arguments), (["PEX", "REDUCE"], ["TICER2", "NO"]))

    def test_adjacent_statements(self):
        for tail in (" NO", " 8", " 8 PORTMERGE", " 8 PORTMERGE .25 MAXDEG", " 8 MAXDEG 6", " MAXDEG AUTO"):
            body = TICER + tail
            for following in ("MaxDeg = COPY Wire", "PORTMERGE::Alt = COPY Wire", "Auto { COPY Wire }",
                              "PORTMERGE AND Via", "GLOBAL OR Wire", "(Wire) AND Via", "AND Wire Via",
                              'LAYOUT PATH "Maps/Case.Gds"', "PEX REDUCE CC NO"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))
                        self.assertEqual((node.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_recovery(self):
        for tail in ("", " MAXDEG", " 6 NO", " 6 MAXDEG AUTO 8", " 6 PORTMERGE 3\n+",
                     " NO [ x = 1 ]", " 6 MAXDEG 8 PORTMERGE .5"):
            for following in ("Auto = COPY Wire", "MaxDeg { COPY Wire }", "Wire OR Via", "LAYER Keep 27"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        self.assert_recovery(TICER + tail, gap, following)
        bad = TICER + " 1e7 PORTMERGE Rate::"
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
