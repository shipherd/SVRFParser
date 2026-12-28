"""Device families and component selectors for LVS ERC extraction."""

from . import ast
from .exceptions import ParseError
from .layout_input_layers import _postfix, _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .preprocessor_guards import configuration_rows, coverage
from .semantic_device_types import _component
from .tokens import TokenType as T

HEADS = {("LVS", "RECON", "ERC", "SELECT", "DEVICE"), ("LVS", "ERC", "SELECT", "DEVICE")}
_GROUPS = {"MOS", "RES"}
_FAMILIES = {"M": "MOS", "R": "RES"}


def _alias_name(p, i):
    # DEV and PERIM are also command spellings. A model is not a DEVICE
    # declaration, and a perimeter selection needs a comparison.
    word = p.tokens[i].raw.upper()
    if word not in {"DEV", "PERIM"}:
        return False
    j = p._next_non_newline_index(i + 1)
    if word == "DEV":
        return (p.tokens[j].type not in {T.IDENT, T.STRING} or p._field_definition(j)
                or next_field_infix(p, j)
                or p._field_starts_statement(j) and p.tokens[j].value != "LAYER")
    end = atom_end(p, j)
    return end is None or p.tokens[p._next_non_newline_index(end)].raw not in p._segmenter.config.comparison_symbols


def selection_boundary(p, i, *, seed=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
            or p._field_definition(i)):
        return True
    if t.type not in NAME_PART_TYPES or (end := atom_end(p, i)) is None:
        return False
    if _postfix(p, end):
        return True
    if next_field_infix(p, i):
        # The last selector stays with the list before a complete prefix operation.
        if p.tokens[end].value == "NOT":
            op = p._next_non_newline_index(end + 1)
            if head(p, op, p._segmenter.config.measurement_ops):
                return _postfix(p, op)
        if not _prefix_operation(p, end):
            return True
    return (t.type == T.IDENT and end == i + 1 and t.value not in _GROUPS
            and (p._field_starts_statement(i) or seed and t.value in p._segmenter.config.infix_words)
            and not _alias_name(p, i))


def _bad_field(p, i, message):
    # Keep a wrapped, malformed selector together without taking a definition.
    end = i
    while not selection_boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def selector_name(p, *, model=False):
    """Device selectors leave malformed names to the enclosing clause's recovery."""
    i = p._next_non_newline_index()
    token = p.tokens[i]
    if token.type not in NAME_PART_TYPES:
        return None
    end = atom_end(p, i)
    if end is None or (end == i + 1 and token.type == T.NUMBER):
        return None
    if model and p.tokens[p._next_non_newline_index(end)].raw != ")" and selection_boundary(p, i):
        return None
    p.pos = end
    if end == i + 1 and token.type == T.STRING:
        return p._finish_node(ast.StringLiteral(token.value), i)
    raw = "".join(t.raw for t in p.tokens[i:end] if t.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(raw), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    while not selection_boundary(p, i := p._next_non_newline_index()):
        t = p.tokens[i]
        if t.type == T.IDENT and t.value in _GROUPS and atom_end(p, i) == i + 1:
            p.pos = i + 1
            field = ast.GeometryOption(t.value, [])
        else:
            component = selector_name(p)
            if component is None:
                _bad_field(p, i, "Expected a device selector")
            model = None
            if p._take_field_token(T.SYMBOL, "("):
                model = selector_name(p, model=True)
                if model is None:
                    _bad_field(p, p._next_non_newline_index(), "Expected a component subtype")
                if not p._take_field_token(T.SYMBOL, ")"):
                    _bad_field(p, p._next_non_newline_index(), "Expected ')' after a component subtype")
            field = ast.DeviceSelector(component, model)
        args.append(p._finish_node(field, i))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected at least one device selector", node)
    for arg in node.arguments:
        if isinstance(arg, ast.DeviceSelector):
            for name in (arg.component_type, arg.component_subtype):
                if isinstance(name, ast.StringLiteral) and not name.value:
                    v.error("semantic.directive.invalid_value", "Expected a nonempty device name", name)


def _domains(arg):
    # Exact selector first, then the broader selections that include it.
    if isinstance(arg, ast.GeometryOption):
        return [(None, arg.kind)]
    family, name = _component(arg.component_type, types=False)
    model = arg.component_subtype
    domains = [(name, None)]
    if model is not None:
        subtype = model.value if isinstance(model, ast.StringLiteral) else model.name
        if not subtype:
            return []
        domains.insert(0, (name, ascii_name_key(subtype)))
    if family in _FAMILIES:
        domains.append((None, _FAMILIES[family]))
    return domains if name else []


def finish(v, statements):
    exact, narrower = {}, {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        for arg in node.arguments:
            domains = _domains(arg)
            if not domains:
                continue
            key, *parents = domains
            owners = exact.setdefault(key, set())
            level = coverage(owners, region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.lvs_select_devices.duplicate", "Repeated device selector", arg)
            elif (coverage(narrower.get(key, ()), region)
                  or any(coverage(exact.get(parent, ()), region) for parent in parents)):
                v.warning("semantic.lvs_select_devices.redundant", "Overlapping device selections", arg)
            owners.add(region)
            for parent in parents:
                narrower.setdefault(parent, set()).add(region)
