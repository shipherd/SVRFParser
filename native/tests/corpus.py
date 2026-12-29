"""Compare every normalized statement and parse diagnostic, without reporting deck contents or paths."""
import argparse
import collections
import concurrent.futures
import hashlib
import itertools
import json
import re
import subprocess
import sys
from pathlib import Path
from connect_anchors import HEADS, ConnectComparison, source_connect, update_guard
from group_anchors import actual as actual_group, collect as collect_group
from polyfill_anchors import actual as actual_polyfill, collect as collect_polyfill
from pitch_anchors import actual as actual_pitch, collect as collect_pitch
from push_anchors import actual as actual_push, collect as collect_push
from measurement_anchors import actual as actual_measurement, collect as collect_measurement
from property_anchors import TAGS as PROPERTY_TAGS, actual as actual_property, collect as collect_property
from filename_anchors import actual as actual_filename, collect as collect_filename
from directional_size_anchors import actual as actual_growth, collect as collect_growth
from extents_anchors import ALL_TAGS as EXTENTS_TAGS, actual as actual_extents, collect as collect_extents
from width_anchors import TAGS as WIDTH_TAGS, actual as actual_width, collect as collect_width
from neighbor_anchors import TAGS as NEIGHBOR_TAGS, actual as actual_neighbor, collect as collect_neighbor
from single_layer_anchors import TAGS as SELECTION_TAGS, actual as actual_polygon, collect as collect_polygon
from trace_anchors import protected_assignments
from voltage_anchors import actual_voltage, voltage_anchor, voltage_choice
from angle_anchors import expected as expected_angle, actual as actual_angle
from shift_anchors import expected as expected_shift, actual as actual_shift
from shift_anchors import expected_rotation, actual_rotation
from marker_anchors import collect as collect_marker, actual as actual_marker
import layout_extent_anchors as layout_extent
import cell_list_anchors as cell_lists
import stamp_direction_anchors as stamp_direction
import fill_anchors as fill
from geometry_anchor_tree import actual as actual_geometry
from edge_anchors import HEADS as EDGE_HEADS, expected as expected_edges, actual as actual_edges
from size_anchors import expected as expected_size, actual as actual_size
from rectangle_anchors import expected as expected_rectangle, actual as actual_rectangle
from trace_anchors import actual as actual_trace, collect as collect_trace, literal_rows, outside_groups as ungrouped_traces
from text_filter_anchors import OPS as TEXT_OPS, collect as collect_text, actual as actual_text
from dfm_copy_anchors import collect as collect_dfm_copy, actual as actual_dfm_copy
from path_check_anchors import collect as collect_path, actual as actual_path
from offgrid_anchors import collect as collect_offgrid, actual as actual_offgrid
from directional_anchors import collect as collect_directional, actual as actual_directional

ASSIGNMENT_GEOMETRY = stamp_direction.TAGS | {fill.TAG}

# Only unquoted, standalone words introduce these ordinary RDB options.
_RDB_OPTION_HEADS = frozenset("NODAL NOPSEUDO TOP NOEMPTY OUTPUT MAXIMUM JOINED ALL TRANSITION SAME ABUT "
                              "RESULT CHECKNAME COMMENT ANNOTATE CELL HIGHPREC QUOTENAMES".split())


def differing_field(left, right):
    stack = [(left, right, "$")]
    while stack:
        a, b, field = stack.pop()
        if isinstance(a, dict) and isinstance(b, dict):
            if a.keys() != b.keys():
                return field + ".fields"
            stack.extend((a[k], b[k], field + "." + k) for k in reversed(a))
        elif isinstance(a, (tuple, list)) and isinstance(b, list):
            if len(a) != len(b):
                return field + ".length"
            stack.extend((x, y, field + "[]") for x, y in zip(a, b))
        elif a != b:
            return field
    return None


def rdb_anchor(row, T):
    if len(row) < 4 or any(t.type != T.IDENT or t.value != w for t, w in zip(row, ("DFM", "RDB"))):
        return None
    layer = row[2]
    i = 3
    if layer.type == T.SYMBOL and layer.value == "(":
        depth = 1
        while depth and i < len(row):
            if row[i].type == T.SYMBOL:
                depth += (row[i].value == "(") - (row[i].value == ")")
            i += 1
        if depth:
            return None
    elif layer.type != T.IDENT or layer.value in {"GDS", "OASIS", "ASCII", "DEF", "CMACRO", "FMACRO"}:
        return None
    if i == len(row):
        return None  # A filename might follow on the next line.
    dest = row[i]
    layer_end = row[i-1].end_offset
    if dest.type == T.SYMBOL and dest.value == "}":
        return ("DRCOp", layer.offset, layer_end, "INHERITED", None, layer_end, layer_end)
    if dest.type not in {T.IDENT, T.STRING}:
        return None
    if i+1 < len(row) and dest.end_offset == row[i+1].offset and row[i+1].raw not in {"}", ")"}:
        return None  # Compound filenames need their own token grammar.
    if dest.type == T.IDENT and dest.value in _RDB_OPTION_HEADS:
        return ("DRCOp", layer.offset, layer_end, "INHERITED", None, layer_end, layer_end)
    kind = "NULL" if dest.type == T.IDENT and dest.value == "NULL" else "FILE"
    literal = None if kind == "NULL" else dest.value if dest.type == T.STRING else dest.raw
    return ("DRCOp", layer.offset, layer_end, kind, literal, dest.offset, dest.end_offset)


def boolean_anchor(row, T, commands):
    """Two simple named inputs and exactly one AND; quoted names and nested expressions are separate cases."""
    if not 3 <= len(row) <= 5 or not all(t.type == T.IDENT for t in row):
        return None
    fields = [t.value for t in row]
    if fields.count("AND") != 1:
        return None
    names, modes = [], []
    i = 0
    while i < len(row):
        k = fields[i]
        if k == "NOT" and fields[i+1:i+2] == ["CONNECTED"]:
            modes.append("NOT CONNECTED")
            i += 2
            continue
        if k in {"CONNECTED", "LVSCAREFUL"}:
            modes.append(k)
        elif k != "AND":
            if k in commands or k == "NOT":
                return None
            t = row[i]
            names.append((t.raw.upper(), t.offset, t.end_offset))
        i += 1
    if len(names) == 2 and len(modes) <= 1:
        return ("DRCOp" if modes else "BinaryOp", "AND", *names, tuple(modes))
    return None


def copy_anchor(row, T, commands):
    if len(row) != 2:
        return None
    if row[0].type == T.IDENT and row[0].value == "COPY":
        t = row[1]
    elif row[1].type == T.IDENT and row[1].value == "COPY":
        t = row[0]
    else:
        return None
    if t.type == T.IDENT and t.value not in commands:
        kind, value = "LayerRef", t.raw.upper()
    elif t.type in (T.STRING, T.NUMBER):
        kind, value = ("StringLiteral" if t.type == T.STRING else "NumberLiteral"), t.value
    else:
        return None
    return "UnaryOp", "COPY", kind, value, t.offset, t.end_offset


def density_fields(row, T):
    """Only unambiguous simple rows; do not guess at arithmetic or multiline axes."""
    if len(row)<5 or row[0].type!=T.IDENT or row[0].value!="DENSITY":
        return {}
    heads = {"WINDOW", "STEP", "INSIDE", "BACKUP", "TRUNCATE", "IGNORE", "WRAP", "PRINT", "RDB"}
    i, n = 1, len(row)
    while i<n and row[i].type in (T.IDENT,T.STRING) and row[i].value not in heads:
        i+=1
    if i==1 or i+1>=n or row[i].raw not in {"<","<=",">",">=","==","!="}:
        return {}
    while i+1<n and row[i].raw in {"<","<=",">",">=","==","!="} and row[i+1].type in (T.IDENT,T.NUMBER):
        i+=2
    found={}
    while i<n:
        k=row[i].value
        if row[i].type!=T.IDENT or k not in heads:
            return {}
        a=i
        i+=1
        if k in {"WINDOW","STEP"}:
            args=[]
            while i<n and len(args)<2 and row[i].type in (T.IDENT,T.NUMBER) and row[i].value not in heads:
                t=row[i]; i+=1
                args.append(("LayerRef" if t.type==T.IDENT else "NumberLiteral", t.value, t.offset, t.end_offset))
            if not args:
                return {}
            if i<n or len(args)==2:
                found[row[a].offset]=("DensityDimensions",k,row[i-1].end_offset,tuple(args))
        elif k=="INSIDE":
            if i+2>=n or [t.raw.upper() for t in row[i:i+2]]!=["OF","LAYER"] or row[i+2].type not in (T.IDENT,T.STRING):
                return {}
            i+=3
        elif k in {"PRINT","RDB"}:
            only=i<n and row[i].type==T.IDENT and row[i].value=="ONLY"
            i+=int(only)
            if i>=n:
                return {}
            begin=i; i+=1
            if row[begin].type==T.STRING:
                target=row[begin].value
            else:
                while i<n and row[i].offset==row[i-1].end_offset:
                    i+=1
                target="".join(t.raw for t in row[begin:i])
                if not re.fullmatch(r"[\w./-]+",target,re.ASCII):
                    return {}
            found[row[a].offset]=("DensityReport",k,row[i-1].end_offset,only,target)
    return found


METRICS = ("source_declarations", "source_edge_pairs", "source_rdb_fields", "source_boolean_pairs", "source_copy_operands",
           "source_density_dimensions", "source_density_outputs", "source_voltage_parameters", "source_voltage_reports",
           "source_voltage_choices", "source_angles", "source_shifts", "source_rotations", "source_text_markers", "source_edge_outputs", "source_sizes", "source_rectangles",
           *(f"source_{tag}" for tag in sorted(layout_extent.TAGS | cell_lists.TAGS | ASSIGNMENT_GEOMETRY)),
           "source_traces", "source_text_filters", "source_dfm_copies", "source_path_checks", "source_offgrids", "source_directional_grids",
           "source_group_fields", "source_polyfill_coordinates", "source_pitch_operations", "source_push_operations", "source_measurement_bases",
           "source_property_headers", "source_property_merge_headers", "source_property_singleton_headers",
           "source_property_net_headers", "source_property_net_empty", "source_text_mappings", "source_filenames",
           "source_directional_sizes", "source_directional_chains", *("source_"+tag for tag in (*EXTENTS_TAGS, *WIDTH_TAGS, *NEIGHBOR_TAGS, *SELECTION_TAGS)))
ALL_SOURCE_METRICS = (*METRICS, "source_connections", "source_connection_operands")


def source_anchors(path):
    """Check local token roles and offsets independently of both AST builders."""
    from svrf_parser.lexer import Lexer
    from svrf_parser.command_dictionary import COMMANDS
    from svrf_parser.tokens import TokenType as T
    text = path.read_bytes().decode("utf-8", "replace")
    tokens = Lexer(text).tokens()
    depth = groups = line_depth = 0
    line, previous, recent = [], [], collections.deque(maxlen=5)
    result, connections, guards = {}, {}, []
    trace_rows, text_rows = {}, {}
    commands = {name.split()[0] for name in COMMANDS}
    after_trace = commands - {"NO","CELL","SCALE","UNITS","STRING","ABSOLUTE"}
    if tokens[0].type == T.TVF_SCRIPT:
        result.update(literal_rows(tokens[0].raw,T,after_trace))
    for i, token in enumerate(tokens):
        if token.type == T.ENCRYPTED and not groups:
            protected_assignments(result, token, T, commands)
        if token.type in (T.NEWLINE, T.EOF):
            if not groups:
                collect_group(result,text,line,tokens,i,T)
                collect_polyfill(result,text,line,tokens,i,T)
                collect_pitch(result,line,tokens,i,T)
                collect_growth(result,line,tokens,i,T)
                collect_extents(result,line,tokens,i,T)
                collect_width(result,line,tokens,i,T)
                collect_neighbor(result,line,tokens,i,T)
                collect_polygon(result,line,tokens,i,T)
                collect_push(result,line,tokens,i,T)
                collect_measurement(result,line,T)
            if not groups and line and any(t.raw.upper() in {"DFM", "DVPARAMS"} for t in line[:4]):
                anchor = voltage_anchor(line, previous, T)
                if anchor:
                    result[anchor[0]] = anchor[1]
            if line and line[0].type == T.PREPROCESSOR:
                if not groups and line[0].value == "#ENDIF":
                    anchor = voltage_choice(recent, line, T)
                    if anchor:
                        result[anchor[0]] = anchor[1]
                update_guard(guards, line[0])
            if not line_depth and line and line[0].type == T.IDENT and line[0].value in HEADS:
                connection = source_connect(tokens, i-len(line), T, guards, commands)
                if connection is not None:
                    connections[line[0].offset] = connection
            if depth == 0 and len(line) >= 3 and line[0].type == T.IDENT and line[0].value == "LAYER":
                if (len(line) == 6 and line[1].value == "MAP" and line[3].value in ("DATATYPE", "TEXTTYPE")
                        and all(line[i].type == T.NUMBER for i in (2, 4, 5))):
                    result[line[0].offset] = ("LayerMap", line[2].value, line[3].value, line[4].value, line[5].value)
                elif (line[1].type == T.IDENT and line[1].value not in ("MAP", "RESOLUTION")
                      and all(t.type == T.NUMBER for t in line[2:])):
                    result[line[0].offset] = ("LayerDef", line[1].raw.upper(), tuple(t.value for t in line[2:]))
            if not groups and len(line) in (4, 6):
                row = line[2:] if len(line) == 6 and line[0].type == T.IDENT and line[1].value == "=" else line
                if (len(row) == 4 and all(t.type == T.IDENT for t in row)
                        and (row[0].value, row[1].value) == ("OR", "EDGE")):
                    result[row[0].offset] = ("BinaryOp", "OR EDGE", row[2].raw.upper(), row[3].raw.upper())
            if line and line[0].value=="TRACE":
                collect_trace(trace_rows,line,tokens,i,T,after_trace)
            collect_dfm_copy(trace_rows,line,tokens,i,T)
            collect_marker(trace_rows,line,tokens,i,T)
            layout_extent.collect(trace_rows,line,tokens,i,T)
            stamp_direction.collect(trace_rows,line,tokens,i,T)
            fill.collect(trace_rows,line,tokens,i,T)
            cell_lists.collect(trace_rows,line,tokens,i,T)
            collect_property(trace_rows,line,tokens,i,T,commands)
            collect_filename(trace_rows,line,T)
            collect_path(trace_rows,line,tokens,i,T,commands)
            collect_offgrid(trace_rows,line,T)
            collect_directional(trace_rows,line,tokens,i,recent,T)
            if any(t.value=="WITH" for t in line):
                j=i
                while tokens[j].type==T.NEWLINE:
                    j+=1
                collect_text(text_rows,line,tokens[j],tokens[j+1] if j+1<len(tokens) else None,T)
            if not groups and len(line) >= 4:
                row = line[2:] if line[1].raw == "=" else line
                if any(t.value=="RECTANGLE" for t in row[:4]):
                    j=i
                    while tokens[j].type==T.NEWLINE:
                        j+=1
                    if (tokens[j].type in (T.EOF,T.PREPROCESSOR,T.RULE_COMMENT) or tokens[j].raw=="}"
                            or j+1 < len(tokens) and tokens[j+1].raw in {"=","{"}):
                        rectangle=expected_rectangle(row,T)
                        if rectangle is not None:
                            result[row[0].offset]=rectangle
                if len(row)>=4 and (row[0].value=="SIZE" or row[1].value=="SIZE"):
                    j=i
                    while tokens[j].type==T.NEWLINE:
                        j += 1
                    size = expected_size(row,tokens[j],T)
                    if size is not None:
                        result[row[0].offset] = size
                if row[0].type == T.IDENT and row[0].value in EDGE_HEADS:
                    edges = expected_edges(row, T)
                    if edges is not None:
                        result[row[0].offset] = edges
                if row[0].value in {"ANGLE", "NOT"} and len(row)>=4:
                    j = i
                    while tokens[j].type==T.NEWLINE:
                        j += 1
                    angle = expected_angle(row,tokens[j],T)
                    if angle:
                        result[row[0].offset] = angle
                if row[0].value == "DENSITY":
                    result.update(density_fields(row,T))
                if line[1].raw == "=" and (len(row) == 2 and any(t.value == "COPY" for t in row) or
                                            3 <= len(row) <= 5 and any(t.value == "AND" for t in row)):
                    j = i
                    while tokens[j].type == T.NEWLINE:
                        j += 1
                    # The next line must not be a continuation providing another operand or mode.
                    if (tokens[j].type in (T.EOF, T.PREPROCESSOR, T.RULE_COMMENT) or tokens[j].raw == "}" or
                            j+1 < len(tokens) and tokens[j+1].raw in {"=", "{"}):
                        value = copy_anchor(row, T, commands) if len(row) == 2 else boolean_anchor(row, T, commands)
                        if value is not None:
                            result[row[0].offset] = value
                if row[0].value == "DFM":
                    rdb = rdb_anchor(row, T)
                    if rdb is not None:
                        result[row[0].offset] = rdb
            line_depth = depth
            if line:
                previous = line
                recent.append(line)
            line = []
        else:
            if token.type == T.IDENT and token.value in {"ROTATE","SHIFT"} and (not line or line[-1].raw in ("=", "(", "{")):
                field = (expected_shift if token.value=="SHIFT" else expected_rotation)(tokens,i,T)
                if field is not None:
                    result[field[0]]=field[1]
            if token.type == T.SYMBOL:
                if token.value in ("}", ")", "]"):
                    depth = max(0, depth-1)
                elif token.value in ("{", "(", "["):
                    depth += 1
                if token.value in (")", "]"):
                    groups = max(0, groups-1)
                elif token.value in ("(", "["):
                    groups += 1
            line.append(token)
    result.update(ungrouped_traces(tokens,trace_rows,T))
    result.update(ungrouped_traces(tokens,text_rows,T,brackets_only=True))
    return result, connections


def anchor_metric(value):
    if value[1] in NEIGHBOR_TAGS or value[1] in SELECTION_TAGS:
        return "source_"+value[1]
    if value[0] == "LayerAssignment" and value[1] in (*EXTENTS_TAGS, *WIDTH_TAGS):
        return "source_"+value[1]
    if value[:2] == ("LayerAssignment","directional_size"):
        return "source_directional_sizes"
    if value[:2] == ("LayerAssignment","directional_chain"):
        return "source_directional_chains"
    if value[:2]==("Directive","filename"):
        return "source_filenames"
    if value[:2]==("DRCOp","text_mapping"):
        return "source_text_mappings"
    if value[:2]==("DRCOp","property_merge_head"):
        return "source_property_merge_headers"
    if value[:2]==("DRCOp","property_singleton_head"):
        return "source_property_singleton_headers"
    if value[:2]==("DRCOp","property_net_head"):
        return "source_property_net_headers"
    if value[:2]==("DRCOp","property_net_empty"):
        return "source_property_net_empty"
    if value[:2]==("DRCOp","property_head"):
        return "source_property_headers"
    if value[1]=="measure_base":
        return "source_measurement_bases"
    if value[1]=="push":
        return "source_push_operations"
    if value[:2] == ("DRCOp","pitch"):
        return "source_pitch_operations"
    if value[:2] == ("DfmClause", "polyfill"):
        return "source_polyfill_coordinates"
    if value[0] == "Group":
        return "source_group_fields"
    if value[1] == "directional":
        return "source_directional_grids"
    if value[:2] == ("DRCOp", "path_check"):
        return "source_path_checks"
    if value[:2] == ("DRCOp", "offgrid"):
        return "source_offgrids"
    if value[:2] == ("DRCOp", "dfm_copy"):
        return "source_dfm_copies"
    if value[:2] == ("DRCOp", "text_filter"):
        return "source_text_filters"
    if value[0] == "TraceProperty":
        return "source_traces"
    if value[:2] == ("DRCOp", "rectangle"):
        return "source_rectangles"
    if value[:2] == ("DRCOp", "size"):
        return "source_sizes"
    if value[:2] == ("DRCOp", "edge_outputs"):
        return "source_edge_outputs"
    if value[:2] == ("DRCOp", "shift"):
        return "source_shifts"
    if value[:2] == ("DRCOp", "rotation"):
        return "source_rotations"
    if value[:2] == ("DRCOp", "text_marker"):
        return "source_text_markers"
    if value[1] in layout_extent.TAGS or value[1] in cell_lists.TAGS or value[1] in ASSIGNMENT_GEOMETRY:
        return "source_"+value[1]
    if value[:2] in (("ConstrainedExpr","angle"), ("UnaryOp","angle")):
        return "source_angles"
    if value[:2] == ("DRCOp", "dv_choice"):
        return "source_voltage_choices"
    if value[:2] == ("DRCOp", "dv_params"):
        return "source_voltage_parameters"
    if value[:2] == ("DRCOp", "dv_report"):
        return "source_voltage_reports"
    if value[0] in {"DensityDimensions", "DensityReport"}:
        return "source_density_dimensions" if value[0]=="DensityDimensions" else "source_density_outputs"
    if value[0] == "UnaryOp":
        return "source_copy_operands"
    if len(value) == 5 and value[1] == "AND" and value[0] in ("BinaryOp", "DRCOp"):
        return "source_boolean_pairs"
    return {"BinaryOp": "source_edge_pairs", "DRCOp": "source_rdb_fields"}.get(value[0], "source_declarations")


def add_name(digest, name):
    raw = name.encode("utf8")
    digest.update(len(raw).to_bytes(8, "big"))
    digest.update(raw)


def strip_spans(node, anchors, result, names, wrappers, ref_rules):
    start = node["span"]["start_offset"]
    stack = [node]
    rules = []
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            span = v["span"]
            if v["type"] == "Connect":
                v.pop("field_spans")
            group_sites = v.pop("field_spans") if v["type"] == "Group" else None
            key = span["start_offset"]
            if v["type"]=="DRCOp" and v["op"] in TEXT_OPS and len(v["operands"])>=2:
                site=v["operands"][1]["span"]["start_offset"]
                if site in anchors and anchors[site][1]=="text_filter":
                    key=site
            if v["type"] == "DRCOp" and v["op"] == "SHIFT":
                measured = actual_shift(v, True)
                if measured is not None:
                    key = measured[5]
            if v["type"] == "DRCOp" and v["op"] == "ROTATE":
                measured=actual_rotation(v,True)
                if measured is not None:
                    key=measured[4]
            if v["type"] == "RuleCheckBlock":
                result["rules_checked"] += 1
                add_name(names, v["name"])
                rules.append((key, v))
            elif v["type"] == "EncryptedBlock":
                wrappers[v["parse_status"]] += 1
            if key in anchors and v["type"] == anchors[key][0]:
                if anchors[key][1] in EXTENTS_TAGS:
                    item = actual_extents(v)
                elif anchors[key][1] in WIDTH_TAGS:
                    item = actual_width(v)
                elif anchors[key][1] in NEIGHBOR_TAGS:
                    item = actual_neighbor(v)
                elif anchors[key][1] in SELECTION_TAGS:
                    item = actual_polygon(v)
                elif anchors[key][1] in ("directional_size","directional_chain"):
                    item = actual_growth(v,anchors[key][1])
                elif anchors[key][1] == "filename":
                    item = actual_filename(v["keywords"],v["arguments"],span["end_offset"])
                elif anchors[key][1] == "group":
                    item = actual_group(v,True,anchors[key],span["end_offset"],group_sites)
                elif anchors[key][1] == "polyfill":
                    item = actual_polyfill(v,True,span["end_offset"])
                elif anchors[key][1] == "pitch":
                    item = actual_pitch(v,True,span["end_offset"])
                elif anchors[key][1] == "push":
                    item = actual_push(v,True,span["end_offset"],anchors[key])
                elif anchors[key][1] == "measure_base":
                    item = actual_measurement(v,True)
                elif anchors[key][1] == "text_filter":
                    item = actual_text(v,True)
                elif anchors[key][1] == "path_check":
                    item = actual_path(v,True,span["end_offset"])
                elif anchors[key][1] == "offgrid":
                    item = actual_offgrid(v,True,anchors[key])
                elif anchors[key][1] == "directional":
                    item = actual_directional(v,True,anchors[key])
                elif anchors[key][1] == "dfm_copy":
                    item = actual_dfm_copy(v,True,span["end_offset"])
                elif anchors[key][1] in PROPERTY_TAGS:
                    item = actual_property(v,True,anchors[key])
                elif anchors[key][1] == "trace":
                    item = actual_trace(v,True,span["end_offset"])
                elif anchors[key][1] == "rectangle":
                    item = actual_rectangle(v,True,span["end_offset"])
                elif anchors[key][1] == "size":
                    item = actual_size(v,True,span["end_offset"])
                elif anchors[key][1] == "edge_outputs":
                    item = actual_edges(v, True)
                elif anchors[key][1] == "shift":
                    item = measured if v.get("op")=="SHIFT" else None
                elif anchors[key][1] == "rotation":
                    item = measured if v.get("op")=="ROTATE" else None
                elif anchors[key][1] == "text_marker":
                    item = actual_marker(v)
                elif anchors[key][1] in layout_extent.TAGS:
                    item = layout_extent.actual(v,anchors[key][1])
                elif anchors[key][1] in ASSIGNMENT_GEOMETRY:
                    item = actual_geometry(v,anchors[key][1])
                elif anchors[key][1] in cell_lists.TAGS:
                    item = cell_lists.actual(v,anchors[key][1])
                elif anchors[key][1] == "angle":
                    item = actual_angle(v,True,span["end_offset"])
                elif v["type"] == "DRCOp" and anchors[key][1] in ("dv_params", "dv_report", "dv_choice"):
                    item = actual_voltage(v, True, anchors[key][1])
                elif v["type"] == "DensityDimensions":
                    item=(v["type"],v["kind"],span["end_offset"],tuple(
                        (a["type"],a.get("name",a.get("value")),a["span"]["start_offset"],a["span"]["end_offset"]) for a in v["values"]))
                elif v["type"] == "DensityReport":
                    item=(v["type"],v["kind"],span["end_offset"],v["only"],v["destination"])
                elif v["type"] == "UnaryOp":
                    a = v["operand"]
                    item = (v["type"], v["op"], a["type"], a.get("name", a.get("value")),
                            a["span"]["start_offset"], a["span"]["end_offset"])
                elif anchor_metric(anchors[key]) == "source_boolean_pairs":
                    args = v["operands"] if v["type"] == "DRCOp" else (v["left"], v["right"])
                    item = (v["type"], v["op"], *((a["name"], a["span"]["start_offset"], a["span"]["end_offset"])
                            for a in args if a and a["type"] == "LayerRef"), tuple(v.get("modifiers", ())))
                elif v["type"] == "LayerMap":
                    item = ("LayerMap", v["gds_num"], v["map_type"], v["type_num"], v["internal_num"])
                elif v["type"] == "LayerDef":
                    item = ("LayerDef", v["name"], tuple(v["numbers"]))
                elif v["type"] == "DRCOp":
                    args, ms = v["operands"], v["modifiers"]
                    item = None
                    if (v["op"] in {"DFM RDB", "DFM RDB CSG"} and args and ms and isinstance(ms[0], dict)
                            and ms[0]["type"] == "RdbDestination"):
                        dest, src = ms[0], args[0]["span"]
                        item = ("DRCOp", src["start_offset"], src["end_offset"], dest["kind"], dest["value"],
                                dest["span"]["start_offset"], dest["span"]["end_offset"])
                else:
                    item = ("BinaryOp", v["op"], *((v[k] or {}).get("name") if (v[k] or {}).get("type") == "LayerRef"
                                                   else None for k in ("left", "right")))
                if anchors[key] == item:
                    result[anchor_metric(item) + "_matched"] += 1
                    del anchors[key]
            del v["span"]
            stack.extend(reversed(v.values()))
        elif isinstance(v, list):
            stack.extend(reversed(v))
    for start_pos, rule in rules:
        queue = ref_rules.get((start_pos, rule["name"]))
        if queue:
            delta = differing_field(queue.popleft().to_dict(False), rule)
            if delta is None:
                result["rules_with_exact_ast"] += 1
            else:
                result["rule_difference:" + delta] += 1
    return start


def compare(job):
    reference, exe, path = job
    sys.path.insert(0, reference)
    from svrf_parser import ast, parse_file_with_diagnostics
    from svrf_parser.exceptions import LexerError
    sys.setrecursionlimit(max(20000, sys.getrecursionlimit()))
    result = collections.Counter()
    try:
        tree, warnings = parse_file_with_diagnostics(path)
    except LexerError as err:
        run = subprocess.run([exe, "--diagnostics", path], capture_output=True)
        rows = json.loads(run.stdout)
        matched = (run.returncode == 1 and len(rows) == 1 and rows[0]["code"].startswith("lexer.")
                   and rows[0]["severity"] == "error" and (rows[0]["line"], rows[0]["col"]) == (err.line, err.col))
        result["matching_lex_failures" if matched else "disposition_differences"] = 1
        return result
    first = {}
    ref_names, native_names = hashlib.sha256(), hashlib.sha256()
    ref_wrappers, native_wrappers = collections.Counter(), collections.Counter()
    ref_rules = collections.defaultdict(collections.deque)
    anchors, connections = source_anchors(Path(path))
    py_connect, c_connect = ConnectComparison(connections), ConnectComparison(connections)
    result["source_connections_checked"] = len(connections)
    result["source_connections_guarded"] = sum(bool(row.fields[-1]) for row in connections.values())
    result["source_connections_multiline"] = sum(row.multiline for row in connections.values())
    result["source_connection_operands_checked"] = sum(len(row.layers) + (row.via is not None) for row in connections.values())
    for statement in tree.statements:
        if isinstance(statement, (ast.Connect, ast.IfDef)):
            py_connect.inspect(statement, False)
    counts = collections.Counter(map(anchor_metric, anchors.values()))
    py_missing = set(anchors)
    for node in tree.walk():
        if isinstance(node,ast.DRCOp) and node.op in TEXT_OPS and len(node.operands)>=2:
            site=node.operands[1].start_offset
            if site in py_missing and actual_text(node,False)==anchors[site]:
                py_missing.remove(site)
        if isinstance(node, ast.DRCOp) and node.op=="SHIFT":
            measured = actual_shift(node, False)
            if measured is not None and measured[5] in py_missing and measured==anchors[measured[5]]:
                py_missing.remove(measured[5])
        if isinstance(node,ast.DRCOp) and node.op=="ROTATE":
            measured=actual_rotation(node,False)
            if measured is not None and measured[4] in py_missing and measured==anchors[measured[4]]:
                py_missing.remove(measured[4])
        if node.start_offset in py_missing:
            if anchors[node.start_offset][1] in EXTENTS_TAGS and isinstance(node,ast.LayerAssignment):
                value = actual_extents(node.to_dict())
            elif anchors[node.start_offset][1] in WIDTH_TAGS and isinstance(node,ast.LayerAssignment):
                value = actual_width(node.to_dict())
            elif anchors[node.start_offset][1] in NEIGHBOR_TAGS and isinstance(node,(ast.DRCOp,ast.LayerAssignment)):
                value = actual_neighbor(node.to_dict())
            elif anchors[node.start_offset][1] in SELECTION_TAGS and isinstance(node,(ast.DRCOp,ast.LayerAssignment)):
                value = actual_polygon(node.to_dict())
            elif anchors[node.start_offset][1] in ("directional_size","directional_chain") and isinstance(node,ast.LayerAssignment):
                value = actual_growth(node.to_dict(),anchors[node.start_offset][1])
            elif anchors[node.start_offset][1]=="filename" and isinstance(node,ast.Directive):
                value = actual_filename(node.keywords,node.arguments,node.end_offset)
            elif anchors[node.start_offset][1]=="text_marker" and isinstance(node,ast.DRCOp):
                value = actual_marker(node.to_dict())
            elif anchors[node.start_offset][1] in layout_extent.TAGS and isinstance(node,(ast.DRCOp,ast.LayerAssignment)):
                value = layout_extent.actual(node.to_dict(),anchors[node.start_offset][1])
            elif anchors[node.start_offset][1] in ASSIGNMENT_GEOMETRY and isinstance(node,ast.LayerAssignment):
                value = actual_geometry(node.to_dict(),anchors[node.start_offset][1])
            elif anchors[node.start_offset][1] in cell_lists.TAGS and isinstance(node,ast.Directive):
                value = cell_lists.actual(node.to_dict(),anchors[node.start_offset][1])
            elif anchors[node.start_offset][1]=="group" and isinstance(node,ast.Group):
                value = actual_group(node,False,anchors[node.start_offset],node.end_offset)
            elif anchors[node.start_offset][1]=="polyfill" and isinstance(node,ast.DfmClause):
                value = actual_polyfill(node,False,node.end_offset)
            elif anchors[node.start_offset][1]=="pitch" and isinstance(node,ast.DRCOp):
                value = actual_pitch(node,False,node.end_offset)
            elif anchors[node.start_offset][1]=="push" and isinstance(node,(ast.UnaryOp,ast.DRCOp)):
                value = actual_push(node,False,node.end_offset,anchors[node.start_offset])
            elif anchors[node.start_offset][1]=="measure_base" and isinstance(node,(ast.ConstrainedExpr,ast.DRCOp)):
                value = actual_measurement(node,False)
            elif anchors[node.start_offset][1]=="trace" and isinstance(node,ast.TraceProperty):
                value = actual_trace(node,False,node.end_offset)
            elif anchors[node.start_offset][1]=="path_check" and isinstance(node,ast.DRCOp):
                value = actual_path(node,False,node.end_offset)
            elif anchors[node.start_offset][1]=="offgrid" and isinstance(node,ast.DRCOp):
                value = actual_offgrid(node,False,anchors[node.start_offset])
            elif anchors[node.start_offset][1]=="directional" and type(node).__name__==anchors[node.start_offset][0]:
                value = actual_directional(node,False,anchors[node.start_offset])
            elif anchors[node.start_offset][1]=="dfm_copy" and isinstance(node,ast.DRCOp):
                value = actual_dfm_copy(node,False,node.end_offset)
            elif anchors[node.start_offset][1] in PROPERTY_TAGS and isinstance(node,ast.DRCOp):
                value = actual_property(node,False,anchors[node.start_offset])
            elif anchors[node.start_offset][1]=="rectangle" and isinstance(node,ast.DRCOp):
                value = actual_rectangle(node,False,node.end_offset)
            elif anchors[node.start_offset][1]=="size" and isinstance(node,ast.DRCOp):
                value = actual_size(node,False,node.end_offset)
            elif anchors[node.start_offset][1]=="edge_outputs" and isinstance(node,ast.DRCOp):
                value = actual_edges(node,False)
            elif anchors[node.start_offset][1]=="angle" and isinstance(node,(ast.UnaryOp,ast.ConstrainedExpr)):
                value = actual_angle(node,False)
            elif isinstance(node, ast.DRCOp) and anchors[node.start_offset][1] in ("dv_params", "dv_report", "dv_choice"):
                value = actual_voltage(node, False, anchors[node.start_offset][1])
            elif isinstance(node, ast.DensityDimensions):
                value=("DensityDimensions",node.kind,node.end_offset,tuple(
                    (type(a).__name__,getattr(a,"name",getattr(a,"value",None)),a.start_offset,a.end_offset) for a in node.values))
            elif isinstance(node, ast.DensityReport):
                value=("DensityReport",node.kind,node.end_offset,node.only,node.destination)
            elif (anchor_metric(anchors[node.start_offset]) == "source_boolean_pairs" and
                    isinstance(node, (ast.DRCOp, ast.BinaryOp))):
                args = node.operands if isinstance(node, ast.DRCOp) else (node.left, node.right)
                value = (type(node).__name__, node.op, *((a.name, a.start_offset, a.end_offset)
                         for a in args if isinstance(a, ast.LayerRef)), tuple(getattr(node, "modifiers", ())))
            elif isinstance(node, ast.UnaryOp):
                a = node.operand
                value = ("UnaryOp", node.op, type(a).__name__, getattr(a, "name", getattr(a, "value", None)),
                         a.start_offset, a.end_offset)
            elif isinstance(node, ast.LayerMap):
                value = ("LayerMap", node.gds_num, node.map_type, node.type_num, node.internal_num)
            elif isinstance(node, ast.LayerDef):
                value = ("LayerDef", node.name, tuple(node.numbers))
            elif (isinstance(node, ast.DRCOp) and node.op in {"DFM RDB", "DFM RDB CSG"} and node.operands
                  and node.modifiers and isinstance(node.modifiers[0], ast.RdbDestination)):
                layer, dest = node.operands[0], node.modifiers[0]
                value = ("DRCOp", layer.start_offset, layer.end_offset, dest.kind, dest.value, dest.start_offset, dest.end_offset)
            elif isinstance(node, ast.BinaryOp) and isinstance(node.left, ast.LayerRef) and isinstance(node.right, ast.LayerRef):
                value = ("BinaryOp", node.op, node.left.name, node.right.name)
            else:
                value = None
            if value == anchors[node.start_offset]:
                py_missing.remove(node.start_offset)
        if isinstance(node, ast.RuleCheckBlock):
            add_name(ref_names, node.name)
            ref_rules[(node.start_offset, node.name)].append(node)
        elif isinstance(node, ast.EncryptedBlock):
            ref_wrappers[node.parse_status] += 1
    by_offset = {s.start_offset: s for s in tree.statements}
    missing = collections.Counter(anchor_metric(anchors[i]) for i in py_missing)
    for metric in METRICS:
        result[metric + "_checked"] = counts[metric]
        result["python_unmatched_" + metric] = missing[metric]
        result["python_" + metric + "_matched"] = counts[metric] - missing[metric]
    with subprocess.Popen([exe, "--statements", "--spans", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        for stmt, row in itertools.zip_longest(tree.statements, proc.stdout):
            c = json.loads(row) if row is not None else None
            if c and c["type"] in {"Connect", "IfDef", "IfDefExp"}:
                c_connect.inspect(c, True)
            at = strip_spans(c, anchors, result, native_names, native_wrappers, ref_rules) if c is not None else None
            expected = stmt.to_dict(False) if stmt is not None else None
            if stmt is None or row is None:
                reason = "top_level_count"
            else:
                # Normalize tuple/list differences without another full-tree JSON copy.
                reason = differing_field(expected, c)
            if c is not None:
                aligned = by_offset.pop(at, None)
                if aligned is None:
                    result["native_only:" + c["type"]] += 1
                else:
                    diff = reason if aligned is stmt else differing_field(aligned.to_dict(False), c)
                    if diff is None:
                        result["source_aligned_exact_statements"] += 1
                    else:
                        result["source_aligned_difference:" + type(aligned).__name__ + diff[1:]] += 1
            if reason:
                first[reason] = first.get(reason, 0) + 1
            result["statements_checked"] += 1
        if proc.wait():
            result["disposition_differences"] += 1
    result["files_with_tree"] = 1
    result.update(py_connect.tally("python_"))
    result.update(c_connect.tally(""))
    result["files_with_exact_ordered_rule_names"] = int(ref_names.digest() == native_names.digest())
    result["files_with_exact_wrapper_counts"] = int(ref_wrappers == native_wrappers)
    for s in by_offset.values():
        result["reference_only:" + type(s).__name__] += 1
    missing = collections.Counter(map(anchor_metric, anchors.values()))
    for metric in METRICS:
        result["unmatched_" + metric] = missing[metric]
    result["files_with_exact_ast"] = int(not first)
    for reason, count in first.items():
        result["ast_difference:" + reason] += count
    rows = json.loads(subprocess.run([exe, "--diagnostics", path], capture_output=True).stdout)
    positions = ("line", "col", "end_line", "end_col", "start_offset", "end_offset")
    ref = [(d.code, *(getattr(d, k) for k in positions)) for d in warnings]
    native = [(d["code"], *(d[k] for k in positions)) for d in rows]
    result["python_files_without_parse_diagnostics"] = int(not ref)
    result["native_files_without_parse_diagnostics"] = int(not native)
    result["files_with_exact_parse_diagnostic_codes"] = int([v[0] for v in ref] == [v[0] for v in native])
    result["files_with_exact_parse_diagnostic_spans"] = int(ref == native)
    return result


def audit_one(job):
    try:
        return compare(job)
    except Exception as exc:
        # OS and parser exceptions may include private file names or excerpts.
        return collections.Counter({"audit_failures": 1, "failure_type:" + type(exc).__name__: 1})


def has_differences(total):
    if total["audit_failures"] or total["disposition_differences"] or any(
            total[prefix+metric] for metric in ALL_SOURCE_METRICS
            for prefix in ("unmatched_", "python_unmatched_")):
        return True
    return any(total[checked] != total[matched] for checked, matched in (
        ("rules_checked", "rules_with_exact_ast"), ("statements_checked", "source_aligned_exact_statements"),
        ("files_with_tree", "files_with_exact_ast"), ("files_with_tree", "files_with_exact_parse_diagnostic_spans"),
        ("files_with_tree", "files_with_exact_ordered_rule_names"), ("files_with_tree", "files_with_exact_wrapper_counts")))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    cli.add_argument("executable", type=Path)
    cli.add_argument("inputs", type=Path)
    cli.add_argument("--jobs", type=int, default=1, help="number of simultaneous reference trees held in memory")
    metrics = {k[7:] for k in ALL_SOURCE_METRICS}
    cli.add_argument("--require-check", action="append", default=[], choices=sorted(metrics),
                     help="fail if this source-field check selected no examples (repeatable)")
    cli.add_argument("--expect-check", action="append", nargs=2, metavar=("METRIC","COUNT"), default=[],
                     help="require an exact independently known source-field count (repeatable)")
    args = cli.parse_args()
    expected = {}
    for metric, text in args.expect_check:
        if metric not in metrics or not text.isascii() or not text.isdecimal():
            cli.error("--expect-check needs a known source metric and a nonnegative integer")
        try:
            count = int(text)
        except ValueError:
            cli.error("--expect-check count is too large")
        if (metric in expected and expected[metric] != count) or (count == 0 and metric in args.require_check):
            cli.error("conflicting required counts for "+metric)
        expected[metric] = count
    files = [args.inputs] if args.inputs.is_file() else sorted(p for p in args.inputs.rglob("*") if p.is_file())
    if not files or args.jobs < 1:
        cli.error("supply a file or nonempty directory and a positive worker count")
    jobs = [(str(args.reference.resolve()), str(args.executable.resolve()), str(p)) for p in files]
    total = collections.Counter()
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for row in pool.map(audit_one, jobs):
            total.update(row)
    missing = sorted(name for name in set(args.require_check) if not total["source_"+name+"_checked"])
    report = dict(total)
    if missing:
        report["missing_required_checks"] = missing
    mismatches = {name: {"expected": count, "observed": total["source_"+name+"_checked"]}
                  for name, count in expected.items() if total["source_"+name+"_checked"] != count}
    if mismatches:
        report["source_count_mismatches"] = mismatches
    print(json.dumps(report, indent=2, sort_keys=True))
    return bool(missing or mismatches) or has_differences(total)


if __name__ == "__main__":
    sys.exit(main())
