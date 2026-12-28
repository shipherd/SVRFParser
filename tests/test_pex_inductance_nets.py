"""Net and pin roles, numeric radii and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PAIR = "PEX INDUCTANCE DIFFERENTIAL PAIR"
VICTIM = "PEX INDUCTANCE VICTIM"
PATH = "PEX INDUCTANCE VICTIM PATH"
SOURCE = 'SOURCE PATH "InputNetlist"\nSOURCE PRIMARY Chip'
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"


class PexInductanceNets(CrossParserChecks):
    def test_literal_roles_and_spans(self):
        rows = (
            (PAIR, ("LeftMix", "RightMix")),
            (PAIR, ("LayOutNames", "Layer::SideA", '"Right/B"')),
            (PAIR, ("SourceNames::Hi", "LayoutNames::Lo")),
            (VICTIM, ("Path::NetA",)),
            (VICTIM, ("?Chan?X", "1.5")),
            (VICTIM, ("00", "Dev::Tap", "source")),
            (VICTIM, ("layoutnames", '"Route/A"', '"Drv/Pin"', "port", "2e-3")),
            (PATH, ("WireX", "DrvA", "gate", "RxB", "drain")),
            (PATH, ("LayoutNames", '"PATH"', "A1", "port", "Layer::B", '"sink"', ".25")),
        )
        for title, fields in rows:
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(title=title, fields=fields, gap=gap):
                    src = gap.join((*title.lower().split(), *fields))
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    for arg, word in zip(node.arguments, fields, strict=True):
                        self.assertEqual(src[arg.start_offset:arg.end_offset], word)
                        if word.upper() == "LAYOUTNAMES":
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), ("LAYOUTNAMES", []))
                        elif word.startswith('"'):
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, word[1:-1])
                        elif word in {"1.5", "2e-3", ".25"}:
                            self.assertIsInstance(arg, ast.NumberLiteral)
                            self.assertEqual(arg.value, float(word))
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, word)

    def test_radii_and_scalar_references(self):
        for prefix in (VICTIM + " WireX", VICTIM + " WireX Drv pin", PATH + " WireX Drv pin Load tap"):
            with self.subTest(prefix=prefix):
                src = "VARIABLE Scope::Rad 2\n" + prefix + "\nScope::Rad"
                tree, _ = self.trees(src)
                self.check(src)
                self.assertIsInstance(tree.statements[-1].arguments[-1], ast.LayerRef)
                self.check(prefix + " MissingRad", "semantic.reference.scalar_undefined", "MissingRad")
                self.check(prefix + " 1 / 0", "semantic.numeric.domain", "1 / 0")
                for radius in ("0", "-.5", "(Rad - 4) * 2"):
                    src = "VARIABLE Rad 3\n" + prefix + " " + radius
                    self.trees(src)
                    self.check(src, INVALID, radius)

    def test_grouped_radius_or_layer_operation(self):
        row = VICTIM + " WireX"
        for op in ("+", "-", "*", "/"):
            with self.subTest(op=op):
                radius = f"(8 - 2) {op} 3"
                src = row + "\n" + radius + " Keep = COPY 1"
                tree, _ = self.trees(src)
                self.check(src)
                directive, kept = tree.statements
                net, value = directive.arguments
                self.assertEqual(net.name, "WireX")
                self.assertIsInstance(value, ast.BinaryOp)
                self.assertEqual((value.op, value.source_text), (op, radius))
                self.assertEqual(kept.source_text, "Keep = COPY 1")
        tree, _ = self.trees(row + " (1) AND 2")
        self.assertEqual([n.source_text for n in tree.statements], [row, "(1) AND 2"])

    def test_names_and_tags(self):
        for row, site in ((PAIR + ' Pn "Pn"', '"Pn"'), (PAIR + ' "" Other', '""'),
                          (VICTIM + ' ""', '""'), (VICTIM + ' N1 "" gate', '""'),
                          (VICTIM + " N1 Drv BadTag", "BadTag"),
                          (PATH + ' N1 Tx gate Rx "Upper"', '"Upper"'),
                          (PATH + ' N1 Tx "" Rx port', '""')):
            with self.subTest(row=row):
                self.trees(row)
                self.check(row, INVALID, site)

    def test_source_prerequisites(self):
        for head, body in ((PAIR, "A1 A2"), (VICTIM, "A1"), (PATH, "A1 Tx pin Rx port")):
            row = head + " sOurceNames " + body
            with self.subTest(head=head):
                self.trees(row + "\n" + SOURCE)
                self.check(row + "\n" + SOURCE)
                for src in (row, "SOURCE PRIMARY Chip\n" + row, "SOURCE PATH db\n" + row):
                    self.check(src, "semantic.pex.inductance_source", "sOurceNames")
                self.check("#IFDEF A\n" + SOURCE + "\n#ENDIF\n" + row,
                           "semantic.pex.inductance_source", "sOurceNames", strict=False, severity="warning")
                self.check("#IFDEF A\n" + row + "\n" + SOURCE + "\n#ENDIF")

    def test_supply_scope_and_order(self):
        row = PAIR + " TxA ReturnA"
        for supply in ('PEX GROUND "ReturnA"', "PEX POWER LAYOUT ReturnA"):
            with self.subTest(supply=supply):
                self.check(supply + "\n" + row, "semantic.pex.inductance_supply", "ReturnA")
                self.check("#IFDEF Active\n" + row + "\n#ELSE\n" + supply + "\n#ENDIF")
        self.check(row + "\nPEX POWER txa", "semantic.pex.inductance_supply", "TxA")
        self.check(row + "\nPEX POWER SOURCE TxA", "semantic.pex.supply_source", "SOURCE")
        self.check(row + "\nPEX POWER SOURCE TxA\n" + SOURCE)
        self.check(row + "\nLAYER TxA 17\nPEX GROUND LAYER TxA")

    def test_statement_boundaries(self):
        for row in (PAIR + " PosA NegB", VICTIM + " NetA", VICTIM + " NetA 5",
                    PATH + " NetA Tx gate Rx port"):
            for following in ("LayoutNames = COPY 1", "SourceNames::New = COPY 2",
                              "Path { COPY 1 }", "1 AND 2", "LAYER Keep 7", "SOURCE PRIMARY Chip"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = row + gap + following
                        tree, _ = self.trees(src)
                        self.check(src)
                        self.assertEqual([n.source_text for n in tree.statements], [row, following])

    def test_malformed_fields(self):
        for row in (PAIR, PAIR + " A", VICTIM, VICTIM + " LAYOUTNAMES", VICTIM + ' A "Drv"',
                    PATH, PATH + " A Tx gate", PATH + " A Tx gate Rx"):
            with self.subTest(row=row):
                self.check(row, SYNTAX, "")
        for row, site in ((PAIR + " A B C", "C"), (PAIR + " A SOURCENAMES", "SOURCENAMES"),
                          (VICTIM + " LAYOUTNAMES SOURCENAMES W", "SOURCENAMES"),
                          (VICTIM + " Root/W", "Root"), (VICTIM + " A Drv 5", "5"),
                          (VICTIM + " A Tx tag 4\n5", "5"), (VICTIM + " A 3 [ K = 4 ]", "["),
                          (PATH + ' A D gate R port "2"', '"2"'), (PATH + " A D gate R port 1 extra", "extra")):
            with self.subTest(row=row):
                self.check(row, SYNTAX, site)

    def test_recovery_keeps_following_statement(self):
        for row, gap, following, site in (
            (PAIR + " A", " ", "SourceNames::Next = COPY 1", "SourceNames"),
            (VICTIM, " ", "PATH = COPY 1", "PATH"),
            (VICTIM + ' W "Drv"', " ", "SOURCE PRIMARY Chip", "SOURCE"),
            (PATH + " W\nP1 tag P2", "\n", "LayoutNames { COPY 1 }", "LayoutNames"),
            (PAIR + " A B\nBad::Layer", " ", "Next = COPY 1", "Bad"),
            (VICTIM + " W 2 [ X = 3 ]", " ", "Next = COPY 1", "["),
            (VICTIM + " W 1 +", "\n", "Next = COPY 1", "1"),
            (VICTIM + " W Drv::", "\n", "Next = COPY 1", "::"),
            (PATH + " W D pin R tap (2 +", " ", "Next = COPY 1", "("),
        ):
            with self.subTest(row=row):
                src = row + gap + following
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, following))
                pos = src.index(site)
                self.check_diagnostics(src, [(SYNTAX, "error", pos, pos + len(site))])
                if os.getenv("SVRF_NATIVE_EXE"):
                    root = json.loads(self.native(src, "--ast", "--spans"))
                    self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                     [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src)))])
