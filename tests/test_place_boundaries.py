"""Placement output conflicts and ownership of adjacent statements."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


PLACE = "LAYOUT PLACE CELL"
EMPTY = PLACE + " Emit7.oas Frame7 EMPTY"
RECORD = PLACE + " Emit7.oas Frame7 Part7 2 45 1"
USE_DB = "LAYOUT USE DATABASE PRECISION "
DUPLICATE = "semantic.layout_place.duplicate_filename"
FIRST = "semantic.layout_place.database_precision"


class PlaceBoundaryTests(CrossParserChecks):
    def test_output_names_are_unique_by_spelling_not_quoting(self):
        other = PLACE + ' "Emit7.oas" OASIS Frame8 Part8 1 0 0 3 4'
        self.check(EMPTY + "\n" + EMPTY, DUPLICATE, "Emit7.oas", strict=False)
        self.check(EMPTY + "\n" + other, DUPLICATE, '"Emit7.oas"')
        self.check(other + "\n" + EMPTY, DUPLICATE, "Emit7.oas")
        self.check(EMPTY + "\n" + other.replace("Emit7", "emit7"))
        self.check(EMPTY + "\n" + other.replace("Emit7", "Emit8"))

    def test_database_precision_is_order_independent(self):
        path = 'LAYOUT PATH "Emit7.oas" MAG 2 Feed7.oas'
        enabled = USE_DB + "YES"
        for lines in ((path, EMPTY, enabled), (enabled, EMPTY, path), (EMPTY, path, enabled)):
            with self.subTest(lines=lines):
                self.check("\n".join(lines), FIRST, '"Emit7.oas"')
        self.check("\n".join((EMPTY, path, USE_DB + "NO")))
        self.check("\n".join((EMPTY, path)))
        self.check("\n".join((EMPTY, enabled, "LAYOUT PATH Feed7.oas Emit7.oas")))
        self.check("\n".join((EMPTY, enabled, "LAYOUT PATH emit7.oas")))
        self.check("\n".join((EMPTY, enabled, "LAYOUT PATH STDIN")))

    def test_conflicts_require_a_common_configuration(self):
        path = "LAYOUT PATH Emit7.oas"
        enabled = USE_DB + "YES"
        self.check(f"#IFDEF MODE7\n{EMPTY}\n#ELSE\n{EMPTY}\n#ENDIF")
        self.check(f"#IFDEF MODE7\n{EMPTY}\n#ELSE\n{enabled}\n#ENDIF\n{path}")
        self.check(f"{enabled}\n#IFDEF MODE7\n{path}\n#ELSE\n{EMPTY}\n#ENDIF")
        self.check(f"#IFDEF MODE7\n{EMPTY}\n#ENDIF\n{EMPTY}", DUPLICATE, "Emit7.oas",
                   strict=False, severity="warning")
        self.check(f"{EMPTY}\n#IFDEF MODE7\n{enabled}\n#ENDIF\n{path}", FIRST, "Emit7.oas",
                   strict=False, severity="warning")

    def assert_recovery(self, prefix, separator, following):
        src = prefix + separator + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree = parse(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(error.skipped_text, prefix)
        self.assertNotIsInstance(kept, ast.ErrorNode)
        self.assertEqual(kept.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_incomplete_coordinates_keep_same_line_directive(self):
        self.assert_recovery(RECORD, " ", "PRECISION 400")
        self.assert_recovery(RECORD + " 3", " ", "PRECISION 400")

    def test_dangling_sign_keeps_next_operation(self):
        for sign in ("+", "-"):
            for coords in (" ", " 3 "):
                with self.subTest(sign=sign, coords=coords):
                    self.assert_recovery(RECORD + coords + sign, "\n", "17 AND 19")

    def test_signed_coordinates_can_wrap(self):
        tree, _ = self.trees(RECORD + " -\n17 +\n19")
        self.assertEqual([n.value for n in tree.statements[0].arguments[-2:]], [-17, 19])

    def test_partial_directive_name_can_be_a_coordinate(self):
        self.check("VARIABLE flag 7\n" + RECORD + " flag 19")

    def test_infix_after_finished_placement(self):
        for prefix in (EMPTY, RECORD + " -3 4"):
            self.check(prefix + " 17 AND 19")
            for sep in (" ", "\n"):
                for op in ("17 AND 19", "Wire7 AND Wire8"):
                    with self.subTest(prefix=prefix, sep=sep, op=op):
                        tree, _ = self.trees(prefix + sep + op)
                        self.assertEqual([n.source_text for n in tree.statements], [prefix, op])
            with self.assertRaises(ParseError):
                parse(prefix + " 17", strict=True)
