"""Base cells are literal selectors; base layers are named original inputs."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "LAYOUT BASE CELL"
LAYER = "LAYOUT BASE LAYER"
ORIGINAL = "semantic.layout_base.original_layer"


class LayoutBaseTests(CrossParserChecks):
    def test_names_and_spans(self):
        cases = {
            CELL: (
                ("UpperUnit", ast.TraceName("UpperUnit")),
                ("block-2.Unit", ast.TraceName("block-2.Unit")),
                ("sub/LeafA", ast.TraceName("sub/LeafA")),
                ("$CellTag", ast.TraceName("$CellTag")),
                ('"Bank*Row*"', ast.StringLiteral("Bank*Row*")),
                ('"LAYOUT"', ast.StringLiteral("LAYOUT")),
            ),
            LAYER: (
                ("TraceA", ast.LayerRef("TRACEA")),
                ('"Gate Sheet"', ast.StringLiteral("Gate Sheet")),
                ("layout::pad", ast.LayerRef("LAYOUT::PAD")),
                ('deck:"Side A"', ast.LayerRef("DECK:Side A")),
            ),
        }
        for head, fields in cases.items():
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(head=head, gap=gap):
                    body = gap.join([*head.lower().split(), *(raw for raw, _ in fields)])
                    src = "  " + body + " // done"
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
                        self.assertTrue(arg.structurally_equal(expected))
                        self.assertEqual(arg.source_text, raw)
                        start = src.index(raw)
                        self.assertEqual((arg.start_offset, arg.end_offset), (start, start + len(raw)))
                    if head == CELL:
                        self.check(src)

    def test_repeated_lists_and_forward_references(self):
        src = ('VARIABLE TargetName "CoreX"\n'
               f'{CELL} TargetName BufferX "Core*" {LAYER} RailA "Outer Ring"\n'
               f'{CELL} BufferX "*" {LAYER} RailA die::track\n'
               'LAYER RailA 43\nLAYER "Outer Ring" 44\nLAYER die::track 45')
        tree, _ = self.trees(src)
        self.assertEqual([(n.keywords, len(n.arguments)) for n in tree.statements[1:5]],
                         [(CELL.split(), 3), (LAYER.split(), 2), (CELL.split(), 2), (LAYER.split(), 2)])
        self.check(src)

    def test_only_base_layers_resolve(self):
        prefix = "LAYER RailA 3\nTempA = COPY RailA\nVARIABLE ScaleA 7\n"
        for field, code in (("TempA", ORIGINAL), ('"TempA"', ORIGINAL),
                            ("ScaleA", "semantic.reference.undefined"),
                            ("die::AbsentA", "semantic.reference.undefined"),
                            ('"Absent Sheet"', "semantic.reference.undefined"),
                            ('"Rail*"', "semantic.reference.undefined")):
            with self.subTest(field=field):
                src = prefix + f"{CELL} {field}\n{LAYER} RailA\n  {field}"
                self.trees(src)
                self.check(src, code, field)
        src = "#IFDEF DRAWN\nLAYER PlateA 17\n#ELSE\nPlateA = COPY 4\n#ENDIF\n" + LAYER + " PlateA"
        self.check(src, ORIGINAL, "PlateA", strict=False, severity="warning")
        self.check(src, ORIGINAL, "PlateA")

    def test_empty_names_and_missing_lists(self):
        for head in (CELL, LAYER):
            self.check(head + ' ""', "semantic.directive.invalid_value", '""')
            self.check(head, "semantic.directive.missing_argument", head)
            self.check(head + " LAYER PanelA 6", "semantic.directive.missing_argument", head)

    def test_false_prefixes(self):
        for head in (CELL, LAYER):
            src = head + "S UpperA"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual(node.keywords + node.arguments, src.upper().split())
            self.check(src)
            for tail in (" = COPY 2", " { COPY 1 }", "::PartA = COPY 2", ":CheckA { COPY 1 }"):
                for gap in (" ", "\n"):
                    following = head.split()[-1] + tail
                    with self.subTest(following=following, gap=gap):
                        tree, _ = self.trees("LAYOUT BASE" + gap + following)
                        base, kept = tree.statements
                        self.assertEqual((base.keywords, base.arguments), (["LAYOUT", "BASE"], []))
                        self.assertEqual((base.source_text, kept.source_text), ("LAYOUT BASE", following))

    def test_adjacent_statements(self):
        for head in (CELL, LAYER):
            for suffix in ("", " GoodA"):
                for tail in ("QueueA = COPY 1", "setA::NewB = COPY 2", '"Check A" { COPY 3 }',
                             "layer::audit { COPY 5 }", "LAYER TopZ 7", "LAYOUT PRIMARY Nest",
                             "1 AND 2", "(3 OR 4) AND 5", "COPY 1", CELL + ' "Cache*"'):
                    for gap in (" ", "\n"):
                        body = head + suffix
                        with self.subTest(body=body, tail=tail, gap=gap):
                            tree, _ = self.trees(body + gap + tail)
                            first, kept = tree.statements
                            self.assertEqual((first.source_text, kept.source_text), (body, tail))

    def test_bad_fields_leave_next_definition(self):
        common = (("RowA, RowB", ","), ("(RowA)", "("), ("RowA [ key = 4 ]", "["),
                  ("bank::", "::"), ('"Unclosed', '"Unclosed'), ("Part*A", "*"))
        for head in (CELL, LAYER):
            extra = (("*Part", "*"), ("RowA*", "*")) if head == CELL else (("17", "17"), ("-4", "-"))
            for field, site in common + extra:
                gap = "\n" if field in ("bank::", '"Unclosed') else " "
                body = head + " " + field
                for following in ("keep::out = COPY 1", "audit::width { COPY 2 }"):
                    with self.subTest(body=body, following=following):
                        src = body + gap + following
                        start = body.rindex(site)
                        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body + gap), len(src))))
