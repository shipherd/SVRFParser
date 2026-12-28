"""Pattern overrides, keyword-like selectors and following statements."""

from tests.parser_checks import CrossParserChecks


PATH = "PERC PATTERN PATH NAMES"
LOAD = "PERC LOAD worker "
NEXT = "LAYER kept 7"
COMPARE = "LVS COMPARE CASE "


class PercPatternBoundaries(CrossParserChecks):
    def test_keyword_names_are_not_clauses(self):
        body = ('XFORM ALL INIT setup PATTERN SELECT SELECT TYPES "PATTERN" '
                'ns::SELECT (INIT COPY) SELECTTYPE INFO TYPES')
        src = "\n".join((PATH, LOAD + body, NEXT))
        tree, _ = self.trees(src)
        self.check(src)
        path, load, following = tree.statements
        self.assertEqual(path.arguments, ["NAMES"])
        self.assertEqual(load.body[2].arguments[0].value, "SELECT")
        self.assertEqual([item.value for item in load.body[4:7]], ["TYPES", "PATTERN", "ns::SELECT"])
        self.assertEqual([item.value for item in load.body[7].items], ["INIT", "COPY"])
        self.assertEqual(following.source_text, NEXT)

    def test_override_errors_stop_at_next_statement(self):
        for body, code, site in (
            ('PATTERN "" SELECT pick', "invalid_value", '""'),
            ("PATTERN a PATTERN b SELECT pick", "duplicate", "PATTERN b"),
            ("SELECT pick PATTERN b", "argument_shape", "PATTERN b"),
            ("PATTERN a INIT setup SELECT pick", "argument_shape", "INIT setup"),
            ("PATTERN a XFORM ALL SELECT pick", "argument_shape", "XFORM ALL"),
            ("PATTERN a b SELECT pick", "argument_shape", "b"),
            ("PATTERN a", "missing_argument", "PATTERN a"),
            ("PATTERN a SELECT", "missing_argument", "PATTERN a"),
            ("PATTERN a SELECT SELECTTYPE INFO pick", "missing_argument", "SELECTTYPE INFO"),
        ):
            with self.subTest(body=body):
                src = "\n".join((PATH, LOAD + body, NEXT))
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[-1].source_text, NEXT)
                self.check(src, "semantic.directive." + code, site, strict=False)

    def test_override_is_local_to_load_and_guard(self):
        choice = "#IFDEF A\nPATTERN a\n#ELSE\nPATTERN b\n#ENDIF"
        src = "\n".join((PATH, LOAD + "\n" + choice, "SELECT pick",
                         "PERC LOAD other PATTERN c SELECT nextProc", NEXT))
        self.trees(src)
        self.check(src)

    def test_comparison_fields_end_before_pattern_path(self):
        for fields, site in (("TYPES NAMES", "NAMES"), ("NAMES TYPES TYPES", "TYPES"),
                             ("NAMES VALUES SUBTYPES", "SUBTYPES")):
            with self.subTest(fields=fields):
                src = "\n".join((COMPARE + fields, "PERC PATTERN PATH VALUES", NEXT))
                self.check(src, "semantic.directive.invalid_value", site)
        self.check(COMPARE + "NAMES SUBTYPES VALUES\n" + PATH + "\n" + NEXT,
                   "semantic.perc.pattern_case_required", PATH)
