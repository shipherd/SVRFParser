"""Static TVF extraction stops at the first uncertain command."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from svrf_parser import parse, parse_with_diagnostics, validate_svrf, validate_svrf_file
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


class TvfRegions(CrossParserChecks):
    def test_literal_prefix_is_not_part_of_the_dynamic_error(self):
        for nl in ("\n", "\r\n"):
            prefix = "#!tvf" + nl + "tvf::VERBATIM {LAYER A 1};   "
            for command, reason in (
                ("set x 0", "require Tcl evaluation"),
                ("::tvf::VERBATIM $rules", "literal braced argument"),
                ('tvf::VERBATIM "COPY A"', "literal braced argument"),
                ("tvf::VERBATIM {COPY B} extra", "continuation or trailing tokens"),
                ("tvf::VERBATIM {COPY\\" + nl + " B}", "continuation or trailing tokens"),
                ("# continued\\", "comment ends with a backslash"),
                ("tvf::VERBATIM {COPY B", "Unterminated"),
            ):
                with self.subTest(nl=nl, command=command):
                    tail = command + nl + "tvf::VERBATIM {LAYER Hidden 2}"
                    source = prefix + tail
                    tree, diagnostics = parse_with_diagnostics(source)
                    script, = tree.statements
                    self.assertEqual((script.parse_status, [v.name for v in script.body]), ("partial", ["A"]))
                    warning, = diagnostics
                    self.assertIn(reason, warning.message)
                    with self.assertRaises(ParseError) as raised:
                        parse(source, strict=True)
                    self.assertEqual(raised.exception.token.offset, len(prefix))
                    code = "parser.tvf.unterminated_verbatim" if reason == "Unterminated" else "parser.tvf.opaque_tcl"
                    self.check_diagnostics(source, [
                        (code, "warning", len(prefix), len(prefix) + 1),
                        ("semantic.tvf.incomplete", "error", len(prefix), len(source)),
                    ], strict=False)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native, = json.loads(self.native(source, "--diagnostics"))
                        self.assertEqual(native["message"], warning.message)
                        wrapper, = json.loads(self.native(source, "--ast"))["statements"]
                        self.assertEqual(wrapper, script.to_dict(False))

    def test_opaque_script_excludes_header_and_comments(self):
        prefix = "#!tvf\n# comment\n  "
        source = prefix + "if {1} {tvf::VERBATIM {LAYER Hidden 1}}"
        result = validate_svrf(source, follow_includes=False)
        script, = result.program.statements
        self.assertEqual((script.parse_status, script.body), ("opaque", []))
        problem, = [d for d in result.diagnostics if d.code == "semantic.tvf.incomplete"]
        self.assertEqual((problem.line, problem.col, problem.snippet), (3, 3, source[len(prefix):]))
        if os.getenv("SVRF_NATIVE_EXE"):
            rows = json.loads(self.native(source, "--validate", "--no-includes", "--diagnostics", rc=1))
            issue, = [d for d in rows if d["code"] == problem.code]
            self.assertEqual((issue["start_offset"], issue["end_offset"]), (len(prefix), len(source)))

    def test_physical_tail_after_expanding_include(self):
        prefix = "#!tvf\ntvf::VERBATIM {\nINCLUDE leaf\n}\n  "
        tail = "set x 0\ntvf::VERBATIM {INCLUDE missing}"
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            entry = base / "deck"
            entry.write_bytes((prefix + tail).encode())
            (base / "leaf").write_bytes(b"LAYER Visible 1\nX = COPY Visible\n")
            result = validate_svrf_file(entry, run_directory=base)
            expected = [("parser.tvf.opaque_tcl", "deck", len(prefix), len(prefix)+1),
                        ("semantic.tvf.incomplete", "deck", len(prefix), len(prefix+tail))]
            self.assertEqual(sorted((d.code, Path(d.filename).name, d.start_offset, d.end_offset)
                                    for d in result.diagnostics), expected)
            error, = result.errors
            self.assertEqual((error.line, error.col, error.snippet), (5, 3, tail))
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                proc = subprocess.run([exe, "--validate", "--origins", "--diagnostics", "--run-directory",
                                       str(base), str(entry)], capture_output=True, timeout=25)
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(sorted((d["code"], Path(d["filename"]).name, d["start_offset"], d["end_offset"])
                                        for d in json.loads(proc.stdout)), expected)
