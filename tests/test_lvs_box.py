"""Box pin lists and explicit HCELL correspondences in both parsers."""

from itertools import permutations
import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_CONFLICT = "semantic.hcell.many_to_many"
_PEEK = "LVS BOX PEEK LAYER"
_TRANSFORM = "semantic.lvs_box.transform_layout"


class LvsBoxTests(CrossParserChecks):
    def test_ordered_fields_and_locations(self):
        for gap in (" ", " // wrap\r\n", " /* comment\n */ "):
            with self.subTest(gap=gap):
                parts = ("lvs", "box", "Black", "layout", "ONLY", "transform", "Source",
                         "ChipA", "(", "PadA", '"Pad B"', ")", "(", "Ref1", "Ref2", ")", '"Chip B"')
                box = gap.join(parts)
                pair = gap.join(("hcell", "ChipA", '"Chip B"'))
                src = box + "\n" + pair
                tree, _ = self.trees(src)
                self.check(src, _TRANSFORM, box)
                first, second = tree.statements
                self.assertEqual((first.keywords, second.keywords), (["LVS", "BOX"], ["HCELL"]))
                self.assertEqual((first.source_text, second.source_text), (box, pair))
                black, layout, source, cell, group, other, quoted = first.arguments
                for field, kind, words in ((black, "BLACK", parts[2:3]), (layout, "LAYOUT ONLY", parts[3:5]),
                                           (source, "TRANSFORM SOURCE", parts[5:7])):
                    self.assertIsInstance(field, ast.GeometryOption)
                    self.assertEqual((field.kind, field.arguments, field.source_text), (kind, [], gap.join(words)))
                for field, words in ((group, parts[8:12]), (other, parts[12:16])):
                    self.assertIsInstance(field, ast.PercGroup)
                    self.assertEqual(field.source_text, gap.join(words))
                    self.assertEqual([p.source_text for p in field.items], list(words[1:3]))
                self.assertEqual((group.items[0].name, group.items[1].value), ("PadA", "Pad B"))
                for left, right in ((cell, quoted), second.arguments):
                    self.assertIsInstance(left, ast.TraceName)
                    self.assertIsInstance(right, ast.StringLiteral)
                    self.assertEqual((left.name, right.value), ("ChipA", "Chip B"))

    def test_postfix_qualifiers_and_following_statements(self):
        for tail, kind in (("LAYOUT", "LAYOUT"), ("SOURCE TRANSFORM", "SOURCE TRANSFORM")):
            src = "LVS BOX First Second " + tail
            tree, _ = self.trees(src)
            first, second, side = tree.statements[0].arguments
            self.assertEqual((first.name, second.name, side.kind), ("First", "Second", kind))
        for following in ("LAYOUT PRIMARY Top", "SOURCE SYSTEM SPICE", "HCELL X Y", "LVS BOX CUT EXTENT YES",
                          "LVS BOX PEEK LAYER Metal", "Other = COPY Metal", "CheckOne { COPY Metal }",
                          "Metal AND Wire", "COPY Metal"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    row = "LVS BOX Core (A B) (C D) Last"
                    tree, _ = self.trees(row + gap + following)
                    box, after = tree.statements
                    self.assertEqual((box.source_text, after.source_text), (row, following))
                    self.assertEqual(box.arguments[-1].name, "Last")

    def test_qualified_names_and_option_boundaries(self):
        for gap in (" ", " // wrap\n"):
            with self.subTest(gap=gap):
                box = gap.join(("LVS BOX", "SOURCE", "Primary::Unit", "(Pad:0", "Pad:1)", "Layout::Unit"))
                pair = gap.join(("HCELL", "Layout::Unit", "Source::Unit"))
                src = box + gap + pair + gap + "SOURCE PRIMARY Root"
                tree, _ = self.trees(src)
                first, second, following = tree.statements
                self.assertEqual((first.source_text, second.source_text), (box, pair))
                side, cell, group, last = first.arguments
                self.assertEqual((side.kind, cell.name, last.name), ("SOURCE", "Primary::Unit", "Layout::Unit"))
                self.assertEqual([p.name for p in group.items], ["Pad:0", "Pad:1"])
                self.assertEqual([p.name for p in second.arguments], ["Layout::Unit", "Source::Unit"])
                self.assertEqual(following.source_text, "SOURCE PRIMARY Root")

    def test_following_operations_keep_their_operands(self):
        for row in ("HCELL A B", "LVS BOX Chip (A B)", "LVS BOX Chip SOURCE TRANSFORM"):
            for following in ('"Metal" AND Wire', "(Metal AND Wire) OR Feed", "COPY Metal"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        self.assertEqual([s.source_text for s in tree.statements], [row, following])

    def test_invalid_fields(self):
        for src, site in (
            ("HCELL", ""), ("HCELL A", ""), ("HCELL A B C", "C"), ('HCELL "" B', '""'),
            ('HCELL A B\n"Extra"', '"Extra"'), ("HCELL A B\nThird", "Third"),
            ("LVS BOX Chip SOURCE TRANSFORM\nExtra", "Extra"), ("LVS BOX Chip\n3", "3"),
            ('LVS BOX Chip\n""', '""'), ('LVS BOX Chip (Left"Right")', '"Right"'),
            ('LVS BOX Chip ("Left""Right")', '"Right"'),
            ("LVS BOX", ""), ("LVS BOX BLACK", ""), ("LVS BOX ONLY Core", "ONLY"),
            ("LVS BOX TRANSFORM Core", "Core"), ("LVS BOX SOURCE LAYOUT Core", "LAYOUT"),
            ("LVS BOX (Left Right)", "("), ("LVS BOX Core ()", ")"), ("LVS BOX Core (Left)", ")"),
            ("LVS BOX Core (Left Right", ""), ("LVS BOX Core (Left, Right)", ","),
            ("LVS BOX Core (Left (Mid Right))", "("), ("LVS BOX Core (Left Right))", ")"),
        ):
            with self.subTest(src=src):
                self.check(src, "validation.parse_error", site)

    def test_peek_layer_list_and_contexts(self):
        self.check(_PEEK, "validation.parse_error", "")
        row = _PEEK + ' Metal 0\n  "Bridge" 1048575'
        src = 'LAYER Metal 4\nLAYER Bridge 6\n' + row + '\nHCELL ChipA ChipB'
        tree, _ = self.trees(src)
        self.check(src)
        peek, pair = tree.statements[-2:]
        self.assertEqual((peek.keywords, peek.source_text, pair.keywords), (_PEEK.split(), row, ["HCELL"]))
        roles = annotate_expression_contexts(tree)
        expected = ((ast.LayerRef, "Metal"), (ast.NumberLiteral, "0"),
                    (ast.StringLiteral, '"Bridge"'), (ast.NumberLiteral, "1048575"))
        for field, (kind, token) in zip(peek.arguments, expected, strict=True):
            self.assertIsInstance(field, kind)
            start = src.index(token, peek.start_offset)
            self.assertEqual((field.start_offset, field.end_offset), (start, start + len(token)))
            self.assertEqual(roles.semantic_context_for(field), "layer")

    def test_peek_original_operands(self):
        prefix = "LAYER Feed 7\nLAYER CutA 9\nShapeA = COPY Feed\n" + _PEEK + " Feed "
        for operand in ("-1", "0.5", "1048576"):
            with self.subTest(operand=operand):
                self.check(prefix + operand, "semantic.lvs_box.layer_number", operand, strict=False)
        for operand in ("ShapeA", '"ShapeA"', "(Feed OR CutA)"):
            with self.subTest(operand=operand):
                self.check(prefix + operand, "semantic.lvs_box.original_layer", operand)
        for operand in ("Missing", '"7"'):
            with self.subTest(operand=operand):
                self.check(prefix + operand, "semantic.reference.undefined", operand, strict=False, severity="warning")
                self.check(prefix + operand, "semantic.reference.undefined", operand)
        self.check(_PEEK + " Later\nLAYER Later 7")
        self.check("VARIABLE Choice 9\n" + _PEEK + ' Choice "Choice" $Choice')

    def test_peek_conditional_origin(self):
        definitions = "LAYER Feed 7\n#IFDEF ALT\nMixed = COPY Feed\n#ELSE\nLAYER Mixed 8\n#ENDIF\n"
        row = _PEEK + " Mixed"
        code = "semantic.lvs_box.original_layer"
        self.check(definitions + row, code, "Mixed", strict=False, severity="warning")
        self.check(definitions + row, code, "Mixed")
        self.check(definitions + "#IFDEF ALT\n" + row + "\n#ENDIF", code, "Mixed", strict=False)
        self.check(definitions + "#IFNDEF ALT\n" + row + "\n#ENDIF")

    def test_recovery_stops_at_next_declaration(self):
        for bad, following in (("HCELL Chip", "LAYOUT PRIMARY Top"), ("LVS BOX BLACK", "SOURCE PRIMARY Top"),
                               ("LVS BOX CellA (PinA PinB", "LAYER Keep 4"),
                               ("LVS BOX CellA (PinA)", "HCELL MacroA MacroB"),
                               ("LVS BOX CellA (PinA", "Kept = COPY Entry")):
            with self.subTest(bad=bad):
                src = bad + "\n" + following
                tree, ds = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (bad, following))
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                if os.getenv("SVRF_NATIVE_EXE"):
                    root = json.loads(self.native(src, "--ast", "--spans"))
                    self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                     [("ErrorNode", (0, len(bad))), (type(kept).__name__, (len(bad)+1, len(src)))])

    def test_pin_ownership_and_wildcards(self):
        self.check('LVS BOX CellA (Left Right) CellB (Left Right)')
        self.check('LVS BOX CellA (Left Right) ("Left" TopPin)', "semantic.lvs_box.duplicate_pin", '"Left"')
        self.check('HCELL "Row*" "Bit*"')
        self.check('HCELL "Row*" "Bit**"', "semantic.hcell.wildcard_count", '"Bit**"')
        self.check('HCELL "Row*" BitA\nHCELL "Row*" BitB\nHCELL Other BitA')

    def test_hcell_conflict_in_any_order(self):
        rows = ("HCELL ChipA SrcA", 'HCELL "ChipA" SrcB', "HCELL ChipB SrcA")
        for order in permutations(rows):
            with self.subTest(order=order):
                self.check("\n".join(order[:2]))
                self.check("\n".join(order), _CONFLICT, order[-1])
        self.check("\n".join((rows[0], rows[1], rows[0], "HCELL ChipB SrcC", "HCELL ChipC SrcC")))

    def test_hcell_case_and_branches(self):
        last = "HCELL ChipB SrcA"
        mixed = "HCELL ChipA SrcA\nHCELL chipa SrcB\n" + last
        self.check(mixed, _CONFLICT, last)
        self.check(mixed + "\nLVS COMPARE CASE YES")
        self.check(mixed + "\nLVS COMPARE CASE TYPES")
        self.check(mixed + "\nLVS COMPARE CASE NAMES", _CONFLICT, last)
        case = "\n#IFDEF SENSITIVE\nLVS COMPARE CASE YES\n#ENDIF"
        self.check(mixed + case, _CONFLICT, last, strict=False, severity="warning")
        self.check(mixed.replace("chipa", "ChipA") + case, _CONFLICT, last, strict=False)
        self.check("#IFDEF PICK\nHCELL ChipA SrcA\n#ELSE\nHCELL ChipA SrcB\n#ENDIF\n" + last)
        maybe = "HCELL ChipA SrcA\n#IFDEF PICK\nHCELL ChipA SrcB\n#ENDIF\n" + last
        self.check(maybe, _CONFLICT, last, strict=False, severity="warning")
        self.check(maybe, _CONFLICT, last)
        definite = "HCELL ChipA SrcA\n#IFDEF PICK\nHCELL ChipA SrcB\n#ELSE\nHCELL ChipA SrcC\n#ENDIF\n" + last
        self.check(definite, _CONFLICT, last, strict=False)

    def test_transform_layout(self):
        pair = "HCELL UnitA UnitA"
        combined = "LVS BOX LAYOUT TRANSFORM SOURCE UnitA"
        self.check(combined, _TRANSFORM, combined)
        for row in ("LVS BOX TRANSFORM SOURCE UnitA", "LVS BOX UnitA SOURCE TRANSFORM"):
            self.check(row, _TRANSFORM, "UnitA")
            self.check(row + "\nLVS BOX LAYOUT UnitA")
            self.check(pair + "\n" + row, _TRANSFORM, "UnitA")
            for layout in ('LVS BOX LAYOUT "UnitA"', 'LVS BOX "Unit*" LAYOUT'):
                for order in permutations((row, layout, pair)):
                    self.check("\n".join(order))
            self.check(pair + "\n#IFDEF FEATURE\nLVS BOX LAYOUT UnitA\n#ELSE\n" + row + "\n#ENDIF",
                       _TRANSFORM, "UnitA")
        self.check('LVS BOX TRANSFORM SOURCE "Unit*"\n' + pair)
        self.check("LVS BOX SOURCE UnitA\nLVS BOX LAYOUT UnitB\n" + pair)

    def test_hcell_exclusions(self):
        last = "HCELL UnitB SrcA"
        rows = "HCELL UnitA SrcA\nHCELL UnitA SrcB\n" + last
        for cell in ("UnitA", "srcb", '"UnitB"', '"Src*"'):
            exclusion = "LVS EXCLUDE HCELL " + cell
            self.check(rows + "\n" + exclusion)
            self.check(exclusion + "\n" + rows)
        self.check(rows + "\nLVS EXCLUDE HCELL Other", _CONFLICT, last)
        sensitive = "LVS COMPARE CASE TYPES\n" + rows
        self.check(sensitive + "\nLVS EXCLUDE HCELL Other SrcB")
        self.check(sensitive + "\nLVS EXCLUDE HCELL Other srcb", _CONFLICT, last)
        self.check(sensitive + '\nLVS EXCLUDE HCELL "Unit*"')
        self.check(sensitive + '\nLVS EXCLUDE HCELL "unit*"', _CONFLICT, last)
        self.check("#IFDEF FLAG\n" + rows + "\nLVS EXCLUDE HCELL SrcB\n#ENDIF")
        maybe = rows + "\n#IFDEF FLAG\nLVS EXCLUDE HCELL SrcB\n#ENDIF"
        self.check(maybe, _CONFLICT, last, strict=False, severity="warning")
        self.check(maybe + "\n#IFNDEF FLAG\nLVS EXCLUDE HCELL UnitB\n#ENDIF")
