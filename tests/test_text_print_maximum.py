"""Text transcript limits, overflow fields and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, text_print_maximum
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "TEXT PRINT MAXIMUM"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.text_print_maximum.duplicate"


class TextPrintMaximumTests(CrossParserChecks):
    def test_longest_head_without_stealing_definitions(self):
        rows = ['TEXT "Zeta" 7 8 21', HEAD + " 38", "TEXT PRINT PSEUDO", "TEXT Delta 3 9 22"]
        src = "\n".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual([n.source_text for n in tree.statements], rows)
        self.assertEqual([n.keywords for n in tree.statements],
                         [["TEXT"], HEAD.split(), ["TEXT", "PRINT"], ["TEXT"]])
        for tail in ("MAXIMUM = COPY 1", "MAXIMUM::Scope = COPY 1", "MAXIMUM { COPY 1 }"):
            with self.subTest(tail=tail):
                src = "TEXT PRINT\n" + tail
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], ["TEXT PRINT", tail])
                self.check(src, "semantic.directive.missing_argument", "TEXT PRINT")

    def test_count_and_separate_closed_switch(self):
        for count, value in (("aLl", "ALL"), ("+\n17", 17), ("28.0", 28), ("6", 6)):
            for gap in (" ", " /* split */ ", " // wrap\r\n  "):
                with self.subTest(count=count, gap=gap):
                    body = gap.join(("tExt", "pRiNt", "Maximum", count))
                    src = "TEXT PRINT USER\n" + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    switch, node = tree.statements
                    self.assertEqual((switch.keywords, switch.arguments), (["TEXT", "PRINT"], ["USER"]))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                    arg, = node.arguments
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(count), node.end_offset))
                    self.assertEqual(arg.source_text, count)
                    if value == "ALL":
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments), ("ALL", []))
                    else:
                        self.assertIsInstance(arg, ast.NumberLiteral)
                        self.assertEqual(arg.value, value)
        for choice in ("ALL", "PSEUDO", "USER"):
            src = HEAD + " ALL TEXT PRINT " + choice
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual(tree.statements[1].arguments, [choice])

    def test_all_destinations_and_roles(self):
        clauses = [('aLl::Port', "Primary_Only"), ('"Set B/log"', ""), ("Top.log", "ALL"),
                   ("../Aux-2.log", "hcell_only")]
        for gap in (" ", " /* note */ ", " // continuation\r\n "):
            with self.subTest(gap=gap):
                parts = [gap.join(filter(None, ("oVerFlow", name, mode))) for name, mode in clauses]
                body = gap.join([HEAD, "0", *parts])
                src = "  " + body + " // trailing"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual((node.source_text, node.start_offset, node.end_offset), (body, 2, len(body)+2))
                count, *options = node.arguments
                self.assertIsInstance(count, ast.NumberLiteral)
                self.assertEqual(count.value, 0)
                expected = [("scalar", count)]
                for option, (name, mode), raw in zip(options, clauses, parts, strict=True):
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.source_text), ("OVERFLOW", raw))
                    self.assertEqual((option.start_offset, option.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                    file, *flags = option.arguments
                    self.assertEqual((file.start_offset, file.end_offset), (src.index(name), src.index(name)+len(name)))
                    want = ast.StringLiteral(name[1:-1]) if name.startswith('"') else ast.TraceName(name)
                    self.assertTrue(file.structurally_equal(want))
                    expected.append(("literal", file))
                    if mode:
                        flag, = flags
                        self.assertIsInstance(flag, ast.GeometryOption)
                        self.assertEqual((flag.kind, flag.arguments), (mode.upper(), []))
                        self.assertEqual((flag.start_offset, flag.end_offset), (src.index(mode), option.end_offset))
                        expected.append(("literal", flag))
                    else:
                        self.assertEqual(flags, [])
                self.assertEqual(list(text_print_maximum.fields(node)), expected)

    def test_filename_spelling_and_keyword_guards(self):
        for name in ('"ALL"', '"overflow"', '"HCELL_ONLY"', '"Port A"', r'"A\\B.log"', "Text/Top.log",
                     "ALL-Data", "PRIMARY_ONLY/Run.2", "OVERFLOW::Cell", "TEXT:7", "bin::ALL", "42",
                     "$OUT/Notes", "${OUT}/Run-A", "%ROOT%/ports", "./Log.1"):
            with self.subTest(name=name):
                prefix = HEAD + " ALL OVERFLOW\n "
                src = prefix + name + " HCELL_ONLY"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                limit, option = node.arguments
                self.assertEqual(limit.kind, "ALL")
                file, mode = option.arguments
                self.assertEqual(mode.kind, "HCELL_ONLY")
                self.assertEqual((file.start_offset, file.end_offset), (len(prefix), len(prefix+name)))
                self.assertEqual(file.source_text, name)
                if name.startswith('"'):
                    self.assertIsInstance(file, ast.StringLiteral)
                    self.assertEqual(file.value, name[1:-1].replace("\\\\", "\\"))
                else:
                    self.assertIsInstance(file, ast.TraceName)
                    self.assertEqual(file.name, name)

    def test_range_and_zero_exception(self):
        self.check(HEAD, "semantic.directive.missing_argument", HEAD)
        for value, suffix in (("-1", ""), ("-\n 3", " OVERFLOW LogA"), ("1.25", ""), ("0", ""),
                              ("0", " OVERFLOW A ALL"), ("0", " OVERFLOW B HCELL_ONLY OVERFLOW C PRIMARY_ONLY")):
            with self.subTest(value=value, suffix=suffix):
                src = HEAD + " " + value + suffix
                self.trees(src)
                self.check(src, INVALID, value)
        self.check(HEAD + " 0 OVERFLOW Sink")
        self.check(HEAD + ' 2 OVERFLOW ""', INVALID, '""')

    def test_unique_destinations(self):
        self.check(HEAD + ' 2 OVERFLOW LogA OVERFLOW "loga" ALL')
        for suffix, code, site in (
            ('LogA OVERFLOW "LogA" ALL', DUPLICATE + "_filename", '"LogA"'),
            ('"LogA" ALL OVERFLOW LogA', DUPLICATE + "_filename", "LogA"),
            ('LogA OVERFLOW LogB', DUPLICATE + "_mode", "OVERFLOW LogB"),
            ('LogA ALL OVERFLOW LogB all', DUPLICATE + "_mode", "all"),
            ('LogA HCELL_ONLY OVERFLOW LogB Hcell_Only', DUPLICATE + "_mode", "Hcell_Only"),
            ('LogA PRIMARY_ONLY OVERFLOW LogB PRIMARY_ONLY', DUPLICATE + "_mode", "PRIMARY_ONLY"),
            ('A OVERFLOW B ALL OVERFLOW C PRIMARY_ONLY OVERFLOW D HCELL_ONLY OVERFLOW E', INVALID, "OVERFLOW E"),
        ):
            with self.subTest(suffix=suffix):
                src = HEAD + " 8 OVERFLOW " + suffix
                self.trees(src)
                self.check(src, code, site)

    def test_once_per_configuration(self):
        a, b = HEAD + " ALL", HEAD.lower() + " 7 OVERFLOW LogB"
        self.check(a + "\n" + a, DUPLICATE, a)
        self.check(a + " " + b, DUPLICATE, b)
        branches = f"#IFDEF Choice\n{a}\n#ELSE\n{b}\n#ENDIF"
        self.check(branches)
        self.check(branches + "\n" + a, DUPLICATE, a)
        partial = f"#IFDEF Choice\n{a}\n#ENDIF\n{b}"
        self.check(partial, DUPLICATE, b, strict=False, severity="warning")
        self.check(partial, DUPLICATE, b)

    def test_boundaries(self):
        for suffix in ("", " 4", " ALL OVERFLOW LogA", " 9 OVERFLOW LogB ALL"):
            body = HEAD + suffix
            for following in ("OVERFLOW = COPY 1", "ALL::Keep = COPY 1", "HCELL_ONLY { COPY 1 }",
                              "1 AND 2", "(1 AND 2) AND 3", "COPY 1", "LAYER Foil 3", "TEXT PRINT PSEUDO"):
                for gap in (" ", " // next\r\n "):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = body + gap + following
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements], [body, following])
                        self.check(src, None if suffix else "semantic.directive.missing_argument", body)
            if suffix:
                tree, _ = self.trees(body + " AND 1 2")
                self.assertEqual([n.source_text for n in tree.statements], [body, "AND 1 2"])

    def test_malformed_fields(self):
        for suffix, token in (('"ALL"', '"ALL"'), ("ALL::Aux", "ALL"), ("OVERFLOW A", "OVERFLOW"),
                              ("7 3", "3"), ("2 + 1", "+"), ("ALL ALL", "ALL"), ("4 OVERFLOW", ""),
                              ("ALL OVERFLOW HCELL_ONLY", "HCELL_ONLY"), ("2 OVERFLOW ALL", "ALL"),
                              ("2 OVERFLOW OVERFLOW F", "OVERFLOW"), ("1 OVERFLOW Bad::", "::"),
                              ('1 OVERFLOW "Open', '"Open'), ("2 OVERFLOW X ALL PRIMARY_ONLY", "PRIMARY_ONLY"),
                              ("2 OVERFLOW X ALL::Tail", "ALL"), ("2 OVERFLOW X\nExtra", "Extra")):
            with self.subTest(suffix=suffix):
                self.check(HEAD + " " + suffix, SYNTAX, token)

    def test_recovery(self):
        for suffix, token in ((" ALL::Layer", "ALL"), (" 3 OVERFLOW", None), (" 4 OVERFLOW Log::", "::"),
                              (" 7 OVERFLOW [ key = 3 ]", "["), (" 3 OVERFLOW A HCELL_ONLY ALL", "ALL")):
            body = HEAD + suffix
            for gap, tail in ((" ", "ALL::Keep = COPY 1"), ("\n", "RuleA { COPY 2 }"),
                              (" ", "1 AND 2"), ("\n", "TEXT PRINT USER"), (" ", "LAYER Keep 3")):
                with self.subTest(body=body, tail=tail):
                    src = body + gap + tail
                    start = body.rindex(token) if token else len(body + gap)
                    end = start + len(token or tail.split()[0].partition("::")[0])
                    self.check_diagnostics(src, [(SYNTAX, "error", start, end)])
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                     [("parser.parse_error", start, end)])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                         [("ErrorNode", (0, len(body))),
                                          (type(kept).__name__, (len(body+gap), len(src)))])
