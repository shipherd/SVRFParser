"""Virtual include identities and invalidation through the shared runtime."""

import gc
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import weakref

from svrf import Workspace


class WorkspaceTransactionTests(unittest.TestCase):
    def test_late_errors_preserve_sources_cache_and_readers(self):
        ws = Workspace({"root": "original", "delete": "keep"})
        bad = (
            ({"missing": None}, KeyError),
            ({"./root": None}, ValueError),
            ({r"dir\new": "duplicate"}, ValueError),
            ({"bad": object()}, TypeError),
            ({"bad": "\ud800"}, UnicodeEncodeError),
            ({"\ud800/../alias": "bad"}, UnicodeEncodeError),
            ({"../escape": None}, ValueError),
            ({"Q:/../alias": "bad"}, ValueError),
            ({"bad\0name/../alias": "bad"}, ValueError),
        )
        with patch("svrf.workspace._validate", side_effect=lambda data, opts: data):
            self.assertEqual(ws.validate("root"), b"original")
            self.assertEqual(ws.validate("delete"), b"keep")
            for tail, error in bad:
                with self.subTest(error=error, tail=tail):
                    changes = {"root": "updated", "delete": None, "dir/new": b"added"}
                    changes.update(tail)
                    with self.assertRaises(error):
                        ws.apply_changes(changes)
                    self.assertEqual(ws.affected_roots(["root", "delete"]), {"root", "delete"})
                    with self.assertRaises(KeyError):
                        ws.validate("dir/new")
            self.assertEqual(ws.apply_changes({"root": "original", "delete": "keep"}), set())
            self.assertEqual(ws.remove("delete"), {"delete"})
            with self.assertRaises(TypeError):
                ws.apply_changes([("root", "not a mapping")])
            with self.assertRaises(TypeError):
                ws.update("root", None)

    def test_document_release_observes_a_complete_batch(self):
        class Result:
            pass

        ws = Workspace({"a": "before", "b": "before"})
        observed = []

        def released(_):
            observed.append(ws.affected_roots(["a", "b"]))
            ws.validate("a")

        with patch("svrf.workspace._validate", new=lambda data, opts: Result()):
            watched = weakref.ref(ws.validate("a"), released)
            ws.validate("b")
            self.assertEqual(ws.apply_changes({"a": "after", "b": "after"}), {"a", "b"})
            gc.collect()
            self.assertIsNone(watched())
            self.assertEqual(observed, [frozenset()])
            self.assertEqual(ws.update("a", "later"), {"a"})

    def test_analysis_is_opt_in_and_both_caches_expire_together(self):
        ws = Workspace({"root": "LAYER A 1\n"})
        plain, analyzed, changed, changed_analysis = (object() for _ in range(4))
        with patch("svrf.workspace._validate",
                   side_effect=[plain, analyzed, changed_analysis, changed]) as validate:
            self.assertIs(ws.validate("root"), plain)
            self.assertIs(ws.validate("root", analyze=True), analyzed)
            self.assertEqual(ws.apply_changes({"root": b"LAYER A 1\n"}), set())
            self.assertIs(ws.validate("root", analyze=True), analyzed)
            self.assertIs(ws.validate("root", analyze=False), plain)
            self.assertEqual(ws.apply_changes({"root": "LAYER A 2\n"}), {"root"})
            self.assertIs(ws.validate("root", analyze=True), changed_analysis)
            self.assertIs(ws.validate("root"), changed)
            self.assertEqual([call.kwargs for call in validate.call_args_list],
                             [{}, {"analyze": True}, {"analyze": True}, {}])


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Requires the shared SVRF runtime")
class WorkspaceTests(unittest.TestCase):
    def test_batch_unions_transitive_reads_and_misses_without_eager_invalidation(self):
        ws = Workspace({
            "root": "INCLUDE middle\nCheck { COPY A }\n",
            "middle": "INCLUDE parts/defs\n",
            "other": "INCLUDE parts/defs\nOther { COPY A }\n",
            "untouched": "LAYER B 2\n",
        })
        untouched = ws.validate("untouched")
        pending = ws.validate("root")
        self.assertFalse(pending.valid)
        self.assertFalse(ws.validate("other").valid)
        paths = [Path("middle"), r"parts\defs", "parts/./defs", "unknown"]
        self.assertEqual(ws.affected_roots([]), frozenset())
        self.assertEqual(ws.affected_roots("middle"), {"root"})
        self.assertEqual(ws.affected_roots(Path("parts/defs")), {"root", "other"})
        impacted = ws.affected_roots(iter(paths))
        self.assertIsInstance(impacted, frozenset)
        self.assertEqual(impacted, {"root", "other"})
        with self.assertRaises(ValueError):
            ws.affected_roots(["middle", "../escape"])
        with self.assertRaises(KeyError):
            ws.apply_changes({"middle": None, "parts/defs": b"LAYER A 1\n", "absent": None})
        self.assertIs(ws.validate("root"), pending)
        self.assertEqual(ws.dependencies("root"), {"root", "middle", "parts/defs"})
        self.assertEqual(ws.affected_roots(paths), impacted)

        result = ws.apply_changes({
            "parts/defs": b"LAYER A 1\n",
            "root": "INCLUDE parts/defs\nCheck { COPY A }\n",
            "middle": None,
            "untouched": b"LAYER B 2\n",
        })
        self.assertIsInstance(result, frozenset)
        self.assertEqual(result, impacted)
        self.assertFalse(ws.affected_roots(paths))
        self.assertFalse(ws.dependencies("root"))
        with self.assertRaises(KeyError):
            ws.validate("middle")
        self.assertTrue(ws.validate("root").valid)
        self.assertTrue(ws.validate("other").valid)
        self.assertFalse(ws.affected_roots("middle"))
        self.assertEqual(ws.affected_roots("parts/defs"), impacted)
        self.assertIs(ws.validate("untouched"), untouched)
        self.assertFalse(pending.valid)

    def test_invalid_components_cannot_disappear_during_normalization(self):
        ws = Workspace({"defs": "LAYER A 1\n"})
        original = ws.validate("defs")
        for path in ("Q:/../defs", r"Q:\..\defs", "bad:name/../defs", "bad\0name/../defs"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    ws.update(path, "LAYER B 2\n")
                with self.assertRaises(ValueError):
                    ws.validate(path)
        self.assertIs(ws.validate("defs"), original)

    def test_backslash_read_uses_canonical_dependency_and_identity(self):
        ws = Workspace({"root": "INCLUDE parts\\defs\nLAYER A 1\n"})
        self.assertFalse(ws.validate("root").valid)
        self.assertEqual(ws.dependencies("root"), {"root", "parts/defs"})
        self.assertEqual(ws.update("parts/defs", "LAYER B 2\n"), {"root"})
        doc = ws.validate("root")
        self.assertTrue(doc.valid)
        self.assertEqual(doc.nodes("LayerDef")[0].origin.filename, "parts/defs")
        self.assertEqual(ws.update(r"parts\defs", "INCLUDE parts/defs\n"), {"root"})
        error, = ws.validate("root").diagnostics
        self.assertEqual((error.code, error.origin.filename), ("validation.include.cycle", "parts/defs"))

    def test_nested_reads_and_shared_dependency_invalidation(self):
        ws = Workspace({
            "top": 'INCLUDE "parts/chain"\nCheck { COPY M }\n',
            "parts/chain": 'INCLUDE "./layers/unused/../base"\n',
            "other": "INCLUDE layers/base\nOther { COPY M }\n",
            "layers/base": "LAYER M 1\n",
            "isolated": "LAYER N 2\n",
        })
        isolated = ws.validate("isolated")
        first = ws.validate("top")
        self.assertTrue(first.valid)
        self.assertTrue(ws.validate("other").valid)
        self.assertEqual(ws.dependencies("top"), {"top", "parts/chain", "layers/base"})
        self.assertEqual(ws.dependencies("other"), {"other", "layers/base"})
        layer, = first.nodes("LayerDef")
        self.assertEqual(layer.origin.filename, "layers/base")
        self.assertEqual(layer.origin.include_stack, ("top", "parts/chain"))
        self.assertEqual(ws.update("layers/base", b"LAYER M 1\n"), set())
        self.assertIs(ws.validate("./top"), first)

        self.assertEqual(ws.remove(r"layers\base"), {"top", "other"})
        for root in ("top", "other"):
            self.assertFalse(ws.dependencies(root))
            missing = ws.validate(root)
            self.assertFalse(missing.valid)
            self.assertIn("validation.include.missing_file", {d.code for d in missing.diagnostics})
            self.assertIn("layers/base", ws.dependencies(root))

        self.assertEqual(ws.update("layers/base", "LAYER M 3\n"), {"top", "other"})
        self.assertTrue(ws.validate("other").valid)
        self.assertEqual(ws.validate("top").nodes("LayerDef")[0].source, "LAYER M 3")
        self.assertEqual(layer.source, "LAYER M 1")
        self.assertIs(ws.validate("isolated"), isolated)

    def test_redirect_replaces_reverse_edges(self):
        ws = Workspace({"root": "INCLUDE selector\n", "selector": "INCLUDE old\n",
                        "old": "LAYER A 1\n", "new": "LAYER B 2\n"})
        self.assertTrue(ws.validate("root").valid)
        self.assertEqual(ws.update("selector", "INCLUDE new\n"), {"root"})
        current = ws.validate("root")
        self.assertEqual(ws.dependencies("root"), {"root", "selector", "new"})
        self.assertEqual(ws.remove("old"), set())
        self.assertIs(ws.validate("root"), current)
        self.assertEqual(ws.update("new", "X = COPY Missing\n"), {"root"})
        self.assertFalse(ws.validate("root").valid)

    def test_case_distinguishes_siblings_and_ancestors(self):
        ws = Workspace({"root": "INCLUDE ROOT\nINCLUDE defs\nINCLUDE DEFS\n",
                        "ROOT": "LAYER A 1\n", "defs": "LAYER B 2\n", "DEFS": "LAYER C 3\n"})
        doc = ws.validate("root")
        self.assertTrue(doc.valid)
        self.assertEqual([n.origin.filename for n in doc.nodes("LayerDef")], ["ROOT", "defs", "DEFS"])
        self.assertEqual(ws.dependencies("root"), {"root", "ROOT", "defs", "DEFS"})
        self.assertEqual(ws.update("DEFS", "INCLUDE missing\n"), {"root"})
        self.assertFalse(ws.validate("root").valid)

    def test_bad_utf8_cannot_alias_replacement_character(self):
        ws = Workspace({"root": b'INCLUDE "\xff"\nLAYER A 1\n', "\ufffd": "LAYER B 2\n"})
        doc = ws.validate("root")
        self.assertFalse(doc.valid)
        self.assertEqual([d.code for d in doc.diagnostics], ["validation.include.missing_file"])
        self.assertEqual(ws.dependencies("root"), {"root"})
        self.assertEqual(ws.update("root", 'INCLUDE "\ufffd"\nLAYER A 1\n'), {"root"})
        self.assertTrue(ws.validate("root").valid)
        self.assertEqual(ws.dependencies("root"), {"root", "\ufffd"})

    def test_cycle_is_located_and_can_be_repaired(self):
        ws = Workspace({"root": "INCLUDE middle\nLAYER A 1\n", "middle": "INCLUDE ./root\n"})
        doc = ws.validate("root")
        self.assertFalse(doc.valid)
        error, = doc.diagnostics
        self.assertEqual(error.code, "validation.include.cycle")
        self.assertEqual((error.origin.filename, error.origin.include_stack), ("middle", ("root",)))
        self.assertEqual(ws.dependencies("root"), {"root", "middle"})
        self.assertEqual(ws.update("middle", "LAYER B 2\n"), {"root"})
        self.assertTrue(ws.validate("root").valid)

    def test_environment_redirects_nested_include_without_an_edit(self):
        ws = Workspace({"root": "INCLUDE selector\nLAYER A 1\n",
                        "selector": "INCLUDE $SVRF_WS_SELECTION\n", "first": "LAYER B 2\n"})
        with patch.dict(os.environ, SVRF_WS_SELECTION="first"):
            self.assertTrue(ws.validate("root").valid)
            self.assertEqual(ws.dependencies("root"), {"root", "selector", "first"})
            os.environ["SVRF_WS_SELECTION"] = "second"
            self.assertFalse(ws.validate("root").valid)
            self.assertEqual(ws.dependencies("root"), {"root", "selector", "second"})
            self.assertEqual(ws.remove("first"), set())
            self.assertEqual(ws.update("second", "LAYER C 3\n"), {"root"})
            self.assertTrue(ws.validate("root").valid)

    def test_bare_precision_operand_can_read_environment(self):
        ws = Workspace({"root": "INCLUDE settings\nLAYER A 1\nX = SIZE A BY 0.001\n",
                        "settings": "Precision SVRF_WS_GRID\n"})
        with patch.dict(os.environ, SVRF_WS_GRID="1000"):
            self.assertTrue(ws.validate("root").valid)
            os.environ["SVRF_WS_GRID"] = "10"
            doc = ws.validate("root")
            self.assertFalse(doc.valid)
            self.assertEqual([d.code for d in doc.diagnostics], ["semantic.size.precision"])

    def test_missing_virtual_include_never_reads_an_existing_disk_file(self):
        disk_file = Path(__file__).resolve().as_posix()
        ws = Workspace({"root": f'INCLUDE "{disk_file}"\nLAYER A 1\n'})
        doc = ws.validate("root")
        self.assertFalse(doc.valid)
        self.assertEqual([d.code for d in doc.diagnostics], ["validation.include.missing_file"])
