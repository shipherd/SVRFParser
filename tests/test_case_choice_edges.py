"""LVS comparison fields and adjacent operations in conditional branches."""

from tests.parser_checks import CrossParserChecks


HEAD = "LVS COMPARE CASE"
FULL = HEAD + " NAMES TYPES SUBTYPES VALUES"
STRICT = HEAD + " STRICT YES"
REQUIRED = "semantic.lvs_compare_case.strict"
INVALID = "semantic.directive.invalid_value"


class CaseChoiceEdges(CrossParserChecks):
    def test_qualified_fields_are_not_switches(self):
        for field in ("YES ::Mode", "types : Mode", 'TYPES // gap\n::"Mode"', "Names:: YES"):
            with self.subTest(field=field):
                src = f"#IFDEF Pick\n{HEAD} {field}\nLVS DEVICE TYPE NMOS Alias alias\n#ENDIF"
                tree, _ = self.trees(src)
                case, _ = tree.statements[0].then_body
                self.assertEqual(len(case.arguments), 1)
                self.assertEqual(case.argument_site(0).source_text, field)
                start, duplicate = src.index(field), src.index("alias")
                self.check_diagnostics(src, [
                    (INVALID, "error", start, start + len(field)),
                    ("semantic.lvs_device.duplicate_type", "error", duplicate, duplicate + len("alias")),
                ])

    def test_dangling_qualifier_leaves_definition(self):
        field = "Yes\n::"
        src = f"{HEAD} {field}\nKeep = COPY 7"
        tree, _ = self.trees(src)
        case, kept = tree.statements
        self.assertEqual((case.argument_site(0).source_text, kept.source_text), (field, "Keep = COPY 7"))
        self.check(src, INVALID, field)

    def test_prefix_operation_does_not_take_last_selector(self):
        for op in ("AND 7 8", "AND 7 > 2", "NOT INSIDE 7 8", "NOT AREA 7 > 2", "NOT WITH WIDTH 7 > 2"):
            with self.subTest(op=op):
                src = f"#IFDEF Pick\n{FULL} {op}\n#ENDIF\n"
                tree, _ = self.trees(src)
                case, following = tree.statements[0].then_body
                self.assertEqual((case.source_text, following.source_text), (FULL, op))
                self.check(src + f"#IFDEF Pick\n{STRICT}\n#ENDIF", REQUIRED, FULL, strict=False)
                self.check(src + f"#IFNDEF Pick\n{STRICT}\n#ENDIF")
                self.check(src + f"#IFDEF Other\n{STRICT}\n#ENDIF", REQUIRED, FULL,
                           strict=False, severity="warning")

    def test_next_operation_keeps_its_input(self):
        for op in ("VALUES AND 7", "VALUES NOT INSIDE 7", "VALUES NOT WITH WIDTH > 2",
                   "7 AREA > 2", "(COPY 7) WITH WIDTH > 2", "7 SIZE BY 2", "7 AND > 2",
                   '7 NET "N"', "7 COPY", "YES\n::Mode = COPY 7", "YES :: Mode = COPY 7"):
            with self.subTest(op=op):
                row = HEAD + " NAMES"
                tree, _ = self.trees(row + " " + op)
                self.assertEqual([n.source_text for n in tree.statements], [row, op])
