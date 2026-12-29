"""Ownership and construction boundaries, without dereferencing native pointers."""

from concurrent.futures import ThreadPoolExecutor
from copy import copy, deepcopy
from dataclasses import dataclass, replace
import gc
import pickle
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import weakref

import svrf
from svrf.document import _array, _document, _node


@dataclass(frozen=True)
class _Model:
    node: svrf.Node


class _Runtime:
    """Inert addresses make even a regression in constructor checks safe."""

    def __init__(self):
        self.released = []

    def svrf_index_free(self, index):
        self.released.append(("index", index.value))

    def svrf_free(self, result):
        self.released.append(("result", result))


class FrontendOwnershipTests(unittest.TestCase):
    def test_constructors_do_not_adopt_user_addresses(self):
        lib = _Runtime()
        doc = _document(lib, 1, svrf.Status.OK, False)
        with self.assertRaises(TypeError):
            svrf.Document(lib, 2, svrf.Status.OK, False)
        with self.assertRaises(TypeError):
            svrf.Document(lib=lib, ptr=2, status=0, validated=True)
        with self.assertRaises(TypeError):
            svrf.Node(doc, 3)
        with self.assertRaises(TypeError):
            svrf.Node(_doc=doc, _ptr=3)
        with self.assertRaises(TypeError):
            doc.__init__(lib, 2, svrf.Status.OK, False)
        gc.collect()
        self.assertEqual(lib.released, [])
        self.assertEqual(doc._ptr, 1)

    def test_views_cannot_be_rebound_replaced_or_serialized(self):
        doc = _document(_Runtime(), 1, svrf.Status.OK, True)
        other = _document(_Runtime(), 2, svrf.Status.OK, True)
        node = _node(doc, 3)
        array = _array(doc, 4, 1)
        for view, field, value in ((doc, "_address", 5), (node, "_ptr", 5),
                                   (node, "_doc", other), (array, "_size", 50),
                                   (array, "_doc", other)):
            with self.subTest(view=type(view).__name__, field=field):
                with self.assertRaises(AttributeError):
                    setattr(view, field, value)
                with self.assertRaises(AttributeError):
                    delattr(view, field)
                with self.assertRaises(TypeError):
                    replace(view, **{field: value})
                with self.assertRaises(TypeError):
                    pickle.dumps(view)
        self.assertEqual(node, _node(doc, 3))
        self.assertEqual(hash(node), hash(_node(doc, 3)))
        self.assertNotEqual(node, _node(other, 3))

    def test_copies_pin_owner_and_release_index_before_result_once(self):
        lib = _Runtime()
        doc = _document(lib, 1, svrf.Status.OK, True)
        doc._index.value = 2
        owner = weakref.ref(doc)
        indexed = _array(doc, None, 1, SimpleNamespace(items=(3,)))
        for view in (doc, indexed, indexed[0], _array(doc, 4, 1)):
            self.assertIs(copy(view), view)
            self.assertIs(deepcopy(view), view)
        retained = deepcopy(indexed[0])
        del view, indexed, doc
        gc.collect()
        self.assertIsNotNone(owner())
        self.assertEqual(lib.released, [])
        del retained
        gc.collect()
        self.assertIsNone(owner())
        self.assertEqual(lib.released, [("index", 2), ("result", 1)])

    def test_initialization_failure_releases_even_with_traceback(self):
        for status, error in ((svrf.Status.NO_MEMORY, MemoryError),
                              (svrf.Status.BAD_ARGUMENT, ValueError)):
            lib = _Runtime()
            try:
                _document(lib, 1, status, True)
            except error:
                self.assertEqual(lib.released, [("index", None), ("result", 1)])
            else:
                self.fail("Expected construction to fail")
            gc.collect()
            self.assertEqual(len(lib.released), 2)

    def test_semantics_is_lazy_cached_and_collectible(self):
        lib = _Runtime()
        doc = _document(lib, 1, svrf.Status.OK, True)
        owner = weakref.ref(doc)
        calls = []

        def model(document):
            calls.append(weakref.ref(document))
            return _Model(_node(document, 2))

        module = SimpleNamespace(SemanticModel=model)
        with patch.dict(sys.modules, {"svrf.semantics": module}):
            self.assertEqual(calls, [])
            with ThreadPoolExecutor(4) as pool:
                models = list(pool.map(lambda _: doc.semantics, range(16)))
            self.assertTrue(all(m is doc.semantics for m in models))
            self.assertEqual(calls, [owner])
            with self.assertRaises(AttributeError):
                doc.semantics = None
            first = weakref.ref(models[0])
            del models
            gc.collect()
            self.assertIsNone(first())
            rebuilt = doc.semantics
            self.assertEqual(calls, [owner, owner])
        del doc
        gc.collect()
        self.assertIs(rebuilt.node._doc, owner())
        del rebuilt
        gc.collect()
        self.assertIsNone(owner())
        self.assertEqual(lib.released, [("index", None), ("result", 1)])

    def test_model_errors_are_not_cached_and_release_blocks_access(self):
        lib = _Runtime()
        doc = _document(lib, 1, svrf.Status.OK, False)
        calls = []

        def unavailable(document):
            calls.append(document)
            raise ValueError("Not analyzed")

        module = SimpleNamespace(SemanticModel=unavailable)
        with patch.dict(sys.modules, {"svrf.semantics": module}):
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, "Not analyzed"):
                    _ = doc.semantics
            self.assertEqual(calls, [doc, doc])
            module.SemanticModel = lambda document: _Model(_node(document, 2))
            model = doc.semantics
            self.assertIs(model.node._doc, doc)
        doc._release()
        doc._release()
        with self.assertRaises(ReferenceError):
            _ = doc.semantics
        with self.assertRaises(ReferenceError):
            _node(doc, 3)
        self.assertEqual(lib.released, [("index", None), ("result", 1)])
