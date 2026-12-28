"""Qualified audit fields, effective keys and neighboring statements."""

import json
import os
from unittest.mock import patch

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LAYOUT PROPERTY AUDIT "
DUPLICATE = "semantic.layout_property_audit.duplicate"


class PropertyAuditEdges(CrossParserChecks):
    def test_qualified_fields_keep_spelling_and_spans(self):
        key = 'Append :: "MiX Id" : 02'
        value = '"Replace"\n::\nLAYOUT'
        other = "COPY // wrap\n::'a b'"
        src = HEAD + " ".join((key, value, other, '"APPEND"', 'replace'))
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        first, second, third, literal, mode = node.arguments
        for field, raw, name in ((first, key, 'Append::"MiX Id":02'),
                                 (second, value, '"Replace"::LAYOUT'),
                                 (third, other, "COPY::'a b'")):
            self.assertIsInstance(field, ast.TraceName)
            self.assertEqual((field.name, field.source_text), (name, raw))
        self.assertEqual((literal.value, mode.kind), ("APPEND", "REPLACE"))

    def test_effective_keys(self):
        first = HEAD + 'Unit::"Aa Bb" X APPEND'
        for key in ('"Unit::Aa Bb"', '"Unit" :: \'Aa Bb\'', 'Unit::"Aa Bb"'):
            with self.subTest(key=key):
                self.check(first + " " + HEAD + key + " Y REPLACE", DUPLICATE, key)
        self.check(first + "\n" + HEAD + '"unit::Aa Bb" X')
        self.check(first + "\n" + HEAD + '\'Unit::"Aa Bb"\' X')
        escaped = r'Unit::"Aa\"Bb"'
        self.check(HEAD + "Unit::'Aa\"Bb' X " + HEAD + escaped + " Y", DUPLICATE, escaped)
        branch = "#IFDEF PICK\n" + first + "\n#ENDIF\n"
        self.check(branch + HEAD + '"Unit::Aa Bb" Y', DUPLICATE, '"Unit::Aa Bb"',
                   strict=False, severity="warning")
        with patch.dict(os.environ, SVRF_AUDIT_EDGE="Unit"):
            self.check(first + "\n" + HEAD + '${SVRF_AUDIT_EDGE}::"Aa Bb" Y',
                       DUPLICATE, '${SVRF_AUDIT_EDGE}::"Aa Bb"')

    def test_empty_environment_variable_with_suffix(self):
        key = '${SVRF_AUDIT_EDGE}::"Aa Bb"'
        with patch.dict(os.environ, SVRF_AUDIT_EDGE=""):
            self.check(HEAD + key + " Y", "semantic.directive.invalid_value", key)
            self.check(HEAD + "K " + key, "semantic.directive.invalid_value", key)

    def test_keyword_inside_compact_value(self):
        src = HEAD + "K V COPY/Dir APPEND"
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertEqual(node.arguments[2].name, "COPY/Dir")

    def test_next_operation_owns_its_operands(self):
        for tail, following in (('"V"', "AND 1 2"), ("V APPEND", "AND A B"),
                                ("V", "M AREA > 1"), ("V REPLACE", "M SIZE BY 2"),
                                ("V", "M AND COPY B"), ("V", "(M) AREA > 1"),
                                ("V", "NOT AREA A > 1"), ("V", "M NOT AREA > 1"),
                                ("V", "AND A > 1"), ("V", "Q::M AND B")):
            body = HEAD + "K " + tail
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, following=following, gap=gap):
                    tree, _ = self.trees(body + gap + following)
                    audit, kept = tree.statements
                    self.assertEqual((audit.source_text, kept.source_text), (body, following))

    def test_malformed_field_recovery(self):
        for bad, site, following in (("K Broken::", "::", "Keep = COPY A"),
                                     ('K "Broken":', ":", "Keep { COPY A }"),
                                     ('K Broken::"open', '"open', "Keep = COPY A"),
                                     ("K V APPEND Broken::", "Broken", "M AND B"),
                                     ('K V REPLACE "Bad"::', '"Bad"', "COPY A"),
                                     ("K Broken::", "::", "M SIZE BY 2"),
                                     ("K (COPY A)", "(", "M AREA > 1")):
            for gap in (("\n",) if site == '"open' else (" ", "\n")):
                with self.subTest(bad=bad, following=following, gap=gap):
                    body = HEAD + bad
                    src = body + gap + following
                    self.check(src, "validation.parse_error", site)
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                        self.assertEqual(offsets(right), (len(body + gap), len(src)))
