"""Lazy field views and preorder queries on the shared SVRF runtime."""

from collections.abc import Mapping, Sequence
import gc
import os
import unittest
from unittest.mock import patch
import weakref

import svrf
from svrf import _ffi
from svrf_parser import parse as legacy_parse


DEVICE = ("DEVICE MN(Model) Seed Seed(G) Wire(S) Wire(D) "
          "[DEBUG 0, 2-11,\r\n 14\r\nPROPERTY W\r\nW=1\r\n]")


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Requires the shared SVRF runtime")
class FrontendTreeTests(unittest.TestCase):
    def test_mapping_keys_do_not_fetch_children(self):
        source = "#IFNDEF Flag\nX = A AND B\n#ENDIF"
        expected = legacy_parse(source, strict=True).statements[0]
        guard = svrf.parse(source).root["statements"][0]
        self.assertIsInstance(guard, Mapping)
        lib = _ffi.library()
        with patch.object(lib, "svrf_at", wraps=lib.svrf_at) as fetch:
            self.assertEqual(set(guard.keys()), dict(expected.iter_fields(include_position=False)).keys())
            self.assertEqual(len(guard), len(set(guard)))
            fetch.assert_not_called()
            self.assertIs(guard["negated"], True)
            fetch.assert_called_once()
        self.assertEqual(guard.get("name"), expected.name)
        self.assertIsNone(guard.get("value", "missing"))
        self.assertEqual(guard["else_body"][:], ())

    def test_nested_range_sequence_retains_owner(self):
        doc = svrf.parse(DEVICE)
        owner = weakref.ref(doc)
        ranges = doc.nodes("DeviceDebug")[0]["ranges"]
        self.assertIsInstance(ranges, Sequence)
        self.assertIsNone(ranges[0][-1])
        pair = ranges[1]
        del doc, ranges
        gc.collect()
        self.assertIsNotNone(owner())
        self.assertIsInstance(pair, Sequence)
        self.assertEqual([n.source for n in pair[::-1]], ["11", "2"])
        with self.assertRaises(TypeError):
            pair[0] = None

    def test_index_follows_tree_preorder_and_preserves_range_nodes(self):
        doc = svrf.parse(DEVICE)
        numbers = doc.nodes("NumberLiteral")
        # Property statements precede DEBUG controls in tree order, not source order.
        expected = [n for n in legacy_parse(DEVICE, strict=True).walk()
                    if type(n).__name__ == "NumberLiteral"]
        self.assertEqual([(n.span.begin.offset, n.span.end.offset, n.source) for n in numbers],
                         [(n.start_offset, n.end_offset, n.source_text) for n in expected])
        ranges = doc.nodes("DeviceDebug")[0]["ranges"]
        self.assertEqual([n._ptr for n in numbers[1:]],
                         [n._ptr for pair in ranges for n in pair if n is not None])
        self.assertEqual([n.source for n in numbers[99::-2]], ["14", "2", "1"])
        self.assertEqual(numbers[2:2], ())
        with self.assertRaises(ValueError):
            numbers[::0]
        with self.assertRaises(KeyError):
            doc.nodes("NumberLiteral\0suffix")
