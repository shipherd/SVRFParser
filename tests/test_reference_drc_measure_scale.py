"""Check complete external listings without shipping their source text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, drc_measure_scale
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_WORDS = re.compile(r"//[^\r\n]*|[^\s{}()\[\]/<>]+|[{}()\[\]/<>]")
_DENSITY = "DRC MAGNIFY DENSITY"
_NAR = "DRC MAGNIFY NAR"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDrcMeasureScaleTests(CrossParserChecks):
    def site(self, node, kind, first, last=None):
        source = first.string
        start, end = first.start(), (last or first).end()
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual(node.source_text, source[start:end])
        for offset, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (1+source.count("\n", 0, offset), offset-source.rfind("\n", 0, offset)))

    def ref(self, node, word):
        self.site(node, ast.LayerRef, word)
        self.assertEqual(node.name, word[0].upper())

    def number(self, node, word):
        self.site(node, ast.NumberLiteral, word)
        self.assertEqual(node.value, float(word[0]))

    def test_complete_listings(self):
        titles = {_DENSITY, _NAR}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))
        self.assertEqual(set(pages), titles)
        for title in titles:
            with self.subTest(title=title, block=1):
                src, = pages[title]
                tree, _ = self.trees(src)
                var, control, *middle, rule = tree.statements
                words = [w for w in _WORDS.finditer(src) if not w[0].startswith("//")]
                key, name, literal, *head, factor = words[:7]
                self.site(var, ast.VariableDef, key, literal)
                self.assertEqual(var.name, name[0].upper())
                value, = var.values
                self.number(value, literal)
                self.site(control, ast.Directive, head[0], factor)
                self.assertEqual([w[0].upper() for w in head], title.split())
                self.assertEqual(control.keywords, title.split())
                scale, = control.arguments
                self.ref(scale, factor)
                self.assertEqual(scale.name, var.name)
                self.assertEqual(list(drc_measure_scale.fields(control)), [("scalar", scale)])

                uses = []
                rest = words[7:]
                if title == _NAR:
                    connect, = middle
                    keyword, layer, *rest = rest
                    self.site(connect, ast.Connect, keyword, layer)
                    self.assertEqual(connect.layers, [layer[0].upper()])
                    uses.append(("semantic.connect.unknown_layer", layer))
                else:
                    self.assertFalse(middle)
                refs = self.check_rule(rule, rest, title == _DENSITY)
                uses.extend(("semantic.reference.undefined", w) for w in refs)
                for strict, severity in ((True, "error"), (False, "warning")):
                    self.check_diagnostics(src, [(code, severity, *w.span()) for code, w in uses], strict)
                names = dict.fromkeys(w[0].upper() for _, w in uses)
                declarations = "".join(f"LAYER {n} {i}\n" for i, n in enumerate(names, 1))
                self.check(declarations + src)

    def check_rule(self, rule, words, density):
        label, opening, *body, report, dest, closing = words
        self.site(rule, ast.RuleCheckBlock, label, closing)
        self.assertEqual((rule.name, opening[0], closing[0]), (label[0].upper(), "{", "}"))
        op, = rule.body
        self.site(op, ast.DRCOp, body[0], dest)
        count = 1 if density else 3
        self.assertEqual(op.op, " ".join(w[0].upper() for w in body[:count]))
        layer, cmp, bound, left, func, paren, argument, close, *tail = body[count:]
        operand, = op.operands
        self.ref(operand, layer)
        constraint, = op.constraints
        self.site(constraint, ast.Constraint, cmp, cmp if density else bound)
        self.assertEqual(constraint.op, cmp[0])
        self.number(constraint.value, bound)
        expr, *options, output = op.modifiers
        item, = expr.items
        refs = [layer, argument]
        if density:
            operator, other, start, end, right, dimension, size, *keys, mask = tail
            self.site(item, ast.BinaryOp, func, end)
            self.assertEqual(item.op, operator[0])
            call = item.left
            self.site(item.right, ast.FuncCall, other, end)
            self.assertEqual((item.right.name, item.right.args), (other[0].upper(), []))
            grid, clip = options
            self.site(grid, ast.DensityDimensions, dimension, size)
            self.assertEqual(grid.kind, dimension[0].upper())
            width, = grid.values
            self.number(width, size)
            self.site(clip, ast.GeometryOption, keys[0], mask)
            self.assertEqual(clip.kind, " ".join(w[0].upper() for w in keys))
            region, = clip.arguments
            self.ref(region, mask)
            refs.append(mask)
            self.site(output, ast.DensityReport, report, dest)
            self.assertEqual((output.kind, output.destination), (report[0].upper(), dest[0]))
        else:
            right, = tail
            call = item
            self.assertFalse(options)
            self.site(output, ast.RatioReport, report, dest)
            self.site(output.destination, ast.StringLiteral, dest)
            self.assertEqual(output.destination.value, dest[0])
        self.assertFalse(output.only)
        self.site(expr, ast.BracketExpr, left, right)
        self.site(call, ast.FuncCall, func, close)
        self.assertEqual((call.name, paren[0], close[0]), (func[0].upper(), "(", ")"))
        arg, = call.args
        self.ref(arg, argument)
        return refs
