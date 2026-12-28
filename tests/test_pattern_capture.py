import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


DEFS = ("LAYER WireX 1\nLAYER ViaY 2\nLAYER MaskZ 3\nLAYER Seed 4\n"
        "VARIABLE PadX 2\nVARIABLE PadY 3\n")
CAPTURE = "CAPTURE LAYER_PATTERN_MASK MaskZ LAYER_TARGET WireX"
CLASSIFY = "CLASSIFY LAYER_TARGET WireX SEED Seed HALO 2"
POLYGON = "CLASSIFY BY_POLYGON LAYER_TARGET WireX"


class PatternCaptureTests(CrossParserChecks):
    def operation(self, tail):
        body = "DFM PATTERN " + tail
        source = DEFS + "Hits = " + body + "\nKeep = WireX"
        root, _ = self.trees(source)
        self.check(source)
        result, following = root.statements[-2:]
        op = result.expression
        self.assertEqual((op.source_text, following.name), (body, "KEEP"))
        self.assertTrue(all(isinstance(x, ast.GeometryOption) for x in op.modifiers))
        return op.modifiers

    def test_targets_and_search_before_halo(self):
        args = self.operation(
            "CAPTURE LAYER_TARGET WireX LAYER_NUMBER 5 DONT_CARE 0.4 FROM_EXTENTS "
            "DENSITY_PROP PROP_NAME ratio VERTEX_PROP PROP_NAME verts KEEP_ORIGINAL_VERTEX\n"
            "LAYER_TARGET ViaY LAYER_HOTSPOT Seed MAX_SEARCH 0.1 SEARCH_LEVEL EXACT "
            "PATTERN_HALO PadX::PadY FROM_EXTENTS")
        first, second, source, search, halo = args
        self.assertEqual([x.arguments[0].name for x in (first, second, source)], ["WIREX", "VIAY", "SEED"])
        self.assertEqual(first.arguments[1].source_text, "LAYER_NUMBER 5")
        self.assertEqual(first.arguments[3].value, 0.4)
        self.assertEqual(first.arguments[-1].arguments[0].arguments[0].name, "verts")
        self.assertEqual(search.arguments[1].source_text, "SEARCH_LEVEL EXACT")
        self.assertEqual([x.source_text for x in halo.arguments], ["PadX", "::", "PadY", "FROM_EXTENTS"])

    def test_layer_and_literal_roles(self):
        args = self.operation(
            CAPTURE + " LAYER_EMPTY Extra DONT_CARE LAYER_REGION ViaY critical WireX "
            "LAYER_CGLOBAL PadX WireX LAYER_PATTERN_MARKER DRAWN_LAYER WireX MarkX "
            'PATTERN_NAME_PREFIX Unit NUM_START 3 PATTERN_ATTR Kind "Dense class" STRING '
            'PATTERN_PROP scoreKey 5 INTEGER OUTFILE "Destination" OVERWRITE COMMENT "Pass A"')
        region, cglobal, marker, prefix, attr, prop, output = args[3:10]
        self.assertEqual(region.arguments[1].kind, "CRITICAL")
        self.assertEqual([x.name for x in cglobal.arguments], ["PADX", "WIREX"])
        self.assertEqual(marker.arguments[1].name, "WIREX")
        literals = (marker.arguments[-1], prefix.arguments[0], *attr.arguments[:2], output.arguments[0])
        self.assertTrue(all(isinstance(x, ast.StringLiteral) for x in literals))
        self.assertEqual([x.value for x in literals], ["MarkX", "Unit", "Kind", "Dense class", "Destination"])
        self.assertIsInstance(prop.arguments[0], ast.DfmPropertyLabel)
        self.assertEqual(prop.arguments[0].name, "scoreKey")

    def test_classification_and_reference_library(self):
        args = self.operation(
            'CLASSIFY LAYER_TARGET WireX SEED Seed HALO Avg("Pad Size") FROM_EXTENTS '
            "CLASSIFY_PROPERTY Tag OUTPUT UNIQUE CONSISTENT NO_HIER "
            "REFERENCE_LIB InputLib OUTREF_ALL ResultLib NEW_PAT_PROP NovelKey "
            "OUTFILE_NEW Added OUTFILE_COMMON Reused")
        call = args[2].arguments[0]
        self.assertIsInstance(call, ast.FuncCall)
        self.assertIsInstance(call.args[0], ast.DfmPropertyLabel)
        self.assertEqual((call.name, call.args[0].name), ("AVG", "Pad Size"))
        library = args[-1].arguments
        self.assertEqual(library[0].value, "InputLib")
        self.assertEqual(library[2].arguments[0].name, "NovelKey")
        self.assertEqual([x.arguments[0].value for x in library[3:]], ["Added", "Reused"])

    def test_by_polygon_property_target_is_not_a_second_input(self):
        args = self.operation(
            POLYGON + " VERTEX_PROP PROP_NAME Corners CLASSIFY_PROPERTY Family "
            "ADD_PROPERTY DIM_MIN_WIDTH LAYER_TARGET WireX MATCH_ORIENTATIONS REFLECTION "
            "DUP_COUNT dup_count CLASS_SORT_KEY dup_count DESCENDING CONSISTENT")
        self.assertEqual(args[3].arguments[1].source_text, "LAYER_TARGET WireX")
        sort = args[-1].arguments[1]
        self.assertEqual([x.kind for x in sort.arguments[1:]], ["DESCENDING", "CONSISTENT"])
        self.assertEqual(sort.arguments[0].name, "dup_count")

    def test_wrapping_and_following_operations(self):
        for sep in (" ", "\n", "\r\n // wrap\r\n "):
            body = sep.join(("DFM", "pattern", "Capture", "LAYER_PATTERN_MASK", "MaskZ",
                             "LAYER_TARGET", "WireX"))
            root, _ = self.trees("R { Hits = " + body + "\nVERTEX_PROP OR ViaY\nLAYER_NUMBER = WireX\n}")
            result, union, following = root.statements[0].body
            self.assertEqual((result.expression.source_text, union.op, following.name), (body, "OR", "LAYER_NUMBER"))
        root, _ = self.trees("Hits = DFM PATTERN " + CLASSIFY + "\nOUTPUT { WireX OR ViaY }")
        self.assertEqual(len(root.statements), 2)

    def test_strict_rejection_and_recovery(self):
        tails = ("CAPTURE LAYER_HOTSPOT ViaY PATTERN_HALO 2::3 FROM_EDGES LAYER_TARGET WireX",
                 "CLASSIFY LAYER_TARGET WireX SEED Seed HALO 2::",
                 "CLASSIFY LAYER_TARGET WireX SEED Seed HALO MAX()",
                 *(CAPTURE + " " + s for s in (
                     "LAYER_TARGET", "PATTERN_HALO 2", "LAYER_NUMBER 1 LAYER_NUMBER 2",
                     "OUTFILE APPEND", "OUTFILE Dest APPEND STORE_PATTERNS", "MATCH_ORIENT MATCH_ROTATION",
                     "VERTEX_PROP PROP_NAME", "PATTERN_PROP Score", "LAYER_PATTERN_MARKER BBOX")),
                 *(CLASSIFY + " " + s for s in (
                     "LAYER_MASK MaskZ", "OUTPUT ALL CONSISTENT", "OUTPUT ALL OUTPUT ALL",
                     "OUTPUT UNIQUE NO_HIER NO_HIER", "ALLOWED_SHIFT 1 SEARCH_LEVEL",
                     "OUTPUT ALL\nOUTPUT ALL", "CLASSIFY_PROPERTY\nOUTPUT ALL",
                     "ALLOWED_SHIFT\nSEARCH_LEVEL EXACT", "MATCH_ORIENTATIONS\nUnknownMode",
                     "ADD_PROPERTY DIM_MIN_SPACE LAYER_TARGET", "REFERENCE_LIB", "REFERENCE_LIB OUTREF_ALL",
                     "REFERENCE_LIB Lib OUTFILE Dest", "DUP_COUNT Hits CLASS_SORT_KEY")),
                 *(POLYGON + " " + s for s in ("LAYER_TARGET ViaY", "SEED Seed HALO 2", "DENSITY_PROP")))
        for tail in tails:
            with self.subTest(tail=tail):
                source = "Broken = DFM PATTERN " + tail + "\nKeep = WireX"
                with self.assertRaises(ParseError):
                    parse(source, strict=True)
                tree, errors = parse_with_diagnostics(source)
                self.assertEqual([d.code for d in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(source, "--strict", "--ast", rc=1)
                    recovered, keep = json.loads(self.native(source, "--ast"))["statements"]
                    self.assertEqual((recovered["type"], keep["name"]), ("ErrorNode", "KEEP"))
