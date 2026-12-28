"""Per-file diagnostic policy on a single expanded syntax tree."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from svrf_parser import ast, validate_svrf_file


PEER = "semantic.reference.companion_candidate"
EXTERNAL = "semantic.reference.external_candidate"
OPAQUE = "validation.encrypted_blocks.possible_hidden_definitions"


class ValidationRoutingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "p").mkdir()
        (self.root / "q").mkdir()
        files = {
            "main": "INCLUDE p/a\nINCLUDE q/b\nINCLUDE p/c\n",
            "p/a": "A { COPY Found\nCOPY Found\nCOPY Missing }\n#ENCRYPT\nzzz.3333///33@@@\n#ENDCRYPT\n",
            "q/b": "B { COPY Found }\n",
            "p/c": "C { COPY Found\nCOPY Missing }\n",
            # A non-ASCII lookalike must not match the ASCII letter I.
            "p/peer.15a": "// FOUND  M\u0131ssing\n",
            "q/peer": "// FOUND_ALT\n",
        }
        for name, text in files.items():
            (self.root / name).write_bytes(text.encode())

    def validate(self, strict=True):
        return validate_svrf_file(self.root / "main", strict=strict, run_directory=self.root,
                                  unresolved_policy="practical")

    def test_directory_hits_do_not_share_per_file_policy(self):
        for strict in (True, False):
            result = self.validate(strict)
            expected = [("a", PEER, 1), ("a", EXTERNAL, 3), ("b", EXTERNAL, 1),
                        ("c", PEER, 1), ("c", EXTERNAL, 2), ("a", OPAQUE, 4)]
            if strict:
                expected.insert(1, ("a", PEER, 2))
            self.assertCountEqual([(Path(d.filename).name, d.code, d.line) for d in result.diagnostics], expected)
            self.assertTrue(all(tuple(map(Path, d.include_stack)) == (self.root / "main",)
                                for d in result.diagnostics))
            summary = result.policy_summary
            self.assertEqual((summary.raw_unresolved_count, summary.deduped_unresolved_count),
                             (6, 6 if strict else 5))
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                args = [exe, "--validate", "--origins", "--diagnostics", "--strict" if strict else "--practical",
                        "--companion", "p/peer.15a", "--companion", "q/peer", "--companion", "p/c", "main"]
                proc = subprocess.run(args, cwd=self.root, capture_output=True, timeout=20)
                self.assertEqual(proc.returncode, int(strict))
                native = json.loads(proc.stdout)
                self.assertCountEqual([(Path(d["filename"]).name, d["code"], d["line"]) for d in native], expected)
                self.assertTrue(all(d["include_stack"] == ["main"] for d in native))

    def test_sibling_reads_are_scoped_to_one_validation(self):
        original = Path.read_text
        reads = Counter()

        def count_read(path, *args, **kwargs):
            if path.name in ("peer.15a", "peer"):
                reads[path.name] += 1
            return original(path, *args, **kwargs)

        with patch.object(Path, "read_text", count_read):
            self.assertEqual(sum(d.code == PEER for d in self.validate().diagnostics), 3)
            self.assertEqual(reads, {"peer.15a": 1, "peer": 1})
            (self.root / "p/peer.15a").write_bytes(b"// found_more\n")
            self.assertFalse(any(d.code == PEER for d in self.validate().diagnostics))
            self.assertEqual(reads, {"peer.15a": 2, "peer": 2})

    def test_tree_walks_do_not_scale_with_includes(self):
        original = ast.Program.walk
        calls = []

        def count_walk(program):
            calls.append(None)
            yield from original(program)

        with patch.object(ast.Program, "walk", count_walk):
            self.validate()
            baseline = len(calls)
            calls.clear()
            for i in range(10):
                (self.root / f"part{i}").write_bytes(f"Other{i} {{ COPY Missing }}".encode())
            with (self.root / "main").open("a", encoding="utf-8") as f:
                f.writelines(f"INCLUDE part{i}\n" for i in range(10))
            result = self.validate()
            self.assertEqual(len(calls), baseline)
            self.assertEqual(result.policy_summary.raw_unresolved_count, 16)
