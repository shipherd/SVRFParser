"""Worked edge, flattening and net-area operations from the local reference."""
import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import chapter_blocks, reference_pages


def declared(src, *names):
    return "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1)) + src


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceEdgeOperations(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        titles = {"INSIDE EDGE", "NOT TOUCH EDGE", "FLATTEN", "NET AREA"}
        cls.pages = dict(reference_pages(cls.root, titles=titles))

    def match_block(self, src, pattern):
        code = re.sub(r"(?://|@)[^\r\n]*", lambda m: " " * len(m[0]), src)
        m = re.fullmatch(r"\s*" + pattern + r"\s*", code, re.I | re.ASCII)
        self.assertIsNotNone(m)
        return m

    def assignment(self, node, m):
        self.assertEqual((node["type"], node["name"], offsets(node)),
                         ("LayerAssignment", m["target"].upper(), m.span("assignment")))
        return node["expression"]

    def layer(self, node, m, key):
        self.assertEqual((node["type"], node["name"], offsets(node)),
                         ("LayerRef", m[key].upper(), m.span(key)))

    def bound(self, op, m):
        constraint, = op["constraints"]
        value = constraint["value"]
        self.assertEqual((constraint["type"], constraint["op"], offsets(constraint)[0]),
                         ("Constraint", m["cmp"], m.start("cmp")))
        self.assertEqual((value["type"], value["value"], offsets(value)),
                         ("NumberLiteral", float(m["value"]), m.span("value")))

    def check_inputs(self, src, m):
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *m.span(key))
                                     for key in ("left", "right")])
        self.check(declared(src, m["left"], m["right"]))

    def check_infix(self, src, head):
        words = r"\s+".join(head.split())
        m = self.match_block(src, r"(?P<assignment>(?P<target>\w+)\s*=\s*"
                             r"(?P<expr>(?P<left>\w+)\s+" + words + r"\s+(?P<right>\w+)))")
        _, roots = self.trees(src)
        for root in roots:
            stmt, = root["statements"]
            op = self.assignment(stmt, m)
            self.assertEqual((op["type"], op["op"], offsets(op)), ("BinaryOp", head, m.span("expr")))
            self.layer(op["left"], m, "left")
            self.layer(op["right"], m, "right")
        self.check_inputs(src, m)

    def test_inside_edge(self):
        src, = self.pages["INSIDE EDGE"]
        self.check_infix(src, "INSIDE EDGE")

    def test_not_touch_edge_split_label_adaptation(self):
        # The second diagram label is printed as two tokens, unlike the first.
        # Join just that label; the unmodified listing is not a complete deck.
        raw, = self.pages["NOT TOUCH EDGE"]
        m = self.match_block(raw, r"\w+\s*=\s*(?P<stem>[A-Z_]+)\d+\s+NOT\s+TOUCH\s+EDGE\s+"
                             r"(?P=stem)(?P<gap>[ \t]+)(?P<number>\d+)")
        self.check_diagnostics(raw, [("validation.parse_error", "error", *m.span("number"))])
        src = raw[:m.start("gap")] + raw[m.end("gap"):]
        self.check_infix(src, "NOT TOUCH EDGE")

    def test_flatten_rule(self):
        src, = self.pages["FLATTEN"]
        # The other preformatted block is descriptive prose, not a rule.
        _, example = chapter_blocks(self.root, "Flatten")
        self.assertTrue(src == example)
        m = self.match_block(src, r"(?P<rule>(?P<name>[\w.]+)\s*\{\s*"
                             r"(?P<assignment>(?P<target>\w+)\s*=\s*"
                             r"(?P<ext>EXT\s+(?P<left>\w+)\s+(?P<right>\w+)\s*"
                             r"(?P<cmp><)\s*(?P<value>\d+)\s+ABUT\s*<\s*(?P<abut>\d+)"
                             r"\s+SINGULAR\s+REGION))\s+"
                             r"(?P<flat>FLATTEN\s+(?P<input>(?P=target)))\s*\})")
        _, roots = self.trees(src)
        for root in roots:
            rule, = root["statements"]
            self.assertEqual((rule["type"], rule["name"], offsets(rule)),
                             ("RuleCheckBlock", m["name"].upper(), m.span("rule")))
            stmt, flat = rule["body"]
            ext = self.assignment(stmt, m)
            self.assertEqual((ext["type"], ext["op"], offsets(ext)), ("DRCOp", "EXT", m.span("ext")))
            left, right = ext["operands"]
            self.layer(left, m, "left")
            self.layer(right, m, "right")
            self.bound(ext, m)
            self.assertEqual(ext["modifiers"], ["ABUT<" + m["abut"], "SINGULAR", "REGION"])
            self.assertEqual((flat["type"], flat["op"], offsets(flat)), ("UnaryOp", "FLATTEN", m.span("flat")))
            self.layer(flat["operand"], m, "input")
        self.check_inputs(src, m)

    def test_net_area_with_connect(self):
        src, = self.pages["NET AREA"]
        m = self.match_block(src, r"(?P<connect>CONNECT\s+(?P<left>\w+)\s+(?P<right>\w+)\s+BY\s+(?P<via>\w+))"
                             r"\s+(?P<assignment>(?P<target>\w+)\s*=\s*"
                             r"(?P<expr>NET\s+AREA\s+(?P<input>(?P=right))\s*(?P<cmp>>)\s*(?P<value>\d+)))")
        _, roots = self.trees(src)
        for root in roots:
            connect, stmt = root["statements"]
            self.assertEqual((connect["type"], offsets(connect), connect["layers"], connect["via_layer"]),
                             ("Connect", m.span("connect"), [m["left"].upper(), m["right"].upper()], m["via"].upper()))
            op = self.assignment(stmt, m)
            self.assertEqual((op["type"], op["op"], offsets(op), op["modifiers"]),
                             ("DRCOp", "NET AREA", m.span("expr"), []))
            layer, = op["operands"]
            self.layer(layer, m, "input")
            self.bound(op, m)
        self.check_diagnostics(src, [
            ("semantic.connect.unknown_layer", "error", *m.span("left")),
            ("semantic.connect.unknown_layer", "error", *m.span("right")),
            ("semantic.connect.unknown_via", "error", *m.span("via")),
            ("semantic.reference.undefined", "error", *m.span("input")),
        ])
        self.check(declared(src, m["left"], m["right"], m["via"]))


class EdgeOperationForms(CrossParserChecks):
    def test_edge_polarity_and_endpoints(self):
        for head in ("INSIDE EDGE", "NOT INSIDE EDGE", "TOUCH EDGE", "NOT TOUCH EDGE"):
            endings = ("", "ENDPOINT ALSO", "ENDPOINT ONLY") if "TOUCH" in head else ("",)
            for ending in endings:
                for base in (f"{head} copper gate", f"copper {head} gate"):
                    expr = (base + " " + ending).rstrip()
                    with self.subTest(expr=expr):
                        src = "result = " + expr
                        _, roots = self.trees(src)
                        for root in roots:
                            stmt, = root["statements"]
                            op = stmt["expression"]
                            self.assertEqual((op["op"], offsets(op)), (head, (src.index(expr), len(src))))
                            if ending:
                                self.assertEqual((op["type"], op["modifiers"], op["constraints"]),
                                                 ("DRCOp", ending.split(), []))
                                operands = op["operands"]
                            else:
                                self.assertEqual(op["type"], "BinaryOp")
                                operands = (op["left"], op["right"])
                            for node, name in zip(operands, ("copper", "gate"), strict=True):
                                start = src.index(name)
                                self.assertEqual((node["type"], node["name"], offsets(node)),
                                                 ("LayerRef", name.upper(), (start, start + len(name))))
                        self.check(declared(src, "copper", "gate"))

    def test_incomplete_operations(self):
        for expr in ("INSIDE EDGE copper", "copper INSIDE EDGE", "NOT TOUCH EDGE copper",
                     "copper NOT TOUCH EDGE", "FLATTEN", "NET AREA copper >"):
            with self.subTest(expr=expr):
                self.check(declared("result = " + expr, "copper"), "validation.parse_error")
        self.check("result = NET AREA > 0", "semantic.drc.missing_operand", "NET AREA > 0")
        self.check(declared("result = NET AREA copper", "copper"),
                   "semantic.drc.missing_constraint", "NET AREA copper")
        self.check(declared("result = NOT TOUCH EDGE copper gate ENDPOINT BOTH", "copper", "gate"),
                   "validation.parse_error", "ENDPOINT")
