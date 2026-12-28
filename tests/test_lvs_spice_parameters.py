"""SPICE parameter field ownership, validation and statement recovery."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


IGNORE = "LVS SPICE IGNORE PARAMETER"
RENAME = "LVS SPICE RENAME PARAMETER"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
CONFLICT = "semantic.lvs_spice.conflicting_rename"


class SpiceParametersTests(CrossParserChecks):
    def test_ignore_preserves_name_spelling(self):
        src = ('lVs /* gap */ spice\nignore parameter FirstKey "Other key" // wrap\r\n'
               '  layout::Left Source:\nMiXeD Flag::"Two Words"')
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, IGNORE.split())
        self.assertEqual(node.source_text, src)
        first, quoted, left, mixed, last = node.arguments
        self.assertIsInstance(quoted, ast.StringLiteral)
        self.assertEqual((quoted.value, quoted.source_text), ("Other key", '"Other key"'))
        for name, text in ((first, "FirstKey"), (left, "layout::Left"),
                           (mixed, "Source:\nMiXeD"), (last, 'Flag::"Two Words"')):
            self.assertIsInstance(name, ast.TraceName)
            self.assertEqual(name.name, text.replace("\n", ""))
            self.assertEqual((name.start_offset, name.end_offset), (src.index(text), src.index(text)+len(text)))

    def test_rename_names_selectors_and_flags(self):
        for kind in ("c", "D", "J", "L", "M", "q", "R", "sUbCkT", "X"):
            with self.subTest(kind=kind):
                model = '"Cell One"' if kind in {"sUbCkT", "X"} else "Source::MiXeD"
                selector = kind + " /* type */\n(\n" + model + "\n)"
                flags = "left RIGHT layout Source comment NoComment".split()
                src = ('lvs spice rename\nparameter\nLeft::InKey\n"Target Key"\n'
                       + selector + "\n" + " // next\r\n".join(flags))
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, RENAME.split())
                self.assertEqual(node.source_text, src)
                old, new, device, *tail = node.arguments
                self.assertIsInstance(old, ast.TraceName)
                self.assertEqual((old.name, old.source_text), ("Left::InKey", "Left::InKey"))
                self.assertIsInstance(new, ast.StringLiteral)
                self.assertEqual((new.value, new.source_text), ("Target Key", '"Target Key"'))
                self.assertIsInstance(device, ast.DeviceSelector)
                self.assertEqual(device.source_text, selector)
                self.assertIsInstance(device.component_type, ast.TraceName)
                self.assertEqual((device.component_type.name, device.component_type.source_text), (kind, kind))
                subtype = device.component_subtype
                self.assertEqual(subtype.source_text, model)
                if model.startswith('"'):
                    self.assertIsInstance(subtype, ast.StringLiteral)
                    self.assertEqual(subtype.value, model[1:-1])
                else:
                    self.assertIsInstance(subtype, ast.TraceName)
                    self.assertEqual(subtype.name, model)
                for field, word in zip(tail, flags, strict=True):
                    self.assertIsInstance(field, ast.GeometryOption)
                    self.assertEqual((field.kind, field.arguments, field.source_text), (word.upper(), [], word))

    def test_unqualified_types_and_positional_letters(self):
        letters = "C D J L M Q R V SUBCKT X".split()
        src = RENAME + " r X " + " ".join(letters) + " PARAM OPTIONS RIGHT SOURCE NOCOMMENT"
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        old, new, *options = node.arguments
        self.assertEqual((old.name, new.name), ("r", "X"))
        for item, letter in zip(options[:len(letters)], letters, strict=True):
            self.assertIsInstance(item, ast.DeviceSelector)
            self.assertEqual(item.component_type.name, letter)
            self.assertIsNone(item.component_subtype)
            self.assertEqual(item.source_text, letter)
        self.assertEqual([f.kind for f in options[len(letters):]],
                         ["PARAM", "OPTIONS", "RIGHT", "SOURCE", "NOCOMMENT"])

    def test_adjacent_statements(self):
        prefix = "LAYER Base 1\nLAYER Lid 2\n"
        for row in (IGNORE + ' First "Other"', RENAME + " InKey OutKey M(Mdl) LEFT"):
            for following in ("Left = COPY Base", "layout::Choice = COPY Base", "Source { COPY Base }",
                              '"X" { COPY Base }', "Base AND Lid", "LAYER Keep 7", "SOURCE PRIMARY Chip",
                              "LAYOUT PATH Inputs", IGNORE + " More", RENAME + " OtherKey NextKey"):
                for gap in (" ", " // end\r\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = prefix + row + gap + following
                        self.check(src)
                        tree, _ = self.trees(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(prefix+row), len(prefix+row+gap)))

    def test_missing_required_parameters(self):
        for row in (IGNORE, RENAME, RENAME + ' "Input Key"'):
            for following in ("", " LAYER Keep 7", "\nLAYER Keep 7", "\nSOURCE PRIMARY Chip"):
                with self.subTest(row=row, following=following):
                    src = row + following
                    self.check(src, MISSING, row)
                    self.check(src, MISSING, row, strict=False)
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[0].source_text, row)
                    self.assertEqual(len(tree.statements), 1 + bool(following))

    def test_invalid_name_sites(self):
        for row, site in ((IGNORE + ' First ""', '""'), (RENAME + ' "" key', '""'),
                          (RENAME + ' Key ""', '""'), (RENAME + ' InKey OutKey X("")', '""'),
                          (RENAME + " 15 Name", "15"), (RENAME + " Key 2.5", "2.5"),
                          (RENAME + ' Key "-3.1e-8"', '"-3.1e-8"'), (RENAME + " Key LAYOUT", "LAYOUT"),
                          (RENAME + " Key LEFT", "LEFT")):
            with self.subTest(row=row):
                self.trees(row)
                self.check(row, INVALID, site)
        self.check(RENAME + ' "LAYOUT" "LEFT" C')

    def test_invalid_fields_and_repeated_options(self):
        base = RENAME + " FromKey ToKey "
        for bad, site in (("V(mdl)", "("), ("PARAM(mdl)", "("), ("OPTIONS(mdl)", "("),
                          ("R M(mdl)", "("), ("X SUBCKT(cellA)", "("), ("M(mdl) R", "R"),
                          ("X(cellA) PARAM", "PARAM"), ("SUBCKT(cellA) X", "X"),
                          ("M()", ")"), ("Q(a b)", "b"), ("R(mdl", ""), ("(mdl)", "("),
                          ("M M", "M"), ("PARAM PARAM", "PARAM"), ("OPTIONS OPTIONS", "OPTIONS"),
                          ("LEFT LEFT", "LEFT"), ("SOURCE SOURCE", "SOURCE"),
                          ("COMMENT COMMENT", "COMMENT"), ("RIGHT LEFT", "LEFT"),
                          ("SOURCE LAYOUT", "LAYOUT"), ("NOCOMMENT COMMENT", "COMMENT"),
                          ("LEFT PARAM", "PARAM"), ("LAYOUT RIGHT", "RIGHT"),
                          ("M EXTRA", "EXTRA"), ("X\nEXTRA", "EXTRA"), ('M "extra"', '"extra"'),
                          ("LEFT::fake", "LEFT"), ("M 123", "123")):
            with self.subTest(bad=bad):
                self.check(base + bad, "validation.parse_error", site)
                with self.assertRaises(ParseError):
                    parse(base + bad, strict=True)
        for tail, site in ((" 42", "42"), (" Alpha,Beta", ","), (" A(B)", "(")):
            self.check(IGNORE + tail, "validation.parse_error", site)

    def test_malformed_clause_recovery(self):
        base = RENAME + " InKey OutKey "
        for bad, site in ((base + "V(\nmdl\n) LEFT", "("), (base + "M(\n)\nLAYOUT\nSOURCE", ")"),
                          (base + "Q(mdl) R\nLEFT", "R"), (base + "PARAM\nPARAM", "PARAM"),
                          (base + "X(cellA", None), (base + "M (", None), (IGNORE + " First,bad", ",")):
            for following in ("LAYER Keep 7", "Keep = COPY Base", "Keep { COPY Base }"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, following=following, gap=gap):
                        src = bad + gap + following
                        token = site or following.split()[0]
                        pos = bad.rindex(site) if site else len(bad + gap)
                        self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+len(token))])
                        tree, warnings = parse_with_diagnostics(src)
                        warning, = warnings
                        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                         ("parser.parse_error", pos, pos+len(token)))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            native = json.loads(self.native(src, "--ast", "--spans"))
                            err, kept = native["statements"]
                            self.assertEqual((err["type"], offsets(err)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual(offsets(kept), (len(bad+gap), len(src)))

    def test_rename_domains(self):
        for first, second in (("", "M(mdl) LEFT"), ("R(mdl)", "R"), ("C V", "V X"),
                              ("PARAM OPTIONS", "OPTIONS RIGHT"), ("SUBCKT", "SUBCKT(BlockA)"),
                              ("X LEFT LAYOUT", "X LEFT RIGHT LAYOUT SOURCE")):
            with self.subTest(first=first, second=second):
                src = f"{RENAME} RawKey A1 {first}\n{RENAME} rawKey B1 {second}"
                self.trees(src)
                self.check(src, CONFLICT, "rawKey")
        for first, second in (("M", "Q"), ("C(mdlA)", "C(mdlB)"), ("SUBCKT", "X"),
                              ("PARAM", "OPTIONS"), ("LEFT", "RIGHT"), ("LAYOUT", "SOURCE"),
                              ("COMMENT", "NOCOMMENT")):
            with self.subTest(first=first, second=second):
                src = f"{RENAME} RawKey A1 {first}\n{RENAME} RawKey B1 {second}"
                self.trees(src)
                self.check(src)
        self.check(f"{RENAME} RawKey A1\n{RENAME} Another A1")

    def test_case_and_conditional_renames(self):
        prefix = "SOURCE CASE YES\n"
        for selector in ("X", "M"):
            src = (prefix + f"{RENAME} GainKey A1 {selector} SOURCE\n"
                   f"{RENAME} gainKey A2 {selector} SOURCE")
            self.check(src, CONFLICT if selector == "M" else None, "gainKey")
        one = RENAME + " OldKey A1"
        two = RENAME + " OldKey A2"
        self.check(f"#IFDEF FLAG\n{one}\n#ELSE\n{two}\n#ENDIF")
        possible = f"#IFDEF FLAG\n{one}\n#ENDIF\n{two}"
        self.check(possible, CONFLICT, "OldKey", strict=False, severity="warning")
        self.check(possible, CONFLICT, "OldKey")
