"""Complete local source-input, layout-rename and LVS supply examples."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import RUN_CONTROL_EXAMPLES, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceRunControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.examples = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=RUN_CONTROL_EXAMPLES))

    def rows(self, title):
        src, = self.examples[title]
        tree, _ = self.trees(src)
        self.check(src)
        rows = []
        for line in re.finditer(r"(?m)^[^\r\n]+", src):
            words = []
            for word in re.finditer(r'"([^"]*)"|(//.*)|(\S+)', line[0]):
                if word[2] is not None:
                    break
                words.append(word)
            if words:
                rows.append((words, line.start()))
        self.assertEqual(len(tree.statements), len(rows))
        for node, (words, base) in zip(tree.statements, rows):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual((node.start_offset, node.end_offset),
                             (base + words[0].start(), base + words[-1].end()))
            yield node, words, base

    def test_source_database_fields(self):
        for title in ("SOURCE PATH", "SOURCE SYSTEM"):
            with self.subTest(title=title):
                heads = []
                for n, words, base in self.rows(title):
                    first, key, field = words
                    heads.append(key[0].upper())
                    self.assertEqual(n.keywords[:2], [first[0].upper(), heads[-1]])
                    if heads[-1] == "SYSTEM":
                        self.assertEqual(n.keywords[2:] + n.arguments, [field[0].upper()])
                    elif heads[-1] == "PATH":
                        path, = n.arguments
                        self.assertIsInstance(path, QuotedScalar)
                        self.assertEqual(str(path), field[1])
                        site = n.argument_site(0)
                        self.assertEqual((site.start_offset, site.end_offset),
                                         (base + field.start(), base + field.end()))
                    else:
                        cell, = n.arguments
                        self.assertIsInstance(cell, ast.StringLiteral)
                        self.assertEqual((cell.value, cell.start_offset, cell.end_offset),
                                         (field[1], base + field.start(), base + field.end()))
                self.assertEqual(heads, ["SYSTEM", "PATH", "PRIMARY"])

    def test_layout_rename_uses_each_input_path(self):
        for title in ("LAYOUT RENAME CLONE", "LAYOUT RENAME ICV"):
            with self.subTest(title=title):
                (paths, words, base), (rename, setting, _) = self.rows(title)
                self.assertEqual(paths.keywords, ["LAYOUT", "PATH"])
                self.assertEqual(len(paths.arguments), 2)
                self.assertEqual(len(paths.arguments), len(words) - 2)
                for path, word in zip(paths.arguments, words[2:]):
                    self.assertIsInstance(path, ast.LayoutInputFile)
                    self.assertIsInstance(path.path, ast.TraceName)
                    self.assertEqual((path.path.name, path.options), (word[0], []))
                    span = base + word.start(), base + word.end()
                    self.assertEqual((path.start_offset, path.end_offset), span)
                    self.assertEqual((path.path.start_offset, path.path.end_offset), span)
                self.assertEqual(rename.keywords, title.split())
                self.assertEqual(rename.keywords + rename.arguments, [w[0].upper() for w in setting])

    def test_lvs_supply_names_and_abort_switches(self):
        for title in ("LVS ABORT ON SUPPLY ERROR", "LVS ABORT ON SUPPLY SHORT"):
            with self.subTest(title=title):
                heads = []
                supplies = []
                for n, words, base in self.rows(title):
                    tokens = [w[0].upper() for w in words]
                    if tokens[1] in {"POWER", "GROUND"}:
                        supplies.append(tokens[1])
                        self.assertEqual(n.keywords, tokens[:3])
                        for field, word in zip(n.arguments, words[3:], strict=True):
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual((field.name, field.start_offset, field.end_offset),
                                             (word[0], base + word.start(), base + word.end()))
                    else:
                        self.assertEqual(n.keywords + n.arguments, tokens)
                        self.assertIn(tokens[-1], ("YES", "NO"))
                        heads.append(" ".join(tokens[:-1]))
                self.assertEqual(heads[-1], title)
                self.assertCountEqual(supplies, ["POWER", "GROUND"])
