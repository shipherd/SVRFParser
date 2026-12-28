"""Compact net patterns, numeric aliases and following layer operations."""

from tests.parser_checks import CrossParserChecks


HEAD = "LVS PREFER NETS FILTER "
VARIABLE = "semantic.lvs_prefer.net_variable"


class PreferNetEdges(CrossParserChecks):
    def test_dotted_patterns(self):
        names = [".Tap?", "1.2Rail", "3.45Pin?A", "2.4.6?", "7?DEV"]
        src = HEAD + " ".join(names) + " LAYOUT SOURCE"
        tree, _ = self.trees(src)
        group, layout, source = tree.statements[0].arguments
        self.assertEqual([n.name for n in group.arguments], names)
        self.assertEqual([n.source_text for n in group.arguments], names)
        self.assertEqual((layout.kind, source.kind), ("LAYOUT", "SOURCE"))
        self.check(src)
        start = len(HEAD)
        for tail, width in (("3.45", 4), ("...", 1), (". . .", 1)):
            self.check_diagnostics(HEAD + tail, [("validation.parse_error", "error", start, start + width)])

    def test_numeric_aliases(self):
        use = HEAD + 'StemZ "pickZ" SOURCE'
        for value in ("$Precision_N", "midZ"):
            with self.subTest(value=value):
                src = "VARIABLE CountZ 7\nVARIABLE MidZ CountZ\nVARIABLE PickZ " + value + "\n" + use
                self.trees(src)
                self.check(src, VARIABLE, '"pickZ"')
        self.check('VARIABLE CountZ 7\nVARIABLE PickZ "CountZ"\n' + use)
        guarded = ("#IFDEF ModeZ\nVARIABLE CountZ 7\n#ELSE\nVARIABLE CountZ ENVIRONMENT\n"
                   "#ENDIF\nVARIABLE PickZ CountZ\n")
        self.check(guarded + use, VARIABLE, '"pickZ"', strict=False, severity="warning")
        self.check(guarded + "#IFNDEF ModeZ\n" + use + "\n#ENDIF")

    def test_operation_boundaries(self):
        for op in ("2 PERIM > 1", "PERIM 2 > 1", "2 WITH WIDTH > 1", "2 SIZE BY 1", "2 COPY",
                   "2 OR EDGE 3", "OR EDGE 2 3", "NOT INSIDE 2 3", "2 NOT INSIDE 3",
                   "AND 2 > 1", "2 AND > 1", "NOT AND 2 3", "NOT WITH WIDTH 2 > 1"):
            for side in ("", " LAYOUT SOURCE"):
                with self.subTest(op=op, side=side):
                    row = HEAD + '"Stem?"' + side
                    tree, _ = self.trees(row + " " + op)
                    pref, following = tree.statements
                    self.assertEqual((pref.source_text, following.source_text), (row, op))
