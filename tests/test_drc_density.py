"""Global density settings, reference roles and statement boundaries."""

from itertools import permutations, product
import json
import os

from svrf_parser import ast, drc_density, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DRC DENSITY"
FILTER = "INSIDE OF LAYER FILTER"
PREFIX = "FILE PREFIX"
DUPLICATE = "semantic.drc_density.duplicate"
SYNTAX = "validation.parse_error"


class DrcDensityTests(CrossParserChecks):
    def test_exact_head(self):
        self.assertEqual(drc_density.HEADS, {("DRC", "DENSITY")})
        for tail in ('"DENSITY"', "DENSITY2", "DENSITY::Map", "Density:Map", "Density-Map",
                     "density/Run", "density = COPY 1", "DENSITY { COPY 2 }"):
            with self.subTest(tail=tail):
                hit = match_tokens(list(Lexer("DRC " + tail).tokens()), 0)
                self.assertTrue(hit is None or hit[0].name != HEAD)

    def test_all_combinations_and_orders(self):
        rows = []
        for choices in product(("", "INTERSECTING YES", "INTERSECTING NO"), ("", FILTER + " 17"),
                               ("", PREFIX + " Run-42/"), ("", "PRINT YES", "PRINT NO")):
            settings = tuple(x for x in choices if x)
            if settings:
                self.check(HEAD + " " + " ".join(settings))
                rows.extend(permutations(settings))
        self.assertEqual(len(rows), 200)
        # Parse every ordering together to exercise boundaries without launching a process per permutation.
        src = "\n".join(HEAD + " " + " ".join(row) for row in rows)
        tree, _ = self.trees(src)
        for node, row in zip(tree.statements, rows, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual(node.source_text, HEAD + " " + " ".join(row))
            for option, raw in zip(node.arguments, row, strict=True):
                kind, token = raw.rsplit(" ", 1)
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text), (kind, raw))
                value, = option.arguments
                self.assertEqual(value.source_text, token)
                if kind == FILTER:
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual(value.value, 17)
                elif kind == PREFIX:
                    self.assertIsInstance(value, ast.TraceName)
                    self.assertEqual(value.name, token)
                else:
                    self.assertIsInstance(value, ast.GeometryOption)
                    self.assertEqual((value.kind, value.arguments), (token, []))

    def test_wrapped_fields_and_spans(self):
        gap = " // next\r\n  "
        declaration = 'LAYER Print::"Grid B" 7\n'
        pairs = (("pRint", "nO"), ("iNside of LAYER Filter", 'Print::"Grid B"'),
                 ("intersecting", "yEs"), ("file pRefix", '"Run Dir/Mix-"'))
        row = gap.join(["drC", "denSity", *(key.replace(" ", gap) + gap + raw for key, raw in pairs)])
        src = declaration + row + " // done"
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[-1]
        self.assertEqual((node.start_offset, node.end_offset), (len(declaration), len(declaration + row)))
        cursor = len(declaration + gap.join(["drC", "denSity"]))
        for option, (key, token) in zip(node.arguments, pairs, strict=True):
            field = key.replace(" ", gap) + gap + token
            start = cursor + len(gap)
            cursor = start + len(field)
            self.assertEqual((option.kind, option.source_text), (key.upper(), field))
            self.assertEqual((option.start_offset, option.end_offset), (start, cursor))
            value, = option.arguments
            self.assertEqual((value.start_offset, value.end_offset), (cursor - len(token), cursor))
            self.assertEqual(value.source_text, token)
        roles = list(drc_density.fields(node))
        self.assertEqual([role for role, _ in roles], ["literal", "layer", "literal", "literal"])
        self.assertEqual(roles[1][1].name, "PRINT::Grid B")
        self.assertEqual(roles[3][1].value, "Run Dir/Mix-")
        self.assertIn('Print::"Grid B"', SvrfPrinter().emit(tree))

    def test_literal_prefixes(self):
        for raw in ('"Print"', '"Reports/Some File."', "'Case-A/'", '"LAYER"', "Print/Run-A", "Layer/Foo_",
                    "File-B", "Inside::Table", "Out/r3/Log.", "$OUT/Top/", "${BASE}/Sub-2/", "../Work/", "Run42"):
            with self.subTest(raw=raw):
                row = HEAD + " FILE PREFIX\n" + raw + " PRINT YES"
                tree, _ = self.trees(row)
                self.check(row)
                prefix, switch = tree.statements[0].arguments
                self.assertEqual((prefix.kind, switch.kind), (PREFIX, "PRINT"))
                value, = prefix.arguments
                self.assertEqual(value.source_text, raw)
                self.assertEqual((value.start_offset, value.end_offset), (row.index(raw), row.index(raw) + len(raw)))
                if raw[0] in "\"'":
                    self.assertIsInstance(value, ast.StringLiteral)
                    self.assertEqual(value.value, raw[1:-1])
                else:
                    self.assertIsInstance(value, ast.TraceName)
                    self.assertEqual(value.name, raw)

    def test_filter_layers(self):
        prefix = HEAD + " " + FILTER + " "
        for raw in ('"PRINT"', "Print::Top", "File:8", '"Lower Wire"', "ThinFilm"):
            with self.subTest(raw=raw):
                src = "LAYER " + raw + " 9\n" + prefix + raw
                tree, _ = self.trees(src)
                self.check(src)
                value, = tree.statements[-1].arguments[0].arguments
                self.assertIsInstance(value, ast.StringLiteral if raw.startswith('"') else ast.LayerRef)
                self.assertEqual(value.source_text, raw)
        for raw in ("0", "1048575"):
            self.check(prefix + raw)
        self.check("LAYER Poly 2\nRegionA = COPY Poly\n" + prefix + "RegionA")
        for raw in ("NotDeclared", '"Unknown"', "Print::Absent"):
            self.check(prefix + raw, "semantic.reference.undefined", raw)
        for raw in ("1048576", "3.75"):
            self.check(prefix + raw, "semantic.drc_density.polygon", raw)
        for kind in ("2", "3"):
            self.check("Other = DFM EMPTY " + kind + "\n" + prefix + "Other", "semantic.drc_density.polygon", "Other")
        local = "#IFDEF ENABLE\nLAYER Guarded 4\n"
        self.check(local + prefix + "Guarded\n#ENDIF")
        self.check(local + "#ENDIF\n" + prefix + "Guarded", "semantic.reference.conditional", "Guarded")

    def test_setting_ownership(self):
        for first, second in (("INTERSECTING YES", "intersecting NO"), ("PRINT YES", "Print yes"),
                              (FILTER + " 10", FILTER + " 12"), (PREFIX + " A_", PREFIX + ' "B_/"')):
            with self.subTest(key=first):
                a, b = HEAD + " " + first, HEAD + " " + second
                self.check(a + " " + second, DUPLICATE, second)
                self.check(a + "\n" + b, DUPLICATE, second)
                arm = "#IFDEF ACTIVE\n" + a + "\n"
                disjoint = arm + "#ELSE\n" + b + "\n#ENDIF"
                self.trees(disjoint)
                self.check(disjoint)
                self.check(disjoint + "\n" + a, DUPLICATE, first)
                partial = arm + "#ENDIF\n" + b
                self.check(partial, DUPLICATE, second, strict=False, severity="warning")
                self.check(partial, DUPLICATE, second)
        separate = " ".join(HEAD + " " + field for field in
                            ("PRINT NO", FILTER + " 4", PREFIX + " Dir/", "INTERSECTING YES"))
        tree, _ = self.trees(separate)
        self.assertEqual(len(tree.statements), 4)
        self.check(separate)

    def test_adjacent_statements(self):
        for tail in ("PRINT = COPY 2", "Inside::grid = COPY 2", "File { COPY 3 }", "LAYER Next 4",
                     "PRINT AND 2", "(1) AND 2", "AND 1 2", "INSIDE EDGE 1 2", "1 INSIDE 2",
                     "COPY 1", "DENSITY 1 > .25", HEAD + " INTERSECTING YES"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    row = HEAD + " PRINT NO"
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, tail))
                    self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))
                    if tail.startswith("DENSITY"):
                        self.assertIsInstance(second, ast.DRCOp)
                        self.assertEqual(second.op, "DENSITY")
                    self.check(src)

    def test_missing_setting_preserves_next_statement(self):
        self.check(HEAD, "semantic.directive.missing_argument", HEAD)
        for tail in ("Print = COPY 2", "Inside::Next = COPY 3", "LAYER Kept 9", "DENSITY 1 > .3",
                     "(1) AND 2", HEAD + " INTERSECTING NO"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    src = HEAD + gap + tail
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertEqual((first.arguments, first.source_text, second.source_text), ([], HEAD, tail))
                    self.check_diagnostics(src, [("semantic.directive.missing_argument", "error", 0, len(HEAD))])

    def test_malformed_fields(self):
        for key in (FILTER, PREFIX):
            self.check(HEAD + " " + key + ' ""', "semantic.directive.invalid_value", '""')
        for fields, site in (
            ("PRINT", ""), ("INTERSECTING", ""), ("PRINT 1", "1"), ('INTERSECTING "YES"', '"YES"'),
            ("PRINT true", "true"), ("PRINT Yes::X", "Yes"), ("INTERSECTING PRINT NO", "PRINT"),
            ("FILE", ""), ("FILE wrong", "wrong"), (PREFIX, ""), (PREFIX + " PRINT NO", "PRINT"),
            (PREFIX + " [ x = COPY 2 ]", "["), (PREFIX + " Run/ extra", "extra"),
            ("INSIDE", ""), ("INSIDE OF", ""), ("INSIDE OF LAYER", ""), ("INSIDE OF LAYER X", "X"),
            ("INSIDE OF BAD", "BAD"), (FILTER, ""), (FILTER + " FILE PREFIX X", "FILE"),
            (FILTER + " (1)", "("), (FILTER + " 1 2", "2"), (FILTER + " 1,2", ","),
            ("PRINT NO\nBAD", "BAD"), ("PRINT YES NO", "NO"), ('"PRINT" YES', '"PRINT"'),
        ):
            with self.subTest(fields=fields):
                self.check(HEAD + " " + fields, SYNTAX, site)

    def test_recovery(self):
        for bad, site in (("PRINT", None), (PREFIX, None), (FILTER, None), ("INTERSECTING bad", "bad"),
                          (FILTER + " Map::", "::"), (PREFIX + " Out::", "::"),
                          ("PRINT bad\n" + FILTER + " 2", "bad"), ("PRINT [ tmp = COPY 2 ]", "[")):
            for tail in ("Print = COPY 1", "RC { COPY 2 }", "LAYER Kept 9", "1 AND 2", HEAD + " PRINT YES"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        self.assert_recovery(HEAD + " " + bad, gap, tail, site)
        self.assert_recovery(HEAD + " INSIDE OF", "\n", "LAYER Kept 9", None)

    def assert_recovery(self, row, gap, tail, site):
        src = row + gap + tail
        token = site or tail.split()[0]
        start = row.index(site) if site else len(row + gap)
        self.check_diagnostics(src, [(SYNTAX, "error", start, start + len(token))])
        tree, diagnostics = parse_with_diagnostics(src)
        diagnostic, = diagnostics
        self.assertEqual((diagnostic.code, diagnostic.start_offset, diagnostic.end_offset),
                         ("parser.parse_error", start, start + len(token)))
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            left, right = root["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(row))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(row + gap), len(src))))
