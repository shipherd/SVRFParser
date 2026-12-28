"""Typed audit fields, effective property names and recovery boundaries."""

import json
import os
from unittest.mock import patch

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LAYOUT PROPERTY AUDIT"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.layout_property_audit.duplicate"


class LayoutPropertyAuditTests(CrossParserChecks):
    def test_order_case_and_spans(self):
        for fields, mode in (
            (["BatchKey", "MiXeD"], None),
            (['"Run Code"', "'Spec A'", '"Spec B"', '"01.00"', '"A+B"', "MiXeD", "MiXeD"], "aPpEnD"),
            (["'Replace'", '"APPEND"', "Append::item", "Replace/Dir/File.Ext", '"RePlAcE"'], "replace"),
            (["Appended", "Replacement", "Build-log", "./Out/Top.Log", '"R&D / West"'], None),
        ):
            for gap in (" ", " // wrap\r\n "):
                with self.subTest(fields=fields, mode=mode, gap=gap):
                    words = ["layout", "PrOpErTy", "Audit", *fields]
                    if mode:
                        words.append(mode)
                    body = gap.join(words)
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                    pos = 2 + len(gap.join(words[:3]))
                    for field, raw in zip(node.arguments, words[3:], strict=True):
                        pos += len(gap)
                        self.assertEqual((field.start_offset, field.end_offset), (pos, pos+len(raw)))
                        self.assertEqual(field.source_text, raw)
                        pos += len(raw)
                        if raw == mode:
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), (mode.upper(), []))
                        elif raw[0] in "\"'":
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertEqual(field.value, raw[1:-1])
                        else:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual(field.name, raw)

    def test_environment_is_resolved_only_for_validation(self):
        with patch.dict(os.environ, SVRF_AUDIT_TEST_KEY="ExactKey", SVRF_AUDIT_TEST_VALUE="VaL"):
            os.environ.pop("SVRF_AUDIT_TEST_MISSING", None)
            fields = ["$SVRF_AUDIT_TEST_KEY", "${SVRF_AUDIT_TEST_VALUE}/Log", '"$SVRF_AUDIT_TEST_VALUE"']
            src = HEAD + " " + " ".join(fields)
            tree, _ = self.trees(src)
            self.check(src)
            name, path, literal = tree.statements[0].arguments
            self.assertEqual([name.name, path.name, '"' + literal.value + '"'], fields)
            self.check(src + "\n" + HEAD + " ExactKey sample", DUPLICATE, "ExactKey")
            self.check(src + "\n" + HEAD + " exactkey sample")
            for key, value in (("$SVRF_AUDIT_TEST_MISSING", "Tag"), ("Tag", '"$SVRF_AUDIT_TEST_MISSING"'),
                               ("Tag", "${SVRF_AUDIT_TEST_MISSING}")):
                with self.subTest(key=key, value=value):
                    self.check(f"{HEAD} {key} {value}", INVALID, key if key.startswith("$") else value)

    def test_effective_property_identity(self):
        a = HEAD + ' LotId "First"'
        b = HEAD + ' "LotId" other append'
        self.check(a + "\n" + HEAD + " lotid other replace")
        self.check(a + " " + b, DUPLICATE, '"LotId"')
        arms = "#IFDEF FLAG\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.trees(arms)
        self.check(arms)
        self.check(arms + "\n" + a, DUPLICATE, "LotId")
        partial = "#IFDEF FLAG\n" + b + "\n#ENDIF\n" + a
        self.check(partial, DUPLICATE, "LotId", strict=False, severity="warning")
        self.check(partial, DUPLICATE, "LotId")

    def test_empty_and_malformed_fields(self):
        for tail in ('"" Value', 'Tag ""', 'Tag Value "" append'):
            self.check(HEAD + " " + tail, INVALID, '""')
        for tail, site in (
            ("", ""), (" Tag", ""), (" append V", "append"), (" Tag replace", "replace"),
            (" 34 V", "34"), (" Tag 7.2", "7.2"), (" Tag (A + B)", "("), (" Tag A, B", ","),
            (" Tag [ Inner = 7 ]", "["), (' Tag "oops', '"oops'), (" Tag Value + Other", "+"),
            (" Tag A+B", "+"), (" Tag Rate*2", "*"), (" Tag /", "/"),
            (" Tag Value append replace", "replace"), (" Tag Value replace\nreplace", "replace"),
            (" Tag Value append tail", "tail"), (' Tag Value replace "append"', '"append"'),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, "validation.parse_error", site)

    def test_false_prefixes(self):
        for following in ("AUDIT = COPY M1", "Audit::x = COPY M1", "Audit:Unit { COPY M1 }"):
            for gap in (" ", "\n"):
                with self.subTest(gap=gap, following=following):
                    tree, _ = self.trees("LAYOUT PROPERTY" + gap + following)
                    prop, kept = tree.statements
                    self.assertEqual((prop.keywords, prop.arguments), (["LAYOUT", "PROPERTY"], []))
                    self.assertEqual((prop.source_text, kept.source_text), ("LAYOUT PROPERTY", following))
        tree, _ = self.trees("LAYOUT PROPERTY AUDITED Alpha Beta")
        node, = tree.statements
        self.assertEqual(node.keywords, ["LAYOUT", "PROPERTY"])
        self.assertEqual(node.arguments, ["AUDITED", "ALPHA", "BETA"])

    def test_adjacent_statements_and_recovery(self):
        for following in ("APPEND = COPY M1", "REPLACE::x = COPY M1", "Append { COPY M1 }",
                          "M1 AND M2", "(M1) AND M2", "1 AND M2", "COPY M1", "LAYOUT PRIMARY CellX",
                          HEAD + ' Next "Ok"'):
            for gap in (" ", "\n"):
                for tail in (" Key Value", " Key Value replace"):
                    with self.subTest(tail=tail, gap=gap, following=following):
                        body = HEAD + tail
                        tree, _ = self.trees(body + gap + following)
                        audit, kept = tree.statements
                        self.assertEqual((audit.source_text, kept.source_text), (body, following))
                for tail in ("", " Key", " Key append", " Key [ inner = 5 ]", " Key V append\nreplace"):
                    with self.subTest(tail=tail, gap=gap, following=following):
                        self.assert_recovery(HEAD + tail, gap, following)
        for tail in (' Key "bad', " Key V replace Bad::", " Key [ inner = 5"):
            self.assert_recovery(HEAD + tail, "\n", "Kept = COPY M1")

    def assert_recovery(self, body, gap, following):
        src = body + gap + following
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(body+gap), len(src))))
