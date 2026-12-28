"""Continuation and statement ownership for qualified extraction selectors."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEADS = ("PEX EXTRACT INCLUDE", "PEX EXTRACT EXCLUDE")
SYNTAX = "validation.parse_error"


class NetSelectorBoundaryTests(CrossParserChecks):
    def test_wrapped_selectors(self):
        for head in HEADS:
            for options, raw, name in (
                ("", 'LaYoUtNaMeS // wrap\r\n::"Bit Z"', 'LaYoUtNaMeS::"Bit Z"'),
                ("SOURCENAMES ", "Recursive\n: 007", "Recursive:007"),
                ("TOPLEVEL ", 'Layer\n\n::Part\n:03', "Layer::Part:03"),
                ("LAYOUTNAMES RECURSIVE ", '"Bus Z"\n::"Wire?"', '"Bus Z"::"Wire?"'),
                ("", "Copy:Sub // wrap\n::LayoutNames", "Copy:Sub::LayoutNames"),
            ):
                with self.subTest(head=head, raw=raw):
                    prefix = head + " " + options
                    src = prefix + raw + " NextZ"
                    node, = self.trees(src)[0].statements
                    *flags, net, last = node.arguments
                    self.assertEqual([flag.kind for flag in flags], options.split())
                    self.assertIsInstance(net, ast.TraceName)
                    self.assertEqual((net.name, net.source_text, last.name), (name, raw, "NextZ"))
                    self.assertEqual((net.start_offset, net.end_offset), (len(prefix), len(prefix + raw)))
                    self.check(src)

    def test_global_exclusion_matches_either_spelling(self):
        for selected, requested in (('GroupZ // wrap\n::"PinZ"', 'groupz::pinz'),
                                    ('GroupZ:03', 'GroupZ\n:03')):
            src = f"PEX EXTRACT EXCLUDE {selected}\nPEX NETLIST GLOBAL NETS {requested}"
            self.trees(src)
            self.check(src)

    def test_following_statement(self):
        for head in HEADS:
            row = head + " WireZ\n::SignalZ Recursive\n:12"
            for following in ("Recursive\n::KeepZ = COPY 1", "LeftZ\n:03 AND 2",
                              "RuleZ { COPY 1 }", "LAYER KeptZ 17"):
                with self.subTest(head=head, following=following):
                    first, second = self.trees(row + "\n" + following)[0].statements
                    self.assertEqual((first.source_text, second.source_text), (row, following))

    def test_invalid_continuation_keeps_next_statement(self):
        for head in HEADS:
            for raw, site in (("WireZ\n::", "::"), ("Layer // wrap\n:", ":"),
                              ("WireZ\n::\nPinZ", "::"), ("BadZ? Layer\n::PartZ", "BadZ?"),
                              ("ScopeZ\n::PinZ:", ":"), ("WireZ\n::PinZ?", "PinZ?"),
                              ('WireZ\n::"open', '"open')):
                with self.subTest(head=head, raw=raw):
                    row = head + " " + raw
                    following = "KeptZ = COPY 1"
                    src = row + "\n" + following
                    self.check(src, SYNTAX, site)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                         [("ErrorNode", (0, len(row))), ("LayerAssignment", (len(row)+1, len(src)))])

    def test_xact_still_requires_inline_qualifier(self):
        self.check("PEX XACT LEFDEF IGNORE WireZ\n::PinZ", SYNTAX, "::")
