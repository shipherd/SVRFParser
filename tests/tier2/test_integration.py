"""Tier 2 integration tests: end-to-end parsing of real sample files."""

import os
import sys
import unittest
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from svrf_parser import parse_file_with_diagnostics
from sample_corpus import iter_sample_files
from svrf_parser.svrf_constructs import count_svrf_constructs

SAMPLES_DIR = Path(os.environ.get("SVRF_SAMPLES_DIR", ""))


def _collect_samples():
    if not os.environ.get("SVRF_SAMPLES_DIR") or not SAMPLES_DIR.exists():
        return []
    return list(iter_sample_files(SAMPLES_DIR))


_ALL_SAMPLES = _collect_samples()


@lru_cache(maxsize=None)
def _measure(path):
    """Keep only the three test observations, not the source or tree."""
    tree, warnings = parse_file_with_diagnostics(path)
    return [warning.code for warning in warnings], len(tree.statements), count_svrf_constructs(tree.statements)


@unittest.skipUnless(_ALL_SAMPLES, "No candidate files found")
class TestSampleParsing(unittest.TestCase):
    """Basic parsing assertions for every sample file."""

    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(_measure.cache_clear)

    def test_parses_without_exception(self):
        for index, sample_path in enumerate(_ALL_SAMPLES):
            with self.subTest(sample=index):
                codes, _, _ = _measure(sample_path)
                self.assertEqual([], codes)

    def test_has_statements(self):
        for index, sample_path in enumerate(_ALL_SAMPLES):
            with self.subTest(sample=index):
                _, total, _ = _measure(sample_path)
                self.assertGreater(total, 0)

    def test_svrf_node_ratio(self):
        """At least 20% of top-level statements should be SVRF constructs."""
        for index, sample_path in enumerate(_ALL_SAMPLES):
            with self.subTest(sample=index):
                _, total, svrf_count = _measure(sample_path)
                ratio = svrf_count / total if total else 0
                self.assertGreaterEqual(
                    ratio,
                    0.20,
                    f"SVRF ratio {ratio:.1%} < 20% ({svrf_count}/{total} statements)",
                )


if __name__ == "__main__":
    unittest.main()
