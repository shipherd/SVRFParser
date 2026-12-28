"""Strict syntax, recovery and guarded dependencies of layout net lists."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import LexerError, ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets


_HEAD = "LAYOUT NET LIST"
_CODE = "semantic.net_list."


class LayoutNetLists(CrossParserChecks):
    def test_ordered_literal_patterns(self):
        fields = ('RaIls_2', 'vDd?', '?CLK?tap', 'X?9?', '!vDd_bad?', '"pin name"', '"LAYOUT"',
                  '"/[a-z/].*/ei"', '"!/EXACT/m"', 'vDd?')
        for gap in (" ", "\r\n", " /* split\n*/ ", " // wrapped\r\n  "):
            with self.subTest(gap=gap):
                src = gap.join(("layOUT", "Net", "lIST", *fields))
                tree, _ = self.trees(src)
                row, = tree.statements
                self.assertIsInstance(row, ast.Directive)
                self.assertEqual((row.keywords, row.source_text), (_HEAD.split(), src))
                cursor = 0
                for arg, literal in zip(row.arguments, fields, strict=True):
                    start = src.index(literal, cursor)
                    cursor = start + len(literal)
                    self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (start, cursor, literal))
                    if literal.startswith('"'):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual(arg.value, literal[1:-1])
                    else:
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, literal)
                self.check(src)

    def test_statement_boundaries(self):
        prefix = "LAYER Base 1\nLAYER Pad 2\n"
        row = _HEAD + ' "MiXeD" ? !bad?'
        for gap in (" ", " // end\r\n"):
            for following in ('LAYOUT SYSTEM GDSII', 'LAYOUT CELL LIST Mixed Leaf',
                              _HEAD + ' Other "&mixed"', 'SOURCE PRIMARY Chip',
                              'LAYER NextLayer 4', 'Out = COPY Base', '"Rule" { COPY Pad }',
                              'COPY Base', 'Base AND Pad', 'VARIABLE Count 1'):
                with self.subTest(gap=gap, following=following):
                    src = prefix + row + gap + following
                    tree, _ = self.trees(src)
                    first, second = tree.statements[2:]
                    self.assertIsInstance(first.arguments[0], ast.StringLiteral)
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual((first.end_offset, second.start_offset), (len(prefix + row), len(prefix + row + gap)))
                    self.check(src)

    def test_required_and_quoted_fields(self):
        for tail, site in (
            ("", ""), ("OnlyName", ""), ('"OnlyName"', ""), ("? wire", "?"),
            ("SetA !", "!"), ("SetA ! wire", "!"), ("SetA /wire", "/"),
            ("SetA !/wire", "!"), ("SetA wire *", "*"), ("SetA wire*", "wire"),
            ("SetA wire >= 3", ">="), ("SetA (wire)", "("), ("SetA wire, next", ","),
            ("SetA [ a = b ]", "["), ("SetA\nLAYER More 7", "LAYER"),
        ):
            with self.subTest(tail=tail):
                src = (_HEAD + " " + tail).rstrip()
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check(src, "validation.parse_error", site)
        for ref in ("&Other", "!&Other"):
            src = _HEAD + " SetA wire " + ref
            with self.assertRaises(LexerError) as caught:
                parse(src, strict=True)
            self.assertEqual(caught.exception.col, src.index("&") + 1)
            if os.getenv("SVRF_NATIVE_EXE"):
                ds = json.loads(self.native(src, "--diagnostics", rc=1))
                self.assertEqual([(d["code"], d["start_offset"]) for d in ds],
                                 [("lexer.unexpected_character", src.index("&"))])

    def test_recovery_keeps_next_statement(self):
        for gap in (" ", "\r\n"):
            for tail, token, following in (
                ("", "SOURCE", "SOURCE PRIMARY Chip"),
                (" SetA", "LAYER", "LAYER Keep 7"),
                ("\n SetA", "Keep", "Keep = COPY Base"),
                (" SetA", "Base", "Base AND Pad"),
                (" SetA /bad", "/", "LAYOUT SYSTEM GDSII"),
                (" SetA wire\n [ bad = mapping ]", "[", _HEAD + " Good wire"),
                (" SetA wire\n !", "!", "Keep { COPY Base }"),
                (" SetA [ bad = mapping", "[", "LAYER Keep 7"),
            ):
                with self.subTest(gap=gap, tail=tail, following=following):
                    bad = _HEAD + tail
                    src = bad + gap + following
                    tree, ds = parse_with_diagnostics(src)
                    error, = ds
                    start = src.index(token)
                    self.assertEqual((error.code, error.start_offset, error.end_offset),
                                     ("parser.parse_error", start, start + len(token)))
                    failed, kept = tree.statements
                    self.assertIsInstance(failed, ast.ErrorNode)
                    self.assertEqual((failed.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in descendants(native)],
                                         [(n["type"], offsets(n)) for n in descendants(tree.to_dict())])

    def test_invalid_names_and_patterns(self):
        for tail, code, site in (
            ("_Bad wire", "name", "_Bad"), ("7Bad wire", "name", "7Bad"),
            ("Bad-Id wire", "name", "Bad-Id"), ('"Bad Id" wire', "name", '"Bad Id"'),
            ('"" wire', "name", '""'), ('SetA ""', "pattern", '""'), ('SetA wire "!"', "pattern", '"!"'),
            ('SetA !wire? other', "first_exclusive", "!wire?"),
            ('SetA "!/x.*/i"', "first_exclusive", '"!/x.*/i"'),
            ('SetA wire "!&9B"', "list_reference", '"!&9B"'),
            ('SetA "&"', "list_reference", '"&"'), ('SetA "&Bad-Id"', "list_reference", '"&Bad-Id"'),
        ):
            with self.subTest(tail=tail):
                src = _HEAD + " " + tail
                self.trees(src)
                self.check(src, _CODE + code, site)

    def test_regex_delimiters_and_flags(self):
        for pattern in ('"/abc"', '"/[a/b]"', '"/[[:alpha:]/]"', '"/[^]/q]/em"', '"/foo/"',
                        '"/foo/b"', '"/foo/ib"', '"/foo/me"', '"!/bar/bm"'):
            src = _HEAD + " SetA Rail " + pattern
            self.trees(src)
            self.check(src)
        for flags in ("ee", "ii", "eb", "be", "im", "mi", "mbe", "E", "b m", "x"):
            pattern = '"!/Wire.*/' + flags + '"'
            self.check(_HEAD + " SetA ? " + pattern, _CODE + "regex_flags", pattern)

    def test_lookup_and_duplicates(self):
        src = ('LAYOUT NET LIST Combined "&PoWeR" "!&gnd"\n'
               'LAYOUT NET LIST "Gnd" gnd?\nLAYOUT NET LIST power vdd?')
        self.trees(src)
        self.check(src)
        self.check('LAYOUT NET LIST "OUTSIDE" "COPY"\nLAYOUT NET LIST N "&outside"')
        self.check(src + '\nLAYOUT NET LIST "POWER" other', _CODE + "duplicate", '"POWER"')
        self.check('LAYOUT CELL LIST Other Leaf\nLAYOUT NET LIST N "&Other"',
                   _CODE + "unknown_net_list", '"&Other"')
        for strict in (True, False):
            severity = "error" if strict else "warning"
            self.check('LAYOUT NET LIST N ? "!&Missing"', _CODE + "unknown_net_list", '"!&Missing"', strict, severity)
            self.check('LAYOUT NET LIST N "&Maybe"\n#IFDEF X\nLAYOUT NET LIST maybe wire\n#ENDIF',
                       _CODE + "conditional_net_list", '"&Maybe"', strict, severity)

    def test_cycles_require_a_reachable_path(self):
        self.check('LAYOUT NET LIST Loop x "!&loop"', _CODE + "cycle", '"!&loop"')
        chain = ('LAYOUT NET LIST A "&B"\nLAYOUT NET LIST B sig "!&C"\n'
                 'LAYOUT NET LIST C "&D"\nLAYOUT NET LIST Observer "&A"\n')
        self.check(chain + 'LAYOUT NET LIST D net?')
        src = chain + 'LAYOUT NET LIST D "&a"'
        self.check_diagnostics(src, [(_CODE + "cycle", "error", src.index(site), src.index(site) + len(site))
                                     for site in ('"&B"', '"!&C"', '"&D"', '"&a"')])
        # Opposite arms of the same predicate cannot complete this loop.
        self.check('#IFDEF X\nLAYOUT NET LIST A "&B"\n#ELSE\nLAYOUT NET LIST a wire\n#ENDIF\n'
                   'LAYOUT NET LIST B "&C"\n#IFNDEF X\nLAYOUT NET LIST C "&A"\n'
                   '#ELSE\nLAYOUT NET LIST c other\n#ENDIF')

    def test_single_site_with_two_cyclic_targets(self):
        src = ('LAYOUT NET LIST A "&B"\n#IFDEF X\nLAYOUT NET LIST B "&A"\n'
               '#ELSE\nLAYOUT NET LIST b "&a"\n#ENDIF')
        self.check_diagnostics(src, [(_CODE + "cycle", "error", src.index(site), src.index(site) + len(site))
                                     for site in ('"&B"', '"&A"', '"&a"')])
