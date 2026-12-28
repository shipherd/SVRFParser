"""Boundaries between textual expansion and embedded data references."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from svrf_parser import ast, include_resolver
from tests.parser_checks import CrossParserChecks


class IncludeBoundaries(CrossParserChecks):
    def expand(self, src, paths=(), codes=()):
        with patch.object(Path, "resolve", autospec=True, side_effect=lambda p, **kw: p), \
                patch.object(Path, "is_file", autospec=True, return_value=True) as check, \
                patch.object(include_resolver, "read_source_text", return_value="LAYER K 7") as read:
            result = include_resolver.expand_includes(src, "<input>", run_directory=".")
        self.assertEqual([d.code for d in result.diagnostics], ["validation.include." + c for c in codes])
        self.assertEqual([c.args[0] for c in check.call_args_list], list(map(Path, paths)))
        self.assertEqual([c.args[0] for c in read.call_args_list], [str(Path(p)) for p in paths])
        return result.source_map.text

    def check_native_expansion(self, src, child=None, code=None):
        if not os.getenv("SVRF_NATIVE_EXE"):
            return
        with TemporaryDirectory() as tmp:
            if child:
                target = Path(tmp) / child
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(b"LAYER K 7")
            data = self.native(src, "--strict", "--validate", "--diagnostics", "--no-classify-external",
                               "--run-directory", tmp, rc=int(bool(code)))
            self.assertEqual([d["code"] for d in json.loads(data)],
                             ["validation.include." + code] if code else [])

    def test_embedded_heads_across_lines(self):
        prerequisites = {
            "LAYOUT PATH2": "LAYOUT SYSTEM2 GDSII\nLAYOUT PRIMARY2 A\n",
            "LAYOUT PRIMARY2": 'LAYOUT SYSTEM2 GDSII\nLAYOUT PATH2 "db"\n',
        }
        for head in ("LAYOUT PATH", "LAYOUT PRIMARY", "LAYOUT PATH2", "LAYOUT PRIMARY2",
                     "SOURCE PATH", "SOURCE PRIMARY", "DRC RESULTS DATABASE", "DRC SUMMARY REPORT"):
            for gap in ("\n", " // gap\r\n\t", " /* a\rb */\r"):
                with self.subTest(head=head, gap=gap):
                    src = prerequisites.get(head, "") + gap.join(head.lower().split()) + '\n\n  INCLUDE "data"\n'
                    tree, _ = self.trees(src)
                    node, = (n for n in tree.walk() if isinstance(n, ast.Include))
                    self.assertTrue(node.embedded)
                    self.assertEqual(self.expand(src), src)
                    self.check(src)
                    self.check_native_expansion(src)

    def test_comments_preserve_an_empty_argument_slot_only(self):
        for head in ('VARIABLE "a b"', "VARIABLE N::V", "/* gap */layout/**/path", "DRC RESULTS\nDATABASE"):
            with self.subTest(head=head):
                prefix = head + ' /* a\nb */\n// gap\nINCLUDE data\n'
                src = prefix + 'INCLUDE deck\n'
                self.assertEqual(self.expand(src, ["deck"]), prefix + "LAYER K 7\n")
                self.check(prefix + "LAYER K 7\n")
                self.check_native_expansion(src, "deck")

    def test_embedded_and_standalone_inside_block_comment(self):
        prefix = "/*\nLAYOUT\nPATH\nINCLUDE data\n"
        src = prefix + "INCLUDE deck\n*/\nLAYER A 1\n"
        self.assertEqual(self.expand(src, ["deck"]), prefix + "LAYER K 7\n*/\nLAYER A 1\n")
        self.check_native_expansion(src, "deck")

    def test_standalone_includes(self):
        for prefix in ("LAYOUT\nPATH input", "DRC RESULTS DATABASE\noutput", "VARIABLE V 1",
                       'LAYOUT "PATH"', "/* LAYOUT PATH */", "DRC RESULTS\nREPORT",
                       "#PRAGMA ENV LAYOUT PATH", "#DEFINE LAYOUT PATH"):
            with self.subTest(prefix=prefix):
                self.expand(prefix + "\nINCLUDE deck", ["deck"])
        self.expand("LAYOUT\nPATH\n#INCLUDE deck", ["deck"])

    def test_quoted_whitespace_and_escapes(self):
        for head in ("INCLUDE", "#INCLUDE"):
            for raw, path in (('"  lead "', "  lead "), ("'  '", "  "), (r'"a\"b"', 'a"b'),
                              (r"'a\\'", "a\\"), ('"a/*b*/c"', "a/*b*/c")):
                with self.subTest(head=head, raw=raw):
                    self.expand(f"{head} {raw} /* tail */", [path])

    def test_unterminated_and_extra_arguments_never_resolve(self):
        for head in ("INCLUDE", "#INCLUDE"):
            for arg in ('"', "''", "'open", r'"end\"', r"'end\'", r'"end\\\"', '"a" /* gap */ b',
                        'a"open', '${Open', '${}/x', 'a/*open'):
                with self.subTest(head=head, arg=arg):
                    src = f"{head} {arg}\r\nLAYER K 7\n"
                    self.assertEqual(self.expand(src, codes=["invalid_syntax"]), "LAYER K 7\n")
                    self.check_native_expansion(src, code="invalid_syntax")

    def test_invalid_line_does_not_hide_following_include(self):
        src = 'INCLUDE "bad\\\r\n#INCLUDE deck\n'
        self.assertEqual(self.expand(src, ["deck"], ["invalid_syntax"]), "LAYER K 7\n")
        self.check_native_expansion(src, "deck", "invalid_syntax")

    def test_defaults_braces_and_trailing_comments(self):
        with patch.dict(os.environ):
            os.environ.pop("SVRF_TEST_DIR_27", None)
            for kind in ("ENV", "DEFENV"):
                for head in ("INCLUDE", "#INCLUDE"):
                    for arg in ('${SVRF_TEST_DIR_27}/file', '"${SVRF_TEST_DIR_27}/file"'):
                        with self.subTest(kind=kind, head=head, arg=arg):
                            src = (f'#PRAGMA {kind} SVRF_TEST_DIR_27 "  sub" /* tail */\n'
                                   f'{head} {arg}/**/ /* tail */ // end\n')
                            self.expand(src, ["  sub/file"])
                            self.check_native_expansion(src, "  sub/file")
            for value in (r'"open\"', '"sub" /* gap */ extra'):
                src = f'#PRAGMA ENV SVRF_TEST_DIR_27 {value}\nINCLUDE $SVRF_TEST_DIR_27/file'
                self.expand(src, codes=["unresolved_variable"])
