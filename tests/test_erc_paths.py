"""ERC path directives, literal predicates, and adjacent command ownership."""
import json
import os

from svrf_parser import ast, erc_paths, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from svrf_parser.typed_directives import argument_roles
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


ALSO = "ERC PATH ALSO"
CHECK = "ERC PATHCHK"
PREFIX = "semantic.erc_paths."
GAPS = (" ", " /* gap */ ", " // wrap\r\n  ")


class ErcPathsTests(CrossParserChecks):
    def literal_fields(self, node):
        roles = argument_roles(erc_paths, tuple(node.keywords), node)
        self.assertEqual(list(roles), [("literal", arg) for arg in node.arguments])
        self.assertIsNone(node.property_block)

    def test_accumulating_devices(self):
        for gap in GAPS:
            devices = ["Diode", "Bipolar", "Diode", "Capacitor"]
            row = gap.join(["erc", "path", "also", *devices])
            src = "  " + row + gap + ALSO + " BIPOLAR"
            tree, _ = self.trees(src)
            first, second = tree.statements
            self.assertEqual(first.keywords, ALSO.split())
            self.assertEqual((first.start_offset, first.end_offset, first.source_text), (2, len(row)+2, row))
            self.literal_fields(first)
            start = 0
            for option, word in zip(first.arguments, devices, strict=True):
                start = src.index(word, start)
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.arguments, option.source_text), (word.upper(), [], word))
                self.assertEqual((option.start_offset, option.end_offset), (start, start+len(word)))
                start += len(word)
            self.assertEqual([o.kind for o in second.arguments], ["BIPOLAR"])
            self.check(src)

    def test_expression_and_ordered_options(self):
        options = ["POLYGONS", "NETS", "BY LAYER", "BY CELL", "PORTS ALSO", "NOFLOAT",
                   "BREAK FILTERED", "EXCLUDE UNUSED", "EXCLUDE SUPPLY"]
        for gap in GAPS:
            for op in ("&&", "||"):
                condition = gap.join(["!", "gRound", op, "Power"])
                spellings = [gap.join(k.lower().split()) for k in options]
                row = gap.join(["erc", "pathchk", condition, *spellings])
                src = "  " + row + " // tail"
                tree, roots = self.trees(src)
                node, = tree.statements
                self.literal_fields(node)
                self.assertEqual((node.keywords, node.source_text), (CHECK.split(), row))
                emitted = CHECK + " !GROUND " + op + " POWER " + " ".join(options)
                self.assertEqual(SvrfPrinter().emit(node), emitted)
                for root in roots:
                    statement, = root["statements"]
                    self.assertEqual(offsets(statement), (2, len(row)+2))
                    cond, *fields = statement["arguments"]
                    neg, right = cond["left"], cond["right"]
                    self.assertEqual((cond["type"], cond["op"]), ("BinaryOp", op))
                    self.assertEqual((neg["type"], neg["op"]), ("UnaryOp", "NOT"))
                    for flag, name in ((neg["operand"], "GROUND"), (right, "POWER")):
                        self.assertEqual((flag["type"], flag["name"]), ("LayerRef", name))
                    for arg, raw in ((cond, condition), (neg, "!"+gap+"gRound"),
                                     (neg["operand"], "gRound"), (right, "Power")):
                        a = src.index(raw)
                        self.assertEqual(offsets(arg), (a, a+len(raw)))
                    for opt, key, raw in zip(fields, options, spellings, strict=True):
                        self.assertEqual((opt["type"], opt["kind"], opt["arguments"]), ("GeometryOption", key, []))
                        a = src.index(raw, src.index(condition)+len(condition))
                        self.assertEqual(offsets(opt), (a, a+len(raw)))
                self.check(src)

    def test_primitive_and_reporting_combinations(self):
        for flag in ("POWER", "GROUND", "LABELED"):
            for sign in ("", "!"):
                src = CHECK + " " + sign + flag
                tree, _ = self.trees(src)
                condition, = tree.statements[0].arguments
                self.assertIsInstance(condition, ast.UnaryOp if sign else ast.LayerRef)
                self.assertEqual(condition.source_text, sign + flag)
                self.check(src)
        for tail in ("!POWER NETS NOFLOAT", "GROUND POLYGONS FLAT EXCLUDE SUPPLY",
                     "LABELED BY LAYER FLAT", "!LABELED BY CELL PORTS ALSO BREAK FILTERED",
                     "POWER || !GROUND EXCLUDE SUPPLY", "!GROUND && !POWER POLYGONS NETS",
                     "GROUND || POWER PORTS ALSO EXCLUDE UNUSED"):
            src = CHECK + " " + tail
            self.trees(src)
            self.check(src)

    def test_incompatible_options(self):
        for tail, code, site in (
            ("LABELED && POWER", "condition", "LABELED && POWER"),
            ("!GROUND || !LABELED", "condition", "!GROUND || !LABELED"),
            ("!GROUND && !POWER EXCLUDE SUPPLY", "flag_option", "EXCLUDE SUPPLY"),
            ("LABELED EXCLUDE SUPPLY", "flag_option", "EXCLUDE SUPPLY"),
            ("POWER NETS BY LAYER", "output", "BY LAYER"),
            ("!POWER NETS BY CELL", "output", "BY CELL"),
            ("GROUND NETS FLAT", "output", "FLAT"),
            ("GROUND FLAT BY CELL", "output", "BY CELL"),
            ("GROUND BY CELL FLAT", "output", "FLAT"),
            ("POWER NETS POLYGONS", "order", "POLYGONS"),
            ("POWER BY CELL BY LAYER", "order", "BY LAYER"),
            ("GROUND NOFLOAT PORTS ALSO", "order", "PORTS ALSO"),
            ("GROUND EXCLUDE SUPPLY EXCLUDE UNUSED", "order", "EXCLUDE UNUSED"),
            ("LABELED PORTS ALSO PORTS ALSO", "option", "PORTS ALSO"),
            ("!GROUND NOFLOAT NOFLOAT", "option", "NOFLOAT"),
        ):
            with self.subTest(tail=tail):
                src = CHECK + " " + tail
                self.trees(src)
                for strict in (True, False):
                    self.check(src, PREFIX+code, site, strict)

    def test_connectivity_and_local_exclusions(self):
        rows = ["LAYER Chip::WireX 31", "CONNECT Chip::WireX", ALSO + " BIPOLAR",
                CHECK + " !POWER POLYGONS FLAT EXCLUDE UNUSED", "EXCLUDE OFFGRID Chip::WireX",
                "PATHCHK POWER Chip::WireX EXCLUDE SUPPLY", "EXCLUDE CELL LeafX"]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], rows)
            self.assertIsInstance(tree.statements[1], ast.Connect)
            op = tree.statements[-2]
            self.assertIsInstance(op, ast.DRCOp)
            self.assertEqual((op.op, op.operands[1].name), ("PATHCHK", "CHIP::WIREX"))
            self.assertEqual([opt.kind for opt in op.modifiers], ["EXCLUDE SUPPLY"])
            self.check(src)

    def test_boundaries(self):
        for row in (ALSO + " CAPACITOR", CHECK + " POWER", CHECK + " !GROUND BY CELL"):
            for tail in ("DIODE::NextX = COPY 2", 'PORTS:"Block X" { COPY 3 }', "NETS = COPY 3",
                         "NOFLOAT AND 4", "AND 4 5", "(1 OR 2) AND 3", "CONNECT 9",
                         "LAYER TrackX 5", "EXCLUDE CELL LeafX", "EXCLUDE SKEW TrackX",
                         "PATHCHK !GROUND", CHECK + " GROUND NETS"):
                for gap in (" ", " // tail\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_unused_filter_scope(self):
        use = CHECK + " POWER EXCLUDE UNUSED"
        setting = "LVS FILTER UNUSED OPTION "
        for flags in ("P", "Q LAYOUT", "O DEVICES DevX", "IH DEVICES DevX",
                      "I LAYOUT DEVICES DevX", "H DEVICES DevX"):
            for src in (use + "\n" + setting + flags, setting + flags + "\n" + use):
                self.check(src, PREFIX+"unused_filter", "EXCLUDE UNUSED", strict=False)
        for flags in ("P SOURCE", "Q SOURCE", "H I IH O", "B DEVICES DevX"):
            self.check(setting + flags + "\n" + use)
        self.check(setting + "P\n" + CHECK + " POWER NOFLOAT")
        self.check("#IFDEF ModeX\n" + setting + "P\n#ELSE\n" + use + "\n#ENDIF")
        src = "#IFDEF ModeX\n" + setting + "Q\n#ENDIF\n" + use
        self.check(src, PREFIX+"unused_filter", "EXCLUDE UNUSED", strict=False, severity="warning")
        self.check(src, PREFIX+"unused_filter", "EXCLUDE UNUSED")

    def recovery(self, row, site, gap, tail):
        src = row + gap + tail
        pos = row.rindex(site)
        self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+len(site))])
        tree, ds = parse_with_diagnostics(src)
        d, = ds
        self.assertEqual((d.code, d.start_offset, d.end_offset), ("parser.parse_error", pos, pos+len(site)))
        bad, kept = tree.statements
        self.assertIsInstance(bad, ast.ErrorNode)
        self.assertEqual((bad.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(row))))
            self.assertEqual((b["type"], offsets(b)), (type(kept).__name__, (len(row+gap), len(src))))

    def test_qualified_suffix_recovery(self):
        for prefix, tail in (("POWER BY", "LAYER::NextX = COPY 3"),
                             ("GROUND PORTS", "ALSO::NextX = COPY 3"),
                             ("POWER BREAK", "FILTERED::NextX { COPY 3 }"),
                             ("GROUND EXCLUDE", "SUPPLY::NextX = COPY 3"),
                             ("POWER ||", "GROUND::NextX { COPY 3 }"),
                             ("!", "LABELED:NextX = COPY 3"),
                             ("!POWER EXCLUDE", "EXCLUDE CELL LeafX"),
                             ("!POWER BY", "LAYER Chip::FilmX 3")):
            with self.subTest(prefix=prefix, tail=tail):
                self.recovery(CHECK + " " + prefix, prefix.split()[-1], " /* gap */ ", tail)

    def test_missing_and_recovery(self):
        for head in (ALSO, CHECK):
            for suffix in ("", " CONNECT 9", "\nPOWER::NextX = COPY 2"):
                self.check(head + suffix, "semantic.directive.missing_argument", head)
        for row, site in ((ALSO + " RESISTOR", "RESISTOR"), (ALSO + " DIODE 2", "2"),
                          (ALSO + " BIPOLAR [ InnerX = 3 ]", "["), (CHECK + " !", "!"),
                          (CHECK + " UnknownX", "UnknownX"), (CHECK + " !POWER ||", "||"),
                          (CHECK + " POWER && !", "!"), (CHECK + " (POWER)", "("),
                          (CHECK + " GROUND || POWER && GROUND", "&&"),
                          (CHECK + " POWER WireX", "WireX"), (CHECK + " POWER PRINT NETS ReportX", "PRINT"),
                          (CHECK + " !GROUND POWERNAME RailX", "POWERNAME"),
                          (CHECK + " POWER BY", "BY"), (CHECK + " GROUND PORTS", "PORTS"),
                          (CHECK + " POWER BREAK", "BREAK"), (CHECK + " POWER EXCLUDE", "EXCLUDE"),
                          (CHECK + " POWER EXCLUDE WrongX", "WrongX")):
            for gap, tail in ((" ", "LAYER TrackX 4"), ("\n", "BY::NextX = COPY 1")):
                with self.subTest(row=row, tail=tail):
                    self.recovery(row, site, gap, tail)
