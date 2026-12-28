"""Layer selection, exclusive merge switches and statement ownership."""

import json
import os

from svrf_parser import ast, layout_input_layers, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


MERGE = "LAYOUT MERGE ON INPUT"
TOP = "LAYOUT TOP LAYER"
PREFIX = "semantic.layout_input_layers."
UNDEFINED = "semantic.reference.undefined"
MISSING = "semantic.directive.missing_argument"


class LayoutInputLayersTests(CrossParserChecks):
    def test_heads(self):
        self.assertEqual(layout_input_layers.HEADS, {tuple(h.split()) for h in (MERGE, TOP)})
        for head in (MERGE, TOP):
            for suffix in ("::Saved = COPY 4", " = COPY 4", " { COPY 4 }", "S PickA"):
                with self.subTest(head=head, suffix=suffix):
                    match = match_tokens(list(Lexer(head + suffix).tokens()), 0)
                    self.assertTrue(match is None or match[0].name != head)

    def test_fields_and_spans(self):
        names = (("FoilX", ast.LayerRef("FOILX")), ('"009"', ast.StringLiteral("009")),
                 ('layer::"Top X"', ast.LayerRef("LAYER::Top X")), ("Bank:05", ast.LayerRef("BANK:05")),
                 ('"YES"', ast.StringLiteral("YES")), ("No::PartX", ast.LayerRef("NO::PARTX")))
        numbers = (("0008", ast.NumberLiteral(8)), ("+ /*gap*/ 91", ast.NumberLiteral(91)))
        for head, items in ((MERGE, names + numbers), (TOP, names + (("Yes", ast.LayerRef("YES")),)),
                            (MERGE, (("yEs", ast.GeometryOption("YES", [])),)),
                            (MERGE, (("nO", ast.GeometryOption("NO", [])),))):
            for gap in (" ", " /* s */ ", " // wrap\r\n  "):
                with self.subTest(head=head, gap=gap, count=len(items)):
                    body = gap.join([*head.lower().split(), *(raw for raw, _ in items)])
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                    self.assertIsNone(node.property_block)
                    self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2+len(body), body))
                    contexts = annotate_expression_contexts(tree)
                    pos = 2
                    for (role, arg), (raw, expected) in zip(layout_input_layers.fields(node), items, strict=True):
                        self.assertTrue(arg.structurally_equal(expected))
                        switch = isinstance(expected, ast.GeometryOption)
                        self.assertEqual(role, "literal" if switch else "layer")
                        if not switch:
                            self.assertEqual(contexts.semantic_context_for(arg), "layer")
                        pos = src.index(raw, pos)
                        self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (pos, pos+len(raw), raw))
                        pos += len(raw)

    def test_additive_lists_sets_and_compatibility(self):
        src = (f'{MERGE} SheetX 5 StackX 5 {MERGE} "009" Die::FilmX\n'
               f'{TOP} StackX "009" {TOP} SheetX SheetX Die::FilmX\n'
               'LAYOUT BASE LAYER SheetX\n'
               'LAYER SheetX 5\nLAYER "009" 6\nLAYER StackX SheetX 7\nLAYER Die::FilmX 8')
        tree, _ = self.trees(src)
        self.assertEqual([len(n.arguments) for n in tree.statements[:4]], [4, 2, 2, 3])
        self.check(src)
        for mode in ("YES", "NO"):
            self.check("LAYOUT SYSTEM ASCII\n" + MERGE + " " + mode)

    def test_exact_original_layer_names(self):
        defs = "LAYER FilmX 3\nTmpX = COPY FilmX\nVARIABLE PickX 8\n"
        original = PREFIX + "original_layer"
        for head in (MERGE, TOP):
            for value, code in (("TmpX", original), ('"TmpX"', original), ("PickX", UNDEFINED),
                                ("FilmX::Absent", UNDEFINED), ('"Film*"', UNDEFINED),
                                ('"3"', UNDEFINED), ('"NO"', UNDEFINED)):
                with self.subTest(head=head, value=value):
                    src = defs + head + " FilmX " + value
                    self.check(src, code, value)
                    self.check(src, code, value, strict=False, severity="warning" if code == UNDEFINED else "error")
            src = "#IFDEF DRAWN\nLAYER PartX 8\n#ELSE\nPartX = COPY 9\n#ENDIF\n" + head + " PartX"
            self.check(src, original, "PartX", strict=False, severity="warning")
            self.check(src, original, "PartX")

    def test_numbers(self):
        src = MERGE + " 0 +000005 1048575 6.0 1e2"
        self.trees(src)
        self.check(src)
        for value in ("-1", "- // sign\r\n 2", "1048576", "+1048576", "1.5", "2e-3", "1e-500", "1e500"):
            with self.subTest(value=value):
                self.check(MERGE + " 7 " + value, PREFIX + "layer_number", value)
        for value, site in (("0", "0"), ("-8", "-"), ("+7", "+"), ("002", "002"), ("3.5", "3.5")):
            self.check(TOP + " " + value, "validation.parse_error", site)

    def test_merge_once_if_a_switch_is_used(self):
        code = PREFIX + "duplicate"
        yes, no, layers = (MERGE + " " + field for field in ("YES", "NO", "4 8"))
        for first in (yes, no, layers):
            for second in (yes, no, layers):
                with self.subTest(first=first, second=second):
                    self.check(first + "\n" + second, None if first == second == layers else code, second)
                    self.check(f"#IFDEF MODE\n{first}\n#ELSE\n{second}\n#ENDIF")
        split = f"#IFDEF MODE\n{yes}\n#ELSE\n{layers}\n#ENDIF\n"
        self.check(split + no, code, no, strict=False)
        self.check(split + layers, code, layers, strict=False, severity="warning")
        self.check(split + layers, code, layers)
        self.check(split + "#IFNDEF MODE\n" + layers + "\n#ENDIF")

    def test_wrapped_qualifiers(self):
        for head in (MERGE, TOP):
            for word in ("Layer", "Yes"):
                field = word + ' // wrap\r\n  ::"Leaf X"'
                row = head + " " + field
                tail = "Layer\n::KeptX = COPY 3"
                tree, _ = self.trees(row + "\n" + tail)
                node, kept = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (row, tail))
                arg, = node.arguments
                self.assertIsInstance(arg, ast.LayerRef)
                self.assertEqual((arg.name, arg.source_text), (word.upper() + "::Leaf X", field))

    def test_boundaries(self):
        for head in (MERGE, TOP):
            self.check(head, MISSING, head)
            self.check(head + " LAYER FilmX 8", MISSING, head)
            self.check(head + ' ""', "semantic.directive.invalid_value", '""')
        for row in (TOP + " FilmX", MERGE + " 5", MERGE + " YES"):
            for tail in ("YES = COPY 4", 'layer::"Test X" { COPY 3 }', "LAYER FilmX 6", "COPY 2",
                         "3 AND 4", "(3 OR 4) AND 1", "AND 3 4", TOP + " SheetX", MERGE + " 4"):
                for gap in (" ", " // next\n"):
                    with self.subTest(row=row, gap=gap, tail=tail):
                        tree, _ = self.trees(row + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_recovery(self):
        common = (("FoilX, SheetX", ","), ("(UnitX)", "("), ("[ BadX = 1 ]", "["),
                  ("Layer::Half:", ":"), ('Bank::"Open', '"Open'), ("CoatX*", "*"), ("Part?", "Part?"))
        for head in (MERGE, TOP):
            extra = (("YES 7", "7"), ("5 NO", "NO"), ("NO YES", "YES"), ("+ TailX", "+")) if head == MERGE else (
                ("15 MoreX", "15"),)
            for field, site in common + extra:
                row = head + " " + field
                for gap, tail in ((" ", "NextX = COPY 7"), ("\n", "CheckX::More { COPY 5 }")):
                    if gap == " " and field.endswith('"Open'):
                        continue
                    with self.subTest(row=row, tail=tail):
                        src = row + gap + tail
                        pos = row.rindex(site)
                        self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+len(site))])
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                         [("parser.parse_error", pos, pos+len(site))])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(row))))
                            self.assertEqual((b["type"], offsets(b)), (type(kept).__name__, (len(row+gap), len(src))))
