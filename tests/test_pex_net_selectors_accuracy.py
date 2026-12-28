"""Qualified net identity and ownership of adjacent operation inputs."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


XACT = "PEX XACT LEFDEF"
CONFLICT = "semantic.pex.xact_lefdef_conflict"
ROWS = (
    'PEX EXTRACT INCLUDE LayoutNames TopLevel Recursive::"Bit Z"',
    'PEX EXTRACT EXCLUDE SourceNames::"Bit Z"',
    XACT + ' Ignore Distribute::"Bit Z"',
)


class NetSelectorAccuracyTests(CrossParserChecks):
    def test_xact_compares_values_not_component_quotes(self):
        for a, b in (
            ('Distribute::"PinZ"', 'distribute::pinz'),
            ('"BusZ"::Tap:03', '"busz::tap:03"'),
            ("BusZ:'03'", "busz:03"),
            ('"BusZ::Rail ?"', 'busz::"RAIL ?"'),
            (r'BusZ::"tap\"A"', r'"busz::tap\"a"'),
        ):
            with self.subTest(a=a, b=b):
                src = f"{XACT} IGNORE {a}\n{XACT} DISTRIBUTE {b}"
                tree, _ = self.trees(src)
                self.assertEqual([n.arguments[1].source_text for n in tree.statements], [a, b])
                self.check(src, CONFLICT, b)

        for other in ('BusZ:"PinZ"', 'BusZ::"Pin Y"', r'"BusZ::\"PinZ\""'):
            self.check(f'{XACT} IGNORE BusZ::"PinZ"\n{XACT} DISTRIBUTE {other}')

    def test_qualified_conflict_respects_conditional_coverage(self):
        a = XACT + ' IGNORE "WireZ"::Tap'
        b = XACT + ' DISTRIBUTE wirez::"tap"'
        self.check(f"#IFDEF SwitchZ\n{a}\n#ELSE\n{b}\n#ENDIF")
        self.check(f"#IFDEF SwitchZ\n{a}\n#ENDIF\n{b}", CONFLICT, 'wirez::"tap"',
                   strict=False, severity="warning")

    def test_complete_prefix_or_postfix_owns_its_own_input(self):
        for row in ROWS:
            for op in (
                "23 DONUT", "23 NOT DONUT > 1", "(23) HOLES EMPTY", "23 HOLES SINGULAR ALSO",
                "23 WITH NEIGHBOR > 2 SPACE < 4", "23 WITH NEIGHBOR > 2 SPACE < 4 SQUARE",
                "(2 INSIDE EDGE 3) PATH LENGTH > 1", "23 WITH AREA > 2", "23 WITH LENGTH > 2",
                "23 NET SignalZ", '23 WITH TEXT "MarkZ"', "23 WITH EDGE (2 INSIDE EDGE 3)",
                "AREA > 2 23", "NOT AREA > 2 23", "HOLES EMPTY 23", "NOT DONUT 23",
                "WITH NEIGHBOR 23 > 2 SPACE < 4", "WITH NEIGHBOR > 2 SPACE < 4 23",
                "WITH LENGTH > 2 23", "WITH WIDTH > 2 23", "NET 23 SignalZ", 'WITH TEXT 23 "MarkZ"',
                "WITH EDGE 23 (2 INSIDE EDGE 3)",
            ):
                for gap in (" ", " // gap\r\n  "):
                    with self.subTest(row=row, op=op, gap=gap):
                        src = row + gap + op
                        first, second = self.trees(src)[0].statements
                        self.assertEqual((first.source_text, second.source_text), (row, op))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))
                        self.assertIsInstance(first.arguments[-1], ast.TraceName)
                        self.check(src)

    def test_qualified_operator_names_and_following_directive(self):
        row = ROWS[1] + " HOLES::PinZ WITH::TapZ Area:07"
        for op in ("23 HOLES INNER", "23 DONUT", "23 AREA > 2", "23 WITH NEIGHBOR > 2 SPACE < 4"):
            src = "\n".join((row, op, ROWS[2]))
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [row, op, ROWS[2]])
            self.assertEqual(len(tree.statements[0].arguments), 4)
            self.check(src)

    def test_missing_or_bad_name_preserves_the_next_input(self):
        for row, op, site in (
            ("PEX EXTRACT INCLUDE SOURCENAMES RECURSIVE", "23 DONUT", "23"),
            ("PEX EXTRACT EXCLUDE BadZ::", "23 HOLES EMPTY", "::"),
            (XACT + " DISTRIBUTE", "23 WITH NEIGHBOR > 2 SPACE < 4", "23"),
            (XACT + " IGNORE BadZ?", "(23) NOT DONUT", "BadZ?"),
        ):
            with self.subTest(row=row, op=op):
                gap = " // gap\r\n  "
                src = row + gap + op
                self.check(src, "validation.parse_error", site)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                error, kept = tree.statements
                self.assertEqual((error.source_text, kept.source_text), (row, op))
                if os.getenv("SVRF_NATIVE_EXE"):
                    nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                     [("ErrorNode", (0, len(row))), ("DRCOp", (len(row + gap), len(src)))])
