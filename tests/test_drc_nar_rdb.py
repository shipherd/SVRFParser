"""Global ratio database switches, literal prefix names and statement ownership."""

from itertools import permutations, product
import json
import os

from svrf_parser import ast, drc_nar_rdb, parse, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.exceptions import ParseError
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DRC NAR RDB"
PREFIX = "FILE PREFIX"
DUPLICATE = "semantic.drc_nar_rdb.duplicate"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class DrcNarRdbTests(CrossParserChecks):
    def test_exact_head(self):
        self.assertEqual(drc_nar_rdb.HEADS, {tuple(HEAD.split())})
        for tail in ('"RDB"', "RDBX", "RDB:7", "RDB::Key", "RDB = COPY 1", "RDB { COPY 1 }"):
            with self.subTest(tail=tail):
                hit = match_tokens(list(Lexer("DRC NAR " + tail).tokens()), 0)
                self.assertTrue(hit is None or hit[0].name != HEAD)
        for suffix in ("-Extra", "/Extra"):
            tail = "KeepX { COPY 1 }"
            tree, _ = parse_with_diagnostics(HEAD + suffix + " " + tail)
            first, kept = tree.statements
            self.assertFalse(isinstance(first, ast.Directive) and first.keywords == HEAD.split())
            self.assertEqual(kept.source_text, tail)

    def test_all_nonempty_subsets_modes_and_orders(self):
        rows = []
        for options in product(("", "DETAILED YES", "DETAILED NO"), ("", PREFIX + " RunX"),
                               ("", "ALL LAYERS NO", "ALL LAYERS YES")):
            selected = tuple(x for x in options if x)
            if selected:
                self.check(HEAD + " " + " ".join(selected))
                rows.extend(permutations(selected))
        self.assertEqual(len(rows), 45)
        tree, _ = self.trees("\n".join(HEAD + " " + " ".join(row) for row in rows))
        for node, row in zip(tree.statements, rows, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual(node.source_text, HEAD + " " + " ".join(row))
            for option, field in zip(node.arguments, row, strict=True):
                key, token = field.rsplit(" ", 1)
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text), (key, field))
                value, = option.arguments
                self.assertEqual(value.source_text, token)
                if key == PREFIX:
                    self.assertIsInstance(value, ast.TraceName)
                    self.assertEqual(value.name, token)
                else:
                    self.assertIsInstance(value, ast.GeometryOption)
                    self.assertEqual((value.kind, value.arguments), (token, []))

    def test_wrapped_fields_and_spans(self):
        gap = " // next\r\n  "
        initial = "LAYER WireX 9\n"
        command = gap.join(("dRc", "nAr", "rdB"))
        pairs = (("aLl lAyErs", "nO"), ("File PreFix", 'File /* mid */\n:: "Tag A":07'), ("detAiled", "YeS"))
        fields = [key.replace(" ", gap) + gap + raw for key, raw in pairs]
        row = gap.join([command, *fields])
        src = initial + row + " // end"
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[-1]
        self.assertEqual((node.start_offset, node.end_offset), (len(initial), len(initial + row)))
        pos = len(initial + command)
        for option, field, (key, raw) in zip(node.arguments, fields, pairs, strict=True):
            start = pos + len(gap)
            pos = start + len(field)
            self.assertEqual((option.kind, option.source_text), (key.upper(), field))
            self.assertEqual((option.start_offset, option.end_offset), (start, pos))
            value, = option.arguments
            self.assertEqual((value.start_offset, value.end_offset, value.source_text), (pos-len(raw), pos, raw))
        roles = list(drc_nar_rdb.fields(node))
        self.assertEqual([role for role, _ in roles], ["literal"]*3)
        self.assertEqual((roles[0][1].kind, roles[1][1].name, roles[2][1].kind),
                         ("NO", 'File::"Tag A":07', "YES"))

    def test_prefix_is_one_literal_name(self):
        for token, expected in (
            ("CaseX", ast.TraceName("CaseX")), ("Mixed.Log_", ast.TraceName("Mixed.Log_")),
            ("ALL::Tag", ast.TraceName("ALL::Tag")), ("Detailed:03", ast.TraceName("Detailed:03")),
            ('"Block X"::Layer', ast.TraceName('"Block X"::Layer')),
            ("Layer:\nTagX", ast.TraceName("Layer:TagX")),
            ('"DETAILED"', ast.StringLiteral("DETAILED")), ("'007'", ast.StringLiteral("007")),
            ('"Case A/Run-?"', ast.StringLiteral("Case A/Run-?")),
            (r'"a\"b"', ast.StringLiteral('a"b')),
        ):
            with self.subTest(token=token):
                before = HEAD + " FILE PREFIX\n"
                src = before + token + " ALL LAYERS YES"
                tree, _ = self.trees(src)
                self.check(src)
                prefix, switch = tree.statements[0].arguments
                self.assertEqual((prefix.kind, switch.kind), (PREFIX, "ALL LAYERS"))
                name, = prefix.arguments
                self.assertTrue(name.structurally_equal(expected))
                self.assertEqual((name.start_offset, name.end_offset), (len(before), len(before + token)))
                self.assertEqual(name.source_text, token)
        self.check(HEAD + " FILE PREFIX CaseX\nOutX = COPY CaseX", "semantic.reference.undefined", "CaseX")

    def test_repeated_settings_by_branch(self):
        for first, second in (("DETAILED NO", "detailed YES"), ("ALL LAYERS YES", "All Layers YES"),
                              (PREFIX + " TagX", 'File Prefix "X"')):
            with self.subTest(first=first):
                a, b = HEAD + " " + first, HEAD + " " + second
                self.check(a + " " + second, DUPLICATE, second)
                self.check(a + "\n" + b, DUPLICATE, second)
                arm = "#IFDEF EnableX\n" + a + "\n"
                disjoint = arm + "#ELSE\n" + b + "\n#ENDIF"
                self.trees(disjoint)
                self.check(disjoint)
                self.check(disjoint + "\n" + a, DUPLICATE, first)
                partial = arm + "#ENDIF\n" + b
                self.check(partial, DUPLICATE, second, strict=False, severity="warning")
                self.check(partial, DUPLICATE, second)
        self.check(" ".join(HEAD + " " + f for f in ("DETAILED NO", PREFIX + " TagX", "ALL LAYERS NO")))

    def test_local_ratio_fields_are_not_global_settings(self):
        inputs = "LAYER WireX 2\nLAYER PlateX 3\n"
        local = 'NET AREA RATIO WireX PlateX > 1 RDB ONLY "stats" MAG 2 BY LAYER DETAILED WireX MAXIMUM 4'
        global_row = HEAD + " DETAILED NO ALL LAYERS YES FILE PREFIX TagX"
        for body in (global_row + " " + local, local + "\n" + global_row,
                     global_row + "\nCheckX { " + local + " }"):
            with self.subTest(body=body):
                src = inputs + body
                tree, _ = self.trees(src)
                self.check(src)
                control, = (n for n in tree.statements if isinstance(n, ast.Directive))
                self.assertEqual(control.source_text, global_row)
                report, = (n for n in tree.walk() if isinstance(n, ast.RatioReport))
                self.assertEqual((report.destination.value, report.only), ("stats", True))
                mag, detail, layer = report.fields
                self.assertEqual((mag.kind, mag.arguments[0].value, detail.kind), ("MAG", 2, "BY LAYER DETAILED"))
                self.assertEqual((layer.layer.name, layer.maximum.value), ("WIREX", 4))
        # The local BY LAYER syntax still requires an explicit report layer.
        op = 'NET AREA RATIO WireX PlateX > 1 RDB "stats"'
        self.check(inputs + global_row + "\n" + op)
        self.check(inputs + global_row + "\n" + op + " BY LAYER", "semantic.ratio.by_layer", "BY LAYER")

    def test_statement_boundaries_and_missing_settings(self):
        self.check(HEAD, MISSING, HEAD)
        for tail in ("File = COPY 1", "Detailed::Key = COPY 2", "ALL { COPY 1 }", '"Check X" { COPY 2 }',
                     "LAYER KeepX 8", "1 AND 2", "(1) AND 2", "AND 1 2", "COPY 2", HEAD + " DETAILED NO"):
            for gap in (" ", " // next\n"):
                for row in (HEAD, HEAD + " ALL LAYERS NO", HEAD + " FILE PREFIX Xname"):
                    with self.subTest(tail=tail, gap=gap, row=row):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))
                        if row == HEAD:
                            self.assertEqual(first.arguments, [])
                            self.check_diagnostics(src, [(MISSING, "error", 0, len(HEAD))])
                        else:
                            self.check(src)

    def test_bad_fields(self):
        self.check(HEAD + ' FILE PREFIX ""', "semantic.directive.invalid_value", '""')
        for bad, site in (
            ("YES", "YES"), ("DETAILED", ""), ("DETAILED 1", "1"), ('DETAILED "YES"', '"YES"'),
            ("DETAILED YES NO", "NO"), ("DETAILED YES::X", "YES"), ("DETAILED ALL LAYERS YES", "ALL"),
            ("FILE", ""), ("FILE bogus", "bogus"), (PREFIX, ""), (PREFIX + " DETAILED NO", "DETAILED"),
            (PREFIX + " ALL LAYERS YES", "ALL"), (PREFIX + " 42", "42"), (PREFIX + " X?", "X?"),
            (PREFIX + " $TagX", "$"), (PREFIX + " FolderX/TagX", "/"), (PREFIX + " A B", "B"),
            ("ALL", ""), ("ALL bogus", "bogus"), ("ALL LAYERS", ""), ("ALL LAYERS maybe", "maybe"),
            ("ALL LAYERS YES FILE PREFIX TestX\nextra", "extra"), ('"DETAILED" NO', '"DETAILED"'),
        ):
            with self.subTest(bad=bad):
                self.check(HEAD + " " + bad, SYNTAX, site)

    def test_recovery(self):
        for bad, site in (("DETAILED", None), ("FILE", None), (PREFIX, None), ("ALL", None), ("ALL LAYERS", None),
                          ("DETAILED bogus FILE PREFIX TagX", "bogus"), (PREFIX + " TraceX::", "::"),
                          (PREFIX + " [ tmp = COPY 1 ]", "["), ("ALL LAYERS (tmp = COPY 1)", "(")):
            for tail in ("Prefix = COPY 1", "Layers { COPY 2 }", "LAYER KeptX 9", "1 AND 2", HEAD + " DETAILED YES"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        self.assert_recovery(HEAD + " " + bad, gap, tail, site)
        self.assert_recovery(HEAD + ' FILE PREFIX "open', "\n", "KeepX { COPY 1 }", '"open')

    def assert_recovery(self, row, gap, tail, site):
        src = row + gap + tail
        start = row.rindex(site) if site else len(row + gap)
        end = start + len(site or tail.split()[0])
        self.check_diagnostics(src, [(SYNTAX, "error", start, end)])
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        diagnostic, = diagnostics
        self.assertEqual((diagnostic.code, diagnostic.start_offset, diagnostic.end_offset),
                         ("parser.parse_error", start, end))
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row+gap), len(src)))])
