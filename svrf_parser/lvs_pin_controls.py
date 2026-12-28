"""Literal pins ignored during LVS comparison and once-only LVS policies."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import next_field_infix, no_extra_field
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T

IGNORE = ("LVS", "IGNORE", "DEVICE", "PIN")
SWAP = ("LVS", "BUILTIN", "DEVICE", "PIN", "SWAP")
PREFER_PORTS = ("LVS", "PREFER", "PORT", "NETS")
HEADS = {IGNORE}
# Both policies already use the dictionary's closed YES/NO grammar.
ONCE = {
    SWAP: "semantic.lvs_pin_controls.duplicate_swap",
    PREFER_PORTS: "semantic.lvs_prefer.duplicate_port_nets",
}


def _error(p, message, i):
    t = p.tokens[i]
    end = i
    if t.raw == "[":
        # A mistaken pin map is one bad field, not a series of assignments.
        close = p._segmenter.closing_bracket(i)
        while close is None or end <= close:
            token = p.tokens[end]
            if (token.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or token.raw in {"{", "}"}
                    or close is None and token.type == T.NEWLINE):
                break
            end += 1
    elif not next_field_infix(p, i):
        # Consume the bad field's row, not an independent statement on it.
        while (p.tokens[end].type not in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
               and p.tokens[end].raw not in {"{", "}"} and not p._field_starts_statement(end)):
            end += 1
    raise ParseError(message, t.line, t.col, t, recovery_end=end,
                     recovery_limit=p._next_non_newline_index(end))


def _name(p, label=None, *, subtype=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    available = t.type in {T.IDENT, T.STRING} and not p._field_definition(i)
    if available and t.type == T.IDENT:
        # Keep inline aliases in required name slots and names within parentheses.
        alias = label and i == p.pos and t.raw.upper() != t.value
        enclosed = subtype and p.tokens[p._next_non_newline_index(i + 1)].raw == ")"
        if not (alias or enclosed) and (p._field_starts_statement(i) or next_field_infix(p, i)):
            available = False
    if not available:
        if label:
            _error(p, "Expected " + label, i)
        return None
    p.pos = i + 1
    name = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(t.raw)
    return p._finish_node(name, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    component = _name(p, "a device component type")
    model = None
    if p._take_field_token(T.SYMBOL, "("):
        model = _name(p, "a component subtype", subtype=True)
        if not p._take_field_token(T.SYMBOL, ")"):
            _error(p, "Expected ')' after a component subtype", p._next_non_newline_index())
    selector = p._finish_node(ast.DeviceSelector(component, model), i)
    args = [selector, _name(p, "a device pin name")]
    while (pin := _name(p)) is not None:
        args.append(pin)
    i = p._next_non_newline_index()
    if p.tokens[i].raw in {"(", ")", "[", "]", ",", "<", "<=", "==", "!=", ">=", ">"}:
        _error(p, "Unexpected option in LVS IGNORE DEVICE PIN", i)
    no_extra_field(p, " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    selector, *pins = node.arguments
    for name in (selector.component_type, selector.component_subtype, *pins):
        if isinstance(name, ast.StringLiteral) and not name.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty device or pin name", name)


def check_swaps(v, statements):
    """Check the once-only rule across compatible preprocessor branches."""
    seen = {head: set() for head in ONCE}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        head = tuple(node.keywords)
        if head not in seen:
            continue
        level = coverage(seen[head], region)
        if level:
            report = v.error if level == 2 else v.warning
            report(ONCE[head], " ".join(head) + " may be specified only once", node)
        seen[head].add(region)
