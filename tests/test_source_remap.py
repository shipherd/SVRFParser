"""Physical INCLUDE locations and logical TVF payloads after source remapping."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import validate_svrf_file


class SourceRemapTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "root"
        self.middle = self.base / "middle"
        self.leaf = self.base / "leaf"

    def validate(self, strict=True):
        return validate_svrf_file(self.root, strict=strict, run_directory=self.base,
                                  classify_external=False)

    def native(self, *flags, rc=0):
        proc = subprocess.run([os.environ["SVRF_NATIVE_EXE"], "--strict", "--validate",
                               "--no-classify-external", "--run-directory", str(self.base),
                               *flags, str(self.root)], capture_output=True, timeout=25)
        self.assertEqual(proc.returncode, rc, proc.stderr)
        return json.loads(proc.stdout)

    def test_split_protected_content_excludes_intervening_tcl(self):
        self.root.write_bytes(b"INCLUDE middle\r\n")
        self.leaf.write_bytes(b"LAYER C 3")
        for head in ("#ENCRYPT", "#DECRYPT"):
            for gap in ("; ", "\r\n#ENDCRYPT | \u03bc\r\n"):
                with self.subTest(head=head, gap=gap):
                    payload = "LAYER A 1\r\nINCLUDE leaf"
                    physical = head + "\r\n" + payload + "}" + gap + "tvf::VERBATIM {#ENDCRYPT"
                    script = "#!tvf\r\ntvf::VERBATIM {" + physical + "}"
                    self.middle.write_bytes(script.encode())
                    result = self.validate()
                    self.assertTrue(result.valid, result.diagnostics)
                    block, = result.program.statements[0].body
                    self.assertEqual((block.content, block.source_text), (payload, physical))
                    self.assertEqual(script[block.start_offset:block.end_offset], physical)
                    self.assertEqual((block.filename, block.include_stack), (str(self.middle), (str(self.root),)))
                    first, child = block.body
                    self.assertEqual((first.name, child.name, child.filename), ("A", "C", str(self.leaf)))
                    self.assertEqual(child.include_stack, (str(self.root), str(self.middle)))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        wrapper, = self.native("--ast", "--spans")["statements"]
                        native, = wrapper["body"]
                        aggregate = script.replace("INCLUDE leaf", "LAYER C 3\n") + "\n"
                        self.assertEqual(wrapper["content"], aggregate)
                        span = native["span"]
                        begin, end = aggregate.index(head), aggregate.rindex("}")
                        self.assertEqual((span["start_offset"], span["end_offset"]), (begin, end))
                        self.assertEqual((span["start_byte"], span["end_byte"]),
                                         (len(aggregate[:begin].encode()), len(aggregate[:end].encode())))
                        self.assertEqual([n["name"] for n in native["body"]], [first.name, child.name])
                        self.assertEqual(native["content"], block.content)

    def test_nested_errors_do_not_quote_aggregate_or_argument_coordinates(self):
        self.root.write_bytes(b"// header\r\nINCLUDE middle\r\n")
        self.middle.write_bytes(b"// comment\r\nINCLUDE leaf\r\n")
        for text, code, message, col, start, end in (
            ("X = |", "lexer_error", "Unexpected character", 5, 4, 5),
            ("X = (A", "parse_error", "Expected )", 7, 6, 6),
            ('  INCLUDE "bad" |\nLAYER B 2', "include.invalid_syntax", "Unexpected character", 3, 2, 18),
        ):
            with self.subTest(code=code):
                self.leaf.write_bytes(text.encode())
                issue, = self.validate().errors
                self.assertEqual((issue.code, issue.filename), ("validation." + code, str(self.leaf)))
                self.assertEqual(issue.include_stack, (str(self.root), str(self.middle)))
                self.assertEqual((issue.line, issue.col, issue.start_offset, issue.end_offset), (1, col, start, end))
                self.assertIn(message, issue.message)
                self.assertNotRegex(issue.message, r"\bL\d+:\d+:")
                if os.getenv("SVRF_NATIVE_EXE"):
                    native, = self.native("--diagnostics", "--origins", rc=1)
                    for key in ("code", "line", "col", "end_line", "end_col", "start_offset", "end_offset"):
                        self.assertEqual(native[key], getattr(issue, key))
                    self.assertEqual(Path(native["filename"]).resolve(), self.leaf)
                    self.assertEqual([Path(p).resolve() for p in native["include_stack"]], [self.root, self.middle])
