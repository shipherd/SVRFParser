from tests.parser_checks import CrossParserChecks


class DfmClusterOperandChecks(CrossParserChecks):
    def test_cluster_layer_kind(self):
        for selector, kind in ((1, "polygon"), (2, "edge"), (3, "error")):
            with self.subTest(kind=kind):
                src = (f"grouping = DFM EMPTY {selector}\n"
                       "result = DFM TRANSFORM 1 ROTATION 90 INPLACE CLUSTER grouping\n")
                if kind == "polygon":
                    self.check(src)
                else:
                    self.check(src, "semantic.dfm_geometry.layer_kind", "grouping")

    def test_inline_cluster_edge(self):
        self.check("result = DFM TRANSFORM 1 ROTATION 90 INPLACE CLUSTER (DFM EMPTY 2)\n",
                   "semantic.dfm_geometry.layer_kind", "(DFM EMPTY 2)")
