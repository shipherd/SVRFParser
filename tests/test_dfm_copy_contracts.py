import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class DfmCopyContracts(CrossParserChecks):
    def test_wrapped_list_ends_before_next_operation(self):
        for following in ("COPY Patch", "Patch COPY", "AREA Patch > 1", "(Patch OR Tile) AREA > 1"):
            with self.subTest(following=following):
                body = 'DFM COPY\nTile\n"Second"\nGroup::Last'
                tree, _ = self.trees("CheckA {\nOut=" + body + "\n" + following + "\n}")
                out, operation = tree.statements[0].body
                self.assertEqual((out.expression.source_text, operation.source_text), (body, following))
                self.assertEqual([x.source_text for x in out.expression.operands],
                                 ["Tile", '"Second"', "Group::Last"])

    def test_wrapped_region_fields_and_separate_snap(self):
        body = "DFM COPY Tile REGION\nUNMERGED SNAP BY\nGrid STEP 2 +\n3"
        tree, _ = self.trees("CheckA {\nOut=" + body + "\nSNAP Patch 1\n}")
        out, snap = tree.statements[0].body
        self.assertEqual((out.expression.source_text, snap.op), (body, "SNAP"))
        region, = out.expression.modifiers
        self.assertEqual([field.kind for field in region.arguments], ["UNMERGED", "SNAP BY", "STEP"])
        self.assertEqual(region.arguments[-1].arguments[0].op, "+")

    def assert_recovery(self, tail, following, site):
        src = "Out=DFM COPY" + tail + "\n" + following + "\nKeep=Tile"
        self.check(src, "validation.parse_error", site)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        bad, operation, keep = tree.statements
        self.assertIsInstance(bad, ast.ErrorNode)
        self.assertEqual((operation.source_text, keep.name), (following, "KEEP"))
        if os.getenv("SVRF_NATIVE_EXE"):
            bad, op, keep = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((bad["type"], op["type"], offsets(op)),
                             ("ErrorNode", type(operation).__name__, (operation.start_offset, operation.end_offset)))

    def test_missing_operands_leave_the_next_operation_intact(self):
        for tail in ("", " Tile REGION SNAP BY", " Tile REGION STEP", " Tile REGION TOLERANCE", " Tile CELL LIST"):
            for following, site in (("COPY Patch", "COPY"), ("Patch COPY", "Patch"),
                                    ("Patch OR Tile", "Patch"), ("(Patch OR Tile) AREA > 1", "(")):
                with self.subTest(tail=tail, following=following):
                    self.assert_recovery(tail, following, site)

    def test_list_cannot_resume_after_options_or_take_brackets(self):
        for tail, site in ((" Tile UID Patch", "Patch"), (" Tile REGION STEP 1 2", "2"),
                           (" Tile CELL LIST Names 3", "3"), (" Tile [value=1]", "[")):
            with self.subTest(tail=tail):
                self.assert_recovery(tail, "COPY Tile", site)

    def test_incomplete_measurement_does_not_extend_into_next_operation(self):
        for following in ("COPY Patch", "Patch AREA > 2"):
            with self.subTest(following=following):
                self.assert_recovery(" Tile REGION STEP 1 +", following, "1")
