import itertools
import random
import tempfile
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf, validate_svrf_file


class IncrementalConnectivityTests(unittest.TestCase):
    layers = "LAYER TOP 1\nLAYER LOW 2\nCONNECT TOP\n"
    yes = "DRC INCREMENTAL CONNECT YES"
    no = "DRC INCREMENTAL CONNECT NO"
    mask = "LAYOUT SYSTEM GDSII"
    netlist = "LAYOUT SYSTEM SPICE"
    soft = "SCONNECT TOP LOW"
    label = "LABEL ORDER TOP"

    @staticmethod
    def arm(name, body, other=None):
        return "#IFDEF " + name + "\n" + body + ("\n#ELSE\n" + other if other else "") + "\n#ENDIF"

    def check(self, parts, expected=None, *, strict=False):
        text = self.layers + "\n".join(parts) + "\n"
        ds = validate_svrf(text, strict=strict, follow_includes=False).diagnostics
        actual = [(d.code, d.severity, text[d.start_offset:d.end_offset]) for d in ds
                  if d.code.startswith(("semantic.connect.incremental", "semantic.connect.disconnect_"))]
        self.assertCountEqual(actual, expected or ())

    def finding(self, op, definite=True, strict=False):
        return ("semantic.connect.incremental_conflict" if definite else "semantic.connect.incremental_conditional",
                "error" if definite or strict else "warning", op)

    def test_whole_file_restriction_reports_each_operation_not_the_setting(self):
        for op in (self.soft, self.label):
            for parts in itertools.permutations((self.mask, self.yes, op)):
                self.check(parts, [self.finding(op)])
        self.check([self.label, self.mask, self.soft, self.yes], [self.finding(self.label), self.finding(self.soft)])

    def test_multiline_label_order_keeps_its_list_and_the_next_statement(self):
        for head in ("label order", "label\norder"):
            op = head + '\n  TOP\n  Lib::Wire "Signal Bus" 17'
            tail = "\nNEW = COPY TOP\nR { COPY NEW }"
            first, assignment, rule = parse(op + tail).statements
            self.assertEqual((first.keywords, first.arguments), (["LABEL", "ORDER"], ["TOP", "LIB::WIRE", "Signal Bus", 17]))
            self.assertEqual((first.start_offset, first.end_offset), (0, len(op)))
            self.assertIsInstance(assignment, ast.LayerAssignment)
            self.assertIsInstance(rule, ast.RuleCheckBlock)
            self.check(["layout system\ngdsii", "drc incremental connect\nyes", op + tail], [self.finding(op)])
        standalone, expr = parse("LABEL ORDER first\nA AND B").statements
        self.assertEqual(standalone.arguments, ["FIRST"])
        self.assertIsInstance(expr, ast.BinaryOp)

    def test_settings_that_do_not_enable_incremental_connectivity(self):
        for setting in ("", self.no, "DRC INCREMENTAL CONNECT WARNING ENABLE",
                        "DRC INCREMENTAL CONNECT WARNING DISABLE", self.yes + " EXTRA",
                        'DRC INCREMENTAL CONNECT "YES"'):
            self.check([self.mask, setting, self.soft, self.label])
        self.check([self.mask, self.yes, "DRC INCREMENTAL CONNECT WARNING DISABLE", self.label],
                   [self.finding(self.label)])

    def test_layout_formats_and_unknown_fragments(self):
        for layout in ("GDS", "GDS2", "GDSII", "AUTO", "OASIS", "ASCII", "LEFDEF", "OA", 'OPENACCESS "22.60"'):
            self.check(["LAYOUT SYSTEM " + layout, self.yes, self.soft], [self.finding(self.soft)])
        for layout in ("SPICE", "CNET", "MFG"):
            self.check(["LAYOUT SYSTEM " + layout, self.yes, self.soft, self.label])
        for line in ("", "SOURCE SYSTEM SPICE", "LAYOUT SYSTEM2 GDSII", "LAYOUT SYSTEM FUTURE",
                     'LAYOUT SYSTEM "GDSII"', "LAYOUT SYSTEM GDSII EXTRA"):
            for strict in (False, True):
                self.check([line, self.yes, self.label], [self.finding(self.label, False, strict)], strict=strict)

    def test_multiline_layout_format_matches_its_single_line_tree(self):
        for fmt in ("gds", "gds2", "gdsii", "auto", "oasIS", "ascii", "lefdef", 'OpenAccess "22.60"',
                    'oa "22.50"', "cnet", "spice", "mfg"):
            ordinary = parse("LAYOUT SYSTEM " + fmt).to_dict(False)
            split = "layout\nsystem\n" + fmt.replace(" ", "\n")
            self.assertEqual(parse(split).to_dict(False), ordinary)
            applicable = fmt not in {"cnet", "spice", "mfg"}
            self.check([split, self.yes, self.soft], [self.finding(self.soft)] if applicable else [])
        d, rule = parse("LAYOUT SYSTEM\nGDSII { COPY A }").statements
        self.assertEqual((d.keywords, d.arguments, rule.name), (["LAYOUT", "SYSTEM"], [], "GDSII"))

    def test_configurations_and_conflicting_literal_settings(self):
        f = self.arm
        self.check([self.mask, f("F", self.yes, self.soft)])
        self.check([self.mask, f("F", self.yes, self.no), f("F", self.label)], [self.finding(self.label)])
        self.check([self.mask, f("F", self.yes, self.yes), self.label], [self.finding(self.label)])
        self.check([self.mask, f("F", self.yes), self.label], [self.finding(self.label, False)])
        self.check([f("F", self.mask, self.netlist), self.yes, self.soft], [self.finding(self.soft, False)])
        self.check([f("F", self.netlist, self.mask), f("F", self.yes), self.label])
        # The netlist guard is implied by the setting and use together, not by either alone.
        self.check([f("F", f("G", self.netlist)), f("F", self.yes), f("G", self.soft)])
        for a, b in ((self.yes, self.no), (self.no, self.yes)):
            self.check([self.mask, a, b, self.label], [self.finding(self.label, False)])

    def test_visibility_and_operand_shape(self):
        self.check([self.mask, self.yes, "#ENCRYPT\n" + self.label + "\n#ENDCRYPT"], [self.finding(self.label)])
        self.check([self.mask, "DMACRO UNUSED {\n" + self.yes + "\n}", self.label])
        self.check([self.mask, self.yes, "DMACRO UNUSED {\n" + self.soft + "\n}"])
        self.check([self.mask, self.yes, "LABEL ORDER", "SCONNECT TOP"])

    def test_disconnect_needs_a_visible_incremental_mode(self):
        op = "DISCONNECT"
        off = ("semantic.connect.disconnect_inactive", "warning", op)
        maybe = ("semantic.connect.disconnect_conditional", "warning", op)
        self.check([self.mask, op], [off])
        self.check(["DRC INCREMENTAL CONNECT WARNING ENABLE", op], [off])
        self.check([self.no, op], [(off[0], "error", op)], strict=True)
        self.check([self.mask, op, self.yes])
        self.check([self.mask, self.arm("F", self.yes), op], [maybe])
        self.check([self.arm("F", self.yes, self.netlist), op])
        self.check([self.netlist, op])
        self.check([self.mask, "INCLUDE unknown", op])
        self.check([self.mask, self.arm("F", "INCLUDE unknown", op)], [off])
        self.check([self.mask, self.arm("F", "INCLUDE unknown"), op], [maybe])
        self.check([self.mask, "#ENCRYPT\n| opaque |\n#ENDCRYPT", op])
        self.check([self.mask, "DISCONNECT EXTRA"])

    def test_against_enumerated_configurations(self):
        rng = random.Random(517)
        flags = "FGH"
        configs = list(itertools.product((False, True), repeat=len(flags)))

        def term():
            return [(i, rng.choice((False, True))) for i in rng.sample(range(3), rng.randrange(4))]

        def emit(guard, text):
            for i, sign in reversed(guard):
                text = ("#IFDEF " if sign else "#IFNDEF ") + flags[i] + "\n" + text + "\n#ENDIF"
            return text

        def active(guard):
            return {cfg for cfg in configs if all(cfg[i] == sign for i, sign in guard)}

        for case in range(80):
            # Either a physical layout or a netlist, never two formats in one configuration.
            layout_flag = rng.randrange(3)
            settings = [term() for _ in range(rng.randrange(1, 4))]
            site = term()
            uses = active(site)
            enabled = set.union(*(active(g) for g in settings))
            conflicts = {cfg for cfg in uses & enabled if cfg[layout_flag]}
            op = (self.soft, self.label)[case % 2]
            spec = self.arm(flags[layout_flag], self.mask, self.netlist)
            rows = [spec, *(emit(g, self.yes) for g in settings), emit(site, op)]
            rng.shuffle(rows)
            with self.subTest(case=case):
                self.check(rows, [self.finding(op, conflicts == uses)] if conflicts else [])

    def test_expanded_include_keeps_the_operation_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "master.17a"
            child = root.with_name("part")
            child.write_bytes(("// child\r\n" + self.label + "\r\n").encode())
            root.write_text(self.layers + "INCLUDE part\n" + self.yes + "\n" + self.mask + "\n", encoding="utf-8")
            ds = validate_svrf_file(root, follow_includes=True, run_directory=tmp).diagnostics
            d, = (d for d in ds if d.code.startswith("semantic.connect.incremental"))
            self.assertEqual((d.filename, d.include_stack, d.line, d.col, d.snippet),
                             (str(child), (str(root),), 2, 1, self.label))
