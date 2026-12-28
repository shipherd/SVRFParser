"""Typed soft-check fields, connectivity requirements and guarded result limits."""

import json
import os

from svrf_parser import ast, lvs_softchk, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CHECK = "LVS SOFTCHK"
MAXIMUM = CHECK + " MAXIMUM RESULTS"
BASE = "CONNECT 11\nSCONNECT 11 12\n"
PREFIX = "semantic.lvs_softchk."
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"


class LvsSoftchkTests(CrossParserChecks):
    def test_heads_and_qualified_suffixes(self):
        self.assertEqual(lvs_softchk.HEADS, {tuple(h.split()) for h in (CHECK, MAXIMUM)})
        for head in (CHECK, MAXIMUM):
            for suffix in ("::Saved = COPY 4", " = COPY 4", " { COPY 4 }"):
                with self.subTest(head=head, suffix=suffix):
                    match = match_tokens(list(Lexer(head + suffix).tokens()), 0)
                    self.assertTrue(match is None or match[0].name != head)
        src = BASE + CHECK + " 12 ALL " + MAXIMUM + " ALL\nLVS ABORT ON SOFTCHK YES"
        tree, _ = self.trees(src)
        self.check(src)
        check, limit, abort = tree.statements[-3:]
        self.assertEqual(check.keywords, CHECK.split())
        self.assertEqual(limit.keywords, MAXIMUM.split())
        self.assertEqual(abort.keywords, ["LVS", "ABORT", "ON", "SOFTCHK", "YES"])

    def test_all_independent_of_selector(self):
        for selector in ("", "lOwer", "cOntact", "Upper"):
            for flag in ("", "aLl"):
                options = [s for s in (selector, flag) if s]
                for gap in (" ", " /* split */ ", " // wrap\r\n  "):
                    with self.subTest(selector=selector, flag=flag, gap=gap):
                        row = gap.join([*CHECK.lower().split(), "12", *options])
                        src = BASE + row + " // end\n"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node = tree.statements[-1]
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (CHECK.split(), row))
                        self.assertEqual((node.start_offset, node.end_offset), (len(BASE), len(BASE+row)))
                        layer, *flags = node.arguments
                        self.assertIsInstance(layer, ast.NumberLiteral)
                        self.assertEqual(layer.value, 12)
                        self.assertEqual(list(lvs_softchk.fields(node)), [
                            ("layer", layer), *(("literal", f) for f in flags)])
                        for arg, raw in zip(node.arguments, ["12", *options], strict=True):
                            pos = src.index(raw, len(BASE))
                            self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text),
                                             (pos, pos+len(raw), raw))
                            if arg is not layer:
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))

    def test_layer_names_and_spans(self):
        for token, expected in (('"MiX Low"', ast.StringLiteral("MiX Low")),
                                ('All::"MiX Low"', ast.LayerRef("ALL::MiX Low")),
                                ("Upper:Tag", ast.LayerRef("UPPER:TAG")),
                                ("Maximum::Tag", ast.LayerRef("MAXIMUM::TAG")),
                                ("lVs::Layer", ast.LayerRef("LVS::LAYER")),
                                ('"ALL"', ast.StringLiteral("ALL"))):
            with self.subTest(token=token):
                src = f"LAYER {token} 12\n{BASE}{CHECK} {token} CONTACT ALL"
                tree, _ = self.trees(src)
                self.check(src)
                layer = tree.statements[-1].arguments[0]
                self.assertTrue(layer.structurally_equal(expected))
                self.assertEqual((layer.start_offset, layer.end_offset, layer.source_text),
                                 (src.rindex(token), src.rindex(token)+len(token), token))
                self.assertEqual(annotate_expression_contexts(tree).semantic_context_for(layer), "layer")

    def test_layer_types_and_ranges(self):
        for field in ("0", "1048575", "00012", "+12", "12.0"):
            with self.subTest(field=field):
                number = int(float(field))
                src = f"CONNECT 11\nSCONNECT 11 {number}\n{CHECK} {field}"
                self.check(src)
                tree, _ = self.trees(src)
                layer, = tree.statements[-1].arguments
                self.assertEqual((layer.value, layer.source_text), (number, field))
        for field in ("-1", "1048576", "2.5"):
            self.check(CHECK + " " + field, PREFIX + "layer_number", field)
        self.check(CHECK + ' ""', PREFIX + "name", '""')
        for definition in ("LAYER Target 31 32", "Target = COPY 31", "Target = 31 OR 32"):
            src = f"{definition}\nCONNECT 11\nSCONNECT 11 Target\n{CHECK} Target"
            self.trees(src)
            self.check(src)
        for expr in ("ANGLE 31 == 45", "INTERNAL 31 < 2"):
            src = f"Target = {expr}\nCONNECT 11\nSCONNECT 11 Target\n{CHECK} " + '"Target"'
            self.check(src, PREFIX + "polygon", '"Target"')

    def test_only_soft_lower_inputs_match(self):
        links = "CONNECT 11\nSCONNECT 11 12 13 BY 14 LINK TagA\n"
        self.check(links + CHECK + " 12\n" + CHECK + " 13 CONTACT\n" + CHECK + " 13 ALL")
        self.check(CHECK + " 12 CONTACT ALL\n" + BASE)
        for prefix, name in (("", "12"), ("CONNECT 12\n", "12"), (links, "11"), (links, "14"),
                             ("LAYER TagA 15\n" + links, "TagA"), (BASE + "LAYER Stray 14\n", "Stray"),
                             (BASE + 'LAYER "12" 18\n', '"12"'), (BASE + "LAYER Bundle 12 13\n", "Bundle")):
            with self.subTest(prefix=prefix, name=name):
                self.check(prefix + CHECK + " " + name + " UPPER", PREFIX + "not_lower", name)
        self.check(BASE + "LAYER SinkA 12\nLAYER Other SinkA\n" + CHECK + " other")
        self.check('LAYER "12" 19\nCONNECT 11\nSCONNECT 11 "12"\n' + CHECK + " 19")
        self.check("LAYER SinkA 12\nCONNECT 11\nSCONNECT 11 SinkA\n" + CHECK + " 12")
        self.check("INCLUDE More\n" + CHECK + " 12")
        self.check("#ENCRYPT\n| opaque |\n#ENDCRYPT\n" + CHECK + " 12")

    def test_scoped_connections(self):
        conditional = "CONNECT 11\n#IFDEF MODE\nSCONNECT 11 12\n"
        row = CHECK + " 12 ALL"
        self.check(conditional + row + "\n#ENDIF")
        self.check(conditional + "#ELSE\n" + row + "\n#ENDIF", PREFIX + "not_lower", "12")
        self.check(conditional + "#ELSE\nSCONNECT 11 12\n#ENDIF\n" + row)
        self.check(conditional + "#ENDIF\n#IFDEF MODE\n" + row + "\n#ENDIF")
        partial = conditional + "#ENDIF\n" + row
        self.check(partial, PREFIX + "conditional", "12", strict=False, severity="warning")
        self.check(partial, PREFIX + "conditional", "12")
        self.check("#IFDEF MODE\nINCLUDE More\n#ELSE\n" + row + "\n#ENDIF", PREFIX + "not_lower", "12")
        alias = BASE + "#IFDEF MODE\nLAYER Selected 12\n#ELSE\nLAYER Selected 13\n#ENDIF\n"
        self.check(alias + CHECK + " Selected", PREFIX + "conditional", "Selected", strict=False, severity="warning")

    def test_maximum_fields_and_limits(self):
        for raw in ("aLl", "1", "3.0", "1e3", str(2**64 - 1), str(2**64)):
            with self.subTest(raw=raw):
                row = " // wrap\r\n ".join([*MAXIMUM.lower().split(), raw])
                tree, _ = self.trees(row)
                self.check(row)
                node, = tree.statements
                self.assertEqual((node.keywords, node.source_text), (MAXIMUM.split(), row))
                field, = node.arguments
                self.assertEqual((field.start_offset, field.end_offset, field.source_text),
                                 (len(row)-len(raw), len(row), raw))
                if raw.upper() == "ALL":
                    self.assertIsInstance(field, ast.GeometryOption)
                    self.assertEqual((field.kind, field.arguments), ("ALL", []))
                    self.assertEqual(list(lvs_softchk.fields(node)), [("literal", field)])
                else:
                    self.assertIsInstance(field, ast.NumberLiteral)
                    self.assertEqual(field.value, int(raw) if raw.isdecimal() else float(raw))
                    self.assertEqual(list(lvs_softchk.fields(node)), [("scalar", field)])
        for field in ("0", "-4", "1.5", "(5 / 2)", str(2**64+1), "+" + str(2**64+1),
                      f"{2**64+1}.0", "1e30", "1e500", "1e-500", "1.00000000000000001"):
            self.check(MAXIMUM + " " + field, INVALID, field)
        self.check(MAXIMUM + f" ({2**64}0e-1 /* count */)")

    def test_maximum_scalar_references(self):
        expr = "All::Count\n / 3"
        src = "VARIABLE All::Count 15\n" + MAXIMUM + " " + expr
        tree, _ = self.trees(src)
        self.check(src)
        value, = tree.statements[-1].arguments
        self.assertIsInstance(value, ast.BinaryOp)
        self.assertEqual((value.op, value.left.name, value.source_text), ("/", "ALL::COUNT", expr))
        self.assertEqual(annotate_expression_contexts(tree).semantic_context_for(value), "scalar")
        self.check("VARIABLE CapN 0\n" + MAXIMUM + " CapN", INVALID, "CapN")
        self.check(MAXIMUM + " CapN", "semantic.reference.scalar_undefined", "CapN")
        self.check(MAXIMUM + " 7 / 0", "semantic.numeric.domain", "7 / 0")

    def test_maximum_once_per_configuration(self):
        first, second = MAXIMUM + " ALL", MAXIMUM.lower() + "\n 19"
        code = PREFIX + "duplicate_maximum"
        self.check(first + "\n" + second, code, second)
        self.check(first + "\n" + first, code, first)
        split = f"#IFDEF MODE\n{first}\n#ELSE\n{second}\n#ENDIF"
        self.trees(split)
        self.check(split)
        self.check(split + "\n" + second, code, second)
        partial = f"#IFDEF MODE\n{first}\n#ENDIF\n{second}"
        self.check(partial, code, second, strict=False, severity="warning")
        self.check(partial, code, second)
        self.check(first + "\nDRC MAXIMUM RESULTS 3\nLVS MAXIMUM SHORT RESULTS 2")

    def test_boundaries_and_missing_fields(self):
        for head, tail in ((CHECK, " 12"), (CHECK, " 12 UPPER ALL"), (MAXIMUM, " ALL"), (MAXIMUM, " 8")):
            self.check(head, MISSING, head)
            for following in ("All::Out = COPY 1", "UPPER = COPY 2", "All { COPY 3 }", "3 AND 4",
                              "(3 AND 4) OR 5", "AND 3 4", "COPY 3", "LAYER Keep 17"):
                for gap in (" ", " // next\r\n"):
                    for value in ("", tail):
                        with self.subTest(head=head, value=value, gap=gap, following=following):
                            row = head + value
                            src = BASE + row + gap + following
                            tree, _ = self.trees(src)
                            self.check(src, None if value else MISSING, row)
                            node, kept = tree.statements[2:]
                            self.assertEqual((node.source_text, kept.source_text), (row, following))
                            self.assertEqual(bool(node.arguments), bool(value))

    def test_malformed_recovery(self):
        for bad, token in ((CHECK + " 12 Sideways", "Sideways"), (CHECK + " 12 ALL UPPER", "UPPER"),
                           (CHECK + " 12 ALL ALL", "ALL"), (CHECK + " 12 LOWER CONTACT", "CONTACT"),
                           (CHECK + " 12 ALL::Other", "ALL"), (CHECK + ' 12 "ALL"', '"ALL"'),
                           (CHECK + " 12\n[bad = COPY 3]", "["), (CHECK + " Net::", "::"),
                           (CHECK + " 12 (1 + 2)", "("), (CHECK + " 12 + 3", "+"),
                           (MAXIMUM + ' "4"', '"4"'), (MAXIMUM + " ALL\n5", "5"),
                           (MAXIMUM + " 7 ALL", "ALL"), (MAXIMUM + " Limit::", "::")):
            for gap, tail in (("\n", "Kept::Out = COPY 1"), (" ", "LAYER Keep 6"), ("\n", "All { COPY 1 }")):
                with self.subTest(bad=bad, tail=tail):
                    src = bad + gap + tail
                    start = bad.rindex(token)
                    self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(token))])
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual([(e.code, e.start_offset, e.end_offset) for e in errors],
                                     [("parser.parse_error", start, start+len(token))])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(s["type"], offsets(s)) for s in native["statements"]],
                                         [("ErrorNode", (0, len(bad))), (type(kept).__name__, (len(bad+gap), len(src)))])
