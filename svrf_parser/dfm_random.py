"""Random spot fault specifications and their DFM CAF consumers."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .layout_cell_lists import local_owner
from .measurement_fields import (argument, head, keep_infix_line, next_field_infix, no_extra_field,
                                 phrase, window_coordinates)
from .name_syntax import NAME_PART_TYPES, ascii_name_key, spelled_name
from .tokens import TokenType as T

HEADS = {("DFM", "SPEC", "RANDOM", "SPOT", "FAULT")}
OP = "DFM CAF"
_MODES = {"SHORT", "OPEN"}
_MARKERS = {"PRIMITIVE", "COMPLEX", "END"}
_FIELDS = _MODES | _MARKERS | {"EXCLUDE", "EXCLUDING"}
_RECOVERY_WORDS = _FIELDS | {"FAULTS", "BETWEEN"}
_EXCLUDE = "EXCLUDE FAULTS BETWEEN"
_CAF_FIELDS = _MODES | {"SPEC", "EXCLUDING", "R", "D", "INSIDE", "EXCLUDE", "POLYGONAL",
                        "HIERARCHICAL", "METRIC", "WINDOW", "NUMWIN", "PORTSLAYER", "GROUPED", "RESULT"}
_CODE = "semantic.dfm_random."


def _name(p, label, reserved, *, layer=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type not in NAME_PART_TYPES or t.type == T.STRING and not t.value or p._field_definition(i)
            or head(p, i, reserved) or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and (p._field_starts_statement(i) or next_field_infix(p, i, reserved))):
        p._field_error("Expected " + label, i)
    p.pos = i
    text = p._parse_name(preserve_case=not layer)
    if layer:
        node = ast.LayerRef(spelled_name(p.tokens, i, p.pos, text))
    elif t.type == T.STRING:
        node = ast.StringLiteral(text)
    else:
        node = ast.TraceName(text)
    return p._finish_node(node, i)


def _symbol(p, symbol):
    i = p._next_non_newline_index()
    if p.tokens[i].raw != symbol:
        p._field_error("Expected '" + symbol + "' in fault definition", i)
    if symbol == ";" and i == p.pos and p.tokens[i-1].end_offset == p.tokens[i].offset:
        p._field_error("Separate the fault terminator from the last field", i)
    p.pos = i+1
    return p._finish_node(ast.OperationClause(symbol), i)


def _exclude(p, reserved=_FIELDS):
    i = p._next_non_newline_index()
    phrase(p, ("EXCLUDE", "FAULTS", "BETWEEN"), "Fault exclusion")
    args = [_name(p, "an exclusion layer", reserved, layer=True), _symbol(p, "&"),
            _name(p, "an exclusion layer", reserved, layer=True)]
    return p._finish_node(ast.GeometryOption(_EXCLUDE, args), i)


def _entry(p, primitive):
    start = p._next_non_newline_index()
    args = [_name(p, "a fault name", _MARKERS)]
    if primitive:
        args.append(_name(p, "a fault input layer", _FIELDS, layer=True))
        while not head(p, i := p._next_non_newline_index(), _MODES):
            args.append(_name(p, "an input layer, SHORT or OPEN", _FIELDS, layer=True))
        mode = p.tokens[i].value
        p.pos = i+1
        if mode == "OPEN" and len(args) > 2:
            p._field_error("OPEN takes one input layer", i)
        args.append(p._finish_node(ast.GeometryOption(mode, []), i))
        while mode == "SHORT" and head(p, p._next_non_newline_index(), {"EXCLUDE"}):
            args.append(_exclude(p))
    else:
        args.append(_name(p, "a primitive fault", _MARKERS | {"EXCLUDING"}))
        i = p._next_non_newline_index()
        phrase(p, ("EXCLUDING",), "Complex fault")
        excluded = _name(p, "a primitive fault", _MARKERS | {"EXCLUDING"})
        args.append(p._finish_node(ast.GeometryOption("EXCLUDING", [excluded]), i))
    args.append(_symbol(p, ";"))
    return p._finish_node(ast.DfmClause([], args), start)


def _marker(p, *words):
    i = p._next_non_newline_index()
    for word in words:
        if not p._take_field_token(T.IDENT, word):
            p._field_error("Expected " + word)
    return p._finish_node(ast.DfmClause(list(words)), i)


def _section(p, body, kind):
    body.append(_marker(p, kind, "FAULTS"))
    while True:
        body.append(_entry(p, kind == "PRIMITIVE"))
        if head(p, p._next_non_newline_index(), {"END"}):
            break
    body.append(_marker(p, "END", kind, "FAULTS"))


def _next_section(p):
    i = p._next_non_newline_index()
    if head(p, i, {"PRIMITIVE", "COMPLEX"}) and not p._segmenter.starts_infix_line(i):
        return p.tokens[i].value
    return None


def _recovery_end(p):
    # A broken entry still owns the following entries and END markers,
    # but not the next independent command, definition or scope boundary.
    i = p._next_non_newline_index()
    while True:
        t = p.tokens[i]
        if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}", ")", "]"}
                or p._field_definition(i) or not head(p, i, _RECOVERY_WORDS)
                and (p._field_starts_statement(i) or p._segmenter.starts_infix_line(i))):
            return i
        i = p._next_non_newline_index(i+1)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    try:
        i = p._next_non_newline_index()
        label = _name(p, "a random spot fault specification name", _MARKERS)
        name = spelled_name(p.tokens, i, p.pos, _text(label))
        body = []
        _section(p, body, "PRIMITIVE")
        if _next_section(p) == "COMPLEX":
            _section(p, body, "COMPLEX")
        if _next_section(p):
            p._field_error("Repeated random spot fault section")
        no_extra_field(p, " ".join(words))
    except ParseError as error:
        error.recovery_end = error.recovery_limit = _recovery_end(p)
        raise
    return ast.DfmSpec(kind="RANDOM", variant="SPOT FAULT", name=name, body=body, **p._loc(start))


def _caf_values(p, key, label, *, layers=False, limit=None):
    values = []
    while limit is None or len(values) < limit:
        if values and next_field_infix(p, p._next_non_newline_index(), _CAF_FIELDS):
            break
        value = argument(p, _CAF_FIELDS, key, label, layer=layers, numeric=not layers,
                         optional=bool(values), keep_next=True)
        if value is None:
            break
        values.append(value)
    return values


def _caf_choice(p, key, choices):
    i = p._next_non_newline_index()
    if not head(p, i, choices):
        p._field_error(key + " requires " + " or ".join(sorted(choices)), i)
    p.pos = i+1
    return p.tokens[i].value


def _caf_option(p, i, key):
    if key == "EXCLUDE":
        return _exclude(p, _CAF_FIELDS)
    p.pos = i+1
    args = []
    if key == "INSIDE":
        phrase(p, ("OF",), key)
        if p._take_field_token(T.IDENT, "LAYER"):
            args = _caf_values(p, "INSIDE OF LAYER", "an extent layer", layers=True)
            kind = "INSIDE OF LAYER"
        elif p._take_field_token(T.IDENT, "EXTENT"):
            kind = "INSIDE OF EXTENT"
        else:
            kind = "INSIDE OF"
            args = window_coordinates(p, _CAF_FIELDS)
    elif key == "METRIC":
        kind = key + " " + _caf_choice(p, key, {"SQUARE", "OCTAGONAL"})
    elif key == "RESULT":
        kind = key + " " + _caf_choice(p, key, {"CELLS", "NETS"})
        cells = kind == "RESULT CELLS"
        start = p._next_non_newline_index()
        keep_infix_line(p, start, kind, "a result list name")
        if head(p, start, _CAF_FIELDS):
            p._field_error("Expected a result list name", start)
        name = p._literal_field(stop="WITHOUT" if cells else None, path=False)
        if name:
            args.append(p._finish_node(ast.StringLiteral(str(name)), start))
        k = p._next_non_newline_index()
        if cells and not keep_infix_line(p, k, kind) and p._take_field_token(T.IDENT, "WITHOUT"):
            phrase(p, ("TOPCELL",), "WITHOUT")
            args.append(p._finish_node(ast.GeometryOption("WITHOUT TOPCELL", []), k))
        if not name:
            p._field_error("Expected a result list name", start)
    else:
        kind = key
        if key in {"R", "D", "WINDOW", "NUMWIN"}:
            limit = {"R": None, "D": 1}.get(key, 2)
            args = _caf_values(p, key, "a numeric value", limit=limit)
        elif key == "PORTSLAYER":
            args = _caf_values(p, key, "a port layer", layers=True, limit=1)
            k = p._next_non_newline_index()
            # BY can also look like the infix operator on a new line.
            if head(p, k, {"GROUPED"}) and (head(p, p._next_non_newline_index(k+1), {"BY"})
                                            or not keep_infix_line(p, k, key)):
                p.pos = k+1
                phrase(p, ("BY",), "GROUPED")
                group = _caf_values(p, "GROUPED BY", "a group layer", layers=True, limit=1)
                args.append(p._finish_node(ast.GeometryOption("GROUPED BY", group), k))
    return p._finish_node(ast.GeometryOption(kind, args), i)


def parse_caf(p, loc):
    i = p._next_non_newline_index()
    if head(p, i, {"SPEC"}):
        p.pos = i+1
        inputs = []
        names = [_name(p, "a specification name", {"R"}), _name(p, "a fault name", {"R"})]
        fields = [p._finish_node(ast.DfmClause(["SPEC"], names), i)]
        mode = "SPEC"
    else:
        inputs = _caf_values(p, OP, "an input layer", layers=True)
        i = p._next_non_newline_index()
        mode = _caf_choice(p, OP, _MODES)
        if p._take_field_token(T.IDENT, "EXCLUDING"):
            other = "OPEN" if mode == "SHORT" else "SHORT"
            phrase(p, (other,), "EXCLUDING")
            mode += " EXCLUDING " + other
        fields = [p._finish_node(ast.GeometryOption(mode, []), i)]

    seen = set()
    while head(p, i := p._next_non_newline_index(), _CAF_FIELDS):
        key = p.tokens[i].value
        if (not seen and key != "R") or keep_infix_line(p, i, OP):
            break
        if key == "INSIDE" and not head(p, p._next_non_newline_index(i+1), {"OF"}):
            break
        if key == "EXCLUDE" and match_tokens(p.tokens, i):
            break
        if key in _MODES | {"SPEC", "EXCLUDING", "GROUPED"}:
            p._field_error("Repeated or misplaced DFM CAF option", i)

        # Consume a wrapped option before diagnosing conflicts so recovery owns its arguments.
        option = _caf_option(p, i, key)
        if key in seen and key not in {"PORTSLAYER", "EXCLUDE"}:
            p._field_error("Repeated or misplaced DFM CAF option", i)
        if key in {"EXCLUDE", "POLYGONAL"} and mode != "SHORT" or key == "PORTSLAYER" and mode != "OPEN":
            p._field_error("Invalid DFM CAF option for this failure mode", i)
        seen.update((key, option.kind))
        if "WINDOW" in seen and "NUMWIN" in seen:
            p._field_error("DFM CAF WINDOW and NUMWIN are mutually exclusive", i)
        if "RESULT NETS" in seen and ("EXCLUDING" in mode or seen & {"WINDOW", "NUMWIN", "HIERARCHICAL"}):
            p._field_error("Incompatible DFM CAF RESULT NETS option", i)
        if "METRIC OCTAGONAL" in seen and "EXCLUDE" in seen:
            p._field_error("DFM CAF fault exclusions require the square metric", i)
        fields.append(option)
    if "R" not in seen:
        p._field_error("DFM CAF requires R and a defect radius", i)
    no_extra_field(p, OP)
    return ast.DRCOp(OP, inputs, [], fields, **loc)


def _text(node):
    return node.value if isinstance(node, ast.StringLiteral) else node.name


def validate_caf(v, node, scope):
    for option in node.modifiers:
        if isinstance(option, ast.GeometryOption) and option.kind == "RESULT CELLS":
            ref = option.arguments[0]
            if not ref.value.startswith("$") and not (scope.macro_owner and ref.value.upper() in scope.macro_owner.params):
                v.cell_lists.use(ref, ref.value, scope.branch_path, "semantic.analyze.", namespace=local_owner(ref, scope))


def validate(v, node, scope):
    primitives, names = set(), set()
    for clause in node.body:
        if clause.keywords:
            continue
        label, first, *rest = clause.arguments
        key = ascii_name_key(_text(label))
        if key in names:
            v.error(_CODE + "duplicate", "Duplicate fault name", label)
        names.add(key)
        if not isinstance(first, ast.LayerRef):
            for ref in (first, rest[0].arguments[0]):
                if ascii_name_key(_text(ref)) not in primitives:
                    v.error(_CODE + "primitive", "Unknown primitive fault", ref)
            continue
        primitives.add(key)
        layers = set()
        for item in clause.arguments[1:]:
            if isinstance(item, ast.LayerRef):
                layers.add(ascii_name_key(item.name))
                v._validate_value(item, scope, context="layer")
            elif isinstance(item, ast.GeometryOption) and item.kind == _EXCLUDE:
                for layer in item.arguments[::2]:
                    if ascii_name_key(layer.name) not in layers:
                        v.error(_CODE + "exclusion", "Exclusion requires a SHORT input layer", layer)
