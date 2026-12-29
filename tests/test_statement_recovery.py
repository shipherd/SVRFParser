"""Removing a group closer must not change subsequent statements."""

import json
import os
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


OPS = ("AND", "OR", "XOR")
BREAKS = ("\n", "\r\n")


class StatementRecoveryTests(CrossParserChecks):
    def recovered(self, source, openings):
        tree, diagnostics = parse_with_diagnostics(source)
        expected = [("parser.parse_error", i, i + 1) for i in openings]
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics], expected)
        with self.assertRaises(ParseError) as raised:
            parse(source, strict=True)
        self.assertEqual(raised.exception.token.offset, openings[0])
        roots = [tree.to_dict()]
        if os.getenv("SVRF_NATIVE_EXE"):
            roots.append(json.loads(self.native(source, "--ast", "--spans")))
            for flags, want in (((), expected), (("--strict",), expected[:1])):
                ds = json.loads(self.native(source, *flags, "--diagnostics", rc=int(bool(flags))))
                self.assertEqual([(d["code"], d["start_offset"], d["end_offset"]) for d in ds], want)
        return tree, roots

    def test_following_statements_are_independent(self):
        for nl, op in product(BREAKS, OPS):
            with self.subTest(nl=nl, op=op):
                bad = "X = (A " + op
                tails = ("B = COPY C", 'Scope::Next = (C OR D)', '"Next" = COPY C',
                         "LAYER Kept 2", "DRC MAXIMUM RESULTS 100", "Q::R { COPY C }",
                         "COPY C", "COPY 1", f"[PROPERTY P{nl}P = 1{nl}]", f"#IFDEF F{nl}B = C{nl}#ENDIF")
                gap = nl + "  "
                source = ""
                openings = []
                for tail in tails:
                    openings.append(len(source) + bad.index("("))
                    source += bad + gap + tail + nl
                tree, roots = self.recovered(source, openings)
                self.assertEqual(len(tree.statements), 2 * len(tails))
                for i, tail in enumerate(tails):
                    error, kept = tree.statements[2*i:2*i+2]
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual(error.source_text, bad)
                    control, = parse(tail, strict=True).statements
                    self.assertTrue(kept.structurally_equal(control), tail)
                    start = openings[i] - bad.index("(")
                    end = start + len(bad)
                    for root in roots:
                        skipped, following = root["statements"][2*i:2*i+2]
                        self.assertEqual((skipped["type"], offsets(skipped)), ("ErrorNode", (start, end)))
                        self.assertEqual(following["type"], control.to_dict(False)["type"])
                        self.assertEqual(offsets(following), (end + len(gap), end + len(gap + tail)))

    def test_nested_groups_stop_before_balanced_assignment(self):
        source = "X = (A OR (B AND\nNext = (C OR D)"
        tree, roots = self.recovered(source, [source.index("(B")])
        self.assertEqual(tree.statements[1].expression.op, "OR")
        for root in roots:
            error, kept = root["statements"]
            self.assertEqual(offsets(error), (0, source.index("\n")))
            self.assertEqual(kept["name"], "NEXT")

    def test_unclosed_variable_keeps_following_statements(self):
        for nl in BREAKS:
            for bad in ("VARIABLE Gain abs(2", "VARIABLE Gain max(1,", "VARIABLE Gain (1 +",
                        f"VARIABLE Gain max(1,{nl}  2", f"VARIABLE Gain (2 +{nl}  1"):
                with self.subTest(nl=nl, bad=bad):
                    source = nl.join((bad, "LAYER Kept 2", "Next = COPY Kept"))
                    tree, diagnostics = parse_with_diagnostics(source)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    with self.assertRaises(ParseError):
                        parse(source, strict=True)
                    roots = [tree.to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(source, "--ast", "--spans")))
                        ds = json.loads(self.native(source, "--diagnostics"))
                        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics],
                                         [(d["code"], d["start_offset"], d["end_offset"]) for d in ds])
                    for root in roots:
                        error, layer, after = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((layer["type"], layer["name"], after["name"]), ("LayerDef", "KEPT", "NEXT"))

    def test_unclosed_variable_keeps_block_boundaries(self):
        for head in ("Check {", "DMACRO Calc {"):
            with self.subTest(head=head):
                source = "\n".join((head, "VARIABLE Gain abs(2", "B = COPY C",
                                    "VARIABLE K (1 + 2", "}", "Y = COPY D"))
                tree, diagnostics = parse_with_diagnostics(source)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"] * 2)
                roots = [tree.to_dict()]
                if os.getenv("SVRF_NATIVE_EXE"):
                    roots.append(json.loads(self.native(source, "--ast", "--spans")))
                for root in roots:
                    block, after = root["statements"]
                    self.assertEqual([item["type"] for item in block["body"]],
                                     ["ErrorNode", "LayerAssignment", "ErrorNode"])
                    self.assertEqual((block["body"][1]["name"], after["name"]), ("B", "Y"))

    def test_balanced_variable_keeps_multiline_operands(self):
        for nl in BREAKS:
            source = nl.join(("VARIABLE Gain max(1,", "  LAYER)", "VARIABLE K (2 +", "  1)", "Next = COPY C"))
            tree, _ = self.trees(source)
            self.assertEqual([stmt.name for stmt in tree.statements], ["GAIN", "K", "NEXT"])

    def test_missing_closer_at_eof_keeps_zero_width_location(self):
        source = "X = (A"
        self.check(source, "validation.parse_error", "")

    def test_bad_edge_delimiter_keeps_its_constraint(self):
        broken = "X = ENC A ( B ] < 1"
        source = broken + "\nNext = COPY B"
        tree, _ = parse_with_diagnostics(source)
        roots = [tree.to_dict()]
        if os.getenv("SVRF_NATIVE_EXE"):
            roots.append(json.loads(self.native(source, "--ast", "--spans")))
        for root in roots:
            error, kept = root["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(broken))))
            self.assertEqual(kept["name"], "NEXT")

    def test_recovery_keeps_enclosing_brace(self):
        for nl, head in product(BREAKS, ("Check {", "DMACRO Calc {")):
            with self.subTest(nl=nl, head=head):
                bad = "X = (A AND"
                source = nl.join((head, bad, "B = COPY C", bad, "}", "Y = COPY D"))
                tree, roots = self.recovered(source, [source.index("("), source.rindex("(")])
                block, after = tree.statements
                self.assertEqual([item.source_text for item in block.body], [bad, "B = COPY C", bad])
                self.assertEqual(after.name, "Y")
                for root in roots:
                    block, after = root["statements"]
                    self.assertEqual([item["type"] for item in block["body"]],
                                     ["ErrorNode", "LayerAssignment", "ErrorNode"])
                    self.assertEqual((block["body"][1]["name"], after["name"]), ("B", "Y"))

    def test_balanced_multiline_groups_keep_their_operands(self):
        for nl, op in product(BREAKS, OPS):
            with self.subTest(nl=nl, op=op):
                rows = (f"X = (A {op} COPY B)", f"Y = ((A {op} (B OR C)) AND D)",
                        f'Z = (A {op} "LAYER")', "Q::R { COPY X }")
                source = nl.join(rows).replace(op + " ", op + nl)
                tree, _ = self.trees(source)
                self.assertTrue(tree.structurally_equal(parse(nl.join(rows), strict=True)))
