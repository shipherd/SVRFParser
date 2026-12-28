"""Pattern spelling, statement ownership and variable types for LVS PREFER NETS."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS PREFER NETS FILTER "
VARIABLE = "semantic.lvs_prefer.net_variable"


class PreferEdges(CrossParserChecks):
    def test_followups(self):
        for body, tail in (
            ("BranchZ", "AND 6 8"),
            ('LeafZ "BranchZ"', "OR 6 8"),
            ("BranchZ", "6 AND 8"),
            ("BranchZ SOURCE", "(6 AND 8) OR 9"),
            ("BranchZ", '"sideZ" AND 8'),
            ("BranchZ", "WireZ AND COPY 8"),
            ("BranchZ", "TileZ::pin AND 8"),
            ("BranchZ", "LAYOUT::pin AND 8"),
            ("BranchZ", "FILTER AND 8"),
            ("BranchZ LAYOUT", "AND 6 8"),
            ("BranchZ LAYOUT", "TEXT DEPTH 4"),
            ("BranchZ SOURCE", "PRIMARY = COPY 8"),
            ("BranchZ LAYOUT", "PATH::segment = COPY 6"),
            ("BranchZ LAYOUT", "SYSTEM { COPY 6 }"),
            ("BranchZ", 'LAYOUT TEXT "markZ" 6 8 9'),
            ("BranchZ", "SOURCE SYSTEM SPICE"),
            ("BranchZ SOURCE", "LAYOUT::tile = COPY 6"),
            ("BranchZ", HEAD + "LeafZ SOURCE"),
        ):
            for gap in (" ", " // next\r\n"):
                with self.subTest(body=body, tail=tail, gap=gap):
                    row = HEAD + body
                    tree, _ = self.trees(row + gap + tail)
                    pref, kept = tree.statements
                    self.assertEqual((pref.source_text, kept.source_text), (row, tail))
                    self.assertEqual((pref.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_pattern_spelling(self):
        for names in (
            ("?SOURCE", "LAYOUT?pin", "FIlter??", "Stem?AND", "??", "?.tail", "Stem?AND"),
            ("48?Branch", "07??", "7?6?9", "N?4?Pin"),
            ("LAYOUT::pin", "source:47", "filter::?LeafZ", 'UnitZ::"Pad Z"', "UnitZ:mid??9"),
        ):
            for gap in (" ", " /* gap */ ", " // wrap\r\n"):
                with self.subTest(names=names, gap=gap):
                    src = HEAD + gap.join((*names, "LAYOUT", "SOURCE"))
                    tree, _ = self.trees(src)
                    self.check(src)
                    pref, = tree.statements
                    group, layout, source = pref.arguments
                    self.assertEqual((layout.kind, source.kind), ("LAYOUT", "SOURCE"))
                    for field, name in zip(group.arguments, names, strict=True):
                        self.assertIsInstance(field, ast.TraceName)
                        self.assertEqual((field.name, field.source_text), (name, name))

    def test_recovery(self):
        for body, site in (
            ("StemZ::", "::"), ("?tailZ:", ":"), ("UnitZ::leafZ:", ":"),
            ("StemZ , OtherZ", ","), ("StemZ >= 7", ">="), ("StemZ 74", "74"),
            ("StemZ SOURCE OtherZ LAYOUT", "OtherZ"), ("StemZ FILTER OtherZ", "FILTER"),
        ):
            for gap in (" ", "\n"):
                for tail in ("LAYER KeptZ 19", "MarkerZ = COPY 8", "SOURCE SYSTEM SPICE"):
                    with self.subTest(body=body, gap=gap, tail=tail):
                        bad = HEAD + body
                        src = bad + gap + tail
                        self.check(src, "validation.parse_error", site)
                        tree, errors = parse_with_diagnostics(src)
                        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(bad))),
                                              (type(kept).__name__, (len(bad + gap), len(src)))])

    def test_variable_values(self):
        for ref in ("BundleZ", '"bUNDLEz"'):
            row = HEAD + "StemZ " + ref + " SOURCE"
            self.check(row + "\nVARIABLE BundleZ 19")
            self.check("VARIABLE BundleZ ENVIRONMENT\n" + row)
            self.check('VARIABLE BundleZ "A7?" "B7"\n' + row + "\n" + row)
            for value in ("19", "(8+9)", '""'):
                with self.subTest(ref=ref, value=value):
                    self.check("VARIABLE bundlez " + value + "\n" + row, VARIABLE, ref)
            guard = "#IFDEF FlagZ\nVARIABLE BundleZ 7\n"
            self.check(guard + "#ELSE\n" + row + "\n#ENDIF")
            self.check(guard + "#ENDIF\n" + row, VARIABLE, ref, strict=False, severity="warning")
            self.check(guard + row + "\n#ENDIF", VARIABLE, ref)
        for ref in ("$Precision", '"$Precision_N"', "$precision_d"):
            self.check(HEAD + ref, VARIABLE, ref)
