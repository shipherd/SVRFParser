"""Synthetic PEX header comments and simple output requests."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


COMMENT = "PEX NETLIST COMMENT"
SIMPLE = "PEX NETLIST SIMPLE"
HSPICE = SIMPLE + ' "Wire-Test.out" HSPICE LAYOUTNAMES LOCATION RCNAMED'
INVALID = "semantic.directive.invalid_value"


class NetlistCommentsTests(CrossParserChecks):
    def test_comment_text_and_ordered_file_list(self):
        for text, files in (('"FILE"', []), ("", ['"First.hdr"']),
                            ('"Mixed // text"', ['"AA one"', '"file"', '"CC.hdr"'])):
            with self.subTest(text=text, count=len(files)):
                gap = " // continuation\r\n  "
                parts = ["pEx", "netlist", "Comment"]
                if text:
                    parts.append(text)
                if files:
                    parts.extend(["fIle", *files])
                src = gap.join(parts)
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (COMMENT.split(), src))
                self.assertEqual(len(node.arguments), bool(text) + bool(files))
                if text:
                    value = node.arguments[0]
                    self.assertIsInstance(value, ast.StringLiteral)
                    self.assertEqual((value.value, value.source_text), (text[1:-1], text))
                if files:
                    option = node.arguments[-1]
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.source_text), ("FILE", gap.join(["fIle", *files])))
                    for arg, raw in zip(option.arguments, files, strict=True):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual((arg.value, arg.source_text), (raw[1:-1], raw))
                        self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_hspice_direct_and_tvf(self):
        wrapped = '#!tvf\r\ntvf::VERBATIM {' + HSPICE + '}'
        split = wrapped.replace(" LOCATION", "}; # more\r\ntvf::VERBATIM {LOCATION")
        for src in (HSPICE, wrapped, split):
            with self.subTest(wrapped=src != HSPICE, split=src == split):
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                if src != HSPICE:
                    self.assertIsInstance(node, ast.TvfScript)
                    node, = node.body
                self.assertEqual(node.keywords, SIMPLE.split())
                self.assertEqual((node.start_offset, node.end_offset),
                                 (src.index(SIMPLE), src.index("RCNAMED")+len("RCNAMED")))
                path, *options = node.arguments
                self.assertIsInstance(path, ast.StringLiteral)
                self.assertEqual(path.value, "Wire-Test.out")
                for opt, word in zip(options, ("HSPICE", "LAYOUTNAMES", "LOCATION", "RCNAMED"), strict=True):
                    self.assertIsInstance(opt, ast.GeometryOption)
                    self.assertEqual((opt.kind, opt.arguments), (word, []))
                    self.assertEqual((opt.start_offset, opt.end_offset), (src.index(word), src.index(word)+len(word)))

    def test_formats_scale_and_qualified_names(self):
        for fmt in ("CALIBREVIEW", "DSPF", "ELDO", "HSPICE", "SPECTRE"):
            with self.subTest(fmt=fmt):
                src = (SIMPLE.lower() + "\n" + fmt + ".Run.gz\n" + fmt.lower() +
                       "\n+1.25e-4\nSourceNames separator\nLocation::Mark\nlocation")
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                path, format_opt, names, sep, location = node.arguments
                self.assertIsInstance(path, ast.TraceName)
                self.assertEqual(path.name, fmt + ".Run.gz")
                self.assertEqual([o.kind for o in node.arguments[1:]],
                                 [fmt, "SOURCENAMES", "SEPARATOR", "LOCATION"])
                self.assertEqual(format_opt.source_text, fmt.lower()+"\n+1.25e-4")
                scale, = format_opt.arguments
                self.assertIsInstance(scale, ast.NumberLiteral)
                self.assertEqual((scale.value, scale.source_text), (1.25e-4, "+1.25e-4"))
                value, = sep.arguments
                self.assertIsInstance(value, ast.TraceName)
                self.assertEqual((value.name, value.source_text), ("Location::Mark", "Location::Mark"))
                self.assertEqual((names.arguments, location.arguments), ([], []))

    def test_variable_scale_and_dbu(self):
        src = ('VARIABLE "LAYER::FACTOR" 0.5\n' + SIMPLE +
               ' $OUT/Nested.cir DSPF Layer::Factor LAYOUTNAMES\nSEPARATOR "#" LOCATION\nDbU')
        tree, _ = self.trees(src)
        self.check(src)
        path, fmt, _, sep, loc = tree.statements[-1].arguments
        self.assertEqual(path.name, "$OUT/Nested.cir")
        scale, = fmt.arguments
        self.assertIsInstance(scale, ast.LayerRef)
        self.assertEqual((scale.name, scale.source_text), ("LAYER::FACTOR", "Layer::Factor"))
        self.assertIsInstance(sep.arguments[0], ast.StringLiteral)
        self.assertEqual(sep.arguments[0].value, "#")
        self.assertEqual((loc.kind, loc.arguments, loc.source_text), ("LOCATION DBU", [], "LOCATION\nDbU"))
        self.check(src.replace("0.5", "0"), INVALID, "Layer::Factor")
        self.check(SIMPLE + " data.cir ELDO Absent LAYOUTNAMES", "semantic.reference.scalar_undefined", "Absent")

    def test_option_domains(self):
        for row, site in ((COMMENT + ' FILE "One" ""', '""'), (SIMPLE + ' "" SPECTRE LAYOUTNAMES', '""'),
                          (SIMPLE + ' Out DSPF SOURCENAMES SEPARATOR ""', '""'),
                          (SIMPLE + ' Out ELDO 0 LAYOUTNAMES', "0"),
                          (SIMPLE + ' Out HSPICE -1.5 LAYOUTNAMES', "-1.5"),
                          (SIMPLE + ' Out HSPICE LAYOUTNAMES LOCATION DBU', "LOCATION DBU"),
                          (SIMPLE + ' Out DSPF SOURCENAMES RCNAMED', "RCNAMED")):
            with self.subTest(site=site):
                self.trees(row)
                self.check(row, INVALID, site)

    def test_comment_once_per_configuration(self):
        first, second = COMMENT + ' "One"', COMMENT + ' FILE "Two"'
        code = "semantic.pex_netlist.duplicate_comment"
        self.check(first + "\n" + second, code, second)
        disjoint = f"#IFDEF PICK\n{first}\n#ELSE\n{second}\n#ENDIF"
        self.check(disjoint)
        self.check(disjoint + "\n" + second, code, second)
        self.check(f"#IFDEF PICK\n{first}\n#ENDIF\n{second}", code, second, strict=False, severity="warning")
        self.check(HSPICE + "\n" + SIMPLE + " Other DSPF LAYOUTNAMES")

    def test_adjacent_statements(self):
        prefix = "LAYER Wire 1\nLAYER Via 2\n"
        for row in (COMMENT + ' "Note"', COMMENT + ' FILE "a"', SIMPLE + " Out DSPF LAYOUTNAMES LOCATION"):
            for tail in ("FILE = COPY Wire", "Layer::Next = COPY Wire", "DBU::Next = COPY Wire", '"Next" { COPY Via }',
                         "LOCATION { COPY Wire }", "Wire AND Via", "LAYER Keep 7"):
                for gap in (" ", " // end\r\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = prefix + row + gap + tail
                        tree, _ = self.trees(src)
                        left, right = tree.statements[2:]
                        self.assertEqual((left.source_text, right.source_text), (row, tail))
                        self.check(src)

    def test_missing_repeated_and_extra_fields(self):
        out = SIMPLE + " Out DSPF LAYOUTNAMES"
        for row, site in ((COMMENT, ""), (COMMENT + " FILE", ""), (COMMENT + " bare", "bare"),
                          (COMMENT + ' "A" "B"', '"B"'), (COMMENT + ' FILE name', "name"),
                          (COMMENT + ' FILE "A" FILE "B"', "FILE"), (SIMPLE, ""),
                          (SIMPLE + " DSPF LAYOUTNAMES", "DSPF"), (SIMPLE + " Out", ""),
                          (SIMPLE + " Out SPEF LAYOUTNAMES", "SPEF"), (SIMPLE + " Out ELDO", ""),
                          (SIMPLE + ' Out SPECTRE "1" LAYOUTNAMES', '"1"'),
                          (SIMPLE + " Out DSPF 3", ""), (out + " SOURCENAMES", "SOURCENAMES"),
                          (out + " SEPARATOR", ""), (out + " SEPARATOR LOCATION", "LOCATION"),
                          (out + " SEPARATOR _ SEPARATOR x", "SEPARATOR"),
                          (out + " LOCATION SEPARATOR _", "SEPARATOR"), (out + " DBU", "DBU"),
                          (out + " LOCATION\nLOCATION", "LOCATION"), (HSPICE + " RCNAMED", "RCNAMED"),
                          (HSPICE + " extra", "extra"), (out + " [Fake = X]", "[")):
            with self.subTest(row=row):
                self.check(row, "validation.parse_error", site)

    def test_recovery_keeps_following_statement(self):
        for bad in (COMMENT + ' "Text" FILE', SIMPLE + " Out DSPF\n2", SIMPLE + " Out ELDO LAYOUTNAMES SEPARATOR",
                    HSPICE + " stray"):
            for tail in ("FILE = COPY Wire", "LOCATION { COPY Wire }", "LAYER Keep 7", "Wire AND Via"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        src = bad + gap + tail
                        site = "stray" if bad.endswith("stray") else tail.split()[0]
                        self.check(src, "validation.parse_error", site)
                        tree, ds = parse_with_diagnostics(src)
                        warning, = ds
                        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                         ("parser.parse_error", src.rindex(site), src.rindex(site)+len(site)))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            native = json.loads(self.native(src, "--ast", "--spans"))
                            err, kept = native["statements"]
                            self.assertEqual((err["type"], offsets(err)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual(offsets(kept), (len(bad + gap), len(src)))
