"""PEX character-list literals, option ownership and diagnostics."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


ESCAPE = "PEX NETLIST ESCAPE CHARACTERS"
MAP = "PEX NETLIST CHARACTER MAP"


class PexEscapeTests(CrossParserChecks):
    def test_quoted_characters_and_standard_escapes(self):
        for head in (ESCAPE, MAP, MAP + " REMOVE"):
            for raw, value in ((r'"MiX\:~\!?"', r"MiX\:~\!?"), (r'"q\\:Z\"x"', 'q\\:Z"x'),
                               (r'"\\\?\n\r\t"', "\\\\?\n\r\t"), ('"A\\\r\nx"', "A\nx"), ('"OFF"', "OFF"),
                               ('"NONE"', "NONE"), ('"REMOVE"', "REMOVE")):
                with self.subTest(head=head, raw=raw):
                    src = head.lower() + " // wrap\r\n  " + raw
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split()[:4], src))
                    arg, = node.arguments
                    if head.endswith("REMOVE"):
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.start_offset, arg.end_offset),
                                         ("REMOVE", src.index("remove"), len(src)))
                        arg, = arg.arguments
                    self.assertIsInstance(arg, ast.StringLiteral)
                    self.assertEqual((arg.value, arg.source_text), (value, raw))
                    self.assertEqual((arg.start_offset, arg.end_offset), (len(src)-len(raw), len(src)))

    def test_wrapped_map_and_removal_preserve_spaces_and_odd_tail(self):
        gap = " // wrap\r\n "
        pairs, remove = '"aA b B c"', r'"j \:K"'
        src = gap.join([*MAP.lower().split(), pairs, "rEMovE", remove])
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertEqual((node.keywords, node.start_offset, node.end_offset), (MAP.split(), 0, len(src)))
        mapped, option = node.arguments
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.source_text), ("REMOVE", "rEMovE"+gap+remove))
        removed, = option.arguments
        for item, raw in ((mapped, pairs), (removed, remove)):
            self.assertIsInstance(item, ast.StringLiteral)
            self.assertEqual((item.value, item.source_text), (raw[1:-1], raw))
            self.assertEqual((item.start_offset, item.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_mixed_case_switches_and_repeated_heads(self):
        rows = [ESCAPE + " OfF", MAP + " nOnE", ESCAPE + " 'u!'", MAP + ' "cD"']
        src = " ".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        for node, row in zip(tree.statements, rows, strict=True):
            self.assertEqual(node.source_text, row)
            arg, = node.arguments
            raw = row.split()[-1]
            if raw.isalpha():
                self.assertIsInstance(arg, ast.GeometryOption)
                self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))
            else:
                self.assertIsInstance(arg, ast.StringLiteral)
                self.assertEqual(arg.value, raw[1:-1])
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_false_prefixes_and_netlist_paths(self):
        for suffix in ("ESCAPE CHARACTER", "CHARACTER MAPPING", 'ESCAPE "CHARACTERS"', '"CHARACTER" MAP'):
            cmd, _ = match_tokens(list(Lexer("PEX NETLIST " + suffix).tokens()), 0)
            self.assertEqual(cmd.name, "PEX NETLIST")
        for path in ("Escape/Job.Run", "Character::Out", "Character.dat", "Escape"):
            src = f"PEX NETLIST {path} HSPICE LAYOUTNAMES"
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertEqual(node.keywords, ["PEX", "NETLIST"])
            self.assertEqual((node.arguments[0].name, node.arguments[0].source_text), (path, path))

    def test_missing_and_empty_fields(self):
        for head in (ESCAPE, MAP):
            self.trees(head)
            self.check(head, "semantic.directive.missing_argument", head)
        for head, tail, site in ((ESCAPE, "''", "''"), (MAP, '""', '""'), (MAP, 'REMOVE "   "', '"   "'),
                                 (MAP, '"xY" REMOVE ""', '""')):
            src = head + " " + tail
            self.trees(src)
            self.check(src, "semantic.directive.invalid_value", site)

    def test_adjacent_statements(self):
        prefix = "LAYER Metal 1\nLAYER Via 2\n"
        for row in (ESCAPE, MAP, ESCAPE + " OFF", MAP + ' "xy"', MAP + ' REMOVE "r"'):
            for following in ("Off = COPY Metal", "NONE { COPY Metal }", "REMOVE = COPY Metal", "REMOVE::Keep = COPY Metal",
                              '"Guard" { COPY Via }', "Metal AND Via", "(Metal) AND Via", "LAYER Keep 3"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = prefix + row + gap + following
                        tree, _ = self.trees(src)
                        self.check(src, "semantic.directive.missing_argument" if row in (ESCAPE, MAP) else None, row)
                        left, right = tree.statements[2:]
                        self.assertEqual((left.source_text, right.source_text), (row, following))

    def test_malformed_and_recovery(self):
        for head, tail, site in (
            (ESCAPE, "ON", "ON"), (ESCAPE, "OFF::Tag", "OFF"), (ESCAPE, 'OFF "x"', '"x"'),
            (ESCAPE, '"Ab" [test=4]', "["), (ESCAPE, '"Ab" REMOVE "X"', "REMOVE"),
            (MAP, "OFF", "OFF"), (MAP, "REMOVE::Tag", "REMOVE"), (MAP, "'AB'", "'AB'"),
            (MAP, "REMOVE 'x'", "'x'"), (MAP, 'NONE REMOVE "x"', "REMOVE"), (MAP, 'NONE "x"', '"x"'),
            (MAP, 'REMOVE "a" REMOVE "b"', "REMOVE"), (MAP, '"ab"\n"cd"', '"cd"'),
            (MAP, '"ab" REMOVE 3', "3"), (MAP, '"ab" REMOVE', "LAYER"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    bad = head + " " + tail
                    src = bad + gap + "LAYER Keep 7"
                    self.check(src, "validation.parse_error", site)
                    tree, _ = parse_with_diagnostics(src)
                    roots = [tree.to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(src, "--ast", "--spans")))
                    for root in roots:
                        error, kept = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((kept["type"], offsets(kept)), ("LayerDef", (len(bad+gap), len(src))))
        for head, raw in ((ESCAPE, '"Open'), (MAP, r'"X\"'), (MAP + " REMOVE", '"')):
            self.check(head + " " + raw, "validation.parse_error", raw)
        self.check(MAP + " REMOVE", "validation.parse_error", "")
