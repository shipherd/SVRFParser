"""Public AST operations on nested preprocessing and mixed container fields."""
import re
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.modifiers import QuotedScalar
from svrf_parser.printer import SvrfPrinter


class DeepConditionTests(unittest.TestCase):
    def test_statement_choices_in_alternating_branches_at_depth_1200(self):
        headers = [("#IFNDEF $MiXeD Yes", ast.IfDef, "$MiXeD", "Yes", True),
                   ("#IFDEF P", ast.IfDef, "P", None, False),
                   ("#IFDEF_EXP S 1", ast.IfDefExp, "S", "1", False)] * 400
        body = "".join(h[0] + "\r\n" + ("#ELSE\r\n" if i % 2 else "") for i, h in enumerate(headers))
        ends = "".join(("" if i % 2 else "#ELSE\r\n") + "#ENDIF\r\n" for i in reversed(range(len(headers))))
        src = body + "LAYER Leaf 7\r\n" + ends + "LAYER Tail 8"
        tree = parse(src, strict=True)
        node, tail = tree.statements
        starts = re.finditer(r"(?m)^#IF", src)
        closes = reversed([m.end() for m in re.finditer(r"(?m)^#ENDIF", src)])
        for i, (h, start, end) in enumerate(zip(headers, starts, closes)):
            self.assertEqual((type(node), node.name, node.value, node.negated), h[1:])
            self.assertEqual((node.start_offset, node.end_offset), (start.start(), end))
            active, empty = (node.else_body, node.then_body) if i % 2 else (node.then_body, node.else_body)
            self.assertEqual(empty, [])
            node, = active
        self.assertEqual((node.name, tail.name), ("LEAF", "TAIL"))
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_deep_shared_rule_and_property_bodies_are_independent(self):
        depth = 200
        for prop in (False, True):
            with self.subTest(property_body=prop):
                first = "[ PROPERTY X,Y" if prop else "Rule:A {"
                second = "[ PROPERTY X" if prop else "Rule:B {"
                leaf = "X = 2" if prop else "X = COPY L"
                src = (("DMACRO M {\n" if prop else "") +
                       f"#IFDEF Mode\n{first}\n#ELSE\n{second}\n#ENDIF\n" +
                       "#IFDEF P\n" * depth + leaf + "\n" + "#ENDIF\n" * depth + ("]\n}\n" if prop else "}\n"))
                tree = parse(src, strict=True)
                choice, = tree.statements[0].body if prop else tree.statements
                a, b = choice.then_body[0], choice.else_body[0]
                self.assertIsInstance(a, ast.PropertyBlock if prop else ast.RuleCheckBlock)
                left, right = a.body[0], b.body[0]
                for _ in range(depth):
                    self.assertIsNot(left, right)
                    left, right = left.then_body[0], right.then_body[0]
                self.assertEqual((left.source_text, right.source_text), (leaf, leaf))
                self.assertEqual(left.start_offset, src.index(leaf))
                left.source_text = ""
                self.assertEqual(right.source_text, leaf)

    def test_branch_error_recovery_and_missing_endif(self):
        depth = 200
        before, after = "#IFDEF P\n" * depth, "#ENDIF\n" * depth
        src = before + "LAYOUT MAGNIFY ?\n#ELSE\nLAYER Good 3\n" + after + "LAYER Tail 5"
        with self.assertRaises(ParseError) as strict:
            parse(src, strict=True)
        self.assertEqual((strict.exception.line, strict.exception.col), (depth + 1, 16))
        tree, ds = parse_with_diagnostics(src)
        d, = ds
        self.assertEqual((d.code, d.start_offset, d.end_offset), ("parser.parse_error", src.index("?"), src.index("?") + 1))
        node, tail = tree.statements
        for _ in range(depth - 1):
            node, = node.then_body
        self.assertIsInstance(node.then_body[0], ast.ErrorNode)
        self.assertEqual((node.else_body[0].name, tail.name), ("GOOD", "TAIL"))

        src = before + "LAYER Good 3\n" + "#ENDIF\n" * (depth - 1)
        with self.assertRaisesRegex(ParseError, "Expected #ENDIF"):
            parse(src, strict=True)
        tree, ds = parse_with_diagnostics(src)
        d, = ds
        self.assertEqual((d.code, d.start_offset, d.end_offset), ("parser.parse_error", len(src), len(src)))
        self.assertIsInstance(tree.statements[0], ast.ErrorNode)

    def test_fill_continuation_depends_on_both_statement_branches(self):
        spec = "DFM SPEC FILL SHAPE P\n"
        branches = ("", "#DEFINE Keep\n", "LAYER X 7\n", spec)
        for left in branches:
            for right in branches:
                with self.subTest(left=left, right=right):
                    src = "#IFDEF Outer\n#IFDEF Inner\n" + left + "#ELSE\n" + right + "#ENDIF\n#ENDIF\nSTEP 1"
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual(isinstance(tree.statements[-1], ast.DfmClause), spec in (left, right))
                    self.assertEqual([d.code for d in ds], [] if spec in (left, right) else ["parser.unrecognized_statement"])

    def test_measurement_choice_above_typical_recursion_limit(self):
        depth = 1200
        src = ("LAYER W 1\nO = DFM MEASURE W SPACE < 2\n" + "#IFDEF X\n" * depth +
               'RDB "Mixed.Out"\n' + "#ENDIF\n" * depth + "Next { COPY W }\n")
        tree = parse(src, strict=True)
        self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)
        other = parse(SvrfPrinter().emit(tree), strict=True)
        self.assertTrue(tree.structurally_equal(other))
        self.assertTrue(tree.structurally_equal(parse(src, strict=True), include_position=True))
        for positions, redact in ((False, False), (True, False), (True, True)):
            dictionary = tree.to_dict(include_position=positions, redact_source=redact)
            field = dictionary["statements"][1]["expression"]["modifiers"][1]
            for _ in range(depth):
                self.assertEqual(field["type"], "IfDef")
                self.assertEqual(field["name"], None if redact else "X")
                self.assertEqual("source_text" in field, positions and not redact)
                field, = field["then_body"]
            self.assertEqual(field["type"], "GeometryOption")
            dest, = field["arguments"]
            self.assertEqual(dest["value"], None if redact else "Mixed.Out")
        leaf = next(n for n in other.walk() if isinstance(n, ast.StringLiteral))
        leaf.value = "Other.Out"
        self.assertFalse(tree.structurally_equal(other))

    def test_tuple_list_and_extension_field_contract(self):
        class View(ast.AstNode):
            __slots__ = ("mapping",)

            def __init__(self, pairs):
                super().__init__()
                self.mapping = dict(pairs)

            def iter_fields(self, *, include_position=False):
                yield from self.mapping.items()
                if include_position:
                    yield "offset", self.start_offset

        def view(reverse=False):
            pairs = [("values", [(), (QuotedScalar("Mixed"), [ast.StringLiteral("Leaf")])]), ("empty", [])]
            return View(reversed(pairs) if reverse else pairs)

        first, second = view(), view(True)
        self.assertTrue(first.structurally_equal(second, include_position=True))
        second.start_offset = 7
        self.assertTrue(first.structurally_equal(second))
        self.assertFalse(first.structurally_equal(second, include_position=True))
        shape = first.to_dict(redact_source=True)
        self.assertEqual(shape, {"type": "View", "values": [(), (None, [{"type": "StringLiteral", "value": None}])],
                                 "empty": []})
        values = first.to_dict(include_position=False)["values"]
        self.assertIsInstance(values[1], tuple)
        self.assertIsInstance(values[1][0], QuotedScalar)
        self.assertEqual(values[1][1], [{"type": "StringLiteral", "value": "Leaf"}])
        second.mapping["values"][1] = list(second.mapping["values"][1])
        self.assertFalse(first.structurally_equal(second))
        third = view()
        del third.mapping["empty"]
        self.assertFalse(first.structurally_equal(third))
