"""Netlist device properties, closed comment policy and statement boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics, typed_directives
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PROPERTY = "LVS NETLIST PROPERTY"
COMMENT = "LVS NETLIST COMMENT CODED PROPERTIES"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class LvsNetlistPropertyTests(CrossParserChecks):
    def test_selector_and_literal_spans(self):
        prefix = "lVs /* split */\nnetList property"
        component = "Device::Mix"
        model = '"Fine Coat"'
        selection = f"{component} (\n {model} )"
        props = ["wD", "Lg", "Pin:2", 'Layer::"Twin Area"', '"Lower Power"']
        body = prefix + " " + selection + " // fields\r\n  " + " ".join(props)
        src = "  " + body + " // tail"
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, PROPERTY.split())
        self.assertEqual(node.source_text, body)
        selector, *names = node.arguments
        self.assertIsInstance(selector, ast.DeviceSelector)
        self.assertEqual(selector.source_text, selection)
        values = [selector.component_type, selector.component_subtype, *names]
        for value, spelling in zip(values, [component, model, *props], strict=True):
            self.assertEqual(value.source_text, spelling)
            start = src.index(spelling)
            self.assertEqual((value.start_offset, value.end_offset), (start, start + len(spelling)))
            if spelling.startswith('"'):
                self.assertIsInstance(value, ast.StringLiteral)
                self.assertEqual(value.value, spelling[1:-1])
            else:
                self.assertIsInstance(value, ast.TraceName)
                self.assertEqual(value.name, spelling)
        words = tuple(node.keywords)
        family = typed_directives.family_for(words, node.arguments)
        self.assertEqual(list(typed_directives.argument_roles(family, words, node)),
                         [("literal", arg) for arg in node.arguments])

    def test_bare_and_qualified_names(self):
        src = (PROPERTY + " mOs Area Perimeter width Length\n"
               + PROPERTY + ' "Switch Pair" (Layer)\n Port::\nCoat')
        tree, _ = self.trees(src)
        self.check(src)
        first, second = tree.statements
        selector, *props = first.arguments
        self.assertEqual(selector.component_type.name, "mOs")
        self.assertIsNone(selector.component_subtype)
        self.assertEqual([n.name for n in props], ["Area", "Perimeter", "width", "Length"])
        selector, prop = second.arguments
        self.assertEqual(selector.component_type.value, "Switch Pair")
        self.assertEqual(selector.component_subtype.name, "Layer")
        self.assertEqual((prop.name, prop.source_text), ("Port::Coat", "Port::\nCoat"))

    def test_adjacent_statements(self):
        prefix = "LAYER Base 5\nLAYER Cap 6\n"
        row = PROPERTY + " Q(Small) gain"
        for following in ("LAYER NextA 9", "Layout::Keep = COPY Base", '"Check" { COPY Base }',
                          "Base AND Cap", "(Base OR Cap) AND Cap", "Area Base > 1",
                          "Base AREA > 1", "NOT AREA Base > 1", "Base NOT AREA > 1",
                          PROPERTY + " Q(Other) slew", COMMENT + " YES"):
            for gap in (" ", " // wrap\r\n"):
                with self.subTest(following=following, gap=gap):
                    src = prefix + row + gap + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements[2:]
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual((first.end_offset, second.start_offset),
                                     (len(prefix+row), len(prefix+row+gap)))

    def test_missing_and_empty_names(self):
        for tail in ("", " Coil", ' Coil("Model X")'):
            row = PROPERTY + tail
            for suffix in ("", " LAYER Keep 7", "\n" + COMMENT + " YES", " (1) AND 2"):
                with self.subTest(tail=tail, suffix=suffix):
                    tree, _ = self.trees(row + suffix)
                    self.assertEqual(tree.statements[0].source_text, row)
                    self.check(row + suffix, MISSING, row)
        for tail in ('"" gain', 'Q("") gain', 'Q gain ""'):
            self.check(PROPERTY + " " + tail, INVALID, '""')

    def test_bad_fields(self):
        for tail, token in (("7 slope", "7"), ("R 9", "9"), ("Q(7) gain", "7"),
                            ("Q() gain", ")"), ("(Model) gain", "("), ("Q(X Y) gain", "Y"),
                            ("Q(X", ""), ("Q(X)(Y) gain", "("), ("D bias(val)", "("),
                            ("R val, extra", ","), ("R val + 3", "+"), ("D [ inner = 7 ]", "["),
                            ("D coef::", "::"), ("R(mod:) val", ":")):
            with self.subTest(tail=tail):
                src = PROPERTY + " " + tail
                self.check(src, SYNTAX, token)
                with self.assertRaises(ParseError):
                    parse(src, strict=True)

    def test_recovery(self):
        for tail, site in (("Q(\n) gain", ")"), ("Q [ local = 3 ]", "["),
                           ("Q(Thin", None), ("Q gain bad::", "::")):
            for gap in (("\n",) if site == "::" else (" ", "\n")):
                for following in ("Layer::Keep = COPY 5", "LAYER Keep 5", "Keep { COPY 5 }", COMMENT + " NO"):
                    with self.subTest(tail=tail, gap=gap, following=following):
                        bad = PROPERTY + " " + tail
                        src = bad + gap + following
                        pos = bad.index(site) if site else len(bad + gap)
                        end = pos + len(site or following.split(":")[0].split()[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, end)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        warning, = diagnostics
                        self.assertEqual((warning.start_offset, warning.end_offset), (pos, end))
                        err, kept = tree.statements
                        self.assertIsInstance(err, ast.ErrorNode)
                        self.assertEqual((err.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            err, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((err["type"], offsets(err)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual(offsets(kept), (len(bad+gap), len(src)))

    def test_closed_comment_policy(self):
        for choice in ("yEs", "No"):
            row = "\n".join(COMMENT.lower().split()) + "\n" + choice
            for following in (PROPERTY + " D charge", "LVS NETLIST COMMENT CODED SUBSTRATE YES", "LAYER Keep 4"):
                with self.subTest(choice=choice, following=following):
                    src = row + " " + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    policy, kept = tree.statements
                    self.assertEqual((policy.keywords, policy.arguments), (COMMENT.split(), [choice.upper()]))
                    self.assertEqual((policy.source_text, kept.source_text), (row, following))
        for tail, code in (("", MISSING), (' "YES"', INVALID), (" YESX", INVALID),
                           (" NO YES", "semantic.directive.argument_shape")):
            self.check(COMMENT + tail, code, COMMENT + tail)

    def test_nearby_spellings_keep_the_short_head(self):
        for src in (PROPERTY + "_EXTRA R slope", COMMENT + "1 YES"):
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual(node.keywords, ["LVS", "NETLIST"])
            self.assertEqual(node.arguments, src.upper().split()[2:])
