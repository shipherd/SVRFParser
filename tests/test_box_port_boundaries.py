"""Guarded box-port targets and boundaries with Boolean operations."""

from tests.parser_checks import CrossParserChecks


BLACK = "LVS BLACK BOX PORT"
CUT = "LVS BOX CUT EXTENT"
BASE = "LAYER PinZ 41\nLAYER TagZ 42\nLAYER WireZ 43\nCONNECT WireZ\n"
GEOMETRY = "LAYER MAP 91 DATATYPE 2 42\n"
LABELS = "LAYER MAP 92 TEXTTYPE 3 42\n"
SHARED = "semantic.lvs_box.shared_map"
MISSING = "semantic.directive.missing_argument"


class BoxPortBoundaries(CrossParserChecks):
    def test_branch_local_shared_target(self):
        for maps, site in (("", None), (GEOMETRY, '"TagZ"'), (LABELS, "AliasZ"), (GEOMETRY + LABELS, None)):
            with self.subTest(maps=maps):
                src = (BASE + maps + "#IFDEF FEATURE_Z\nLAYER AliasZ TagZ\n"
                       + BLACK + ' AliasZ "TagZ" WireZ\n#ENDIF')
                self.trees(src)
                if site:
                    self.check(src, SHARED, site)
                else:
                    self.check(src)

    def test_local_target_through_guarded_aliases(self):
        row = BLACK + ' 44 "LocalZ" WireZ'
        prefix = (BASE + "#IFDEF FEATURE_Z\nLAYER RootZ 44\nLAYER LocalZ RootZ\n"
                  "LAYER MAP 93 DATATYPE 4 44\n#ENDIF\n#IFDEF FEATURE_Z\n")
        self.check(prefix + row + "\n#ENDIF", SHARED, '"LocalZ"')
        self.check(prefix + "LAYER MAP 94 TEXTTYPE 5 44\n" + row + "\n#ENDIF")

    def test_alternative_targets(self):
        branches = ("#IFDEF FEATURE_Z\nLAYER AliasZ TagZ\n#ELSE\nLAYER AliasZ PinZ\n#ENDIF\n")
        row = BLACK + " AliasZ TagZ WireZ"
        self.check(BASE + GEOMETRY + branches + row, SHARED, "TagZ", strict=False, severity="warning")
        self.check(BASE + branches + "#IFNDEF FEATURE_Z\n" + GEOMETRY + "#ENDIF\n" + row)
        self.check(BASE + branches + GEOMETRY + "#IFDEF FEATURE_Z\n" + LABELS + "#ENDIF\n" + row)

    def test_different_targets_in_each_branch(self):
        src = (BASE + GEOMETRY + "LAYER MAP 93 DATATYPE 4 41\n"
               "#IFDEF FEATURE_Z\nLAYER AliasZ TagZ\nLAYER OtherZ PinZ\n"
               "#ELSE\nLAYER AliasZ PinZ\nLAYER OtherZ TagZ\n#ENDIF\n"
               + BLACK + " AliasZ OtherZ WireZ")
        self.check(src)

    def test_shared_target_in_both_branches(self):
        src = (BASE + GEOMETRY + "LAYER MAP 93 DATATYPE 4 41\n"
               "#IFDEF FEATURE_Z\nLAYER AliasZ TagZ\n#ELSE\nLAYER AliasZ PinZ\n#ENDIF\n"
               + BLACK + ' AliasZ "AliasZ" WireZ')
        self.check(src, SHARED, '"AliasZ"', strict=False)

    def test_prefix_after_interconnect(self):
        for op in ("AND", "OR"):
            for layer in ("WireZ", '"WireZ"', "43"):
                for gap in (" ", "\n"):
                    with self.subTest(op=op, layer=layer, gap=gap):
                        row = f"{BLACK} PinZ TagZ {layer}"
                        tail = f"{op} PinZ WireZ"
                        src = BASE + row + gap + tail
                        self.check(src)
                        tree, _ = self.trees(src)
                        port, operation = tree.statements[-2:]
                        self.assertEqual((port.source_text, operation.source_text), (row, tail))
                        self.assertEqual(port.arguments[2].source_text, layer)

    def test_short_port_before_infix(self):
        row = BLACK + " PinZ TagZ"
        for op in ("AND", "OR"):
            with self.subTest(op=op):
                tail = f"PinZ {op} WireZ"
                src = BASE + row + " " + tail
                self.check(src, MISSING, row)
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements[-2:]], [row, tail])

    def test_cut_extent_with_value(self):
        for value in ("YES", "NO"):
            with self.subTest(value=value):
                row = CUT + " " + value
                tail = "PinZ OR WireZ"
                src = BASE + row + " " + tail
                self.check(src)
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements[-2:]], [row, tail])

    def test_cut_extent_before_infix(self):
        for gap in ("\n", " "):
            with self.subTest(gap=gap):
                tail = "LeftZ AND RightZ"
                src = CUT + gap + tail
                want = [(MISSING, "error", 0, len(CUT))]
                for name in ("LeftZ", "RightZ"):
                    pos = src.index(name)
                    want.append(("semantic.reference.undefined", "error", pos, pos + len(name)))
                self.check_diagnostics(src, want)
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], [CUT, tail])
