"""Field ownership and recovery for RDB operation and check lists."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets


HEADS = ("DRC SELECT RDB", "DRC UNSELECT RDB")


class RdbSelectEdges(CrossParserChecks):
    def test_qualified_names_are_not_options_or_commands(self):
        for head in HEADS:
            for raw, value in (('dEn /* gap */ :: "u v":007', "dEn::u v:007"),
                               ("NaR : r19*", "NaR:r19*"), ("DFMRDB // wrap\r\n::k5", "DFMRDB::k5"),
                               ("LAYER :: COPY", "LAYER::COPY"), ("r19 :: AND", "r19::AND"),
                               ('nAr::\n"r 19"', "nAr::r 19"), ("dEn :: *OR", "dEn::*OR"),
                               ("?b17 :: c* : ?x", "?b17::c*:?x"), ("AND-?k5", "AND-?k5")):
                with self.subTest(head=head, raw=raw):
                    prefix = head + " DEN b17 "
                    src = prefix + raw
                    node, = self.trees(src)[0].statements
                    op, first, last = node.arguments
                    self.assertEqual((op.kind, first.value), ("DEN", "b17"))
                    self.assertIsInstance(last, ast.StringLiteral)
                    self.assertEqual((last.value, last.source_text), (value, raw))
                    self.assertEqual((last.start_offset, last.end_offset), (len(prefix), len(src)))
                    self.check(src)

    def test_qualified_keyword_before_statement(self):
        for head in HEADS:
            for name in ("dEn :: COPY", "LAYER\n::b17", "LAYER :: AND"):
                row = head + " NAR " + name
                for tail in ("AND 1 2", "LAYER k5 7", "k5 = COPY 7", "1 AND 2"):
                    with self.subTest(head=head, name=name, tail=tail):
                        src = row + " " + tail
                        first, kept = self.trees(src)[0].statements
                        self.assertEqual((first.source_text, kept.source_text), (row, tail))
                        self.assertEqual(first.arguments[-1].source_text, name)
                        self.check(src)

    def test_following_operations(self):
        for head in HEADS:
            row = head + " DFMRDB b17"
            for tail in ("AND 1 2", "OR 2 3", "AND 1 > 2", "INSIDE EDGE 1 2", "NOT INTERACT 1 2",
                         "1 AND COPY 2", "1 INSIDE EDGE 2", "1 NOT INTERACT 2", "(1) NOT AND 2",
                         "1 AREA > 0", "1 ANGLE >= 3", "1 WITH WIDTH > 0", "1 AND > 2",
                         "1 SIZE BY 3", "1 COPY", '1 NET "n17"', "DEN :: k5 AND 2",
                         "NOT AREA 1 > 0", "(1) ANGLE >= 3", "1 AND(2 OR 3)"):
                with self.subTest(head=head, tail=tail):
                    first, kept = self.trees(row + " " + tail)[0].statements
                    self.assertEqual((first.source_text, kept.source_text), (row, tail))
                    self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row)+1))

    def test_required_fields_and_order(self):
        cases = []
        for head in HEADS:
            row = head + " NAR"
            for tail in ("AND 1 2", "1 AREA > 0", "DFMRDB :: k5 = COPY 1", "DEN :: k5 { COPY 3 }"):
                cases.append((row + " " + tail, [("semantic.directive.missing_argument", "error", 0, len(row))]))
                cases.append((row + " b17 " + tail, []))
            for op in ("DEN", "NAR", "DFMRDB"):
                start = len(head)+1
                cases.append((head + " " + op + " :: k5", [("validation.parse_error", "error", start, start+len(op))]))
            prefix = row + " dEn :: k5 "
            cases.append((prefix + "NaR", [("semantic.rule_selection.option_order", "error", len(prefix), len(prefix)+3)]))
        check_matrix(self, cases, strict=True)

    def test_recovery_keeps_following_statement(self):
        for head in HEADS:
            for bad, site in (("b17::", "::"), ("b17:sub:", ":"), ("b17 ::", "::"), ("b*17::", "::"),
                              ("b17 ...", "."), ("(q17 = COPY 3)", "("), ('b17 :: "open', '"open')):
                row = head + " DEN " + bad
                start = row.index(site) if site == "." else row.rindex(site)
                for gap, tail in (("\n", "k5 = COPY 7"), (" ", "LAYER k5 7"), (" ", "AND 1 2"),
                                  ("\n", "1 AREA > 0")):
                    if site.startswith('"') and gap == " ":
                        continue
                    with self.subTest(row=row, tail=tail):
                        src = row + gap + tail
                        self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(site))])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, = diagnostics
                        self.assertEqual((error.code, error.start_offset, error.end_offset),
                                         ("parser.parse_error", start, start+len(site)))
                        rejected, kept = tree.statements
                        self.assertIsInstance(rejected, ast.ErrorNode)
                        self.assertEqual((rejected.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            rejected, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((rejected["type"], offsets(rejected)), ("ErrorNode", (0, len(row))))
                            self.assertEqual(offsets(kept), (len(row+gap), len(src)))
