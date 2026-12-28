from tests.parser_checks import CrossParserChecks


class RuleGroupNameAndBoundaryTests(CrossParserChecks):
    def test_quoted_conflicts_and_selection(self):
        src = '''GROUP "aNd" '123' "DRC" "GROUP" DRC SELECT CHECK "AnD"'''
        tree, _ = self.trees(src)
        group, select = tree.statements
        self.assertEqual((group.name, group.members), ("aNd", ["123", "DRC", "GROUP"]))
        self.assertEqual(select.arguments[0].value, "AnD")
        self.check(src)

    def test_reserved_member_before_next_statement(self):
        for word, following in (("AnD", "DRC SELECT CHECK Batch"),
                                ("lVs", "GROUP Other Leaf"),
                                ("CoPy", "Next { COPY 1 }"),
                                ("bY", "Derived = COPY 1")):
            with self.subTest(word=word):
                src = f"GROUP Batch {word} {following}"
                tree, _ = self.trees(src)
                group, after = tree.statements
                self.assertEqual(group.members, [word.upper()])
                self.assertEqual(after.source_text, following)
                self.check(src, "semantic.group.member", word)

    def test_numeric_fields_and_reserved_group_name(self):
        for field in ("42", ".75", "+1.5e-2", "aNd"):
            with self.subTest(field=field):
                self.check(f"GROUP {field} Leaf", "semantic.group.name", field)
                self.check(f"GROUP Batch {field}", "semantic.group.member", field)
                self.check(f'GROUP "{field}" Leaf GROUP Batch "{field}"')

    def test_patterns_and_partial_keywords_are_not_conflicts(self):
        src = 'GROUP Batch 4? ?AND and? series scope::BY 2.5v "/MiXeD"\n#USING REGEXP GROUP'
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[0].members,
                         ["4?", "?AND", "AND?", "SERIES", "SCOPE::BY", "2.5V", "/MiXeD"])
        self.check(src)

    def test_quotes_do_not_change_name_comparison(self):
        self.check('GROUP "MiX" Leaf GROUP "mix" Other', "semantic.duplicate_group", 'GROUP "mix" Other')
        self.check('GROUP "CaseA" Leaf\ncASEa { COPY 1 }', "semantic.group.rule_collision", '"CaseA"')
