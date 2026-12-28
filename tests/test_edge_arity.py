"""Operation-specific operand and constraint boundaries."""

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


LAYERS = "LAYER copper 31\nLAYER gate 32\n"


class EdgeArityTests(CrossParserChecks):
    def test_edge_binary_tail(self):
        for expr, site in (("copper NOT TOUCH EDGE layer 2", "2"),
                           ("copper NOT TOUCH EDGE gate > 0", ">"),
                           ("copper NOT COIN EDGE gate ENDPOINT ONLY", "ENDPOINT"),
                           ("copper WITH EDGE gate ENDPOINT ALSO", "ENDPOINT"),
                           ("copper WITH EDGE gate == 2 ENDPOINT ONLY", "ENDPOINT")):
            with self.subTest(expr=expr):
                self.check(LAYERS + "out = " + expr, "validation.parse_error", site)

    def test_edge_boolean_continuations(self):
        prefix = LAYERS + "Sides = LENGTH copper > 1\nout = "
        for pair, connector, layer in (("copper COIN EDGE gate", "OR", "Sides"),
                                       ("copper TOUCH EDGE gate", "OR", "Sides"),
                                       ("copper WITH EDGE Sides >= 1", "AND", "copper")):
            with self.subTest(pair=pair):
                src = prefix + " ".join((pair, connector, layer))
                self.check(src)
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), 4)
                self.assertEqual(tree.statements[-1].expression.op, connector)

    def test_with_edge_count_bounds(self):
        prefix = LAYERS + "Sides = LENGTH copper > 1\nout = "
        for expr in ("copper WITH EDGE > 1 Sides < 4", "copper WITH EDGE\nSides > 1 < 4"):
            with self.subTest(expr=expr):
                self.check(prefix + expr)
                tree, _ = self.trees(prefix + expr)
                bounds = tree.statements[-1].expression.constraints
                self.assertEqual([(b.op, b.value.value) for b in bounds], [(">", 1), ("<", 4)])
        self.check(prefix + "WITH EDGE copper Sides == 0.5", "semantic.with_edge.count", "== 0.5")
        self.check(prefix + "copper WITH EDGE > 5 Sides < 4", "semantic.with_edge.interval", "< 4")
        for following in ("ENDPOINT = COPY gate", "ENDPOINT { COPY gate }"):
            src = prefix + "copper WITH EDGE Sides\n" + following
            self.check(src)
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[-1].source_text, following)

    def test_edge_layer_kinds(self):
        prefix = LAYERS + "Sides = LENGTH copper > 1\nout = "
        self.check(prefix + "copper OR EDGE Sides", "semantic.or_edge.layer_kind", "copper")
        self.check(prefix + "copper INSIDE EDGE Sides", "semantic.edge_selection.polygon", "Sides")
        for rhs in ("gate", "(EXPAND EDGE Sides OUTSIDE BY 1)"):
            self.check(prefix + "copper WITH EDGE " + rhs, "semantic.with_edge.layer_kind", rhs)

    def test_endpoint_requires_a_touch_mode(self):
        for expr in ("INSIDE EDGE copper gate", "copper INSIDE EDGE gate",
                     "NOT TOUCH EDGE copper gate", "copper NOT TOUCH EDGE gate"):
            for suffix in (" ENDPOINT", "\nENDPOINT", " ENDPOINT BOTH"):
                with self.subTest(expr=expr, suffix=suffix):
                    self.check(LAYERS + "out = " + expr + suffix, "validation.parse_error", "ENDPOINT")
        for mode in ("ALSO", "ONLY"):
            self.check(LAYERS + "out = INSIDE EDGE copper gate ENDPOINT " + mode,
                       "validation.parse_error", "ENDPOINT")

    def test_endpoint_continuation_and_named_statement(self):
        for expr in ("NOT TOUCH EDGE copper gate\nENDPOINT ALSO", "copper NOT TOUCH EDGE gate ENDPOINT\nONLY"):
            with self.subTest(expr=expr):
                src = LAYERS + "out = " + expr
                self.check(src)
                _, roots = self.trees(src)
                for root in roots:
                    stmt, = root["statements"][2:]
                    op = stmt["expression"]
                    self.assertEqual((op["type"], op["op"], op["modifiers"], offsets(op)),
                                     ("DRCOp", "NOT TOUCH EDGE", expr.split()[-2:], (src.index(expr), len(src))))
        self.check(LAYERS + "out = copper INSIDE EDGE gate\nENDPOINT = COPY gate")

    def test_qualified_touch_endpoints_survive_prefix_formatting(self):
        for polarity in ("", "NOT "):
            for side in ("INSIDE", "OUTSIDE"):
                op = polarity + "TOUCH " + side + " EDGE"
                for expr in (op + " copper gate", "copper " + op + " gate"):
                    for mode in ("ONLY", "ALSO"):
                        with self.subTest(expr=expr, mode=mode):
                            src = LAYERS + "out = (" + expr + " ENDPOINT " + mode + ")"
                            _, roots = self.trees(src)
                            for root in roots:
                                stmt, = root["statements"][2:]
                                item = stmt["expression"]
                                self.assertEqual((item["type"], item["op"], item["modifiers"]),
                                                 ("DRCOp", op, ["ENDPOINT", mode]))
                                self.assertEqual([a["name"] for a in item["operands"]], ["COPPER", "GATE"])

    def test_flatten_extra_operand(self):
        for extra in ("gate", "17", '"gate"'):
            with self.subTest(extra=extra):
                self.check(LAYERS + "out = FLATTEN copper " + extra, "validation.parse_error", extra)

    def test_flatten_operand_boundaries(self):
        for expr in ("INSIDE EDGE FLATTEN copper gate", "FLATTEN copper OR gate",
                     "FLATTEN copper next_layer = COPY gate", "FLATTEN copper\nnext_layer = COPY gate"):
            with self.subTest(expr=expr):
                src = LAYERS + "out = " + expr
                self.check(src)
                self.trees(src)

    def test_net_area_single_layer(self):
        for tail in ("gate > 0", "> 0 gate"):
            with self.subTest(tail=tail):
                self.check(LAYERS + "out = NET AREA copper " + tail, "semantic.net_area.arity", "gate")
        for expr in ("NET AREA copper >= 0 < 2.5", "NET AREA RATIO copper gate > 1"):
            with self.subTest(expr=expr):
                src = LAYERS + "out = " + expr
                self.check(src)
                self.trees(src)

    def test_net_area_boundaries(self):
        src = LAYERS + "out = NET AREA copper > 0 OR gate"
        self.check(src)
        _, roots = self.trees(src)
        for root in roots:
            stmt, = root["statements"][2:]
            op = stmt["expression"]
            self.assertEqual((op["type"], op["op"], op["left"]["op"], op["right"]["name"]),
                             ("BinaryOp", "OR", "NET AREA", "GATE"))
        src = LAYERS + "rule { NET AREA copper > 0 FLATTEN gate }"
        self.check(src)
        _, roots = self.trees(src)
        for root in roots:
            rule, = root["statements"][2:]
            self.assertEqual([n["op"] for n in rule["body"]], ["NET AREA", "FLATTEN"])

    def test_net_area_nonnegative_bounds(self):
        for bounds, site in (("> -1", "-1"), (">= 0 < -2.5", "-2.5"), ("> (1 - 2)", "(1 - 2)"),
                             ("<= threshold", "threshold")):
            with self.subTest(bounds=bounds):
                src = LAYERS + "VARIABLE threshold -3\nout = NET AREA copper " + bounds
                self.check(src, "semantic.net_area.range", site)
        self.check(LAYERS + "out = NET AREA copper == 0")
