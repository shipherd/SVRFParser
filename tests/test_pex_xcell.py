"""XCELL operand ownership, configuration checks and recovery boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX XCELL "
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
CONFLICT = "semantic.pex.xcell_map"


class PexXcellTests(CrossParserChecks):
    def test_precedence_modes(self):
        prefix = HEAD + "PRECEDENCE "
        for mode in ("FILE", "STATEMENT"):
            for suffix in ("", "\nBEST"):
                src = prefix + mode + suffix
                with self.subTest(src=src):
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertEqual(node.keywords, prefix.split())
                    self.assertEqual([f.kind for f in node.arguments], (mode + suffix).split())
                    self.assertTrue(all(not f.arguments for f in node.arguments))
                    self.assertEqual([f.source_text for f in node.arguments], (mode + suffix).split())
        for tail, site in (("", ""), ("BEST", "BEST"), ("FILE STATEMENT", "STATEMENT"),
                           ("BEST FILE", "BEST"), ("STATEMENT FILE", "FILE"),
                           ("FILE BEST BEST", "BEST"), ("STATEMENT BEST 1", "1"),
                           ("FILE BEST YES", "YES"), ('"FILE"', '"FILE"')):
            self.check(prefix + tail, SYNTAX, site)
        for following in ("BEST = COPY 1", "BEST { COPY 2 }", HEAD + "CellA IDEAL"):
            tree, _ = self.trees(prefix + "FILE " + following)
            self.assertEqual(tree.statements[1].source_text, following)

    def test_precedence_duplicates(self):
        first = HEAD + "PRECEDENCE STATEMENT\n"
        second = HEAD + "PRECEDENCE FILE BEST"
        self.check(first + second, "semantic.pex.duplicate_xcell_precedence", "FILE")
        self.check("#IFDEF UseRules\n" + first + "#ELSE\n" + second + "\n#ENDIF")
        self.check("#IFDEF UseRules\n" + first + "#ENDIF\n" + second,
                   "semantic.pex.duplicate_xcell_precedence", "FILE", strict=False, severity="warning")

    def test_cell_and_context(self):
        for name, path in (("Ram__Ab", "Top/Row3/Core"), ("0004", "Layer/Sub:1"),
                           ("PCDEF::Die", "Map/LeftSide"), ('"Bank*"', '"Core 2/Leaf[3]"')):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(name=name, gap=gap):
                    body = gap.join(("pEx", "xcEll", name, "ConText", path))
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, ["PEX", "XCELL"])
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    cell, context = node.arguments
                    self.assertEqual((context.kind, context.source_text), ("CONTEXT", "ConText" + gap + path))
                    location, = context.arguments
                    for value, raw in ((cell, name), (location, path)):
                        pos = src.index(raw)
                        self.assertEqual((value.start_offset, value.end_offset), (pos, pos + len(raw)))
                        if raw.startswith('"'):
                            self.assertIsInstance(value, ast.StringLiteral)
                            self.assertEqual(value.value, raw[1:-1])
                        else:
                            self.assertIsInstance(value, ast.TraceName)
                            self.assertEqual(value.name, raw)

    def test_list_and_pcdef_options(self):
        prefix = "LAYER SeedX 13\n"
        src = (prefix + HEAD + 'LiST Alpha "Mode*" Pcdef::Cell "IDEAL"\n'
               'pcdef devicelayer SeedX INTRINSIC\nConly ideal')
        tree, _ = self.trees(src)
        self.check(src)
        cells, *options = tree.statements[-1].arguments
        self.assertEqual((cells.kind, cells.source_text), ("LIST", 'LiST Alpha "Mode*" Pcdef::Cell "IDEAL"'))
        first, pattern, qualified, quoted = cells.arguments
        self.assertEqual((first.name, pattern.value, qualified.name, quoted.value),
                         ("Alpha", "Mode*", "Pcdef::Cell", "IDEAL"))
        self.assertEqual([opt.kind for opt in options], ["PCDEF", "DEVICELAYER", "INTRINSIC", "CONLY", "IDEAL"])
        seed, = options[1].arguments
        self.assertIsInstance(seed, ast.LayerRef)
        self.assertEqual((seed.name, seed.source_text), ("SEEDX", "SeedX"))
        self.assertEqual((options[1].start_offset, options[1].end_offset),
                         (src.index("devicelayer"), seed.end_offset))
        for opt in (options[0], *options[2:]):
            self.assertEqual((opt.source_text.upper(), opt.arguments), (opt.kind, []))
        for body in ("CoreX", 'LIST "West Side"', "List GroupVar PCDEF", "LIST A1 A2 IDEAL",
                     "GroupA NOBLOCK", 'LIST Core1 Core2 PRIMITIVE MAP Local.Map', 'CoreB PCDEF IDEAL DEVICELAYER "SeedX"'):
            with self.subTest(body=body):
                self.trees(prefix + HEAD + body)
                self.check(prefix + HEAD + body)

    def test_reference_roles(self):
        for name in ("MissingLayer", '"Missing Layer"', 'Dev::"Seed X"'):
            src = HEAD + 'LIST Unbound "Top*" PCDEF DEVICELAYER ' + name + " CONLY"
            self.trees(src)
            self.check(src, "semantic.reference.undefined", name)
            self.check(src, "semantic.reference.undefined", name, strict=False, severity="warning")
        prefix = HEAD + "Chip Fill GDS ChipA.gds MAP Tech.Map DX "
        self.check(prefix + "Absent DY 0", "semantic.reference.scalar_undefined", "Absent")
        self.check(prefix + "1 DY (5 / 0)", "semantic.numeric.domain", "(5 / 0)")
        self.check("VARIABLE Delta 3\n" + prefix + "(Delta + 2) DY -Delta")
        tree, _ = self.trees(prefix + 'dx::"East Side"\n+ 1 DY region::"North End"')
        dx, dy = tree.statements[0].arguments[-2:]
        self.assertEqual(dx.arguments[0].left.name, "DX::East Side")
        self.assertEqual(dy.arguments[0].name, "REGION::North End")

    def test_layout_options(self):
        for mode in ("fILL", "Marker", "prIMITive"):
            for gap in (" ", " // field\r\n  "):
                with self.subTest(mode=mode, gap=gap):
                    primitive = mode.upper() == "PRIMITIVE"
                    extra = ("busDelim", '"[]"') if primitive else ("dx", "-12", "Dy", "3.5")
                    src = HEAD + gap.join(("DemoChip", mode, "gdS", '"./Raw Data/Cells.Gds"',
                                           "map", "Local.Map", *extra))
                    tree, _ = self.trees(src)
                    self.check(src)
                    cell, action, gds, mapping, *tail = tree.statements[0].arguments
                    self.assertEqual((cell.name, action.kind, action.arguments), ("DemoChip", mode.upper(), []))
                    self.assertEqual((gds.kind, gds.arguments[0].value), ("GDS", "./Raw Data/Cells.Gds"))
                    self.assertEqual((mapping.kind, mapping.arguments[0].name), ("MAP", "Local.Map"))
                    if primitive:
                        delim, = tail
                        self.assertEqual((delim.kind, delim.arguments[0].value), ("BUSDELIM", "[]"))
                    else:
                        dx, dy = tail
                        self.assertEqual((dx.kind, dx.arguments[0].value), ("DX", -12))
                        self.assertEqual((dy.kind, dy.arguments[0].value), ("DY", 3.5))
                    for opt in (gds, mapping, *tail):
                        value, = opt.arguments
                        self.assertEqual((value.start_offset, value.end_offset),
                                         (opt.start_offset + len(opt.kind + gap), opt.end_offset))
                        self.assertEqual(src[opt.start_offset:opt.end_offset].split()[0].upper(), opt.kind)

    def test_shared_map(self):
        base = HEAD + "Outer FILL GDS Import.Gds"
        provider = HEAD + 'Inner MARKER GDS Markers.gds MAP "Tech.Map"'
        self.check(base, MISSING, "FILL")
        for src in (base + "\n" + provider, provider + " " + base,
                    base + " MAP Tech.Map\n" + provider):
            self.trees(src)
            self.check(src)
        other = base + " MAP tech.Map"
        self.check(provider + "\n" + other, CONFLICT, "tech.Map")
        self.check("#IFDEF AA\n" + other + "\n#ELSE\n" + provider + "\n#ENDIF\n" + base)
        conditional = "#IFDEF AA\n" + provider + "\n#ENDIF\n"
        self.check(conditional + other, CONFLICT, "tech.Map", strict=False, severity="warning")
        self.check(conditional + base, MISSING, "FILL", strict=False, severity="warning")

    def test_operand_validation(self):
        for body, site in (('""', '""'), ('LIST Top ""', '""'), ('Top CONTEXT ""', '""'),
                           ('Top PCDEF DEVICELAYER ""', '""'), ('Top PRIMITIVE GDS ""', '""'),
                           ('Top PRIMITIVE MAP ""', '""'), ('Top PRIMITIVE GDS Raw/F.Gds', 'Raw/F.Gds'),
                           ('Top PRIMITIVE GDS x MAP y BUSDELIM "x"', '"x"'),
                           ('Top PRIMITIVE GDS x MAP y BUSDELIM "xyz"', '"xyz"')):
            with self.subTest(body=body):
                self.trees(HEAD + body)
                self.check(HEAD + body, INVALID, site)

    def test_statement_boundaries(self):
        for body in ("PRECEDENCE FILE BEST", "LIST Primary Aux", "CellX PCDEF IDEAL", "CellX PRIMITIVE GDS Chip.gds",
                     "UnitX CONTEXT Top/Mid/Bot"):
            row = HEAD + body
            for following in ("PCDEF = COPY 1", "Map::Layer = COPY 1", "GDS { COPY 2 }", "1 AND 2",
                              "(1) AND 2", "AND 1 2", "LAYER Keep 13", HEAD + "FILLS YES",
                              HEAD + "EXTRACT MODE BLACK", HEAD + "Other NOBLOCK"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = row + gap + following
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements], [row, following])
                        self.check(src)

    def test_head_prefixes(self):
        for name in ("Fills::Unit", "Precedence:Child", "Extract::Mode", "ListExtra", "Ideal::Sub"):
            src = HEAD + name + " IDEAL"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual(node.keywords, ["PEX", "XCELL"])
            self.assertEqual(node.arguments[0].name, name)

    def test_bad_forms(self):
        for body, site in (
            ("", ""), ("LIST", ""), ("LIST PCDEF", "PCDEF"), ("PCDEF", "PCDEF"),
            ("x y", "y"), ("x*", "*"), ("Top CONTEXT", ""), ("Top CONTEXT IDEAL", "IDEAL"),
            ("Top PCDEF IDEAL ideal", "ideal"), ("Top PCDEF DEVICELAYER", ""),
            ("Top DEVICELAYER S", "DEVICELAYER"), ("Top PCDEF DEVICELAYER 2", "2"),
            ("Top PCDEF DEVICELAYER S::", "::"), ("Top NOBLOCK PCDEF", "PCDEF"),
            ("LIST A B FILL GDS x MAP y", "FILL"), ("Top MARKER MAP y", "MAP"),
            ("Top FILL GDS MAP y", "MAP"), ("Top PRIMITIVE GDS x MAP", ""),
            ("Top PRIMITIVE MAP y GDS x", "GDS"), ("Top PRIMITIVE GDS x MAP y BUSDELIM AB", "AB"),
            ("Top PRIMITIVE DX 1 DY 2", "DX"), ("Top MARKER GDS x MAP y DX 2", ""),
            ("Top FILL GDS x MAP y DY 2", "DY"), ("Top MARKER GDS x MAP y DX DY 1", "DY"),
            ("Top FILL GDS x MAP y DX 2 DY", ""), ("Top FILL GDS x MAP y BUSDELIM", "BUSDELIM"),
            ('Top FILL GDS x MAP y DX 1 DY Offset::"Open', '"Open'),
            (r'Top MARKER GDS x MAP y DX 1 DY 2 + Shift:"Open\"', r'"Open\"'),
        ):
            with self.subTest(body=body):
                self.check(HEAD + body, SYNTAX, site)

    def test_recovery(self):
        for body, following, site in (
            ("PRECEDENCE FILE BEST (Inner = COPY 1)", "Kept = COPY 2", "("),
            ("PRECEDENCE STATEMENT FILE (bad (LAYER Inner 9))", HEAD + "Later IDEAL", "FILE"),
            ("PRECEDENCE FILE BEST (bad", "LAYER Kept 8", "("),
            ("PRECEDENCE", "FILE = COPY 1", "FILE"),
            ("LIST", "PCDEF = COPY 1", "PCDEF"),
            ("Top CONTEXT", "1 AND 2", "1"),
            ("Top PCDEF DEVICELAYER", "LAYER NewSeed 14", "LAYER"),
            ("Top PCDEF DEVICELAYER Bad::", "Kept = COPY 1", "::"),
            ("Top PCDEF DEVICELAYER (Inner = COPY 1)", "LAYER Kept 8", "("),
            ("Top PRIMITIVE GDS", "MAP { COPY 2 }", "MAP"),
            ("Top MARKER GDS x MAP y DX 3", "DY = COPY 2", "DY"),
            ('Top MARKER GDS x MAP y DX Shift::"Open\nDY 1', "Kept = COPY 2", '"Open'),
            ("Top FILL GDS x MAP y DX 1 DY", "LAYER Later 8", "LAYER"),
            ("Top FILL GDS x MAP y DX 1 DY 0\n+", "LAYER Later 8", "0"),
            ("Top CONTEXT", "Name::First AND 2", "Name"),
            ("Top PCDEF [ inside = 2 ]", HEAD + "Later IDEAL", "["),
        ):
            for gap in (" ", "\n"):
                with self.subTest(body=body, following=following, gap=gap):
                    row = HEAD + body
                    src = row + gap + following
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (row, following))
                    self.check(src, SYNTAX, site)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row + gap), len(src)))])
