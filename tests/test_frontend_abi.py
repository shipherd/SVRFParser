"""Check the shared runtime's ABI guards without passing a mismatched structure."""

import ctypes as c
import os
import unittest

from svrf import _ffi


def _layout(diagnostic=_ffi.Diagnostic, nodes=_ffi.Nodes):
    values = [2, c.sizeof(c.c_size_t), c.sizeof(c.c_void_p), c.sizeof(c.c_int),
              c.sizeof(c.c_int), c.sizeof(c.c_int), diagnostic.severity.size,
              c.sizeof(c.c_int), c.sizeof(_ffi.Reader)]
    for expected, actual in (
        (_ffi.Options, _ffi.Options), (_ffi.Validation, _ffi.Validation),
        (_ffi.Diagnostic, diagnostic), (_ffi.Location, _ffi.Location),
        (_ffi.Span, _ffi.Span), (_ffi.String, _ffi.String),
        (_ffi.Position, _ffi.Position), (_ffi.Nodes, nodes),
        (_ffi.Symbol, _ffi.Symbol), (_ffi.Reference, _ffi.Reference),
        (_ffi.Analysis, _ffi.Analysis),
    ):
        values.extend((c.sizeof(actual), c.alignment(actual)))
        values.extend(getattr(actual, name).offset for name, _ in expected._fields_)
    return (c.c_size_t * len(values))(*values)


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Run the frontend CTest with the shared runtime")
class FrontendAbiTests(unittest.TestCase):
    def test_legacy_version_and_size_checks(self):
        check = _ffi.library().svrf_abi_compatible
        args = [2, *map(c.sizeof, (_ffi.Options, _ffi.Validation, _ffi.Diagnostic, _ffi.Location))]
        self.assertEqual(check(*args), 1)
        for i in range(len(args)):
            with self.subTest(argument=i):
                wrong = args.copy()
                wrong[i] += 1
                self.assertEqual(check(*wrong), 0)

    def test_exact_vector_required(self):
        check = _ffi.library().svrf_abi_layout
        layout = _layout()
        self.assertEqual(len(layout), 85)
        self.assertEqual(check(layout, len(layout)), 1)
        self.assertEqual(check(None, len(layout)), 0)
        for count in (0, 62, len(layout) - 1, len(layout) + 1, c.c_size_t(-1).value):
            with self.subTest(count=count):
                self.assertEqual(check(layout, count), 0)
        for i in range(len(layout)):
            with self.subTest(entry=i):
                wrong = type(layout)(*layout)
                wrong[i] ^= 1
                self.assertEqual(check(wrong, len(wrong)), 0)
        self.assertEqual(check(layout, len(layout)), 1)

    def test_same_size_different_layout(self):
        class NarrowSeverity(c.Structure):
            _fields_ = [(name, c.c_ubyte if name == "severity" else field)
                        for name, field in _ffi.Diagnostic._fields_]

        class SwappedNodes(c.Structure):
            _fields_ = list(reversed(_ffi.Nodes._fields_))

        lib = _ffi.library()
        self.assertEqual(c.sizeof(NarrowSeverity), c.sizeof(_ffi.Diagnostic))
        self.assertEqual(c.sizeof(SwappedNodes), c.sizeof(_ffi.Nodes))
        self.assertEqual(lib.svrf_abi_compatible(
            2, *map(c.sizeof, (_ffi.Options, _ffi.Validation, NarrowSeverity, _ffi.Location))), 1)
        for wrong in (_layout(diagnostic=NarrowSeverity), _layout(nodes=SwappedNodes)):
            self.assertEqual(lib.svrf_abi_layout(wrong, len(wrong)), 0)
