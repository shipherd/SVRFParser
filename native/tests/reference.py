"""Compare native ASTs to public fixtures and inputs exercised by the reference tests."""
import argparse
import io
import json
import subprocess
import sys
import tempfile
import unittest
from operator import attrgetter, itemgetter
from pathlib import Path
from unittest.mock import patch

RANGE_FAMILIES = tuple("semantic."+name+"." for name in (
    "connect", "attach", "boolean", "density", "dv", "dimensional", "size", "directional_size", "extents", "width", "neighbor", "polygon_selection", "path_length",
    "edge_length", "drc_tolerance", "text_filter", "drc.with_text", "dfm_copy", "via", "pathchk", "array_region", "database",
    "pex", "align", "angle", "cog", "grow", "measure", "convex", "select", "histogram", "ratio",
    "rectangle", "trace_property", "critical_area", "offgrid", "directional_grid", "analyze", "copy",
    "dfm_pitch", "push", "group", "wrap", "dfm_read", "dfm_text", "property", "transition", "layer",
))


def public_inputs(ref, extended):
    from svrf_parser import Parser
    inputs = {}
    for path in sorted((ref / "tests" / "fixtures").rglob("*")):
        if path.is_file() and path.suffix != ".json":
            inputs[path.read_bytes().decode()] = path.stem
    if not extended:
        return inputs
    loader = unittest.TestLoader()
    suites = [loader.discover(str(ref / "tests" / tier), top_level_dir=str(ref))
              for tier in ("tier1", "tier3")]
    groups = ("parser", "updated_deck_syntax", "manual_gaps", "manual_accuracy", "documented_forms", "expression_contexts",
              "normalizer", "modifier_contracts", "clause_cst", "conditional_symbols", "text_selection", "dfm_copy", "via_redundancy", "path_and_array",
              "dfm_database", "dfm_analyze", "dfm_property", "text_merge", "transition", "dfm_pitch", "push", "wrap_read", "rule_groups", "fill_fields", "pex_control", "offgrid", "directional_grid", "validation", "semantic_passes", "operation_normalizer", "include_expansion",
              "ast_traversal_helpers", "svrf_constructs", "segmenter", "golden_snapshots",
              "operation_continuations", "directional_sizing", "extents", "width_selection", "neighbor", "polygon_selection", "path_length", "edge_length", "tvf_script", "command_dictionary", "filename_directives", "pattern_match", "rdb", "rdb_ascii", "rdb_def", "rdb_layout",
              "connectivity_syntax", "connectivity_model", "incremental_connectivity", "label_order", "extraction_sets",
              "layer_derivations", "priority_aliases", "cell_selection", "boolean_geometry", "copy_identity", "drawn_checks", "density", "dfm_voltage", "dfm_select", "pex_thickness", "geometry_measure", "measurement_table", "measurement_choices", "protected_payload", "shift", "edge_outputs", "sizing", "dfm_histogram", "net_ratio", "rectangles", "trace_property", "critical_area")
    suites.append(loader.loadTestsFromNames(["tests.test_" + g for g in groups]))
    current = None
    original = Parser.parse

    class Record(unittest.TextTestResult):
        def startTest(self, test):
            nonlocal current
            current = test.id().split(".")[-1]
            super().startTest(test)

    def capture(self):
        inputs.setdefault(self.source_text, current)
        return original(self)

    with patch.object(Parser, "parse", capture):
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=Record).run(
            unittest.TestSuite(suites))
    if not result.wasSuccessful():
        raise RuntimeError(f"Reference tests failed: {result.errors[:1]} {result.failures[:1]}")
    return inputs


def format_batch(exe, paths, separator, marker):
    """Frame independent CLI outputs without changing any input or its line endings."""
    manifest = ("\n" + str(separator) + "\n").join(map(str, paths)) + "\n"
    run = subprocess.run([exe, "--format", "--files-from", "-"], input=manifest.encode(),
                         capture_output=True, check=True, timeout=120)
    # A single line ending in LF cannot overlap itself across a file boundary.
    if marker.endswith(b"\n") and b"\n" not in marker[:-1]:
        parts = run.stdout.split(marker)
        if len(parts) == len(paths):
            return parts
    # An input (including raw TVF) can legitimately contain the separator itself.
    return [subprocess.run([exe, "--format", path], capture_output=True, check=True,
                           timeout=120).stdout for path in paths]


def roundtrip_mismatches(exe, clean_inputs, original, directory):
    """Format and reparse with the real CLI, retaining at most one batch of files."""
    if not clean_inputs:
        return
    separator = directory / "format-boundary"
    separator.write_bytes(b"VARIABLE SVRF_FORMAT_BOUNDARY 0\n")
    marker = subprocess.run([exe, "--format", separator], capture_output=True, check=True,
                            timeout=120).stdout
    for start in range(0, len(clean_inputs), 128):
        batch = clean_inputs[start:start+128]
        contents = format_batch(exe, [path for _, path in batch], separator, marker)
        formatted = [directory / f"{i}.formatted" for i in range(len(batch))]
        for path, data in zip(formatted, contents, strict=True):
            path.write_bytes(data)
        paths = "\n".join(map(str, formatted)) + "\n"
        result = subprocess.run([exe, "--ast", "--files-from", "-"], input=paths.encode(),
                                capture_output=True, timeout=120)
        rows = result.stdout.splitlines()
        if result.returncode or len(rows) != len(batch):
            raise RuntimeError(f"Native format/reparse batch: status={result.returncode}, {len(rows)}/{len(batch)} trees")
        for (index, _), row in zip(batch, rows, strict=True):
            if json.loads(row) != json.loads(original[index]):
                yield index


def compare(ref, exe, extended, details, validation=False, roundtrip=False):
    # The public stress fixture deliberately builds 1,400 nested ternaries.
    sys.setrecursionlimit(max(20000, sys.getrecursionlimit()))
    sys.path.insert(0, str(ref))
    from svrf_parser import parse, parse_with_diagnostics, validate_svrf
    from svrf_parser.exceptions import LexerError, ParseError
    inputs = public_inputs(ref, extended)
    expected = []
    failures = rt_bad = rt_count = val_bad = profile_bad = lex_bad = lex_count = strict_bad = 0
    range_bad = range_count = 0
    coordinates = ("code", "severity", "line", "col", "end_line", "end_col", "start_offset", "end_offset")
    native_range, py_range = itemgetter(*coordinates), attrgetter(*coordinates)
    file_checks = {"validation.empty_input", "validation.no_statements", "validation.no_svrf_constructs", "validation.low_svrf_ratio"}
    inputs.update({s: "fatal lexical input" for s in ("|", "LAYER M 1\r\n|", "R {\n  COPY M\n}\n\x01")})
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for src, label in inputs.items():
            try:
                ast, warnings = parse_with_diagnostics(src)
            except LexerError as err:
                lex_count += 1
                # File input retains original CRLF on all hosts.
                bad = Path(tmp) / "invalid"
                bad.write_bytes(src.encode("utf-8"))
                proc = subprocess.run([exe, "--diagnostics", bad], capture_output=True)
                ds = json.loads(proc.stdout)
                if (not proc.returncode or not ds or (ds[0]["line"], ds[0]["col"]) != (err.line, err.col)):
                    lex_bad += 1
                continue
            expected.append((label, json.loads(json.dumps(ast.to_dict(False))), src, not warnings))
            path = Path(tmp) / str(len(paths))
            path.write_bytes(src.encode("utf-8"))
            paths.append(str(path))
        run = subprocess.run([exe, "--ast", "--files-from", "-"],
                             input=("\n".join(paths) + "\n").encode(),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        output = run.stdout.splitlines()
        if run.returncode or len(output) != len(expected):
            raise RuntimeError(f"Native process status={run.returncode}, "
                               f"returned {len(output)} of {len(expected)} trees; {run.stderr[:150]!r}")
        strict_run = subprocess.run([exe, "--strict", "--summary", "--files-from", "-"],
                                    input=("\n".join(paths) + "\n").encode(), capture_output=True, timeout=120)
        strict_rows = [json.loads(row) for row in strict_run.stdout.splitlines()]
        if len(strict_rows) != len(paths):
            raise RuntimeError("Incomplete strict results")
        if validation:
            val_run = subprocess.run([exe, "--validate", "--no-includes", "--no-classify-external", "--diagnostics", "--files-from", "-"],
                                     input=("\n".join(paths) + "\n").encode(), capture_output=True, timeout=120)
            native_diag = [json.loads(row) for row in val_run.stdout.splitlines()]
            if len(native_diag) != len(paths):
                raise RuntimeError("Incomplete validation results")
            prof = subprocess.run([exe, "--profile", "--no-includes", "--no-classify-external", "--files-from", "-"],
                                  input=("\n".join(paths) + "\n").encode(), capture_output=True, timeout=120)
            profiles = [json.loads(row) for row in prof.stdout.splitlines()]
            if len(profiles) != len(paths):
                raise RuntimeError("Incomplete dialect profiles")
        clean_inputs = []
        for index, (row, (label, reference, src, clean)) in enumerate(zip(output, expected)):
            native = json.loads(row)
            try:
                parse(src, strict=True)
                strict_ok = True
            except (LexerError, ParseError):
                strict_ok = False
            if strict_ok != (strict_rows[index]["status"] == 0):
                if strict_bad < details:
                    print("Strict disposition:", label, repr(src[:100]), strict_ok, strict_rows[index]["status"])
                strict_bad += 1
            if native != reference:
                if failures < details:
                    print(label, repr(src[:180]))
                    print("  reference:", str(reference["statements"])[:450])
                    print("  native:   ", str(native["statements"])[:450])
                failures += 1
            if validation:
                ref_result = validate_svrf(src, follow_includes=False)
                if profiles[index] != json.loads(json.dumps(ref_result.profile.to_dict())):
                    if profile_bad < details:
                        print("Dialect profile:", label)
                    profile_bad += 1
                actual = sorted((d["severity"], d["code"]) for d in native_diag[index])
                wanted = sorted((d.severity, d.code) for d in ref_result.diagnostics)
                if actual != wanted:
                    if val_bad < details:
                        print("Validation:", label, repr(src[:80]), wanted[:5], actual[:5])
                    val_bad += 1
                actual_ranges = sorted(native_range(d) for d in native_diag[index]
                                       if d["code"] in file_checks or d["code"].startswith(RANGE_FAMILIES))
                wanted_ranges = sorted(py_range(d) for d in ref_result.diagnostics
                                       if d.code in file_checks or d.code.startswith(RANGE_FAMILIES))
                range_count += len(wanted_ranges)
                if actual_ranges != wanted_ranges:
                    if range_bad < details:
                        print("Document/connectivity diagnostic ranges:", label, actual_ranges[:2], wanted_ranges[:2])
                    range_bad += 1
            if roundtrip and clean:
                rt_count += 1
                clean_inputs.append((index, paths[index]))
        for index in roundtrip_mismatches(exe, clean_inputs, output, Path(tmp)):
            if rt_bad < details:
                print("Round trip:", expected[index][0], repr(expected[index][2][:100]))
            rt_bad += 1
    print(f"ASTs matched exactly: {len(expected)-failures}/{len(expected)}")
    print(f"Fatal lexical status and location: {lex_count-lex_bad}/{lex_count}")
    print(f"Strict parse disposition: {len(expected)-strict_bad}/{len(expected)}")
    if roundtrip:
        print(f"Native format/reparse: {rt_count-rt_bad}/{rt_count} clean inputs")
    if validation:
        print(f"Validation code/severity multisets matched: {len(expected)-val_bad}/{len(expected)} (no includes)")
        print(f"Document, connectivity and Boolean diagnostic ranges: {range_count} checked, {range_bad} differing inputs")
        print(f"Dialect profiles matched: {len(expected)-profile_bad}/{len(expected)}")
    return bool(failures or rt_bad or val_bad or range_bad or profile_bad or lex_bad or strict_bad)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("executable", type=Path)
    cli.add_argument("--extended", action="store_true")
    cli.add_argument("--details", type=int, default=0)
    cli.add_argument("--validation", action="store_true")
    cli.add_argument("--roundtrip", action="store_true")
    args = cli.parse_args()
    sys.exit(compare(args.reference.resolve(), args.executable.resolve(), args.extended, args.details,
                     args.validation, args.roundtrip))
