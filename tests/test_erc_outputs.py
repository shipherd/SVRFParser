"""Reference fields, conditional single declarations, and independent output option grammars."""
from decimal import Decimal
from fractions import Fraction
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import validate_svrf_file
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets
from tests.reference_worked import ERC_OUTPUT_EXAMPLES, reference_pages

DB = "ERC RESULTS DATABASE"
MAX = "ERC MAXIMUM RESULTS"
VERTEX = "ERC MAXIMUM VERTEX"
RUN = "LVS EXECUTE ERC"
NAR = "DRC MAXIMUM RESULTS NAR"
PATHCHK = "LVS PATHCHK MAXIMUM RESULTS"
CELLS = ("DRC CELL NAME", "ERC CELL NAME")
REPORTS = ("DRC SUMMARY REPORT", "ERC SUMMARY REPORT")
DUP = "semantic.results.duplicate"
BAD = "semantic.directive.invalid_value"
SINGLES = ((DB, '"Case.db"', 'Other'), (MAX, "4", "ALL"), (VERTEX, "ALL", "8"), (RUN, "YES", "NO"),
           *((h, "YES CELL SPACE", "NO") for h in CELLS))


def guarded_cases():
    # Containment and disjointness come from four concrete assignments, not the parser's guard algebra.
    guards = ((), ((0, True),), ((0, False),), ((1, True),), ((1, False),),
              ((0, True), (1, False)), ((1, True), (0, False)), ((0, True), (1, True)), ((0, False), (1, False)))
    worlds = tuple(product((False, True), repeat=2))
    for (head, a, b), conditions in product(SINGLES, product(guards, repeat=3)):
        prior, want, src = set(), [], ""
        for i, guard in enumerate(conditions):
            active = {w for w in worlds if all(w[k] == v for k, v in guard)}
            src += "".join(("#IFDEF " if v else "#IFNDEF ") + "AB"[k] + "\n" for k, v in guard)
            row = head + " " + (b if i == 1 else a)
            if prior & active:
                want.append((DUP, "error" if active <= prior else "warning", len(src), len(src) + len(row)))
            src += row + "\n" + "#ENDIF\n" * len(guard)
            prior |= active
        yield src, sorted(want)


def option_cases():
    def optional(*parts):
        return {tuple(s for s in row if s) for row in product(*parts)}
    cell = {("NO",)} | {("YES", *tail) for tail in optional(("", "CELL SPACE"), ("", "XFORM"), ("", "ALL"))}
    modes = ("", "REPLACE", "APPEND")
    report = optional(modes, ("", "HIER"))
    forms = [(h, "", ("YES", "NO", "CELL SPACE", "XFORM", "ALL", "SPACE"), cell) for h in CELLS]
    forms.extend(((REPORTS[0], " Logs/MiX.1", ("HIER", "REPLACE", "APPEND", "EXECUTED"),
                   optional(modes, ("", "HIER"), ("", "EXECUTED"))),
                  (REPORTS[1], " Logs/MiX.1", ("HIER", "REPLACE", "APPEND", "EXECUTED"), report),
                  (DB, ' "Mixed name"', ("ASCII", "TOP", "PSEUDO", "GDS"), optional(("", "ASCII"), ("", "TOP", "PSEUDO")))))
    for head, filename, alphabet, allowed in forms:
        prefixes = {row[:i] for row in allowed for i in range(len(row)+1)}
        for size in range(4):
            for row in product(alphabet, repeat=size):
                src = head + filename
                want = []
                for j, flag in enumerate(row, 1):
                    start = len(src) + 1
                    src += " " + flag
                    if not want and row[:j] not in prefixes:
                        want.append((BAD, "error", start, len(src)))
                if not row and not filename:
                    want = [("semantic.directive.missing_argument", "error", 0, len(src))]
                assert bool(want) == (row not in allowed)
                yield src, want


def count_cases():
    for head, floor in ((MAX, 0), ("DRC MAXIMUM RESULTS", 0), (VERTEX, 4), ("DRC MAXIMUM VERTEX", 4),
                        (PATHCHK, 1), (NAR, 0)):
        for numerator in range(-12, 27):
            value = Fraction(numerator, 2)
            expr = f"({numerator} / 2)"
            for decl, count, expected in (("", f"{float(value):g}", value), ("", expr, value),
                                          ("VARIABLE Count " + expr + "\n", "Count", value),
                                          ("", "ABS" + expr, abs(value))):
                prefix = decl + head + " "
                want = [(BAD, "error", len(prefix), len(prefix)+len(count))] if expected < floor or expected.denominator != 1 else []
                yield prefix + count, want


class ErcOutputs(CrossParserChecks):
    def test_paths_flags_and_ranges(self):
        for head, file, flags in ((DB, "data/Job.42", ("ASCII", "PSEUDO")),
                                  (REPORTS[0], "reports/Sign.18", ("APPEND", "HIER", "EXECUTED")),
                                  (REPORTS[1], '"Report With Space"', ("REPLACE", "HIER"))):
            src = head + " " + file + "\n " + " ".join(flags) + "\nW = COPY Z"
            _, roots = self.trees(src)
            for root in roots:
                n, after = root["statements"]
                self.assertEqual(after["type"], "LayerAssignment")
                self.assertEqual(n["keywords"], head.split())
                f, *options = n["arguments"]
                self.assertEqual((f["type"], f["value"], src[slice(*offsets(f))]), ("StringLiteral", file.strip('"'), file))
                self.assertEqual([(v["kind"], src[slice(*offsets(v))]) for v in options], [(k, k) for k in flags])
        for h in (DB, *REPORTS):
            self.check(h + ' ""', BAD, '""')
            self.check_diagnostics(h + ' "$D/KeepCase.log"', [])

    def test_numeric_fields_and_distinct_drc_limits(self):
        for head, bad, good in ((MAX, "(-1)", "0"), (VERTEX, "3", "4")):
            self.check(head + " " + bad, BAD, bad)
            self.check(head + " 4.5", BAD, "4.5")
            self.check(head + " " + good)
            self.check(head + " ALL")
            self.check("VARIABLE N 5\n" + head + " (N + 1)")
            self.check("VARIABLE N ENVIRONMENT\n" + head + " N")
            self.check(head + " ESTIMATE 5", "semantic.directive.argument_shape", head + " ESTIMATE 5")
        self.check("VARIABLE V 2\n" + VERTEX + " V", BAD, "V")
        self.check(MAX + " X", "semantic.reference.scalar_undefined", "X")
        self.check("DRC MAXIMUM RESULTS ALL\n" + MAX + " 3\nDRC CHECK MAP A Out MAXIMUM RESULTS 8")
        self.check("DRC MAXIMUM VERTEX ALL\n" + VERTEX + " 4\nDRC CHECK MAP A Out MAXIMUM VERTICES 9")
        self.check("DRC MAXIMUM RESULTS ALL\n" + NAR + " 0\n" + PATHCHK + " 1\nDRC CHECK MAP A Out MAXIMUM RESULTS 8")
        self.check(PATHCHK + " ALL")
        self.check(NAR + " (3 + 1)")

    def test_counts_against_exact_rationals(self):
        cases = list(count_cases())
        self.assertEqual(len(cases), 936)
        check_matrix(self, cases)

    def test_scopes_and_controls_that_can_repeat(self):
        for h, a, b in SINGLES:
            first, second = h + " " + a, h + " " + b
            self.check(first + "\n" + second, DUP, second)
            self.check("#IFDEF A\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
            self.check("#IFDEF A\n" + first + "\n#ENDIF\n" + second, DUP, second, False, "warning")
            self.check("#DECRYPT\n" + first + "\n#ENDCRYPT\n" + second, DUP, second)
            self.check("DMACRO Unused {\n" + first + "\n}\n" + second)
        for h in (*REPORTS, "ERC SELECT CHECK", "ERC UNSELECT CHECK"):
            self.check(h + " One\n" + h + " Two")
        self.check("\n".join(h + " " + a for h, a, _ in SINGLES))

    def test_exact_guard_matrix(self):
        cases = list(guarded_cases())
        self.assertEqual(len(cases), 4374)
        self.assertTrue(any(not want for _, want in cases))
        check_matrix(self, cases)

    def test_option_language_matrix(self):
        cases = list(option_cases())
        self.assertEqual(len(cases), 773)
        check_matrix(self, cases)

    def test_duplicate_through_includes_locates_the_leaf(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/"deck").write_bytes(b"ERC RESULTS DATABASE first\nINCLUDE branch\n")
            (base/"branch").write_bytes(b"INCLUDE leaf\n")
            row = DB + ' "second" ASCII'
            content = "#DECRYPT\r\n" + row + "\r\n#ENDCRYPT\r\n"
            (base/"leaf").write_bytes(content.encode())
            d, = validate_svrf_file(base/"deck", strict=True, run_directory=tmp).diagnostics
            want = (DUP, "leaf", ["deck", "branch"], 2, content.index(row), content.index(row) + len(row))
            self.assertEqual((d.code, Path(d.filename).name, [Path(p).name for p in d.include_stack],
                              d.line, d.start_offset, d.end_offset), want)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                res = subprocess.run([Path(exe).resolve(), "--strict", "--validate", "--diagnostics", "--origins", "deck"],
                                     cwd=tmp, capture_output=True, timeout=20)
                self.assertEqual(res.returncode, 1)
                issue, = json.loads(res.stdout)
                self.assertEqual(tuple(issue[k] for k in ("code", "filename", "include_stack", "line", "start_offset", "end_offset")), want)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceErcOutputs(CrossParserChecks):
    def test_original_worked_output_and_execution_examples(self):
        counts = dict.fromkeys(ERC_OUTPUT_EXAMPLES, 0)
        pattern = re.compile(r"^[ \t]*(" + "|".join(map(re.escape, counts)) + r")\b([^\r\n]*)", re.M | re.I)
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            for index, src in enumerate(blocks, 1):
                if index not in ERC_OUTPUT_EXAMPLES.get(title, ()):
                    continue
                counts[title] += 1
                self.check(src)
                _, roots = self.trees(src)
                printed = list(pattern.finditer(src))
                self.assertTrue(printed)
                for root in roots:
                    directives = [n for n in root["statements"] if n["type"] == "Directive" and " ".join(n["keywords"]) in counts]
                    for n, match in zip(directives, printed, strict=True):
                        head = match[1].upper()
                        self.assertEqual(" ".join(n["keywords"]), head)
                        tokens = list(re.finditer(r'"[^"]*"|CELL\s+SPACE|\S+', match[2].partition("//")[0], re.I))
                        for j, (arg, tok) in enumerate(zip(n["arguments"], tokens, strict=True)):
                            word = tok[0]
                            if head == RUN:
                                self.assertEqual(arg, word.upper())
                                continue
                            start = match.start(2) + tok.start()
                            expected = ("StringLiteral", word.strip('"')) if not j and head in (DB, *REPORTS) else (
                                ("NumberLiteral", Decimal(word)) if "MAXIMUM" in head and word.upper() != "ALL"
                                else ("GeometryOption", " ".join(word.upper().split())))
                            self.assertEqual((arg["type"], arg.get("kind", arg.get("value"))), expected)
                            self.assertEqual(offsets(arg), (start, start+len(word)))
        self.assertEqual(counts, {k: len(v) for k, v in ERC_OUTPUT_EXAMPLES.items()})
