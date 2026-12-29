"""End-to-end checks for the shared C runtime, not a second parser binding."""

from concurrent.futures import ThreadPoolExecutor
from copy import copy, deepcopy
from decimal import Decimal, InvalidOperation, localcontext
import gc
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest
from unittest.mock import patch
import weakref

import svrf
from svrf import _ffi
from svrf_parser import validate_svrf


DECK = "LAYER M 1\r\nGap { EXT M < 0.20 }\nKeep { COPY M }\n"


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Run the frontend CTest with the shared runtime")
class FrontendTests(unittest.TestCase):
    def test_abi_and_read_only_views(self):
        self.assertFalse(_ffi.library().svrf_abi_compatible(1, 0, 0, 0, 0))
        doc = svrf.parse(DECK)
        self.assertIs(doc.status, svrf.Status.OK)
        self.assertIsNone(doc.valid)
        self.assertEqual(doc.text, DECK)
        self.assertEqual(doc.root.kind, "Program")
        self.assertEqual(len(doc.root["statements"]), 3)
        self.assertEqual(doc.root["statements"][-1]["name"], "KEEP")
        self.assertEqual(doc.nodes("NumberLiteral")[0]["value"], Decimal("0.20"))
        self.assertEqual(doc.rules[0].source, "Gap { EXT M < 0.20 }")
        self.assertIsNone(doc.rules[0]["comments"])
        self.assertEqual(len(doc.nodes("ErrorNode")), 0)
        with self.assertRaises(KeyError):
            doc.nodes("NotANode")
        with self.assertRaises(KeyError):
            doc.root["bogus"]
        with self.assertRaises(IndexError):
            doc.rules[-3]
        with self.assertRaises(TypeError):
            doc.rules[0]["name"] = "Oops"
        self.assertIs(copy(doc), doc)
        self.assertIs(deepcopy(doc), doc)

    def test_code_points_bytes_and_crlf(self):
        text = "// \u4e2d\u6587\n" + DECK
        node = svrf.validate(text.encode()).rules[0]
        start = node.span.begin
        self.assertEqual(start.offset, text.index("Gap"))
        self.assertEqual(start.byte, text.encode().index(b"Gap"))
        self.assertEqual((start.line, start.column), (3, 1))
        self.assertEqual(node.origin.span, node.span)
        self.assertEqual(node.source, text[start.offset:node.span.end.offset])

    def test_immutable_view_identity(self):
        doc = svrf.parse(DECK)
        rules = doc.rules
        rule = rules[0]
        for view in (rules, rule, rule["body"]):
            self.assertIs(view, copy(view))
            self.assertIs(view, deepcopy(view))
        self.assertEqual(rule, doc.rules[0])
        self.assertNotEqual(rule, doc.rules[1])
        self.assertNotEqual(rule, svrf.parse(DECK).rules[0])

    def test_finalized_views_refuse_native_reads(self):
        doc = svrf.parse(DECK)
        rules = doc.rules
        rule = rules[0]
        doc._release()
        for read in (lambda: rule.source, lambda: rules[0], lambda: doc.root,
                     lambda: doc.rules, lambda: doc._ptr):
            with self.assertRaises(ReferenceError):
                read()

    def test_out_of_range_literal_does_not_change_decimal_flags(self):
        literal = "1e99999999999999999999999"
        node = svrf.parse("X = SIZE M BY " + literal).nodes("NumberLiteral")[0]
        with localcontext() as ctx:
            ctx.clear_flags()
            ctx.traps[InvalidOperation] = False
            self.assertEqual(node["value"], literal)
            self.assertFalse(ctx.flags[InvalidOperation])

    def test_source_subclasses_cannot_override_the_native_buffer(self):
        class BadLength(bytes):
            def __len__(self):
                raise AssertionError("Native length must come from the buffer")

        class BadEncoding(str):
            def encode(self, *args, **kwargs):
                return b"#ENDIF"

        for source in (BadLength(DECK.encode()), BadEncoding(DECK)):
            for read in (svrf.parse, svrf.validate, svrf.Session().snapshot):
                with self.subTest(source=type(source).__name__, read=read.__name__):
                    doc = read(source)
                    self.assertIs(doc.status, svrf.Status.OK)
                    self.assertEqual(doc.raw, DECK.encode())

    def test_snapshot_pins_previous_document_during_reentry(self):
        session = svrf.Session()
        previous = weakref.ref(session.snapshot(DECK))
        lib = _ffi.library()
        validate = lib.svrf_validate_incremental

        def reenter(ptr, *args):
            session.clear()
            gc.collect()
            self.assertIsNotNone(previous())
            self.assertEqual(ptr, previous()._ptr)
            return validate(ptr, *args)

        with patch.object(lib, "svrf_validate_incremental", reenter):
            updated = session.snapshot(DECK.replace("0.20", "0.25"))
        self.assertEqual(updated.reused_rules, 1)

    def test_failed_edit_preserves_non_utf8_snapshot(self):
        session = svrf.Session()
        raw = b'LAYER A 1\nLAYOUT PATH "a\xffb"'
        original = session.snapshot(raw)
        self.assertTrue(original.valid)
        with self.assertRaises(UnicodeDecodeError):
            session.apply_edit(0, 0, "")
        self.assertIs(session._current, original)
        self.assertEqual(original.raw, raw)
        self.assertEqual(original.root.span.end.byte, len(raw))

    def test_split_keywords_is_opt_in_and_grows_past_eight_hits(self):
        head = "NOT\r\n  INSIDE"
        source = "// \u4e2d\r\nLAYER A 1\r\nLAYER B 2\r\n"
        expected = []
        for i in range(11):
            source += f"Out{i} = A "
            start = len(source)
            source += head
            expected.append((start, len(source)))
            source += " B\r\n"
        doc = svrf.validate(source)
        self.assertTrue(doc.valid)
        self.assertEqual(doc.diagnostics, ())
        spans = doc.split_keywords()
        self.assertEqual([(s.begin.offset, s.end.offset) for s in spans], expected)
        self.assertEqual([(s.begin.byte, s.end.byte) for s in spans],
                         [(len(source[:a].encode()), len(source[:b].encode())) for a, b in expected])
        self.assertEqual(doc.split_keywords(), spans)
        self.assertEqual(doc.diagnostics, ())

    def test_syntax_and_semantic_diagnostics(self):
        for src in ("#ENDIF\n", "X = COPY Missing", "LAYER A 1\nR { COPY A }", ""):
            for strict in (False, True):
                with self.subTest(src=src, strict=strict):
                    doc = svrf.validate(src, strict=strict)
                    oracle = validate_svrf(src, strict=strict, follow_includes=False, classify_external=False)
                    self.assertEqual(doc.valid, oracle.valid)
                    self.assertEqual(
                        [(d.code, d.severity, d.span.begin.offset, d.span.end.offset) for d in doc.diagnostics],
                        [(d.code, d.severity, d.start_offset, d.end_offset) for d in oracle.diagnostics],
                    )
        self.assertIs(svrf.parse(b"\x00").status, svrf.Status.LEX_ERROR)
        self.assertFalse(svrf.validate("LAYER M 1\n\x00").valid)
        self.assertIs(svrf.validate("#ENDIF").status, svrf.Status.PARSE_ERROR)
        mixed = svrf.validate("#ENDIF", strict=False)
        self.assertEqual(mixed.emitted[0].code, "parser.preprocessor.unexpected_terminator")
        self.assertEqual(mixed.diagnostics[0].code, "semantic.error_node")
        self.assertEqual(svrf.parse("#ENDIF", strict=False).nodes("ErrorNode")[0].source, "#ENDIF")

    def test_follow_includes_requires_a_real_filename_or_run_directory(self):
        source = "INCLUDE parts\nR { COPY M }\n"
        for name in (None, "", "<input>", "<memory>"):
            with self.subTest(filename=name), self.assertRaises(ValueError):
                svrf.validate(source, filename=name, follow_includes=True)
        with TemporaryDirectory() as temp:
            (Path(temp) / "parts").write_bytes(b"LAYER M 1\n")
            doc = svrf.validate(source, filename="<input>", follow_includes=True, run_directory=temp)
            self.assertTrue(doc.valid)
            self.assertEqual(len(doc.nodes("LayerDef")), 1)

    def test_include_origin_is_preserved_but_not_printed(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            (base / "parts").write_bytes(b"LAYER M 1\nX = COPY Unknown\n")
            main = base / "input.15a"
            main.write_bytes(b'INCLUDE "parts"\nR { COPY M }\n')
            isolated = svrf.validate_file(main)
            self.assertFalse(isolated.nodes("LayerDef"))
            doc = svrf.validate_file(main, run_directory=base, follow_includes=True)
            self.assertEqual(Path(doc.nodes("LayerDef")[0].origin.filename).name, "parts")
            error, = doc.diagnostics
            self.assertEqual(Path(error.origin.filename).name, "parts")
            self.assertEqual(error.origin.span.begin.line, 2)
            self.assertNotIn(temp, repr(error))
            self.assertTrue(error.origin.include_stack)

    def test_nested_node_alone_retains_its_document(self):
        doc = svrf.parse(DECK)
        owner = weakref.ref(doc)
        node = doc.root["statements"][1]
        del doc
        gc.collect()
        self.assertIsNotNone(owner())
        self.assertEqual(node.source, "Gap { EXT M < 0.20 }")
        del node
        gc.collect()
        self.assertIsNone(owner())

    def test_live_node_survives_until_early_atexit_handler(self):
        script = dedent("""
            import atexit

            @atexit.register
            def check():
                print("released" if released else node.source)

            import svrf
            from svrf import _ffi

            # Observe any premature release without risking a stale pointer read.
            released = []
            _ffi.library().svrf_free = released.append
            node = svrf.parse("R { COPY A }").rules[0]
        """)
        result = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "R { COPY A }", result.stderr)

    def test_independent_snapshot_lifetimes(self):
        session = svrf.Session()
        first = session.snapshot(DECK)
        old = first.rules[0]
        del first
        src = DECK
        for i in range(40):
            at = src.index(".") + 1
            src = src[:at] + str(30 + i) + src[at+2:]
            current = session.apply_edit(at, at + 2, str(30 + i))
            self.assertEqual(current.reused_rules, 1)
            self.assertEqual(current.text, src)
            self.assertTrue(current.valid)
        nodes = current.rules
        del current
        session.clear()
        gc.collect()
        self.assertIn("0.20", old.source)
        self.assertIn("0.69", nodes[0].source)
        self.assertEqual(nodes[1]["name"], "KEEP")
        with self.assertRaises(ValueError):
            session.apply_edit(0, 1, "")

    def test_arbitrary_edits_match_a_new_document(self):
        session = svrf.Session()
        prefix = "// \u00e9\n"
        src = prefix + DECK
        session.snapshot(src)
        for text, replacement in (("20", "25"), ("25", "205"), ("LAYER M", "LAYER N"),
                                  ("N 1", "M 1"), ("COPY", "COPY Missing\n COPY")):
            at = src.index(text)
            src = src[:at] + replacement + src[at + len(text):]
            actual = session.apply_edit(at, at + len(text), replacement)
            expected = svrf.validate(src)
            self.assertEqual(actual.text, src)
            self.assertEqual(actual.valid, expected.valid)
            self.assertEqual(actual.diagnostics, expected.diagnostics)
            self.assertEqual([(n.source, n.span) for n in actual.rules],
                             [(n.source, n.span) for n in expected.rules])
        with self.assertRaises(ValueError):
            session.apply_edit(-1, 0, "")

    def test_query_index_is_safe_to_share(self):
        doc = svrf.validate("LAYER M 1\n" + "".join(f"R{i} {{ COPY M }}\n" for i in range(150)))
        with ThreadPoolExecutor(6) as pool:
            names = list(pool.map(lambda i: doc.rules[i]["name"], range(150)))
        self.assertEqual(names, [f"R{i}" for i in range(150)])

    def test_bounded_parallel_files_without_extension_filters(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sub").mkdir()
            files = [root / name for name in ("a.15a", "sub/b.13a", "deck", ".hidden")]
            for i, path in enumerate(files):
                path.write_bytes(DECK.encode() if i != 1 else b"X = COPY Absent")
            self.assertEqual([p for p, _ in svrf.validate_files(root, workers=2)], sorted(files))
            self.assertEqual([r.valid for _, r in svrf.validate_files(files, workers=3)],
                             [True, False, True, True])
            self.assertEqual(len(list(svrf.validate_files(files[0]))), 1)
            self.assertEqual(svrf.parse_file(files[0]).text, DECK)
            with self.assertRaises(FileNotFoundError):
                list(svrf.validate_files(root / "missing", workers=2))
            with self.assertRaises(ValueError):
                list(svrf.validate_files(files, workers=0))
