"""Native incremental documents must agree with independent full validations."""

from collections.abc import Sequence
from decimal import InvalidOperation, localcontext
import gc
import os
import random
import unittest
import weakref

import svrf


DECK = (
    "// \u03bb\u4e2d\U0001f680\r\nLAYER Wire 1\rLAYER Via 2\n"
    "Gap { EXT Wire < 0.11 } Width { INT Via >= 0.22 }\r\n"
    "Mid { EXT /*x*/ Via <= 0.33 }\rLast { INT Wire >= 0.44 }\nKeep { COPY Via }"
)


def syntax(value):
    if isinstance(value, svrf.Node):
        fields = tuple((key, syntax(child)) for key, child in value.items())
        return value.kind, value.span, value.origin, value.source, fields
    if isinstance(value, Sequence) and not isinstance(value, str):
        return tuple(map(syntax, value))
    return value


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Requires the shared SVRF runtime")
class FrontendEditTests(unittest.TestCase):
    def compare(self, doc, text, strict):
        oracle = svrf.validate(text, strict=strict)
        self.assertEqual(doc.text, text)
        self.assertEqual((doc.status, doc.valid, doc.diagnostics),
                         (oracle.status, oracle.valid, oracle.diagnostics))
        self.assertEqual(syntax(doc.root), syntax(oracle.root))
        self.assertEqual(syntax(doc.rules), syntax(oracle.rules))

    def test_shared_rule_arenas_outlive_intermediate_versions(self):
        rng = random.Random(1459)
        session = svrf.Session()
        text = DECK
        doc = session.snapshot(text.encode())
        offsets = [text.index(number) for number in ("0.11", "0.22", "0.33", "0.44")]
        held, discarded = [], []
        for step in range(32):
            at = rng.choice(offsets)
            new = rng.choice([s for s in ("1e-3", "2E+1", ".323", "6000", "0.90")
                              if s != text[at:at+4]])
            if step % 7 == 0:
                held.append((doc.rules, doc.nodes("NumberLiteral")[-1], text))
            else:
                discarded.append(weakref.ref(doc))
            text = text[:at] + new + text[at+4:]
            doc = session.apply_edit(at, at + 4, new) if step % 2 else session.snapshot(text)
            self.assertEqual(doc.reused_rules, 4)
            self.compare(doc, text, True)

        session.clear()
        del session, doc
        gc.collect()
        self.assertTrue(all(ref() is None for ref in discarded))
        rng.shuffle(held)
        while held:
            rules, number, source = held.pop()
            oracle = svrf.validate(source)
            self.assertEqual(syntax(rules), syntax(oracle.rules))
            self.assertEqual(syntax(number), syntax(oracle.nodes("NumberLiteral")[-1]))
            start = number.span.begin
            self.assertNotEqual(start.offset, start.byte)
            self.assertEqual(start.byte, len(source[:start.offset].encode()))
            self.assertEqual(number.source, source[start.offset:number.span.end.offset])
            del rules, number, oracle
            gc.collect()

    def test_multiple_thresholds_share_only_unchanged_rules(self):
        session = svrf.Session()
        original = session.snapshot(DECK)
        source = DECK.replace("0.11", "1e-3").replace("0.33", "0.32")
        updated = session.snapshot(source)
        self.assertEqual(updated.reused_rules, 3)
        bad = source.replace("0.22", "0.23").replace("0.44", "1+22")
        fallback = session.snapshot(bad)
        self.assertEqual(fallback.reused_rules, 0)
        session.clear()
        self.compare(fallback, bad, True)
        self.compare(updated, source, True)
        self.compare(original, DECK, True)

    def test_replacement_and_recovery_match_full_validation(self):
        # Some invalid replacements have the same byte count as the old number.
        # They still change token boundaries or physical positions.
        changes = ("1.//", "/*x", "1\r\n2", "\u03bc12", "\U0001f680", "\x00.21",
                   "1+22", "-0.3", "1e-10", "0.125", "", "5e+0")
        for strict in (False, True):
            rng = random.Random(2444)
            session = svrf.Session(strict=strict)
            for replacement in changes:
                with self.subTest(strict=strict, replacement=replacement):
                    session.snapshot(DECK)
                    start = DECK.index(rng.choice(("0.11", "0.22", "0.33", "0.44")))
                    text = DECK[:start] + replacement + DECK[start+4:]
                    changed = session.apply_edit(start, start + 4, replacement)
                    self.compare(changed, text, strict)
                    restored = session.apply_edit(start, start + len(replacement), DECK[start:start+4])
                    self.compare(restored, DECK, strict)
                    self.compare(changed, text, strict)

    def test_oversized_exponent_keeps_each_versions_number_spelling(self):
        # Decimal cannot represent this exponent, even with a large precision.
        literal = "1e" + "9" * 24
        text = DECK.replace("0.11", literal)
        session = svrf.Session()
        old = session.snapshot(text).nodes("NumberLiteral")[0]
        at = text.index(literal) + 2
        current = session.apply_edit(at, at + 1, "8")
        self.assertEqual(current.reused_rules, 4)
        session.clear()
        for trap in (True, False):
            with localcontext() as ctx:
                ctx.traps[InvalidOperation] = trap
                self.assertEqual(old["value"], literal)
                self.assertEqual(current.nodes("NumberLiteral")[0]["value"], "1e8" + "9" * 23)
                self.compare(current, text[:at] + "8" + text[at+1:], True)
