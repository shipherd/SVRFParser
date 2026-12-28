"""Literal Tcl names, TVF declaration visibility and AUTOSTART boundaries."""

import json
import os

from svrf_parser import ast, dfm_ys_autostart, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.tokens import TokenType as T
from svrf_parser.typed_directives import argument_roles
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DFM YS AUTOSTART"
USE = HEAD + " ScriptBox StartUp"
BODY = "[/*\n#IFDEF Ignore\nputs [list $x]\nLAYER Hidden 87\n*/]"
DECL = "TVF FUNCTION ScriptBox " + BODY
SUPPORT = "validation.support.limited_feature"
REQUIRED = "semantic.dfm.ys_autostart_function"


def diagnostic(src, site, code, severity="error"):
    start = src.index(site)
    return code, severity, start, start + len(site)


class DfmYsAutostartTests(CrossParserChecks):
    def test_wrapped_names_and_opaque_body(self):
        fields = ["ScriptBox", "StartUp", "Layer::Begin", "::App::finish", "StartUp",
                  '"Two Words"', '"TVF"', '"[set x]"', "doneNow"]
        for gap in (" ", "\n", " // wrap\r\n  "):
            with self.subTest(gap=gap):
                row = gap.join(["dFm", "ys", "AutoStart", *fields])
                src = "  " + row + gap + DECL
                bodies = [token for token in Lexer(src).tokens() if token.type == T.TVF_BODY]
                self.assertEqual([token.raw for token in bodies], [BODY])
                tree, _ = self.trees(src)
                self.check_diagnostics(src, [diagnostic(src, DECL, SUPPORT, "warning")])
                use, definition = tree.statements
                self.assertEqual((use.keywords, use.source_text), (HEAD.split(), row))
                self.assertEqual((use.start_offset, use.end_offset), (2, 2 + len(row)))
                self.assertEqual((definition.keywords, definition.arguments), (["TVF", "FUNCTION"], ["ScriptBox", BODY]))
                self.assertEqual(definition.source_text, DECL)
                roles = argument_roles(dfm_ys_autostart, tuple(use.keywords), use)
                self.assertEqual(list(roles), [("literal", a) for a in use.arguments])
                pos = src.index(fields[0])
                for arg, raw in zip(use.arguments, fields, strict=True):
                    self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (pos, pos + len(raw), raw))
                    if raw.startswith('"'):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual(arg.value, raw[1:-1])
                    else:
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, raw)
                    pos += len(raw) + len(gap)

    def test_function_identity_and_forward_reference(self):
        for name, declared, kind in (("scriptBOX", "ScriptBox", ""), ("Suite::Hook", "Suite::Hook", "EDGE "),
                                     ('"Flow A"', '"Flow A"', "ERROR ")):
            decl = "TVF FUNCTION " + kind + declared + " " + BODY
            use = HEAD + " " + name + " NoSuchTclProc"
            for rows in ((use, decl), (decl, use)):
                with self.subTest(name=name, forward=rows[0] == use):
                    src = "\n".join(rows)
                    self.trees(src)
                    self.check_diagnostics(src, [diagnostic(src, decl, SUPPORT, "warning")])

    def test_only_local_tvf_declarations_satisfy_a_use(self):
        self.check(USE, REQUIRED, "ScriptBox", strict=False)
        self.check("LAYER ScriptBox 7\n" + USE, REQUIRED, "ScriptBox")
        other = 'TVF FUNCTION Different [/* TVF FUNCTION ScriptBox */]'
        src = HEAD + ' "ScriptBox" Different\n' + other
        self.check_diagnostics(src, [diagnostic(src, '"ScriptBox"', REQUIRED),
                                     diagnostic(src, other, SUPPORT, "warning")])

    def test_configuration_coverage(self):
        branch = "#IFDEF ModeX\n" + DECL + "\n"
        for src in (branch + "#ENDIF\n#IFDEF ModeX\n" + USE + "\n#ENDIF",
                    USE + "\n" + branch + "#ELSE\n" + DECL + "\n#ENDIF"):
            self.trees(src)
            self.check_diagnostics(src, [diagnostic(src, DECL, SUPPORT, "warning")])
        for src, strict, severity in (
            (USE + "\n" + branch + "#ENDIF", False, "warning"),
            (USE + "\n" + branch + "#ENDIF", True, "error"),
            ("#IFNDEF ModeX\n" + USE + "\n#ENDIF\n" + branch + "#ENDIF", False, "error"),
        ):
            expected = [diagnostic(src, "ScriptBox", REQUIRED, severity), diagnostic(src, DECL, SUPPORT, "warning")]
            self.check_diagnostics(src, expected, strict=strict)

    def test_fewer_than_two_and_empty_names(self):
        for row in (HEAD, HEAD + " ScriptBox"):
            for tail in ("", " LAYER Keep 4", "\nNext = COPY 1"):
                src = row + tail
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].source_text, row)
                self.check(src, "semantic.directive.missing_argument", row)
        invalid = "semantic.directive.invalid_value"
        self.check(HEAD + ' "" Begin', invalid, '""')
        src = USE + ' ""\n' + DECL
        self.check_diagnostics(src, [diagnostic(src, '""', invalid), diagnostic(src, DECL, SUPPORT, "warning")])

    def test_exact_head_and_following_statements(self):
        for src in ("DFM YS AUTOSTARTED", 'DFM YS "AUTOSTART"', "DFM YS\nAUTOSTART = COPY 1",
                    "DFM YS\nAUTOSTART { COPY 1 }"):
            self.assertNotEqual(match_tokens(Lexer(src).tokens(), 0)[0].name, HEAD)
        for tail in ("AUTOSTART = COPY 1", "TVF::New = COPY 1", '"Action" { COPY 2 }', "LeftA AND RightB",
                     "(COPY 2) AND 1", "LAYER NewLayer 6", "COPY 1", DECL, USE):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    tree, _ = self.trees(USE + gap + tail)
                    first, other = tree.statements
                    self.assertEqual((first.source_text, other.source_text), (USE, tail))

    def test_bad_field_keeps_next_statement(self):
        for suffix, site in ((",Second", ","), (" [ local = 1 ]", "["), (" Broken::", "::"),
                             (" (Extra)", "("), (' "Unclosed', '"Unclosed')):
            bad = USE + suffix
            self.check(bad, "validation.parse_error", site)
            for tail in (DECL, "LAYER Keep 17", "Next = COPY 1"):
                for gap in (("\n",) if site.startswith('"') else (" ", "\n")):
                    with self.subTest(suffix=suffix, tail=tail, gap=gap):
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
