"""Width selections construct polygons from a single layer and one numeric constraint."""
from itertools import permutations, product
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class WidthSelectionTests(unittest.TestCase):
    def test_field_permutations_and_word_breaks(self):
        for op in ("WITH WIDTH", "NOT WITH WIDTH"):
            for order in permutations((op, "Wire", ">= 2 < 7")):
                words = " ".join(order).split()
                rows = ["".join(w+g for w, g in zip(words, (*gaps, "")))
                        for gaps in product((" ", "\n"), repeat=len(words)-1)]
                src = "\n".join("R"+str(i)+" {\nX="+rhs+"\n}" for i, rhs in enumerate(rows))
                tree = parse(src, strict=True)
                for rule, rhs in zip(tree.statements, rows, strict=True):
                    stmt, = rule.body
                    n = stmt.expression
                    self.assertEqual((n.op, n.source_text, n.modifiers), (op, rhs, []))
                    layer, = n.operands
                    self.assertEqual((layer.name, layer.source_text), ("WIRE", "Wire"))
                    self.assertEqual([(b.op, b.value.value, b.value.source_text) for b in n.constraints],
                                     [(">=", 2, "2"), ("<", 7, "7")])
                    for bound in n.constraints:
                        self.assertEqual(bound.source_text.split(), [bound.op, bound.value.source_text])
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_complete_adjacent_operations(self):
        forms = [" ".join(parts) for op in ("WITH WIDTH", "NOT WITH WIDTH") for cs in ("< 4", ">= Limit < 7")
                 for parts in permutations((op, "Wire", cs))]
        for a in forms:
            deck = "\n".join("R"+str(i)+" {\n"+a+"\n"+b+"\n}" for i,b in enumerate(forms))
            for block, b in zip(parse(deck, strict=True).statements, forms, strict=True):
                self.assertEqual([v.source_text for v in block.body], [a, b])
                self.assertTrue(all(isinstance(v, ast.DRCOp) and len(v.operands) == 1 for v in block.body))

    def test_scopes_precedence_and_token_ownership(self):
        for op in ("WITH WIDTH", "NOT WITH WIDTH"):
            for cmp in ("<", "<=", ">", ">=", "==", "!="):
                src = 'Out = (Tech::Wire AND Mask) '+op+' '+cmp+' (Lo+1)*2 OR Other'
                tree = parse(src, strict=True)
                outer = tree.statements[0].expression
                self.assertEqual((outer.op, outer.right.name), ("OR", "OTHER"))
                n = outer.left
                self.assertEqual((n.op, n.operands[0].source_text), (op, "(Tech::Wire AND Mask)"))
                self.assertEqual(n.constraints[0].value.source_text, "(Lo+1)*2")
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        text = "R { Q=Wire\nNOT\r\nWITH WIDTH Mask\n> 3\nWire NOT WITH EDGE Other\n}"
        alias, width, edge = parse(text, strict=True).statements[0].body
        self.assertEqual((alias.expression.name, width.op, width.operands[0].name, edge.op),
                         ("WIRE", "NOT WITH WIDTH", "MASK", "NOT WITH EDGE"))

    def test_recovery_keeps_following_statement(self):
        for rhs in ("WITH WIDTH", "Wire WITH WIDTH", "NOT WITH WIDTH Wire", "Wire NOT WITH WIDTH",
                    "WITH WIDTH > 3", 'Wire NOT WITH WIDTH < "one"', "Wire WITH WIDTH <=",
                    "Wire WITH WIDTH Extra == 1", "Wire WITH WIDTH < 1 2", "Wire WITH WIDTH <= 1 Tail"):
            src = "R { Out="+rhs+"\nKeep=COPY Wire\n}"
            tree, ds = parse_with_diagnostics(src)
            self.assertEqual([d.code for d in ds], ["parser.parse_error"])
            bad, keep = tree.statements[0].body
            self.assertIsInstance(bad, ast.ErrorNode)
            self.assertEqual(keep.name, "KEEP")
            with self.assertRaises(ParseError):
                parse(src, strict=True)

    def test_layer_and_scalar_validation(self):
        defs = ("LAYER Wire 1\nLAYER Mask 2\nLAYER Both Wire Mask\nVARIABLE Dim 2\n"
                "Bad=ANGLE Wire == 0\nErr=OFFGRID Wire 1\n")
        cases = (("WITH WIDTH Both != Dim", ()), ("NOT WITH WIDTH 1048575 <= 0", ()),
                 ("Wire WITH WIDTH <= Dim >= Dim", ()), ("Wire NOT WITH WIDTH > 0 < 4", ()),
                 ("(EXTENTS Wire) NOT WITH WIDTH == 1", ()),
                 ("1048576 WITH WIDTH < 2", ("semantic.width.layer_number", "1048576")),
                 ("2.5 WITH WIDTH < 2", ("semantic.width.layer_number", "2.5")),
                 ("Bad WITH WIDTH >= Dim", ("semantic.width.layer_kind", "Bad")),
                 ("NOT WITH WIDTH Err < 3", ("semantic.width.layer_kind", "Err")),
                 ("Wire WITH WIDTH < -Dim", ("semantic.width.bound", "< -Dim")),
                 ("Wire WITH WIDTH < 0", ("semantic.width.bound", "< 0")),
                 ("Wire WITH WIDTH < 4 >= 0", ("semantic.width.lower_bound", ">= 0")),
                 ("Wire WITH WIDTH > Dim <= Dim", ("semantic.width.interval", "<= Dim")),
                 ("Wire NOT WITH WIDTH <= 3 >= 2 <= 9", ("semantic.width.interval", "<= 9")),
                 ("Wire WITH WIDTH < 3 != 1", ("semantic.width.interval", "!= 1")),
                 ("Missing WITH WIDTH <= Dim", ("semantic.reference.undefined", "Missing")),
                 ("Wire NOT WITH WIDTH <= Missing", ("semantic.reference.scalar_undefined", "Missing")))
        for rhs, expected in cases:
            src = defs+"Out="+rhs
            for strict in (True, False):
                ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], [expected] if expected else [])
        guarded = (defs+"#IFDEF Choice\nKind=ANGLE Wire == 0\nX=Kind WITH WIDTH > 1\n"
                   "#ELSE\nKind=Wire NOT WITH WIDTH < 4\n#ENDIF\nY=Kind WITH WIDTH > 2")
        ds = validate_svrf(guarded, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, guarded[d.start_offset:d.end_offset]) for d in ds], [("semantic.width.layer_kind","Kind")])
