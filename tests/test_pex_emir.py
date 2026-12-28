"""Layer selectors and netlist configuration for EMIR_RES."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics, pex_emir
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX NETLIST EMIR_RES"
ALL = HEAD + " ALL"
UNDEFINED = "semantic.reference.undefined"


class PexEmirTests(CrossParserChecks):
    def test_located_selectors(self):
        layers = (
            ("wireHi", "layer", ast.LayerRef("WIREHI")),
            ('"ALL"', "layer", ast.StringLiteral("ALL")),
            ("All::pAd", "layer", ast.LayerRef("ALL::PAD")),
            ('deck:"Outer Band"', "layer", ast.LayerRef("DECK:Outer Band")),
            ("PEX::07", "layer", ast.LayerRef("PEX::07")),
            ('"R*il**Top"', "literal", ast.StringLiteral("R*il**Top")),
            ('"*"', "literal", ast.StringLiteral("*")),
        )
        for fields in ((("aLl", "literal", ast.GeometryOption("ALL", [])),), layers):
            body = "pEx /* head */ NeTLiSt\n  emir_res // first\r\n " + " // next\r\n ".join(
                raw for raw, _, _ in fields)
            src = "  " + body + " // tail"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
            self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
            contexts = annotate_expression_contexts(tree)
            for (raw, role, expected), (actual, arg) in zip(fields, pex_emir.fields(node), strict=True):
                self.assertEqual(actual, role)
                self.assertTrue(arg.structurally_equal(expected))
                self.assertEqual(arg.source_text, raw)
                self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))
                if not isinstance(arg, ast.GeometryOption):
                    self.assertEqual(contexts.semantic_context_for(arg), role)
            formatted = HEAD + " " + " ".join(raw.upper() if raw == "aLl" else raw for raw, _, _ in fields)
            self.assertEqual(SvrfPrinter().emit(tree).strip(), formatted)
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(self.native(src, "--strict", "--format").decode().strip(), formatted)

    def test_layer_resolution(self):
        src = (HEAD + ' "ALL" FeedLo Blend deck::Tap "Bus Pad" "Via*Hi*" FeedLo\n'
               'LAYER "ALL" 60\nLAYER FeedLo 61\nLAYER deck::Tap 62\nLAYER "Bus Pad" 63\n'
               'Blend = COPY FeedLo')
        self.trees(src)
        self.check(src)
        self.check(ALL)
        self.check(HEAD + ' "*a*b*" "unused*"')
        for name in ("Missing", '"ALL"', '"Via?"', "All::Feed", 'Port:"Lost Pad"', "widthVar"):
            with self.subTest(name=name):
                src = 'VARIABLE widthVar 3\n' + HEAD + ' "Bus*"\n ' + name
                self.check(src, UNDEFINED, name)
                self.check(src, UNDEFINED, name, strict=False, severity="warning")
        for field in ('""', 'die::"Pad*"', '"Lo*":Trace'):
            self.check(HEAD + " " + field, "semantic.directive.invalid_value", field)

    def test_boundaries(self):
        for body in (ALL, HEAD + ' "Pad*" ALL::Zone'):
            for tail in ("All = COPY 3", 'All::check { COPY 3 }', '"Other" = COPY 1',
                         "LAYER RailA 23", "AND LeftA RightA", "All AND RightA", "(LeftA) OR RightA",
                         "1 AND 2", "PEX NETLIST FILTER R", HEAD + " RailA"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (body, tail))
        for tail in ("", " ALL = COPY 3", "\nAll { COPY 7 }", " LAYER RailA 23", " 1 AND 2",
                     "\n#IFDEF SwitchA\nCOPY 7\n#ENDIF"):
            tree, _ = self.trees(HEAD + tail)
            node = tree.statements[0]
            self.assertEqual((node.source_text, node.arguments), (HEAD, []))
            self.check(HEAD + tail, "semantic.directive.missing_argument", HEAD)

    def test_netlist_filenames_do_not_select_emir(self):
        for name in ("Emir_Res::Part", "EMIR_RES/run.out", "emir_res-mode", "Emir_ResB", '"EMIR_RES"'):
            with self.subTest(name=name):
                src = "PEX NETLIST " + name + " DSPF LAYOUTNAMES"
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, ["PEX", "NETLIST"])
                self.assertEqual(node.arguments[0].source_text, name)
                self.check(src)

    def test_invalid_selector_recovery(self):
        for suffix, site in (
            ("ALL TraceA", "TraceA"), ('ALL "Bus*"', '"Bus*"'), ("ALL aLL", "aLL"), ("TraceA ALL", "ALL"),
            ("18", "18"), ("TraceA\n 2.5", "2.5"), ("-7", "-"), ("(TraceA)", "("), ("TraceA(9)", "("),
            ("TraceA, TraceB", ","), ("TraceA + TraceB", "+"), ("*Pad", "*"), ("Tr*ce", "*"),
            ("Trace?", "Trace?"), ("TraceA::", "::"), ("TraceA [ inner = 2 ]", "["),
            ("ALL ( inner = 4 )", "("), ('"open', '"open'),
        ):
            with self.subTest(suffix=suffix):
                bad, tail = HEAD + " " + suffix, "Keep::out = COPY 1"
                src = bad + "\n" + tail
                pos = bad.rindex(site)
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos + len(site))])
                tree, diagnostics = parse_with_diagnostics(src)
                diag, = diagnostics
                self.assertEqual((diag.code, diag.start_offset, diag.end_offset),
                                 ("parser.parse_error", pos, pos + len(site)))
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                    self.assertEqual((right["type"], offsets(right)), ("LayerAssignment", (len(bad)+1, len(src))))

    def test_single_request_per_configuration(self):
        other = HEAD + ' "Pad*"'
        code = "semantic.pex.duplicate_emir_res"
        self.check(ALL + "\n" + other, code, other, strict=False)
        self.check(f"#IFDEF Choice\n{ALL}\n#ELSE\n{other}\n#ENDIF")
        self.check(f"#IFDEF Choice\n{ALL}\n#ENDIF\n{other}", code, other, strict=False, severity="warning")
        self.check(f"#IFDEF Choice\n{ALL}\n#ELSE\n{other}\n#ENDIF\n{ALL}", code, ALL, strict=False)

    def test_netlist_format(self):
        dspf = "PEX NETLIST reportA DSPF LAYOUTNAMES"
        other = "PEX NETLIST LUMPED reportB SPEF LAYOUT"
        code = "semantic.pex.emir_res_format"
        for src in (ALL + "\n" + dspf, "PEX NETLIST LUMPED reportC DSPF LAYOUT\n" + ALL,
                    f"{other}\n{ALL}\n{dspf}", f"#IFDEF Choice\n{ALL}\n#ELSE\n{other}\n#ENDIF",
                    ALL + "\nPEX NETLIST VIRTUAL CONNECT YES\nPEX NETLIST 3DIC Bind FILE Spec"):
            self.trees(src)
            self.check(src)
        self.check(other + "\n" + ALL, code, ALL, strict=False)
        self.check(ALL + "\nPEX NETLIST reportD HSPICE LAYOUTNAMES", code, ALL)
        self.check(f"{ALL}\n#IFDEF Choice\n{other}\n#ELSE\n{dspf}\n#ENDIF",
                   code, ALL, strict=False, severity="warning")

    def test_pcdef_precedence(self):
        cell = "PEX XCELL LIST Alpha Beta PCDEF CONLY"
        code = "semantic.pex.emir_res_conly"
        self.check(ALL + "\n" + cell, code, ALL, strict=False, severity="warning")
        self.check(cell + "\n" + ALL, code, ALL)
        self.check(f"#IFDEF Choice\n{cell}\n#ELSE\n{ALL}\n#ENDIF")
        self.check(ALL + '\nPEX XCELL "CONLY" PCDEF INTRINSIC')
