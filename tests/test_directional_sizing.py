"""Directional sizing expectations from source elements, not another parser."""

import unittest
from itertools import permutations

from svrf_parser import parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class DirectionalSizing(unittest.TestCase):
    def tree(self, source):
        tree = parse(source, strict=True)
        printed = SvrfPrinter().emit(tree)
        self.assertEqual(tree.to_dict(False), parse(printed, strict=True).to_dict(False))
        return tree

    def findings(self, source):
        results = []
        for mode in (False, True):
            ds = validate_svrf(source, strict=mode, follow_includes=False).diagnostics
            results.append([(d.code, source[d.start_offset:d.end_offset]) for d in ds
                            if d.code.startswith("semantic.directional_size.")])
        self.assertEqual(*results)
        return results[0]

    def test_primary_layer_and_fields_in_any_order(self):
        for op in ("GROW", "SHRINK"):
            fields = (op, "Wire", "TOP BY 2", "LEFT BY (1+3)")
            if op == "GROW":
                fields += ("SEQUENTIAL",)
            for order in permutations(fields):
                for sep in (" ", "\n"):
                    raw = sep.join(order)
                    with self.subTest(raw=raw):
                        out, tail = self.tree("Result = "+raw+"\nLast=Wire").statements
                        n = out.expression
                        self.assertEqual((tail.name, n.op, n.source_text), ("LAST", op, raw))
                        self.assertEqual([x.source_text for x in n.operands], ["Wire"])
                        expected = []
                        for item in order:
                            if " BY " in item:
                                direction, value = item.split(" BY ")
                                expected.extend((direction, ("BY", value)))
                            elif item == "SEQUENTIAL":
                                expected.append(item)
                        actual = [(m[0], m[1].source_text) if isinstance(m, tuple) else m for m in n.modifiers]
                        self.assertEqual(actual, expected)

    def test_chained_input_and_source_extent(self):
        first = "(Grow Wire top by 2 bottom by 0.5)"
        for gap in (" ", "\n", "\n\n", "\n// between operations\n"):
            for last in ("SHRINK LEFT BY .25", "RIGHT BY .75 SHRINK"):
                rhs = first+gap+last
                out, tail = self.tree("X="+rhs+"\nTail { COPY X }").statements
                n = out.expression
                inner, = n.operands
                self.assertEqual((out.source_text, n.op, n.source_text, inner.op, inner.source_text, tail.name),
                                 ("X="+rhs, "SHRINK", rhs, "GROW", first, "TAIL"))
                self.assertEqual(inner.operands[0].source_text, "Wire")
                self.assertEqual(n.modifiers[1][1].source_text, last.split("BY ")[1].split()[0])

    def test_boundaries_and_qualified_names(self):
        raw = "GROW Wire TOP BY 2"
        for word in ("TOP", "SEQUENTIAL", "GROW", "SHRINK", "BY"):
            for sep in (" ", "\n"):
                for following in (word+"=Wire", word+" { COPY Wire }"):
                    out, next_node = self.tree("X="+raw+sep+following).statements
                    self.assertEqual((out.expression.source_text, next_node.source_text), (raw, following))
        for following in ("GROW Wire LEFT BY 1", "SHRINK BOTTOM BY 2 (Wire OR Mask)", "SEQUENTIAL OR Mask"):
            first, second = self.tree("Check { "+raw+"\n"+following+" }").statements[0].body
            self.assertEqual((first.source_text, second.source_text), (raw, following))
        for expr, value in (("GROW Lib::TOP LEFT BY Gap", "Gap"),
                            ('"RIGHT" GROW TOP BY "SEQUENTIAL"', '"SEQUENTIAL"'),
                            ("RIGHT BY Step*2 (Wire OR Mask) SHRINK", "Step*2"),
                            ("TOP BY abs(-1) Wire GROW", "abs(-1)"),
                            ("Wire LEFT BY (2+1) SEQUENTIAL GROW", "(2+1)")):
            node, = self.tree("X="+expr).statements
            self.assertEqual(node.expression.modifiers[1][1].source_text, value)

    def test_malformed_fields_recover_at_next_definition(self):
        for bad in ("GROW Wire", "GROW TOP BY 1", "GROW Wire SEQUENTIAL", "SHRINK Wire BY 2",
                    "GROW Wire TOP BY", "GROW Wire TOP BY LEFT BY 2", "GROW Wire TOP BY 1 BY 2",
                    "SHRINK Wire LEFT BY 1 SEQUENTIAL", "GROW Wire SEQUENTIAL TOP BY 1 SEQUENTIAL",
                    "SHRINK Wire TOP BY 1 LEFT"):
            with self.subTest(bad=bad):
                src = "Broken="+bad+"\nKeep=Wire\nTail { COPY Keep }"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual((len(ds), [n.name for n in tree.statements[1:]]), (1, ["KEEP", "TAIL"]))

    def test_adjacent_operations_do_not_exchange_directions(self):
        first = "GROW Wire TOP BY 1"
        for lhs, rhs, gap in ((first, "LEFT BY 2 SHRINK Metal", "\n"),
                              (first, "LEFT BY 2 Metal SHRINK", "\n"),
                              (first, "LEFT BY 2 SHRINK Metal", " "),
                              (first+" BOTTOM BY 3", "LEFT BY 2 SHRINK Metal", "\n"),
                              (first+" LEFT BY 2", "SHRINK Metal BOTTOM BY 3", "\n"),
                              (first+"\nLEFT BY 2", "SHRINK Metal BOTTOM BY 3", "\n"),
                              (first+"\nSEQUENTIAL", "SHRINK Metal RIGHT BY 2", "\n"),
                              ("SHRINK Wire TOP BY 2", "SEQUENTIAL GROW Metal BOTTOM BY -1", "\n")):
            with self.subTest(lhs=lhs,rhs=rhs,gap=gap):
                ops = self.tree("Check { "+lhs+gap+rhs+" }").statements[0].body
                self.assertEqual([x.source_text for x in ops], [lhs, rhs])
                self.assertEqual([n.operands[0].name for n in ops], ["WIRE", "METAL"])
        for gap in (" ", "\n"):
            src = first+gap+"LEFT BY 2 SHRINK"
            out, = self.tree("Check { "+src+" }").statements[0].body
            inner, = out.operands
            self.assertEqual((out.source_text, inner.source_text, out.modifiers[0]), (src, first, "LEFT"))

    def test_complete_reordered_rows_stay_separate(self):
        def cases(layer, a, b):
            for op in ("GROW", "SHRINK"):
                for order in permutations((op, layer, a, b)):
                    rhs = " ".join(order)
                    yield rhs, parse("X="+rhs, strict=True).statements[0].expression.to_dict(False)
        following = list(cases("MetalTwo", "RIGHT BY 3", "BOTTOM BY 4"))
        for lhs, expected in cases("MetalOne", "TOP BY 1", "LEFT BY 2"):
            src = "\n".join(f"Check{i} {{ {lhs}\n{rhs} }}" for i, (rhs, _) in enumerate(following))
            tree = self.tree(src)
            for rule, (rhs, other) in zip(tree.statements, following, strict=True):
                with self.subTest(lhs=lhs,rhs=rhs):
                    self.assertEqual([x.source_text for x in rule.body], [lhs, rhs])
                    self.assertEqual([x.to_dict(False) for x in rule.body], [expected, other])

    def test_layer_kinds_and_signed_distances(self):
        defs = "LAYER Wire 1\nVARIABLE Gap -2\nEdges=ANGLE Wire == 90\nErr=OFFGRID Wire 2\n"
        distance = "semantic.directional_size.distance"
        kind = "semantic.directional_size.layer_kind"
        for op in ("GROW", "SHRINK"):
            for value in ("-1", "Gap", "(0-2)", '"Gap"'):
                self.assertEqual(self.findings(defs+"X="+op+" Wire TOP BY "+value), [(distance, value)])
            for layer in ("Wire", "Edges", "10"):
                self.assertEqual(self.findings(defs+"X="+op+" "+layer+" LEFT BY -0 BOTTOM BY .25"), [])
            self.assertEqual(self.findings(defs+"X="+op+" Err TOP BY 2"), [(kind, "Err")])
        self.assertEqual(self.findings(defs+"X=Edges GROW LEFT BY -1 SEQUENTIAL"), [(kind, "Edges")])
        self.assertEqual(self.findings(defs+"X=Wire GROW LEFT BY Gap RIGHT BY -1 SEQUENTIAL"), [])
        self.assertEqual(self.findings(defs+"A=SHRINK Edges LEFT BY 1\nX=GROW A BOTTOM BY -1 SEQUENTIAL"), [])

    def test_only_conclusive_prior_facts(self):
        defs = "LAYER Wire 1\n"
        distance = "semantic.directional_size.distance"
        kind = "semantic.directional_size.layer_kind"
        for b, expected in (("-2", [(distance, "V")]), ("3", [])):
            self.assertEqual(self.findings(defs+"#IFDEF Switch\nVARIABLE V -2\n#ELSE\nVARIABLE V "+b+
                                           "\n#ENDIF\nX=SHRINK Wire LEFT BY V"), expected)
        for b, expected in (("ANGLE Wire == 90", [(kind, "E")]), ("GROW Wire TOP BY 1", [])):
            self.assertEqual(self.findings(defs+"#IFDEF Switch\nE=ANGLE Wire == 90\n#ELSE\nE="+b+
                                           "\n#ENDIF\nX=E GROW TOP BY -1 SEQUENTIAL"), expected)
        for tail in ("DMACRO Example V E { X=GROW E LEFT BY V SEQUENTIAL\nY=SHRINK Wire TOP BY V }",
                     "[PROPERTY V, E\n X=GROW E LEFT BY -1 SEQUENTIAL\n Y=SHRINK Wire TOP BY V\n]"):
            self.assertEqual(self.findings(defs+"VARIABLE V -2\nE=ANGLE Wire == 90\n"+tail), [])
        self.assertEqual(self.findings(defs+"X=GROW Wire TOP BY Later\nVARIABLE Later -3"), [])
