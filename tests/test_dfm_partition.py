"""Partition options, expression boundaries and dimension checks."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_OP = "DFM PARTITION"
_BODY = _OP + " TraceA JOG 0 GAP 3 MINSIZE 0"
_DEFS = "LAYER TraceA 3\nLAYER TraceB 4\nVARIABLE Pitch 6\n"


class DfmPartitionTests(CrossParserChecks):
    def test_gap_choices_and_flags(self):
        for gap, flags in (("GAP 3", ()), ("GAPX 2", ("CENTERED",)), ("GAPY 4", ("ANGLED ONLY", "GLOBALXY")),
                           ("GAPX 2 GAPY 4", ("ORTHOGONAL ONLY", "CENTERED", "GLOBALXY"))):
            with self.subTest(gap=gap):
                body = " ".join((_BODY.replace("GAP 3", gap), *flags))
                src = _DEFS + "Pieces = " + body + "\nKeep = Pieces"
                tree, _ = self.trees(src)
                self.check(src)
                op = tree.statements[-2].expression
                self.assertIsInstance(op, ast.DRCOp)
                self.assertEqual((op.op, op.source_text, op.constraints), (_OP, body, []))
                layer, = op.operands
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual((layer.name, layer.source_text), ("TRACEA", "TraceA"))
                self.assertTrue(all(isinstance(f, ast.GeometryOption) for f in op.modifiers))
                dims = ("JOG 0 " + gap + " MINSIZE 0").split()
                expected = [(k, [int(n)]) for k, n in zip(dims[::2], dims[1::2])]
                expected.extend((k, []) for k in flags)
                self.assertEqual([(f.kind, [x.value for x in f.arguments]) for f in op.modifiers], expected)

    def test_wrapped_case_spans_and_printing(self):
        sep = "\r\n // wrap\r\n "
        body = sep.join(("dFm", "PaRTition", "Mask", "JoG", "0", "GapX", "2", "gAPy", "3.25",
                         "mInsize", "1", "Orthogonal", "oNly", "CenTered", "Globalxy"))
        tree, _ = self.trees("Pieces = " + body + "\nGLOBALXY = Mask")
        pieces, following = tree.statements
        op = pieces.expression
        self.assertEqual((op.source_text, following.name), (body, "GLOBALXY"))
        self.assertEqual([f.source_text for f in op.modifiers],
                         [s.replace(" ", sep) for s in ("JoG 0", "GapX 2", "gAPy 3.25", "mInsize 1",
                                                       "Orthogonal oNly", "CenTered", "Globalxy")])
        self.assertEqual(op.modifiers[2].arguments[0].source_text, "3.25")
        self.assertEqual(SvrfPrinter().emit(op), _OP + " MASK JOG 0 GAPX 2 GAPY 3.25 MINSIZE 1 "
                         "ORTHOGONAL ONLY CENTERED GLOBALXY")

    def test_layer_and_scalar_expressions(self):
        src = (_DEFS + "Pieces = dfm partition (TraceA OR TraceB) jog Pitch * 2\n"
               "gap (Pitch / 2) minsize Pitch angled only centered")
        tree, _ = self.trees(src)
        self.check(src)
        op = tree.statements[-1].expression
        jog, gap, minimum, orientation, centered = op.modifiers
        self.assertEqual((op.operands[0].op, jog.arguments[0].op, gap.arguments[0].op), ("OR", "*", "/"))
        self.assertEqual((minimum.arguments[0].name, orientation.kind, centered.kind),
                         ("PITCH", "ANGLED ONLY", "CENTERED"))
        tree, _ = self.trees("X = DFM PARTITION Gap::Copper JOG 0 GAP Jog::Dy MINSIZE 1")
        op = tree.statements[0].expression
        self.assertEqual((op.operands[0].name, op.modifiers[1].arguments[0].name), ("GAP::COPPER", "JOG::DY"))

    def test_statement_boundaries(self):
        src = ("R { " + _BODY + " CENTERED OR TraceB\n" + _BODY + "\nCENTERED OR TraceB\n"
               "GLOBALXY = TraceA\nCOPY TraceB }\nGAP { COPY TraceA }")
        tree, _ = self.trees(src)
        block, following = tree.statements
        union, op, separate, definition, copy = block.body
        self.assertEqual((union.op, union.left.source_text, op.source_text), ("OR", _BODY + " CENTERED", _BODY))
        self.assertEqual((separate.left.name, definition.name, copy.op, following.name),
                         ("CENTERED", "GLOBALXY", "COPY", "GAP"))

    def assert_recovery(self, tail, following="GAP = TraceB"):
        src = "Broken = " + _OP + " " + tail + "\n" + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        bad, keep = tree.statements
        self.assertIsInstance(bad, ast.ErrorNode)
        self.assertEqual(keep.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            failed, next_node = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((failed["type"], next_node["type"], offsets(next_node)),
                             ("ErrorNode", type(keep).__name__, (keep.start_offset, keep.end_offset)))

    def test_malformed_fields(self):
        for tail in (
            "", "JOG 1 GAP 2 MINSIZE 1", "TraceA", "(TraceA OR TraceB", "TraceA TraceB JOG 0 GAP 1 MINSIZE 0",
            "TraceA GAP 1 JOG 0 MINSIZE 1", "TraceA JOG\nGAP 2 MINSIZE 1", 'TraceA JOG "bad" GAP 2 MINSIZE 0',
            "TraceA JOG 0 JOG 1 GAP 2 MINSIZE 1", "TraceA JOG 0 MINSIZE 1", "TraceA JOG 0 GAP",
            "TraceA JOG 0 GAPX 1 GAPY MINSIZE 0", "TraceA JOG 0 GAPY 1", "TraceA JOG 0 GAP 1 MINSIZE\nCENTERED",
            "TraceA JOG 0 GAP 1 MINSIZE 4 +", "TraceA JOG 0 GAP 1 MINSIZE (Pitch + 2",
            *("TraceA JOG 0 " + gap + " MINSIZE 1" for gap in (
                "GAP 2 GAP 3", "GAP 2 GAPX 1", "GAPY 3 GAP 1", "GAPY 1 GAPX 2", "GAPX 2 GAPX 3", 'GAPY "n"')),
            *("TraceA JOG 0 GAP 2 MINSIZE 1 " + suffix for suffix in (
                "MINSIZE 4", "GAPY 1", "ONLY", "ORTHOGONAL", "ANGLED\nCENTERED", "ANGLED ONLY ORTHOGONAL ONLY",
                "CENTERED CENTERED", "GLOBALXY\nGLOBALXY", "GLOBALXY CENTERED", "CENTERED 2", "GLOBALXY + 2",
                "EXTRA", "< 3", "[bad = 1]")),
        ):
            with self.subTest(tail=tail):
                self.assert_recovery(tail)

    def test_missing_fields_preserve_operations(self):
        for tail, following in (("", "COPY TraceA"), ("TraceA JOG", "GAP OR TraceA"),
                                ("TraceA JOG 0 GAPX 1", "MINSIZE { COPY TraceA }"),
                                ("TraceA JOG 0 GAP 1 MINSIZE 2 +", "TraceB OR TraceA"),
                                ("TraceA JOG 0 GAP 1 MINSIZE 0 ANGLED", "ONLY OR TraceA")):
            with self.subTest(tail=tail):
                self.assert_recovery(tail, following)

    def test_layer_kinds_and_references(self):
        prefix = _DEFS + "Sides = DFM OR EDGE TraceA\nMarkers = EXT TraceB < 2\nPieces = "
        for layer in ("Sides", "Markers", "(DFM OR EDGE TraceA)", "4.5"):
            with self.subTest(layer=layer):
                self.check(prefix + _BODY.replace("TraceA", layer), "semantic.dfm_partition.layer_kind", layer)
        self.check(prefix + _BODY.replace("TraceA", "Absent"), "semantic.reference.undefined", "Absent")
        self.check(prefix + _BODY.replace("GAP 3", "GAP Missing"), "semantic.reference.scalar_undefined", "Missing")
        self.check(prefix + _BODY + "\nEdges = DFM SEGMENT Pieces 2", "semantic.dfm_segment.layer_kind", "Pieces")

    def test_numeric_domains(self):
        prefix = _DEFS + "VARIABLE ZeroWidth 0\nPieces = "
        for field, replacement, code, site in (
            ("JOG 0", "JOG -1", "dfm_partition.jog", "-1"),
            ("GAP 3", "GAP ZeroWidth", "dfm_partition.gap", "ZeroWidth"),
            ("GAP 3", "GAPX (Pitch - 7)", "dfm_partition.gap", "(Pitch - 7)"),
            ("GAP 3", "GAPX 1 GAPY 0.0", "dfm_partition.gap", "0.0"),
            ("MINSIZE 0", "MINSIZE (-2)", "dfm_partition.minsize", "(-2)"),
            ("GAP 3", "GAP (1 / 0)", "numeric.domain", "(1 / 0)"),
            ("GAP 3", "GAP (TraceA OR TraceB)", "numeric.expression", "(TraceA OR TraceB)"),
        ):
            with self.subTest(replacement=replacement):
                self.check(prefix + _BODY.replace(field, replacement), "semantic." + code, site)
