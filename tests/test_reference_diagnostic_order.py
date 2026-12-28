import re

from tests.parser_checks import CrossParserChecks


class ReferenceDiagnosticOrder(CrossParserChecks):
    def test_layer_references_follow_source_order(self):
        for row in (
            "TEXT LAYER AxQ BxQ CxQ",
            "PORT LAYER TEXT AxQ BxQ CxQ",
            "R { DFM RDB DEF OutQ AxQ BxQ LAYERMAP MetalQ FILL AxQ LAYERMAP ViaQ FILL BxQ }",
            'DFM SPEC FILL SPACEGROUP "GroupQ" SPACE 1 AxQ SPACE 2 BxQ SPACE 3 CxQ',
            "DFM SPEC FILL OPTIMIZER TuneQ AxQ [AREA(_FILL_)] > 1 INSIDE OF LAYER CxQ",
        ):
            with self.subTest(row=row):
                src = row + "\nTEXT LAYER EndQ"
                self.check_diagnostics(src, [
                    ("semantic.reference.undefined", "error", *m.span())
                    for m in re.finditer(r"\b(?:AxQ|BxQ|CxQ|EndQ)\b", src)
                ], ordered=True)

    def test_operand_checks_precede_options_and_deferred_checks(self):
        undefined = "semantic.reference.undefined"
        nodal = "semantic.dfm_assert.nodal"
        for src, errors in (
            ('R { DFM RDB AxQ "OutQ" NODAL ALL }',
             [(undefined, "AxQ"), ("semantic.rdb.layer_count", "NODAL ALL")]),
            ("R { DFM RDB DEF OutQ AxQ BxQ NETMODE NETS CLOCK "
             "LAYERMAP MetalQ FILL AxQ LAYERMAP ViaQ FILL BxQ }",
             [(undefined, "AxQ"), (undefined, "BxQ"),
              ("semantic.rdb.def_example_spelling", "NETMODE NETS CLOCK"),
              (undefined, "AxQ"), (undefined, "BxQ")]),
            ("X = DFM FILL PlanQ\nTEXT LAYER AxQ BxQ",
             [(undefined, "AxQ"), (undefined, "BxQ"), ("semantic.dfm_fill.unknown_spec", "PlanQ")]),
            ("LAYER AxQ 1\nLAYER BxQ 2\nDFM ASSERT LAYERS [NODAL] AxQ BxQ",
             [(nodal, "AxQ"), (nodal, "BxQ")]),
        ):
            with self.subTest(src=src):
                starts = {}
                want = []
                for code, site in errors:
                    pos = src.rindex(site) if code == nodal else src.index(site, starts.get(site, 0))
                    starts[site] = pos + len(site)
                    want.append((code, "error", pos, pos + len(site)))
                self.check_diagnostics(src, want, ordered=True)
