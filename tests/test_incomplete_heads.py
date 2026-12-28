"""Incomplete LVS SPICE commands must not absorb the following statement."""

from svrf_parser import ast
from svrf_parser.command_dictionary import COMMANDS
from tests.parser_checks import CrossParserChecks, check_matrix


MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"


class IncompleteHeads(CrossParserChecks):
    def test_prefix_and_omission_matrix(self):
        partial, omitted = set(), set()
        for name in COMMANDS:
            if not name.startswith("LVS SPICE "):
                continue
            words = name.split()
            partial.update(" ".join(words[:i]) for i in range(2, len(words)))
            omitted.add("LVS " + " ".join(words[2:]))
        self.assertEqual((len(partial), len(omitted)), (29, 23))
        self.assertFalse((partial | omitted).intersection(COMMANDS))
        cases = []
        for head in sorted(partial | omitted):
            for spelling in (head, head.lower().replace(" ", "\n")):
                code = MISSING if head in partial else INVALID
                cases.append((spelling, [(code, "error", 0, len(spelling))]))
                cases.append((spelling + " LAYER KeepX 23", [(code, "error", 0, len(spelling))]))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_bad_suffixes_preserve_layer(self):
        rows = ("LVS SPICE STRICT YES", "LVS SPICE STRICT WW YES", 'LVS SPICE STRICT "WL" NO',
                "LVS SPICE ALLOW DUPLICATE SUBCIRCUIT NO", "LVS ALLOW DUPLICATE SUBCIRCUIT NAMES NO",
                "LVS STRICT WL YES", "lvs\nSpice /* gap */ ALLOW FLOATING NO")
        for bad in rows:
            with self.subTest(bad=bad):
                src = bad + " LAYER KeepX 23"
                tree, _ = self.trees(src)
                first, layer = tree.statements
                self.assertEqual(first.source_text, bad)
                self.assertIsInstance(layer, ast.LayerDef)
                self.assertEqual(layer.source_text, "LAYER KeepX 23")
                self.check(src, INVALID, bad)

    def test_definitions_and_operations(self):
        for head, after in (("LVS SPICE STRICT", "WL = COPY 1"),
                            ("LVS SPICE PREFER", "PINS { COPY 3 }"),
                            ("LVS SPICE ALLOW FLOATING", "PINS::Good { COPY 3 }"),
                            ("LVS SPICE STRICT", "WL::A = COPY 2"),
                            ("LVS SPICE STRICT WL", "3 AND 4"),
                            ("LVS SPICE STRICT", "3 AND 4")):
            for gap in (" ", "\n"):
                with self.subTest(head=head, after=after, gap=gap):
                    src = head + gap + after
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], [head, after])
                    self.check(src, MISSING, head)

    def test_extensions_do_not_become_commands(self):
        for tail in ("OPTIONS F", "OPTION2 F", '"OPTION" F', "OPTION::Alt", "MULTIPLIER NAME::Alt"):
            with self.subTest(tail=tail):
                src = "LVS SPICE " + tail
                self.trees(src)
                self.check(src)
