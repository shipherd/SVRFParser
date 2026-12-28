"""RECON check sets, qualified selectors and statement boundaries."""

import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


NAMES = ("DRC RECON ADD CHECK", "DRC RECON REMOVE CHECK")
LAYERS = tuple(head + " BY LAYER" for head in NAMES)
SETS = ("recon_default", "RECON_DENSITY", "Recon_Offgrid", "RECON_CONNECT",
        "RECON_DV", "RECON_MP", "RECON_PM")


class DrcReconEdges(CrossParserChecks):
    def test_formatter_preserves_set_semantics(self):
        for head in NAMES:
            src = "DRC SELECT CHECK ProbeA\n" + head + " " + " ".join(SETS) + ' "RECON_MP"'
            tree, _ = self.trees(src)
            forms = [src, SvrfPrinter().emit(tree)]
            if os.getenv("SVRF_NATIVE_EXE"):
                forms.append(self.native(src, "--strict", "--format").decode())
            for result in forms:
                self.assertIn(" ".join(SETS) + ' "RECON_MP"', result)
                self.check(result, "semantic.drc_recon.not_selected", '"RECON_MP"')

    def test_sets_are_repeatable_selectors_not_flags(self):
        for head in NAMES:
            names = (*SETS, "QxTarget", SETS[0], "QxTarget")
            row = head + " " + " /* gap */\n".join(names)
            src = "DRC SELECT CHECK QxTarget\n" + row + " " + head + " " + SETS[-1]
            with self.subTest(head=head):
                self.check(src)
                tree, _ = self.trees(src)
                _, mixed, single = tree.statements
                self.assertEqual(mixed.source_text, row)
                self.assertEqual([arg.value for arg in mixed.arguments], list(names))
                self.assertEqual(single.arguments[0].value, SETS[-1])

    def test_only_whole_bare_keywords_bypass_selection(self):
        for head in NAMES:
            prefix = "DRC SELECT CHECK QxTarget\n" + head + " RECON_MP "
            for raw in ('"recon_mp"', "'RECON_DV'", "RECON_PM::QxPart", "RECON_DEFAULT-X",
                        "RECON_EXTRA", "NODAL", "SVDB", 'Recon_Dv /* gap */ : "Qx Part"'):
                with self.subTest(head=head, raw=raw):
                    self.check(prefix + raw, "semantic.drc_recon.not_selected", raw)
            self.check(prefix + '""', "semantic.rule_selection.empty_name", '""')
            self.check("DRC UNSELECT CHECK RECON_MP\n" + head + " recon_mp")

    def test_qualified_selection_context(self):
        name = 'QxRoot :: "Qx Tail"'
        for head in NAMES:
            row = head + " " + name
            for selected in (name, 'QxRoot::"Qx Tail"', 'QxRoot ::"Qx Tail"'):
                with self.subTest(head=head, selected=selected):
                    self.check("DRC SELECT CHECK " + selected + "\n" + row)
            self.check('DRC UNSELECT CHECK QxRoot::"Qx Tail"\n' + row,
                       "semantic.drc_recon.not_selected", name)
            self.check('DRC SELECT CHECK "QxRoot:"\n' + row, "semantic.drc_recon.not_selected", name)
            self.check('DRC UNSELECT CHECK ' + name + "\n" + head + " QxRoot")

    def test_original_layer_names_and_patterns(self):
        for head in LAYERS:
            prefix = "LAYER RECON_MP 81\n" + head + " "
            row = prefix + 'RECON_MP "recon_mp" "Qx*Mid*" RECON_MP'
            self.check(row)
            self.trees(row)
            self.check(prefix + "RECON_DV", "semantic.reference.undefined", "RECON_DV")
            for raw in ("Qx*Mid*", 'Qx::"Mid*"', '"Qx"*', "81"):
                self.check(prefix + raw, "semantic.rule_selection.layer_name", raw)

    def test_qualified_fields_and_adjacent_operations(self):
        for head in NAMES + LAYERS:
            raw = 'QxRoot /* gap */ :: "MiX Qx" : QxTail'
            row = head + " " + raw
            for tail in ("AND 8 9", "QxA::QxB AND 9", "QxDest::QxOut = COPY 8", "RECON_DV { COPY 9 }"):
                with self.subTest(head=head, tail=tail):
                    tree, _ = self.trees(row + " " + tail)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, tail))
                    arg, = first.arguments
                    self.assertEqual(arg.source_text, raw)
                    if head in LAYERS:
                        self.assertEqual(arg.name, "QXROOT::MiX Qx:QXTAIL")
                    else:
                        self.assertEqual(arg.value, "QxRoot::MiX Qx:QxTail")

    def test_bad_selector_preserves_next_statement(self):
        for head in NAMES + LAYERS:
            for field, token in (("QxRoot::", "::"), ('"Qx Part":', ":"), ("(COPY 8)", "(")):
                row = head + " " + field
                for gap, kept in (("\n", "QxDest::QxOut = COPY 8"), (" ", "LAYER QxInput 81")):
                    with self.subTest(head=head, field=field, kept=kept):
                        src = row + gap + kept
                        self.check_diagnostics(src, [("validation.parse_error", "error", row.index(token),
                                                      row.index(token) + len(token))])
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual(len(diagnostics), 1)
                        bad, following = tree.statements
                        self.assertIsInstance(bad, ast.ErrorNode)
                        self.assertEqual((bad.source_text, following.source_text), (row, kept))
