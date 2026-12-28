"""PERC PROPERTY selectors, tolerance pairs and boundaries with PERC LOAD."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, perc_property
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.typed_directives import argument_roles
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PERC PROPERTY"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.perc.duplicate_property"
SELECTOR = "semantic.perc.duplicate_selector"
SYNTAX = "validation.parse_error"


class PercPropertyTests(CrossParserChecks):
    def test_exact_head_and_load(self):
        self.assertEqual(perc_property.HEADS, {("PERC", "PROPERTY")})
        for suffix in ("PROPERTY_X", "PROPERTY2", '"PROPERTY"', "PROPERTY::a", "PROPERTY = COPY 1",
                       "PROPERTY { COPY 3 }"):
            self.assertIsNone(match_tokens(list(Lexer("PERC " + suffix).tokens()), 0))
        for suffix in ("PROPERTY_X", "PROPERTY2", '"PROPERTY"'):
            tree, _ = self.trees("PERC " + suffix + " Coil Gain")
            node, = tree.statements
            self.assertEqual(node.keywords, ["PERC"])
            self.assertEqual(node.arguments, [suffix.strip('"'), "COIL", "GAIN"])
        before = "PERC LOAD worker SELECT pkg::pick"
        after = "PERC LOAD other SELECT inspect"
        for gap in (" ", " // wrap\r\n"):
            for middle in ("pErC\nproperty Coil Rise", HEAD + " Coil [TOLERANCE Rise .125]"):
                src = gap.join((before, middle, after))
                tree, _ = self.trees(src)
                self.check(src)
                left, prop, right = tree.statements
                self.assertIsInstance(left, ast.PercLoad)
                self.assertIsInstance(right, ast.PercLoad)
                self.assertEqual(prop.keywords, HEAD.split())
                self.assertEqual([n.source_text for n in tree.statements], [before, middle, after])

    def test_names_and_selector_spans(self):
        prefix = "pErC /* mode */\nProperty sTrInG"
        selection = 'String::Cell (\n "Model Blue" )'
        props = ['RiseCode', 'Layer::"Dark Path"', 'String::Lot', '"Tolerance"', '"Lot/Path.X"']
        body = prefix + " " + selection + " // fields\r\n " + " ".join(props)
        src = "  " + body + " // done"
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
        mode, selector, *names = node.arguments
        self.assertIsInstance(mode, ast.GeometryOption)
        self.assertEqual((mode.kind, mode.arguments, mode.source_text), ("STRING", [], "sTrInG"))
        self.assertIsInstance(selector, ast.DeviceSelector)
        self.assertEqual(selector.source_text, selection)
        values = [selector.component_type, selector.component_subtype, *names]
        for site, raw in zip(values, ["String::Cell", '"Model Blue"', *props], strict=True):
            self.assertEqual(site.source_text, raw)
            self.assertEqual((site.start_offset, site.end_offset), (src.index(raw), src.index(raw) + len(raw)))
            if raw.startswith('"'):
                self.assertIsInstance(site, ast.StringLiteral)
                self.assertEqual(site.value, raw[1:-1])
            else:
                self.assertIsInstance(site, ast.TraceName)
                self.assertEqual(site.name, raw)
        self.assertEqual(list(argument_roles(perc_property, tuple(node.keywords), node)),
                         [("literal", a) for a in node.arguments])

    def test_tolerance_pairs_and_roles(self):
        prefix = "VARIABLE Cal::Rate 0.6\n"
        fields = 'tOlErAnCe Rise 2.75e-2 // next\r\n "Wire Area" Cal::Rate / 3'
        block = "[\n " + fields + "  ]"
        src = prefix + HEAD + " Coil Rise Length Perimeter\n" + block
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[-1]
        selector, *names, bracket = node.arguments
        self.assertEqual(selector.component_type.name, "Coil")
        self.assertIsNone(selector.component_subtype)
        self.assertEqual([p.name for p in names], ["Rise", "Length", "Perimeter"])
        self.assertIsInstance(bracket, ast.BracketExpr)
        self.assertEqual((bracket.source_text, bracket.end_offset), (block, len(src)))
        option, = bracket.items
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.source_text), ("TOLERANCE", fields))
        first, number, second, expr = option.arguments
        self.assertEqual((first.name, number.value, second.value), ("Rise", 0.0275, "Wire Area"))
        self.assertEqual((expr.op, expr.left.name, expr.left.source_text, expr.right.value),
                         ("/", "CAL::RATE", "Cal::Rate", 3))
        for site, raw in zip(option.arguments, ["Rise", "2.75e-2", '"Wire Area"', "Cal::Rate / 3"], strict=True):
            self.assertEqual((site.start_offset, site.end_offset), (src.rindex(raw), src.rindex(raw) + len(raw)))
        self.assertEqual(list(argument_roles(perc_property, tuple(node.keywords), node)),
                         [("literal", a) for a in node.arguments[:-1]] +
                         [("literal", first), ("scalar", number), ("literal", second), ("scalar", expr)])

    def test_missing_empty_and_duplicate_names(self):
        for suffix in ("", " STRING", " CellQ", " STRING Q(Small)"):
            body = HEAD + suffix
            self.check(body + " LAYER Kept 4", "semantic.directive.missing_argument", body)
        for tail in ('"" field', 'Q("") field', 'Q ""', 'Q [TOLERANCE "" .2]'):
            self.check(HEAD + " " + tail, INVALID, '""')
        self.check(HEAD + ' Coil Gain "gAIN"', DUPLICATE, '"gAIN"')
        self.check(HEAD + " STRING Coil Mark MARK", DUPLICATE, "MARK")
        self.check(HEAD + " Coil [TOLERANCE Rise 1 riSE 2]", DUPLICATE, "riSE")
        block = "[TOLERANCE Mark .5]"
        self.check(HEAD + " STRING Coil Mark " + block, INVALID, block)

    def test_positive_tolerances(self):
        prefix = "VARIABLE refRate 3\n" + HEAD + " Coil [TOLERANCE Gain "
        for value in ("0", "-.25", "refRate - 4", "0 / refRate"):
            src = prefix + value + "]"
            self.trees(src)
            self.check(src, INVALID, value)
        self.check(prefix + "refRate / 0]", "semantic.numeric.domain", "refRate / 0")
        self.check(prefix + "missingRate]", "semantic.reference.scalar_undefined", "missingRate")
        self.check(prefix + "laterRate]\nVARIABLE LATERRATE 1", "semantic.variable.before_definition", "laterRate")
        self.check(prefix + ".21 Slope 1.75]")
        raw = 'Cal::"Rate Limit"'
        tree, _ = self.trees(prefix + raw + " / 4]")
        ref = tree.statements[-1].arguments[-1].items[0].arguments[1].left
        self.assertEqual((ref.name, ref.source_text), ("CAL::Rate Limit", raw))

    def test_selector_ownership(self):
        default = HEAD + " Coil Gain"
        sub = HEAD + " Coil(Thin) Rise"
        other = HEAD + " coil(thin) Fall"
        self.check("\n".join([default, sub, HEAD + " STRING Coil(Thin) Tag", HEAD + " Coil(Fat) Q"]))
        self.check(sub + "\n" + other, SELECTOR, "coil(thin)")
        for flag in ("TYPES", "SUBTYPES", "YES"):
            self.check(sub + "\n" + other + "\nLVS COMPARE CASE " + flag)
        self.check(sub + "\nLVS COMPARE CASE YES\n" + sub, SELECTOR, "Coil(Thin)")
        arms = "#IFDEF useA\n" + sub + "\n#ELSE\n" + other + "\n#ENDIF"
        self.check(arms)
        self.check(arms + "\n" + sub, SELECTOR, "Coil(Thin)")
        self.check("#IFDEF useA\n" + sub + "\n#ENDIF\n" + other, SELECTOR, "coil(thin)",
                   strict=False, severity="warning")

    def test_following_statements(self):
        for tail in ("LAYER Base 5", "Keep::Pin = COPY 3", "CaseA { COPY 5 }", "STRING = COPY 8",
                     "Base AND Cap", "(Base OR Cap) AND Cap", "AREA Base > 1", "Base LENGTH > 1",
                     "PERC REPORT Results/Mixed.rpt", HEAD + " STRING Coil Code"):
            for body in (HEAD + " Coil Width Area", HEAD + " Coil [TOLERANCE Rise 1]"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, body=body, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        left, right = tree.statements
                        self.assertEqual((left.source_text, right.source_text), (body, tail))
                        self.assertEqual((left.end_offset, right.start_offset), (len(body), len(body + gap)))

    def test_bad_fields(self):
        for tail, token in (
            ("4 Gain", "4"), ("Coil() Gain", ")"), ("Coil(A B) Gain", "B"), ("Coil 9", "9"),
            ("Coil(A)(B) Gain", "("), ("STRING STRING Coil Gain", "STRING"), ("Coil Gain STRING", "STRING"),
            ("Coil Gain TOLERANCE Gain .5", "TOLERANCE"), ("Coil Gain [OTHER Gain .5]", "OTHER"),
            ("Coil [TOLERANCE]", "]"), ("Coil [TOLERANCE Gain]", "]"), ("Coil [TOLERANCE Gain .5 k]", "]"),
            ("Coil [TOLERANCE Gain .5 TOLERANCE Rise .1]", "TOLERANCE"), ('Coil [TOLERANCE g "2"]', '"2"'),
            ('Coil [TOLERANCE g (1 + "2")]', '"2"'), ("Coil [TOLERANCE g (1 + [q])]", "["),
            ("Coil [TOLERANCE Gain .5] extra", "extra"), ("Coil [TOLERANCE Rise 1] [TOLERANCE q 1]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + " " + tail, SYNTAX, token)

    def test_recovery(self):
        for tail, token in (("Coil() Gain", ")"), ("Coil [TOLERANCE g]", "]"), ("Coil [local = 7]", "local"),
                            ("Coil [TOLERANCE g 2", "["), ("Coil(Tall", None), ("Coil Key::", "::")):
            for gap in ("\n",) if token == "::" else (" ", "\n"):
                for kept in ("Layer::Keep = COPY 7", "LAYER Kept 7", "PERC LOAD worker SELECT f",
                             HEAD + " Coil(Blue) Gain"):
                    with self.subTest(tail=tail, gap=gap, kept=kept):
                        bad = HEAD + " " + tail
                        src = bad + gap + kept
                        pos = bad.index(token) if token else len(bad + gap)
                        end = pos + len(token or kept.split(":")[0].split()[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, end)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, = diagnostics
                        self.assertEqual((error.start_offset, error.end_offset), (pos, end))
                        left, right = tree.statements
                        self.assertIsInstance(left, ast.ErrorNode)
                        self.assertEqual((left.source_text, right.source_text), (bad, kept))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((b["type"], offsets(b)), (type(right).__name__, (len(bad+gap), len(src))))
