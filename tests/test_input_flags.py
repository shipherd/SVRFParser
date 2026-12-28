"""Input warning switches, limits, statement boundaries and configuration scope."""

import json
import os

from svrf_parser import ast, input_flags, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


LIMITED = ("Acute", "Angled", "OffGrid", "Skew")
SHAPES = (*LIMITED, "Nonsimple")
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.input_flags.duplicate"
SYNTAX = "validation.parse_error"


class InputFlagTests(CrossParserChecks):
    def assert_site(self, node, src, spelling):
        pos = src.index(spelling)
        self.assertEqual((node.start_offset, node.end_offset, node.source_text), (pos, pos+len(spelling), spelling))

    def test_heads_and_modes(self):
        self.assertEqual(input_flags.HEADS, {("FLAG", shape.upper()) for shape in SHAPES})
        for shape in SHAPES:
            for mode in ("nO", "yEs"):
                with self.subTest(shape=shape, mode=mode):
                    row = "fLaG // head\r\n " + shape + " /* gap */ " + mode
                    src = "  " + row + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, ["FLAG", shape.upper()])
                    self.assert_site(node, src, row)
                    arg, = node.arguments
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments), (mode.upper(), []))
                    self.assert_site(arg, src, mode)
                    self.assertEqual(list(input_flags.fields(node)), [("literal", arg)])

    def test_warning_options(self):
        for shape in LIMITED:
            for value, number in (("aLL", None), ("+ // sign\n 37", 37), ("2.4e1", 24), ("1", 1)):
                for listing in (False, True) if shape in ("Acute", "Skew") else (False,):
                    with self.subTest(shape=shape, value=value, listing=listing):
                        limit = "MaXimum /* gap */\n wArnINgs // limit\r\n " + value
                        tail = "LiSt // wrap\n All"
                        row = "fLaG " + shape + " YeS\n " + limit + (" " + tail if listing else "")
                        src = "\n  " + row + " // done"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assert_site(node, src, row)
                        mode, option, *rest = node.arguments
                        self.assertEqual((mode.kind, option.kind), ("YES", "MAXIMUM WARNINGS"))
                        self.assert_site(option, src, limit)
                        child, = option.arguments
                        self.assert_site(child, src, value)
                        if number is None:
                            self.assertIsInstance(child, ast.GeometryOption)
                            self.assertEqual((child.kind, child.arguments), ("ALL", []))
                        else:
                            self.assertIsInstance(child, ast.NumberLiteral)
                            self.assertEqual(child.value, number)
                        roles = [("literal", mode), ("literal" if number is None else "scalar", child)]
                        if listing:
                            flag, = rest
                            self.assertEqual((flag.kind, flag.arguments), ("LIST ALL", []))
                            self.assert_site(flag, src, tail)
                            roles.append(("literal", flag))
                        else:
                            self.assertEqual(rest, [])
                        self.assertEqual(list(input_flags.fields(node)), roles)
        for shape in ("Acute", "Skew"):
            self.check("fLaG " + shape + " yEs /* without limit */ List All")

    def test_polygon_and_closed_path(self):
        for mode in ("YeS", "nO"):
            row = "Flag NonSimple /* shape */ PolYgon\n " + mode
            path = "Flag NonSimple // alternate\n PaTh " + mode
            src = row + " " + path
            tree, _ = self.trees(src)
            self.check(src)
            polygon, closed = tree.statements
            self.assertEqual(polygon.keywords, ["FLAG", "NONSIMPLE"])
            self.assertEqual([o.kind for o in polygon.arguments], ["POLYGON", mode.upper()])
            self.assert_site(polygon, src, row)
            self.assert_site(polygon.arguments[0], src, "PolYgon")
            self.assert_site(polygon.arguments[1], src, mode)
            self.assert_site(closed, src, path)
            self.assertEqual(closed.keywords, ["FLAG", "NONSIMPLE", "PATH", mode.upper()])
            self.assertEqual(closed.arguments, [])
        for suffix, code in (("", MISSING), (" Other", INVALID), (" Yes No", "semantic.directive.argument_shape")):
            row = "Flag NonSimple Path" + suffix
            self.check(row, code, row)

    def test_positive_integer(self):
        for value in ("0", "-6", "- // sign\n 13", "0.25", "4.5", "+19e-1"):
            with self.subTest(value=value):
                src = "Flag Skew Yes Maximum Warnings " + value + " List All"
                tree, _ = self.trees(src)
                self.assert_site(tree.statements[0].arguments[1].arguments[0], src, value)
                for strict in (False, True):
                    self.check(src, INVALID, value, strict=strict)

    def test_guarded_heads(self):
        for shape in SHAPES:
            for tail in (" = COPY 6", "::Out = COPY 8", " { COPY 9 }"):
                src = "Flag " + shape + tail
                with self.subTest(src=src):
                    self.assertIsNone(match_tokens(list(Lexer(src).tokens()), 0))
                    tree, _ = self.trees(src)
                    self.assertEqual([s.source_text for s in tree.statements], ["Flag", shape+tail])
        for word in ("Path", "Polygon", "Yes", "No"):
            for suffix in (" = COPY 6", "::Out = COPY 8", " { COPY 9 }"):
                row = "Flag NonSimple"
                tail = word + suffix
                src = row + " " + tail
                with self.subTest(tail=tail):
                    tree, _ = self.trees(src)
                    self.assertEqual([s.source_text for s in tree.statements], [row, tail])
                    self.check(src, MISSING, row)

    def test_statement_boundaries(self):
        for row in ("Flag Angled Yes", "Flag Offgrid Yes Maximum Warnings 23", "Flag Skew Yes List All",
                    "Flag Acute Yes Maximum Warnings All", "Flag NonSimple Polygon No"):
            for gap in (" ", " // next\r\n "):
                for tail in ("List = COPY 2", "Maximum::Wide = COPY 3", "All { COPY 9 }", "Layer Keep 19",
                             "1 AND 2", "(1 AND 2) AND 3", "AND 1 2", "Polygon 0 0 3 4 17", "Flag Angled No"):
                    with self.subTest(row=row, gap=gap, tail=tail):
                        tree, _ = self.trees(row + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])
        for row in ("Flag Acute", "Flag Offgrid", "Flag NonSimple", "Flag NonSimple Polygon"):
            self.check(row, MISSING, row)
            self.check(row + " Layer Keep 17", MISSING, row)
        row, shape = "Flag NonSimple", "Polygon 1 3 5 7 19"
        tree, _ = self.trees(row + " " + shape)
        self.assertEqual([n.source_text for n in tree.statements], [row, shape])
        self.check(row + " " + shape, MISSING, row)

    def test_bad_options(self):
        for body, site in (
            ('Angled "YES"', '"YES"'), ("Offgrid Enable", "Enable"), ("Acute Yes No", "No"),
            ("Skew No List All", "List"), ("Acute No Maximum Warnings All", "Maximum"),
            ("Angled Yes List All", "List"), ("Offgrid Yes Maximum Warnings 1 List All", "List"),
            ("Nonsimple Polygon Yes Maximum Warnings 8", "Maximum"), ("Nonsimple Yes Polygon No", "Polygon"),
            ('Nonsimple Polygon "No"', '"No"'), ("Nonsimple Polygon Yes::Name", "Yes"),
            ("Nonsimple Polygon Other", "Other"), ("Nonsimple Polygon Polygon Yes", "Polygon"),
            ("Acute Yes List All Maximum Warnings 2", "Maximum"), ("Skew Yes List All List All", "List"),
            ("Acute Yes Maximum Warnings 13 Maximum Warnings 9", "Maximum"),
            ("Angled Yes Maximum", "Maximum"), ("Skew Yes Maximum Warning 7", "Warning"),
            ("Acute Yes Maximum Warnings", "Warnings"), ("Skew Yes List", "List"),
            ("Acute Yes List 7", "7"), ("Acute Yes All", "All"), ("Acute Yes Maximum Warnings List All", "List"),
            ("Angled Yes::Mode", "Yes"), ("Skew Yes List All::Value", "All"),
        ):
            with self.subTest(body=body):
                self.check("Flag " + body, SYNTAX, site)
        for value, site in (("SomeLimit", "SomeLimit"), ('"All"', '"All"'), ("All::Value", "All"),
                            ("+", "+"), ("+ All", "+"), ("1 4", "4"), ("2 + 3", "+"),
                            ("(2 * 2)", "("), ("7extra", "7extra"), ("[inner = 2]", "[")):
            with self.subTest(value=value):
                self.check("Flag Offgrid Yes Maximum Warnings " + value, SYNTAX, site)

    def test_recovery(self):
        for suffix, site in (("List", "List"), ("Maximum Warnings", "Warnings"), ("List Bad::Layer", "Bad"),
                             ("Maximum Warnings [inner = 2]", "["), ("Maximum Warnings +", "+"),
                             ("Maximum Warnings All\n 9", "9"), ("List All::", "All")):
            row = "Flag Acute Yes " + suffix
            for gap in (" ", "\n"):
                for tail in ("All::Out = COPY 9", "Warnings { COPY 5 }", "Layer Keep 7", "Flag Angled Yes", "1 AND 2"):
                    with self.subTest(row=row, gap=gap, tail=tail):
                        src = row + gap + tail
                        tree, ds = parse_with_diagnostics(src)
                        at = row.rindex(site)
                        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                         [("parser.parse_error", at, at+len(site))])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(row))),
                                              (type(kept).__name__, (len(row+gap), len(src)))])

    def test_configuration(self):
        for shape in (*SHAPES, "NonSimple Path"):
            first = "Flag " + shape + " Yes"
            other = "Flag " + shape + (" Polygon" if shape == "Nonsimple" else "") + " No"
            with self.subTest(shape=shape):
                self.check(first + " " + first, DUPLICATE, first)
                self.check(first + "\n" + other, DUPLICATE, other)
                branches = "#IFDEF Choice\n" + first + "\n#ELSE\n" + other + "\n#ENDIF"
                self.check(branches)
                self.check(branches + "\n" + first, DUPLICATE, first)
                partial = "#IFDEF Choice\n" + other + "\n#ENDIF\n" + first
                self.check(partial, DUPLICATE, first, strict=False, severity="warning")
                self.check(partial, DUPLICATE, first)
