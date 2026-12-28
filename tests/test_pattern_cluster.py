import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CLUSTER = "DFM PATTERN CLUSTER Groups REF_CLASSIFY_PROPERTY familyKey "
FILTER = "DFM PATTERN FILTER Boxes "
DEFS = "LAYER Groups 8\nLAYER Boxes 9\nLAYER Marks 10\nVARIABLE Margin 0.25\n"


class PatternClusterTests(CrossParserChecks):
    def operation(self, body):
        source = DEFS + "Selected = " + body + "\nKeep = Boxes"
        tree, _ = self.trees(source)
        self.check(source)
        selected, keep = tree.statements[-2:]
        op = selected.expression
        self.assertEqual((op.source_text, op.constraints, keep.name), (body, [], "KEEP"))
        self.assertTrue(all(isinstance(m, ast.GeometryOption) for m in op.modifiers))
        return op

    def test_line_end_constraints_and_counts(self):
        op = self.operation(CLUSTER + "CLASS_COUNT class_count PATTERN_COUNT Pattern_Count REF_DUP_COUNT copies\n"
                            "OUTPUT REP NO_HIER STORE_PATTERNS\nEDGE_TOLERANCE LINE_ENDS "
                            "WITH_LENGTH >= Margin < 2.5 INSIDE_TOL 0.1 OUTSIDE_TOL (Margin + 1)")
        self.assertEqual([x.name for x in op.operands], ["GROUPS"])
        self.assertEqual([x.name for x in op.walk() if isinstance(x, ast.DfmPropertyLabel)],
                         ["familyKey", "class_count", "Pattern_Count", "copies"])
        output, store, edge = op.modifiers[-3:]
        self.assertEqual([m.kind for m in output.arguments], ["REP", "NO_HIER"])
        self.assertEqual((store.kind, edge.kind), ("STORE_PATTERNS", "EDGE_TOLERANCE"))
        ends, = edge.arguments
        length, inside, outside = ends.arguments
        self.assertEqual((ends.kind, length.kind), ("LINE_ENDS", "WITH_LENGTH"))
        self.assertEqual([(c.op, c.source_text) for c in length.arguments], [(">=", ">= Margin"), ("<", "< 2.5")])
        self.assertTrue(all(isinstance(c, ast.Constraint) for c in length.arguments))
        self.assertEqual(inside.source_text, "INSIDE_TOL 0.1")
        self.assertEqual(outside.arguments[0].op, "+")

    def test_exact_and_window_modes(self):
        exact = self.operation(CLUSTER + "EDGE_TOLERANCE EXACT_CG Margin IGNORE_EXTENT OUTPUT ALL")
        value, = exact.modifiers[1].arguments
        self.assertEqual((value.kind, value.arguments[0].name), ("EXACT_CG", "MARGIN"))
        marked = self.operation(CLUSTER + "WINDOW_SIZE 4 WINDOW_MARKER commonBox CLUSTER_PROPERTY picked STORE_PATTERNS")
        window, label, store = marked.modifiers[1:]
        width, marker = window.arguments
        self.assertEqual((width.value, marker.kind), (4, "WINDOW_MARKER"))
        self.assertIsInstance(marker.arguments[0], ast.StringLiteral)
        self.assertEqual((marker.arguments[0].value, marker.arguments[0].source_text), ("commonBox", "commonBox"))
        self.assertEqual((label.arguments[0].name, store.kind), ("picked", "STORE_PATTERNS"))
        cropped = self.operation(CLUSTER + "WINDOW_SIZE 4 CROPPED OUTPUT REP STORE_PATTERNS")
        self.assertEqual(cropped.modifiers[1].arguments[-1].kind, "CROPPED")

    def test_filter_property_and_preserve_source(self):
        op = self.operation(FILTER + 'Marks PROPERTY "Rank Key" MAX PRESERVE Marks ALLOW_TIES')
        self.assertEqual([x.name for x in op.operands], ["BOXES", "MARKS"])
        prop, preserve, ties = op.modifiers
        label, mode = prop.arguments
        self.assertIsInstance(label, ast.DfmPropertyLabel)
        self.assertEqual((label.name, mode.kind, ties.kind), ("Rank Key", "MAX", "ALLOW_TIES"))
        self.assertEqual((preserve.source_text, preserve.arguments[0].name), ("PRESERVE Marks", "MARKS"))
        single = self.operation(FILTER + "PROPERTY rankKey MIN PRESERVE ALLOW_TIES")
        self.assertEqual((len(single.operands), single.modifiers[1].arguments), (1, []))

    def test_wrapped_fields_and_statement_boundaries(self):
        for body in (FILTER + "Mask PROPERTY Area MIN PRESERVE Mask",
                     CLUSTER + "EDGE_TOLERANCE LINE_ENDS WITH_LENGTH != 3 INSIDE_TOL 0 OUTSIDE_TOL 1"):
            wrapped = "\r\n // next field\r\n ".join(body.split())
            tree, _ = self.trees("Check {\n" + wrapped + "\nOUTPUT = Boxes\nBoxes OR OUTPUT\n}")
            op, assignment, union = tree.statements[0].body
            self.assertEqual((op.source_text, assignment.name, union.op), (wrapped, "OUTPUT", "OR"))
            if body.startswith(FILTER):
                self.assertEqual(op.modifiers[-1].arguments[0].name, "MASK")
        body = FILTER + "PROPERTY rankKey MIN PRESERVE"
        for suffix in (" OR Marks", "\nMarks OR Boxes"):
            tree, _ = self.trees("Check { " + body + suffix + " }")
            statements = tree.statements[0].body
            self.assertEqual(statements[-1].op, "OR")
            op = statements[0].left if len(statements) == 1 else statements[0]
            self.assertEqual(op.source_text, body)

    def test_invalid_options_preserve_following_assignment(self):
        cases = (
            "DFM PATTERN CLUSTER Groups WINDOW_SIZE 1", CLUSTER, CLUSTER + "EDGE_TOLERANCE EXACT_CG",
            CLUSTER + "EDGE_TOLERANCE EXACT_CG OUTPUT ALL",
            *(CLUSTER + "EDGE_TOLERANCE LINE_ENDS WITH_LENGTH " + tail for tail in (
                "INSIDE_TOL 1 OUTSIDE_TOL 1", "> 2 < 4 < 5 INSIDE_TOL 1 OUTSIDE_TOL 1",
                "> 2 OUTSIDE_TOL 3", "< 3 INSIDE_TOL 1 OUTSIDE_TOL")),
            *(CLUSTER + "WINDOW_SIZE 2 " + tail for tail in (
                "WINDOW_MARKER", "CROPPED", "CROPPED OUTPUT ALL STORE_PATTERNS",
                "WINDOW_MARKER win CROPPED OUTPUT REP STORE_PATTERNS", "EDGE_TOLERANCE EXACT_CG 1",
                "IGNORE_EXTENT OUTPUT REP STORE_PATTERNS", "PATTERN_COUNT total", "REF_DUP_COUNT repeats",
                "OUTPUT ALL NO_HIER", "OUTPUT REP OUTPUT ALL", "OUTPUT REP CROPPED STORE_PATTERNS",
                "STORE_PATTERNS STORE_PATTERNS")),
            *(FILTER + tail for tail in (
                "Marks Extra PROPERTY rankKey MIN", "PROPERTY MAX", "PROPERTY rankKey",
                "PROPERTY rankKey MIN MAX", "PROPERTY rankKey MAX PRESERVE PRESERVE",
                "PROPERTY rankKey MIN ALLOW_TIES ALLOW_TIES")),
        )
        for index, body in enumerate(cases):
            with self.subTest(case=index):
                source = "Broken = " + body + "\nOUTPUT = Boxes"
                with self.assertRaises(ParseError):
                    parse(source, strict=True)
                tree, errors = parse_with_diagnostics(source)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, keep = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(keep.name, "OUTPUT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(source, "--strict", "--ast", rc=1)
                    native = json.loads(self.native(source, "--ast", "--spans"))["statements"]
                    self.assertEqual([(s["type"], offsets(s)) for s in native],
                                     [(s["type"], offsets(s)) for s in tree.to_dict()["statements"]])
