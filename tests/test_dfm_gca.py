import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmGcaTests(CrossParserChecks):
    def test_short_exclusions_and_extent_layers(self):
        src = ("dfm gca FilmA FilmB short r .2 d .05 "
               "exclude faults between FilmA & FilmB exclude faults between FilmB & FilmB "
               "inside of layer DieA DieB metric square polygonal")
        tree, _ = self.trees("MapA = " + src)
        op = tree.statements[0].expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.op, op.source_text, op.constraints), ("DFM GCA", src, []))
        self.assertEqual([x.name for x in op.operands], ["FILMA", "FILMB"])
        self.assertTrue(all(isinstance(x, ast.GeometryOption) for x in op.modifiers))
        self.assertEqual([x.kind for x in op.modifiers], [
            "SHORT", "R", "D", "EXCLUDE FAULTS BETWEEN", "EXCLUDE FAULTS BETWEEN",
            "INSIDE OF LAYER", "METRIC SQUARE", "POLYGONAL"])
        _, radius, depth, pair, _, extent, metric, _ = op.modifiers
        self.assertEqual((radius.source_text, depth.arguments[0].value), ("r .2", .05))
        self.assertEqual([type(x) for x in pair.arguments], [ast.LayerRef, ast.OperationClause, ast.LayerRef])
        self.assertEqual([x.source_text for x in pair.arguments], ["FilmA", "&", "FilmB"])
        self.assertEqual([x.name for x in extent.arguments], ["DIEA", "DIEB"])
        self.assertEqual(metric.source_text, "metric square")

    def test_open_groups_and_wrapped_spans(self):
        words = ("DFM GCA FilmA OPEN R .3 INSIDE OF EXTENT PORTSLAYER ViaA GROUPED BY GroupA "
                 "PORTSLAYER ViaB GROUPED BY GroupB").split()
        for sep in (" ", "\r\n// gap\r\n"):
            with self.subTest(separator=repr(sep)):
                src = sep.join(words)
                tree, _ = self.trees(src)
                op, = tree.statements
                self.assertEqual(op.source_text, src)
                _, _, extent, first, second = op.modifiers
                self.assertEqual((extent.kind, extent.arguments), ("INSIDE OF EXTENT", []))
                for port, suffix in ((first, "A"), (second, "B")):
                    layer, group = port.arguments
                    self.assertEqual((port.kind, layer.name), ("PORTSLAYER", "VIA" + suffix))
                    self.assertEqual((group.kind, group.arguments[0].name), ("GROUPED BY", "GROUP" + suffix))
                    self.assertEqual(group.source_text, sep.join(("GROUPED", "BY", "Group" + suffix)))
                    self.assertEqual(port.end_offset, group.end_offset)

    def test_excluding_modes_and_scalar_fields(self):
        for mode in ("OPEN EXCLUDING SHORT", "SHORT EXCLUDING OPEN"):
            with self.subTest(mode=mode):
                src = ("DFM GCA (FilmA OR FilmB) " + mode +
                       " R (Rad + .1) D DepthVal INSIDE OF (-2) 0 5 7 METRIC OCTAGONAL")
                tree, _ = self.trees(src)
                op, = tree.statements
                self.assertIsInstance(op.operands[0], ast.BinaryOp)
                failure, radius, depth, window, metric = op.modifiers
                self.assertEqual((failure.kind, failure.source_text), (mode, mode))
                self.assertIsInstance(radius.arguments[0], ast.BinaryOp)
                self.assertEqual(depth.arguments[0].name, "DEPTHVAL")
                self.assertEqual([x.value for x in window.arguments], [-2, 0, 5, 7])
                self.assertEqual((window.kind, metric.kind), ("INSIDE OF", "METRIC OCTAGONAL"))

    def test_spec_names_and_canonical_format(self):
        tree, _ = self.trees('dfm gca spec Trial.set "Cut class" r .25')
        op, = tree.statements
        self.assertEqual(op.operands, [])
        spec, radius = op.modifiers
        self.assertIsInstance(spec, ast.DfmClause)
        self.assertEqual((spec.keywords, spec.source_text), (["SPEC"], 'spec Trial.set "Cut class"'))
        model, fault = spec.arguments
        self.assertIsInstance(model, ast.TraceName)
        self.assertIsInstance(fault, ast.StringLiteral)
        self.assertEqual((model.name, fault.value, radius.kind), ("Trial.set", "Cut class", "R"))
        self.assertEqual(SvrfPrinter().emit(tree).strip(), 'DFM GCA SPEC Trial.set "Cut class" R 0.25')

    def test_reference_roles(self):
        prefix = "LAYER FilmA 11\nLAYER ViaA 12\nVARIABLE Rad 0.1\nDFM GCA FilmA OPEN R "
        self.check(prefix + "Rad PORTSLAYER ViaA")
        self.check(prefix + "MissingRad", "semantic.reference.scalar_undefined", "MissingRad")
        self.check(prefix + "Rad INSIDE OF 0 0 3 MissingY", "semantic.reference.scalar_undefined", "MissingY")
        for tail in ("INSIDE OF LAYER", "PORTSLAYER", "PORTSLAYER ViaA GROUPED BY"):
            with self.subTest(tail=tail):
                self.check(prefix + "Rad " + tail + " MissingLayer", "semantic.reference.undefined", "MissingLayer")

    def test_statement_and_infix_boundaries(self):
        src = "DFM GCA FilmA SHORT R .2 INSIDE OF LAYER DieA DieB"
        tree, _ = self.trees(src + "\nR OR FilmB\nD = COPY FilmA")
        op, following, assignment = tree.statements
        self.assertEqual((op.source_text, following.left.name, assignment.name), (src, "R", "D"))
        tree, _ = self.trees(src + '\nEXCLUDE CELL "unit*"')
        op, directive = tree.statements
        self.assertEqual(op.source_text, src)
        self.assertEqual(directive.source_text, 'EXCLUDE CELL "unit*"')
        tree, _ = self.trees("DFM GCA FilmA OPEN R .2 INSIDE FilmB")
        self.assertEqual(tree.statements[0].left.source_text, "DFM GCA FilmA OPEN R .2")
        tree, _ = self.trees("DFM GCA FilmA OPEN R .3 PORTSLAYER ViaA\nGROUPED OR FilmB")
        op, following = tree.statements
        self.assertEqual((op.modifiers[-1].source_text, following.left.name), ("PORTSLAYER ViaA", "GROUPED"))

    def test_invalid_fields_leave_next_definition(self):
        for tail in (
            "", "SHORT R .1", "FilmA R 1", "FilmA SHORT", "FilmA SHORT R", 'FilmA OPEN R "x"',
            "FilmA OPEN R 1 2", "FilmA OPEN R 1 R 2", "FilmA OPEN R 1 D 1 D 2",
            "FilmA OPEN EXCLUDING OPEN R 1", "FilmA SHORT EXCLUDING OPEN R 1 POLYGONAL",
            "FilmA OPEN R 1 POLYGONAL", "FilmA OPEN R 1 EXCLUDE FAULTS BETWEEN FilmA & FilmA",
            "FilmA SHORT R 1 EXCLUDE", "FilmA SHORT R 1 EXCLUDE FAULTS BETWEEN FilmA FilmB",
            "FilmA SHORT R 1 EXCLUDE FAULTS BETWEEN FilmA &", "FilmA SHORT R 1 PORTSLAYER ViaA",
            "FilmA OPEN R 1 GROUPED BY FilmB", "FilmA OPEN R 1 PORTSLAYER",
            "FilmA OPEN R 1 PORTSLAYER ViaA GROUPED BY", "FilmA OPEN R 1 METRIC ROUND",
            "FilmA OPEN R 1 METRIC SQUARE METRIC OCTAGONAL", "FilmA OPEN R 1 INSIDE OF 0 1 2",
            "FilmA OPEN R 1 INSIDE OF LAYER", "FilmA OPEN R 1 INSIDE OF EXTENT INSIDE OF LAYER DieA",
            "FilmA OPEN R 1 INSIDE OF LAYER DieA WINDOW 2", "FilmA SHORT R 1 RESULT NETS Picks",
            "SPEC Trial R 1", "SPEC Trial Cut R 1 PORTSLAYER ViaA", "FilmA SPEC Trial Cut R 1",
        ):
            with self.subTest(tail=tail):
                src = "Broken = DFM GCA " + tail + "\nKeep = COPY FilmA"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, keep = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(keep.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    recovered = json.loads(self.native(src, "--ast"))["statements"]
                    self.assertEqual([n["type"] for n in recovered], ["ErrorNode", "LayerAssignment"])
                    self.assertEqual(recovered[-1]["name"], "KEEP")
