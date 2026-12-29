"""Parse candidate SVRF files with the Python reference parser only (not native)."""

import os
import sys
import time
from pathlib import Path

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svrf_parser import parse_file_with_diagnostics
from sample_corpus import CorpusArgumentParser, escape_report_text, iter_sample_files
from report_privacy import ReportPrivacy
from svrf_parser.svrf_constructs import count_svrf_constructs

SAMPLES_DIR = None


def _parse_cli_args(argv):
    parser = CorpusArgumentParser(prog="test_samples.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("samples_dir_or_file", help="File or directory to scan recursively, regardless of extension.")
    parser.add_argument("single_file", nargs="?", help="Absolute file path or a path relative to the sample root.")
    parser.add_argument("--fail-on-warnings", action="store_true", help="Fail on parser warnings.")
    parser.add_argument("--show-private-details", action="store_true",
                        help="Include source paths, diagnostics, and exception text in output.")
    args = parser.parse_intermixed_args(argv)
    if not args.samples_dir_or_file or args.single_file == "":
        parser.error("Empty path.")
    return args.samples_dir_or_file, args.single_file, args.fail_on_warnings, args.show_private_details


def _resolve_target(root, single_file=None):
    return Path(root) if single_file is None else Path(root) / single_file


def find_sample_files(root):
    """Collect candidate SVRF files from a directory or direct file path."""
    root_path = Path(os.fsdecode(root))
    if not root_path.is_file() and not root_path.is_dir():
        print("No sample file or directory found at the requested location.")
        return []
    return [str(path) for path in iter_sample_files(root_path)]


def run_tests(samples_dir=None, *, fail_on_warnings=False, show_private_details=False):
    if samples_dir is None:
        samples_dir = SAMPLES_DIR
    if samples_dir is None:
        root, single_file, fail, private = _parse_cli_args(sys.argv[1:])
        samples_dir = _resolve_target(root, single_file)
        fail_on_warnings = fail_on_warnings or fail
        show_private_details = show_private_details or private
    privacy = ReportPrivacy(show_private_details=show_private_details)
    try:
        if isinstance(samples_dir, bytes):
            samples_dir = os.fsdecode(samples_dir)
        files = find_sample_files(samples_dir)
    except Exception as error:
        print(f"Cannot select candidate files: {escape_report_text(privacy.exception(error))}")
        return 1

    if not files:
        print("No candidate files found.")
        return 1

    total = len(files)
    passed = 0
    failed = 0
    results = []

    print(f"Found {total} candidate files. Python reference only.\n")
    print("-" * 80)

    for path in files:
        rel = escape_report_text(privacy.path(path, root=samples_dir))
        size_str = "size unknown"
        try:
            size = os.path.getsize(path)
            size_str = f"{size / 1024:.1f}KB" if size < 1024 * 1024 else \
                       f"{size / (1024 * 1024):.1f}MB"
            t0 = time.time()
            tree, warnings = parse_file_with_diagnostics(path)
            elapsed = time.time() - t0
            n_stmts = len(tree.statements) if tree else 0
            n_warnings = len(warnings)

            # Calculate SVRF node ratio
            svrf_count = count_svrf_constructs(tree.statements) if tree else 0
            ratio = svrf_count / n_stmts * 100 if n_stmts else 0

            warning_failure = fail_on_warnings and n_warnings
            status = "FAIL" if warning_failure else "PASS"
            print(f"  {status}  {rel} ({size_str}, {n_stmts} stmts, "
                  f"{n_warnings} warnings, {ratio:.0f}% SVRF, {elapsed:.2f}s)")
            if warning_failure:
                print(f"        Parser warnings: {n_warnings}")
                for warning in warnings[:3]:
                    print(f"        {escape_report_text(privacy.diagnostic(warning))}")
                failed += 1
                results.append(('FAIL', rel, f"{n_warnings} parser warnings"))
                continue
            passed += 1
            results.append(('PASS', rel, None))
        except Exception as e:
            err_msg = escape_report_text(privacy.exception(e))
            if len(err_msg) > 120:
                err_msg = err_msg[:120] + "..."
            print(f"  FAIL  {rel} ({size_str})")
            print(f"        Error: {err_msg}")
            failed += 1
            results.append(('FAIL', rel, err_msg))

    print("-" * 80)
    print(f"\nSummary: {passed}/{total} passed, {failed} failed\n")

    if failed:
        print("Failed files:")
        for status, rel, err in results:
            if status == 'FAIL':
                print(f"  {rel}: {err}")
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(run_tests())
