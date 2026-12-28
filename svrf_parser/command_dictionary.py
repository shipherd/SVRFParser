"""Exact reference-dictionary heads and the subset with closed option grammars."""

import json
import re
from dataclasses import dataclass
from importlib.resources import files

from .modifiers import QuotedScalar
from .name_syntax import NAME_PART_TYPES, scan_name_end
from .result_limit_schema import COMMANDS as COUNT_COMMANDS
from .tokens import TokenType as TT

# Closed choices and paths with a once-per-rule-file constraint. The key is
# the primary command, regardless of which option the declaration selects.
SINGLE_SETTINGS = frozenset({
    "DRC EXCLUDE FALSE", "DRC EXCLUDE FALSE NOTCH", "DRC KEEP EMPTY", "DRC MAP TEXT", "DRC PRINT DEFINES",
    "DRC WITH TEXT CASE SENSITIVE", "ERC KEEP EMPTY", "LAYOUT CLONE TRANSFORMED PLACEMENTS", "LAYOUT DEPTH",
    "LAYOUT ERROR ON INPUT", "LAYOUT USE DATABASE PRECISION", "LAYOUT WINDOW CLIP",
    "LVS ABORT ON DEVICE CELL CONFLICT", "LVS ABORT ON ERC ERROR", "LVS ALL CAPACITOR PINS SWAPPABLE",
    "LVS CLONE BY LVS BOX CELLS", "LVS DISCARD PINS BY DEVICE", "LVS DOWNCASE DEVICE", "LVS EXACT SUBTYPES",
    "LVS EXPAND ON ERROR", "LVS EXPAND SEED PROMOTIONS", "LVS EXPAND UNBALANCED CELLS",
    "LVS FILTER UNUSED BIPOLAR", "LVS FILTER UNUSED CAPACITORS", "LVS FILTER UNUSED DIODES",
    "LVS FILTER UNUSED MOS", "LVS FILTER UNUSED RESISTORS", "LVS GLOBALS ARE PORTS", "LVS IGNORE PORTS",
    "LVS NETLIST ALL TEXTED PINS", "LVS NETLIST BOX CONTENTS", "LVS NETLIST COMMENT CODED SUBSTRATE",
    "LVS NETLIST CONNECT PORT NAMES", "LVS NETLIST FILTER DEVICES", "LVS NETLIST INTERNALLY FLOATING PINS",
    "LVS NETLIST UNNAMED BOX PINS", "LVS NL PIN LOCATIONS", "LVS OUT OF RANGE EXCLUDE ZERO",
    "LVS PRECISE INTERACTION", "LVS PRESERVE BOX CELLS", "LVS REDUCE SEMI SERIES MOS", "LVS REPORT UNITS",
    "LVS SHOW SEED PROMOTIONS", "LVS SPICE ALLOW DUPLICATE SUBCIRCUIT NAMES",
    "LVS SPICE ALLOW FLOATING PINS", "LVS SPICE ALLOW UNQUOTED STRINGS", "LVS SPICE CONDITIONAL LDD",
    "LVS SPICE CULL PRIMITIVE SUBCIRCUITS", "LVS SPICE ERROR ON UNDEFINED PARAMETER",
    "LVS SPICE IMPLIED MOS AREA", "LVS SPICE OVERRIDE GLOBALS", "LVS SPICE PREFER PINS",
    "LVS SPICE REPLICATE DEVICES", "LVS SPICE SLASH IS SPACE", "LVS STRICT SUBTYPES",
    "PERC LDL PRESERVE TRIVIAL PINS", "PERC LDL WAIVER PATH", "PEX INDUCTANCE DRIVER SUMMARY",
    "PEX NETLIST AUTO_LPE", "PEX NETLIST EXPORT PORTS", "TEXT PRINT",
})

PRECISION_HEADS = frozenset({
    ("PRECISION",), ("LAYOUT", "PRECISION"), ("DRC", "RESULTS", "DATABASE", "PRECISION"),
})

OPENACCESS_FORMATS = frozenset({"OA", "OPENACCESS"})
DRC_LAYOUT_FORMATS = OPENACCESS_FORMATS | {"GDS", "GDS2", "GDSII", "OASIS", "AUTO", "LEFDEF", "ASCII"}
NON_DRC_LAYOUT_FORMATS = frozenset({"SPICE", "CNET", "MFG"})
LAYOUT_FORMATS = DRC_LAYOUT_FORMATS | NON_DRC_LAYOUT_FORMATS
SECOND_LAYOUT_FORMATS = LAYOUT_FORMATS - {"ASCII", "SPICE", "CNET"}
OA_VERSIONS = {"22.43", "22.50", "22.60"}


def layout_system_contract(values, *, secondary=False):
    """Invalid field index and diagnostic suffix, or None for a documented selection."""
    if not values:
        return 0, "missing_argument"
    fmt = values[0]
    if type(fmt) is not str or fmt not in (SECOND_LAYOUT_FORMATS if secondary else LAYOUT_FORMATS):
        return 0, "invalid_value"
    if len(values) > 1 and fmt in OPENACCESS_FORMATS:
        if not isinstance(values[1], QuotedScalar) or values[1] not in OA_VERSIONS:
            return 1, "invalid_value"
        limit = 2
    else:
        limit = 1
    return (limit, "argument_shape") if len(values) > limit else None


NAMED_DIRECTIVES = {"PUSH CELL": "cells", "EXPAND CELL": "cells", "FLATTEN CELL": "cells",
                    "FLATTEN INSIDE CELL": "cells", "EXPAND CELL TEXT": "cell_text", "SVRF PROPERTY": "property"}
PROPERTY_MATCH = frozenset({"EXACT", "SUB", "SUPER"})
DRAWN_CHECKS = frozenset({"DRAWN ACUTE", "DRAWN ANGLED", "DRAWN OFFGRID", "DRAWN SKEW"})
CHECK_SELECTIONS = frozenset(
    {f"{family} {action} CHECK" for family in ("DRC", "DFM", "ERC") for action in ("SELECT", "UNSELECT")}
    | {"DRC SELECT CHECK BY LAYER", "DRC UNSELECT CHECK BY LAYER", "DRC UNSELECT CHECK IF EMPTY"})
GEOMETRY_TOLERANCES = {("DRC", "TOLERANCE", "LENGTH"): "angle",
                       ("DRC", "TOLERANCE", "FACTOR"): "factor",
                       ("DRC", "TOLERANCE", "FACTOR", "NOT"): "factor",
                       ("DRC", "TOLERANCE", "FACTOR", "NAR"): "ratio",
                       ("DRC", "TOLERANCE", "COINCIDENT", "EDGE"): "distance",
                       ("DRC", "TOLERANCE", "WITH", "EDGE"): "distance"}
FILENAME_DIRECTIVES = frozenset({
    "DRC AUTOMAP RESULTS DATABASE", "LAYER DIRECTORY", "LAYOUT TEXT FILE", "LVS REPORT",
    "PERC CONSTRAINTS PATH", "PERC LDL PROBE PATH", "PERC LDL WAIVER PATH", "PERC PATTERN PATH",
    "PERC REPORT", "PERC SUMMARY REPORT", "PERC UPF PATH",
})


def property_name_count(args):
    return 3 if len(args) >= 2 and type(args[1]) is str and args[1] in PROPERTY_MATCH else 2


# The usage extractor skips operands enclosed in typographic quotation marks.
QUOTED_DIRECTIVES = frozenset({
    "SVRF DBDIFF OPTIONS", "SVRF FDI OPTIONS", "SVRF VERSION", "SVRF MESSAGE", "SVRF ERROR",
    "PEX REPORT FS3", "LVS WRITE SOURCE NETLIST", "LVS WRITE INJECTED SOURCE NETLIST",
    "LVS WRITE LAYOUT NETLIST", "LVS WRITE INJECTED LAYOUT NETLIST",
})


def valid_quoted_operand(command, value):
    if not isinstance(value, QuotedScalar):
        return False
    if command == "SVRF VERSION":
        return re.fullmatch(r"v[0-9]{4}\.[0-9]_[0-9]+\.[0-9]+", value) is not None
    return command in {"SVRF MESSAGE", "SVRF ERROR"} or bool(value.strip(" \t\r\n\v\f"))


# Kept independent of the parser modules, which also use match_tokens.
# The registry test checks that every entry has one matching family.
_LVS_GUARDED = frozenset({
    "LVS APPLY UNUSED FILTER", "LVS CONFIGURE UNUSED FILTER", "LVS EXCLUDE HCELL",
    "LVS FLATTEN INSIDE CELL", "LVS HCELL REPORT", "LVS POWER NAME", "LVS GROUND NAME",
    "LVS SOFTCHK", "LVS SOFTCHK MAXIMUM RESULTS", "LVS SPICE MULTIPLIER NAME",
})
_INPUT_GUARDED = frozenset({
    "LAYER RESOLUTION", "FLAG NONSIMPLE", "FLAG ACUTE", "FLAG SKEW", "FLAG OFFGRID", "FLAG ANGLED",
    "EXCLUDE ACUTE", "EXCLUDE ANGLED", "EXCLUDE SKEW", "EXCLUDE OFFGRID", "EXCLUDE CELL",
    "UNIT LENGTH", "UNIT CAPACITANCE", "UNIT INDUCTANCE", "UNIT RESISTANCE",
    "DRC MAGNIFY NAR", "DRC MAGNIFY DENSITY", "DRC NAR RDB", "ERC TVF",
})
_EXTRACTION_GUARDED = frozenset({
    "DRC PRIORITIZE CHECK", "DRC TERMINATE EXECUTIVE CHECK", "ERC PATH ALSO", "ERC PATHCHK",
    "LAYOUT MERGE ON INPUT", "LAYOUT TOP LAYER", "DRC HYPER CONNECT", "PERC NETLIST",
    "PEX CAPACITANCE PARAMETERS", "PEX GATE FRINGE SINGLE", "PEX REDUCE PARALLEL MOS",
    "PEX REPORT COUPLING CAPACITANCE",
    "PEX REPORT SHORTS", "PEX REPORT OPENS", "PEX REPORT NETSUMMARY", "PEX REPORT POINT2POINT",
    "PEX NETLIST CAPACITANCE UNIT", "PEX NETLIST LINEWRAP", "PEX NETLIST NODE PREFIX",
    "PEX NETLIST CONNECTION SECTION", "PEX NETLIST UPPERCASE", "PEX NETLIST GLOBAL NETS",
    "PEX NETLIST GROUNDLAYER", "PEX NETLIST MOSFET PROPERTY", "PEX NETLIST VIA DEVICE",
})
TYPED_DIRECTIVES = _LVS_GUARDED | _INPUT_GUARDED | _EXTRACTION_GUARDED | frozenset({
    "RESOLUTION",
    "POLYGON", "LAYOUT POLYGON", "TEXT", "LAYOUT TEXT", "TEXT PRINT MAXIMUM",
    "PEX FIN", "PEX ELAYER", "PEX GROUND", "PEX POWER", "PEX GROUND LAYER",
    "PEX BIAS PREFERRED DIRECTION", "PEX DEF PORT MAP", "PEX NETLIST EMIR_RES",
    "PEX RESISTANCE BAR VIA", "PEX RESISTANCE OPEN LAYER",
    "CAPACITANCE ORDER", "CAPACITANCE INTRINSIC", "CAPACITANCE CROSSOVER",
    "DRC MAXIMUM CELL NAME LENGTH", "DRC MAXIMUM UNATTACHED LABEL WARNINGS", "DRC MAXIMUM RESULTS DENSITY",
    "LAYOUT BASE CELL", "LAYOUT BASE LAYER", "LAYOUT CLONE BY LAYER", "LAYOUT CLONE BY POLYGON",
    "LAYOUT PROPERTY TEXT", "LAYOUT PROPERTY TEXT OASIS", "DRC PRINT AREA", "DRC PRINT EXTENT",
    "DRC PRINT PERIMETER", "LVS COMPARE CASE", "LVS SPICE OPTION", "LVS PROPERTY RESOLUTION MAXIMUM",
    "LVS SIGNATURE MAXIMUM", "LVS SPLIT GATE RATIO", "PERC LDL DISTRIBUTE PROBE", "PERC LDL PEX PAD LAYER",
    "PERC LDL PROBE PAD LAYERS", "PEX EXTRACT FLOATING NETS", "PEX EXTRACT FLOATING NETS REDUCED DEPTH",
    "PEX IGNORE INDUCTANCE", "PEX REDUCE TICER", "PEX UNMAP", "PEX VIA CAPACITANCE",
    "DFM ASSERT", "DRC CHECK TEXT", "ERC CHECK TEXT", "DRC DENSITY",
    "DRC RECON ADD CHECK", "DRC RECON ADD CHECK BY LAYER", "DRC RECON REMOVE CHECK", "DRC RECON REMOVE CHECK BY LAYER",
    "PERC PROPERTY", "PEX EXCEPTION SEVERITY", "PEX EXTRACT RGATE", "PEX EXTRACT TEMPERATURE",
    "PEX IGNORE CAPACITANCE", "PEX IGNORE CAPACITANCE VIANAME", "PEX IGNORE RESISTANCE", "PEX IGNORE RESISTANCE DEVICE",
    "PEX NETLIST FILTER", "PEX PIN ORDER", "PEX REDUCE ANALOG", "PEX REDUCE DIGITAL",
    "PEX REDUCE MINCAP", "PEX REDUCE RONLY", "PEX REDUCE VIA CAPACITANCE", "PEX REDUCE VIA RESISTANCE",
    "DFM LEFDEF WARNING LIMIT", "DFM YS AUTOSTART", "DRC SELECT RDB", "DRC UNSELECT RDB",
    "PARASITIC VARIATION", "PEX EXTRACT CGATE", "PEX FIELDSOLVER CELL_ARRAY", "PEX FIELDSOLVER MODE",
    "PEX MAP", "PEX NETLIST CHARACTER MAP", "PEX NETLIST ESCAPE CHARACTERS", "PEX REDUCE CC",
    "PEX SENSITIVITY", "PEX XCELL", "PEX XCELL PRECEDENCE",
    "DFM SPEC CONTOUR", "DFM SPEC EXTEND", "DFM SPEC FILL OPTIMIZER", "DFM SPEC FILL SPACEGROUP",
    "HCELL",
    "LAYOUT CONVERT CIRCLE", "LAYOUT CONVERT MULTIGON SAMPLE", "LAYOUT DUMMY LAYER", "LAYOUT FILL LAYER",
    "LAYOUT GRATING LAYER", "LAYOUT NET LIST", "LAYOUT WINDOW", "LAYOUT WINDEL",
    "LAYOUT PHOTONICS LAYER", "LAYOUT PLACE CELL", "LAYOUT PRESERVE", "LAYOUT PROPERTY AUDIT",
    "LVS CPOINT", "LVS NETLIST PROPERTY", "LVS RELAX INITIAL CPOINTS", "LVS SUMMARY REPORT",
    "LVS RECOGNIZE GATES", "LVS RECOGNIZE GATES TOLERANCE", "LVS ISOLATE SHORTS",
    "LVS SHORT EQUIVALENT NODES", "PEX EXTRACT EXCLUDE", "PEX EXTRACT INCLUDE",
    "LVS AUTO EXPAND", "LVS BLACK BOX PORT", "LVS BOX", "LVS BOX PEEK LAYER", "LVS DB CONNECTIVITY LAYER", "LVS DB LAYER",
    "LVS ERC SELECT DEVICE", "LVS IGNORE DEVICE PIN", "LVS LAYOUT DISABLE HIGH SHORTS CELL LIST", "LVS MAXIMUM SHORT RESULTS",
    "LVS MOS SWAPPABLE PROPERTIES", "LVS NON USER NAME", "LVS PREFER NETS", "LVS PRESERVE BOX PORTS",
    "LVS PROPERTY INITIALIZE", "LVS PROPERTY MAP", "LVS RECON ERC SELECT DEVICE", "LVS RECON SELECT CONNECTS",
    "LVS REPORT OPTION", "LVS SELECT DEVICE BY SEED LAYER", "LVS SI SELECT CONNECTS",
    "LVS SHOW SEED PROMOTIONS MAXIMUM", "LVS SPICE EXCLUDE CELL", "LVS SPICE EXCLUDE CELLS",
    "LVS SPICE IGNORE PARAMETER", "LVS SPICE INSERT",
    "LVS SPICE RENAME PARAMETER", "LVS UNSELECT DEVICE BY SEED LAYER",
    "PERC GROUP", "PERC LDL CD", "PERC LDL CD CONSTRAINT", "PERC REPORT OPTION", "PERC WAIVER COMMENT", "PERC WAIVER PATH",
    "PEX 3DIC COUPLING", "PEX 3DREFERENCE", "PEX BA MAPFILE", "PEX CMP MODE", "PEX CORNER", "PEX CORNER CUSTOM",
    "PEX XACT CORNER", "PEX XACT NOXREF", "PEX MARKER", "PEX IDEAL", "PEX REPLACE",
    "PEX PROBE FILE", "PEX GENERATE DRIVER FILE TAG",
    "PERC LDL LAYOUT REDUCE CELL LIST", "PERC LDL LAYOUT REDUCE TOP LAYERS", "PERC VOLTAGE PROPAGATE DISTANCE LIMIT",
    "PEX DEF MAP", "PEX DENSITY", "PEX DENSITY OUTSIDE", "PEX EXTRACT BULK", "PEX FILL MODEL",
    "PEX FIELDSOLVER BOUNDARY", "PEX FIELDSOLVER ENDCAP SPACING", "PEX FIELDSOLVER ENVIRONMENT",
    "PEX FRACTURE", "PEX FRACTURE_2D", "PEX IGNORE RESISTANCE MARKER", "PEX INDUCTANCE",
    "PEX INDUCTANCE DIFFERENTIAL PAIR", "PEX INDUCTANCE DRIVER FILE", "PEX INDUCTANCE EXTRACT LAYERS",
    "PEX INDUCTANCE FILTER", "PEX INDUCTANCE MAX RETURNS", "PEX INDUCTANCE MINLENGTH", "PEX INDUCTANCE MODE",
    "PEX INDUCTANCE RANGE",
    "PEX INDUCTANCE SWITCH TIME", "PEX INDUCTANCE VICTIM", "PEX INDUCTANCE VICTIM PATH",
    "PEX MAGNIFY", "PEX MAP REQUIRED", "PEX NETLIST", "PEX NETLIST 3DIC",
    "PEX NETLIST COMMENT", "PEX NETLIST POSITION FILE", "PEX NETLIST POSTPROCESS",
    "PEX NETLIST FILTER UNUSED OPTION", "PEX NETLIST FILTER UNUSED OPTIONS", "PEX NETLIST UNSHORT DEVICE PINS",
    "PEX NETLIST REPLICATED_DEVICE DELIMITER", "PEX NETLIST SELECT FILE", "PEX NETLIST SIMPLE",
    "PEX NETLIST SMASHED_DEVICE DELIMITER", "PEX NETLIST SMASHED_NET DELIMITER", "PEX REDUCE MINMUTUAL",
    "PEX REDUCE MINRES", "PEX REPLACE VIANAME", "PEX RESISTANCE PARAMETERS", "PEX SCALE COUPLING", "PEX SCALE RESISTANCE",
    "PEX REPORT", "PEX SLOTS HANDLING", "PEX XACT LEFDEF",
})


@dataclass(frozen=True, slots=True)
class Command:
    name: str
    kind: str
    forms: tuple | None
    min_args: int
    route: str | None


def _route(name, kind, forms):
    first = name.split()[0]
    if kind == "operation":
        if (first == "DFM" and name.count(" ") >= 2 and not name.startswith(("DFM DV ", "DFM MAT "))
                or name in DRAWN_CHECKS or name in {"DENSITY CONVOLVE", "DFM RDB",
                            "DRC EXECUTE LUP_GROW", "EXPAND TEXT", "EXTENT CELL",
                            "EXTENT DRAWN", "STAMP", "NET AREA RATIO ACCUMULATE", "NET AREA RATIO COUPLED",
                            "NET AREA RATIO PRINT", "NOT ENCLOSE RECTANGLE", "NOT INTERACT", "OFFGRID DIRECTIONAL", "TDDRC"}):
            return "operation"
        return None
    if forms is not None and name not in {"SNAP OFFGRID", "DISCONNECT"}:
        return "closed"
    if name in FILENAME_DIRECTIVES:
        return "filename"
    if name in QUOTED_DIRECTIVES:
        return "quoted"
    if name in TYPED_DIRECTIVES or name in {
        "LVS REDUCE", "LVS ANNOTATE DEVICES", "LVS LARGE DEVICE LAYER", "LVS PUSH DEVICES",
        "LVS DEVICE TYPE", "LVS MAP DEVICE", "LVS FILTER", "LVS FILTER UNUSED OPTION",
    } or name.startswith("LVS REDUCE "):
        return "statement"
    if name in COUNT_COMMANDS or name in CHECK_SELECTIONS or tuple(name.split()) in GEOMETRY_TOLERANCES or name in NAMED_DIRECTIVES or tuple(name.split()) in PRECISION_HEADS or name in {"LABEL ORDER", "LAYOUT SYSTEM",
                "LAYOUT CELL LIST", "LAYOUT PRESERVE CELL LIST", "PEX PRESERVE CELL LIST",
                "LAYOUT RENAME TEXT", "LAYOUT IGNORE TEXT", "LAYOUT RENAME CELL", "LAYOUT IGNORE LAYER",
                "LAYOUT WINDOW CELL", "LAYOUT WINDEL CELL", "LAYOUT WINDOW LAYER", "LAYOUT WINDEL LAYER",
                "TEXT LAYER", "PORT LAYER TEXT", "PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON",
                "DRC MAP TEXT LAYER", "DRC MAP TEXT DEPTH", "TEXT DEPTH", "PORT DEPTH", "LVS BLACK BOX PORT DEPTH",
                "LAYOUT PATH", "LAYOUT PRIMARY", "SOURCE PRIMARY", "SOURCE PATH", "LAYOUT MAGNIFY", "LAYOUT PATH LAYER", "LAYOUT MULTIGON LAYER",
                "LAYOUT PATH WIDTH MULTIPLE", "LAYOUT PATH EXTENSION MULTIPLE",
                "LAYOUT PLACEMENT MULTIPLE", "LAYOUT PATH2", "LAYOUT PRIMARY2", "LAYOUT SYSTEM2", "LAYOUT BUMP2",
                "LAYOUT INPUT EXCEPTION SEVERITY", "LAYOUT INPUT EXCEPTION RDB", "DRC MAGNIFY RESULTS", "DRC CHECK MAP",
                "DRC RESULTS DATABASE", "DRC RESULTS DATABASE LIBNAME", "ERC RESULTS DATABASE",
                "DRC CELL NAME", "ERC CELL NAME", "DRC SUMMARY REPORT", "ERC SUMMARY REPORT",
                "LVS GLOBAL LAYOUT NAME", "LVS REPORT WARNINGS",
                "LVS REPORT PINSWAPPED", "MASK SVDB DIRECTORY",
                "VIRTUAL CONNECT NAME", "VIRTUAL CONNECT BOX NAME", "VIRTUAL CONNECT REPORT", "LVS CELL LIST"}:
        return "statement"
    if first in {"CAPACITANCE", "PARASITIC", "RESISTANCE"} or (
        first == "DFM" and not name.startswith(("DFM SPEC FILL", "DFM SPEC SPACE", "DFM SPEC OPTIMIZE", "DFM SPEC VIA",
                                                "DFM SPEC PATTERN MATCH LAYER_MAP"))
    ):
        return "statement"
    return None


TOPICS = tuple(tuple(row) for row in json.loads(
    files("svrf_parser.svrf_spec.data").joinpath("command_dictionary.json").read_text(encoding="ascii")))


def _index():
    groups = {}
    for _, kind, head, forms, minimum in TOPICS:
        if head:
            groups.setdefault(head, []).append((kind, forms, minimum))
    # Optional suffixes and spelling aliases are not distinct reference topics.
    groups["LAYOUT ALLOW DUPLICATE CELL"] = [("statement", ("YES", "NO"), 0)]
    for alias, primary in (
        ("LVS SPICE EXCLUDE CELLS", "LVS SPICE EXCLUDE CELL"),
        ("LAYOUT ALLOW DUPLICATE CELLS", "LAYOUT ALLOW DUPLICATE CELL"),
        ("LAYOUT DUMMY LAYER", "LAYOUT FILL LAYER"),
        ("LVS ERC SELECT DEVICE", "LVS RECON ERC SELECT DEVICE"),
        ("LVS SI SELECT CONNECTS", "LVS RECON SELECT CONNECTS"),
        ("PERC VOLTAGE DISTANCE TRACE ENABLE", "PERC VOLTAGE TRACE DISTANCE ENABLE"),
        ("PEX NETLIST FILTER UNUSED OPTIONS", "PEX NETLIST FILTER UNUSED OPTION"),
    ):
        groups.setdefault(alias, groups[primary])
    # The per-layer form inserts the layer between CD and CONSTRAINT.
    groups.setdefault("PERC LDL CD", groups["PERC LDL CD CONSTRAINT"])
    # Shielding forms documented under CAPACITANCE ORDER, not separate topics.
    for kind, minimum in (("INTRINSIC", 1), ("CROSSOVER", 2)):
        groups.setdefault("CAPACITANCE " + kind, [("statement", None, minimum)])
    # Retain the legacy no-output switches instead of treating them as report paths.
    for mode in ("DISTRIBUTED", "LUMPED"):
        groups.setdefault(f"PEX REPORT {mode} NONE", [("statement", None, 0)])
    commands = {}
    trie = {}
    for head, records in groups.items():
        kind = records[0][0]
        forms = None
        if all(k == kind and f is not None for k, f, _ in records):
            forms = tuple(sorted({tuple(s.split()) for _, fs, _ in records for s in fs}))
        route = _route(head, kind, forms)
        minimum = 1 if route == "quoted" else min(m for _, _, m in records)
        command = Command(head, kind, forms, minimum, route)
        commands[head] = command
        branch = trie
        for word in head.split():
            branch = branch.setdefault(word, {})
        branch[None] = command
    # These abbreviations are local to UNIT, not lexer-wide word aliases.
    for short, full in (("CAP", "CAPACITANCE"), ("RES", "RESISTANCE")):
        trie["UNIT"][short] = trie["UNIT"][full]
    return commands, trie


COMMANDS, _TRIE = _index()
_SPICE_HEADS = frozenset(name for name in COMMANDS if name.startswith("LVS SPICE "))
_PREFIX_ROOTS = ("DRC", "ERC", "LAYOUT", "SOURCE", "PERC", "UNIT")


def _recovery_index():
    """Keep broken heads out of normal command and statement lookahead."""
    commands, trie = {}, {}

    def add(words, missing, route="incomplete"):
        branch = trie
        for word in words:
            branch = branch.setdefault(word, {})
        commands[words] = branch[None] = Command(" ".join(words), "statement", None, missing, route)

    def prefixes(words, branch):
        # A complete shorter command owns its operands and any optional suffix.
        if None in branch:
            return
        add(words, 1, "prefix")
        for word, child in branch.items():
            prefixes((*words, word), child)

    for root in _PREFIX_ROOTS:
        prefixes((root,), _TRIE[root])
    prefixes(("LVS", "NETLIST"), _TRIE["LVS"]["NETLIST"])

    for name in sorted(_SPICE_HEADS):
        words = tuple(name.split())
        for n in range(2, len(words)):
            if " ".join(words[:n]) in COMMANDS:
                break
            add(words[:n], 1)
        # A complete SPICE subcommand without SPICE is not an LVS alias.
        short = words[:1] + words[2:]
        if not any(" ".join(short[:n]) in COMMANDS for n in range(2, len(short)+1)):
            add(short, 0)
    return commands, trie


RECOVERY_COMMANDS, _RECOVERY_TRIE = _recovery_index()
# These readers already diagnose a definition in the final keyword position.
_READER_SUFFIXES = frozenset({
    "DRC MAXIMUM CELL NAME LENGTH", "DRC MAXIMUM UNATTACHED LABEL WARNINGS",
    "PERC LDL DISTRIBUTE PROBE", "PERC LDL PEX PAD LAYER", "PERC LDL PROBE PAD LAYERS",
    "PERC LDL LAYOUT REDUCE CELL LIST", "PERC LDL LAYOUT REDUCE TOP LAYERS",
    "PERC LDL LAYOUT REDUCE BELOW PROBE LAYERS",
})
_REQUIRED_SUFFIXES = frozenset(name for name in COMMANDS
                               if name.split()[0] in _PREFIX_ROOTS or name.startswith("LVS NETLIST ")) - _READER_SUFFIXES
FIRST_WORDS = frozenset(_TRIE)
OP_STARTS = frozenset(c.name.split()[0] for c in COMMANDS.values() if c.route == "operation")
STATEMENT_ROUTES = frozenset({"closed", "statement", "filename", "quoted"})
# These policies also generate the native command trie guards.
NAME_PREFIXES = frozenset({"DFM SPEC FILL", "LVS SOFTCHK", "LVS RECOGNIZE GATES", "PERC LDL CD", "PEX DENSITY", "PEX CORNER", "PEX REPLACE",
                           "LVS COMPARE CASE", "PEX IDEAL", "PEX GROUND", "TEXT", "LAYOUT TEXT",
                           "PEX IGNORE CAPACITANCE", "PEX IGNORE RESISTANCE", "PEX NETLIST FILTER",
                           "PEX INDUCTANCE", "PEX INDUCTANCE VICTIM", "PEX MAP", "PEX XCELL"})
PATH_SUFFIXES = frozenset({
    "DRC PRIORITIZE CHECK", "DRC TERMINATE EXECUTIVE CHECK",
    "DRC NAR RDB",
    "PEX NETLIST EMIR_RES",
    "DRC PRINT AREA", "DRC PRINT EXTENT", "DRC PRINT PERIMETER",
    "PEX EXTRACT EXCLUDE", "PEX EXTRACT INCLUDE",
    "DRC CHECK TEXT", "ERC CHECK TEXT", "PEX NETLIST FILTER", "DRC DENSITY",
    "DRC RECON ADD CHECK", "DRC RECON ADD CHECK BY LAYER", "DRC RECON REMOVE CHECK", "DRC RECON REMOVE CHECK BY LAYER",
    "LAYOUT PATH LAYER", "LAYOUT PATH WIDTH MULTIPLE", "LAYOUT PATH EXTENSION MULTIPLE",
    "DRC RESULTS DATABASE LIBNAME", "DRC RESULTS DATABASE PRECISION", "DRC SELECT RDB", "DRC UNSELECT RDB",
})
GUARDED_SUFFIXES = (DRAWN_CHECKS | PATH_SUFFIXES | _SPICE_HEADS | _REQUIRED_SUFFIXES
                    | _LVS_GUARDED | _INPUT_GUARDED | _EXTRACTION_GUARDED) | frozenset({
    "FLAG NONSIMPLE PATH",
    "LAYOUT POLYGON", "LAYOUT TEXT", "LAYOUT TEXT FILE", "TEXT LAYER", "TEXT DEPTH", "TEXT PRINT MAXIMUM",
    "PEX FIN", "PEX ELAYER", "PEX GROUND", "PEX POWER", "PEX GROUND LAYER",
    "PEX BIAS PREFERRED DIRECTION", "PEX DEF PORT MAP",
    "PEX RESISTANCE BAR VIA", "PEX RESISTANCE OPEN LAYER",
    "PEX CORNER CUSTOM", "PEX XACT CORNER", "PEX REPLACE VIANAME", "PEX XACT NOXREF",
    "PEX MARKER", "PEX IDEAL", "PEX REPLACE", "PEX PROBE FILE", "PEX GENERATE DRIVER FILE TAG",
    "CAPACITANCE ORDER", "CAPACITANCE INTRINSIC", "CAPACITANCE CROSSOVER",
    "DRC MAXIMUM RESULTS DENSITY", "LAYOUT BASE CELL", "LAYOUT BASE LAYER", "LAYOUT CLONE BY LAYER",
    "LAYOUT CLONE BY POLYGON", "LAYOUT PROPERTY TEXT", "LAYOUT PROPERTY TEXT OASIS", "LVS COMPARE CASE",
    "LVS PROPERTY RESOLUTION MAXIMUM", "LVS SIGNATURE MAXIMUM", "LVS SPLIT GATE RATIO",
    "PEX EXTRACT FLOATING NETS", "PEX EXTRACT FLOATING NETS REDUCED DEPTH", "PEX IGNORE INDUCTANCE",
    "PEX REDUCE TICER", "PEX UNMAP", "PEX VIA CAPACITANCE",
    "DRC TOLERANCE FACTOR", "DRC TOLERANCE FACTOR NOT", "DRC TOLERANCE FACTOR NAR",
    "DFM ASSERT",
    "PERC PROPERTY", "PEX EXTRACT RGATE", "PEX EXTRACT TEMPERATURE",
    "PEX IGNORE CAPACITANCE", "PEX IGNORE CAPACITANCE VIANAME", "PEX IGNORE RESISTANCE", "PEX IGNORE RESISTANCE DEVICE",
    "PEX PIN ORDER", "PEX REDUCE ANALOG", "PEX REDUCE DIGITAL",
    "PEX REDUCE MINCAP", "PEX REDUCE RONLY", "PEX REDUCE VIA CAPACITANCE", "PEX REDUCE VIA RESISTANCE",
    "LVS BLACK BOX PORT DEPTH", "PEX NETLIST FILTER UNUSED OPTION", "PEX NETLIST FILTER UNUSED OPTIONS",
    "DFM LEFDEF WARNING LIMIT", "DFM YS AUTOSTART", "PARASITIC VARIATION", "PEX EXTRACT CGATE",
    "PEX FIELDSOLVER CELL_ARRAY", "PEX FIELDSOLVER MODE", "PEX MAP", "PEX NETLIST CHARACTER MAP",
    "PEX NETLIST ESCAPE CHARACTERS", "PEX REDUCE CC", "PEX SENSITIVITY", "PEX XCELL",
})
STMT_STARTS = frozenset(c.name.split()[0] for c in COMMANDS.values() if c.route in STATEMENT_ROUTES)


def dfm_control_suffix(tokens, index):
    """Locate a guarded control word after a fallback match of bare DFM."""
    branch = _TRIE["DFM"]
    while index < len(tokens):
        t = tokens[index]
        if t.type != TT.NEWLINE:
            if t.type != TT.IDENT:
                break
            branch = branch.get(t.value) or branch.get(t.raw.upper())
            if not branch:
                break
            if None in branch:
                return index if branch[None].name in GUARDED_SUFFIXES else None
        index += 1
    return None


def compact_field_part(token, path):
    return token.type in {TT.IDENT, TT.NUMBER} or token.type == TT.SYMBOL and (
        token.value in {".", "/", "\\", ":", "::", "$", "-", "+", "~", "?", "*"} or path and token.value == "%"
    )


def incomplete_tokens(tokens, index, definition, boundary):
    branch, found = _RECOVERY_TRIE, None
    alternative = None
    while index < len(tokens) and tokens[index].type == TT.IDENT:
        token = tokens[index]
        branch = branch.get(token.value) or branch.get(token.raw.upper())
        if not branch or definition(index):
            break
        if found and (tail := match_tokens(tokens, index)):
            if found[0].route != "prefix":
                break
            if not alternative:
                alternative = found, tail[1]
        word = index
        index += 1
        while index < len(tokens) and tokens[index].type == TT.NEWLINE:
            index += 1
        if index < len(tokens) and tokens[index].raw in {":", "::"}:
            # CELL::X can start an operation, but a qualified field is not a head.
            if found and found[0].route == "prefix" and boundary(word):
                return found
            return None
        if None in branch:
            found = (branch[None], word + 1)
    # Preserve the unknown singular spelling with a pair of names, but leave
    # a separate LAYER declaration (newline or numeric member) to its reader.
    if (found and found[0].name == "PERC LDL PROBE PAD" and found[1] == index
            and index + 2 < len(tokens) and tokens[index].value == "LAYER"
            and all(tokens[j].type == TT.IDENT and not boundary(j) for j in (index+1, index+2))):
        return None
    # NET AREA or MERGE can begin a new operation after a stranded LAYOUT.
    if alternative and not definition(index) and (alternative[1] > found[1] or not boundary(found[1])):
        return alternative[0]
    return found


def _qualified_suffix(tokens, sep):
    # A dangling colon must not borrow the first word of the next statement.
    k = sep + 1
    while k < len(tokens) and tokens[k].type == TT.NEWLINE:
        k += 1
    if k >= len(tokens) or tokens[k].type not in NAME_PART_TYPES:
        return False
    if tokens[sep].end_offset == tokens[k].offset or tokens[k].type != TT.IDENT or tokens[k].value not in FIRST_WORDS:
        return True
    end = scan_name_end(tokens, k, len(tokens))
    return end is not None and end < len(tokens) and tokens[end].raw in {"=", "{"}


def match_tokens(tokens, index):
    """Longest primary keyword, ignoring newlines but never crossing other tokens."""
    branch = _TRIE
    found = None
    while index < len(tokens) and tokens[index].type == TT.IDENT:
        t = tokens[index]
        branch = branch.get(t.value) or branch.get(t.raw.upper())
        if branch is None:
            break
        index += 1
        if None in branch:
            command = branch[None]
            if command.name in GUARDED_SUFFIXES:
                j = index
                while j < len(tokens) and tokens[j].type == TT.NEWLINE:
                    j += 1
                if j < len(tokens) and tokens[j].raw in {":", "::"}:
                    if command.name not in _REQUIRED_SUFFIXES or _qualified_suffix(tokens, j):
                        break
                if (j < len(tokens) and tokens[j].raw in {"=", "{"}
                        or command.name in PATH_SUFFIXES and index < len(tokens)
                        and tokens[index].raw in {"/", "\\", "-", "*"} and t.end_offset == tokens[index].offset):
                    break  # A filename or a separate definition, not the longer command.
            found = (command, index)
        if index < len(tokens) and tokens[index].type == TT.NEWLINE:
            while index < len(tokens) and tokens[index].type == TT.NEWLINE:
                index += 1
            if (index + 1 < len(tokens) and tokens[index + 1].type == TT.SYMBOL
                    and tokens[index + 1].value in {"=", "{"}):
                tail = branch.get(tokens[index].value, {}).get(None)
                if not tail or tail.name not in _READER_SUFFIXES:
                    break
        file_prefix = found and (found[0].route == "filename" or found[0].name == "PEX REPORT"
                                 or found[0].name == "PEX NETLIST" and branch.get(None) is found[0])
        if (found and index < len(tokens) and tokens[index].type == TT.IDENT
                and (file_prefix or found[0].name in NAME_PREFIXES)):
            # A longer head must not claim a qualified operand or the next definition.
            j = index + 1
            while j < len(tokens) and tokens[j].type == TT.NEWLINE:
                j += 1
            if j < len(tokens) and tokens[j].raw in {"=", "{", ":", "::"}:
                break
            if (file_prefix and branch.get(None) is found[0] and j == index + 1
                    and j < len(tokens) and tokens[index].end_offset == tokens[j].offset
                    and compact_field_part(tokens[j], path=True)):
                break
    return found


def match_selector_command(tokens, index):
    """Disambiguate a LAYOUT/SOURCE mode from a new input command."""
    hit = match_tokens(tokens, index)
    if hit:
        # In LAYOUT TEXT DEPTH, the longer statement starts after the mode.
        # An operation such as PATH LENGTH must not steal a filename.
        j = index + 1
        while j < hit[1] and tokens[j].type == TT.NEWLINE:
            j += 1
        tail = match_tokens(tokens, j)
        if tail and tail[1] > hit[1] and tail[0].kind == "statement":
            return None
    return hit


def match_words(words):
    branch = _TRIE
    found = None
    for i, word in enumerate(words):
        if not isinstance(word, str) or isinstance(word, QuotedScalar):
            break
        branch = branch.get(word.upper())
        if branch is None:
            break
        if None in branch:
            found = (branch[None], i + 1)
    return found
