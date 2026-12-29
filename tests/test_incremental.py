"""Full validation is the oracle for every incremental edit."""

import unittest
from unittest.mock import patch

from svrf_parser import IncrementalValidator, validate_svrf
from svrf_parser.semantic import validate_semantics
from svrf_parser.snapshot import ValidationSnapshot, _Source


DECK = (
    "LAYER Metal 1\r\nLAYER Via 2\r\n"
    "// spacing\n  Gap { EXT Metal < 0.25 }\r\n"
    "Width { INT Via >= 1.50 }\nKeep { COPY Metal }\n"
)


class IncrementalTests(unittest.TestCase):
    def check(self, session, source, reused=0, strict=False):
        result = session.validate(source)
        self.assertEqual(session.reused_rules, reused)
        self.compare(result, source, strict)
        return result

    def compare(self, result, source, strict):
        expected = validate_svrf(
            source, filename="editor", strict=strict,
            follow_includes=False, classify_external=False,
        )
        for key in ("valid", "errors", "warnings", "profile", "policy_summary"):
            self.assertEqual(getattr(result, key), getattr(expected, key), key)
        if expected.program is None:
            self.assertIsNone(result.program)
        else:
            self.assertTrue(result.program.structurally_equal(expected.program, include_position=True))
            self.assertEqual(
                [(n.filename, n.source_text) for n in result.program.walk()],
                [(n.filename, n.source_text) for n in expected.program.walk()],
            )
        return expected

    def check_snapshot(self, snap, source, strict=True):
        self.assertEqual(snap.text, source)
        expected = self.compare(snap.materialize(), source, strict)
        self.assertEqual(snap.valid, expected.valid)
        self.assertEqual(snap.diagnostics, tuple(expected.diagnostics))
        self.assertEqual(snap.profile, expected.profile)
        self.assertEqual(snap.policy_summary, expected.policy_summary)
        if expected.program is None:
            self.assertIsNone(snap.program)
        else:
            self.assertEqual(
                [(n.node_type, n.span, n.start_offset, n.end_offset, n.source_text) for n in snap.program.walk()],
                [(type(n).__name__, n.span, n.start_offset, n.end_offset, n.source_text) for n in expected.program.walk()],
            )

    def test_offset_edits_share_syntax_without_materializing(self):
        session = IncrementalValidator("editor", strict=True)
        original = session.snapshot(DECK)
        before = original.program.statements
        first = DECK.index("0.25")
        second = DECK.index("1.50")
        with patch("svrf_parser.incremental.validate_svrf", side_effect=AssertionError), \
             patch.object(ValidationSnapshot, "materialize", side_effect=AssertionError), \
             patch.object(_Source, "text", side_effect=AssertionError), \
             patch("svrf_parser.incremental.validate_semantics", wraps=validate_semantics) as check:
            changed = session.apply_edit(first, first + 4, "2.50")
            self.assertEqual(session.reused_rules, 2)
            self.assertIs(changed.program.statements[0], before[0])
            self.assertIsNot(changed.program.statements[2], before[2])
            self.assertIs(changed.program.statements[3], before[3])
            self.assertIs(changed.program.statements[4], before[4])
            longer = session.apply_edit(second + 4, second + 4, "00")
            self.assertEqual(check.call_count, 2)
            self.assertEqual([[s.name for s in call.args[0].statements] for call in check.call_args_list],
                             [["METAL", "VIA", "GAP"], ["METAL", "VIA", "WIDTH"]])
            self.assertIs(longer.program.statements[2], changed.program.statements[2])
            moved = longer.program.statements[-1]
            self.assertTrue(moved.shares_syntax(before[-1]))
            self.assertEqual(moved.start_offset, before[-1].start_offset + 2)
        source = DECK.replace("0.25", "2.50")
        self.assertIs(session.snapshot(longer.text), longer)
        self.assertEqual(session.reused_rules, 3)
        session.clear()
        self.check_snapshot(original, DECK)
        self.check_snapshot(changed, source)
        self.check_snapshot(longer, source.replace("1.50", "1.5000"))

    def test_width_changes_including_same_line_and_multiline_rules(self):
        for separator in (" ", "\n", "\r", "\r\n"):
            with self.subTest(separator=separator):
                session = IncrementalValidator("editor", strict=True)
                text = ("// \u03bb\r\nLAYER A 1\nLAYER Longer 2\n" + separator.join((
                    "First { INT A >= 1.25 }", "Second { EXT\rA < 0.30 }",
                    "Third { COPY A }", "Last { INT A >= 3 }")))
                session.snapshot(text)
                for old, new in (("1.25", "1.2"), ("0.30", "1e-10"), ("COPY A", "COPY Longer"),
                                 ("1.2", "12345"), ("12345", "4"), ("3", "30")):
                    start = text.index(old)
                    snap = session.apply_edit(start, start + len(old), new)
                    text = text[:start] + new + text[start + len(old):]
                    self.assertEqual(session.reused_rules, 3)
                    self.check_snapshot(snap, text)

    def test_read_only_values_and_detached_materialization(self):
        session = IncrementalValidator("editor", strict=True)
        snap = session.snapshot(DECK)
        rule = snap.program.statements[2]
        with self.assertRaises(AttributeError):
            rule.name = "Changed"
        with self.assertRaises(AttributeError):
            rule.name.spelling = "Changed"
        with self.assertRaises(TypeError):
            rule.body[0] = None
        with self.assertRaises(TypeError):
            snap.profile.feature_counts["rule_check"] = 0
        with self.assertRaises(AttributeError):
            snap.valid = False
        result = snap.materialize()
        result.profile.feature_counts.clear()
        result.program.statements[2].name.spelling = "Changed"
        result.program.statements[2].body[0].constraints.clear()
        result.program.statements.clear()
        rule.materialize().body.clear()
        self.check_snapshot(snap, DECK)
        self.assertEqual(rule.name.spelling, "Gap")

    def test_fallback_diagnostics_and_invalid_edits(self):
        session = IncrementalValidator("editor", strict=True)
        with self.assertRaises(RuntimeError):
            session.apply_edit(0, 0, "A")
        snap = session.snapshot(DECK)
        for start, end in ((-1, 0), (2, 1), (1, len(DECK)+1)):
            with self.assertRaises(ValueError):
                session.apply_edit(start, end, "")
        self.assertIs(session.apply_edit(1, 1, ""), snap)
        start = DECK.rindex("Metal")
        error = session.apply_edit(start, start + 5, "Missing")
        self.assertEqual(session.reused_rules, 2)
        with self.assertRaises(TypeError):
            error.diagnostics[0].metadata["symbol"] = "A"
        error.materialize().errors[0].metadata.clear()
        self.check_snapshot(error, DECK[:start] + "Missing" + DECK[start + 5:])
        self.check_snapshot(session.apply_edit(start, start + 7, "Metal"), DECK)
        self.check_snapshot(session.apply_edit(0, len(DECK), "X = ("), "X = (")
        self.assertEqual(session.reused_rules, 0)
        self.check_snapshot(session.apply_edit(0, 5, DECK), DECK)

    def test_rule_local_diagnostics_shift_and_clear_independently(self):
        for strict in (False, True):
            text = "LAYER A 1\nR1 { INT A > 1 } R2 { COPY A }\nR3 { EXT A < 2 }"
            session = IncrementalValidator("editor", strict)
            session.snapshot(text)
            versions = []
            with patch("svrf_parser.incremental.validate_svrf", side_effect=AssertionError):
                for rule, old, new in (("R3", "A", "Later"), ("R2", "A", "Near"),
                                       ("R1", "A", "First"), ("R1", "1", "1.302"),
                                       ("R2", "Near", "A"), ("R3", "Later", "A"), ("R1", "First", "A")):
                    start = text.index(old, text.index(rule) + len(rule))
                    snap = session.apply_edit(start, start + len(old), new)
                    text = text[:start] + new + text[start + len(old):]
                    self.assertEqual(session.reused_rules, 2)
                    versions.append((snap, text))
            for snap, source in versions:
                self.check_snapshot(snap, source, strict)

    def test_nested_fallback_and_private_numeric_sites(self):
        session = IncrementalValidator("editor", strict=True)
        text = "PRECISION 1000\nVARIABLE Big 1e999\nX = " + " + ".join(["1"] * 1200)
        snap = session.snapshot(text)
        result = snap.materialize()
        self.assertEqual(result.program.statements[0].arguments.field(0).source_text, "1000")
        result.program.statements[0].arguments.field(0).value = 2
        result.program.statements[1].values[0].value.spelling = "0"
        with self.assertRaises(AttributeError):
            snap.program.statements[1].values[0].value.spelling = "0"
        self.check_snapshot(snap, text)

    def test_frozen_diagnostic_lists_match_fresh_validation(self):
        text = "DMACRO Test A B { COPY A }\nCMACRO Test 1"
        session = IncrementalValidator("editor", strict=True)
        snap = session.snapshot(text)
        counts = snap.errors[0].metadata["expected_counts"]
        self.assertEqual(counts, [2])
        with self.assertRaises(TypeError):
            counts[0] = 3
        snap.materialize().errors[0].metadata["expected_counts"].clear()
        self.check_snapshot(session.apply_edit(len(text), len(text), " 2"), text + " 2")
        self.check_snapshot(snap, text)

    def test_retained_views_after_mixed_edits_and_fallback(self):
        text = "// \u03bb\r\nLAYER A 1\r\nR { INT A > 1 } S { COPY\r\n A } T { COPY A }"
        session = IncrementalValidator("editor", strict=True)
        session.snapshot(text)
        start = text.rindex("A")
        first = session.apply_edit(start, start + 1, "Missing")
        text = text[:start] + "Missing" + text[start + 1:]
        first_ref = first.program.statements[-1].body[0].operand
        wider = text.replace("> 1", "> 12345")
        second = session.snapshot(wider)
        second_ref = second.program.statements[-1].body[0].operand
        self.assertTrue(second_ref.shares_syntax(first_ref))
        self.assertEqual(second_ref.span, first_ref.span)
        self.assertEqual(second_ref.start_offset, first_ref.start_offset + 4)
        start = wider.index("A }")
        third = session.apply_edit(start, start + 1, "OtherLayer")
        third_ref = third.program.statements[-1].body[0].operand
        self.assertTrue(third_ref.shares_syntax(first_ref))
        self.assertEqual(third_ref.col, first_ref.col + len("OtherLayer") - 1)
        self.check_snapshot(session.snapshot("X = ("), "X = (")
        session.clear()
        self.check_snapshot(first, text)
        self.check_snapshot(second, wider)
        self.check_snapshot(third, wider.replace("A }", "OtherLayer }"))
        for ref, source in ((first_ref, text), (second_ref, wider), (third_ref, third.text)):
            self.assertEqual(ref.materialize().start_offset, source.index("Missing"))
            self.assertEqual(source[ref.start_offset:ref.end_offset], "Missing")

    def test_successive_edits_only_validate_one_rule_and_declarations(self):
        for strict in (False, True):
            session = IncrementalValidator("editor", strict=strict)
            text = DECK
            original = self.check(session, text, strict=strict)
            for before, after, name in (("0.25", "0.255", "Gap"), ("1.50", "2.00", "Width"),
                                        ("0.255", "4e-2", "Gap"), ("INT", "EXT", "Width"),
                                        ("Via >=", "All >=", "Width"), ("COPY Metal", "COPY Via", "Keep")):
                text = text.replace(before, after)
                with patch("svrf_parser.incremental.validate_semantics", wraps=validate_semantics) as check:
                    self.check(session, text, 2, strict)
                check.assert_called_once()
                statements = check.call_args.args[0].statements
                self.assertEqual([s.name for s in statements], ["METAL", "VIA", name.upper()])
            self.assertEqual(original.program.source_text, DECK)
            self.assertEqual(original.program.statements[2].body[0].constraints[0].value.value, 0.25)
            self.check(session, text, 3, strict)
            session.clear()
            self.assertEqual(session.reused_rules, 0)
            self.check(session, text, strict=strict)

    def test_snapshot_is_not_writable_through_previous_results(self):
        session = IncrementalValidator("editor")
        source = DECK.replace("EXT Metal", "EXT /*" + "x" * 300 + "*/ Metal")
        for i in range(4):
            result = self.check(session, source.replace("0.25", f"0.2{i}"), 2 if i else 0)
            result.program.statements[0].name = "Other"
            result.program.statements[3].body.clear()
            result.profile.feature_counts.clear()
            result.errors.append(None)

    def test_unsupported_changes_fall_back(self):
        for text in (
            DECK.replace("0.25", "0.26").replace("1.50", "1.55"),
            DECK.replace("0.25", "0.26").replace("spacing", "comment"),
            DECK.replace("Metal 1", "Metal 3"),
            DECK.replace("0.25", "1+20"),
            DECK.replace("0.25", "1e99").replace("1.50", "oops"),
            DECK.replace("0.25", "0 }{"),
            DECK + "#ENDIF\n",
            "",
        ):
            with self.subTest(text=text):
                session = IncrementalValidator("editor", strict=True)
                self.check(session, DECK, strict=True)
                self.check(session, text, strict=True)

    def test_unsupported_sources_and_previous_diagnostics_are_never_reused(self):
        for text in (
            "#IFDEF X\n" + DECK + "#ENDIF\n",
            'INCLUDE "extra"\n' + DECK,
            "DMACRO MacroOne T { COPY T }\n" + DECK,
            DECK.replace("COPY Metal", "COPY Missing"),
            DECK.replace("COPY Metal", "@ annotation\n COPY Metal"),
            DECK.replace("COPY Metal", "COPY Metal\n COPY Via"),
            DECK.replace("LAYER Via 2", "LAYER Via 2 3"),
            DECK.split("Width")[0],
        ):
            with self.subTest(text=text):
                session = IncrementalValidator("editor")
                self.check(session, text)
                self.check(session, text.replace("0.25", "0.35"))
                self.check(session, DECK)
                self.check(session, DECK.replace("1.50", "1.55"), 2)
