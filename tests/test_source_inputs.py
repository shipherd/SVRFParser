"""Source database paths, conditional configuration and diagnostic ownership."""
import json
import os
from itertools import product
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from svrf_parser import ast, parse, validate_svrf_file
from svrf_parser.modifiers import QuotedScalar
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


SOURCE = "semantic.source_input."
ALL = ("", {0, 1, 2, 3})
A, NOT_A = ("#IFDEF A", {1, 3}), ("#IFNDEF A", {0, 2})
B, NOT_B = ("#IFDEF B", {2, 3}), ("#IFNDEF B", {0, 1})
GUARDS = (ALL, A, NOT_A, B, NOT_B)


def scenario(records, strict):
    """Grade each source site only in the four configurations where it executes."""
    src, rows = "", []
    for (guard, worlds), head, fields in records:
        if guard:
            src += guard + "\n"
        start = len(src)
        src += "SOURCE " + head
        sites = []
        for field in fields:
            src += " "
            at = len(src)
            src += field
            sites.append((at, len(src)))
        rows.append((worlds, head, fields, sites, (start, len(src))))
        src += "\n" + ("#ENDIF\n" if guard else "")

    observations = {}
    def observe(code, site, invalid):
        observations.setdefault((SOURCE + code, *site), []).append(invalid)

    for world in range(4):
        active = [r for r in rows if world in r[0]]
        cnet = any(head == "SYSTEM" and fields == ("CNET",) for _, head, fields, _, _ in active)
        have_path = any(head == "PATH" for _, head, _, _, _ in active)
        nfiles = nsystems = 0
        for _, head, _, sites, span in active:
            if head == "SYSTEM":
                observe("missing_path", span, not have_path)
                observe("duplicate", span, nsystems > 0)
                nsystems += 1
            else:
                for site in sites:
                    observe("cnet_paths", site, cnet and nfiles > 0)
                    nfiles += 1
    expected = sorted((code, "error" if strict or all(bad) else "warning", a, b)
                      for (code, a, b), bad in observations.items() if any(bad))
    return src, expected


def matrix(strict):
    formats = (((ALL, "CNET"),), ((ALL, "SPICE"),), ((A, "CNET"),),
               ((A, "CNET"), (NOT_A, "SPICE")), ((A, "CNET"), (NOT_A, "CNET")))
    for modes, left, right, count, reverse in product(formats, GUARDS, GUARDS, (1, 2), (False, True)):
        systems = [(g, "SYSTEM", (fmt,)) for g, fmt in modes]
        paths = [(left, "PATH", ("$Root/One.Db",)), (right, "PATH", ('"Two Db"', "Three.Db")[:count])]
        yield scenario((paths + systems) if reverse else (systems + paths), strict)
    for left, right, fmt in product(GUARDS, GUARDS, ("SPICE", "CNET")):
        yield scenario([(left, "SYSTEM", ("SPICE",)), (ALL, "PATH", ("Design",)), (right, "SYSTEM", (fmt,))], strict)


class SourceInputs(CrossParserChecks):
    def test_literal_filenames_and_statement_boundaries(self):
        fields = ["Net.15a", "./p/Two", "${LibRoot}/Mixed.spi", "$Other/H.sp", '"File With Space.Z"',
                  "007", "-Slow.spi", "+Fast.net"]
        src = ("SOURCE\r\nPATH " + " ".join(fields[:3]) + "\r\n" + " ".join(fields[3:]) +
               "\r\nLAYER W 3\r\nR { COPY W }\r\nSOURCE SYSTEM SPICE")
        t, _ = self.trees(src)
        self.check(src)
        row, layer, rule, _ = t.statements
        self.assertEqual((layer.name, rule.name), ("W", "R"))
        self.assertEqual(row.keywords, ["SOURCE", "PATH"])
        expected = [s.strip('"') for s in fields]
        self.assertEqual(row.arguments, expected)
        for i, raw in enumerate(fields):
            site = row.argument_site(i)
            self.assertEqual((site.source_text, site.start_offset, site.end_offset),
                             (raw, src.index(raw), src.index(raw) + len(raw)))
        for fmt in [SvrfPrinter().emit(t)] + ([self.native(src, "--strict", "--format").decode()] if os.getenv("SVRF_NATIVE_EXE") else []):
            args = parse(fmt, strict=True).statements[0].arguments
            self.assertEqual(args, expected)
            self.assertEqual([isinstance(v, QuotedScalar) for v in args], [s.startswith('"') for s in fields])
        more = 'SOURCE PATH A.spi LAYER L 1\nSOURCE PATH\nINCLUDE "Part"'
        t, _ = self.trees(more)
        self.assertEqual(t.statements[0].arguments, ["A.spi"])
        self.assertIsInstance(t.statements[-1].arguments[0], ast.Include)

    def test_conditional_source_configurations(self):
        for strict in (False, True):
            check_matrix(self, list(matrix(strict)), strict=strict)

    def test_missing_empty_and_invalid_settings(self):
        self.check("LAYER Wire 3")
        self.check("SOURCE PRIMARY")
        self.check('SOURCE PATH "Alone.Spi"')
        self.check("SOURCE SYSTEM SPICE", SOURCE + "missing_path", "SOURCE SYSTEM SPICE")
        self.check("SOURCE SYSTEM CNET\nSOURCE PATH", "semantic.directive.missing_argument", "SOURCE PATH")
        self.check('SOURCE SYSTEM CNET\nSOURCE PATH "" Good', "semantic.directive.invalid_value", '""')
        for choice in ("Future", '"SPICE"'):
            line = "SOURCE SYSTEM " + choice
            self.check(line, "semantic.directive.invalid_value", line)
        src = 'SOURCE SYSTEM CNET\nSOURCE SYSTEM SPICE'
        self.check_diagnostics(src, [(SOURCE + "missing_path", "error", 0, src.index("\n")),
                                    (SOURCE + "duplicate", "error", src.index("\n") + 1, len(src))])

    def test_joint_guards_and_protected_configuration(self):
        formats = "#IFDEF Mode One\nSOURCE SYSTEM CNET\n#ELSE\nSOURCE SYSTEM SPICE\n#ENDIF\n"
        for key in ("Two", "One"):
            src = formats + f"#IFDEF Mode {key}\n#ENCRYPT\nSOURCE PATH First.Db\n#ENDCRYPT\n#ENDIF\nSOURCE PATH Final.Db"
            for strict in (False, True):
                if key == "Two":
                    self.check(src, strict=strict)
                else:
                    self.check(src, SOURCE + "cnet_paths", "Final.Db", strict, "error" if strict else "warning")
        # A macro declaration is not an executed source configuration.
        self.check('DMACRO Setup { SOURCE PATH "Local" }\nSOURCE SYSTEM SPICE',
                   SOURCE + "missing_path", "SOURCE SYSTEM SPICE")

    def test_included_paths_keep_their_origin(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            top, part = root / "Rules", root / "Fields"
            first = 'SOURCE SYSTEM CNET\r\nSOURCE PATH "First"\r\n'
            for mode in ("standalone", "textual", "embedded"):
                content = ('SOURCE PATH ' if mode == "standalone" else '') + '$Db/Mixed\r\n'
                part.write_bytes(content.encode())
                tail = {'standalone': 'INCLUDE "Fields"', 'textual': 'SOURCE PATH\r\n#INCLUDE "Fields"',
                        'embedded': 'SOURCE PATH\r\nINCLUDE "NotRead"'}[mode]
                top.write_bytes((first + tail + '\r\n').encode())
                result = validate_svrf_file(top, strict=True, run_directory=root)
                ds = [(d.code, Path(d.filename).name, d.start_offset, d.end_offset) for d in result.diagnostics]
                start = content.index("$Db")
                want = [] if mode == "embedded" else [(SOURCE + "cnet_paths", part.name, start, start + len("$Db/Mixed"))]
                self.assertEqual(ds, want)
                if exe := os.getenv("SVRF_NATIVE_EXE"):
                    q = subprocess.run([exe, "--strict", "--validate", "--origins", "--diagnostics",
                                        "--run-directory", str(root), str(top)], capture_output=True, timeout=30)
                    self.assertEqual(q.returncode, int(bool(want)))
                    self.assertEqual([(d["code"], Path(d["filename"]).name, d["start_offset"], d["end_offset"])
                                      for d in json.loads(q.stdout)], want)
