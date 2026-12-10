"""Exact reference-dictionary heads and the subset with closed option grammars."""

import json
from dataclasses import dataclass
from importlib.resources import files

from .modifiers import QuotedScalar
from .result_limit_schema import COMMANDS as COUNT_COMMANDS
from .tokens import TokenType as TT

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
                       ("DRC", "TOLERANCE", "COINCIDENT", "EDGE"): "distance",
                       ("DRC", "TOLERANCE", "WITH", "EDGE"): "distance"}
FILENAME_DIRECTIVES = frozenset({
    "DRC AUTOMAP RESULTS DATABASE", "LAYER DIRECTORY", "LAYOUT TEXT FILE", "LVS REPORT",
    "PERC CONSTRAINTS PATH", "PERC LDL PROBE PATH", "PERC LDL WAIVER PATH", "PERC PATTERN PATH",
    "PERC REPORT", "PERC SUMMARY REPORT", "PERC UPF PATH",
})


def property_name_count(args):
    return 3 if len(args) >= 2 and type(args[1]) is str and args[1] in PROPERTY_MATCH else 2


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
    if name in COUNT_COMMANDS or name in CHECK_SELECTIONS or tuple(name.split()) in GEOMETRY_TOLERANCES or name in NAMED_DIRECTIVES or name in {"LABEL ORDER", "LAYOUT SYSTEM", "PRECISION", "LAYOUT PRECISION", "DRC RESULTS DATABASE PRECISION",
                "LAYOUT CELL LIST", "LAYOUT PRESERVE CELL LIST", "PEX PRESERVE CELL LIST",
                "LAYOUT WINDOW CELL", "LAYOUT WINDEL CELL", "LAYOUT WINDOW LAYER", "LAYOUT WINDEL LAYER",
                "LAYOUT PATH", "LAYOUT PRIMARY", "SOURCE PRIMARY", "SOURCE PATH", "LAYOUT MAGNIFY", "LAYOUT PATH LAYER", "LAYOUT MULTIGON LAYER",
                "LAYOUT PATH WIDTH MULTIPLE", "LAYOUT PATH EXTENSION MULTIPLE",
                "LAYOUT PLACEMENT MULTIPLE", "LAYOUT PATH2", "LAYOUT PRIMARY2", "LAYOUT SYSTEM2", "LAYOUT BUMP2",
                "LAYOUT INPUT EXCEPTION SEVERITY", "LAYOUT INPUT EXCEPTION RDB", "DRC MAGNIFY RESULTS", "DRC CHECK MAP",
                "DRC RESULTS DATABASE", "DRC RESULTS DATABASE LIBNAME", "ERC RESULTS DATABASE",
                "DRC CELL NAME", "ERC CELL NAME", "DRC SUMMARY REPORT", "ERC SUMMARY REPORT",
                "LVS GLOBAL LAYOUT NAME", "LVS RECON ERC SELECT DEVICE", "LVS REPORT WARNINGS",
                "LVS REPORT PINSWAPPED", "MASK SVDB DIRECTORY",
                "VIRTUAL CONNECT NAME", "VIRTUAL CONNECT BOX NAME", "VIRTUAL CONNECT REPORT", "LVS CELL LIST",
                "LVS WRITE INJECTED LAYOUT NETLIST", "LVS WRITE LAYOUT NETLIST",
                "PERC LDL LAYOUT REDUCE CELL LIST", "PERC LDL LAYOUT REDUCE TOP LAYERS"}:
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
    commands = {}
    trie = {}
    for head, records in groups.items():
        kind = records[0][0]
        forms = None
        if all(k == kind and f is not None for k, f, _ in records):
            forms = tuple(sorted({tuple(s.split()) for _, fs, _ in records for s in fs}))
        command = Command(head, kind, forms, min(m for _, _, m in records), _route(head, kind, forms))
        commands[head] = command
        branch = trie
        for word in head.split():
            branch = branch.setdefault(word, {})
        branch[None] = command
    return commands, trie


COMMANDS, _TRIE = _index()
FIRST_WORDS = frozenset(_TRIE)
OP_STARTS = frozenset(c.name.split()[0] for c in COMMANDS.values() if c.route == "operation")
STMT_STARTS = frozenset(c.name.split()[0] for c in COMMANDS.values() if c.route in {"closed", "statement", "filename"})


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
            path_layer = command.name in {"LAYOUT PATH LAYER", "LAYOUT PATH WIDTH MULTIPLE", "LAYOUT PATH EXTENSION MULTIPLE",
                                          "DRC RESULTS DATABASE LIBNAME", "DRC RESULTS DATABASE PRECISION"}
            if command.name in DRAWN_CHECKS or path_layer:
                j = index
                while j < len(tokens) and tokens[j].type == TT.NEWLINE:
                    j += 1
                attached = {":", "::", "/", "\\", "-", "*"} if path_layer else {":", "::"}
                if (j < len(tokens) and tokens[j].raw in {"=", "{"} or index < len(tokens)
                        and tokens[index].raw in attached and t.end_offset == tokens[index].offset):
                    break  # A filename or a separate definition, not the longer command.
            found = (command, index)
        if index < len(tokens) and tokens[index].type == TT.NEWLINE:
            while index < len(tokens) and tokens[index].type == TT.NEWLINE:
                index += 1
            if (index + 1 < len(tokens) and tokens[index + 1].type == TT.SYMBOL
                    and tokens[index + 1].value in {"=", "{"}):
                break
        if found and found[0].route == "filename" and index < len(tokens) and tokens[index].type == TT.IDENT:
            # A longer command head must not claim a filename prefix or the next definition.
            j = index + 1
            while j < len(tokens) and tokens[j].type == TT.NEWLINE:
                j += 1
            if j < len(tokens) and tokens[j].raw in {"=", "{", ":", "::"}:
                break
            if (branch.get(None) is found[0] and j == index + 1 and j < len(tokens) and tokens[j].raw in {"/", "\\", "-", "*"}
                    and tokens[index].end_offset == tokens[j].offset):
                break
    return found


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
