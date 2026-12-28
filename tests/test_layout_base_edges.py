"""Qualified BASE selectors, statement boundaries and error locations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "LAYOUT BASE CELL"
LAYER = "LAYOUT BASE LAYER"


class LayoutBaseEdgeTests(CrossParserChecks):
    def test_qualified_spelling_and_spans(self):
        for head in (CELL, LAYER):
            for gap in ("", " /* gap */ ", " // gap\r\n  "):
                with self.subTest(head=head, gap=gap):
                    first = 'LayOut' + gap + '::"iQ 37"' + gap + ':02'
                    second = '"dQ"' + gap + '::jR'
                    row = f"{head} {first}\n{second}"
                    tail = "Layer\n::aQ = COPY 31"
                    tree, _ = self.trees(row + " " + tail)
                    base, kept = tree.statements
                    self.assertEqual((base.source_text, kept.source_text), (row, tail))
                    expected = ((ast.TraceName('LayOut::"iQ 37":02'), ast.TraceName('"dQ"::jR'))
                                if head == CELL else (ast.LayerRef("LAYOUT::iQ 37:02"), ast.LayerRef("dQ::JR")))
                    for arg, raw, want in zip(base.arguments, (first, second), expected, strict=True):
                        self.assertTrue(arg.structurally_equal(want))
                        self.assertEqual(arg.source_text, raw)
                        self.assertEqual((arg.start_offset, arg.end_offset), (row.index(raw), row.index(raw) + len(raw)))

    def test_only_layers_resolve_wrapped_names(self):
        setup = 'LAYER rQ::"iQ 37" 81 82\nrQ::jR = COPY 81\n'
        for part, code in (('"iQ 37"', None), ("jR", "semantic.layout_base.original_layer"),
                           ("kR", "semantic.reference.undefined")):
            with self.subTest(part=part):
                name = "rQ // gap\n  ::" + part
                src = setup + f"{CELL} {name}\n{LAYER} {name}"
                self.check(src, code, name)
                self.check(src, code, name, strict=False,
                           severity="warning" if code == "semantic.reference.undefined" else "error")

    def test_following_operations(self):
        for head in (CELL, LAYER):
            for name in ("vQ", 'rQ::"iQ 37"', '"sQ"', "LayOut\n::zR"):
                row = head + " " + name
                for tail in ("AND 81 82", "rQ::jR AND 82", "(81 OR 82) AND 83"):
                    with self.subTest(head=head, name=name, tail=tail):
                        tree, _ = self.trees(row + " " + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_wrapped_next_statement(self):
        for head in (CELL, LAYER):
            for tail in ("kQ\n::zR AND 82", "LayOut\n::zR { COPY 82 }", "COPY 81",
                         "81 AREA > 2", "(81) NOT AND 82"):
                with self.subTest(head=head, tail=tail):
                    row = head + " vQ"
                    tree, _ = self.trees(row + " // next\r\n" + tail)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_group_is_not_a_name_before_prefix(self):
        for head in (CELL, LAYER):
            for tail in ("COPY 81", "81 AREA > 2", "(81) NOT AND 82"):
                with self.subTest(head=head, tail=tail):
                    self.assert_recovery(head + " vQ (hQ)", "(", " ", tail)

    def test_compact_cell_literals(self):
        names = ("0037", "9q-71/aQ", "Layer-wQ", "$vQ", "${vQ}")
        src = CELL + " " + " ".join(names)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertEqual(tuple(arg.name for arg in node.arguments), names)
        self.check(src)

    def test_malformed_names_keep_next_statement(self):
        for head in (CELL, LAYER):
            cases = [('rQ::"iQ', '"iQ', "\n"), ("rQ::", "::", " "), ("rQ::jR:", ":", "\n"),
                     ("LayOut\n::rQ::", "::", " "), ("LayOut\n::rQ?", "rQ?", "\n"),
                     ("rQ::jR?", "jR?", " "), ("vQ?", "vQ?", " "), ("vQ,", ",", " ")]
            if head == CELL:
                cases.extend((bad, "$", " ") for bad in ("$", "${vQ", "${}"))
            for field, site, gap in cases:
                row = head + " " + field
                for tail in ("hQ::aR = COPY 82", "hQ::bR { COPY 81 }"):
                    with self.subTest(head=head, field=field, tail=tail):
                        self.assert_recovery(row, site, gap, tail)

    def assert_recovery(self, row, site, gap, tail):
        src = row + gap + tail
        start = row.rindex(site)
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                         [("parser.parse_error", start, start + len(site))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(row))))
            self.assertEqual((b["type"], offsets(b)), (type(kept).__name__, (len(row + gap), len(src))))
