"""Original-layer and cell exclusions, including statement ownership."""

import json
import os

from svrf_parser import ast, input_exclusions, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "EXCLUDE CELL"
LAYERS = ("EXCLUDE ACUTE", "EXCLUDE ANGLED", "EXCLUDE OFFGRID", "EXCLUDE SKEW")
ORIGINAL = "semantic.input_exclusions.original_layer"
FORMAT = "semantic.input_exclusions.layout"
UNDEFINED = "semantic.reference.undefined"
MISSING = "semantic.directive.missing_argument"


class InputExclusionsTests(CrossParserChecks):
    def test_typed_names_and_spans(self):
        layers = (("FilmX", ast.LayerRef("FILMX")), ('"006"', ast.StringLiteral("006")),
                  ('layer::"Side B"', ast.LayerRef("LAYER::Side B")), ("Chip:04", ast.LayerRef("CHIP:04")))
        cells = (("LeafX", ast.TraceName("LeafX")), ('"*a*B*"', ast.StringLiteral("*a*B*")),
                 ('"LAYOUT"', ast.StringLiteral("LAYOUT")), ('Layer::"Row B"', ast.TraceName('Layer::"Row B"')),
                 ("Core:02", ast.TraceName("Core:02")))
        for head in (*LAYERS, CELL):
            items = cells if head == CELL else layers
            for gap in (" ", " // wrap\r\n  ", " /* note */ "):
                with self.subTest(head=head, gap=gap):
                    body = gap.join([*head.lower().split(), *(raw for raw, _ in items)])
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                    self.assertIsNone(node.property_block)
                    self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2+len(body), body))
                    role = "literal" if head == CELL else "layer"
                    self.assertEqual(list(input_exclusions.fields(node)), [(role, a) for a in node.arguments])
                    for arg, (raw, expected) in zip(node.arguments, items, strict=True):
                        self.assertTrue(arg.structurally_equal(expected))
                        pos = src.index(raw)
                        self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (pos, pos+len(raw), raw))

    def test_additive_lists_and_original_sets(self):
        src = ('VARIABLE PickX "Unit*"\n'
               'EXCLUDE CELL PickX "U*it*" "*" EXCLUDE CELL PickX UnitZ\n'
               'EXCLUDE ACUTE SheetX SheetX "006" EXCLUDE ACUTE Chip::Foil\n'
               'EXCLUDE ANGLED SheetX EXCLUDE OFFGRID Chip::Foil EXCLUDE SKEW "006"\n'
               'LAYER SheetX 13 14\nLAYER "006" 15\nLAYER Chip::Foil 16')
        tree, _ = self.trees(src)
        rows = tree.statements[1:8]
        self.assertEqual([" ".join(n.keywords) for n in rows], [CELL, CELL, LAYERS[0], *LAYERS])
        self.assertEqual([len(n.arguments) for n in rows], [3, 2, 3, 1, 1, 1, 1])
        self.check(src)

    def test_cell_literals_and_string_variables(self):
        names = ("009", "Block-K", "UnitX/SubY", "$PickX", "${PickX}")
        src = "EXCLUDE CELL " + " ".join(names)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertTrue(all(isinstance(a, ast.TraceName) for a in node.arguments))
        self.assertEqual(tuple(a.name for a in node.arguments), names)
        self.check(src)

    def test_wrapped_qualified_names(self):
        raw = 'Layer // continued\r\n  ::"Leaf X"'
        tail = "Layer\n::KeepX = COPY 3"
        for head, expected in ((CELL, ast.TraceName('Layer::"Leaf X"')), (LAYERS[0], ast.LayerRef("LAYER::Leaf X"))):
            with self.subTest(head=head):
                row = head + " " + raw
                tree, _ = self.trees(row + "\n" + tail)
                directive, assignment = tree.statements
                self.assertEqual((directive.source_text, assignment.source_text), (row, tail))
                arg, = directive.arguments
                self.assertTrue(arg.structurally_equal(expected))
                self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (len(head)+1, len(row), raw))

    def test_only_exact_original_layers_resolve(self):
        defs = "LAYER FilmX 3\nTmpX = COPY FilmX\nVARIABLE PickX 8\n"
        for head in LAYERS:
            for name, code in (("TmpX", ORIGINAL), ('"TmpX"', ORIGINAL), ("PickX", UNDEFINED),
                               ("Missing::Film", UNDEFINED), ('"Film*"', UNDEFINED), ('"3"', UNDEFINED)):
                with self.subTest(head=head, name=name):
                    src = defs + CELL + " " + name + "\n" + head + " FilmX " + name
                    self.check(src, code, name)
                    self.check(src, code, name, strict=False, severity="error" if code == ORIGINAL else "warning")
        src = "#IFDEF SwitchX\nLAYER PartX 8\n#ELSE\nPartX = COPY 9\n#ENDIF\nEXCLUDE SKEW PartX"
        self.check(src, ORIGINAL, "PartX", strict=False, severity="warning")
        self.check(src, ORIGINAL, "PartX")

    def test_layout_format(self):
        row = 'EXCLUDE CELL "Unit*"'
        for fmt in ("ASCII", "SPICE"):
            setting = "LAYOUT SYSTEM " + fmt
            for src in (setting + "\n" + row, row + "\n" + setting):
                with self.subTest(fmt=fmt, first=src.startswith(row)):
                    self.check(src, FORMAT, row, strict=False)
            self.check(setting + "\nLAYER TrackX 9\nEXCLUDE OFFGRID TrackX")
            self.check("#IFDEF ModeX\n" + setting + "\n#ELSE\n" + row + "\n#ENDIF")
        self.check("LAYOUT SYSTEM GDSII\n" + row)
        conditional = "#IFDEF ModeX\nLAYOUT SYSTEM ASCII\n#ELSE\nLAYOUT SYSTEM OASIS\n#ENDIF\n" + row
        self.check(conditional, FORMAT, row, strict=False, severity="warning")
        self.check(conditional, FORMAT, row)
        self.check(conditional.replace("OASIS", "SPICE"), FORMAT, row, strict=False)

    def test_local_modifiers(self):
        src = ("LAYER CoatX 11\nLAYER MaskX 12\n"
               "OutX = DFM CRITICAL AREA CoatX SHORT S 2 EXCLUDE EDGE MaskX EXCLUDE ANGLED CoatX\n"
               "PATHCHK POWER EXCLUDE SUPPLY EXCLUDE UNUSED\n"
               "PEX EXTRACT EXCLUDE NetX EXCLUDE CELL BlockX")
        tree, _ = self.trees(src)
        area, layer, path, nets, cell = tree.statements[2:]
        self.assertEqual(area.expression.modifiers[-1].kind, "EXCLUDE EDGE")
        self.assertEqual(layer.keywords, LAYERS[1].split())
        self.assertEqual([opt.kind for opt in path.modifiers], ["EXCLUDE SUPPLY", "EXCLUDE UNUSED"])
        self.assertEqual(nets.keywords, ["PEX", "EXTRACT", "EXCLUDE"])
        self.assertEqual(cell.keywords, CELL.split())
        self.check(src)

    def test_statement_boundaries(self):
        for head in (CELL, LAYERS[2]):
            for tail in ("out::Next = COPY 1", 'layer::"Next Check" { COPY 3 }', "LAYER FilmX 6",
                         "WireX AND WireY", "(WireX OR WireY) AND 1", "AND WireX WireY",
                         "COPY 2", 'EXCLUDE CELL "Unit*"', "EXCLUDE SKEW CoatX"):
                for gap in (" ", " // tail\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        row = head + " FirstX"
                        tree, _ = self.trees(row + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_missing_and_empty(self):
        for head in (*LAYERS, CELL):
            with self.subTest(head=head):
                self.check(head, MISSING, head)
                self.check(head + " LAYER FilmX 3", MISSING, head)
                self.check(head + ' ""', "semantic.directive.invalid_value", '""')
                if head != CELL:
                    for text, site in (("0", "0"), ("002", "002"), ("-7", "-"), ("+8", "+"),
                                       ("1.5", "1.5"), ("2e3", "2e3")):
                        self.check(head + " " + text, "validation.parse_error", site)

    def test_recovery(self):
        cases = (("TopX, SubX", ","), ("(UnitX)", "("), ("[ BadX = 1 ]", "["),
                 ("Layer::Half:", ":"), ('BoxX::"Open', '"Open'), ("*SubX", "*"),
                 ("BlockX*", "*"), ("BlockX*UnitX", "*"))
        for head in (CELL, LAYERS[0]):
            extra = (("$", "$"), ("${PickX", "$")) if head == CELL else (("19 OtherX", "19"),)
            for field, site in cases + extra:
                row = head + " FirstX " + field
                for gap, tail in ((" ", "NextX = COPY 7"), ("\n", "CheckX::More { COPY 5 }")):
                    if gap == " " and field.endswith('"Open'):
                        continue
                    with self.subTest(row=row, tail=tail):
                        src = row + gap + tail
                        pos = row.rindex(site)
                        self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+len(site))])
                        tree, ds = parse_with_diagnostics(src)
                        d, = ds
                        self.assertEqual((d.code, d.start_offset, d.end_offset),
                                         ("parser.parse_error", pos, pos+len(site)))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(row))))
                            self.assertEqual((b["type"], offsets(b)), (type(kept).__name__, (len(row+gap), len(src))))
