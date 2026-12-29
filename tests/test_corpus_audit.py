"""Tests for sample-corpus audit helpers."""

from __future__ import annotations

import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from svrf_parser.diagnostics import Diagnostic, SEVERITY_ERROR, SEVERITY_WARNING
from audit_sample_corpus import (
    audit_corpus,
    audit_path,
    audit_validation_result,
    classify_diagnostic,
    extract_undefined_symbol_name,
    has_audit_failures,
    iter_sample_files,
    main,
)


class _FakeAuditPath:
    def __init__(self, name, *, is_file=True):
        self.name = name
        self.suffix = Path(name).suffix
        self._is_file = is_file

    def is_file(self):
        return self._is_file

    def __lt__(self, other):
        return self.name < other.name


class _FakeAuditRoot:
    def __init__(self, names):
        self._paths = tuple(_FakeAuditPath(name) for name in names)
        self._paths += (_FakeAuditPath("subdir", is_file=False),)

    def is_file(self):
        return False

    def rglob(self, pattern):
        self.pattern = pattern
        return self._paths


class CorpusAuditTests(unittest.TestCase):
    def test_bad_arguments_do_not_echo_rejected_values(self):
        private = "restricted\nname\x1b"
        for args in (["--top-symbols", private], ["--unresolved-policy", private],
                     ["--" + private], ["--show"], [private]):
            with self.subTest(args=args), redirect_stderr(StringIO()) as errors:
                with self.assertRaises(SystemExit) as raised:
                    main(["restricted-root", *args])
                self.assertEqual(2, raised.exception.code)
                self.assertNotIn("restricted", errors.getvalue())
                self.assertNotIn("\x1b", errors.getvalue())

    def test_root_check_errors_are_redacted_or_escaped(self):
        with patch.object(Path, "is_dir", side_effect=OSError("restricted\r\nname\x1b")):
            with self.assertRaises(SystemExit) as redacted:
                main(["root"])
            with self.assertRaises(SystemExit) as detailed:
                main(["root", "--show-private-details"])
        self.assertNotIn("restricted", str(redacted.exception))
        self.assertIn(r"restricted\r\nname\x1b", str(detailed.exception))

    def test_manifest_globs_affect_resolution_not_deck_selection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "decks"
            root.mkdir()
            for name in ("deck.drc", "deck.15a", "deck"):
                (root / name).write_text("X = COPY Other\n", encoding="utf-8")
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(
                '{"rules":[{"file_globs":["*.drc"],"external_symbols":["Other"]}]}',
                encoding="utf-8",
            )
            with redirect_stdout(StringIO()) as output:
                rc = main([str(root), "--no-includes", "--no-classify-external", "--summary-only",
                           "--unresolved-policy", "practical", "--symbol-manifest", str(manifest)])
        self.assertEqual(0, rc)
        self.assertIn("Python reference only", output.getvalue())
        self.assertIn("files=3", output.getvalue())
        self.assertIn("manifest_resolved=1, remaining=2", output.getvalue())

    def test_cli_isolated_file_audit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            deck = root / "entry.15a"
            deck.write_bytes(b'INCLUDE "absent"\nX = COPY Other\n')
            (root / "sibling").write_bytes(b"LAYER Other 1")
            output = StringIO()
            with redirect_stdout(output):
                rc = main([str(deck), "--no-includes", "--no-classify-external", "--summary-only", "--fail-on-errors"])
            self.assertEqual(rc, 0)
            self.assertIn("semantic_unresolved_symbol=1", output.getvalue())
            self.assertNotIn("sibling", output.getvalue())

    def test_audit_path_forwards_run_directory(self):
        path = Path("sample.15a")
        directory = Path("run")
        with patch("audit_sample_corpus.validate_svrf_file") as validate, patch("audit_sample_corpus.audit_validation_result"):
            audit_path(path, run_directory=directory)
        validate.assert_called_once_with(
            path, strict=False, unresolved_policy="strict", symbol_manifest=None,
            run_directory=directory, follow_includes=True, classify_external=True,
        )

    def test_audit_corpus_forwards_run_directory_to_each_file(self):
        path = Path("sample.13a")
        directory = Path("run")
        with patch("audit_sample_corpus.iter_sample_files", return_value=[path]), patch("audit_sample_corpus.audit_path") as audit:
            audit_corpus(Path("samples"), run_directory=directory, follow_includes=False, classify_external=False)
        audit.assert_called_once_with(
            path, unresolved_policy="strict", symbol_manifest=None,
            run_directory=directory, follow_includes=False, classify_external=False,
        )

    def test_iter_sample_files_includes_all_regular_files(self):
        sample_names = [
            "a.drc",
            "b.lvs",
            "c.svrf",
            "d.ant",
            "e.13a",
            "f.15a",
            "g.13_1a",
            "h.13_1a.encrypt",
            "ignore.txt",
            "extensionless",
        ]
        root = _FakeAuditRoot(sample_names)
        selected = {path.name for path in iter_sample_files(root)}

        self.assertEqual(set(sample_names), selected)

    def test_classify_diagnostic_buckets(self):
        self.assertEqual(
            classify_diagnostic(Diagnostic(SEVERITY_ERROR, "validation.empty_input", "msg")),
            "unsupported_or_non_svrf",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_WARNING, "parser.assignment.empty", "msg")
            ),
            "parser_related",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_ERROR, "validation.include.missing_file", "msg")
            ),
            "sample_setup_issue",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(
                    SEVERITY_WARNING,
                    "validation.encrypted_blocks.possible_hidden_definitions",
                    "msg",
                )
            ),
            "encrypted_hidden_definition",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(
                    SEVERITY_WARNING,
                    "validation.support.limited_feature",
                    "msg",
                )
            ),
            "limited_support_feature",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_WARNING, "semantic.reference.undefined", "msg")
            ),
            "semantic_unresolved_symbol",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_WARNING, "semantic.reference.companion_candidate", "msg")
            ),
            "semantic_companion_symbol",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_WARNING, "semantic.reference.external_candidate", "msg")
            ),
            "semantic_external_symbol",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_WARNING, "semantic.reference.scalar_undefined", "msg")
            ),
            "semantic_scalar_symbol",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_WARNING, "semantic.reference.local_scope_only", "msg")
            ),
            "semantic_local_scope_symbol",
        )
        self.assertEqual(
            classify_diagnostic(
                Diagnostic(SEVERITY_ERROR, "semantic.device.missing_seed", "msg")
            ),
            "semantic_rule_issue",
        )

    def test_extract_undefined_symbol_name(self):
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.undefined",
                    "message text without a parseable symbol",
                    metadata={"symbol": "HIDDEN_LAYER"},
                )
            ),
            "HIDDEN_LAYER",
        )
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.undefined",
                    "Unknown layer or variable reference FALLBACK_LAYER",
                )
            ),
            "FALLBACK_LAYER",
        )
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.companion_candidate",
                    "Reference EXTERNAL_NET has no visible plaintext definition in this file but appears in sibling companion SVRF files (setup.ant)",
                )
            ),
            "EXTERNAL_NET",
        )
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.external_candidate",
                    "Reference RUNTIME_LAYER has no visible plaintext definition in this file or sibling companion decks; it may come from omitted include, tool runtime global",
                )
            ),
            "RUNTIME_LAYER",
        )
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.scalar_undefined",
                    "Unresolved scalar parameter-like identifier WIDTH_CONST",
                )
            ),
            "WIDTH_CONST",
        )
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.local_scope_only",
                    "Reference LOCAL_TMP is only defined in local rule, macro, or property scopes elsewhere in this file",
                )
            ),
            "LOCAL_TMP",
        )
        self.assertEqual(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.varref.undefined",
                    "Description variable reference ^WIDTH has no matching VARIABLE",
                )
            ),
            "WIDTH",
        )
        self.assertIsNone(
            extract_undefined_symbol_name(
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.connect.unknown_layer",
                    "msg",
                    metadata={"symbol": "MISSING_LAYER"},
                )
            )
        )

    def test_audit_validation_result_counts_categories_and_symbols(self):
        result = SimpleNamespace(
            valid=False,
            policy_summary=SimpleNamespace(
                policy="practical",
                raw_unresolved_count=5,
                deduped_unresolved_count=4,
                manifest_resolved_count=1,
                remaining_unresolved_count=3,
            ),
            errors=[
                Diagnostic(SEVERITY_ERROR, "validation.include.missing_file", "missing"),
                Diagnostic(SEVERITY_ERROR, "semantic.device.missing_seed", "missing seed"),
            ],
            warnings=[
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.undefined",
                    "Unknown layer or variable reference H1",
                ),
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.companion_candidate",
                    "Reference H2 has no visible plaintext definition in this file but appears in sibling companion SVRF files (companion.ant)",
                ),
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.external_candidate",
                    "Reference H3 has no visible plaintext definition in this file or sibling companion decks; it may come from omitted include, tool runtime global",
                ),
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.scalar_undefined",
                    "Unresolved scalar parameter-like identifier P1",
                ),
                Diagnostic(
                    SEVERITY_WARNING,
                    "semantic.reference.local_scope_only",
                    "Reference L1 is only defined in local rule, macro, or property scopes elsewhere in this file",
                ),
                Diagnostic(
                    SEVERITY_WARNING,
                    "validation.encrypted_blocks.possible_hidden_definitions",
                    "encrypted note",
                ),
            ],
        )
        summary = audit_validation_result(Path("sample.drc"), result)
        self.assertFalse(summary.valid)
        self.assertEqual(summary.error_count, 2)
        self.assertEqual(summary.warning_count, 6)
        self.assertEqual(summary.category_counts["sample_setup_issue"], 1)
        self.assertEqual(summary.category_counts["semantic_rule_issue"], 1)
        self.assertEqual(summary.category_counts["semantic_unresolved_symbol"], 1)
        self.assertEqual(summary.category_counts["semantic_companion_symbol"], 1)
        self.assertEqual(summary.category_counts["semantic_external_symbol"], 1)
        self.assertEqual(summary.category_counts["semantic_scalar_symbol"], 1)
        self.assertEqual(summary.category_counts["semantic_local_scope_symbol"], 1)
        self.assertEqual(summary.category_counts["encrypted_hidden_definition"], 1)
        self.assertEqual(summary.undefined_symbol_counts["H1"], 1)
        self.assertEqual(summary.undefined_symbol_counts["H2"], 1)
        self.assertEqual(summary.undefined_symbol_counts["H3"], 1)
        self.assertEqual(summary.undefined_symbol_counts["P1"], 1)
        self.assertEqual(summary.undefined_symbol_counts["L1"], 1)
        self.assertEqual(summary.dialects, ())
        self.assertEqual(summary.feature_families, ())
        self.assertEqual(summary.limited_support_features, ())
        self.assertEqual(summary.profile_tags, ())
        self.assertEqual(summary.unresolved_policy, "practical")
        self.assertEqual(summary.raw_unresolved_count, 5)
        self.assertEqual(summary.deduped_unresolved_count, 4)
        self.assertEqual(summary.manifest_resolved_count, 1)
        self.assertEqual(summary.remaining_unresolved_count, 3)

    def test_has_audit_failures_tracks_invalid_or_error_files(self):
        self.assertFalse(
            has_audit_failures(
                [
                    SimpleNamespace(valid=True, error_count=0),
                    SimpleNamespace(valid=True, error_count=0),
                ]
            )
        )
        self.assertTrue(
            has_audit_failures(
                [
                    SimpleNamespace(valid=True, error_count=0),
                    SimpleNamespace(valid=False, error_count=0),
                ]
            )
        )
        self.assertTrue(
            has_audit_failures(
                [
                    SimpleNamespace(valid=True, error_count=0),
                    SimpleNamespace(valid=True, error_count=1),
                ]
            )
        )


if __name__ == "__main__":
    unittest.main()
