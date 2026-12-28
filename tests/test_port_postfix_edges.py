"""Keep layer-first operations separate from polygon port lists."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PORTS = ("PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON")
LAYERS = "LAYER G7 2\nLAYER H7 3\nLAYER Lib7::G7 4\n"


class PortPostfixEdges(CrossParserChecks):
    def test_operation_boundaries(self):
        for head in PORTS:
            row = head + " 1\nH7"
            for tail in ("G7 AREA > 0", "G7 ANGLE > 45", '"G7" LENGTH > 0', "2 VERTEX == 4",
                         "Lib7::G7 PERIMETER > 0", "(G7 OR H7) AREA > 0", "G7 SIZE BY 1",
                         "G7 WITH WIDTH > 0", "G7 AND > 2", "G7 COPY", "G7 RECTANGLE",
                         'G7 NET "N7"', "G7 NOT AREA > 0", "NOT AREA G7 > 0", "AND G7 > 2",
                         "AREA G7 > 0", "COPY G7", "SIZE G7 BY 1", "RECTANGLE G7"):
                for gap in (" ", " // gap\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        src = LAYERS + row + gap + tail
                        tree, _ = self.trees(src)
                        port, following = tree.statements[3:]
                        self.assertEqual((port.source_text, following.source_text), (row, tail))
                        self.assertEqual([a.source_text for a in port.arguments], ["1", "H7"])
                        self.check(src)

    def test_keywords_in_layer_names(self):
        prefix = 'LAYER AREA::G7 1\nLAYER "COPY" 2\n'
        for head in PORTS:
            src = prefix + head + ' AREA::G7 "COPY" AREA::G7 AREA > 0'
            tree, _ = self.trees(src)
            self.check(src)
            port, following = tree.statements[2:]
            self.assertEqual([a.source_text for a in port.arguments], ["AREA::G7", '"COPY"'])
            self.assertEqual(following.source_text, "AREA::G7 AREA > 0")

    def test_missing_layer_keeps_operation(self):
        for head in PORTS:
            for tail, site in (("G7 AREA > 0", "G7"), ("(G7 OR H7) ANGLE > 45", "("),
                               ("Lib7::G7 SIZE BY 1", "Lib7")):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        src = head + gap + tail
                        self.check(src, "validation.parse_error", site)
                        tree, issues = parse_with_diagnostics(src)
                        self.assertEqual(len(issues), 1)
                        error, following = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, following.source_text), (head, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(head))))
                            self.assertEqual(offsets(b), (len(head + gap), len(src)))
