"""Typed net summary fields, command ownership and bounded recovery."""

import json
import os
from unittest import skipUnless

from svrf_parser import ast, parse_with_diagnostics, pex_net_summary
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX REPORT NETSUMMARY"
ROW = HEAD + " Batch.Rpt"
SHAPE = "semantic.directive.argument_shape"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"
PRIMARY = "semantic.pex.netsummary_primary"


class NetSummaryTests(CrossParserChecks):
    def test_roles_spelling_and_spans(self):
        prefix = "VARIABLE Gain 4\n  "
        fields = ['${RESULTS}/Run-A.log', "Local", "Detail",
                  'Source // select\r\n  BusHi 0007 Block::"Pad Two" "SCALE"',
                  "Cell CellA::End", "Scale (Gain + 2)\n / 4", "Columns Advanced"]
        row = "pEx\nrePort /* head */ nEtSummary " + " ".join(fields)
        src = prefix + row + " // end"
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[-1]
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual(pex_net_summary.HEADS, {tuple(node.keywords)})
        self.assertEqual((node.source_text, node.start_offset, node.end_offset),
                         (row, len(prefix), len(prefix + row)))
        for arg, text in zip(node.arguments, fields, strict=True):
            start = src.index(text, len(prefix))
            self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset), (text, start, start+len(text)))
        path, scope, detail, side, cell, scale, columns = node.arguments
        self.assertIsInstance(path, ast.TraceName)
        self.assertEqual(path.name, fields[0])
        for option, raw in zip(node.arguments[1:], fields[1:], strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, raw.split()[0].upper())
        self.assertEqual((scope.arguments, detail.arguments), ([], []))
        for name, raw in zip(side.arguments, ("BusHi", "0007", 'Block::"Pad Two"', '"SCALE"'), strict=True):
            quoted = raw.startswith('"')
            self.assertIsInstance(name, ast.StringLiteral if quoted else ast.TraceName)
            self.assertEqual(name.value if quoted else name.name, raw[1:-1] if quoted else raw)
            self.assertEqual((name.start_offset, name.end_offset), (src.index(raw), src.index(raw)+len(raw)))
        self.assertEqual(cell.arguments[0].name, "CellA::End")
        factor, = scale.arguments
        self.assertIsInstance(factor, ast.BinaryOp)
        self.assertEqual((factor.source_text, factor.op, factor.left.op), ("(Gain + 2)\n / 4", "/", "+"))
        self.assertEqual((factor.left.left.name, factor.left.right.value, factor.right.value), ("GAIN", 2, 4))
        mode, = columns.arguments
        self.assertIsInstance(mode, ast.GeometryOption)
        self.assertEqual((mode.kind, mode.arguments, mode.source_text), ("ADVANCED", [], "Advanced"))
        self.assertEqual(list(pex_net_summary.fields(node)),
                         [*(("literal", v) for v in (path, scope, detail, *side.arguments, *cell.arguments)),
                          ("scalar", factor), ("literal", mode)])

    def test_literal_paths_and_names(self):
        for path in ('"Report One"', "Full/Run-2.rpt", "Cell::Run", "${DIR}/List.src", "Layout/Net",
                     "Source-Report", '"ADVANCED"', "00042"):
            with self.subTest(path=path):
                src = HEAD + " " + path + " ALL Summary NetFile /* input */ " + path + ' CELL "SOURCE"'
                tree, _ = self.trees(src)
                self.check(src)
                report, scope, detail, file, cell = tree.statements[0].arguments
                self.assertEqual([v.kind for v in (scope, detail, file, cell)], ["ALL", "SUMMARY", "NETFILE", "CELL"])
                self.assertEqual(cell.arguments[0].value, "SOURCE")
                self.assertEqual(file.source_text, "NetFile /* input */ " + path)
                for name in (report, file.arguments[0]):
                    self.assertEqual(name.source_text, path)
                    if path.startswith('"'):
                        self.assertIsInstance(name, ast.StringLiteral)
                        self.assertEqual(name.value, path[1:-1])
                    else:
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertEqual(name.name, path)
        for side in ("SOURCE", "LAYOUT"):
            for first in ("Primary::Leaf", "Path:3", 'System::"Bus Low"'):
                src = ROW + " FULL " + side + " " + first + ' Layout::Next "Upper/Lower" "BASIC"'
                tree, _ = self.trees(src)
                self.check(src)
                choice = tree.statements[0].arguments[-1]
                self.assertEqual(choice.kind, side)
                a, b, c, d = choice.arguments
                self.assertEqual((a.name, b.name, c.value, d.value), (first, "Layout::Next", "Upper/Lower", "BASIC"))

    def test_numeric_scale_only(self):
        for value in ("0", "-.0625", "+2e-4", "Scale::Gain", "(Scale::Gain + 3)\n * 2", "1 / 4"):
            src = "VARIABLE Scale::Gain 5\n" + ROW + " LAYOUT 012 Missing CELL Unknown SCALE " + value + " COLUMNS BASIC"
            tree, _ = self.trees(src)
            self.check(src)
            scale, columns = tree.statements[-1].arguments[-2:]
            self.assertEqual(scale.arguments[0].source_text, value)
            self.assertEqual(columns.arguments[0].kind, "BASIC")
        self.check(ROW + " SOURCE Ghost SCALE Ghost", "semantic.reference.scalar_undefined", "Ghost")
        self.check(ROW + " SCALE (3 / 0)", "semantic.numeric.domain", "(3 / 0)")
        self.check("VARIABLE Divisor 0\n" + ROW + " SCALE 4 / Divisor", "semantic.numeric.domain", "4 / Divisor")
        self.check(ROW + " SCALE 1e999", INVALID, "1e999")

    def test_semantic_errors_keep_fields(self):
        self.check(HEAD, SHAPE, HEAD)
        for tail, code, site in (
            ("SOURCE CELL BlockX", SHAPE, "SOURCE"), ("LAYOUT", SHAPE, "LAYOUT"),
            ("NETFILE SCALE 3", SHAPE, "NETFILE"), ("CELL", SHAPE, "CELL"),
            ("SCALE COLUMNS BASIC", SHAPE, "SCALE"), ("COLUMNS", INVALID, "COLUMNS"),
            ("COLUMNS Wide", INVALID, "Wide"), ('LAYOUT A ""', INVALID, '""'),
            ('SOURCE "Wild?"', INVALID, '"Wild?"'), ('CELL "Tile*"', INVALID, '"Tile*"'),
            ('CELL ""', INVALID, '""'), ('NETFILE ""', INVALID, '""'),
            ("NETFILE ${}/Nets", INVALID, "${}/Nets"),
        ):
            with self.subTest(tail=tail):
                src = ROW + " " + tail
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].source_text, src)
                self.check(src, code, site)
        for path in ('""', "$/Empty", '"${}/Out"'):
            self.check(HEAD + " " + path, INVALID, path)

    def test_option_order_and_reserved_words(self):
        for key in ("FULL", "LOCAL", "ALL", "DETAIL", "SUMMARY", "LAYOUT", "SOURCE", "NETFILE",
                    "CELL", "SCALE", "COLUMNS", "BASIC", "ADVANCED"):
            with self.subTest(key=key):
                self.check(HEAD + " " + key, SYNTAX, key)
                self.check(ROW + " SCALE (2 + " + key + ")", SYNTAX, "(")
        for tail, site in (
            ("FULL LOCAL", "LOCAL"), ("DETAIL FULL", "FULL"), ("SUMMARY DETAIL", "DETAIL"),
            ("SOURCE a LAYOUT b", "LAYOUT"), ("LAYOUT a NETFILE b", "NETFILE"),
            ("NETFILE a SOURCE b", "SOURCE"), ("SOURCE a FULL", "FULL"),
            ("LAYOUT a BASIC", "BASIC"), ("CELL a CELL b", "CELL"),
            ("SCALE 1 CELL b", "CELL"), ("SCALE 1 SCALE 2", "SCALE"),
            ("COLUMNS BASIC COLUMNS ADVANCED", "COLUMNS"), ('COLUMNS "BASIC"', '"BASIC"'),
            ("COLUMNS ADVANCED Extra", "Extra"), ('SCALE "4"', '"4"'),
            ("LAYOUT 2 + 4", "+"), ("SOURCE LeftA,RightB", ","), ("NETFILE [ x ]", "["),
            ('CELL Group::"Open', '"Open'), ('SOURCE "Open', '"Open'),
        ):
            with self.subTest(tail=tail):
                self.check(ROW + " " + tail, SYNTAX, site)

    def test_adjacent_commands_and_definitions(self):
        for row in (HEAD, ROW, ROW + " FULL", ROW + " SOURCE BranchA", ROW + " LAYOUT 007 CELL CoreA",
                    ROW + " NETFILE Select.lst", ROW + " SCALE 2 + 3", ROW + " COLUMNS BASIC"):
            for tail in ("SOURCE PATH Model.spi", "LAYOUT PRIMARY CoreB", "SOURCE PRIMARY CoreC",
                         'LAYOUT PATH "Block.gds"', "SOURCE::Leaf = COPY 3", "LAYOUT = COPY 2",
                         "COLUMNS { COPY 1 }", "SCALE::K = COPY 1", "1 AND 2", "AND 1 2"):
                for gap in (" ", " // next\r\n "):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, tail))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row + gap)))
        for key in ("SOURCE", "LAYOUT", "NETFILE", "CELL", "SCALE", "COLUMNS"):
            src = ROW + " " + key + " SOURCE PATH Model.spi"
            tree, _ = self.trees(src)
            report, source = tree.statements
            self.assertEqual((report.arguments[-1].kind, source.keywords), (key, ["SOURCE", "PATH"]))
            start = len(ROW) + 1
            self.check_diagnostics(src, [(INVALID if key == "COLUMNS" else SHAPE, "error", start, start+len(key))])

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_selection_boundaries(self):
        for row in (ROW, ROW + " SOURCE BranchA"):
            for tail in ("1 WITH WIDTH < 3", '1 NET "N"', "WITH WIDTH 1 < 3", 'NET 1 "N"'):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        report, kept = tree.statements
                        self.assertEqual((report.source_text, kept.source_text), (row, tail))
                        self.check_diagnostics(src, [])

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_missing_path_before_quoted_definition(self):
        for row, start in ((HEAD, 0), (ROW + " NETFILE", len(ROW) + 1)):
            for tail in ('Q::"K" = COPY 1', '"Q"::"K" { COPY 1 }'):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        report, kept = tree.statements
                        self.assertEqual((report.source_text, kept.source_text), (row, tail))
                        self.check_diagnostics(src, [(SHAPE, "error", start, len(row))])

    def test_recovery_preserves_next_statement(self):
        for bad, site in (("SOURCE Bus::", "::"), ("NETFILE PathA::", "::"), ("CELL Tile::", "::"),
                          ("SCALE 4 + Base::", "::"), ("SCALE 3 +", "3"), ("SCALE (2 + FULL)", "("),
                          ("LAYOUT A SOURCE B", "SOURCE"), ("CELL [ Inner = COPY 3 ]", "[")):
            row = ROW + " " + bad
            for tail, kind in (("SOURCE PATH A.spi", "Directive"), ("LAYOUT PRIMARY TopA", "Directive"),
                               ("Keep = COPY 2", "LayerAssignment"), ("BoxA { COPY 1 }", "RuleCheckBlock"),
                               ("1 AND 2", "BinaryOp")):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        src = row + gap + tail
                        a = row.rindex(site)
                        self.check_diagnostics(src, [(SYNTAX, "error", a, a+len(site))])
                        tree, errors = parse_with_diagnostics(src)
                        error, = errors
                        self.assertEqual((error.code, error.start_offset, error.end_offset),
                                         ("parser.parse_error", a, a+len(site)))
                        roots = [tree.to_dict()]
                        if os.getenv("SVRF_NATIVE_EXE"):
                            roots.append(json.loads(self.native(src, "--ast", "--spans")))
                        for root in roots:
                            invalid, kept = root["statements"]
                            self.assertEqual((invalid["type"], offsets(invalid)), ("ErrorNode", (0, len(row))))
                            self.assertEqual((kept["type"], offsets(kept)), (kind, (len(row+gap), len(src))))

    def test_default_cell_requires_unambiguous_primary(self):
        wild = 'LAYOUT PRIMARY "Chip*"'
        self.check(ROW)
        self.check('LAYOUT PRIMARY INCLUDE "Primary.rul"\n' + ROW)
        self.check(wild + "\n" + ROW + " CELL ChipA")
        self.check(ROW + " " + wild, PRIMARY, ROW)
        self.check(wild + "\n" + ROW, PRIMARY, ROW)
        self.check("#IFDEF ALT\n" + wild + "\n#ELSE\n" + ROW + "\n#ENDIF")
        partial = "#IFDEF ALT\n" + wild + "\n#ENDIF\n" + ROW
        self.check(partial, PRIMARY, ROW, strict=False, severity="warning")
        self.check(partial, PRIMARY, ROW)
