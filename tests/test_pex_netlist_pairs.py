"""Located netlist names, mapping roles and guarded configuration checks."""

import json
import os
import unittest

from svrf_parser import ast, parse_with_diagnostics, pex_netlist_pairs
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


GLOBAL = "PEX NETLIST GLOBAL NETS"
GROUND = "PEX NETLIST GROUNDLAYER"
MOSFET = "PEX NETLIST MOSFET PROPERTY"
VIA = "PEX NETLIST VIA DEVICE"
HEADS = (GLOBAL, GROUND, MOSFET, VIA)
SHAPE = "semantic.directive.argument_shape"
EXCLUDE = "semantic.pex.global_exclude"
PAIR = "semantic.pex.property_pair"
CONFLICT = "semantic.pex.netlist_map_conflict"


class PexNetlistPairsTests(CrossParserChecks):
    def test_located_roles_and_spelling(self):
        for title, expected in (
            (GLOBAL, (("mIxRail", ast.TraceName("mIxRail")), ("0003", ast.TraceName("0003")),
                      ('"Wide Bus"', ast.StringLiteral("Wide Bus")), ("copy::Bit", ast.TraceName("copy::Bit")))),
            (GROUND, (("Mask:03", ast.LayerRef("MASK:03")), ("0", ast.TraceName("0")),
                      ('"Return Plane"', ast.StringLiteral("Return Plane")), ("Pad::N", ast.TraceName("Pad::N")))),
            (MOSFET, (('pex::"Long D"', ast.TraceName('pex::"Long D"')), ("Gate:S", ast.TraceName("Gate:S")),
                      ("extraD", ast.TraceName("extraD")), ('"Other S"', ast.StringLiteral("Other S")))),
            (VIA, (('mIx::"Cut A"', ast.LayerRef("MIX::Cut A")), ('"Tap Unit"', ast.StringLiteral("Tap Unit")),
                   ("37", ast.NumberLiteral(37)), ("Device::Hi", ast.TraceName("Device::Hi")))),
        ):
            with self.subTest(title=title):
                prefix = " /* head */\n ".join(title.lower().split())
                body = prefix + " " + " // wrap\r\n ".join(raw for raw, _ in expected)
                src = "  " + body + " // end\nLAYER NextZ 72"
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertEqual((node.keywords, kept.name), (title.split(), "NEXTZ"))
                self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2+len(body), body))
                contexts = annotate_expression_contexts(tree)
                roles = []
                pos = len(prefix)+2
                for j, (arg, (raw, want)) in enumerate(zip(node.arguments, expected, strict=True)):
                    role = "layer" if title in (VIA, GROUND) and j % 2 == 0 else "literal"
                    roles.append((role, arg))
                    self.assertTrue(arg.structurally_equal(want))
                    start = src.index(raw, pos)
                    pos = start + len(raw)
                    self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (start, pos, raw))
                    if isinstance(arg, ast.Expression):
                        self.assertEqual(contexts.semantic_context_for(arg), role)
                self.assertEqual(list(pex_netlist_pairs.fields(node)), roles)
                self.assertEqual(SvrfPrinter().emit(node), title + " " + " ".join(raw for raw, _ in expected))

    def test_wrapped_qualified_names(self):
        left, right = 'Layer // split\n::"Pin Region"', "Copy /* note */ : ModelZ"
        row = VIA + " " + left + "\n " + right
        node, = self.trees(row)[0].statements
        layer, model = node.arguments
        self.assertEqual((layer.name, layer.source_text), ("LAYER::Pin Region", left))
        self.assertEqual((model.name, model.source_text), ("Copy:ModelZ", right))
        self.check(row)

    def test_literal_and_lvs_names(self):
        self.check('VARIABLE PortD 8\nVARIABLE ArcZ "LabelA"\n' + MOSFET + ' PortD ArcZ')
        self.check(GROUND + ' LvsExt RailA 52 "Zero Net"\n' + VIA + ' LvsExt RailA 52 "Zero Net"')
        for title, suffix in ((GLOBAL, ' ""'), (GROUND, ' "" ReturnX'), (GROUND, ' 3 ""'),
                              (MOSFET, ' "" SourceZ'), (VIA, ' CutZ ""'), (VIA, ' "" PadZ')):
            self.check(title + suffix, "semantic.directive.invalid_value", '""')
        for title in (GROUND, VIA):
            self.check(title + ' 0 SmallA 1048575 LargeA + 006 LowA "6" NamedB')
            for raw in ("- 1", "4.75", "1048576"):
                row = title + " " + raw + " ModelY"
                node, = self.trees(row)[0].statements
                self.assertIsInstance(node.arguments[0], ast.NumberLiteral)
                self.assertEqual(node.arguments[0].source_text, raw)
                self.check(row, "semantic.pex.layer_number", raw, strict=False)

    def test_head_guards(self):
        for title in HEADS:
            for suffix in ("::Tag", ":2", " = COPY 2", " { COPY 4 }", "X"):
                src = title + suffix
                found = match_tokens(list(Lexer(src).tokens()), 0)
                self.assertTrue(found is None or found[0].name != title)
        row = "PEX NETLIST GroundLayer::OutputZ DSPF SOURCENAMES"
        self.assertEqual(self.trees(row)[0].statements[0].keywords, ["PEX", "NETLIST"])

    def test_boundaries(self):
        for row in (GLOBAL + " RailC", GROUND + ' 5 "Low Net"', MOSFET + " PortD PortS", VIA + " ExtZ Dev::A"):
            for tail in ("CopyZ = COPY 1", "RuleZ { COPY 2 }", "LAYER Kept 67", "COPY 3", "AND 2 4",
                         "LeftX AND RightY", "(SideX AND SideY) INTERACT MidZ", "2 AND 3", "LeftX AND COPY RightY",
                         GLOBAL + " RailZ", GROUND + " 6 RailX", MOSFET + " SrcX DrnY", VIA + " 7 ModelA"):
                for gap in (" ", " // split\n "):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        node, kept = self.trees(row + gap + tail)[0].statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))

    def test_missing_and_unpaired(self):
        for title in HEADS:
            self.check(title + "\nLAYER NextX 54", "semantic.directive.missing_argument", title)
        for row in (GROUND + " MissingZ", VIA + " 42 UnitZ 17", MOSFET + " DrainK SourceK LastD"):
            for tail in ("KeepZ = COPY 1", "RuleZ { COPY 2 }", "3 AND 8", "LAYER NextY 51"):
                src = row + "\n" + tail
                node, kept = self.trees(src)[0].statements
                self.assertEqual((node.source_text, kept.source_text), (row, tail))
                self.assertEqual(len(node.arguments) % 2, 1)
            if row.startswith(MOSFET):
                self.check(row, SHAPE, "LastD", strict=False, severity="warning")
            else:
                self.check(row, SHAPE, row, strict=False)

    def test_malformed_recovery(self):
        for body, site in (
            (GLOBAL + " Wide?", "Wide?"), (GLOBAL + " RailA, RailB", ","), (GROUND + " Zone::", "::"),
            (GROUND + " 2 [ InnerA = 9\n InnerB = 1 ]", "["), (GROUND + " 3 $NetA", "$"),
            (MOSFET + " SourceX 9", "9"), (MOSFET + " PadA (LayerZ = COPY 2)", "("),
            (MOSFET + ' NiceA "Unclosed', '"Unclosed'), (VIA + " - BadX UnitX", "-"),
            (VIA + " RegionX 13", "13"), (VIA + " BaseX Dev:", ":"), (VIA + " 3::Hole ModelZ", "::"),
        ):
            with self.subTest(body=body):
                kept = "KeepZ = COPY 1"
                src = body + "\n" + kept
                at = body.rindex(site)
                self.check(src, "validation.parse_error", site)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                 [("parser.parse_error", at, at+len(site))])
                bad, following = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual((bad.source_text, following.source_text), (body, kept))
                if os.getenv("SVRF_NATIVE_EXE"):
                    nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                     [("ErrorNode", (0, len(body))), ("LayerAssignment", (len(body)+1, len(src)))])

    def test_global_exclusions(self):
        row = GLOBAL + ' ioA 003 "Unit/SubNet"'
        exclude = 'PEX EXTRACT EXCLUDE'
        for other in (exclude + ' TOPLEVEL "IO?" 003 "Unit/SubNet"', exclude + ' RECURSIVE ioA 003 "Sub?"'):
            self.check(row + "\n" + other)
            self.check(other + "\n" + row)
        self.check(exclude + ' TOPLEVEL "?"\n' + row, EXCLUDE, '"Unit/SubNet"')
        self.check(exclude + ' ioA 3 "Unit/SubNet"\n' + row, EXCLUDE, "003")
        one = GLOBAL + " RailZ"
        self.check(one, EXCLUDE, "RailZ", strict=False)
        branch = "#IFDEF GateA\n" + exclude + " RailZ\n"
        self.check(branch + "#ENDIF\n" + one, EXCLUDE, "RailZ", strict=False, severity="warning")
        self.check(branch + "#ELSE\n" + exclude + ' "Rail?"\n#ENDIF\n' + one)

    def test_mapping_identity(self):
        for head in (GROUND, VIA):
            first = head + " LvsA EndA 0007 EndA"
            second = head + ' "lvsa" EndB'
            self.check(first + "\n" + head + ' "7" EndB LvsA EndA')
            self.check(first + "\n" + head + " 7 EndB", CONFLICT, "7", strict=False)
            self.check(first + "\n" + second, CONFLICT, '"lvsa"')
            self.check("#IFDEF GateA\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
            self.check("#IFDEF GateA\n" + first + "\n#ENDIF\n" + second, CONFLICT, '"lvsa"',
                       strict=False, severity="warning")
        self.check(GROUND + " ExtA RailZ\n" + VIA + " ExtA CompX")

    def test_swap_partners(self):
        first = MOSFET + " EntryD EntryS"
        self.check(first + "\n" + MOSFET + " EntryS EntryD")
        for pair, site in (('NewD "entryd"', '"entryd"'), ("entryS NewS", "entryS"), ("NewD newD", "newD")):
            self.check(first + "\n" + MOSFET + " " + pair, PAIR, site, strict=False, severity="warning")
        self.check("#IFDEF GateA\n" + first + "\n#ELSE\n" + MOSFET + " EntryD NewS\n#ENDIF")

    def test_netlist_outputs(self):
        via, mos = VIA + " 9 UnitZ", MOSFET + " PortD PortS"
        for fmt in ("HSPICE", "DSPF", "ELDO", "SPECTRE"):
            self.check(via + "\nPEX NETLIST fileZ " + fmt + " SOURCENAMES\n" + mos)
        for row, output, code in ((via, "SPEF SOURCENAMES", "semantic.pex.via_device_format"),
                                  (mos, "DSPF LAYOUTNAMES", "semantic.pex.mosfet_names")):
            request = "PEX NETLIST fileZ " + output
            self.check(row + "\n" + request, code, row)
            self.check(request + "\n" + row, code, row)
            self.check("#IFDEF GateA\n" + request + "\n#ELSE\n" + row + "\n#ENDIF")
            self.check("#IFDEF GateA\n" + request + "\n#ENDIF\n" + row, code, row, strict=False, severity="warning")
            self.check(row + "\n" + request + "\nPEX NETLIST fileY DSPF SOURCENAMES")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class QualifiedNetlistPairTests(CrossParserChecks):
    def test_mapping_targets(self):
        for head in (GROUND, VIA):
            for first, same in (('ScopeX::"BitY"', 'scopex::bity'),
                                ("'ScopeX':03", '"scopex:03"'),
                                (r'ScopeX::"a:\"b\"?*"', r'"scopex::A:\"B\"?*"')):
                with self.subTest(head=head, first=first):
                    src = f"{head} 7 {first} 7 {same}"
                    self.trees(src)
                    self.check_diagnostics(src, [])
            for distinct in ('"ScopeX::ab"', '"ScopeX::a?b"', '"ScopeX::a*b"'):
                with self.subTest(head=head, distinct=distinct):
                    src = head + r' 7 ScopeX::"a\"b" 7 ' + distinct
                    self.trees(src)
                    pos = src.rindex("7")
                    self.check_diagnostics(src, [(CONFLICT, "error", pos, pos+1)])

    def test_property_partners(self):
        first = MOSFET + ' ScopeX::BitY OtherZ'
        site = 'scopex::"bity"'
        for pair in (site + ' NewZ', 'NewZ ' + site, 'ScopeX::BitY ' + site):
            with self.subTest(pair=pair):
                src = first + "\n" + MOSFET + " " + pair
                self.trees(src)
                pos = src.index(site)
                self.check_diagnostics(src, [(PAIR, "error", pos, pos+len(site))])

    def test_global_coverage(self):
        name = 'ScopeX::"BitY"'
        prefix = GLOBAL + " " + name + "\n#IFDEF FlagZ\nPEX EXTRACT EXCLUDE scopex::bity\n#ELSE\n"
        for pattern in ('"SCOPEX::B?"', 'ScopeX::"b?"', 'RECURSIVE "ScopeX"::"BitY"'):
            with self.subTest(pattern=pattern):
                src = prefix + "PEX EXTRACT EXCLUDE " + pattern + "\n#ENDIF"
                self.trees(src)
                self.check_diagnostics(src, [])
        src = prefix + 'PEX EXTRACT EXCLUDE "ScopeX::B*"\n#ENDIF'
        self.trees(src)
        pos = src.index(name)
        self.check_diagnostics(src, [(EXCLUDE, "error", pos, pos+len(name))])
