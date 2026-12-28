"""Static include discovery and physical replacement, with no filesystem reader."""

import unittest
from unittest.mock import patch

from svrf_parser import include_resolver as resolver
from svrf_parser import parse


def script(*parts, sep="; ", tail=""):
    return "#!tvf\n" + sep.join("tvf::VERBATIM {" + part + "}" for part in parts) + tail


class TvfIncludeBoundaries(unittest.TestCase):
    def expand(self, text, children=None, **options):
        calls = []
        children = {} if children is None else children

        def resolve(node, _filename, _directory, defaults):
            calls.append((node, defaults.copy()))
            return node.path, []

        with (patch.object(resolver, "Path", side_effect=lambda name: name),
              patch.object(resolver, "resolve_include_path", side_effect=resolve),
              patch.object(resolver, "read_source_text", side_effect=children.__getitem__),
              patch.object(resolver, "os") as system):
            system.environ = {}
            system.stat.side_effect = FileNotFoundError
            result = resolver.expand_includes(text, "<input>", **options)
        self.assertEqual(result.diagnostics, [])
        return result.source_map, calls

    def test_payload_starts_and_replacement_limits(self):
        for nl in ("", "\r", "\n", "\r\n"):
            for space in ("", " ", "\t", "\f \t"):
                with self.subTest(nl=nl, space=space):
                    line = space + 'INCLUDE "a"' + nl
                    text = script("", line, "", "#INCLUDE b", sep="; # \u03bc\n::")
                    mapping, calls = self.expand(text, {"a": "LAYER A 1", "b": "LAYER B 2\n"})
                    first, second = (node for node, _ in calls)
                    self.assertEqual((first.preprocessor, second.preprocessor), (False, True))
                    self.assertEqual((first.start_offset, first.end_offset, first.source_text),
                                     (text.index("INCLUDE"), text.index(line) + len(line), line))
                    self.assertEqual((first.line, first.col), (3, 18 + len(space)))
                    self.assertEqual(text[second.start_offset:second.end_offset], "#INCLUDE b")
                    self.assertEqual(mapping.text, script("", "LAYER A 1\n", "", "LAYER B 2\n",
                                                         sep="; # \u03bc\n::"))
                    body = parse(mapping.text, strict=True).statements[0].body
                    self.assertEqual([layer.name for layer in body], ["A", "B"])

    def test_only_static_prefix_can_contribute(self):
        for boundary in ("set x 1", "tvf::VERBATIM $x", 'tvf::VERBATIM "x"',
                         "tvf::VERBATIM {\nINCLUDE hidden\n} extra", "tvf::VERBATIM {",
                         "tvf::VERBATIM {x\\\r\n y}", "# continued\\"):
            with self.subTest(boundary=boundary):
                tail = "\n" + boundary + "\ntvf::VERBATIM {\nINCLUDE hidden\n}"
                text = script("INCLUDE a", tail=tail)
                mapping, calls = self.expand(text, {"a": "LAYER A 1"})
                self.assertEqual([node.path for node, _ in calls], ["a"])
                self.assertEqual(mapping.text, script("LAYER A 1\n", tail=tail))
                opaque, calls = self.expand("#!tvf\n" + tail)
                self.assertEqual((opaque.text, calls), ("#!tvf\n" + tail, []))

    def test_split_function_hides_includes_and_conditionals(self):
        for nl in ("\n", "\r", "\r\n"):
            for comments in (True, False):
                with self.subTest(nl=nl, comments=comments):
                    text = script("#PRAGMA ENV K outer", "TVF", 'FUNCTION EDGE "f g"', "[",
                                  "\f/*", "", "INCLUDE hidden", "#IFDEF U",
                                  "#PRAGMA ENV K inner", "#INCLUDE hidden", "*/", "]",
                                  "INCLUDE $K", sep="; # */] " + nl)
                    _, calls = self.expand(text, {"$K": ""}, include_in_block_comments=comments)
                    (node, defaults), = calls
                    self.assertEqual((node.path, defaults), ("$K", {"K": "outer"}))

    def test_opaque_regions_and_nested_brackets(self):
        for opening, closing in (
            (("TVF FUNCTION F [/*",), "*/]"),
            (("LITHO", "FILE [ [",), "] ]"),
            (("PEX NETLIST", "POSTPROCESS [ [", '"TVF FUNCTION F [/*"'), "] ]"),
            (("DFM RDB", "ASCII", "FORMAT ["), "]\nEND FORMAT SPECS"),
            (("#ENCRYPT\n|",), "#ENDCRYPT"),
        ):
            with self.subTest(opening=opening):
                text = script(*opening, "\nINCLUDE hidden\n", closing + "\nINCLUDE a")
                _, calls = self.expand(text, {"a": ""})
                self.assertEqual([node.path for node, _ in calls], ["a"])
                tail = "\nset x 1\ntvf::VERBATIM {" + closing + "\nINCLUDE hidden\n}"
                truncated = script(*opening, "\nINCLUDE hidden\n", tail=tail)
                mapping, calls = self.expand(truncated)
                self.assertEqual((mapping.text, calls), (truncated, []))

    def test_split_embedded_arguments_are_not_files(self):
        for parts in (("LAYOUT", "PATH"), ("DRC RESULTS", "DATABASE"),
                      ("VARIABLE A",), ("PEX", "EXTRACT")):
            with self.subTest(parts=parts):
                _, calls = self.expand(script(*parts, "// gap", "INCLUDE hidden", "#INCLUDE a"), {"a": ""})
                self.assertEqual([node.path for node, _ in calls], ["a"])
        _, calls = self.expand(script("PEX", "THICKNESS A EQN [", "INCLUDE = 1", "]", "INCLUDE a"),
                               {"a": ""})
        self.assertEqual([node.path for node, _ in calls], ["a"])

    def test_only_complete_plaintext_authorizes_a_protected_include(self):
        first = "#ENCRYPT\nLAYER A 1\nINCLUDE a"
        text = script(first, "#ENDCRYPT", "INCLUDE b")
        _, calls = self.expand(text, {"a": "", "b": ""})
        self.assertEqual([node.path for node, _ in calls], ["a", "b"])
        text = script(first, "|", "#ENDCRYPT", "INCLUDE b")
        _, calls = self.expand(text, {"b": ""})
        self.assertEqual([node.path for node, _ in calls], ["b"])
        text = script(first, tail="\nset x 1\ntvf::VERBATIM {#ENDCRYPT}")
        mapping, calls = self.expand(text)
        self.assertEqual((mapping.text, calls), (text, []))

    def test_commented_child_still_respects_opaque_regions(self):
        text = "/*\nINCLUDE c\n*/\nINCLUDE a"
        child = script("PEX NETLIST POSTPROCESS [", "INCLUDE hidden", "]", "INCLUDE b",
                       "PEX THICKNESS A EQN [", "INCLUDE = 1")
        _, calls = self.expand(text, {"a": "", "c": child, "b": ""})
        self.assertEqual([node.path for node, _ in calls], ["c", "b", "a"])

    def test_plain_svrf_and_literal_comment_policy(self):
        parts = ("/*", "INCLUDE c", "*/", '// TVF FUNCTION F [/*', "INCLUDE a")
        for text in ("\r\n".join(parts), script(*parts)):
            for comments in (True, False):
                with self.subTest(comments=comments):
                    _, calls = self.expand(text, {"a": "", "c": ""}, include_in_block_comments=comments)
                    self.assertEqual([node.path for node, _ in calls], ["c", "a"] if comments else ["a"])

    def test_physical_lines_and_no_cross_join_filename(self):
        for text in ("\fINCLUDE a\r\n\vINCLUDE hidden\n", script("\fINCLUDE a", "\vINCLUDE hidden")):
            _, calls = self.expand(text, {"a": ""})
            self.assertEqual([node.path for node, _ in calls], ["a"])
        text = script("INCLUDE", "not_a_filename")
        with (patch.object(resolver, "Path"), patch.object(resolver, "resolve_include_path") as resolve):
            result = resolver.expand_includes(text, "<input>")
        resolve.assert_not_called()
        diagnostic, = result.diagnostics
        self.assertEqual(diagnostic.code, "validation.include.invalid_syntax")
        self.assertEqual(text[diagnostic.start_offset:diagnostic.end_offset], "INCLUDE")

    def test_nested_source_has_its_own_boundary_and_origins(self):
        child = script("TVF FUNCTION F [/*", "INCLUDE hidden", "*/]", "INCLUDE b",
                       tail="\nset x 1\ntvf::VERBATIM {\nINCLUDE hidden\n}")
        text = "INCLUDE a\nINCLUDE c\n"
        mapping, calls = self.expand(text, {"a": child, "b": "LAYER B 2", "c": "LAYER C 3"})
        self.assertEqual([node.path for node, _ in calls], ["a", "b", "c"])
        node = calls[1][0]
        self.assertEqual((node.filename, node.start_offset), ("a", child.index("INCLUDE b")))
        segment, = (s for s in mapping.segments if s.source.filename == "b" and s.source_start == 0)
        self.assertEqual(segment.include_stack, ("<input>", "a"))
        self.assertEqual(mapping.text, child.replace("INCLUDE b", "LAYER B 2\n") + "\nLAYER C 3\n")
        mapping, calls = self.expand(child, follow_includes=False)
        self.assertEqual((mapping.text, calls), (child, []))
