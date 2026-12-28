"""Check shared strict parser, formatter, diagnostic and location contracts."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets


def check_matrix(test, cases, *, strict=False):
    """Compare each implementation with independently enumerated outcomes."""
    for i, (src, want) in enumerate(cases):
        ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
        got = sorted((d.code, d.severity, d.start_offset, d.end_offset) for d in ds)
        test.assertEqual(got, want, f"Python configuration {i}: {src}")
    if not (exe := os.getenv("SVRF_NATIVE_EXE")):
        return
    with TemporaryDirectory() as tmp:
        paths = []
        for i, (src, _) in enumerate(cases):
            path = Path(tmp) / str(i)
            path.write_bytes(src.encode())
            paths.append(str(path))
        run = subprocess.run([exe, *(["--strict"] if strict else []), "--validate", "--diagnostics", "--no-includes", "--no-classify-external", "--files-from", "-"],
                             input=("\n".join(paths)+"\n").encode(), capture_output=True, timeout=120)
        test.assertEqual(run.returncode, int(any(sev == "error" for _, want in cases for _, sev, _, _ in want)))
        for i, ((src, want), raw) in enumerate(zip(cases, run.stdout.splitlines(), strict=True)):
            got = sorted((d["code"], d["severity"], d["start_offset"], d["end_offset"]) for d in json.loads(raw))
            test.assertEqual(got, want, f"C configuration {i}: {src}")


class CrossParserChecks(unittest.TestCase):
    def native(self, src, *flags, rc=0):
        proc=subprocess.run([os.environ["SVRF_NATIVE_EXE"],*flags,"-"],input=src.encode(),capture_output=True,timeout=25)
        self.assertEqual(proc.returncode,rc)
        return proc.stdout

    def trees(self, src):
        tree=parse(src,strict=True)
        roots=[tree.to_dict()]
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
        if os.getenv("SVRF_NATIVE_EXE"):
            roots.append(json.loads(self.native(src,"--strict","--ast","--spans")))
            self.assertEqual(json.loads(self.native(src,"--strict","--ast")),json.loads(json.dumps(tree.to_dict(False))))
            for root in roots[1:]:
                self.assertEqual([(n["type"],offsets(n)) for n in descendants(root)],
                                 [(n["type"],offsets(n)) for n in descendants(roots[0])])
            self.assertTrue(tree.structurally_equal(parse(self.native(src,"--strict","--format").decode(),strict=True)))
        return tree,roots

    def check(self, src, code=None, site="", strict=True, severity="error"):
        pos=src.rindex(site) if code else 0
        want=[(code,severity,pos,pos+len(site))] if code else []
        self.check_diagnostics(src, want, strict)

    def check_diagnostics(self, src, want, strict=True, *, ordered=False):
        compare = self.assertEqual if ordered else self.assertCountEqual
        ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
        compare([(d.code,d.severity,d.start_offset,d.end_offset) for d in ds], want)
        if os.getenv("SVRF_NATIVE_EXE"):
            flags = ["--strict"] if strict else []
            rc = int(any(severity == "error" for _, severity, _, _ in want))
            data = json.loads(self.native(src,*flags,"--validate","--no-includes","--diagnostics",rc=rc))
            compare([(d["code"],d["severity"],d["start_offset"],d["end_offset"]) for d in data], want)
