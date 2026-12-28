"""XCELL field ownership before independent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX XCELL "
LAYOUT = '"LIST" MARKER GDS "MAP" MAP "DX" '


class PexXcellBoundaries(CrossParserChecks):
    def test_postfix_after_optional_fields(self):
        for body, following in (
            ('LIST "IDEAL" "PCDEF"', "1 AREA > 0"),
            ('LIST "LIST"', '2 NET "MAP"'),
            ('LIST "PCDEF"', "1 SIZE BY 2"),
            ('LIST "MAP"', "1 ANGLE > 0"),
            ('LIST "MARKER"', "1 AND > 0"),
            ('LIST "GDS"', "1 AND COPY 2"),
            ('LIST "CONTEXT"', "1 NOT INSIDE 2"),
            ('LIST "CONTEXT"', "NOT INSIDE 2 3"),
            ('"FILL" PCDEF CONLY', "(3) WITH WIDTH > 0"),
            ('"MAP" PRIMITIVE GDS "GDS" MAP "DY" BUSDELIM "[]"', "4 COPY"),
            ("PRECEDENCE STATEMENT BEST", "5 PERIMETER > 0"),
            (LAYOUT + "DX 1 DY 2", "6 LENGTH > 0"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(body=body, following=following, gap=gap):
                    row = HEAD + body
                    src = row + gap + following
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.check(src)

    def test_keywords_as_layer_inputs(self):
        for body, key in (('LIST "MAP"', "IDEAL"), ('"LIST" PCDEF', "CONLY"),
                          ('"PCDEF" PRIMITIVE', "MAP"), ("PRECEDENCE FILE", "BEST")):
            with self.subTest(body=body):
                row = HEAD + body
                following = key + " AREA > 0"
                src = f'LAYER "{key}" 1\n' + row + " " + following
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements[1:]], [row, following])
                self.check(src)

    def test_recovery(self):
        for body, following, site in (
            ('"IDEAL" CONTEXT', "1 AREA > 0", "1"),
            ('"LIST" PCDEF DEVICELAYER', '"MAP" LENGTH > 0', '"MAP"'),
            ('"FILL" PRIMITIVE GDS', "2 COPY", "2"),
            (LAYOUT + "DX 1 DY", "(3) PERIMETER > 0", "("),
            (LAYOUT + "DX (1 + )\nDY 2", HEAD + '"DY" IDEAL', ")"),
            (LAYOUT + "DX 1 DY (2 + )", 'LAYER "MAP" 3', ")"),
            (LAYOUT + "DX 1 DY 2 + MAP::", "4 AND 5", "::"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(body=body, following=following, gap=gap):
                    row = HEAD + body
                    src = row + gap + following
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertNotIsInstance(kept, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (row, following))
                    self.check(src, "validation.parse_error", site)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row + gap), len(src)))])
