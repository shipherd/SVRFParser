"""Statement ownership at the ends of LVS BOX cell and layer lists."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_BOX = "LVS BOX "
_PEEK = _BOX + "PEEK LAYER "


class LvsBoxBoundaries(CrossParserChecks):
    def test_list_end_and_following_operation(self):
        for row in (_BOX + "UnitQ UnitR", _BOX + "BLACK UnitQ (PinQ PinR)", _PEEK + "17 18"):
            for tail in ("AND 21 23", "AND 21 > 1", "21 AND 23 CONNECTED", '"WireQ" OR 23',
                         "21 AREA > 0", "WireQ COPY", "21 HOLES INNER", "21 SIZE BY 1",
                         "(COPY 21) AND 23", "(21 AND 23) OR 24"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = "LAYER WireQ 21\n" + row + gap + tail
                        tree, _ = self.trees(src)
                        self.assertEqual([s.source_text for s in tree.statements[1:]], [row, tail])
                        self.check(src)

    def test_missing_list_keeps_next_operation(self):
        for head in (_BOX + "BLACK", _PEEK.rstrip()):
            for tail in ("WireQ COPY", "WireQ AREA > 0", "(COPY 21) OR 23"):
                with self.subTest(head=head, tail=tail):
                    self.check_recovery(head, tail, " ")

    def test_qualified_name_comparisons_preserve_spelling(self):
        for left, right in (('BankQ::"UnitQ"', "BankQ::UnitQ"), ("BankQ::UnitQ", '"BankQ"::UnitQ'),
                            ('"BankQ::UnitQ"', 'BankQ::"UnitQ"')):
            with self.subTest(left=left, right=right):
                rows = f"HCELL {left} SrcQ\nHCELL {left} SrcR\nHCELL BlockR SrcQ\n"
                src = rows + "LVS EXCLUDE HCELL " + right
                self.trees(src)
                self.check(src)
                self.check(rows + 'LVS EXCLUDE HCELL BankQ::"Unit*"')
                self.check(rows + 'LVS EXCLUDE HCELL BankQ::"UnitR"',
                           "semantic.hcell.many_to_many", "HCELL BlockR SrcQ")
                pair = _BOX + "LAYOUT " + left + "\n" + _BOX + "TRANSFORM SOURCE " + right
                tree, _ = self.trees(pair)
                self.assertEqual([s.arguments[-1].source_text for s in tree.statements], [left, right])
                self.check(pair)
                self.check(_BOX + f"UnitQ ({left} {right})", "semantic.lvs_box.duplicate_pin", right)

    def test_name_fields(self):
        for row, site in ((_BOX + "UnitQ?", "UnitQ?"), (_BOX + "UnitQ (PinQ PadQ?)", "PadQ?"),
                          (_PEEK + "17 BankQ::WireQ?", "WireQ?"), (_PEEK + '17 ""', '""'),
                          (_PEEK + '17 "WireQ', '"WireQ'), (_BOX + 'BankQ::"UnitQ', '"UnitQ')):
            with self.subTest(row=row):
                self.check(row, "validation.parse_error", site)
        src = 'LAYER "WireQ?" 21\n' + _PEEK + '17 "WireQ?"\n' + _BOX + '"UnitQ?" (PinQ "PadQ?")'
        self.trees(src)
        self.check(src)

    def test_unclosed_pins_keep_inline_declaration(self):
        for tail in ("LAYER NextQ 21", "LAYOUT PRIMARY TopQ", "COPY 21"):
            with self.subTest(tail=tail):
                self.check_recovery(_BOX + "UnitQ (PinQ PinR", tail, " ")

    def test_malformed_clause_keeps_next_declaration(self):
        for row, site in ((_BOX + "UnitQ UnitR::", "::"), (_BOX + "UnitQ (PinQ PinR:", ":"),
                          (_PEEK + "17 WireQ::", "::"), (_BOX + "UnitQ SOURCE SOURCE", "SOURCE"),
                          (_BOX + "UnitQ (PinQ)", ")"), (_PEEK + "17 [LocalQ = 2]", "[")):
            for tail in ("NextQ = COPY 21", "LAYER NextQ 21"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        self.check(row + gap + tail, "validation.parse_error", site)
                        self.check_recovery(row, tail, gap)

    def check_recovery(self, row, tail, gap):
        src = row + gap + tail
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        bad, following = tree.statements
        self.assertIsInstance(bad, ast.ErrorNode)
        self.assertEqual((bad.source_text, following.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                             [("ErrorNode", (0, len(row))),
                              (type(following).__name__, (len(row + gap), len(src)))])
