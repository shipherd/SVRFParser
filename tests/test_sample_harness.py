"""Tests for the real-sample parser harness CLI."""

from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_samples import _parse_cli_args, _resolve_target, find_sample_files, run_tests


class SampleHarnessTests(unittest.TestCase):
    def test_parse_cli_args_accepts_sample_root_only(self):
        self.assertEqual(("samples", None, False, False), _parse_cli_args(["samples"]))

    def test_parse_cli_args_accepts_strict_warning_gate(self):
        self.assertEqual(
            ("samples", None, True, False),
            _parse_cli_args(["samples", "--fail-on-warnings"]),
        )

    def test_parse_cli_args_preserves_single_file_argument(self):
        self.assertEqual(
            ("samples", "one.drc", True, False),
            _parse_cli_args(["samples", "one.drc", "--fail-on-warnings"]),
        )

    def test_parse_cli_args_rejects_invalid_arguments_without_echoing_paths(self):
        for args in (["--unknown"], ["--show"], ["one", "two"], [""]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as raised:
                    _parse_cli_args(["restricted-root", *args])
                self.assertEqual(2, raised.exception.code)
                self.assertNotIn("restricted-root", errors.getvalue())

    def test_option_like_filename_does_not_enable_private_output(self):
        self.assertEqual(
            ("samples", "--show-private-details", False, False),
            _parse_cli_args(["samples", "--", "--show-private-details"]),
        )

    def test_root_relative_and_absolute_targets_do_not_fall_back_to_cwd(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            selected = _resolve_target(root, "deck")
            self.assertEqual(root / "deck", selected)
            self.assertEqual(selected, _resolve_target(root / "nested", selected))
            self.assertEqual(root, _resolve_target(root))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, run_tests(selected))

    def test_cli_parses_one_relative_file_with_interspersed_options(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "deck").write_text("LAYER M1 1\n", encoding="utf-8")
            (Path(tmp) / "other.15a").write_text("|", encoding="utf-8")
            args = ["test_samples.py", tmp, "--fail-on-warnings", "deck"]
            with patch("sys.argv", args), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(0, run_tests())
            self.assertIn("Python reference only", output.getvalue())
            self.assertIn("1/1 passed", output.getvalue())

    def test_private_selection_errors_escape_control_characters(self):
        with patch("test_samples.find_sample_files", side_effect=OSError("bad\nname\x1b")), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(1, run_tests("root", show_private_details=True))
        self.assertIn(r"bad\nname\x1b", output.getvalue())

    def test_parse_cli_args_accepts_explicit_private_details(self):
        self.assertEqual(
            ("samples", None, False, True),
            _parse_cli_args(["samples", "--show-private-details"]),
        )

    def test_find_sample_files_accepts_direct_file_without_extension_filter(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "deck_without_extension"
            path.write_text("LAYER M1 1\n", encoding="utf-8")
            self.assertEqual([str(path)], find_sample_files(path))

    def test_private_output_accepts_bytes_root(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "deck").write_text("LAYER M1 1\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(0, run_tests(os.fsencode(tmp), show_private_details=True))
            self.assertIn("PASS  deck ", output.getvalue())

    def test_run_tests_fails_when_no_sample_files_are_selected(self):
        with patch("test_samples.find_sample_files", return_value=[]):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, run_tests("samples"))


if __name__ == "__main__":
    unittest.main()
