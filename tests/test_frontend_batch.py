"""File discovery and ordered failures in the native batch frontend."""

import os
from pathlib import Path, PurePath
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import svrf


class FileName(os.PathLike):
    def __init__(self, path):
        self.path = path

    def __fspath__(self):
        return os.fspath(self.path)

    def __str__(self):
        return "display name"


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Requires the shared SVRF runtime")
class FrontendBatchTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def deck(self, name, source=b"LAYER M 1\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(source)
        return path

    def test_single_pathlike_uses_filesystem_name_and_stays_isolated(self):
        main = self.deck("deck", b"INCLUDE parts\nR { COPY M }\n")
        self.deck("parts")
        for name in (FileName(main), PurePath(main), os.fsencode(main)):
            direct = svrf.validate_file(name)
            self.assertEqual(direct.root.origin.filename, str(main))
            self.assertFalse(direct.nodes("LayerDef"))
            for workers in (1, 3):
                (path, doc), = svrf.validate_files(name, workers=workers)
                self.assertEqual(path, main)
                self.assertEqual(doc.root.origin.filename, str(main))
                self.assertEqual(doc.raw, direct.raw)
                self.assertFalse(doc.nodes("LayerDef"))
        expanded = svrf.validate(main.read_bytes(), filename=FileName(main),
                                 run_directory=FileName(self.root), follow_includes=True)
        self.assertTrue(expanded.valid)
        self.assertEqual(len(expanded.nodes("LayerDef")), 1)

    def test_directory_matches_global_path_order(self):
        files = [self.deck(name) for name in (
            "z", "a.15a", "a/z", "a/b.13a", "a/b/c", ".hidden", ".dir/plain", "a/.file",
        )]
        for workers in (1, 3):
            results = svrf.validate_files(FileName(self.root), workers=workers)
            self.assertEqual([path for path, _ in results], sorted(files))

    def test_directory_links_are_not_traversed_but_file_links_are_read(self):
        target = self.deck("outside/deck")
        root = self.root / "batch"
        root.mkdir()
        try:
            (root / "directory").symlink_to(target.parent, target_is_directory=True)
            (root / "file").symlink_to(target)
        except (NotImplementedError, OSError):
            self.skipTest("Symlink creation unavailable")
        (path, doc), = svrf.validate_files(root, workers=2)
        self.assertEqual(path, root / "file")
        self.assertEqual(doc.raw, target.read_bytes())
        self.assertEqual(list(svrf.validate_files(root / "directory")), [])

    def test_link_classification_without_symlink_privileges(self):
        directory = self.deck("directory/child").parent
        file = self.deck("file")
        lstat = Path.lstat

        def link_info(path):
            if path in (directory, file):
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            return lstat(path)

        with patch.object(Path, "lstat", link_info):
            (path, doc), = svrf.validate_files(self.root, workers=2)
            self.assertEqual(path, file)
            self.assertTrue(doc.valid)
            self.assertEqual(list(svrf.validate_files(directory)), [])

    def test_scan_failure_follows_earlier_files(self):
        first = self.deck("a")
        blocked = self.deck("b/deck").parent
        self.deck("c")
        scan = os.scandir

        def guarded(path):
            if Path(path) == blocked:
                raise PermissionError("blocked directory")
            return scan(path)

        for workers in (1, 3):
            with patch("os.scandir", guarded):
                results = svrf.validate_files(self.root, workers=workers)
                self.assertEqual(next(results)[0], first)
                with self.assertRaisesRegex(PermissionError, "blocked directory"):
                    next(results)

    def test_initial_prefetch_does_not_mask_earlier_read_error(self):
        first = self.deck("deck")

        def paths():
            yield first
            yield self.root / "missing"
            raise RuntimeError("later enumeration error")

        for workers in (1, 3):
            results = svrf.validate_files(paths(), workers=workers)
            self.assertEqual(next(results)[0], first)
            with self.assertRaises(FileNotFoundError):
                next(results)

    def test_refill_is_bounded_and_drains_before_iterator_error(self):
        files = [self.deck(name) for name in ("c", "b", "a")]
        consumed = []

        def paths():
            for path in files:
                consumed.append(path)
                yield path
            raise RuntimeError("enumeration failed")

        results = svrf.validate_files(paths(), workers=2)
        self.assertEqual(next(results)[0], files[0])
        self.assertEqual(consumed, files[:2])
        self.assertEqual(next(results)[0], files[1])
        self.assertEqual(next(results)[0], files[2])
        with self.assertRaisesRegex(RuntimeError, "enumeration failed"):
            next(results)
