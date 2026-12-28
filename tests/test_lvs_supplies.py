"""LVS net spelling, statement ownership, substitutions and conflicts."""

import json
import os

from svrf_parser import ast, lvs_supplies, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


POWER = "LVS POWER NAME"
GROUND = "LVS GROUND NAME"
SYNTAX = "validation.parse_error"
VARIABLE = "semantic.lvs_supplies.net_variable"
CONFLICT = "semantic.lvs_supplies.conflict"


class LvsSupplies(CrossParserChecks):
    def test_names(self):
        for title in (POWER, GROUND):
            for names in (
                ("RailZ", "railZ", "RailZ", "0009", "0", "6e04", "8Tap", "12.65Tap", "Tile:9", 'Tile::"Tail 2"'),
                ("?LAYER", "Tap??", "?", "??", "09?7", "Rail?3?Q", "?.tap", "Layer::?x", "Tap?AND"),
                ('"NET"', "'LAYER'", '"a/b[6]"', '"rail!"', '"?"', '"A*B"', '"007"', r'"x\"y"'),
                ("$Bus", "${Tap}", "Ground", "Power", "Lvs::Mx", "Group:Port", '"#ELSE"', '"//tap"'),
            ):
                for gap in (" ", " // wrapped\r\n  ", " /* split */ "):
                    with self.subTest(title=title, gap=gap, names=names):
                        head = gap.join(title.lower().split())
                        body = gap.join((head, *names))
                        src = "  " + body + " // last"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (title.split(), body))
                        self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                        self.assertIsNone(node.property_block)
                        start = 2+len(head)
                        for (role, field), raw in zip(lvs_supplies.fields(node), names, strict=True):
                            start += len(gap)
                            self.assertEqual(role, "literal")
                            self.assertEqual((field.start_offset, field.end_offset), (start, start+len(raw)))
                            self.assertEqual(field.source_text, raw)
                            if raw[0] in "\"'":
                                self.assertIsInstance(field, ast.StringLiteral)
                                self.assertEqual(field.value, raw[1:-1].replace(r'\"', '"'))
                            else:
                                self.assertIsInstance(field, ast.TraceName)
                                self.assertEqual(field.name, raw)
                            start += len(raw)

    def test_qualifiers_and_comments(self):
        for title in (POWER, GROUND):
            raw = 'Tile /* a */ :: /* b */ "Pad A"'
            tree, _ = self.trees(title + " " + raw + " Tap?/* break */Pin")
            node, = tree.statements
            self.assertEqual([a.name for a in node.arguments], ['Tile::"Pad A"', "Tap?", "Pin"])
            self.assertEqual(node.arguments[0].source_text, raw)
            tree, _ = self.trees(title + ' Tile::/* gap */"Pad B"')
            self.assertEqual(tree.statements[0].arguments[0].name, 'Tile::"Pad B"')

    def test_boundaries(self):
        for row in (POWER + " 0007", GROUND + ' "Tap 2"', POWER + " Tile::Tap?3"):
            for following in ("LAYER Kept 9", 'SOURCE PRIMARY "CellA"', "LAYOUT PATH FileA",
                              GROUND + " PadZ", "LVS COMPARE CASE YES", "LVS CELL SUPPLY NO",
                              "Layer::Next = COPY 2", '"Marked" { COPY 2 }', "1 AND 2", "(1) AND 2",
                              "AND 1 2", "LeftA AND COPY 2", "Name = COPY 3"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        self.assertEqual([n.source_text for n in tree.statements], [row, following])

    def test_malformed_and_missing(self):
        for title in (POWER, GROUND):
            self.check(title, SYNTAX)
            for tail, site in (("NetA, NetB", ","), ("Ra*l", "*"), ("A / B", "/"), ("4 + 5", "+"),
                               ("$ 9", "$"), ("(Rail)", "("), ("A [3]", "["), ("Tap::", "::"),
                               ('"open', '"open'), ('Lib::"bad', '"bad')):
                with self.subTest(title=title, tail=tail):
                    self.check(title + " " + tail, SYNTAX, site)
            self.check(title + ' NetA ""', "semantic.directive.invalid_value", '""')

    def test_recovery(self):
        for body, following, site in (
            (POWER, "LAYER Kept 7", "LAYER"), (GROUND, "Tile::Next = COPY 1", "Tile"),
            (POWER, "1 AND 2", "1"), (GROUND, 'Keep { COPY 3 }', "Keep"),
            (POWER + " X, Y", GROUND + " RailA", ","),
            (GROUND + " X [ Inner = 2 ]", "Keep = COPY 1", "["),
            (POWER + " Hi::", "Keep = COPY 1", "::"), (GROUND + " ?Lo:", "LAYER Kept 3", ":"),
            (POWER + " A + ?Tail", "SOURCE PRIMARY TopA", "+"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(body=body, gap=gap):
                    src = body + gap + following
                    self.check(src, SYNTAX, site)
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(body))),
                                          (type(kept).__name__, (len(body+gap), len(src)))])

    def test_variables(self):
        for title in (POWER, GROUND):
            for system in ("$PrEcIsIoN", "$precision_N", "$PRECISION_d"):
                src = title + " RailX " + system
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].arguments[1].name, system)
                self.check(src, VARIABLE, system)
            use = title + " BankA"
            self.check(use + "\nVARIABLE BankA 4")
            self.check("VARIABLE bankA ENVIRONMENT\n" + use)
            self.check('VARIABLE bankA "Port 1" "Rail?"\n' + use)
            for value in ("3", "(3+2)", '""'):
                self.check("VARIABLE bankA " + value + "\n" + use, VARIABLE, "BankA")
            self.check("#IFDEF Enable\nVARIABLE bankA 2\n#ENDIF\n" + use,
                       VARIABLE, "BankA", strict=False, severity="warning")
        names = 'VARIABLE BusSet "Leaf" "Tap??Pin"\n'
        for use in ("busSet", '"BusSet"'):
            for net in ("TapPin", "Tap34Pin"):
                self.check(names + POWER + " " + use + "\n" + GROUND + " " + net, CONFLICT, net)

    def test_repeats_and_conflicts(self):
        repeated = POWER + ' RaIlA railA "RaIlA"\n' + POWER + " RaIlA"
        self.trees(repeated)
        self.check(repeated)
        self.check(repeated + "\n" + GROUND + " RAILA", CONFLICT, "RAILA", strict=False, severity="warning")
        for power, ground in (("RailA", '"raila"'), ("007", '"007"'), ("Tile::Pad", "tile::pad"),
                              ("A??X?", "AX"), ("?Tail", "LongTail"), ('"Lo.Tap"', "Lo?Tap"),
                              ("?", "One"), ("X?", "X?")):
            for first, second, site in ((POWER+" "+power, GROUND+" "+ground, ground),
                                        (GROUND+" "+ground, POWER+" "+power, power)):
                with self.subTest(first=first, second=second):
                    self.check(first+"\n"+second, CONFLICT, site)
        self.check(POWER + ' 007 "Tap*" Rx?Z\n' + GROUND + " 7 TapA Rx")
        self.check(POWER + ' R?A\n' + GROUND + " R?B")
        self.check('LVS NON USER NAME NET "Tap"\n' + POWER + " Tap")

    def test_case_and_guards(self):
        first, second = POWER + ' "Tap?"', GROUND + " tapEnd"
        pair = first + "\n" + second
        for setting in ("YES", "NAMES", "NAMES TYPES"):
            self.check(pair + "\nLVS COMPARE CASE " + setting)
            self.check("LVS COMPARE CASE " + setting + "\n" + pair)
            self.check(pair.replace("tapEnd", "TapEnd") + "\nLVS COMPARE CASE " + setting, CONFLICT, "TapEnd")
        for setting in ("LVS COMPARE CASE NO", "LVS COMPARE CASE TYPES", "LVS COMPARE CASE STRICT YES",
                        "LAYOUT CASE YES\nSOURCE CASE YES"):
            self.check(setting + "\n" + pair, CONFLICT, "tapEnd")
        self.check("#IFDEF UseA\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        self.check("#IFDEF UseA\n" + first + "\nLVS COMPARE CASE NAMES\n#ENDIF\n" + second)
        self.check("#IFDEF UseA\n" + first + "\n#ENDIF\n" + second, CONFLICT, "tapEnd",
                   strict=False, severity="warning")
