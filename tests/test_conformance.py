"""Opt-in split spatial keyword checks across both parsers."""

import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.conformance import split_keywords
from svrf_parser.expression_heads import HEADS
from tests.parser_checks import CrossParserChecks


class SplitKeywordTests(CrossParserChecks):
    def check_audit(self, source, expected):
        program, _ = self.trees(source)
        spans = split_keywords(source, program)
        self.assertEqual([source[a:b] for a, b in spans], expected)
        if os.getenv("SVRF_LIBRARY"):
            import svrf
            doc = svrf.parse(source)
            self.assertIs(doc.status, svrf.Status.OK)
            self.assertEqual(tuple((s.begin.offset, s.end.offset) for s in doc.split_keywords()), spans)
        return program

    def test_chained_spatial_heads_are_not_modifiers(self):
        heads = sorted("\n".join(words) for words, kind in HEADS.items()
                       if kind == "negative" and len(words) == 2 and words[-1] != "ANGLE")
        for tail in ("INSIDE C", "OUTSIDE C", "INSIDE CELL Top", "OUTSIDE EDGE C"):
            with self.subTest(tail=tail):
                source = "\n".join(f"X{i} = A {head} B {tail}" for i, head in enumerate(heads))
                self.check_audit(source, heads)

    def test_chained_nested_heads_and_real_modifiers(self):
        source = ('X = A NOT\r\nTOUCH "\u4e2d" INSIDE (C NOT\nOUTSIDE D)\n'
                  'Y = A NOT\nINSIDE "OUTSIDE" OUTSIDE (C NOT\nINTERACT D SINGULAR ALSO)\n'
                  'Z = A NOT\nTOUCH EDGE B ENDPOINT ONLY')
        program = self.check_audit(source, ["NOT\r\nTOUCH", "NOT\nOUTSIDE", "NOT\nINSIDE"])
        modifiers = [n.modifiers for n in program.walk() if isinstance(n, ast.DRCOp)]
        self.assertEqual(modifiers, [["SINGULAR", "ALSO"], ["ENDPOINT", "ONLY"]])

    def test_internal_breaks_in_registered_binary_heads(self):
        for words, kind in HEADS.items():
            if kind != "negative" or words == ("NOT", "ANGLE"):
                continue
            for i in range(1, len(words)):
                head = " ".join(words[:i]) + "\n  " + " ".join(words[i:])
                for before, after in (("X = A ", " B"), ("X = ", " A B")):
                    if before == "X = " and words == ("NOT", "INTERACT"):
                        continue  # Prefix NOT INTERACT is a DRCOp.
                    source = before + head + after
                    with self.subTest(source=source):
                        program, warnings = parse_with_diagnostics(source)
                        self.assertFalse(warnings)
                        self.assertIsInstance(program.statements[0].expression, ast.BinaryOp)
                        self.assertEqual(split_keywords(source, program), ((len(before), len(before + head)),))

    def test_one_full_span_in_character_offsets(self):
        before = "/* \u4e2d */\r\nX = ((A "
        head = "nOt // INSIDE\r\n touch /* comment */ OUTSIDE\r EdGe"
        source = before + head + " B))"
        self.assertEqual(split_keywords(source), ((len(before), len(before + head)),))

    def test_repeated_nested_phrases_in_source_order(self):
        source = "X = (NOT\nINSIDE A B) NOT\nINSIDE C NOT\nOUTSIDE (D NOT\nINSIDE E)"
        program, warnings = parse_with_diagnostics(source)
        self.assertFalse(warnings)
        before = program.to_dict()
        spans = split_keywords(source, program)
        self.assertEqual([source[a:b] for a, b in spans],
                         ["NOT\nINSIDE", "NOT\nINSIDE", "NOT\nOUTSIDE", "NOT\nINSIDE"])
        self.assertEqual(spans, tuple(sorted(set(spans))))
        self.assertEqual(split_keywords(source), spans)
        self.assertEqual(program.to_dict(), before)

    def test_only_keyword_lines_matter(self):
        for source in ("X = (A\n NOT INSIDE\n B)", "X = NOT OUTSIDE\n A B",
                       "X = NOT INSIDE A\n B", "X = A NOT OUTSIDE EDGE // note\n B",
                       "X = A /* NOT\n OUTSIDE */ NOT /* same line */ INSIDE B",
                       'TITLE "NOT INSIDE"\n// NOT\n// OUTSIDE\nX = COPY A',
                       'X = "NOT" NOT INSIDE\n "OUTSIDE"'):
            with self.subTest(source=source):
                self.assertEqual(split_keywords(source), ())
        source = "X = A NOT /* \n OUTSIDE */ INSIDE B"
        self.assertEqual(split_keywords(source), ((source.index("NOT"), source.index(" B")),))

    def test_scope_and_recovery(self):
        for source in ("X = A INSIDE\nEDGE B", "X = A NOT\nINSIDE CELL Top",
                       "X = NOT\nINTERACT A B", "X = A NOT\nINTERACT B SINGULAR",
                       "X = A NOT\nTOUCH EDGE B ENDPOINT ALSO", "X = A NOT\nINSIDE"):
            with self.subTest(source=source):
                self.assertEqual(split_keywords(source), ())

    def test_plaintext_payload_and_tvf_physical_lines(self):
        source = "#ENCRYPT\nX = A NOT\nOUTSIDE B\n#ENDCRYPT"
        self.assertEqual(split_keywords(source), ((source.index("NOT"), source.index(" B")),))
        for join in (";", "\n# literal boundary\n"):
            source = "#!tvf\ntvf::VERBATIM {X=A NOT}" + join + "tvf::VERBATIM {INSIDE B}"
            expected = () if join == ";" else ((source.index("NOT"), source.index(" B")),)
            self.assertEqual(split_keywords(source), expected)
