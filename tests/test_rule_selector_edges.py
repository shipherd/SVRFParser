"""Statement boundaries and literal fields in check selections."""

from tests.parser_checks import CrossParserChecks


class RuleSelectorBoundaryTests(CrossParserChecks):
    def test_option_tail_can_start_a_declaration(self):
        for first, name in (("SVDB", "ONLY"), ("ABORT", "LVS")):
            for tail in ("{ COPY W }", "= COPY W", ":: Branch { COPY W }", ":: Side = COPY W"):
                with self.subTest(first=first, tail=tail):
                    head = "ERC SELECT CHECK " + first
                    following = name + " " + tail
                    src = "LAYER W 1\n" + head + "\n" + following
                    tree, _ = self.trees(src)
                    _, selection, declaration = tree.statements
                    self.assertEqual(selection.source_text, head)
                    self.assertEqual(declaration.source_text, following)
                    if first == "SVDB":
                        self.check(src, "semantic.directive.missing_argument", head)
                    else:
                        self.check(src)

    def test_layer_wildcard_requires_one_quoted_field(self):
        for action in ("SELECT", "UNSELECT"):
            head = f"DRC {action} CHECK BY LAYER "
            self.check(head + '"Wire*"')
            for field in ('"Wire"*', '"Wire*"Tail'):
                with self.subTest(action=action, field=field):
                    self.check(head + field, "semantic.rule_selection.layer_name", field)

    def test_patterns_do_not_change_group_collision_site(self):
        for family in ("DRC", "ERC"):
            for action in ("SELECT", "UNSELECT"):
                with self.subTest(family=family, action=action):
                    src = (f"LAYER W 1\n{family} {action} CHECK SetA GROUP? ?AND SVDB?\n"
                           'GROUP "SetA" Hit?\nsEtA { COPY W }')
                    tree, _ = self.trees(src)
                    self.assertEqual([f.value for f in tree.statements[1].arguments],
                                     ["SetA", "GROUP?", "?AND", "SVDB?"])
                    self.check(src, "semantic.group.rule_collision", '"SetA"')

    def test_broken_qualified_name_stops_before_next_declaration(self):
        for head in ("DRC SELECT CHECK", "ERC UNSELECT CHECK"):
            for following in ("LAYER W 1", "Next.1 { COPY W }"):
                with self.subTest(head=head, following=following):
                    prefix = "" if following.startswith("LAYER") else "LAYER W 1\n"
                    bad = head + ' Scope::"unfinished'
                    src = prefix + bad + "\n" + following
                    end = len(prefix) + len(bad)
                    self.check_diagnostics(src, [
                        ("parser.parse_error", "warning", src.index('"'), end),
                        ("semantic.error_node", "error", len(prefix), end),
                    ], strict=False)
