"""ERC TVF literals, function visibility, CCI coverage and statement ownership."""

import json
import os

from svrf_parser import ast, erc_tvf, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.tokens import TokenType as T
from svrf_parser.typed_directives import argument_roles
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "ERC TVF"
USE = HEAD + " PhaseA CalcBox InvokeMe"
BODY = "[/*\n#IFDEF Opaque\nputs [list $data]\nLAYER Hidden 87\n*/]"
DECL = "TVF FUNCTION CalcBox " + BODY
DB = "MASK SVDB DIRECTORY WorkDb"
CCI = DB + " CCI"
FUNCTION = "semantic.erc.tvf_function"
DATABASE = "semantic.erc.missing_cci"
LIMITED = "validation.support.limited_feature"


def diagnostic(src, site, code, severity="error"):
    start = src.index(site)
    return code, severity, start, start + len(site)


class ErcTvfTests(CrossParserChecks):
    def test_literal_names_comments_and_spans(self):
        for gap in (" ", "\n", " /* gap */ ", " // next\r\n  "):
            for names in (("LAYER::Phase", "CalcBox", "::App::Run"),
                          ('"Two Words"', '"cALCbox"', '"[list $v]"'),
                          ("7", "CalcBox", 'App::"Start Here"')):
                with self.subTest(gap=gap, names=names):
                    row = gap.join(("eRc", "tVf", *names))
                    src = "  " + row + " // end\n" + DECL + "\n" + CCI
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [diagnostic(src, DECL, LIMITED, "warning")])
                    use, definition, db = tree.statements
                    self.assertEqual((use.keywords, use.source_text), (HEAD.split(), row))
                    self.assertEqual((use.start_offset, use.end_offset), (2, 2 + len(row)))
                    self.assertEqual((definition.arguments, db.source_text), (["CalcBox", BODY], CCI))
                    self.assertEqual([t.raw for t in Lexer(src).tokens() if t.type == T.TVF_BODY], [BODY])
                    roles = argument_roles(erc_tvf, tuple(use.keywords), use)
                    self.assertEqual(list(roles), [("literal", arg) for arg in use.arguments])
                    pos = src.index(names[0])
                    for raw, arg in zip(names, use.arguments, strict=True):
                        self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (pos, pos + len(raw), raw))
                        if '"' in raw:
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, raw.replace('"', ''))
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, raw)
                        pos += len(raw) + len(gap)

    def test_function_forms_and_order(self):
        for name, declared in (("cALCbOX", "CalcBox"), ("GroupX::Job", "EDGE GroupX::Job"),
                               ('"Job A"', 'ERROR "Job A"'), ("42", "42")):
            use = HEAD + " TagX " + name + " NoSuchProc"
            decl = "TVF FUNCTION " + declared + " " + BODY
            for rows in ((use, decl, CCI), (CCI, decl, use)):
                with self.subTest(declared=declared, forward=rows[0] == use):
                    src = "\n".join(rows)
                    self.trees(src)
                    self.check_diagnostics(src, [diagnostic(src, decl, LIMITED, "warning")])

    def test_prerequisites_are_independent(self):
        self.check_diagnostics(USE, [diagnostic(USE, "CalcBox", FUNCTION), diagnostic(USE, USE, DATABASE)],
                               strict=False)
        other = "TVF FUNCTION PhaseA [/* TVF FUNCTION CalcBox */]"
        src = USE + "\n" + CCI + "\nLAYER CalcBox 7\n" + other
        self.check_diagnostics(src, [diagnostic(src, "CalcBox", FUNCTION),
                                     diagnostic(src, other, LIMITED, "warning")])
        for flags in ("", " QUERY", " XDB"):
            src = USE + "\n" + DECL + "\n" + DB + flags
            self.check_diagnostics(src, [diagnostic(src, USE, DATABASE), diagnostic(src, DECL, LIMITED, "warning")])

    def test_guarded_declarations_and_directory_flags(self):
        guard = "#IFDEF BuildX\n"
        end = "\n#ENDIF"
        providers = guard + DECL + end + "\n" + DB + "\n" + guard + "CCI\n#ELSE\nQUERY" + end
        for prefix, strict, severity in ((USE, False, "warning"), (USE, True, "error"),
                                         ("#IFNDEF BuildX\n" + USE + end, False, "error")):
            src = prefix + "\n" + providers
            self.check_diagnostics(src, [diagnostic(src, "CalcBox", FUNCTION, severity),
                                         diagnostic(src, USE, DATABASE, severity),
                                         diagnostic(src, DECL, LIMITED, "warning")], strict=strict)
        for src in (guard + USE + end + "\n" + providers,
                    USE + "\n" + guard + DECL + "\n" + CCI + "\n#ELSE\n" + CCI + "\n" + DECL + end):
            self.trees(src)
            self.check_diagnostics(src, [diagnostic(src, DECL, LIMITED, "warning")])

    def test_arity_and_empty_names(self):
        for row in (HEAD, HEAD + " PhaseA", HEAD + " PhaseA CalcBox"):
            for tail in ("", " LAYER Kept 1", "\nNextA = COPY 1"):
                tree, _ = self.trees(row + tail)
                self.assertEqual(tree.statements[0].source_text, row)
                self.check(row + tail, "semantic.directive.missing_argument", row)
        for name in USE.split()[2:]:
            self.check(USE.replace(name, '""'), "semantic.directive.invalid_value", '""')

    def test_exact_head_and_adjacent_statements(self):
        for src in ("ERC TVFX", 'ERC "TVF"', "ERC TVF::NextA", "ERC TVF = COPY 7", "ERC\nTVF { COPY 1 }"):
            match = match_tokens(Lexer(src).tokens(), 0)
            self.assertTrue(match is None or match[0].name != HEAD)
        for tail in (DECL, CCI, USE, "LAYER Kept 1", "TVF::NextA = COPY 1", '"NextB" { COPY 2 }',
                     "LeftA AND RightB", "(COPY 2) AND 1", "AND 2 3", "COPY 7", "[PROPERTY\nA = 7\n]"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    tree, _ = self.trees(USE + gap + tail)
                    self.assertEqual([n.source_text for n in tree.statements], [USE, tail])

    def test_malformed_field_recovery(self):
        for bad, site in ((USE + " ExtraA", "ExtraA"), (USE + ",ExtraA", ","), (USE + "::", "::"),
                          (USE + " [inner = 3]", "["), (USE + " (COPY 1)", "("),
                          (HEAD + " PhaseA ModX::", "::"), (HEAD + ' PhaseA "Unclosed', '"Unclosed')):
            self.check(bad, "validation.parse_error", site)
            for tail in (DECL, "LAYER Kept 17", "NextA = COPY 1"):
                for gap in (("\n",) if site.startswith('"') else (" ", "\n")):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        src = bad + gap + tail
                        tree, diagnostics = parse_with_diagnostics(src)
                        warning, = diagnostics
                        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                         ("parser.parse_error", bad.index(site), bad.index(site) + len(site)))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))
