"""Source-only evidence for tests and the optional manual inventory. No manual text is shipped."""

import json
import re
from html.parser import HTMLParser

from svrf_parser.command_dictionary import TYPED_DIRECTIVES
from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves


# One-based worked-example blocks. Report output and SPICE netlists are not decks.
CHECK_EXAMPLES = {"DRC SELECT CHECK": (1,2,3,4), "DRC UNSELECT CHECK": (1,2),
                  "DFM SELECT CHECK": (1,2,3,4,5), "DFM UNSELECT CHECK": (1,),
                  "ERC SELECT CHECK": (1,2), "ERC UNSELECT CHECK": (1,),
                  "DRC SELECT CHECK BY LAYER": (1,), "DRC UNSELECT CHECK BY LAYER": (1,),
                  "DRC UNSELECT CHECK IF EMPTY": (1,)}
ERC_OUTPUT_EXAMPLES = {"ERC MAXIMUM RESULTS": (1, 2, 3), "ERC MAXIMUM VERTEX": (1, 2), "ERC RESULTS DATABASE": (1,),
                       "LVS EXECUTE ERC": (1,), "DRC SUMMARY REPORT": (1,), "ERC SUMMARY REPORT": (1,),
                       "DRC CELL NAME": (1,), "ERC CELL NAME": (1,),
                       "DRC MAXIMUM RESULTS NAR": (1, 2), "LVS PATHCHK MAXIMUM RESULTS": (1,)}
REPORT_CONTROL_EXAMPLES = {h: (1,) for h in ("DFM SUMMARY REPORT", "LVS REPORT MAXIMUM", "PERC REPORT MAXIMUM",
                                             "PERC REPORT PLACEMENT LIST MAXIMUM")}
ORIGINAL_LAYER_EXAMPLES = {"LAYER": (1, 2, 3), "LAYER MAP": (1, 4)}
LAYOUT_INPUT_EXAMPLES = {"LAYOUT MAGNIFY": (1, 2, 3, 4), "LAYOUT PATH": (1, 2, 3, 4),
                         "LAYOUT PRIMARY": (1,), "LAYOUT SYSTEM": (1, 2, 6, 8)}
PATH_MULTIPLE_EXAMPLES = {"LAYOUT PATH WIDTH MULTIPLE": (1,), "LAYOUT PATH EXTENSION MULTIPLE": (1,)}
DUAL_INPUT_EXAMPLES = {"LAYOUT PLACEMENT MULTIPLE": (1,), "LAYOUT SYSTEM2": (2,), "LAYOUT BUMP2": (2,)}
TOP_CELL_EXAMPLES = {"SOURCE PRIMARY": (1,)}
LAYOUT_EDIT_EXAMPLES = {
    "LAYOUT RENAME TEXT": tuple(range(1, 15)), "LAYOUT RENAME TEXT ORDER": (1,),
    "LAYOUT IGNORE TEXT": tuple(range(1, 6)), "LAYOUT IGNORE LAYER": (1,),
    "LAYOUT RENAME CELL": (1, 2, 3), "LAYOUT RENAME ALL": (1,),
}
RUN_CONTROL_EXAMPLES = {head: (1,) for head in (
    "SOURCE PATH", "SOURCE SYSTEM", "LAYOUT RENAME CLONE", "LAYOUT RENAME ICV",
    "LVS ABORT ON SUPPLY ERROR", "LVS ABORT ON SUPPLY SHORT",
)}
VIRTUAL_EXAMPLES = {
    "VIRTUAL CONNECT NAME": tuple(range(1, 9)), "VIRTUAL CONNECT BOX NAME": (1,),
    "VIRTUAL CONNECT REPORT": (1, 2), "VIRTUAL CONNECT REPORT MAXIMUM": (1,),
    "VIRTUAL CONNECT COLON": (1, 2, 3), "VIRTUAL CONNECT BOX COLON": (1, 2, 3),
    "VIRTUAL CONNECT DEPTH": (1,), "VIRTUAL CONNECT SEMICOLON AS COLON": (1,),
    "VIRTUAL CONNECT INCREMENTAL": (2,), "LVS CELL LIST": (1, 2),
}
REPORT_CONTROL_EXAMPLES["LVS REPORT WARNINGS"] = (1, 2, 3, 4, 5)
REPORT_CONTROL_EXAMPLES["LVS REPORT PINSWAPPED"] = (1,)
REPORT_CONTROL_EXAMPLES["MASK SVDB DIRECTORY"] = (1, 2, 3, 4, 5)
REDUCTION_EXAMPLES = {
    "LVS REDUCE": (2, 4, 5),
    **{"LVS REDUCE PARALLEL " + kind: (1,) for kind in ("BIPOLAR", "CAPACITORS", "DIODES", "MOS", "RESISTORS")},
    "LVS REDUCE SERIES CAPACITORS": (1,), "LVS REDUCE SERIES MOS": (1, 2),
    "LVS REDUCE SERIES RESISTORS": (1,), "LVS REDUCE SPLIT GATES": (1,),
}
LVS_DEVICE_EXAMPLES = {
    "LVS DEVICE TYPE": (1, 2, 4),  # Block 3 contains a placeholder device program.
    "LVS MAP DEVICE": tuple(range(1, 9)),
    "LVS FILTER": (1, 2, 4, 6, 7, 8),  # Blocks 3, 5, 9 and 10 are SPICE.
    "LVS FILTER UNUSED OPTION": (1,),
}
# Complete worked listings with no external inputs or expected diagnostics.
STANDALONE_EXAMPLES = {
    "UNIT LENGTH": (1, 2), "UNIT CAPACITANCE": (1, 2), "UNIT RESISTANCE": (1, 2),
    "EXCLUDE CELL": (1,),
    "FLAG ACUTE": (1, 2), "FLAG ANGLED": (1,), "FLAG SKEW": (1, 2), "FLAG OFFGRID": (1,),
    "FLAG NONSIMPLE": (1,), "FLAG NONSIMPLE PATH": (1,),
    "TEXT PRINT MAXIMUM": (1, 2, 3),
    "DRC MAXIMUM CELL NAME LENGTH": (1,),
    "DRC MAXIMUM UNATTACHED LABEL WARNINGS": (1,),
    "LAYOUT PROPERTY TEXT OASIS": (1,),
    "LVS PROPERTY RESOLUTION MAXIMUM": (1,),
    "LVS SIGNATURE MAXIMUM": (1,),
    "LVS SPICE OPTION": (1,),
    "LVS SPLIT GATE RATIO": (1,),
    "PERC LDL PROBE PAD LAYERS": (1,),
    "PEX EXTRACT FLOATING NETS": (1, 2, 3, 4, 5, 6),
    "PEX EXTRACT FLOATING NETS REDUCED DEPTH": (1, 2, 3),
    "PEX REDUCE TICER": (1, 2, 3),
    "PEX VIA CAPACITANCE": (1, 2, 3, 4, 5),
    "DRC CHECK TEXT": (1, 2),
    "DRC DENSITY": (1, 2, 3),
    "DRC RECON ADD CHECK": (1, 2, 4, 5, 7),
    "ERC CHECK TEXT": (2, 4, 6),
    "PERC PROPERTY": (1, 2, 3, 4),
    "PEX EXCEPTION SEVERITY": (1, 2, 3, 4, 5, 7, 9, 11, 13, 14, 17, 20, 23, 24, 26,
                               27, 29, 30, 32, 33, 34, 35, 37, 38, 39),
    "PEX EXTRACT TEMPERATURE": (1, 2, 3),
    "PEX NETLIST FILTER": (2, 5),
    "PEX PIN ORDER": (1, 2, 3, 4, 5, 6),
    "PEX REDUCE ANALOG": (1, 2, 3, 4, 5, 6, 7),
    "PEX REDUCE DIGITAL": (1, 2, 3, 4),
    "PEX REDUCE MINCAP": (1, 2, 3),
    "PEX REDUCE RONLY": (1, 2),
    "PEX NETLIST CHARACTER MAP": (1, 2, 3, 4, 5),
    "PEX NETLIST ESCAPE CHARACTERS": (1, 2),
    "PEX SENSITIVITY": (1, 2, 3, 4),
    "PEX XCELL PRECEDENCE": (1, 5),
    "DFM CIRCLE ANALYZE": (1, 2, 3),
    "DFM CIRCLE GENERATE": (4,),
    "DFM EMPTY": (1,),
    "DFM EXPAND ENCLOSURE": (1, 2, 3),
    "DFM FUNCTION": (1, 3, 4, 5, 6),
    "DFM OPTIMIZE": (1, 2, 4, 5, 9),
    "DFM OR": (2, 5),
    "DFM OR EDGE": (2,),
    "DFM PATTERN ANALYZE": (1, 2),
    "DFM PATTERN CAPTURE": (1, 2, 3),
    "DFM PATTERN CLASSIFY": (3,),
    "DFM PATTERN EXPORT": (2,),
    "DFM PATTERN FILTER": (1,),
    "DFM PATTERN SMOOTH": (1,),
    "DFM STADIUM ANALYZE": (1, 2, 3),
    "DRC INCREMENTAL CONNECT": (1,),
    "DRC NAR RDB": (1, 2),
    "DRC PRIORITIZE CHECK": (1,),
    "DRC TERMINATE EXECUTIVE CHECK": (1,),
    "DRC HYPER CONNECT": (1,),
    "DRC TOLERANCE FACTOR": (1,),
    "DRC TOLERANCE FACTOR NOT": (1,),
    "ERC PATH ALSO": (1,),
    "ERC PATHCHK": (1,),
    "EXPAND CELL": (1,),
    "EXPAND CELL TEXT": (1, 2, 3, 4),
    "FLATTEN CELL": (1,),
    "FLATTEN INSIDE CELL": (1,),
    "HCELL": (1,),
    "INCLUDE": (1, 2, 4, 6),
    "LAYOUT ALLOW DUPLICATE CELL": (1, 2),
    "LAYOUT BASE CELL": (1,),
    "LAYOUT CONVERT CIRCLE": (1,),
    "LAYOUT CONVERT MULTIGON SAMPLE": (1,),
    "LAYOUT GRATING LAYER": (1,),
    "LAYOUT NET LIST": (1, 2),
    "LAYOUT PHOTONICS LAYER": (1,),
    "LAYOUT PRESERVE CASE": (1, 2, 3, 4, 5),
    "LAYOUT PROPERTY AUDIT": (1,),
    "LAYOUT PROPERTY TEXT": (1,),
    "LAYOUT TEXT": (2,),
    "LAYOUT MERGE ON INPUT": (1,),
    "LVS ABORT ON ERC ERROR": (1,),
    "LVS APPLY UNUSED FILTER": (1,),
    "LVS AUGMENT HCELLS": (1,),
    "LVS AUTO EXPAND HCELLS": (1, 2, 3, 4),
    "LVS BOX": (1, 2, 3, 5, 6, 10, 14),
    "LVS BOX PEEK LAYER": (1,),
    "LVS CENTER DEVICE LOCATION": (1,),
    "LVS CLONE BY LVS BOX CELLS": (2,),
    "LVS COMPARE CASE": (1, 2, 3),
    "LVS COMPARE CASE STRICT": (1,),
    "LVS CONFIGURE UNUSED FILTER": (1, 2),
    "LVS CPOINT": (1,),
    "LVS EXCLUDE HCELL": (1, 3),
    "LVS EXPAND AMBIGUOUSLY HIGH SHORTED HCELLS": (1,),
    "LVS EXPAND ON ERROR": (1,),
    "LVS FLATTEN INSIDE CELL": (1, 2, 3, 4),
    "LVS GROUND NAME": (1,),
    "LVS GLOBAL LAYOUT NAME": (1,),
    "LVS HCELL REPORT": (1,),
    "LVS POWER NAME": (1,),
    "LVS SOFTCHK MAXIMUM RESULTS": (1, 2),
    "LVS IGNORE DEVICE PIN": (2,),
    "LVS ISOLATE SHORTS": (1, 2, 3, 5, 6),
    "LVS LAYOUT DISABLE HIGH SHORTS CELL LIST": (1,),
    "LVS MAXIMUM SHORT RESULTS": (1, 2),
    "LVS NETLIST BOX CONTENTS": (1,),
    "LVS NETLIST FILTER DEVICES": (4,),
    "LVS NETLIST UNNAMED BOX PINS": (1,),
    "LVS NL PIN LOCATIONS": (1,),
    "LVS NON USER NAME": (1, 2, 3, 4, 5, 6),
    "LVS PRECISE INTERACTION": (1,),
    "LVS PREFER PORT NETS": (1,),
    "LVS PRESERVE BOX CELLS": (1,),
    "LVS PRESERVE BOX PORTS": (1,),
    "LVS PROPERTY INITIALIZE": (1, 2),
    "LVS PROPERTY MAP": (1,),
    "LVS RECON ERC SELECT DEVICE": (1,),
    "LVS RECON SELECT CONNECTS": (5,),
    "LVS RECOGNIZE GATES": (1, 2),
    "LVS RECOGNIZE GATES TOLERANCE": (1, 2, 3, 4, 5, 6, 7),
    "LVS RELAX INITIAL CPOINTS": (1,),
    "LVS SHORT EQUIVALENT NODES": (1, 3),
    "LVS SHOW SEED PROMOTIONS MAXIMUM": (1,),
    "LVS SPICE ALLOW INLINE PARAMETERS": (1,),
    "LVS SPICE IGNORE PARAMETER": (2, 4),
    "LVS SPICE INSERT TEXT": (1, 2),
    "LVS SPICE MULTIPLIER NAME": (1, 3, 5, 7),
    "LVS SPICE RENAME PARAMETER": (2,),
    "LVS SPICE REPLICATE DEVICES": (2, 5),
    "LVS SUMMARY REPORT": (1,),
    "LVS WRITE INJECTED LAYOUT NETLIST": (1,),
    "LVS WRITE INJECTED SOURCE NETLIST": (1,),
    "LVS WRITE LAYOUT NETLIST": (1,),
    "LVS WRITE SOURCE NETLIST": (1,),
    "PERC GROUP": (3,),
    "PERC LDL ENABLE 3DAWARE": (1,),
    "PERC LDL LAYOUT REDUCE CELL LIST": (1,),
    "PERC LOAD": (1, 3, 4, 8),
    "PERC REPORT OPTION": (1,),
    "PERC VOLTAGE PROPAGATE DISTANCE LIMIT": (1,),
    "PERC VOLTAGE TRACE DISTANCE ENABLE": (1,),
    "PERC WAIVER COMMENT": (1,),
    "PERC WAIVER PATH": (1,),
    "PERC WARNING OPTION": (1,),
    "PEX 3DIC COUPLING": (2, 4),
    "PEX 3DREFERENCE": (1,),
    "PEX CAPACITANCE PARAMETERS": (1, 2, 3, 4),
    "PEX CMP MODE": (1, 3, 4, 7),
    "PEX CONTACT CAPACITANCE": (3,),
    "PEX CORNER CUSTOM": (1, 2),
    "PEX DENSITY OUTSIDE": (1,),
    "PEX FIELDSOLVER BOUNDARY": (1, 2, 3),
    "PEX FIELDSOLVER ENDCAP SPACING": (1,),
    "PEX EXTRACT EXCLUDE": (1, 2, 3),
    "PEX EXTRACT INCLUDE": (1, 2, 4),
    "PEX FIELDSOLVER ENVIRONMENT": (1,),
    "PEX FRACTURE FREQUENCY": (1, 2, 3),
    "PEX IGNORE RESISTANCE MARKER": (1,),
    "PEX INDUCTANCE DIFFERENTIAL PAIR": (2,),
    "PEX INDUCTANCE DRIVER FILE": (1,),
    "PEX INDUCTANCE FILTER": (1, 2, 3, 4),
    "PEX INDUCTANCE FREQUENCY": (1, 2),
    "PEX INDUCTANCE MAX RETURNS": (1,),
    "PEX INDUCTANCE MINLENGTH": (1, 2),
    "PEX INDUCTANCE RANGE": (1, 2),
    "PEX INDUCTANCE SWITCH TIME": (1,),
    "PEX INDUCTANCE VICTIM": (1,),
    "PEX INDUCTANCE VICTIM PATH": (1,),
    "PEX LEF EXTRACT CELL OBSTRUCTIONS": (2,),
    "PEX LEFDEF IGNORE BACKSLASH": (3,),
    "PEX MAGNIFY": (1, 2),
    "PEX NETLIST": (1, 2, 3, 5, 6, 8, 10, 12, 14, 16, 18, 20, 23, 25, 30, 32, 34, 36, 38, 40, 48, 51, 52, 55, 57, 59, 67, 69, 72, 74),
    "PEX NETLIST 3DIC": (2, 4, 7, 9, 11, 13, 15, 18, 20),
    "PEX NETLIST CAPACITANCE UNIT": (1, 2, 3, 4),
    "PEX NETLIST COMMENT": (1, 5, 7),
    "PEX NETLIST CONNECTION SECTION": (1, 2),
    "PEX NETLIST FILTER UNUSED OPTION": (3,),
    "PEX NETLIST GROUNDLAYER": (1,),
    "PEX NETLIST LINEWRAP": (1, 3),
    "PEX NETLIST LPE USING EXTMODE": (1, 3, 4),
    "PEX NETLIST MOSFET PROPERTY": (2,),
    "PEX NETLIST NODE PREFIX": (2,),
    "PEX NETLIST SELECT FILE": (1,),
    "PEX NETLIST SIMPLE": (1, 2),
    "PEX NETLIST SMASHED_NET DELIMITER": (2,),
    "PEX NETLIST UNSHORT DEVICE PINS": (1, 3),
    "PEX NETLIST UPPERCASE": (1, 2, 3),
    "PEX NETLIST VIA DEVICE": (2,),
    "PEX NETLIST VIRTUAL CONNECT": (1,),
    "PEX REDUCE MINMUTUAL": (1,),
    "PEX REDUCE MINRES": (1, 2, 3, 4, 5),
    "PEX REPORT": (1,),
    "PEX REPORT COUPLING CAPACITANCE": (1, 3, 5, 7),
    "PEX REPORT FS3": (1,),
    "PEX REPORT NETSUMMARY": (1, 2),
    "PEX REPORT OPENS": (1, 3, 5),
    "PEX REPORT POINT2POINT": (5, 6, 9),
    "PEX REPORT SHORTS": (1, 3),
    "PEX XACT LEFDEF": (1, 2),
    "PUSH CELL": (1,),
    "RESISTANCE CONNECTION": (6, 8),
    "RESISTANCE RHO": (1,),
    "SVRF DBDIFF OPTIONS": (1,),
    "SVRF ERROR": (1,),
    "SVRF FDI OPTIONS": (1,),
    "SVRF MESSAGE": (1,),
    "SVRF VERSION": (1,),
    "TEXT": (1,),
    "TITLE": (1,),
    "UNIT INDUCTANCE": (1,),
}
# Keep context-dependent decks in strict parsing and round-trip checks too.
WORKED_LISTINGS = {
    "LAYOUT TOP LAYER": (1,),
    "PEX GATE FRINGE SINGLE": (1,),
    "PEX NETLIST GLOBAL NETS": (1,),
    **STANDALONE_EXAMPLES,
    # Block 2 intentionally violates the two case-sensitivity prerequisites.
    "LVS COMPARE CASE STRICT": (1, 2),
    "DRC PRINT AREA": (1, 2),
    "DRC PRINT EXTENT": (1,),
    "DRC PRINT PERIMETER": (1,),
    "LAYOUT BASE LAYER": (1,),
    "LAYOUT CLONE BY LAYER": (1,),
    "LAYOUT CLONE BY POLYGON": (1, 2),
    "PERC LDL DISTRIBUTE PROBE": (1,),
    "PERC LDL PEX PAD LAYER": (1,),
    "PEX IGNORE INDUCTANCE": (1,),
    "PEX UNMAP": (1,),
    "DFM ASSERT": (1, 3),
    "DRC RECON ADD CHECK BY LAYER": (2, 3, 4, 5),
    "DRC RECON REMOVE CHECK": (1, 2, 4),
    "DRC RECON REMOVE CHECK BY LAYER": (2, 3),
    "PEX EXTRACT RGATE": (1, 3, 4, 5, 6, 7, 8, 10, 12, 13),
    "PEX IGNORE CAPACITANCE": (1, 2, 3),
    "PEX IGNORE CAPACITANCE VIANAME": (1,),
    "PEX IGNORE RESISTANCE": (1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
    "PEX IGNORE RESISTANCE DEVICE": (1, 2, 3),
    "PEX REDUCE VIA CAPACITANCE": (1, 2, 3),
    "PEX REDUCE VIA RESISTANCE": (1, 2, 3, 4, 5, 6, 7, 8),
    "DFM YS AUTOSTART": (1,),
    "PARASITIC VARIATION": (1,),
    "DRC SELECT RDB": (2, 3, 4, 5, 7),
    "DRC UNSELECT RDB": (2, 3, 4, 5, 7),
    "PEX EXTRACT CGATE": (1, 2, 3, 4, 5, 6, 8),
    "PEX FIELDSOLVER CELL_ARRAY": tuple(range(1, 11)),
    "PEX FIELDSOLVER MODE": (1, 2, 3, 5, 7, 9, 10),
    "PEX MAP": (1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12),
    "PEX REDUCE CC": (1, 3, 4, 5, 6, 7),
    "PEX NETLIST POSTPROCESS": (1,),
    "DFM CAF": (1, 2, 3),
    "DFM CELLBOUNDARY": (1,),
    "DFM CIRCLE GENERATE": (1, 2, 3, 4),
    "DFM CLASSIFY": (1, 2),
    "DFM DENSITY": (1, 2),
    "DFM EXPAND ENCLOSURE": (1, 2, 3, 4, 5),
    "DFM EXTEND": (1, 2),
    "DFM FILTER": (1, 2, 3, 4),
    "DFM FUNCTION": (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11),
    "DFM GCA": (1,),
    "DFM JOGCLEAN": (1, 2, 3, 4),
    "DFM MAT": (1, 2, 3, 4, 5, 6),
    "DFM NARAC": (1, 2),
    "DFM OPTIMIZE": (1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
    "DFM OR": (1, 2, 3, 4, 5, 6),
    "DFM OR EDGE": (1, 2),
    "DFM PATTERN ANALYZE": (1, 2, 3),
    "DFM PATTERN CAPTURE": (1, 2, 3, 4),
    "DFM PATTERN CLASSIFY": (1, 2, 3, 4),
    "DFM PATTERN CLUSTER": (1,),
    "DFM PATTERN EXPORT": (1, 2),
    "DFM PUZZLE ANALYZE": (1, 2),
    "DFM RDB DEF": (1, 2, 3),
    "DFM RECTANGLES": (1, 2, 3, 4),
    "DFM REMOVE EDGE": (1,),
    "DFM SEGMENT": (1, 2),
    "DFM SPEC CONTOUR": (1, 2, 3),
    "DFM SPEC EXTEND": (1, 2, 3, 4),
    "DFM SPEC FILL OPTIMIZER": (1, 2, 3),
    "DFM SPEC FILL SPACEGROUP": (1,),
    "DFM SPEC RANDOM SPOT FAULT": (1, 2, 3, 4, 5, 6),
    "DFM STAMP": (1, 2),
    "DFM STRIPE": (1,),
    "DFM TEARDROP ANALYZE": (1, 2),
    "DFM TRANSFORM": (1, 2, 3),
    "DRC MAGNIFY DENSITY": (1,),
    "DRC MAXIMUM RESULTS DENSITY": (1,),
    "EXCLUDE ACUTE": (1,), "EXCLUDE ANGLED": (1,), "EXCLUDE OFFGRID": (1,),
    "ERC TVF": (1,),
    "FLATTEN": (1,),
    "INSIDE EDGE": (1,),
    "LAYER RESOLUTION": (1,),
    "LAYOUT DEPTH": (2,),
    "LAYOUT FILL LAYER": (1,),
    "LAYOUT NET LIST": (1, 2, 3, 4),
    "LVS ABORT ON BAD DFM ACCESS": (1,),
    "LVS ABORT ON DEVICE CELL CONFLICT": (1,),
    "LVS ABORT ON SOFTCHK": (1,),
    "LVS BUILTIN DEVICE PIN SWAP": (1, 2, 3),
    "LVS DB CONNECTIVITY LAYER": (1,),
    "LVS DB LAYER": (1,),
    "LVS DISCARD PINS BY DEVICE": (1, 3, 5, 7, 9, 11, 13),
    "LVS NETLIST BUILTIN PROPERTY CONVERSION": (1,),
    "LVS NETLIST COMMENT CODED PROPERTIES": (1,),
    "LVS NETLIST FILTER DEVICES": (1, 2, 4),
    "LVS NETLIST PROPERTY": (1,),
    "LVS PROPERTY MAP": (1, 2),
    "LVS RECON SELECT CONNECTS": (2, 3, 4, 5),
    "LVS SELECT DEVICE BY SEED LAYER": (1,),
    "LVS SHOW SEED PROMOTIONS": (1,),
    "LVS SOFTCHK": (1, 2),
    "LVS SPICE CULL PRIMITIVE SUBCIRCUITS": (1,),
    "LVS UNSELECT DEVICE BY SEED LAYER": (1,),
    "NET AREA": (1,),
    "PERC LDL CD CONSTRAINT": (1, 2, 3),
    "PERC LDL ENABLE CELL BASED FLOW": (1, 2),
    "PERC LOAD": (1, 2, 3, 4, 5, 8),
    "PERC NETLIST": (4,),
    "PEX BA MAPFILE": (6, 25, 29),
    "PEX DEF MAP": (1,),
    "PEX DENSITY ACTUAL": (1,),
    "PEX DENSITY CONTEXT": (1,),
    "PEX DENSITY ESTIMATE": (1,),
    "PEX DENSITY MODE": (2,),
    "PEX DENSITY WINDOW": (1, 2, 3, 4, 5, 6, 7, 8),
    "PEX EXTRACT BULK ... IDEAL": (2, 4),
    "PEX FILL MODEL": (1,),
    "PEX FRACTURE_2D": (2,),
    "PEX IGNORE RESISTANCE MARKER": (1, 2, 3, 4, 5),
    "PEX INDUCTANCE ... FREQUENCY": (1, 2),
    "PEX INDUCTANCE ... SWITCH TIME": (1, 2),
    "PEX INDUCTANCE DIFFERENTIAL PAIR": (1, 2),
    "PEX INDUCTANCE EXTRACT LAYERS": (1,),
    "PEX MAP REQUIRED": (1,),
    "PEX NETLIST": (1, 2, 3, 5, 6, 8, 10, 12, 14, 16, 18, 20, 23, 25, 28, 30, 32, 34, 36, 38, 40, 48, 51, 52, 54, 55, 57, 59, 62, 64, 67, 69, 72, 74),
    "PEX REPLACE VIANAME": (1,),
    "PEX RESISTANCE PARAMETERS": (1, 2, 3, 6, 8),
    "PEX RESISTANCE PARAMETERS ... RSH": (1,),
    "PEX RESISTANCE PARAMETERS ... TRIM_VIAS": (1, 2),
    "PEX SCALE COUPLING": (1, 2),
    "PEX SCALE RESISTANCE": (1, 2),
    "PEX SLOTS HANDLING": (1,),
    "RESISTANCE CONNECTION": (1, 2, 3, 6, 8),
    "RESISTANCE DEVICE_SEED": (1, 2),
    "RESISTANCE SHEET": (1,),
}
FILL_COORDINATE_EXAMPLES = (2, 3, 6, 7, 8, 12, 17, 18, 21, 22, 27, 28)
FILL_VARIANT_EXAMPLES = (13, 14, 15, 16, 19, 23, 24, 25, 26, 29, 30, 31)

PEX_LAYER_EXAMPLES = {
    "PEX BIAS PREFERRED DIRECTION": (1, 2, 3), "PEX EXTRACT ENCLOSURE": (3,),
    "PEX GROUND": (1,), "PEX POWER": (1,),
}

PEX_PROCESS_EXAMPLES = {
    "PEX CORNER": (1,), "PEX XACT CORNER": (1, 2, 3, 4),
    "PEX XACT NOXREF": (2, 4, 6, 8, 11), "PEX MARKER": (1, 2, 3, 4),
    "PEX GENERATE DRIVER FILE TAG": (1, 2), "PEX PROBE FILE": (1, 3, 5, 8),
}

DIRECT_EXAMPLES = {
    "PEX INDUCTANCE MODE": (1, 3, 6, 9, 10, 13, 16),
    "LAYOUT POLYGON": (1,),
    **PEX_LAYER_EXAMPLES,
    "PEX FIN": (1,), "PEX ELAYER": (1,), "PEX GROUND LAYER": (1, 2),
    "PEX RESISTANCE BAR VIA": (1, 2), "PEX RESISTANCE OPEN LAYER": (2, 3),
    "PEX DEF PORT MAP": (2,), "PEX NETLIST EMIR_RES": (1, 3, 5, 7, 9, 11),
    **PEX_PROCESS_EXAMPLES,
    "PEX REPLACE": (1, 2, 3, 4), "PEX IDEAL": (1, 3),
    **WORKED_LISTINGS,
    "CAPACITANCE ORDER": (1, 2),
    "DFM PATTERN MEASURE": (1, 2, 3, 4, 5, 6),
    "DEVICE LAYER": (1, 2, 3), "LVS ANNOTATE DEVICES": (1, 2, 4), "LVS PUSH DEVICES": (1, 2),
    **LVS_DEVICE_EXAMPLES,
    **REDUCTION_EXAMPLES,
    "DEVICE": (1, 2, 3, 4, 5, 8),
    **LAYOUT_EDIT_EXAMPLES,
    **VIRTUAL_EXAMPLES,
    **CHECK_EXAMPLES,
    **ERC_OUTPUT_EXAMPLES,
    **REPORT_CONTROL_EXAMPLES,
    **ORIGINAL_LAYER_EXAMPLES,
    **LAYOUT_INPUT_EXAMPLES,
    **PATH_MULTIPLE_EXAMPLES,
    **DUAL_INPUT_EXAMPLES,
    **TOP_CELL_EXAMPLES,
    **RUN_CONTROL_EXAMPLES,
    "AND": (1, 2, 3, 4, 5, 7, 8), "OR": (1,), "COPY": (3, 5, 6, 8),
    "ANGLE": (1, 2, 3, 4, 5), "NOT ANGLE": (1, 2), "DFM COG": (1, 2),
    "DFM ALIGN": (1,), "DFM GROW": (1, 2), "DFM MEASURE": (1, 4, 5, 6, 7, 8), "TDDRC": (1, 2),
    "DFM PROPERTY": tuple(range(1, 20)), "DFM PROPERTY SELECT SECONDARY": tuple(range(1, 10)),
    "DFM TRANSITION": (1, 2, 3, 4),
    "DFM TEXT": (1, 2, 3, 4), "DFM PROPERTY MERGE": (1, 2),
    "DRC AUTOMAP RESULTS DATABASE": (1,), "LAYOUT TEXT FILE": (1,), "LVS REPORT": (1,),
    "PERC CONSTRAINTS PATH": (1,), "PERC LDL PROBE PATH": (2,),
    "PERC PATTERN PATH": (1, 3), "PERC REPORT": (1,), "PERC UPF PATH": (1,),
    "SHIFT": (1, 2), "ROTATE": (1,), "SNAP": (1, 2, 3), "DFM SHIFT EDGE": (1, 2),
    "DEANGLE": (1,), "DFM EXPAND EDGE": (1, 2),
    "EXTENT": (1, 2), "EXTENT DRAWN": (1, 2, 3, 4, 5, 6), "EXTENT CELL": (1, 2),
    "LAYOUT CELL LIST": (1, 2, 3, 4, 5, 6), "LAYOUT PRESERVE CELL LIST": (1,), "PEX PRESERVE CELL LIST": (1,),
    "LAYOUT WINDOW CELL": (1,), "LAYOUT WINDEL CELL": (1,),
    "STAMP": (1,), "DFM DIRECTION": (1, 2, 3, 4, 5),
    "RECTANGLES": (1, 2, 3, 4, 5), "DFM PROPERTY SINGLETON": (1,),
    "DFM PROPERTY NET": (1, 2, 3, 4), "LAYOUT WINDOW LAYER": (1, 2), "LAYOUT WINDEL LAYER": (1, 2, 3),
    "DRAWN ACUTE": (1,), "DRAWN ANGLED": (1,), "DRAWN OFFGRID": (1,), "DRAWN SKEW": (1,),
    "LAYOUT PATH LAYER": (1,), "LAYOUT MULTIGON LAYER": (1,),
    "LAYOUT INPUT EXCEPTION SEVERITY": (1, 2, 3), "LAYOUT INPUT EXCEPTION RDB": (1,),
    "DRC MAGNIFY RESULTS": (4, 5), "DRC CHECK MAP": (1, 2),
    "DRC RESULTS DATABASE": (1, 2, 3, 4, 5), "DRC RESULTS DATABASE LIBNAME": (1,),
    "DRC MAXIMUM RESULTS": (1, 2), "DRC MAXIMUM VERTEX": (1,),
    "INTERNAL": (2,), "EXTERNAL": (1,), "ENCLOSURE": (1, 2),
    "SIZE": (1, 2, 3, 4, 5), "DFM SIZE": (1,), "RESOLUTION": (1,), "GROW": (1,), "SHRINK": (1,), "EXTENTS": (1, 2, 3),
    "WITH WIDTH": (1, 2), "NOT WITH WIDTH": (1,),
    "NOT WITH NEIGHBOR": (1,),
    "HOLES": (1, 2, 3, 4), "DONUT": (1, 2), "NOT AREA": (1,), "VERTEX": (1,),
    "PATH LENGTH": (1, 2),
    "VARIABLE": (3,),  # The other blocks contain an ellipsis, a shell command or incomplete TVF.
    "DRC TOLERANCE LENGTH": (1,), "DRC TOLERANCE COINCIDENT EDGE": (1,), "DRC TOLERANCE WITH EDGE": (1,),
    "RECTANGLE": tuple(range(1, 8)), "NOT RECTANGLE": tuple(range(1, 7)),
    "RECTANGLE ENCLOSURE": (1, 2),
    "DFM SPACE": (1, 2), "DFM FILL": tuple(range(1, 11)),
    "TRACE PROPERTY": (*range(1, 7), 9, *range(13, 25)),
    "DFM CRITICAL AREA": (1, 3, 4, 5, 6, 7, 8, 9, 10),
    "DFM HISTOGRAM": (1,),
    "DFM COPY": tuple(range(1, 13)),
    "DFM REDUNDANT VIAS": (1,), "DFM REDUNDANT VIAS COUNT": (1, 2),
    "DFM ARRAY REGION": (1, 2, 3), "PATHCHK": (1, 2, 3, 4, 5),
    "DFM DATABASE": (1, 2, 3),
    "DFM ANALYZE": (1, 3, 4, 5),  # Block 2 is a standalone expression fragment.
    "DFM PITCH": (1,),
    "PUSH": (1,),
    "DFM WRAP": (1, 2, 3, 4, 5), "DFM READ": (1, 2),
    "DFM SPEC FILL": tuple(sorted(FILL_COORDINATE_EXAMPLES + FILL_VARIANT_EXAMPLES + (4, 5, 9, 10, 11))),
    "DFM SPEC FILL SHAPE": (1, 3, 4, 5),
    "PEX XACT CONTROL": (1, 2, 4, 6),  # Block 3 is an external control file, not a rule deck.
    "PEX REDUCE PARALLEL MOS": (1, 2, 3, 4, 5, 6, 7, 8, 9),
    "GROUP": (2, 5),  # Other blocks contain an ellipsis, a malformed quotation, or compiler output.
    "OFFGRID": (1, 2, 3, 4, 6, 7, 8),  # Block 5 supplies only variable declarations.
    "OFFGRID DIRECTIONAL": (1, 2, 3),
    "CONNECT": (2, 3, 4), "SCONNECT": (1,), "DENSITY": (1, 2, 3, 4, 5, 6, 7, 8),
    "DENSITY CONVOLVE": (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13),
    "DFM DV": (1, 2, 3, 4), "DFM DV ANALYZE": (1,), "DFM DV INTERACT": (1, 2), "DFM DV OVERRIDE": (1, 2),
    "CONVEX EDGE": (1, 2, 3, 4, 5), "DFM DEFAULTS": (1, 2, 3, 4, 5, 6), "DFM PATTERN MATCH REPORT": (1, 2),
    "DFM PATTERN IMPORT": (1, 2), "DFM PATTERN MATCH": (1,), "DFM SPEC PATTERN MATCH LAYER_MAP": (2,),
    "DFM RDB": (1,), "DFM RDB ASCII": (1,), "DFM RDB CSG": (1,), "DFM RDB GDS/OASIS": (1, 2),
    "DFM SELECT BY NET": (1, 2), "DFM SPEC VIA REDUNDANCY": (1, 2),
    "DFM SPEC VIA REDUNDANCY COUNT": (1, 2, 3, 4), "EXPAND TEXT": (1,),
    "DRC EXECUTE LUP_GROW": (1, 2, 3), "ENCLOSE RECTANGLE": (1,), "EXCLUDE SKEW": (1,), "INTERACT": (1,),
    "INSIDE CELL": (1, 2, 4), "SVRF PROPERTY": (1, 2, 3, 4),
    "LAYER DIRECTORY": (1,), "LAYOUT PRECISION": (1, 2), "LVS REPORT UNITS": (1, 5),
    "NET": (1,), "NOT NET": (1, 2), "NET AREA RATIO PRINT": (1,), "NET INTERACT": (1, 2),
    "NET AREA RATIO": (1, 2, 3, 4, 5, 6), "NET AREA RATIO COUPLED": (1, 2), "DRC MAGNIFY NAR": (1,),
    "PEX THICKNESS EQN": (1,), "PEX THICKNESS NOMINAL": (1,),
    "NOT ENCLOSE RECTANGLE": (1,), "NOT INTERACT": (1,),
    "NOT INSIDE CELL": (1,), "NOT TOUCH": (1,), "OR EDGE": (1,), "PRECISION": (1, 2, 3, 4),
    "TEXT DEPTH": (1,), "TEXT LAYER": (1,), "ATTACH": (1,), "PORT LAYER TEXT": (1, 3), "PORT DEPTH": (2,),
    "DRC MAP TEXT": (1, 2, 3), "DRC MAP TEXT DEPTH": (1, 2), "DRC MAP TEXT LAYER": (1, 2, 3, 4),
    "LVS BLACK BOX PORT DEPTH": (1,),
    "WITH EDGE": (1, 2, 3, 4), "WITH TEXT": (1, 4, 5, 6), "NOT WITH TEXT": (1,),
}

# These complete setup decks exercise other operations than the one in the
# page title. Keep their evidence separate from the operation-specific tests.
STANDALONE_SETUP = {
    "LVS CENTER DEVICE PINS": (2,), "LVS NETLIST INTERNALLY FLOATING PINS": (2,),
    "PEX FRACTURE_2D": (1,), "PEX MAP REQUIRED": (2,),
    "PEX NETLIST RESISTANCE DIMENSIONS UNSCALE": (1,), "PEX PLUG CAPACITANCE": (1,),
    "PEX XACT CONTROL": (5,), "PEX XCELL PRECEDENCE": (2, 7),
    "DFM SPEC PATTERN MATCH LAYER_MAP": (1,),
    "DRC RECON ADD CHECK": (3,), "DRC RECON REMOVE CHECK": (3,),
    "DRC RECON ADD CHECK BY LAYER": (1,), "DRC RECON REMOVE CHECK BY LAYER": (1,),
    "LVS BOX": (9,), "LVS ISOLATE SHORTS": (4,),
    "LVS OUT OF RANGE EXCLUDE ZERO": (1,), "TRACE PROPERTY": (12,),
}
SETUP_EXAMPLES = {
    **STANDALONE_SETUP,
    "PEX BULK MODEL": (1,), "PEX DENSITY MODE": (1,), "PEX PLUG CAPACITANCE": (1, 2),
    "DRC RECON ADD CHECK": (3, 6),
    "DRC SELECT RDB": (1,), "DRC UNSELECT RDB": (1,),
    "AND": (6,), "COPY": (1, 4, 7), "STAMP": (2, 3, 4), "CONNECT": (5,),
    "LVS USE CAREFUL AND": (1,), "LVS RECON SELECT CONNECTS": (1,),
    "RESISTANCE CONNECTION": (4,), "OFFGRID": (5,),
}


def _with_setup(examples, setup):
    combined = dict(examples)
    for title, indices in setup.items():
        combined[title] = tuple(sorted((*examples.get(title, ()), *indices)))
    return combined


DECKS = _with_setup(DIRECT_EXAMPLES, SETUP_EXAMPLES)

# These examples provide their own inputs. Others refer to layers or macros from surrounding prose.
VALIDATE = _with_setup({
    "COPY": (4,), "OFFGRID": (5,),
    "PEX REDUCE PARALLEL MOS": (1, 3, 5, 6, 7, 8, 9),
    "PEX INDUCTANCE MODE": (1, 3, 6, 9, 10, 16),
    **PEX_LAYER_EXAMPLES,
    "PEX NETLIST EMIR_RES": (1, 3, 7, 11),
    **PEX_PROCESS_EXAMPLES,
    **STANDALONE_EXAMPLES,
    "DRC PRINT AREA": (2,),
    "LAYOUT CLONE BY POLYGON": (1,),
    "DRC RECON REMOVE CHECK": (1, 4),
    "DRC RECON REMOVE CHECK BY LAYER": (3,),
    "PEX EXTRACT RGATE": (12, 13),
    "PEX IGNORE RESISTANCE": (3, 5),
    "PEX REDUCE VIA CAPACITANCE": (1, 3),
    "PEX REDUCE VIA RESISTANCE": (1, 3, 6, 7, 8),
    "DRC SELECT RDB": (2, 3, 4, 5),
    "DRC UNSELECT RDB": (2, 3, 4, 5),
    "PEX EXTRACT CGATE": (1, 2, 3, 4, 6, 8),
    "PEX FIELDSOLVER CELL_ARRAY": tuple(range(1, 11)),
    "PEX XACT CONTROL": (1, 2, 4, 6),
    "PEX FIELDSOLVER MODE": (1, 2, 3, 5, 7, 9),
    "PEX MAP": (1, 2, 3, 4, 5, 7, 8, 10, 11, 12),
    "PEX REDUCE CC": (1, 3, 4, 5, 7),
    "LVS ANNOTATE DEVICES": (4,),
    **LVS_DEVICE_EXAMPLES, "LVS MAP DEVICE": (*range(1, 7), 8),  # Block 7 repeats an old selector.
    **REDUCTION_EXAMPLES,
    "DRC MAP TEXT": (1, 2, 3), "DRC MAP TEXT DEPTH": (1, 2), "DRC MAP TEXT LAYER": (1, 2, 3, 4),
    "TEXT DEPTH": (1,), "LVS BLACK BOX PORT DEPTH": (1,),
    "DFM FILL": (1, 10),
    "DFM DEFAULTS": (6,), "DFM FILTER": (3, 4),
    "DFM PROPERTY SELECT SECONDARY": (8,), "DFM REDUNDANT VIAS COUNT": (1, 2),
    "DFM SPEC FILL": (5, 16, 23, 24, 25, 27, 29, 30, 31),
    **LAYOUT_EDIT_EXAMPLES,
    **VIRTUAL_EXAMPLES, "VIRTUAL CONNECT NAME": tuple(range(1, 8)),  # Block 8 documents forbidden combinations.
    **ERC_OUTPUT_EXAMPLES,
    **REPORT_CONTROL_EXAMPLES,
    **ORIGINAL_LAYER_EXAMPLES,
    **LAYOUT_INPUT_EXAMPLES,
    **PATH_MULTIPLE_EXAMPLES,
    **{k: v for k, v in DUAL_INPUT_EXAMPLES.items() if k != "LAYOUT BUMP2"},
    **TOP_CELL_EXAMPLES,
    **RUN_CONTROL_EXAMPLES,
    **{head: blocks for head, blocks in CHECK_EXAMPLES.items() if not head.endswith("IF EMPTY")},
    "DRC MAXIMUM RESULTS": (1, 2), "DRC MAXIMUM VERTEX": (1,),
    "DRC RESULTS DATABASE": (1, 2, 3, 4), "DRC RESULTS DATABASE LIBNAME": (1,),
    "LAYOUT INPUT EXCEPTION SEVERITY": (1, 2, 3), "LAYOUT INPUT EXCEPTION RDB": (1,), "DRC MAGNIFY RESULTS": (4, 5),
    "DRAWN ACUTE": (1,), "DRAWN ANGLED": (1,), "DRAWN OFFGRID": (1,), "DRAWN SKEW": (1,),
    "LAYOUT PATH LAYER": (1,), "LAYOUT MULTIGON LAYER": (1,),
    "DFM PROPERTY NET": (2,),
    "DENSITY CONVOLVE": (1, 5, 6, 7, 8, 9, 10, 11),
    "GROUP": (2, 5),
    "PERC CONSTRAINTS PATH": (1,), "PERC REPORT": (1,), "PERC UPF PATH": (1,),
    "RECTANGLES": (1, 2, 4),
    "EXTENT": (1, 2), "EXTENT DRAWN": (1, 3, 6), "EXTENT CELL": (1,),
    "LAYOUT CELL LIST": (1, 2, 5), "LAYOUT PRESERVE CELL LIST": (1,), "PEX PRESERVE CELL LIST": (1,),
    "LAYOUT WINDOW CELL": (1,), "LAYOUT WINDEL CELL": (1,),
    "DFM SHIFT EDGE": (2,),
    "RESOLUTION": (1,),
    "VARIABLE": (3,),
    "DRC TOLERANCE LENGTH": (1,), "DRC TOLERANCE COINCIDENT EDGE": (1,), "DRC TOLERANCE WITH EDGE": (1,),
    "DFM PROPERTY": (5, 11, 14, 16),
    "DFM TEXT": (1,), "DFM PROPERTY MERGE": (2,),
    "DRC AUTOMAP RESULTS DATABASE": (1,), "LVS REPORT": (1,), "PERC PATTERN PATH": (1, 3),
    "DFM WRAP": (3, 4, 5), "DFM READ": (1, 2),
    "DFM PITCH": (1,),
    "DFM DATABASE": (1, 2, 3),
    "PATHCHK": (2, 5),
    "AND": (7,),
    "TRACE PROPERTY": (*range(1, 7), 9, 23),
    "DFM GROW": (1,),
    "DFM COPY": (11, 12),
    "DFM DV": (1, 2, 4), "DFM DV ANALYZE": (1,), "DFM DV OVERRIDE": (1,),
    "DFM RDB ASCII": (1,),
    "DFM SELECT BY NET": (1,),
    "DFM PATTERN IMPORT": (1, 2),
    "DFM SPEC VIA REDUNDANCY COUNT": (1, 2, 3, 4), "DRC EXECUTE LUP_GROW": (1,),
    "INTERACT": (1,), "LAYER DIRECTORY": (1,), "LAYOUT PRECISION": (1, 2), "LVS REPORT UNITS": (1, 5),
    "PRECISION": (1, 2, 3, 4), "SVRF PROPERTY": (2, 3, 4),
}, STANDALONE_SETUP)


class ExampleBlocks(HTMLParser):
    def __init__(self, *, all_pre=False):
        super().__init__()
        self.all_pre = all_pre
        self.blocks = []
        self.div_depth = 0
        self.in_code = False

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class", "").split()
        if tag == "div" and (self.div_depth or "Examples" in classes):
            self.div_depth += 1
        elif tag == "pre" and (self.all_pre or self.div_depth and "codeblock" in classes):
            self.blocks.append([])
            self.in_code = True

    def handle_endtag(self, tag):
        if tag == "div" and self.div_depth:
            self.div_depth -= 1
        elif tag == "pre":
            self.in_code = False

    def handle_data(self, data):
        if self.in_code:
            self.blocks[-1].append(data)

# These statement families have dedicated AST fields, not flat positional arguments.
_TYPED = frozenset({*TYPED_DIRECTIVES, *VIRTUAL_EXAMPLES, *CHECK_EXAMPLES, *ERC_OUTPUT_EXAMPLES,
                   *REPORT_CONTROL_EXAMPLES, *ORIGINAL_LAYER_EXAMPLES, *PATH_MULTIPLE_EXAMPLES,
                   *DUAL_INPUT_EXAMPLES, *TOP_CELL_EXAMPLES, "LAYOUT PATH", "LAYOUT PRIMARY",
                   "LAYOUT MAGNIFY", "LAYOUT PATH2", "LAYOUT PRIMARY2", "CONNECT", "DEVICE", "GROUP",
                   "LAYOUT MULTIGON LAYER", "LAYOUT PATH LAYER",
                   "LAYOUT INPUT EXCEPTION SEVERITY", "LAYOUT INPUT EXCEPTION RDB", "DRC MAGNIFY RESULTS", "DRC CHECK MAP",
                   "DRC RESULTS DATABASE", "DRC RESULTS DATABASE LIBNAME",
                   "DRC MAXIMUM RESULTS", "DRC MAXIMUM VERTEX",
                   "TEXT LAYER", "PORT LAYER TEXT", "PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON",
                   "DRC MAP TEXT LAYER", "TEXT DEPTH", "PORT DEPTH", "DRC MAP TEXT DEPTH", "LVS BLACK BOX PORT DEPTH",
                   *LAYOUT_EDIT_EXAMPLES, "LVS REDUCE", "PEX THICKNESS", "TRACE PROPERTY", "VARIABLE",
                   "DFM SPEC RANDOM SPOT FAULT",
                   *LVS_DEVICE_EXAMPLES, "LVS ANNOTATE DEVICES", "LVS PUSH DEVICES", "LVS LARGE DEVICE LAYER"})
_SIMPLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*", re.ASCII)
POSITIONAL_NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")


class WorkedInventory:
    """Identify complete, checkable blocks using the reference, not parser output."""

    def __init__(self, records):
        self.kinds = {title: kind for title, kind, _, _, _ in records}
        self.primary = {title: head for title, _, head, _, _ in records}
        self.heads = {tuple(head.split()) for head in self.primary.values() if head}
        self.open = set()
        self.closed = {}
        for _, kind, head, forms, _ in records:
            if head and (kind != "statement" or forms is None):
                self.open.add(head)
        for _, kind, head, forms, _ in records:
            if head and head not in self.open:
                for form in forms:
                    self.closed[tuple((head+" "+form).split())] = head
        self.generic = {head for _, kind, head, _, _ in records
                        if kind == "statement" and head in self.open and head not in _TYPED}

    def select(self, title, src):
        head = self.primary.get(title)
        if not head:
            return None, ()
        rows = tuple(tuple(line.split()) for raw in src.splitlines()
                     if (line := raw.partition("//")[0].strip()))
        folded = tuple(tuple(w.upper() for w in row) for row in rows)
        if rows and all(row in self.closed for row in folded) and any(self.closed[row] == head for row in folded):
            return "closed", rows
        if head in self.generic and len(rows) == 1 and all(
                _SIMPLE.fullmatch(v) or POSITIONAL_NUMBER.fullmatch(v) for v in rows[0]):
            words, prefix = folded[0], tuple(head.split())
            if (len(words) > len(prefix) and words[:len(prefix)] == prefix
                    and not any(words[:i] in self.heads for i in range(len(prefix)+1, len(words)+1))):
                return "positional", rows
        return None, ()


def chapter_blocks(root, title):
    todo = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))["topics"][:]
    while todo:
        page = todo.pop()
        if page["title"] == title:
            html = ExampleBlocks(all_pre=True)
            html.feed((root / page["href"].replace("\\", "/")).read_text(encoding="utf-8"))
            html.close()
            return ["".join(block).replace("\xa0", " ") for block in html.blocks]
        todo.extend(page.get("children", ()))
    raise AssertionError("Missing reference chapter: " + title)


def reference_pages(root, *, titles=None, all_pre=False):
    toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
    for page in dictionary_leaves(toc):
        title = " ".join(page["title"].upper().split())
        if titles is not None and title not in titles:
            continue
        html = ExampleBlocks(all_pre=all_pre)
        html.feed((root / page["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        yield title, ["".join(block).replace("\xa0", " ") for block in html.blocks]


def evidence_counts(pages, inventory, *, by_topic=None):
    totals = dict(topics=0, topics_with_examples=0, example_blocks=0, selected_topics=0, selected_blocks=0)
    groups = {kind: {"topics": 0, "blocks": 0} for kind in ("curated", "closed", "positional")}
    by_kind = {}
    without_examples = {"with_usage": 0, "without_usage": 0, "unindexed": 0}
    usage_by_kind = {"statement": "with_usage", "operation": "with_usage", "reference": "without_usage"}
    for title, blocks in pages:
        totals["topics"] += 1
        totals["topics_with_examples"] += bool(blocks)
        totals["example_blocks"] += len(blocks)
        selected = {}
        for index, src in enumerate(blocks, 1):
            kind, _ = inventory.select(title, src)
            keep = []
            if index in DECKS.get(title, ()):
                keep.append("curated")
            if kind:
                keep.append(kind)
            for k in keep:
                groups[k]["blocks"] += 1
                selected.setdefault(k, []).append(index)
            totals["selected_blocks"] += bool(keep)
        for k in selected:
            groups[k]["topics"] += 1
        totals["selected_topics"] += bool(selected)
        topic_kind = inventory.kinds.get(title, "unindexed")
        stats = by_kind.setdefault(topic_kind, {"with_examples": 0, "selected": 0})
        stats["with_examples"] += bool(blocks)
        stats["selected"] += bool(selected)
        if not blocks:
            without_examples[usage_by_kind.get(topic_kind, "unindexed")] += 1
        if by_topic is not None:
            by_topic[title] = {"available_blocks": len(blocks), "selected_indices": selected}
    return {**totals, "groups": groups, "by_kind": by_kind, "without_examples": without_examples}
