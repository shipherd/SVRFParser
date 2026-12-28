"""Via reduction field roles, grammar, diagnostics and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CAP = "PEX REDUCE VIA CAPACITANCE"
RES = "PEX REDUCE VIA RESISTANCE"
LAYERS = "LAYER Lower 31\nLAYER Upper 32\n"
SUPPLIES = "LVS POWER NAME HiRail\nLVS GROUND NAME LoRail\n"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"


class PexReduceViaTests(CrossParserChecks):
    def test_modes_and_options(self):
        for command, groups in (
            (CAP, [("Off",)]),
            (CAP, [("stAndard",), ("dIstance", ".375")]),
            (RES, [("Standard",), ("counT", "13"), ("DISTANCE", "+2.5e-2")]),
            (RES, [("fleXible",), ("Distance", "0"), ("MinStep", "0")]),
            (RES, [("oFF",), ("PowerNets",), ("groundNets",)]),
        ):
            for gap in (" ", " // wrap\r\n   "):
                with self.subTest(command=command, groups=groups, gap=gap):
                    row = gap.join([*command.lower().split(), *(w for g in groups for w in g)])
                    src = "  " + row + " // end"
                    self.check(SUPPLIES + src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    for opt, group in zip(node.arguments, groups, strict=True):
                        self.assertIsInstance(opt, ast.GeometryOption)
                        start = src.index(group[0])
                        self.assertEqual(opt.kind, group[0].upper())
                        self.assertEqual((opt.start_offset, opt.end_offset), (start, start + len(gap.join(group))))
                        if len(group) == 1:
                            self.assertEqual(opt.arguments, [])
                        else:
                            child, = opt.arguments
                            self.assertEqual((child.start_offset, child.end_offset),
                                             (start + len(group[0] + gap), opt.end_offset))
                            self.assertEqual(child.source_text, group[1])
                            if group[1].startswith("+"):
                                self.assertIsInstance(child, ast.UnaryOp)
                                self.assertEqual(child.op, "+")
                                child = child.operand
                                self.assertEqual((child.start_offset, child.end_offset),
                                                 (opt.end_offset - len(group[1]) + 1, opt.end_offset))
                            self.assertIsInstance(child, ast.NumberLiteral)
                            self.assertEqual(child.value, float(group[1]))

    def test_layer_pair_and_net_spellings(self):
        names = ('"Core/Bit 9"', "MiXeD", "007", 'By::"Port X"', "Layer:Post", '"OFF"')
        for gap in (" ", " // next\n "):
            row = gap.join([RES, 'Off::"Near Side"', '"Far Side"', "FLEXIBLE", "MinStep", "7",
                            "PowerNets", "GroundNets", "bY", "nEt", *names])
            tree, _ = self.trees(row)
            node, = tree.statements
            a, b, mode, step, power, ground, nets = node.arguments
            self.assertIsInstance(a, ast.LayerRef)
            self.assertEqual((a.name, a.source_text), ("OFF::Near Side", 'Off::"Near Side"'))
            self.assertIsInstance(b, ast.StringLiteral)
            self.assertEqual((b.value, b.source_text), ("Far Side", '"Far Side"'))
            self.assertEqual([x.kind for x in (mode, step, power, ground, nets)],
                             ["FLEXIBLE", "MINSTEP", "POWERNETS", "GROUNDNETS", "BY NET"])
            self.assertEqual((nets.start_offset, nets.end_offset), (row.index("bY"), len(row)))
            for item, raw in zip(nets.arguments, names, strict=True):
                self.assertEqual(item.source_text, raw)
                self.assertEqual((item.start_offset, item.end_offset), (row.index(raw), row.index(raw) + len(raw)))
                if raw.startswith('"'):
                    self.assertIsInstance(item, ast.StringLiteral)
                    self.assertEqual(item.value, raw[1:-1])
                else:
                    self.assertIsInstance(item, ast.TraceName)
                    self.assertEqual(item.name, raw)
            self.check(SUPPLIES + RES + " OFF POWERNETS GROUNDNETS BY NET " + gap.join(names))

    def test_reference_roles(self):
        prefix = LAYERS + "VARIABLE Count::limit 14\nVARIABLE pitch .375\n"
        src = prefix + RES + ' Lower "Upper" STANDARD COUNT Count::limit\n/ 2 DISTANCE (pitch + 1) BY NET Xa'
        tree, _ = self.trees(src)
        self.check(src)
        _, _, _, count, distance, nets = tree.statements[-1].arguments
        self.assertEqual((count.arguments[0].left.name, count.arguments[0].op), ("COUNT::LIMIT", "/"))
        self.assertEqual((distance.arguments[0].left.name, distance.arguments[0].op), ("PITCH", "+"))
        self.assertEqual(nets.arguments[0].name, "Xa")
        self.trees(CAP + ' STANDARD DISTANCE (Gain::"Offset A" + 2)')
        self.check(prefix + CAP + " Lower Upper STANDARD DISTANCE pitch")
        self.check(prefix + RES + " FLEXIBLE MINSTEP sizeX", "semantic.reference.scalar_undefined", "sizeX")
        src = CAP + " STANDARD DISTANCE distX\nVARIABLE distX 8"
        use = src.index("distX")
        self.check_diagnostics(src, [("semantic.variable.before_definition", "error", use, use + len("distX"))])
        self.check(RES + " STANDARD COUNT 3 / 0", "semantic.numeric.domain", "3 / 0")
        self.check(prefix + CAP + ' Lower "Missing" OFF', "semantic.reference.undefined", '"Missing"')
        self.check(prefix + RES + " Missing Upper FLEXIBLE", "semantic.reference.undefined", "Missing")
        self.check(prefix + "Sides = INSIDE EDGE Lower Upper\n" + CAP + " Sides Upper OFF",
                   "semantic.pex.polygon", "Sides")

    def test_value_domains(self):
        for row, site in (
            (CAP + ' Lower "" OFF', '""'), (RES + ' OFF BY NET Signal ""', '""'),
            (CAP + " STANDARD DISTANCE -.03", "-.03"), (RES + " STANDARD COUNT 0", "0"),
            (RES + " STANDARD COUNT 1.5", "1.5"), (RES + " FLEXIBLE MINSTEP -2", "-2"),
            (RES + " FLEXIBLE MINSTEP (5 / 2)", "(5 / 2)"), (RES + " FLEXIBLE DISTANCE delta", "delta"),
        ):
            with self.subTest(row=row):
                src = LAYERS + "VARIABLE delta -4\n" + row
                self.trees(src)
                self.check(src, INVALID, site)
                self.check(src, INVALID, site, strict=False)

    def test_supply_declarations(self):
        code = "semantic.pex.supply_names"
        for supply, other in (("POWER", "GROUND"), ("GROUND", "POWER")):
            option = supply + "NETS"
            row = RES + " OFF " + option
            declaration = "LVS " + supply + " NAME Feed"
            self.check(row + "\n" + declaration)
            self.check("LVS " + other + " NAME Feed\n" + row, code, option)
            self.check("#IFDEF opt\n" + declaration + "\n" + row + "\n#ENDIF")
            self.check("#IFDEF opt\n" + declaration + "\n#ELSE\n" + row + "\n#ENDIF", code, option)
            self.check("#IFDEF opt\n" + declaration + "\n#ENDIF\n" + row, code, option,
                       strict=False, severity="warning")

    def test_invalid_fields(self):
        for command, tail, site in (
            (CAP, "", ""), (RES, " Lower Upper", ""), (RES, " Lower OFF", "OFF"),
            (CAP, " 7 8 STANDARD", "7"), (CAP, " Lower Upper Extra OFF", "Extra"),
            (CAP, " FLEXIBLE", "FLEXIBLE"), (CAP, " STANDARD COUNT 7", "COUNT"),
            (CAP, " OFF POWERNETS", "POWERNETS"), (CAP, " OFF BY NET Other", "BY"),
            (CAP, " STANDARD DISTANCE", ""), (CAP, ' STANDARD DISTANCE "7"', '"7"'),
            (CAP, " STANDARD DISTANCE (OFF)", "("), (CAP, " OFF DISTANCE 7", "DISTANCE"),
            (RES, " OFF STANDARD", "STANDARD"), (RES, " STANDARD MINSTEP 7", "MINSTEP"),
            (RES, " STANDARD COUNT DISTANCE 2", "DISTANCE"), (RES, " STANDARD DISTANCE 2 COUNT 4", "COUNT"),
            (RES, " STANDARD COUNT 2\nCOUNT 8", "COUNT"), (RES, " FLEXIBLE COUNT 4", "COUNT"),
            (RES, " FLEXIBLE MINSTEP 2 DISTANCE .6", "DISTANCE"), (RES, " FLEXIBLE MINSTEP", ""),
            (RES, " OFF GROUNDNETS POWERNETS", "POWERNETS"), (RES, " OFF POWERNETS POWERNETS", "POWERNETS"),
            (RES, " OFF BY", ""), (RES, " OFF BY Wrong", "Wrong"), (RES, " OFF BY NET", ""),
            (RES, " OFF BY NET Sig BY NET Other", "BY"), (RES, " OFF BY NET Sig GROUNDNETS", "GROUNDNETS"),
            (RES, " OFF BY NET Bus::", "::"), (RES, " OFF BY NET Sig,Aux", ","),
            (RES, " STANDARD COUNT [ inner = 4 ]", "["),
        ):
            with self.subTest(command=command, tail=tail):
                self.check(command + tail, SYNTAX, site)

    def test_false_prefix(self):
        for kind in ("CAPACITANCE", "RESISTANCE"):
            for tail in (" = COPY 1", "::alt = COPY 1", " { COPY 1 }"):
                tree, _ = self.trees("PEX REDUCE VIA " + kind + tail)
                short, kept = tree.statements
                self.assertEqual((short.keywords, short.arguments), (["PEX", "REDUCE"], ["VIA"]))
                self.assertEqual((short.source_text, kept.source_text), ("PEX REDUCE VIA", kind + tail))
            tree, _ = self.trees("PEX REDUCE VIA " + kind + "2 OFF")
            node, = tree.statements
            self.assertEqual((node.keywords, node.arguments), (["PEX", "REDUCE"], ["VIA", kind + "2", "OFF"]))

    def test_boundaries(self):
        for flag in ("POWERNETS", "GROUNDNETS"):
            for row, tail in ((RES + " OFF " + flag, "AND Lower Upper"), (RES + " OFF", flag + " AND Upper")):
                tree, _ = self.trees(row + " " + tail)
                first, kept = tree.statements
                self.assertEqual((first.source_text, kept.source_text), (row, tail))
        for row in (CAP + " OFF", CAP + " Lower Upper STANDARD DISTANCE .75", RES + " STANDARD",
                    RES + " FLEXIBLE MINSTEP 9", RES + ' OFF BY NET "A/B" Rail'):
            for tail in ("COUNT = COPY Lower", "BY::ext = COPY 1", "DISTANCE { COPY Upper }",
                         "MINSTEP AND Upper", "Lower OR Upper", "AND Lower Upper", "(Lower) OR Upper",
                         "LAYER Keep 9", 'LAYOUT PATH "Cell/Case.Gds"', RES + " OFF"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, tail))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_recovery(self):
        for row in (CAP, CAP + " Lower", CAP + " STANDARD DISTANCE", RES + " FLEXIBLE COUNT 3",
                    RES + " STANDARD COUNT 3\n+", RES + " OFF BY NET", RES + " OFF BY NET Bus::",
                    RES + " OFF [ inner = 5 ]"):
            for tail in ("COUNT = COPY Lower", "BY::other = COPY 1", "DISTANCE { COPY 1 }",
                         "Lower AND Upper", "LAYER Keep 9"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(row))),
                                              (type(kept).__name__, (len(row + gap), len(src)))])
