"""Point report fields, statement boundaries and output format compatibility."""

import json
import os
from unittest import skipUnless

from svrf_parser import ast, parse, parse_with_diagnostics, pex_point_report
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX REPORT POINT2POINT"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
FORMAT = "semantic.pex.point2point_format"


class PexPointReportTests(CrossParserChecks):
    def test_located_fields(self):
        self.assertEqual(pex_point_report.HEADS, {tuple(HEAD.split())})
        gap = " // next field\r\n  "
        pieces = ["pEx", "Report", "Point2point", "unit_Length", "Jobs/Pair-5.Dat", '"Run A/Delta.Rpt"',
                  "SourceNames", "CalibreView", "samePort", "open"]
        body = gap.join(pieces)
        src = "  " + body + " // end\n"
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
        self.assertEqual((node.start_offset, node.end_offset), (2, len(body)+2))
        units, pairs, result, mode, view, port = node.arguments
        choice, = port.arguments
        self.assertEqual(list(pex_point_report.fields(node)), [("literal", arg) for arg in node.arguments])
        contexts = annotate_expression_contexts(tree)
        for arg, raw in zip((units, pairs, result, mode, view, port, choice),
                            [*pieces[3:8], gap.join(pieces[8:]), pieces[-1]], strict=True):
            start = src.index(raw)
            self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (start, start+len(raw), raw))
            if arg in (pairs, result):
                self.assertEqual(contexts.semantic_context_for(arg), "literal")
            else:
                self.assertIsInstance(arg, ast.GeometryOption)
                self.assertEqual(arg.kind, raw.split()[0].upper())
                if arg is not port:
                    self.assertEqual(arg.arguments, [])
        self.assertIsInstance(pairs, ast.TraceName)
        self.assertEqual(pairs.name, pieces[4])
        self.assertIsInstance(result, ast.StringLiteral)
        self.assertEqual(result.value, pieces[5][1:-1])
        rendered = " ".join([HEAD, "UNIT_LENGTH", *pieces[4:6], "SOURCENAMES CALIBREVIEW SAMEPORT OPEN"])
        self.assertEqual(SvrfPrinter().emit(tree).strip(), rendered)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(self.native(src, "--strict", "--format").decode().strip(), rendered)

    def test_optional_output_and_keyword_paths(self):
        for paths in (("ProbeSet",), ('"DBU"',), ("Dbu::Job", "SourceNames::Log"),
                      ("Unit_Length/Data", "SamePort-Log"), ('"SamePort"', '"CalibreView"'),
                      ("$INPUT/PairA", "Layer/ReportA"), ("LayoutNames.Run", "CalibreView/Result"),
                      ("12", "9"), ("$ENV/Batch", "Unit_Length:Output")):
            for tail in ("", " SAMEPORT SHORT", " LAYOUTNAMES", " SOURCENAMES CALIBREVIEW SAMEPORT OPEN"):
                with self.subTest(paths=paths, tail=tail):
                    row = HEAD + " dbu " + " ".join(paths) + tail
                    tree, _ = self.trees(row)
                    self.check(row)
                    node, = tree.statements
                    unit, *args = node.arguments
                    self.assertEqual((unit.kind, unit.arguments), ("DBU", []))
                    for arg, raw in zip(args[:len(paths)], paths, strict=True):
                        if raw.startswith('"'):
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, raw[1:-1])
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, raw)
                    self.assertEqual(" ".join(a.source_text for a in args[len(paths):]), tail.strip())

    def test_command_boundaries(self):
        for body in (HEAD, HEAD + " DBU", HEAD + " JobA", HEAD + " JobA LogA",
                     HEAD + " JobA SOURCENAMES", HEAD + ' "Job A" SAMEPORT SHORT'):
            for tail in ("DBU::Rule { COPY 1 }", "SAMEPORT = COPY 2", 'SOURCENAMES::"Pad A" = COPY 3',
                         "CALIBREVIEW { COPY 1 }", "OPEN = COPY 2", "AND 1 2", "NOT INSIDE 1 2",
                         "1 AND 2", "(1) OR 2", "1 WITH WIDTH < 3", "1 AREA > 2", "SAMEPORT AND 2",
                         "LAYER Saved 17", "PEX REPORT LogB LAYOUTNAMES", HEAD + " JobB"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        report, kept = tree.statements
                        self.assertEqual((report.source_text, kept.source_text), (body, tail))
                        self.assertEqual((report.end_offset, kept.start_offset), (len(body), len(body+gap)))
        for raw in ("Point2Point::Log", "Point2Point/Log", "Point2Point-Log", '"Point2Point"'):
            src = "PEX REPORT " + raw + " LAYOUTNAMES"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual((node.keywords, node.arguments[0].source_text), (["PEX", "REPORT"], raw))
            self.check(src)

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_copy_and_quoted_definition_boundaries(self):
        for row in (HEAD + " Job", HEAD + " Job SAMEPORT OPEN"):
            for tail in ("1 COPY", "COPY 1", '"A"::"B" = COPY 1', '"A"::"B" { COPY 1 }'):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        report, kept = tree.statements
                        self.assertEqual((report.source_text, kept.source_text), (row, tail))
                        self.check_diagnostics(src, [])

    def test_retained_diagnostics(self):
        for unit in ("", " UNIT_LENGTH", " DBU"):
            body = HEAD + unit
            for tail in ("", " LAYER Kept 4", "\nSAMEPORT::Kept = COPY 2"):
                self.trees(body + tail)
                self.check(body + tail, SHAPE, body)
        for suffix, site in (('""', '""'), ('Pairs ""', '""'), ("$ Pairs", "$"),
                             ('Pairs "Run/$/File"', '"Run/$/File"'), ("Pairs CALIBREVIEW", "CALIBREVIEW"),
                             ("Pairs LAYOUTNAMES CALIBREVIEW", "CALIBREVIEW"),
                             ("Pairs SAMEPORT", "SAMEPORT"), ("Pairs SAMEPORT oTher", "oTher")):
            with self.subTest(suffix=suffix):
                body = HEAD + " " + suffix
                src = body + " LAYER Kept 8"
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (body, "LAYER Kept 8"))
                self.check(src, INVALID, site)
                self.check(src, INVALID, site, strict=False)

    def test_malformed_recovery(self):
        for suffix, site in (("DBU UNIT_LENGTH Job", "UNIT_LENGTH"), ("SOURCENAMES", "SOURCENAMES"),
                             ("Job DBU", "DBU"), ("Job Log Extra", "Extra"), ("Job Log::", "::"),
                             ("Job::", "::"), ('Job "broken', '"broken'), ("Job , Log", ","),
                             ("Job [ inner = COPY 2 ]", "["), ("Job ( inner = 9 )", "("),
                             ("Job LAYOUTNAMES SOURCENAMES", "SOURCENAMES"),
                             ("Job SOURCENAMES CALIBREVIEW CALIBREVIEW", "CALIBREVIEW"),
                             ("Job SAMEPORT SHORT\nLAYOUTNAMES", "LAYOUTNAMES"),
                             ("Job SAMEPORT OPEN SAMEPORT SHORT", "SAMEPORT"),
                             ("Job SAMEPORT OPEN::Mode", "OPEN"), ('Job SAMEPORT "OPEN"', '"OPEN"'),
                             ("Job SAMEPORT 2", "2")):
            with self.subTest(suffix=suffix):
                body, tail = HEAD + " " + suffix, "Kept::Wire = COPY 2"
                src = body + "\n" + tail
                pos = body.rindex(site)
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos + len(site))])
                self.check_diagnostics(src, [("parser.parse_error", "warning", pos, pos + len(site)),
                                             ("semantic.error_node", "error", 0, len(body))], strict=False)
                tree, diagnostics = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertEqual(len(diagnostics), 1)
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (body, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                    self.assertEqual((right["type"], offsets(right)), ("LayerAssignment", (len(body)+1, len(src))))

    def test_format_configurations(self):
        request = HEAD + " Job SOURCENAMES CalibreView"
        view = "PEX NETLIST DesignA CALIBREVIEW LAYOUTNAMES"
        other = "PEX NETLIST LUMPED DesignB DSPF LAYOUT"
        plain = HEAD + " Job SOURCENAMES"
        for src in (request, request + "\n" + request, plain + "\n" + other, view + "\n" + request,
                    f"{request}\n{other}\n{view}", f"#IFDEF Choice\n{request}\n#ELSE\n{other}\n#ENDIF",
                    request + "\nPEX NETLIST 3DIC StackA FILE ModelA"):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src)
        for src in (other + "\n" + request, request + " PEX NETLIST DesignC SPEF LAYOUTNAMES"):
            self.trees(src)
            self.check(src, FORMAT, "CalibreView", strict=False)
        partial = f"{request}\n#IFDEF Choice\n{other}\n#ELSE\n{view}\n#ENDIF"
        self.check(partial, FORMAT, "CalibreView", strict=False, severity="warning")
        self.check(partial, FORMAT, "CalibreView")
