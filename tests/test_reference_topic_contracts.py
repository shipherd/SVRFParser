"""Usage-based checks for topics without a complete marked SVRF example."""

import os
from pathlib import Path

from svrf_parser import ast, validate_svrf
from svrf_parser.command_dictionary import TOPICS
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, WorkedInventory, reference_pages


# Category letters follow marked blocks in the order in which they appear.
# F: incomplete fragment; N: netlist or script; O: report or generated output;
# C: non-SVRF comment; Q: typographic quotes; D: inconsistent with usage.
# The second column is a synthetic suffix, not a corrected manual example.
CONTRACTS = {
    "DFM CREATE LAYER POLYGONS": ("C", "[3 0 0 6 0 1 5]"),
    "DFM LEFDEF WARNING LIMIT": ("ODO", "7"),
    "DISCONNECT": ("F", ""),
    "DRC INCREMENTAL CONNECT WARNING": ("F", "ENABLE"),
    "DRC RESULTS DATABASE PRECISION": ("F", "1000"),
    "DRC TOLERANCE FACTOR NAR": ("F", "0.001"),
    "LAYOUT CASE": ("N", "YES"),
    "LAYOUT PATH2": ("F", '"second.gds"'),
    "LAYOUT PLACE CELL": ("FF", "out.gds GDSII Top Tile 1 90 0 3 7"),
    "LAYOUT PRIMARY2": ("F", "Top"),
    "LVS BLACK BOX PORT": ("FOO", "PadA MarkA TrackA"),
    "LVS BOX CUT EXTENT": ("F", "YES"),
    "LVS BUILTIN MOS NRD_NRS": ("F", "YES"),
    "LVS EXACT SUBTYPES": ("OO", "NO"),
    "LVS MOS SWAPPABLE PROPERTIES": ("F", "Sa Da"),
    "LVS NETLIST ALL TEXTED PINS": ("NN", "YES"),
    "LVS NETLIST CONNECT PORT NAMES": ("N", "YES"),
    "LVS PREFER NETS": ("F", "FILTER Power SOURCE"),
    "LVS REPORT OPTION": ("OOOOOOOOOO", "NONE"),
    "LVS REPORT TRIVIAL PORTS": ("O", "YES"),
    "LVS SPICE ALLOW DUPLICATE SUBCIRCUIT NAMES": ("DO", "YES"),
    "LVS SPICE ALLOW FLOATING PINS": ("N", "YES"),
    "LVS SPICE ERROR ON UNDEFINED PARAMETER": ("NO", "ALL"),
    "LVS SPICE EXCLUDE CELL": ("C", 'LAYOUT "IO*"'),
    "LVS SPICE OVERRIDE GLOBALS": ("NN", "YES"),
    "LVS SPICE PORT ANNOTATIONS": ("NNO", "NO"),
    "LVS SPICE PREFER PINS": ("N", "YES"),
    "LVS SPICE REDEFINE PARAM": ("N", "YES"),
    "LVS SPICE SCALE X PARAMETERS": ("NN", "MOS"),
    "LVS SPICE SLASH IS SPACE": ("NN", "YES"),
    "LVS SPICE STRICT WL": ("NNNN", "NONE"),
    "LVS STRICT SUBTYPES": ("OO", "NO"),
    "LVS SWAPPABLE HCELL PINS": ("N", "TRIVIAL"),
    "NET AREA RATIO ACCUMULATE": ("F", "1 2 > 1 [VALUE(1)+VALUE(2)]"),
    "NOT TOUCH EDGE": ("D", "1 2 ENDPOINT ALSO"),
    "PERC LDL LAYOUT REDUCE TOP LAYERS": ("C", "1 2"),
    "PERC LDL PRESERVE TRIVIAL PINS": ("N", "ALL"),
    "PERC LDL WAIVER PATH": ("F", '"waivers"'),
    "PERC SUMMARY REPORT": ("O", '"summary"'),
    "PEX NETLIST POSITION FILE": ("D", "YES"),
    "PEX NETLIST REPLICATED_DEVICE DELIMITER": ("OOQO", '"@"'),
    "PEX NETLIST SMASHED_DEVICE DELIMITER": ("QO", '"%"'),
    "POLYGON": ("F", "0 0 12 7 1"),
    "PORT LAYER MERGED POLYGON": ("FO", "1"),
    "PORT LAYER POLYGON": ("FO", "1"),
    "SOURCE CASE": ("N", "YES"),
}

OPERATIONS = {"DFM CREATE LAYER POLYGONS", "NET AREA RATIO ACCUMULATE", "NOT TOUCH EDGE"}
SETUP = {
    "LVS BLACK BOX PORT": "LAYER PadA 1\nLAYER MarkA 2\nLAYER TrackA 3\nTEXT LAYER MarkA\nCONNECT TrackA\n",
    "DISCONNECT": "DRC INCREMENTAL CONNECT YES\nCONNECT 1 2\n",
    "LAYOUT PATH2": "LAYOUT SYSTEM2 GDSII\nLAYOUT PRIMARY2 Top\n",
    "LAYOUT PRIMARY2": "LAYOUT SYSTEM2 GDSII\nLAYOUT PATH2 second.gds\n",
}


class TopicContracts(CrossParserChecks):
    def test_usage_in_context(self):
        for title, (_, suffix) in CONTRACTS.items():
            with self.subTest(title=title):
                row = (title + " " + suffix).rstrip()
                prefix = "OutputLayer = " if title in OPERATIONS else SETUP.get(title, "")
                src = prefix + row
                tree, _ = self.trees(src)
                node = tree.statements[-1]
                if title in OPERATIONS:
                    self.assertIsInstance(node, ast.LayerAssignment)
                    node = node.expression
                    self.assertIsInstance(node, ast.DRCOp)
                    self.assertEqual(node.op, title)
                else:
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords[0], title.split()[0])
                self.assertEqual(node.source_text, row)
                self.check(src)

    def test_exclusions_match_reference_inventory(self):
        if not (root := os.getenv("SVRF_MANUAL_ROOT")):
            self.skipTest("Requires the local reference")
        inventory = WorkedInventory(TOPICS)
        omitted = {title: blocks for title, blocks in reference_pages(Path(root))
                   if blocks and not DECKS.get(title)
                   and not any(inventory.select(title, block)[0] for block in blocks)}
        self.assertEqual({title: len(blocks) for title, blocks in omitted.items()},
                         {title: len(reasons) for title, (reasons, _) in CONTRACTS.items()})
        # Parsing a stream of words is not enough to identify a rule deck.
        for title, blocks in omitted.items():
            reasons, _ = CONTRACTS[title]
            for i, (reason, src) in enumerate(zip(reasons, blocks, strict=True), 1):
                if reason not in ("N", "O"):
                    continue
                with self.subTest(topic=title, example=i):
                    result = validate_svrf(src, strict=True, follow_includes=False, classify_external=False)
                    self.assertFalse(result.valid)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.native(src, "--strict", "--validate", "--diagnostics",
                                    "--no-includes", "--no-classify-external", rc=1)
