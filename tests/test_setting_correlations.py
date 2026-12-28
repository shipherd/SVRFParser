"""Duplicate settings across dependent controls and reordered partitions."""

from itertools import product

from svrf_parser import parse
from svrf_parser.preprocessor_guards import GuardIndex, configuration_rows, coverage
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_single_settings import DUPLICATE, EXACT


FIRST = EXACT + " YES"
SECOND = EXACT + " NO"


def guarded(test, body, other=None):
    head = "#IFNDEF " if test.startswith("!") else "#IFDEF "
    alt = "" if other is None else "\n#ELSE\n" + other
    return head + test.lstrip("!") + "\n" + body + alt + "\n#ENDIF"


def partition(width, gap=False):
    controls = [f"$P{i}" for i in range(width)]
    rows = []
    for i, key in enumerate(controls):
        body = guarded(key, FIRST)
        for earlier in reversed(controls[:i]):
            body = guarded("!" + earlier, body)
        rows.append(body)
    if not gap:
        # Reverse the nesting of the all-false leaf: no common subtree.
        body = FIRST
        for key in controls:
            body = guarded("!" + key, body)
        rows.append(body)
    return "\n".join([*rows, SECOND])


class SettingCorrelations(CrossParserChecks):
    def check_levels(self, rows):
        for strict in (False, True):
            cases = []
            for src, level in rows:
                pos = src.rindex(SECOND)
                severity = "error" if strict or level == 2 else "warning"
                want = [(DUPLICATE, severity, pos, pos + len(SECOND))] if level else []
                cases.append((src, want))
            check_matrix(self, cases, strict=strict)

    def test_control_write_truth_table(self):
        cases = []
        for yes, no, suffix in (("#DEFINE $T", "#UNDEFINE $T", ""),
                                ("#UNDEFINE $T", "#DEFINE $T", ""),
                                ("#DEFINE $T ON", "#DEFINE $T OFF", " on"),
                                ("#DEFINE $T", None, ""), ("#UNDEFINE $T", None, "")):
            prefix = guarded("$A", yes, no)
            worlds = set(product((False, True), repeat=2))
            paths = {}
            for key in ("$A", "$T" + suffix):
                active = set()
                for a, default in worlds:
                    write = yes if a else no
                    result = default if write is None else write in ("#DEFINE $T", "#DEFINE $T ON")
                    if (a if key == "$A" else result):
                        active.add((a, default))
                paths[key], paths["!" + key] = active, worlds - active
            for left, right in product(paths, repeat=2):
                overlap = paths[left] & paths[right]
                level = 0 if not overlap else 2 if overlap == paths[right] else 1
                src = "\n".join((prefix, guarded(left, FIRST), guarded(right, SECOND)))
                cases.append((src, level))
                nested = guarded(left, guarded(right, FIRST + "\n" + SECOND))
                cases.append((prefix + "\n" + nested, 2 if overlap else 0))
        self.check_levels(cases)

    def test_write_versions_and_shadowing(self):
        write = guarded("$A", "#DEFINE $T", "#UNDEFINE $T")
        prior = guarded("$A", FIRST)
        self.check_levels([
            (write + "\n" + prior + "\n#UNDEFINE $T\n" + guarded("!$T", SECOND), 1),
            (write + "\n" + prior + "\n" + guarded("$A", "#UNDEFINE $T") +
             "\n" + guarded("$T", SECOND), 0),
            (prior + "\n" + write + "\n" + guarded("$B", "#DEFINE $T") +
             "\n" + guarded("$T", SECOND), 1),
            (prior + "\n" + write + "\n#UNDEFINE $A\n" + guarded("!$A", SECOND), 1),
            (guarded("$T", FIRST) + "\n" + guarded("$A", "#DEFINE $T", guarded("$T", SECOND)), 2),
        ])

    def test_nested_writes_need_a_proof_on_both_outer_arms(self):
        switch = guarded("$A", "#DEFINE $T", "#UNDEFINE $T")
        repeated = guarded("$B", switch, switch)
        partial = guarded("$B", switch)
        prior = guarded("$A", FIRST)
        self.check_levels([
            ("\n".join((repeated, prior, guarded("!$T", SECOND))), 0),
            ("\n".join((repeated, prior, guarded("$T", SECOND))), 2),
            ("\n".join((partial, prior, guarded("!$T", SECOND))), 1),
            ("\n".join((partial, prior, guarded("$T", SECOND))), 1),
        ])

    def test_reordered_partition(self):
        self.check_levels([(partition(n, gap), 1 if gap else 2)
                           for n in (6, 7, 10, 14) for gap in (False, True)])

    def test_replay_and_within(self):
        rows = parse(partition(8), strict=True).statements
        guards = GuardIndex(rows)
        leaves = [r for _, r, _ in configuration_rows(rows, guards)]
        for owners in (leaves[:-1], leaves[-2::-1]):
            self.assertEqual(coverage(iter(owners), guards.root), 2)
            self.assertEqual(coverage(owners, guards.root, within=leaves[0].opposite), 2)

    def test_wide_partial_cover_is_bounded(self):
        rows = parse("\n".join(guarded(f"$P{i}", FIRST) for i in range(256)), strict=True).statements
        guards = GuardIndex(rows)
        owners = [r for _, r, _ in configuration_rows(rows, guards)]
        before = len(guards.root.arms)
        class CountPasses:
            scans = 0

            def __iter__(self):
                self.scans += 1
                yield from owners

        paths = CountPasses()
        self.assertEqual(coverage(paths, guards.root), 1)
        # One initial scan, then at most eight pivot scans and two arms each.
        self.assertLessEqual(paths.scans, 25)
        self.assertEqual(len(guards.root.arms), before)

    def test_long_chain_of_writes(self):
        writes = [guarded(f"$P{i}", f"#DEFINE $P{i+1}", f"#UNDEFINE $P{i+1}")
                  for i in range(128)]
        self.check_levels([("\n".join([*writes, guarded("$P127", FIRST), guarded("!$P128", SECOND)]), 0)])
