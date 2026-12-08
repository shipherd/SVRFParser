"""DFM summary options, report count scopes, and ambiguous literal filenames."""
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
from tests.reference_worked import reference_pages

SUMMARY = "DFM SUMMARY REPORT"
LIMITS = ("LVS REPORT MAXIMUM", "PERC REPORT MAXIMUM", "PERC REPORT PLACEMENT LIST MAXIMUM")
BAD = "semantic.directive.invalid_value"
DUP = "semantic.results.duplicate"


def mixed_cases(strict):
    modes = (("", None), ("REPLACE HIER", None), ("HIER APPEND", "APPEND"),
             ("APPEND REPLACE", "REPLACE"), ("EXECUTED", "EXECUTED"))
    counts = (("ALL", True), ("1", True), ("(9 / 3)", True), ("0", False), ("0.5", False), ("(-2)", False))
    for head, guard, (flags, bad), (value, valid) in product(LIMITS, range(3), modes, counts):
        report = (SUMMARY + " Dir/Mixed.out " + flags).rstrip()
        first, second = head + " 8", head + " " + value
        branch = (first + "\n", "#IFDEF G\n" + first + "\n#ENDIF\n", "#IFDEF G\n" + first + "\n#ELSE\n")[guard]
        src = report + "\n" + branch + second + ("\n#ENDIF" if guard == 2 else "")
        want = []
        pos = src.rindex(second)
        if guard != 2:
            want.append((DUP, "error" if strict or not guard else "warning", pos, pos + len(second)))
        if bad:
            start = report.rindex(bad)
            want.append((BAD, "error", start, start + len(bad)))
        if not valid:
            start = pos + len(head) + 1
            want.append((BAD, "error", start, start + len(value)))
        yield src, sorted(want)


class ReportControls(CrossParserChecks):
    def test_summary_preserves_filename_and_option_order(self):
        for path in ("Dir/Mixed.42", '"Mixed File"', "${ROOT}/Mixed.out", r'"Dir\\Kept.8"', "3a.12"):
            src = SUMMARY + " " + path + "\n APPEND HIER\nOut = COPY Metal"
            _, trees = self.trees(src)
            for tree in trees:
                report, assignment = tree["statements"]
                self.assertEqual(assignment["type"], "LayerAssignment")
                self.assertEqual(report["keywords"], SUMMARY.split())
                f, mode, hier = report["arguments"]
                self.assertEqual((f["type"], f["value"], src[slice(*offsets(f))]), ("StringLiteral", path.strip('"').replace("\\\\", "\\"), path))
                self.assertEqual([(x["kind"], src[slice(*offsets(x))]) for x in (mode, hier)], [("APPEND", "APPEND"), ("HIER", "HIER")])
        self.check(SUMMARY + ' ""', BAD, '""')
        self.check(SUMMARY, "semantic.directive.missing_argument", SUMMARY)
        self.check(SUMMARY + " One\n" + SUMMARY + " Two")
        self.check("DRC SUMMARY REPORT One EXECUTED\n" + SUMMARY + " Two HIER")

    def test_longer_heads_do_not_claim_filenames(self):
        for family, token in (("LVS", "MAXIMUM"), ("PERC", "MAXIMUM"), ("PERC", "PLACEMENT"), ("LVS", "OPTION")):
            for path in (token + "/Kept", token + "-Kept", '"' + token + '"'):
                src = family + " REPORT " + path
                _, trees = self.trees(src)
                for tree in trees:
                    report, = tree["statements"]
                    self.assertEqual(report["keywords"], [family, "REPORT"])
                    self.assertEqual(report["arguments"], [path.strip('"')])
                self.check(src)

    def test_limits_are_separate_single_declarations(self):
        for head in LIMITS:
            self.check(head + " ESTIMATE 4", "semantic.directive.argument_shape", head + " ESTIMATE 4")
            self.check(head + " Missing", "semantic.reference.scalar_undefined", "Missing")
            self.check("VARIABLE Count ENVIRONMENT\n" + head + " Count")
            self.check(head, "semantic.directive.missing_argument", head)
            self.check("DMACRO Unused {\n" + head + " 2\n}\n" + head + " 4")
            src = head + " ALL\n#DECRYPT\n" + head + " 5\n#ENDCRYPT"
            self.check(src, DUP, head + " 5")
        self.check("\n".join((LIMITS[1] + " 25", "DRC MAXIMUM RESULTS ALL", LIMITS[0] + " 3",
                              LIMITS[2] + " 7", "DRC CHECK MAP A Out MAXIMUM RESULTS 20")))
        self.check("\n".join((LIMITS[2] + " ALL", LIMITS[0] + " 9", LIMITS[1] + " 2")))

    def test_integral_boundaries_and_variable_values(self):
        cases = []
        for head, numerator in product(LIMITS, range(-7, 17)):
            ratio = Fraction(numerator, 3)
            expression = f"({numerator} / 3)"
            for decl, arg, val in (("", expression, ratio), ("", "ABS" + expression, abs(ratio)),
                                   ("VARIABLE Count " + expression + "\n", "Count", ratio)):
                prefix = decl + head + " "
                want = [] if val >= 1 and val.denominator == 1 else [(BAD, "error", len(prefix), len(prefix) + len(arg))]
                cases.append((prefix + arg, want))
        check_matrix(self, cases)

    def test_mixed_reports_and_limits_in_both_modes(self):
        for strict in (False, True):
            cases = list(mixed_cases(strict))
            self.assertEqual(len(cases), 270)
            check_matrix(self, cases, strict=strict)


class ExpandedConfigurationOrder(unittest.TestCase):
    def check_files(self, sources, findings, strict=False):
        # Expected ranges come from the original physical files, not the expanded deck.
        sources = {name: src.replace("\n", "\r\n") for name, src in sources.items()}
        want = []
        for code, severity, name, parents, field in findings:
            src = sources[name]
            start = src.rindex(field)
            line = 1 + src[:start].count("\n")
            col = start - src.rfind("\n", 0, start)
            want.append((code, severity, name, parents, start, start + len(field), line, col, line, col + len(field)))

        def project(d):
            return (d["code"], d["severity"], Path(d["filename"]).name,
                    tuple(Path(p).name for p in d["include_stack"]), d["start_offset"], d["end_offset"],
                    d["line"], d["col"], d["end_line"], d["end_col"])

        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, src in sources.items():
                (base / name).write_bytes(src.encode())
            result = validate_svrf_file(base / "deck", strict=strict, run_directory=base)
            actual = [project(d.to_dict()) for d in result.diagnostics]
            self.assertCountEqual(actual, want)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                run = subprocess.run([exe, *(["--strict"] if strict else []), "--validate", "--diagnostics",
                                      "--origins", "deck"], cwd=base, capture_output=True, timeout=25)
                self.assertEqual(run.returncode, int(any(d[1] == "error" for d in want)))
                self.assertEqual([project(d) for d in json.loads(run.stdout)], actual)

    def test_protected_report_under_nested_includes_and_guards(self):
        parents = ("deck", "branch")
        for i, head in enumerate(LIMITS):
            first, later = head + " 3", head + " ALL"
            leaf = "#DECRYPT\n" + later + "\n" + SUMMARY + " Logs/Kept HIER APPEND\n#ENDCRYPT\n"
            for guard, strict in product(range(3), (False, True)):
                prefix = first + "\n" if not guard else "#IFDEF Flag\n" + first + "\n#ENDIF\n"
                deck = prefix + LIMITS[(i+1) % len(LIMITS)] + " 2\n"
                deck += "INCLUDE branch\n" if guard != 2 else "#IFNDEF Flag\nINCLUDE branch\n#ENDIF\n"
                want = [(BAD, "error", "leaf", parents, "APPEND")]
                if guard != 2:
                    want.append((DUP, "error" if strict or not guard else "warning", "leaf", parents, later))
                with self.subTest(head=head, guard=guard, strict=strict):
                    self.check_files({"deck": deck, "branch": "INCLUDE leaf\n", "leaf": leaf}, want, strict)

    def test_repeated_physical_file_has_distinct_expansion_order(self):
        stmt = LIMITS[0] + " 4"
        self.check_files({"deck": "#IFDEF Flag\nINCLUDE left\n#ENDIF\nINCLUDE right\n",
                          "left": "INCLUDE leaf\n", "right": "INCLUDE leaf\n", "leaf": stmt + "\n"},
                         [(DUP, "warning", "leaf", ("deck", "right"), stmt)])

    def test_original_members_and_warning_counts_in_protected_include(self):
        self.check_files({"deck": 'LAYER "Source" 4\nINCLUDE branch\nLAYOUT CELL LIST valid "*"\n',
                          "branch": "INCLUDE leaf\n",
                          "leaf": '#DECRYPT\nLAYER Set "Source" -3 Missing\n'
                                  "LVS REPORT WARNINGS CELL LIST Valid OPENS 2 0\n#ENDCRYPT\n"},
                         [(code, "error", "leaf", ("deck", "branch"), field) for code, field in
                          (("semantic.layer.number", "-3"), ("semantic.layer.member", "Missing"), (BAD, "0"))],
                         strict=True)

    def test_preservation_reports_later_declaration_or_setting(self):
        path = 'LAYOUT PATH LAYER "M*"'
        multi = 'LAYOUT MULTIGON LAYER "M*"'
        severity = "LAYOUT INPUT EXCEPTION SEVERITY PATH_NONORIENTABLE 4"
        settings = "semantic.preservation.setting_conflict"
        for first, later, code, field in ((path, multi, "semantic.preservation.conflict", '"M*"'),
                                           (path, severity, settings, severity), (severity, path, settings, path),
                                           (path, "SNAP OFFGRID YES", settings, "SNAP OFFGRID YES"),
                                           (path, severity[:-1] + "2", None, None)):
            with self.subTest(first=first, later=later):
                self.check_files({"deck": "#IFDEF Flag\n" + first + "\n#ENDIF\nINCLUDE leaf\n", "leaf": later},
                                 [(code, "warning", "leaf", ("deck",), field)] if code else [])

    def test_map_names_resolve_only_preceding_variables(self):
        declaration = "VARIABLE TagValue 2"
        for field, code in (("PREFIX TagValue", "label_value"), ("APPEND TagValue", "label_value"),
                            ("AREF TagValue 2 3", "array_name"), ("AUTOREF TagValue", "array_name")):
            statement = "DRC CHECK MAP R Out " + field + "\n"
            with self.subTest(field=field):
                self.check_files({"deck": "// Padding before declaration\n" + declaration + "\nINCLUDE leaf\n",
                                  "leaf": statement}, [("semantic.check_map." + code, "error", "leaf", ("deck",), "TagValue")])
                self.check_files({"deck": "// Padding before map use\n" + statement + "INCLUDE leaf\n",
                                  "leaf": declaration}, [])


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceReportControls(CrossParserChecks):
    def test_complete_worked_examples_and_original_fields(self):
        titles = {SUMMARY, *LIMITS}
        visited = set()
        line = re.compile(r"^[ \t]*(" + "|".join(sorted(titles, key=len, reverse=True)) + r")\b([^\n\r]*)", re.M | re.I)
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in titles:
                continue
            src, = blocks
            self.check(src)
            _, roots = self.trees(src)
            rows = list(line.finditer(src))
            self.assertIn(title, {row[1].upper() for row in rows})
            for root in roots:
                nodes = [n for n in root["statements"] if n["type"] == "Directive" and " ".join(n["keywords"]) in titles]
                for n, m in zip(nodes, rows, strict=True):
                    head = m[1].upper()
                    self.assertEqual(n["keywords"], head.split())
                    tokens = re.finditer(r'"[^"]*"|\S+', m[2].partition("//")[0])
                    for j, (f, t) in enumerate(zip(n["arguments"], tokens, strict=True)):
                        raw = t[0]
                        expected = (("StringLiteral", raw.strip('"')) if head == SUMMARY and j == 0 else
                                    ("NumberLiteral", int(raw)) if head in LIMITS and raw.isdigit() else ("GeometryOption", raw.upper()))
                        self.assertEqual((f["type"], f.get("value", f.get("kind"))), expected)
                        self.assertEqual(offsets(f), (m.start(2) + t.start(), m.start(2) + t.end()))
            visited.add(title)
        self.assertEqual(visited, titles)
