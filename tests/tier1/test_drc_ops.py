"""Tier 1 unit tests: DRC operations."""

import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from tests.helpers import parse_expr, assert_node_type, collect_warnings
from svrf_parser.ast_nodes import *


class TestDRCBasic(unittest.TestCase):
    def test_int_basic(self):
        node = parse_expr("INT M1 < 0.1")
        assert_node_type(node, DRCOp, op="INT")
        assert len(node.operands) >= 1
        assert len(node.constraints) >= 1

    def test_int_two_layers(self):
        node = parse_expr("INT M1 M2 < 0.1")
        assert_node_type(node, DRCOp, op="INT")
        assert len(node.operands) == 2

    def test_ext_basic(self):
        node = parse_expr("EXT M1 M2 < 0.1")
        assert_node_type(node, DRCOp, op="EXT")

    def test_enc_basic(self):
        node = parse_expr("ENC M1 M2 < 0.1")
        assert_node_type(node, DRCOp, op="ENC")

    def test_enc_rectangle(self):
        node = parse_expr("ENC RECTANGLE M1 M2 < 0.1")
        assert node.op in ("ENC RECTANGLE", "ENCLOSE RECTANGLE")

    def test_density(self):
        node = parse_expr("DENSITY M1 < 0.5 > 0.1")
        assert_node_type(node, DRCOp, op="DENSITY")


class TestDRCModifiers(unittest.TestCase):
    def test_drc_with_modifiers(self):
        node = parse_expr("INT M1 < 0.1 OPPOSITE REGION")
        assert_node_type(node, DRCOp, op="INT")
        assert len(node.modifiers) >= 1

    def test_drc_bracket_operand(self):
        node = parse_expr("INT [M1 AND M2] < 0.1")
        assert_node_type(node, DRCOp, op="INT")


class TestOffgrid(unittest.TestCase):
    def test_offgrid_basic(self):
        node = parse_expr("OFFGRID M1 (100) (50) INSIDE OF LAYER M2 ABSOLUTE")
        assert_node_type(node, DRCOp, op="OFFGRID")
        assert len(node.operands) == 3
        restriction, = node.modifiers
        assert restriction.kind == "INSIDE OF LAYER"
        assert (restriction.arguments[0].name, restriction.arguments[1].kind) == ("M2", "ABSOLUTE")


class TestRotate(unittest.TestCase):
    def test_rotate_by(self):
        node = parse_expr("ROTATE M1 BY 45")
        assert_node_type(node, DRCOp, op="ROTATE")
        assert len(node.operands) == 1
        by_items = [m for m in node.modifiers if isinstance(m, tuple) and m[0] == 'BY']
        assert len(by_items) == 1
        assert isinstance(by_items[0][1], NumberLiteral)
        assert by_items[0][1].value == 45


class TestExpandEdgeLED(unittest.TestCase):
    def test_expand_edge_postfix(self):
        node = parse_expr("(LENGTH M1 < 0.238) EXPAND EDGE INSIDE BY 0.001")
        assert_node_type(node, DRCOp, op="EXPAND EDGE")

    def test_expand_edge_arithmetic_value(self):
        node = parse_expr("EXPAND EDGE M1 INSIDE BY 0.05+TOL OUTSIDE BY 0.02+TOL")
        assert_node_type(node, DRCOp, op="EXPAND EDGE")
        # Should have INSIDE, BY, expr, OUTSIDE, BY, expr in modifiers
        mod_strs = [str(m) if not hasattr(m, 'op') else m.op for m in node.modifiers]
        assert "INSIDE" in mod_strs
        assert "OUTSIDE" in mod_strs


class TestDeviceLayer(unittest.TestCase):
    def test_device_layer(self):
        node = parse_expr("DEVICE LAYER MN(nmos) ANNOTATE AA_netid")
        assert_node_type(node, DRCOp, op="DEVICE LAYER")
        assert "MN(nmos)" in node.modifiers
        assert "ANNOTATE" in node.modifiers


class TestRectangleConstraints(unittest.TestCase):
    def test_rectangle_no_operand(self):
        """RECTANGLE == val BY == val (no operand before constraints)."""
        node = parse_expr("NOT RECTANGLE == 4.128 BY == 4.128 ORTHOGONAL ONLY")
        assert_node_type(node, DRCOp, op="NOT RECTANGLE")
        assert node.operands == []  # Semantic validation reports the missing layer.

    def test_rectangle_paren_constraint(self):
        """RECTANGLE with parenthesized constraint values."""
        node = parse_expr("RECTANGLE M1 >= (W-TOL) <= (W+TOL)")
        assert_node_type(node, DRCOp, op="RECTANGLE")

    def test_rectangle_aspect(self):
        """RECTANGLE with ASPECT modifier and constraint."""
        node = parse_expr("RECTANGLE M1 ASPECT > 1")
        assert_node_type(node, DRCOp, op="RECTANGLE")
        aspect, = node.modifiers
        assert aspect.kind == "ASPECT" and aspect.arguments[0].op == ">"


class TestAbutAngle(unittest.TestCase):
    def test_abut_90(self):
        node = parse_expr("INT M1 < 0.12 ABUT<90> SINGULAR REGION")
        assert isinstance(node, DRCOp)
        assert 'ABUT<90>' in node.modifiers
        assert 'SINGULAR' in node.modifiers
        assert 'REGION' in node.modifiers

    def test_abut_range(self):
        node = parse_expr("INT M1 < 0.12 ABUT>0<90>")
        assert isinstance(node, DRCOp)
        assert 'ABUT>0<90>' in node.modifiers

    def test_abut_180(self):
        node = parse_expr("INT M1 < 0.12 ABUT<180>")
        assert isinstance(node, DRCOp)
        assert 'ABUT<180>' in node.modifiers


class TestPerimeter(unittest.TestCase):
    def test_perimeter_prefix(self):
        node = parse_expr("PERIMETER M1 > 5.0")
        assert_node_type(node, DRCOp, op="PERIMETER")
        assert node.operands[0].name == "M1"
        assert [(c.op,c.value.value) for c in node.constraints] == [(">",5.0)]

    def test_perimeter_no_constraint(self):
        self.assertEqual([d.code for d in collect_warnings("Out=PERIMETER M1")], ["parser.parse_error"])
