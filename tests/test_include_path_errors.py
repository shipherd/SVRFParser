"""Include resolution diagnostics at the original directive."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from svrf_parser import validate_svrf_file
from svrf_parser.include_resolver import expand_includes


class IncludePathErrorTests(unittest.TestCase):
    def test_hard_link_to_active_source_is_a_cycle(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            root.write_bytes(b"LAYER M 1\nINCLUDE alias\n")
            try:
                os.link(root, base / "alias")
            except OSError:
                self.skipTest("Temporary directory does not support hard links")
            diag, = validate_svrf_file(root, run_directory=base).diagnostics
            self.assertEqual((diag.code, diag.include_stack), ("validation.include.cycle", ()))
            self.assertEqual((diag.line, diag.col), (2, 1))
            child = base / "child"
            child.write_bytes(b"INCLUDE root\n")
            diag, = validate_svrf_file(child, run_directory=base).diagnostics
            self.assertEqual((diag.code, len(diag.include_stack)), ("validation.include.cycle", 1))
            self.assertEqual(Path(diag.filename).name, "root")

    def test_repeated_source_is_not_a_cycle_after_return(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "part").write_bytes(b"COPY 1")
            src = "R {\nINCLUDE part\nINCLUDE part\n}"
            expansion = expand_includes(src, "<input>", run_directory=base)
            self.assertEqual(expansion.diagnostics, [])
            self.assertEqual(expansion.source_map.text, "R {\nCOPY 1\nCOPY 1\n}")

    def test_cycle_range_includes_the_physical_line_ending(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            prefix = "LAYER M 1\r\n  "
            for ending in ("\n", "\r\n", "\r", ""):
                with self.subTest(ending=ending):
                    directive = "INCLUDE root" + ending
                    src = prefix + directive
                    root.write_bytes(src.encode())
                    diag, = validate_svrf_file(root, run_directory=tmp).errors
                    self.assertEqual(diag.code, "validation.include.cycle")
                    self.assertEqual((diag.start_offset, diag.end_offset), (len(prefix), len(src)))
                    self.assertEqual((diag.line, diag.col), (2, 3))
                    self.assertEqual((diag.end_line, diag.end_col),
                                     (3, 1) if ending else (2, 3 + len(directive)))

    def test_nul_in_literal_or_expanded_path_is_invalid_before_lookup(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            os.environ.pop("SVRF_REVIEW_PATH", None)
            for prefix, directive in (
                ("", 'INCLUDE "part\x00name"'),
                ("", 'INCLUDE "${BAD\x00NAME}"'),
                ('#PRAGMA ENV SVRF_REVIEW_PATH "part\x00name"\n', '#INCLUDE "$SVRF_REVIEW_PATH"'),
            ):
                with self.subTest(directive=directive), patch.object(Path, "is_file", return_value=False) as probe:
                    src = prefix + directive + "\r\n"
                    result = expand_includes(src, "<input>", run_directory=tmp)
                    diag, = result.diagnostics
                    self.assertEqual(diag.code, "validation.include.invalid_path")
                    self.assertEqual((diag.start_offset, diag.end_offset), (len(prefix), len(src)))
                    line = prefix.count("\n") + 1
                    self.assertEqual((diag.line, diag.col, diag.end_line, diag.end_col), (line, 1, line + 1, 1))
                    probe.assert_not_called()
