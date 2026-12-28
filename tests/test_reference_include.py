"""Check INCLUDE syntax in place; only synthetic decks may read include targets."""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from svrf_parser import ast, validate_svrf_file
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import chapter_blocks, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceInclude(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(cls.root, titles={"INCLUDE"}))
        cls.blocks = pages["INCLUDE"]

    def native(self, src, *flags, rc=0):
        if "--no-includes" not in flags:
            flags = (*flags, "--no-includes")
        return super().native(src, *flags, rc=rc)

    def check_include(self, src, argument, *, embedded=False):
        match, = re.finditer(rf"^INCLUDE[ \t]+{argument}$", src, re.I | re.M)
        line = src.count("\n", 0, match.start()) + 1
        tree, roots = self.trees(src)
        node, = (n for n in tree.walk() if isinstance(n, ast.Include))
        self.assertTrue(node.source_text == match[0])
        for root in roots:
            item, = (n for n in descendants(root) if n["type"] == "Include")
            self.assertTrue(item["path"] == match[1])
            self.assertIs(item["embedded"], embedded)
            self.assertIs(item["preprocessor"], False)
            self.assertEqual(offsets(item), match.span())
            site = item.get("span", item)
            self.assertEqual((site["line"], site["col"], site["end_line"], site["end_col"]),
                             (line, 1, line, len(match[0]) + 1))
        self.check(src)
        return tree, node

    def test_absolute_and_environment_paths(self):
        absolute, variable, prefix = self.blocks[:3]
        _, first = self.check_include(absolute, r'"(/[^"\n]+)"')
        _, second = self.check_include(variable, r'"(\$\w+/[^"\n]+)"')
        # Block 3 is the shell variable's value, not a rule file.
        self.assertTrue(first.path == prefix + second.path[second.path.index("/"):])

    def test_embedded_database_filename(self):
        src = self.blocks[3]
        tree, node = self.check_include(src, r"([\w.-]+)", embedded=True)
        database, = tree.statements
        self.assertIsInstance(database, ast.Directive)
        self.assertEqual(database.keywords, ["DRC", "RESULTS", "DATABASE"])
        argument, = database.arguments
        self.assertIs(argument, node)
        self.assertEqual((database.start_offset, database.end_offset), (0, len(src)))

    def test_embedded_cell_list(self):
        # Block 5 is data for the VARIABLE in block 6, not standalone SVRF.
        data, src = self.blocks[4:]
        self.assertTrue(re.fullmatch(r'"[^"\n]+"(?:\n"[^"\n]+"){2}', data))
        tree, node = self.check_include(src, r"([\w.-]+)", embedded=True)
        variable, assignment = tree.statements
        self.assertIsInstance(variable, ast.VariableDef)
        self.assertFalse(variable.environment)
        value, = variable.values
        self.assertIs(value, node)
        self.assertEqual((variable.start_offset, variable.end_offset), (0, node.end_offset))
        name = src.splitlines()[0].split()[1]
        self.assertTrue(variable.name == name.upper())
        self.assertIsInstance(assignment, ast.LayerAssignment)
        self.assertIsInstance(assignment.expression, ast.DRCOp)
        self.assertEqual(assignment.expression.op, "EXTENT CELL")
        ref, = assignment.expression.operands
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertTrue(ref.name == name)
        self.assertEqual((ref.start_offset, ref.end_offset), (src.rindex(name), len(src)))

    def test_bare_filename(self):
        src = chapter_blocks(self.root, "SVRF Rule File Format")[6]
        self.check_include(src, r"([\w.-]+)")

    def test_environment_defaults(self):
        for title, count in (("#PRAGMA ENV", 4), ("#PRAGMA DEFENV", 2)):
            blocks = chapter_blocks(self.root, title)
            self.assertEqual(len(blocks), count)
            for index, src in enumerate(blocks, 1):
                with self.subTest(chapter=title, block=index):
                    tree, node = self.check_include(src, r"(\$\w+/\S+)")
                    if index == 1:
                        self.assertEqual(tree.statements, [node])
                        continue
                    pragma, include = tree.statements
                    self.assertIs(include, node)
                    self.assertIsInstance(pragma, ast.Directive)
                    self.assertEqual(pragma.keywords, title.split())
                    line = src.splitlines()[0]
                    default = re.fullmatch(r'#PRAGMA (?:DEF)?ENV\s+(\w+)\s+"([^"]*)"', line)
                    self.assertIsNotNone(default)
                    self.assertTrue(pragma.arguments == list(default.groups()))
                    self.assertTrue(node.path.startswith("$" + default[1] + "/"))
                    self.assertEqual((pragma.start_offset, pragma.end_offset), (0, len(line)))


class IncludeResolution(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.entry = self.base / "job" / "deck"
        self.entry.parent.mkdir()
        self.rules = self.base / "rules"
        self.rules.mkdir()

    def check_deck(self, src, *, error=None, commented=True):
        self.entry.write_bytes(src.encode())

        def check_issues(issues):
            want = []
            if error:
                code, origin, stack, site = error
                want.append(("validation.include." + code, "error", *site))
            self.assertEqual([(d["code"], d["severity"], d["line"], d["col"], *offsets(d))
                              for d in issues], want)
            if error:
                issue, = issues
                self.assertTrue(Path(issue["filename"]) == origin)
                self.assertTrue(list(map(Path, issue["include_stack"])) == stack)

        result = validate_svrf_file(self.entry, strict=True, run_directory=self.base,
                                    include_in_block_comments=commented)
        check_issues([d.to_dict() for d in result.diagnostics])
        if exe := os.getenv("SVRF_NATIVE_EXE"):
            args = [Path(exe).resolve(), "--strict", "--validate", "--diagnostics", "--origins",
                    "--run-directory", str(self.base)]
            if not commented:
                args.append("--ignore-commented-includes")
            # On Windows, inheriting the CRT environment can drop empty variables.
            run = subprocess.run([*args, self.entry], cwd=self.entry.parent, env=os.environ,
                                 capture_output=True, timeout=25)
            self.assertEqual(run.returncode, int(bool(error)))
            check_issues(json.loads(run.stdout))

    def test_net_selection_is_not_a_file_include(self):
        (self.base / "Rail").write_bytes(b"INCLUDE missing")
        (self.base / "defs").write_bytes(b"LAYER drawn 17")
        for prefix in ("PEX EXTRACT", "pex\nextract // next", "PEX /* gap */\nEXTRACT\n/* a\nb */"):
            for keyword in ("INCLUDE", "#INCLUDE"):
                with self.subTest(prefix=prefix, keyword=keyword):
                    self.check_deck(prefix + '\nINCLUDE "Rail"\n' + keyword + ' defs\nR { COPY drawn }')

    def test_nested_fragments_use_the_run_directory(self):
        (self.rules / "first part").write_bytes(b"LAYER drawn\nINCLUDE ./number")
        (self.base / "number").write_bytes(b"17")
        for other in (self.entry.parent, self.rules):
            (other / "number").write_bytes(b"INCLUDE missing")
        self.check_deck('INCLUDE "rules/first part"\ncopy_check { COPY drawn }\n')

    def test_environment_precedes_pragma_defaults(self):
        (self.rules / "active").write_bytes(b"LAYER drawn 17")
        key = "SVRF_TestIncludeRoot"
        for kind in ("ENV", "DEFENV"):
            with self.subTest(pragma=kind), patch.dict(os.environ):
                os.environ.pop(key, None)
                body = f'INCLUDE "${key}/active"\ncopy_check {{ COPY drawn }}\n'
                self.check_deck(f'#PRAGMA {kind} {key} "rules"\n' + body)
                os.environ[key] = "rules"
                self.check_deck(f'#PRAGMA {kind} {key} "absent"\n' + body)

    def test_only_defenv_replaces_an_empty_value(self):
        (self.rules / "active").write_bytes(b"LAYER plain 1")
        (self.rules / "child").mkdir()
        (self.rules / "child" / "active").write_bytes(b"LAYER fallback 1")
        key = "SVRF_TestIncludeRoot"
        with patch.dict(os.environ, {key: ""}):
            for kind, layer in (("ENV", "plain"), ("DEFENV", "fallback")):
                with self.subTest(pragma=kind):
                    self.check_deck(f'#PRAGMA {kind} {key} "child"\n'
                                    f'INCLUDE "rules/${key}/active"\n'
                                    f'copy_check {{ COPY {layer} }}\n')

    def test_embedded_includes_are_not_opened_as_decks(self):
        (self.rules / "data").write_bytes(b"INCLUDE missing")
        self.check_deck('DRC RESULTS DATABASE\nINCLUDE "rules/data"\n'
                        'VARIABLE selected\nINCLUDE "rules/data"\n'
                        'boxes = EXTENT CELL selected\n')

    def test_relative_include_of_entry_reports_cycle_at_root(self):
        prefix = "LAYER drawn 17\n"
        src = prefix + "INCLUDE job/deck\n"
        self.check_deck(src, error=("cycle", self.entry, [], (2, 1, len(prefix), len(src))))

    def test_nested_resolution_errors_keep_the_call_site(self):
        branch = self.rules / "branch"
        prefix = "// branch\r\n"
        with patch.dict(os.environ):
            os.environ.pop("SVRF_TestMissingRoot", None)
            for target, code in (
                ("absent", "missing_file"),
                ("rules", "missing_file"),
                ("$SVRF_TestMissingRoot/leaf", "unresolved_variable"),
                ("rules/../rules/branch", "cycle"),
                ("two names", "invalid_syntax"),
                ('"part\x00name"', "invalid_path"),
                ('"${BAD\x00NAME}"', "invalid_path"),
            ):
                with self.subTest(case=code, directory=target == "rules"):
                    child = prefix + "INCLUDE " + target
                    branch.write_bytes(child.encode())
                    site = (2, 1, len(prefix), len(child))
                    self.check_deck("LAYER drawn 17\nINCLUDE rules/branch\n",
                                    error=(code, branch, [self.entry], site))

    def test_malformed_directive_uses_the_keyword_to_end_of_line(self):
        prefix = "LAYER M 1\r\n\t  "
        for ending in ("\n", "\r", "\r\n", ""):
            for row in ("INCLUDE x y", '#INCLUDE ""', 'INCLUDE "unterminated', "INCLUDE"):
                with self.subTest(row=row, ending=ending):
                    src = prefix + row + ending
                    site = (2, 4, len(prefix), len(src))
                    self.check_deck(src, error=("invalid_syntax", self.entry, [], site))

    def test_block_comment_lookup_precedes_comment_removal(self):
        prefix = "/*\n"
        src = prefix + "INCLUDE absent\n*/\n// INCLUDE absent\nLAYER drawn 17\n"
        site = (2, 1, len(prefix), src.index("*/"))
        self.check_deck(src, error=("missing_file", self.entry, [], site))
        self.check_deck(src, commented=False)
