"""DRC control examples, keeping incomplete reference contexts separate."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_FACTOR = "DRC TOLERANCE FACTOR"
_NAR = _FACTOR + " NAR"
_NOT = _FACTOR + " NOT"
_PRECISION = "DRC RESULTS DATABASE PRECISION"
_LIMIT = "DRC MAXIMUM RESULTS DENSITY"
_MAGNIFY = "DRC MAGNIFY DENSITY"
_RDB = "DRC NAR RDB"
_PRIORITY = "DRC PRIORITIZE CHECK"
_WARNING = "DRC INCREMENTAL CONNECT WARNING"
_FIELD = re.compile(r'//[^\r\n]*|"[^"]*"|\S+')


def _rows(src):
    for line in re.finditer(r"[^\r\n]+", src):
        words = [m for m in _FIELD.finditer(src, *line.span()) if not m[0].startswith("//")]
        if words:
            yield words


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDrcControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        titles = {_FACTOR, _NAR, _NOT, _PRECISION, _LIMIT, _MAGNIFY, _RDB, _PRIORITY, _WARNING}
        cls.pages = dict(reference_pages(cls.root, titles=titles))

    def site(self, node, kind, first, last=None):
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), (first.start(), (last or first).end()))

    def number(self, node, word, group=0):
        self.assertIsInstance(node, ast.NumberLiteral)
        self.assertEqual((node.value, node.start_offset, node.end_offset),
                         (float(word[group]), *word.span(group)))

    def scalar(self, node, words, title, kind):
        self.site(node, ast.Directive, words[0], words[-1])
        self.assertEqual([w[0].upper() for w in words[:-1]], title.split())
        self.assertEqual(node.keywords + node.arguments[:-1], title.split())
        value = node.arguments[-1]
        self.assertIs(type(value), kind)
        self.assertEqual(value, kind(words[-1][0].upper()))

    def factor(self, node, words, title):
        self.site(node, ast.Directive, words[0], words[-1])
        self.assertEqual(node.keywords, title.split())
        self.assertEqual(node.keywords, [w[0].upper() for w in words[:-1]])
        value, = node.arguments
        self.number(value, words[-1])

    def check_layers(self, src, owner, spans):
        # Account for every undeclared occurrence before supplying the missing input layers.
        names = [src[a:b].upper() for a, b in spans]
        refs = [n for n in owner.walk() if isinstance(n, ast.LayerRef)]
        self.assertEqual([(n.name, n.start_offset, n.end_offset) for n in refs],
                         [(name, *span) for name, span in zip(names, spans)])
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *span) for span in spans])
        declarations = "".join(f'LAYER "{name}" {i}\n' for i, name in enumerate(dict.fromkeys(names), 1))
        self.check(declarations + src)

    def test_tolerance_factors(self):
        for title in (_FACTOR, _NOT):
            with self.subTest(title=title):
                src, = self.pages[title]
                tree, _ = self.trees(src)
                control, = tree.statements
                row, = _rows(src)
                self.factor(control, row, title)
                self.check(src)

    def test_nar_report_options_and_quoted_destination(self):
        for index, (src, count) in enumerate(zip(self.pages[_RDB], (4, 2), strict=True), 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                control, = tree.statements
                words, = _rows(src)
                self.site(control, ast.Directive, words[0], words[-1])
                head = [w[0].upper() for w in words[:-1]]
                self.assertEqual(head[:3], _RDB.split())
                self.assertEqual(len(head[3:]), count)
                self.assertEqual(control.keywords, head[:3])
                if count == 4:
                    detail, prefix = control.arguments
                    self.assertEqual(detail.kind, head[3])
                    self.assertEqual(detail.arguments[0].kind, head[4])
                    self.site(detail, ast.GeometryOption, words[3], words[4])
                else:
                    prefix, = control.arguments
                self.assertEqual(prefix.kind, " ".join(head[-2:]))
                self.site(prefix, ast.GeometryOption, words[-3], words[-1])
                self.assertRegex(words[-1][0], r'^"[^"]+"$')
                path, = prefix.arguments
                self.site(path, ast.StringLiteral, words[-1])
                self.assertEqual(path.value, words[-1][0][1:-1])
                self.check(src)

    def test_priority_and_termination_targets(self):
        src, = self.pages[_PRIORITY]
        tree, _ = self.trees(src)
        priority, terminate = tree.statements
        first, second = _rows(src)
        for node, words, title in ((priority, first, _PRIORITY),
                                   (terminate, second, "DRC TERMINATE EXECUTIVE CHECK")):
            self.site(node, ast.Directive, words[0], words[-1])
            self.assertEqual(node.keywords, title.split())
            target, = node.arguments
            self.site(target, ast.StringLiteral, words[-1])
            self.assertEqual(target.value, words[-1][0])
        self.check(src)

    def test_density_controls_and_checks(self):
        for title in (_LIMIT, _MAGNIFY):
            with self.subTest(title=title):
                src, = self.pages[title]
                tree, _ = self.trees(src)
                rows = _rows(src)
                if title == _MAGNIFY:
                    var, control, rule = tree.statements
                    key, name, value = next(rows)
                    self.site(var, ast.VariableDef, key, value)
                    self.assertEqual(var.name, name[0].upper())
                    number, = var.values
                    self.number(number, value)
                    row = next(rows)
                    self.site(control, ast.Directive, row[0], row[-1])
                    self.assertEqual(control.keywords, title.split())
                    factor, = control.arguments
                    self.site(factor, ast.LayerRef, row[-1])
                    self.assertEqual(factor.name, var.name)
                else:
                    control, rule = tree.statements
                    self.factor(control, next(rows), title)

                label, opening, op, layer, cmp, bound, *opts, rdb, dest, closing = (
                    w for row in rows for w in row)
                self.assertEqual((opening[0], op[0].upper(), rdb[0].upper(), closing[0]), ("{", "DENSITY", "RDB", "}"))
                self.site(rule, ast.RuleCheckBlock, label, closing)
                self.assertEqual(rule.name, label[0].upper())
                density, = rule.body
                self.site(density, ast.DRCOp, op, dest)
                self.assertEqual(density.op, "DENSITY")
                operand, = density.operands
                self.site(operand, ast.LayerRef, layer)
                constraint, = density.constraints
                self.site(constraint, ast.Constraint, cmp)
                self.assertEqual(constraint.op, cmp[0])
                self.number(constraint.value, bound)
                spans = [layer.span()]
                if title == _MAGNIFY:
                    formula, window, size, inside, of, key, mask = opts
                    expr, grid, clip, report = density.modifiers
                    self.site(expr, ast.BracketExpr, formula)
                    ratio, = expr.items
                    self.assertIsInstance(ratio, ast.BinaryOp)
                    self.assertEqual(ratio.op, "/")
                    calls = list(re.compile(r"\bAREA\((\w*)\)", re.I).finditer(src, *formula.span()))
                    for call, word, arity in zip((ratio.left, ratio.right), calls, (1, 0), strict=True):
                        self.site(call, ast.FuncCall, word)
                        self.assertEqual((call.name, len(call.args)), ("AREA", arity))
                    self.assertEqual([w[0].upper() for w in (inside, of, key)], ["INSIDE", "OF", "LAYER"])
                    self.site(clip, ast.GeometryOption, inside, mask)
                    self.assertEqual(clip.kind, "INSIDE OF LAYER")
                    region, = clip.arguments
                    self.site(region, ast.LayerRef, mask)
                    spans.extend((calls[0].span(1), mask.span()))
                else:
                    window, size = opts
                    grid, report = density.modifiers
                self.site(grid, ast.DensityDimensions, window, size)
                self.assertEqual((window[0].upper(), grid.kind), ("WINDOW", "WINDOW"))
                width, = grid.values
                self.number(width, size)
                self.site(report, ast.DensityReport, rdb, dest)
                self.assertEqual((report.kind, report.only, report.destination), ("RDB", False, dest[0]))
                self.check_layers(src, density, spans)

    def without_gap(self, title):
        # These contexts each omit an intervening section. Preserve the remaining offsets.
        original, = self.pages[title]
        src, count = re.subn(r"(?m)^([ \t]*)\.\.\.(?=[ \t]*\r?$)", r"\1   ", original)
        self.assertEqual(count, 1)
        return src

    def test_nar_factor_with_omission(self):
        src = self.without_gap(_NAR)
        tree, _ = self.trees(src)
        control, assignment = tree.statements
        row, operation, (formula,) = _rows(src)
        self.factor(control, row, _NAR)
        name, equals, net, area, ratio, left, right, cmp, bound = operation
        self.assertEqual([w[0].upper() for w in (equals, net, area, ratio)], ["=", "NET", "AREA", "RATIO"])
        self.site(assignment, ast.LayerAssignment, name, formula)
        self.assertEqual(assignment.name, name[0].upper())
        op = assignment.expression
        self.site(op, ast.DRCOp, net, formula)
        self.assertEqual(op.op, "NET AREA RATIO")
        for operand, word in zip(op.operands, (left, right), strict=True):
            self.site(operand, ast.LayerRef, word)
        constraint, = op.constraints
        self.site(constraint, ast.Constraint, cmp, bound)
        self.assertEqual(constraint.op, cmp[0])
        self.number(constraint.value, bound)
        expr, = op.modifiers
        self.site(expr, ast.BracketExpr, formula)
        calls = list(re.compile(r"\bPERIMETER\((\w+)\)", re.I).finditer(src, *formula.span()))
        self.assertEqual(len(calls), 3)
        self.check_layers(src, op, [left.span(), right.span(), *(m.span(1) for m in calls)])

    def test_database_precision_with_omission(self):
        src = self.without_gap(_PRECISION)
        tree, _ = self.trees(src)
        severity, precision, magnify, database = tree.statements
        exception, grid, scale, result = _rows(src)
        self.site(severity, ast.Directive, exception[0], exception[-1])
        self.assertEqual(severity.keywords, ["LAYOUT", "INPUT", "EXCEPTION", "SEVERITY"])
        key, level = severity.arguments
        self.site(key, ast.LayerRef, exception[-2])
        self.assertEqual(key.name, exception[-2][0].upper())
        self.number(level, exception[-1])
        self.scalar(precision, grid, "PRECISION", int)
        self.site(magnify, ast.Directive, scale[0], scale[-1])
        self.assertEqual(magnify.keywords, ["LAYOUT", "MAGNIFY"])
        factor, = magnify.arguments
        self.number(factor, scale[-1])
        self.scalar(database, result, _PRECISION, int)
        self.check(src)

    def test_warning_controls_extracted_from_connectivity_template(self):
        original, = self.pages[_WARNING]
        self.assertIn("...", original)
        # The intervening CONNECT statements and checks are schematic, not SVRF inputs.
        src = "".join(line for line in original.splitlines(keepends=True) if re.match(r"[ \t]*DRC\b", line, re.I))
        tree, _ = self.trees(src)
        setting, first, second = tree.statements
        toggle, before, after = _rows(src)
        self.site(setting, ast.Directive, toggle[0], toggle[-1])
        self.assertEqual(setting.keywords, [w[0].upper() for w in toggle])
        self.assertEqual(setting.keywords[:-1], ["DRC", "INCREMENTAL", "CONNECT"])
        self.assertIn(setting.keywords[-1], {"YES", "NO"})
        self.assertEqual(setting.arguments, [])
        self.scalar(first, before, _WARNING, str)
        self.scalar(second, after, _WARNING, str)
        self.assertEqual({first.arguments[-1], second.arguments[-1]}, {"ENABLE", "DISABLE"})
        self.check(src)

    def test_not_factor_with_prose_derivations(self):
        (_, blocks), = reference_pages(self.root, titles={_NOT}, all_pre=True)
        *derivations, control = blocks
        self.assertEqual([control], self.pages[_NOT])
        # Only the two SIZE illustrations use a distance placeholder.
        for index, (text, sized) in enumerate(zip(derivations, (False, True, True), strict=True), 1):
            with self.subTest(illustration=index):
                row, count = re.subn(r"(\bBY\s+)<[^<>]+>", r"\g<1>0.125", text, flags=re.I)
                self.assertEqual(count, int(sized))
                src = control + "\n" + row
                tree, _ = self.trees(src)
                directive, assignment = tree.statements
                header, body = _rows(src)
                self.factor(directive, header, _NOT)
                self.site(assignment, ast.LayerAssignment, body[0], body[-1])
                op = assignment.expression
                spans = []
                if index == 3:
                    outer, = re.finditer(r"\b(\w+)\s+AND\b", src, re.I)
                    spans.append(outer.span(1))
                    self.assertIsInstance(op, ast.BinaryOp)
                    self.assertEqual(op.op, "AND")
                    op = op.right
                if sized:
                    self.assertIsInstance(op, ast.DRCOp)
                    self.assertEqual(op.op, "SIZE")
                    by, flag = op.modifiers
                    self.assertEqual(by[0], "BY")
                    size, = re.finditer(r"\b(\w+)\s+BY\s+(\d+\.\d+)\b", src, re.I)
                    self.number(by[1], size, 2)
                    self.assertEqual(flag, size[1].upper())
                    op, = op.operands
                self.assertIsInstance(op, ast.BinaryOp)
                self.assertEqual(op.op, "NOT")
                inputs, = re.compile(r"\b(\w+)\s+NOT\s+(\w+)", re.I).finditer(src, body[0].start())
                self.check_layers(src, assignment, spans + [inputs.span(1), inputs.span(2)])
