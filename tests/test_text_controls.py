"""Text extraction, port layers and DRC text mapping controls."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import LAYER_EXPRESSION, SCALAR_EXPRESSION, annotate_expression_contexts
from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER A 1\nLAYER B 2\nLAYER Labels 20 21\n"
LAYER_HEADS = ("TEXT LAYER", "PORT LAYER TEXT", "PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON",
               "DRC MAP TEXT LAYER")
DEPTH_HEADS = ("TEXT DEPTH", "PORT DEPTH", "DRC MAP TEXT DEPTH", "LVS BLACK BOX PORT DEPTH")


class TextControls(CrossParserChecks):
    def test_layer_lists_and_statement_boundaries(self):
        src = (LAYERS + 'LAYER "ports" 3\nLAYER Lib::Pins 4\n'
               'TEXT LAYER A\n  Labels 42 B\n  A AND B\n'
               'PORT LAYER TEXT Lib::Pins\nPORT LAYER POLYGON "ports"\n'
               'PORT LAYER MERGED POLYGON 0 1048575\nOut = COPY A')
        tree, _ = self.trees(src)
        self.check(src)
        text, op, port, polygons, merged, following = tree.statements[-6:]
        self.assertEqual([x.source_text for x in text.arguments], ["A", "Labels", "42", "B"])
        self.assertEqual((op.op, following.name), ("AND", "OUT"))
        self.assertEqual(port.arguments[0].name, "LIB::PINS")
        self.assertIsInstance(polygons.arguments[0], ast.StringLiteral)
        self.assertEqual([x.value for x in merged.arguments], [0, 1048575])

    def test_same_line_attachment_and_number_spelling(self):
        src = LAYERS + 'CONNECT A B\nTEXT LAYER 001 ATTACH 001 A\nPORT LAYER TEXT Labels'
        tree, _ = self.trees(src)
        self.check(src)
        text, attach, port = tree.statements[-3:]
        self.assertEqual(text.arguments[0].source_text, "001")
        self.assertEqual([attach.layer_site(i).source_text for i in range(2)], ["001", "A"])
        self.assertEqual(port.keywords, ["PORT", "LAYER", "TEXT"])
        self.trees('LAYER "1.5" 5\nATTACH "1.5" B')
        self.trees('ATTACH Lib::Labels B')

    def test_map_use_and_ignore_lists(self):
        src = (LAYERS + 'LAYER "IGNORE" 3\nDRC MAP TEXT YES\n'
               'DRC MAP TEXT LAYER A 2\n IGNORE Labels "IGNORE" 8\n'
               'DRC MAP TEXT LAYER IGNORE 0\nDRC MAP TEXT DEPTH (1 + 2)')
        tree, _ = self.trees(src)
        self.check(src)
        mapping, only, depth = tree.statements[-3:]
        self.assertEqual([x.source_text for x in mapping.arguments[:2]], ["A", "2"])
        ignored = mapping.arguments[-1]
        self.assertEqual((ignored.kind, ignored.source_text), ("IGNORE", 'IGNORE Labels "IGNORE" 8'))
        self.assertEqual([x.source_text for x in ignored.arguments], ["Labels", '"IGNORE"', "8"])
        self.assertEqual(only.arguments[0].arguments[0].value, 0)
        tags = annotate_expression_contexts(tree)
        self.assertIn(LAYER_EXPRESSION, tags.get(ignored.arguments[0]))
        self.assertIn(SCALAR_EXPRESSION, tags.get(depth.arguments[0]))

    def test_original_layers_and_branch_visibility(self):
        src = LAYERS + "Derived = COPY A\n"
        for head in LAYER_HEADS:
            with self.subTest(head=head):
                self.check(src + head + " A Derived", "semantic.text_layer.original_layer", "Derived")
        for value in ("1048576", "-1", "1.5"):
            self.check("TEXT LAYER " + value, "semantic.text_layer.layer_number", value)
        self.check('TEXT LAYER ""', "semantic.text_layer.name", '""')
        self.check(src + 'DRC MAP TEXT LAYER IGNORE "Derived"', "semantic.text_layer.original_layer", '"Derived"')
        self.check(src + "DRC MAP TEXT LAYER A IGNORE Missing", "semantic.reference.undefined", "Missing")
        self.check('VARIABLE K 4\nTEXT LAYER K', "semantic.text_layer.original_layer", "K")
        choice = LAYERS + "#IFDEF Mode\nTarget = COPY A\n#ELSE\nLAYER Target 4\n#ENDIF\n"
        self.check(choice + "TEXT LAYER Target", "semantic.text_layer.original_layer", "Target",
                   strict=False, severity="warning")
        self.check(choice + "#IFNDEF Mode\nTEXT LAYER Target\n#ENDIF")
        self.check(choice + "#IFDEF Mode\nTEXT LAYER Target\n#ENDIF", "semantic.text_layer.original_layer", "Target")

    def test_depth_choices_and_numeric_validation(self):
        src = "VARIABLE Levels 2\nVARIABLE Runtime ENVIRONMENT\n"
        for name in DEPTH_HEADS:
            with self.subTest(head=name):
                body = "\n".join(name + " " + x for x in ("PRIMARY", "ALL", "0", "2"))
                tree, _ = self.trees(body)
                self.check(body)
                self.assertEqual(tree.statements[0].keywords, [*name.split(), "PRIMARY"])
                self.assertEqual(tree.statements[1].arguments, [])
                self.assertEqual(tree.statements[-1].arguments[0].value, 2)
                for value in ("-1", "1.5"):
                    self.check(name+" "+value, "semantic.text_depth.range", value)
        for name in DEPTH_HEADS[:3]:
            body = src + name + "\n (Levels + 1)\n" + name + " Runtime"
            self.trees(body)
            self.check(body)
        for value in ("(Levels - 3)", "Levels / 4"):
            self.check(src+"PORT DEPTH "+value, "semantic.text_depth.range", value)
        self.check(src+"TEXT DEPTH (1/0)", "semantic.numeric.domain", "(1/0)")
        self.check_diagnostics("PORT DEPTH CountX\nVARIABLE CountX 2",
                               [("semantic.variable.before_definition", "error", 11, 17)])

    def test_depth_symbol_types(self):
        self.check("PORT DEPTH Missing", "semantic.reference.scalar_undefined", "Missing")
        self.check("LAYER Pins 1\nPORT DEPTH Pins + 1", "semantic.text_depth.type", "Pins")
        for value in ('"bad"', "1 2"):
            self.check("VARIABLE D "+value+"\nTEXT DEPTH D", "semantic.text_depth.type", "D")
        self.check("VARIABLE D 2\nVARIABLE K (D - 3)\nTEXT DEPTH K", "semantic.text_depth.range", "K")
        self.check("LAYER Tx 1\nDMACRO Choose Tx { PORT DEPTH Tx }\nCMACRO Choose 2")
        self.check("DMACRO Choose Tx { TEXT LAYER Tx }\nCMACRO Choose 2")

    def test_empty_symbol_table(self):
        src = "\n".join("TEXT LAYER Missing" + str(i) for i in range(200))
        tree, _ = self.trees(src)
        sites = [n.arguments[0] for n in tree.statements]
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", x.start_offset, x.end_offset)
                                     for x in sites])

    def test_recovery_keeps_following_statement(self):
        for body in (*LAYER_HEADS, *DEPTH_HEADS, "DRC MAP TEXT LAYER IGNORE", "DRC MAP TEXT LAYER A IGNORE",
                     "DRC MAP TEXT LAYER IGNORE A IGNORE B", 'TEXT DEPTH "3"', "PORT DEPTH 1 2",
                     "TEXT DEPTH ALL -1", "PORT DEPTH PRIMARY ALL", "ATTACH 1.5 A", "ATTACH A 2.5"):
            with self.subTest(body=body):
                src = body + "\nNext = COPY A"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, issues = parse_with_diagnostics(src)
                self.assertEqual(len(issues), 1)
                error, following = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(following.name, "NEXT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--diagnostics", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
