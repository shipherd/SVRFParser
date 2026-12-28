"""Accumulated ratios and their DFM property equivalents in the optional reference."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import chapter_blocks, reference_pages


ACCUMULATE = "NET AREA RATIO ACCUMULATE"
NARAC = "DFM NARAC"

# Match the assignment forms in these listings, including continued brackets.
_ASSIGN = re.compile(
    r"(?P<dest>\w+)\s*=\s*"
    r"(?P<head>NET\s+AREA\s+RATIO(?:\s+ACCUMULATE)?|DFM\s+(?:NARAC|PROPERTY(?:\s+NET)?))\s+"
    r"(?P<inputs>\w+(?:\s+(?!(?:BY|NODAL|OVERLAP)\b)\w+)?)\s*"
    r"(?:(?P<bound>(?P<cmp>>=?|!=)\s*(?P<number>\d+))\s*"
    r"(?P<formula>\[[^][]+\])(?:\s+(?P<flag>ACCUMULATE)\b)?"
    r'|BY\s+(?P<label>"\w+")'
    r"|(?P<options>(?:(?:NODAL|MULTI|OVERLAP)\s+)*)(?P<defs>\[[^][]+\](?:\s*\[[^][]+\])*))", re.I)
_WORD = re.compile(r"\w+")
_BRACKET = re.compile(r"\[\s*(?:(\w+)\s*=\s*)?([^][]+?)\s*\]")
# Look ahead so a wrapped NARAC call and its enclosing function both have source sites.
_CALL = re.compile(r"\b(?=(?P<call>(?P<name>\w+)\s*\(\s*(?P<arg>\w+(?:\s*\(\s*\w+\s*\))?)"
                   r"(?:\s*,\s*(?P<label>\w+))?\s*\)))")


def _code(src):
    return re.sub(r"//[^\r\n]*", lambda m: " " * len(m[0]), src)


class NaracLabelTests(CrossParserChecks):
    def test_only_direct_quoted_narac_labels_are_literals(self):
        prefix = "LAYER Seed 1\nOut = "
        self.check(prefix + 'DFM NARAC Seed BY "Missing"')
        self.check(prefix + 'DFM NARAC Unknown BY "Missing"', "semantic.reference.undefined", "Unknown")
        for body, site in (("DFM NARAC Seed BY Missing", "Missing"),
                           ('DFM NARAC Seed BY ("Missing" + 1)', '"Missing"'),
                           ('EXPAND EDGE Seed BY "Missing"', '"Missing"')):
            with self.subTest(operation=body.split(" BY ")[0]):
                self.check(prefix + body, "semantic.reference.scalar_undefined", site)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceAreaAccumulate(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={ACCUMULATE, NARAC}))
        cls.fragment, = pages[ACCUMULATE]
        cls.direct, cls.converted = pages[NARAC]
        _, cls.function = chapter_blocks(root, "NARAC")
        cls.incremental, = (s for s in chapter_blocks(root, "DRC Incremental Connect")
                            if re.search(r"\bNET\s+AREA\s+RATIO\s+ACCUMULATE\b", _code(s), re.I))

    def test_omitted_tail_is_not_a_full_example(self):
        prefix, marker, tail = self.fragment.partition("...")
        self.assertEqual((marker, tail.strip()), ("...", ""))
        # The complete counterpart is already exercised unchanged under DFM NARAC.
        self.assertTrue(prefix.rstrip() == self.direct.rstrip())

    def test_dfm_narac_examples(self):
        for index, (src, count) in enumerate(((self.direct, 3), (self.converted, 7)), 1):
            with self.subTest(block=index):
                self._check_listing(src, count)

    def test_chapter_listings(self):
        self.assertEqual(len(re.findall(r"\bNARAC\s*\(", _code(self.function), re.I)), 3)
        for title, src in (("NARAC", self.function), ("DRC Incremental Connect", self.incremental)):
            with self.subTest(chapter=title):
                self._check_listing(src, 3)

    def _check_listing(self, src, count):
        code = _code(src)
        matches = list(_ASSIGN.finditer(code))
        self.assertEqual(len(matches), count)
        _, roots = self.trees(src)
        for root in roots:
            assignments = [n for n in descendants(root) if n["type"] == "LayerAssignment"]
            properties = {}
            for m, assignment in zip(matches, assignments, strict=True):
                self.assertEqual(offsets(assignment), m.span())
                self.assertEqual(assignment["name"], m["dest"].upper())
                op = assignment["expression"]
                head = " ".join(m["head"].upper().split())
                self.assertEqual((op["type"], op["op"], offsets(op)), ("DRCOp", head, (m.start("head"), m.end())))
                inputs = list(_WORD.finditer(code, *m.span("inputs")))
                for layer, word in zip(op["operands"], inputs, strict=True):
                    self.assertEqual((layer["type"], layer["name"], offsets(layer)),
                                     ("LayerRef", word[0].upper(), word.span()))
                if head.startswith("NET AREA RATIO"):
                    self._check_ratio(code, m, op)
                    continue
                self.assertFalse(op["constraints"])
                if head == NARAC:
                    (key, label), = op["modifiers"]
                    self.assertEqual((key, label["type"], offsets(label)), ("BY", "StringLiteral", m.span("label")))
                    self.assertEqual(label["value"], m["label"][1:-1])
                    self.assertIn(label["value"], properties[m["inputs"].upper()])
                else:
                    properties[m["dest"].upper()] = self._check_properties(code, m, op["modifiers"])

    def _check_properties(self, code, m, mods):
        options = list(_WORD.finditer(code, *m.span("options")))
        for option, word in zip(mods[:len(options)], options, strict=True):
            self._check_option(option, word[0].upper(), word.span())
        defs = _BRACKET.finditer(code, *m.span("defs"))
        labels = set()
        for prop, site in zip(mods[len(options):], defs, strict=True):
            self.assertEqual((prop["type"], offsets(prop)), ("DfmPropertyDefinition", site.span()))
            name = prop["name"]
            self.assertEqual((name["type"], name["value"], offsets(name)), ("StringLiteral", site[1], site.span(1)))
            labels.add(site[1])
            self._check_expression(code, site.span(2), prop["expression"])
        return labels

    def _check_option(self, option, kind, span):
        self.assertEqual((option["type"], option["kind"], option["arguments"], offsets(option)),
                         ("GeometryOption", kind, [], span))

    def _check_ratio(self, code, m, op):
        bound, = op["constraints"]
        number = bound["value"]
        self.assertEqual((bound["type"], bound["op"], offsets(bound)), ("Constraint", m["cmp"], m.span("bound")))
        self.assertEqual((number["type"], number["value"], offsets(number)),
                         ("NumberLiteral", int(m["number"]), m.span("number")))
        bracket, *flags = op["modifiers"]
        self.assertEqual((bracket["type"], offsets(bracket)), ("BracketExpr", m.span("formula")))
        expr, = bracket["items"]
        site = _BRACKET.fullmatch(code, *m.span("formula"))
        self._check_expression(code, site.span(2), expr)
        if m["flag"]:
            flag, = flags
            self._check_option(flag, "ACCUMULATE", m.span("flag"))
        else:
            self.assertFalse(flags)
            self.assertEqual(op["op"], ACCUMULATE)
            operator = re.search(r"\+|&&", m["formula"])
            self.assertEqual((expr["type"], expr["op"]), ("BinaryOp", operator[0]))
            for side, layer in zip(("left", "right"), m["inputs"].upper().split(), strict=True):
                call = expr[side]
                self.assertEqual((call["type"], call["name"], call["args"][0]["name"]), ("FuncCall", "VALUE", layer))

    def _check_expression(self, code, span, expr):
        self.assertEqual(offsets(expr), span)
        calls = [n for n in descendants(expr) if n["type"] == "FuncCall"]
        for call, m in zip(calls, _CALL.finditer(code, *span), strict=True):
            self.assertEqual((call["name"], offsets(call)), (m["name"].upper(), m.span("call")))
            arg, *labels = call["args"]
            self.assertEqual(offsets(arg), m.span("arg"))
            if "(" in m["arg"]:
                self.assertEqual((arg["type"], arg["name"]), ("FuncCall", "NARAC"))
            else:
                self.assertEqual((arg["type"], arg["name"]), ("LayerRef", m["arg"].upper()))
            if m["label"]:
                label, = labels
                self.assertEqual((label["type"], label["value"], offsets(label)),
                                 ("StringLiteral", m["label"], m.span("label")))
            else:
                self.assertFalse(labels)

    def test_validation_with_declared_inputs(self):
        # Only the adapted validation cases supply the omitted original layers.
        for title, index, src in ((NARAC, 1, self.direct), (NARAC, 2, self.converted),
                                  ("NARAC", 2, self.function), ("DRC Incremental Connect", 6, self.incremental)):
            with self.subTest(topic=title, block=index):
                code = _code(src).upper()
                rows = list(_ASSIGN.finditer(code))
                inputs = {name for m in rows for name in m["inputs"].split()}
                for line in re.findall(r"(?m)^[ \t]*CONNECT[ \t]+(.*)$", code):
                    inputs.update(line.split())
                originals = inputs - {"BY"} - {m["dest"] for m in rows}
                prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(originals), 1))
                self.check(prefix + src)
