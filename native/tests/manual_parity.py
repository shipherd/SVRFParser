"""Compare whole reference examples without redistributing their source text."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from reference import format_batch


def native_rows(exe, manifest, *flags, allow_errors=False):
    result = subprocess.run([exe, "--strict", *flags, "--files-from", "-"],
                            input=manifest, capture_output=True, timeout=180)
    if result.returncode and not (allow_errors and result.returncode == 1):
        raise RuntimeError(f"Native {flags[0]} failed with status {result.returncode}")
    return map(json.loads, result.stdout.splitlines())


def compare(root, exe):
    from svrf_parser import parse, validate_svrf
    from svrf_parser.command_dictionary import TOPICS
    from tests.reference_tree import descendants, offsets
    from tests.reference_worked import WorkedInventory, evidence_counts, reference_pages

    pages = dict(reference_pages(root))
    by_topic = {}
    totals = evidence_counts(pages.items(), WorkedInventory(TOPICS), by_topic=by_topic)
    cases = [(title, i) for title, info in by_topic.items()
             for i in sorted(set().union(*info["selected_indices"].values()))]
    if not cases or len(cases) != totals["selected_blocks"]:
        raise RuntimeError("Missing or inconsistent reference inventory")

    def spans(tree):
        return [(n["type"], offsets(n)) for n in descendants(tree)]

    clean = diagnostics = 0
    with tempfile.TemporaryDirectory() as tmp:
        separator = Path(tmp) / "boundary"
        separator.write_bytes(b"VARIABLE SVRF_FORMAT_BOUNDARY 0\n")
        marker = subprocess.run([exe, "--format", separator], check=True, capture_output=True, timeout=30).stdout
        for start in range(0, len(cases), 100):
            batch = cases[start:start+100]
            paths = [Path(tmp) / str(i) for i in range(len(batch))]
            for path, (title, i) in zip(paths, batch, strict=True):
                path.write_bytes(pages[title][i-1].encode())
            manifest = ("\n".join(map(str, paths)) + "\n").encode()
            trees = native_rows(exe, manifest, "--ast")
            located = native_rows(exe, manifest, "--ast", "--spans")
            issues = native_rows(exe, manifest, "--validate", "--diagnostics", "--no-includes",
                                 "--no-classify-external", allow_errors=True)
            formatted = format_batch(exe, paths, separator, marker)
            for (title, i), ast, sites, native, output in zip(batch, trees, located, issues, formatted, strict=True):
                source = pages[title][i-1]
                tree = parse(source, strict=True)
                ds = validate_svrf(source, strict=True, follow_includes=False).diagnostics
                expected = Counter((d.code, d.severity, d.start_offset, d.end_offset) for d in ds)
                actual = Counter((d["code"], d["severity"], d["start_offset"], d["end_offset"]) for d in native)
                checks = {
                    "AST": ast == json.loads(json.dumps(tree.to_dict(False))),
                    "node offsets": spans(sites) == spans(tree.to_dict()),
                    "diagnostics": actual == expected,
                    "format": tree.structurally_equal(parse(output.decode(), strict=True)),
                }
                for field, ok in checks.items():
                    if not ok:
                        raise AssertionError(f"{title} example {i}: {field} mismatch")
                clean += not ds
                diagnostics += len(ds)
    print(f"Matched {len(cases)} examples: {clean} clean, {diagnostics} diagnostic locations")


if __name__ == "__main__":
    manual = os.getenv("SVRF_MANUAL_ROOT")
    if not manual:
        sys.exit(77)
    sys.path.insert(0, sys.argv[1])
    compare(Path(manual), sys.argv[2])
