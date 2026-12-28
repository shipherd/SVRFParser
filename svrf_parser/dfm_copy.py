"""DFM COPY layer lists, scoped conversion modes and static restrictions."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import (argument, atom_end, head, keep_infix_line,
                                 no_extra_field, recover_field_row, reject_bracket_field, scalar_end)
from .scalar_values import constant_number
from .tokens import TokenType as T

OP = "DFM COPY"
_CHILDREN = {
    "REGION": {"UNMERGED", "SNAP", "STEP", "TOLERANCE"},
    "EDGE": (), "CENTERLINE": {"CLUSTER"}, "TIE": {"CENTER", "CLUSTER"},
    "CLUSTER": {"LAYERID"}, "OUTER": (), "SELECT": {"POLYGONS", "PATHS", "MULTIGONS"},
    "UNMERGED": (),
}
_TAIL = {"CELL", "PREMERGE", "UID"}
_FIELDS = set(_CHILDREN) | _TAIL | set().union(*_CHILDREN.values())
_PAIRS = {"SNAP": "BY", "CELL": "LIST"}


def _snap_follows(p, i):
    # SNAP is also a standalone operation, but SNAP BY belongs to REGION.
    end = atom_end(p, i)
    return (end is not None and head(p, end, {"SNAP"})
            and head(p, p._next_non_newline_index(end+1), {"BY"}))


def _reserved(p, i):
    return (head(p, i, _FIELDS) or p.tokens[i-1].type == T.NEWLINE and (
        p._segmenter.starts_infix_line(i) and not _snap_follows(p, i)
        or p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)))


def _numeric(p, name):
    i = p._next_non_newline_index()
    if i != p.pos and not _snap_follows(p, i):
        keep_infix_line(p, i, name, "a numeric value")
    if scalar_end(p, i, _reserved) is None:
        try:
            p._field_error(name + " requires a numeric value", i)
        except ParseError as error:
            recover_field_row(p, error)
            following = p._next_non_newline_index(error.recovery_end)
            if following < error.recovery_limit and p._segmenter.starts_infix_line(following):
                error.recovery_limit = following
            raise
    return argument(p, _FIELDS, name, "a numeric value", numeric=True)


def _peek(p, choices):
    i = p._next_non_newline_index()
    if not head(p, i, choices):
        return None
    key = p.tokens[i].value
    if key in _PAIRS:
        j = p._next_non_newline_index(i + 1)
        if head(p, j, {_PAIRS[key]}):
            return key, i, j + 1
        return None
    if i != p.pos and p._segmenter.starts_infix_line(i) and not _snap_follows(p, i):
        return None
    return key, i, i + 1


def parse(p, loc):
    inputs, options = [], []
    while True:
        field = _peek(p, _FIELDS)
        if field:
            key, i, end = field
            if key not in _CHILDREN and key not in _TAIL:
                p._field_error(f"{key} requires a matching DFM COPY mode", i)
            p.pos = end
            args = []
            if key == "CELL":
                j = p._next_non_newline_index()
                keep_infix_line(p, j, "CELL LIST", "a cell list name")
                value = None if _peek(p, _FIELDS) else p._literal_field(path=False)
                if value is None:
                    p._field_error("CELL LIST requires a cell list name", j)
                args.append(p._finish_node(ast.StringLiteral(str(value)), j))
                key = "CELL LIST"
            else:
                while child := _peek(p, _CHILDREN.get(key, ())):
                    name, j, p.pos = child
                    values = []
                    if name in {"SNAP", "STEP", "TOLERANCE"}:
                        name = "SNAP BY" if name == "SNAP" else name
                        values.append(_numeric(p, name))
                    args.append(p._finish_node(ast.GeometryOption(name, values), j))
            options.append(p._finish_node(ast.GeometryOption(key, args), i))
            continue
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if p.tokens[p.pos].raw == "[":
            reject_bracket_field(p, OP)
        if options or not p._can_start_expression_token(t) or p._field_definition(i):
            break
        if i != p.pos and (p._segmenter._simple_input_end(i) is None
                           or keep_infix_line(p, i, OP, None if inputs else "an input layer")):
            break
        if t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}:
            if i != p.pos and (p._starts_line_statement_at(i) or p._segmenter.starts_operation_at(i)):
                break
            if inputs and (p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words):
                break
        p.pos = i
        inputs.append(p._parse_expression(35, context="layer"))
    if not inputs:
        p._field_error("DFM COPY requires an input layer", p._next_non_newline_index())
    if options:
        no_extra_field(p, OP)
    return ast.DRCOp(OP, inputs, [], options, **loc)


def result_kind(op, lookup, facets, error=None):
    """Check one copy and return its proven result type, not its input layer name."""
    valid = True
    def issue(code, message, site):
        nonlocal valid
        valid = False
        if error is not None:
            error("semantic.dfm_copy." + code, message, site)

    restricted = any(f.kind in {"OUTER", "SELECT"} for f in op.modifiers)
    mode, seen = None, set()
    children, options = set(), ()
    clustered = False
    for f in op.modifiers:
        if f.kind in _CHILDREN:
            if mode is not None:
                issue("mode", "Choose only one DFM COPY mode", f)
            mode = f.kind
            if mode in {"OUTER", "SELECT"} and len(op.operands) != 1:
                issue("layers", "This copy mode requires exactly one input layer", f)
            if mode == "SELECT" and not f.arguments:
                issue("select", "SELECT requires at least one object kind", f)
            children, options = set(), f.arguments
            for child in options:
                if child.kind in children:
                    issue("duplicate", "Repeated DFM COPY option", child)
                elif child.kind in {"STEP", "TOLERANCE"} and children & {"STEP", "TOLERANCE"}:
                    issue("approximation", "Choose either STEP or TOLERANCE", child)
                elif child.kind in {"PATHS", "MULTIGONS"} and children & {"PATHS", "MULTIGONS"}:
                    issue("select", "PATHS and MULTIGONS require different preserving inputs", child)
                if child.kind in {"STEP", "TOLERANCE"}:
                    value = constant_number(child.arguments[0])
                    if value is not None and value <= 0:
                        issue("value", "The curve approximation value must be positive", child.arguments[0])
                children.add(child.kind)
            clustered = "CLUSTER" in children
        else:
            if f.kind in seen:
                issue("duplicate", "Repeated DFM COPY option", f)
            if restricted:
                issue("option", "This option is not available with OUTER or SELECT", f)
            seen.add(f.kind)
    if not valid:
        return None
    first, unknown, preserving = None, False, False
    region_inputs = set()
    multiple = len(op.operands) > 1
    for layer in op.operands:
        kind = lookup(layer)
        if kind is None:
            unknown = True
            continue
        if kind == "original":
            kind = "polygon"
        if kind == "invalid":
            issue("layer_kind", "Invalid original layer number", layer)
        elif mode in {"EDGE", "CENTERLINE", "TIE"} and kind != "error":
            issue("layer_kind", mode + " requires a derived error layer", layer)
        elif mode == "CLUSTER" and kind != "edge":
            issue("layer_kind", "CLUSTER requires a derived edge layer", layer)
        elif mode in {"OUTER", "SELECT", "UNMERGED"} and kind != "polygon":
            issue("layer_kind", mode + " requires polygon input", layer)
        elif mode == "REGION" and kind == "edge":
            issue("layer_kind", "REGION does not accept derived edge layers", layer)
        elif "PREMERGE" in seen and kind != "error":
            issue("layer_kind", "PREMERGE requires a derived error layer", layer)
        elif first is not None and kind != first:
            issue("layer_kind", "DFM COPY input layers must have the same type", layer)
        else:
            first = kind
            keep, unmerged, virtual = facets(layer, multiple) if kind == "polygon" else (None, False, False)
            special = bool(keep)
            if virtual and multiple:
                issue("virtual_input", "A net-indexed or singleton layer must be the only input", layer)
            elif unmerged and mode != "UNMERGED":
                issue("unmerged_input", "Unmerged polygon input requires UNMERGED", layer)
            elif special and (mode in {"OUTER","UNMERGED"} or "UID" in seen):
                issue("preserving_input", "This option does not accept a preserving layer", layer)
            elif special and preserving and mode != "REGION":
                issue("preserving_input", "Multiple preserving layers require REGION", layer)
            elif mode == "SELECT" and keep is not None and (
                    "PATHS" in children and "PATH" not in keep or "MULTIGONS" in children and "MULTIGON" not in keep):
                issue("preserving_input", "SELECT object kind does not match the input layer", layer)
            elif mode == "REGION" and keep is not None and not keep:
                issue("preserving_input", "REGION requires clusters or preserving layers", layer)
            preserving |= special
            if mode == "REGION":
                if keep is None and kind != "error":
                    region_inputs.add(None)
                elif keep:
                    region_inputs.update(keep)
    if valid and mode == "REGION" and not unknown and None not in region_inputs:
        for child in options:
            if (child.kind == "SNAP BY" and "PATH" not in region_inputs or
                    child.kind in {"STEP","TOLERANCE"} and "MULTIGON" not in region_inputs):
                issue("region_option", "REGION option does not apply to these input layers", child)
    if not valid or unknown or first is None:
        return None
    if mode == "CLUSTER" or clustered:
        return "error"
    if mode in {"EDGE", "CENTERLINE", "TIE"}:
        return "edge"
    return "polygon" if mode == "REGION" else first
