"""Fieldsolver array grammar, scalar roles, and statement ownership."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics, typed_directives
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX FIELDSOLVER CELL_ARRAY"
BOUNDARY = "PEX FIELDSOLVER BOUNDARY"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"


class CellArrayTests(CrossParserChecks):
    def test_wrapped_image_options_and_spans(self):
        gap = " // wrap\r\n  "
        words = ["pex", "FieldSolver", "Cell_Array", "y", "negative", "Periodic", "By_Extent", "-8.5", "-2",
                 "Open_Boundary", "Positive", "REFLECTIVE", "By_Enclosure", "4", ".25"]
        src = gap.join(words)
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text), (HEAD.split(), src))
        index = 3
        for option, count in zip(node.arguments, (0, 0, 0, 2, 0, 0, 0, 2), strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, words[index].upper())
            self.assertEqual(option.source_text, gap.join(words[index:index+count+1]))
            start = len(gap.join(words[:index])) + len(gap)
            self.assertEqual((option.start_offset, option.end_offset), (start, start+len(option.source_text)))
            self.assertEqual(len(option.arguments), count)
            for value in option.arguments:
                index += 1
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual((value.value, value.source_text), (float(words[index]), words[index]))
            index += 1
        self.assertEqual(index, len(words))

    def test_image_and_ground_forms(self):
        for tail in ("X REFLECTIVE OPEN_BOUNDARY", "Y NEGATIVE PERIODIC", "X POSITIVE REFLECTIVE NEGATIVE PERIODIC",
                     "X PERIODIC BY_ENCLOSURE -2 0", "Y NEGATIVE GROUND 4 POSITIVE REFLECTIVE"):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src)
        for axis in ("x", "Y", "z"):
            for tail in ("negative Ground -4.2", "positive GROUND 3", "Positive Ground -1 NEGATIVE GROUND -3",
                         "Negative Ground 2 POSITIVE GROUND 9"):
                with self.subTest(axis=axis, tail=tail):
                    src = HEAD + " " + axis + "\n" + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertEqual(node.arguments[0].kind, axis.upper())
                    words = iter(tail.split())
                    for side, plane in zip(node.arguments[1::2], node.arguments[2::2], strict=True):
                        direction, mode, raw = next(words), next(words), next(words)
                        self.assertEqual((side.kind, side.source_text, side.arguments), (direction.upper(), direction, []))
                        self.assertEqual((plane.kind, plane.source_text), ("GROUND", mode + " " + raw))
                        number, = plane.arguments
                        self.assertIsInstance(number, ast.NumberLiteral)
                        self.assertEqual((number.value, number.source_text), (float(raw), raw))
                    self.assertIsNone(next(words, None))

    def test_scalar_roles_and_spelling(self):
        src = ("VARIABLE floorLimit -6\nVARIABLE upperLimit 12\n"
               + HEAD + " X PERIODIC BY_EXTENT floorLimit upperLimit\n"
               + HEAD + " Z Positive Ground (upperLimit / 2) Negative Ground floorLimit")
        tree, _ = self.trees(src)
        self.check(src)
        for node, texts in zip(tree.statements[-2:], (["floorLimit", "upperLimit"],
                                                     ["(upperLimit / 2)", "floorLimit"]), strict=True):
            words = tuple(node.keywords)
            family = typed_directives.family_for(words, node.arguments)
            roles = typed_directives.argument_roles(family, words, node)
            self.assertEqual([(role, field.source_text) for role, field in roles], [("scalar", t) for t in texts])
        src = (HEAD + ' X PERIODIC BY_EXTENT X::low Ground::"MaxVal"\n'
               + HEAD + ' Z NEGATIVE GROUND (NEGATIVE::"MiX" / 2)')
        tree, _ = self.trees(src)
        lo, hi = tree.statements[0].arguments[-1].arguments
        self.assertEqual((lo.source_text, hi.source_text), ("X::low", 'Ground::"MaxVal"'))
        self.assertIsInstance(tree.statements[1].arguments[-1].arguments[0], ast.BinaryOp)

    def test_scalar_diagnostics(self):
        self.check(HEAD + " Y REFLECTIVE BY_EXTENT 7 -1", INVALID, "-1")
        self.check(HEAD + " X PERIODIC BY_ENCLOSURE 8 2")
        self.check("VARIABLE low 8\n" + HEAD + " X PERIODIC BY_EXTENT low 7", INVALID, "7")
        self.check(HEAD + " Z NEGATIVE GROUND 2 POSITIVE GROUND 2", INVALID, "2")
        self.check(HEAD + " X POSITIVE GROUND -3 NEGATIVE GROUND 1", INVALID, "1")
        self.check("VARIABLE high 6\n" + HEAD + " Y NEGATIVE GROUND 8 POSITIVE GROUND high", INVALID, "high")
        for tail in ("X NEGATIVE GROUND ", "Y PERIODIC BY_ENCLOSURE 0 ", "X REFLECTIVE BY_EXTENT 1 "):
            with self.subTest(tail=tail):
                prefix = HEAD + " " + tail
                self.check(prefix + "NoLimit", "semantic.reference.scalar_undefined", "NoLimit")
                self.check(prefix + "later\nVARIABLE LATER 4", "semantic.variable.before_definition", "later")
                self.check(prefix + "(3 / 0)", "semantic.numeric.domain", "(3 / 0)")

    def test_axis_ownership(self):
        array = HEAD + " y NEGATIVE GROUND -5"
        boundary = BOUNDARY + " Y PERIODIC"
        for src in (array + "\n" + boundary, boundary + "\n" + array):
            self.trees(src)
            pos = src.index(boundary) + len(BOUNDARY) + 1
            self.check_diagnostics(src, [(SHAPE, "error", pos, pos+1)])
        other = HEAD + " y REFLECTIVE"
        self.check(array + "\n" + other, SHAPE, "y")
        self.check("#IFDEF A\n" + array + "\n#ELSE\n" + other + "\n#ENDIF")
        self.check("#IFDEF A\n" + array + "\n#ENDIF\n" + other, SHAPE, "y", strict=False, severity="warning")
        self.check("#IFDEF A\n" + array + "\n#ELSE\n" + boundary + "\n#ENDIF")
        self.check(HEAD + " Z POSITIVE GROUND 4\n" + array + "\n" + BOUNDARY + " X REFLECTIVE")

    def test_malformed_fields(self):
        for tail, site in (
            ("", ""), ("X", ""), ("XY PERIODIC", "XY"), ("X PERIODICAL", "PERIODICAL"),
            ("X::a PERIODIC", "X"), ("X POSITIVE", ""), ("X GROUND 4", "GROUND"),
            ("Z REFLECTIVE", "REFLECTIVE"), ("Z POSITIVE PERIODIC", "PERIODIC"),
            ("Z POSITIVE GROUND", ""), ("X POSITIVE GROUND NEGATIVE", "NEGATIVE"),
            ('Y NEGATIVE GROUND "5"', '"5"'), ("Y NEGATIVE GROUND (PERIODIC)", "("),
            ("Z POSITIVE GROUND 4 OPEN_BOUNDARY", "OPEN_BOUNDARY"),
            ("X NEGATIVE GROUND 2 BY_EXTENT 1 2", "BY_EXTENT"),
            ("Z NEGATIVE GROUND 1 NEGATIVE GROUND 2", "NEGATIVE"),
            ("X PERIODIC REFLECTIVE", "REFLECTIVE"), ("X POSITIVE REFLECTIVE PERIODIC", "PERIODIC"),
            ("X NEGATIVE PERIODIC NEGATIVE REFLECTIVE", "NEGATIVE"),
            ("Y POSITIVE REFLECTIVE NEGATIVE PERIODIC POSITIVE PERIODIC", "POSITIVE"),
            ("X REFLECTIVE BY_EXTENT 3", ""), ("Y PERIODIC BY_ENCLOSURE 2 OPEN_BOUNDARY", "OPEN_BOUNDARY"),
            ("X PERIODIC BY_EXTENT 1 2 BY_ENCLOSURE 3 4", "BY_ENCLOSURE"),
            ("X PERIODIC OPEN_BOUNDARY BY_EXTENT 0 1", "BY_EXTENT"),
            ("Y REFLECTIVE OPEN_BOUNDARY OPEN_BOUNDARY", "OPEN_BOUNDARY"),
            ("Z POSITIVE GROUND 3 4", "4"), ("Y PERIODIC 4", "4"),
        ):
            with self.subTest(tail=tail):
                src = (HEAD + " " + tail).rstrip()
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check(src, SYNTAX, site)

    def test_false_heads(self):
        prefix = "PEX FIELDSOLVER"
        for suffix in ("CELL_ARRAY_EXTRA X PERIODIC", '"CELL_ARRAY" X PERIODIC'):
            src = prefix + " " + suffix
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual((node.keywords, node.source_text), (["PEX"], src))
            self.check(src + "\n" + BOUNDARY + " X REFLECTIVE")
        for following in ("CELL_ARRAY = COPY M", "CELL_ARRAY { COPY M }", "CELL_ARRAY::Tag = COPY M"):
            with self.subTest(following=following):
                tree, _ = self.trees(prefix + " " + following)
                first, second = tree.statements
                self.assertEqual((first.source_text, second.source_text), (prefix, following))

    def test_adjacent_statements(self):
        for tail, following in (
            ("X REFLECTIVE", "BY_EXTENT = COPY M"),
            ("X PERIODIC", "OPEN_BOUNDARY::Here = COPY M"),
            ("Y NEGATIVE PERIODIC", "Positive { COPY M }"),
            ("Z NEGATIVE GROUND -2", "Positive AND M"),
            ("X REFLECTIVE BY_ENCLOSURE 1 2", "(M) AND M"),
            ("X PERIODIC OPEN_BOUNDARY", 'LAYOUT PATH "Run/MiX.gds"'),
            ("Y POSITIVE GROUND 6", BOUNDARY + " X REFLECTIVE"),
            ("Z POSITIVE GROUND 3", HEAD + " X PERIODIC"),
        ):
            for gap in (" ", " // end\r\n "):
                with self.subTest(tail=tail, following=following, gap=gap):
                    row = HEAD + " " + tail
                    tree, _ = self.trees(row + gap + following)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))

    def test_recovery_keeps_next_statement(self):
        for tail, following, site in (
            ("", "X = COPY M", "X"),
            ("X", "Periodic { COPY M }", "Periodic"),
            ("Y POSITIVE", "GROUND = COPY M", "GROUND"),
            ("Z NEGATIVE GROUND", "1 AND M", "1"),
            ("X REFLECTIVE BY_EXTENT 3", "Keep = COPY M", "Keep"),
            ("X POSITIVE GROUND (2 +", "LAYER Keep 9", "("),
            ("Y PERIODIC BY_ENCLOSURE 1 -", "Keep = COPY M", "-"),
            ("Z NEGATIVE GROUND 0\nBY_EXTENT\n3\n5", "Keep = COPY M", "BY_EXTENT"),
            ("X PERIODIC [fill = 3]", "LAYER Keep 5", "["),
        ):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    bad = (HEAD + " " + tail).rstrip()
                    src = bad + gap + following
                    self.check(src, SYNTAX, site)
                    tree, warnings = parse_with_diagnostics(src)
                    warning, = warnings
                    pos = src.rindex(site)
                    self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                     ("parser.parse_error", pos, pos+len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        error, kept = native["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(kept), (len(bad+gap), len(src)))
        bad = HEAD + " Z NEGATIVE GROUND Group::"
        src = bad + "\nKeep = COPY M"
        self.check(src, SYNTAX, "::")
        tree, _ = parse_with_diagnostics(src)
        self.assertEqual([node.source_text for node in tree.statements], [bad, "Keep = COPY M"])
