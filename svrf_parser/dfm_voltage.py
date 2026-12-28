"""Voltage-dependent checks: option ownership follows the operation, not physical lines."""

from . import ast, directive_scalars
from .conditional_fields import OPENERS, field_choice
from .exceptions import ParseError
from .measurement_fields import scalar_end
from .name_syntax import layer_name_key
from .numeric_expression import constant_number, integral_operand
from .scalar_values import scoped_lookup
from .preprocessor_guards import GuardIndex, compatible, coverage, guarded_fields
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as TT


OPS = {"DFM DV": 1, "DFM DV INTERACT": 2, "DFM DV OVERRIDE": 4, "DFM DV ANALYZE": 8}
_COMPARISONS = PARSER_SPEC.table("comparison_symbols")
# The native build uses the same table. A matched phrase owns only its listed fields.
OPTIONS = {
    "DVPARAMS": (7, "params"), "WITH DEFAULT VOLTAGES": (3, "source"), "WITH VOLTAGE PROPERTIES": (3, "properties"),
    "OVERRIDE": (11, "override"), "SELECTED": (4, "layer"), "INVALID": (4, "layer"),
    "EXCLUDE SHIELDED BY": (1, "shield"), "EXCLUDE SHIELDED BY RESTRICTED": (1, "shield"),
    "EXCLUDE SHIELDED BY UNRESTRICTED": (1, "shield"),
    "RDB": (12, "file"), "MAXIMUM": (11, "maximum"), "MAXIMUM ALL": (11, "flag"),
    "ANNOTATE NETS": (3, "flag"), "ANNOTATE": (3, "flag"), "UNIDIRECTIONAL": (3, "flag"),
    "CONNECTED": (3, "flag"), "NOT CONNECTED": (3, "flag"), "REPORT OVERCONNECTED": (2, "flag"),
    "NONTRIVIAL ONLY": (1, "flag"), "MEASURE ALL": (1, "flag"), "INSIDE ALSO": (1, "flag"),
    "SINGULAR": (1, "flag"), "OPPOSITE": (1, "flag"), "OPPOSITE EXTENDED": (1, "scalar"),
    "CORNER TO CORNER": (1, "bounds"), "ABUT": (1, "bounds"), "PROJECTING": (1, "bounds"),
    "DVLAYER": (8, "flag"), "LOCALIZE": (8, "flag"), "NOPSEUDO": (8, "flag"),
}
_HEADS = {}
for _key in sorted(OPTIONS, key=lambda k: -len(k.split())):
    _first, *_rest = _key.split()
    _HEADS.setdefault(_first, []).append((_key, _rest))


def _head(p, i):
    t = p.tokens[i]
    if t.type == TT.IDENT:
        for key, rest in _HEADS.get(t.value, ()):
            j = i
            for w in rest:
                j = p._next_non_newline_index(j+1)
                if p.tokens[j].type != TT.IDENT or p.tokens[j].value != w:
                    break
            else:
                if (not (p.tokens[j+1].type == TT.SYMBOL and p.tokens[j+1].value in {":", "::"})
                        and not p._field_definition(j)):
                    return key, j+1
    return None, i


def _argument(p, op, role, label=None):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    qualified = t.type == TT.IDENT and p.tokens[i+1].value in {":", "::"}
    macro = t.type == TT.IDENT and t.value in {"CMACRO", "FMACRO"} and role == "layer"
    ok = (t.type in {TT.IDENT, TT.NUMBER, TT.STRING} or t.type == TT.SYMBOL and
          (t.value in {"(", "$"} or role == "scalar" and t.value in {"+", "-"}))
    if (not ok or _head(p, i)[0] or p._field_definition(i) or t.type == TT.IDENT and not qualified and
            not macro and p._field_starts_statement(i)):
        if label:
            p._field_error(f"{op} requires {label}", i)
        return None
    p.pos = i
    if macro:
        return p._finish_node(p._parse_macro_invocation(inline=True, stop_words=_HEADS), i)
    return p._parse_expression(50 if role == "layer" else 35, context=role)


def _count_boundary(p, i):
    return (p.tokens[i].type == TT.IDENT and p.tokens[i+1].raw not in {":", "::"} and
            (_head(p, i)[0] or p._field_starts_statement(i)))


def _maximum(p, op):
    # Check each operand before allowing a sign to continue onto another line.
    i = p._next_non_newline_index()
    end = scalar_end(p, i, _count_boundary)
    while end is not None and p.tokens[end].type == TT.NEWLINE:
        operator = p._next_non_newline_index(end)
        if p.tokens[operator].raw not in {"+", "-", "*", "/", "^", "%"}:
            break
        end = scalar_end(p, p._next_non_newline_index(operator+1), _count_boundary)
    if end is None or p.tokens[i].raw in {"!", "~"}:
        directive_scalars.issue(p, i, f"{op} requires an option value")
    p.pos = i
    try:
        return p._parse_expression(35, stop_on_newline=False, context="scalar")
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise


def _property(p, op):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in {TT.IDENT, TT.STRING} or _head(p, i)[0] or p._field_definition(i):
        p._field_error(f"{op} requires a property name", i)
    value = p._literal_field(path=False)
    if value is None:
        p._field_error(f"{op} requires a property name", i)
    return p._finish_node(ast.StringLiteral(str(value)), i)


def _bounds(p, op):
    result = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type != TT.SYMBOL or t.value not in _COMPARISONS:
            return result
        p.pos = i+1
        result.append(p._finish_node(ast.Constraint(t.value, _argument(p, op, "scalar", "a constraint value")), i))


def _layer(p, op, priority=None, required=None):
    i = p._next_non_newline_index() if priority is None else priority
    v = _argument(p, op, "layer", required)
    if v is None:
        return None
    key, end = _head(p, p._next_non_newline_index())
    props, mode = [], None
    if OPS[op] & 3 and key is not None and OPTIONS[key][1] in {"source", "properties"}:
        mode, p.pos = key, end
        if OPTIONS[key][1] == "properties":
            props = [_property(p, op), _property(p, op)]
    return p._finish_node(ast.VoltageLayer(v, mode, props, priority is not None), i) if mode or priority is not None else v


def _parameters(p, op, start):
    net = _argument(p, op, "layer", "a DVPARAMS net layer")
    low = _property(p, op)
    low_default = _argument(p, op, "scalar", "a default minimum voltage")
    high = _property(p, op)
    high_default = _argument(p, op, "scalar", "a default maximum voltage")
    sync = _property(p, op)
    bounds = [] if op == "DFM DV OVERRIDE" else _bounds(p, op)
    return p._finish_node(ast.VoltageParameters(net, low, low_default, high, high_default, sync, bounds), start)


def _option(p, op, i, key, end):
    variant = OPS[op]
    mask, shape = OPTIONS[key]
    if not mask & variant or shape in {"source", "properties"}:
        return None
    args, p.pos = [], end
    if shape == "params":
        return _parameters(p, op, i)
    if shape == "file":
        j = p._next_non_newline_index()
        if not _head(p, j)[0]:
            target = p._literal_field(path=True)
            if target is not None:
                args.append(p._finish_node(ast.StringLiteral(str(target)), j))
    elif shape == "layer" or shape == "override" and variant != 8:
        args.append(_argument(p, op, "layer", "an option layer"))
    elif shape == "shield":
        args.append(_layer(p, op, required="a shield layer"))
    elif shape == "maximum" and variant != 8:
        args.append(_maximum(p, op))
    elif shape in {"maximum", "scalar"}:
        args.append(_argument(p, op, "scalar", "an option value"))
    elif shape == "bounds":
        args = _bounds(p, op)
    return p._finish_node(ast.VoltageOption(key, args), i)


def _choice_member(p, i, op):
    key, end = _head(p, i)
    return _option(p, op, i, key, end) if key else None


def parse_voltage(p, start, op):
    variant = OPS[op]
    layers, constraints, options = [], [], []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        key, end = _head(p, i)
        if t.type == TT.PREPROCESSOR and t.value in OPENERS:
            choice = field_choice(p, i, lambda parser, j: _choice_member(parser, j, op))
            if choice is None:
                break
            options.append(choice)
        elif key:
            clause = _option(p, op, i, key, end)
            if clause is None:
                break
            options.append(clause)
        elif variant == 4 and t.type == TT.SYMBOL and t.value == ">" and not options:
            p.pos = i+1
            if not layers:
                p._field_error(f"{op} requires a layer before a priority separator", i)
            layers.append(_layer(p, op, priority=i, required="a layer after a priority separator"))
        elif variant == 1 and t.type == TT.SYMBOL and t.value in _COMPARISONS:
            constraints.extend(_bounds(p, op))
        elif not constraints and not options:
            layer = _layer(p, op)
            if layer is None:
                break
            layers.append(layer)
        else:
            break
    return ast.DRCOp(op, layers, constraints, options, **p._loc(start))


def children(node):
    if isinstance(node, ast.VoltageLayer):
        yield node.layer, "layer"
        yield node.properties, "literal"
    elif isinstance(node, ast.VoltageParameters):
        yield node.net_layer, "layer"
        yield node.min_default, "scalar"
        yield node.max_default, "scalar"
        yield node.constraints, "scalar"
        for child in (node.min_property, node.max_property, node.sync_property):
            yield child, "literal"
    else:
        layer = node.kind in {"OVERRIDE", "INVALID", "SELECTED"} or node.kind.startswith("EXCLUDE SHIELDED BY")
        yield node.arguments, "layer" if layer else "literal" if node.kind == "RDB" else "scalar"


def _validate_maximum(v, field, lookup):
    count = constant_number(field, lookup=lookup, on_error=v.error, quoted_refs=True, require_finite=True)
    if count is not None and (count <= 0 or not count.is_integer()
                              or not integral_operand(field, lookup, quoted_refs=True)):
        v.error("semantic.dv.maximum", "MAXIMUM requires a positive integer or ALL", field)


def validate_voltage(v, n, scope):
    op, inputs = n.op, n.operands
    lower, upper = {"DFM DV": (1, 2), "DFM DV INTERACT": (2, 3)}.get(op, (1, None))
    if len(inputs) < lower and op != "DFM DV":  # The generic contract checks DFM DV's minimum.
        v.error("semantic.drc.missing_operand", f"{op} requires at least {lower} input layer(s)", n)
    elif upper and len(inputs) > upper:
        v.error("semantic.dv.layer_count", "Too many input layers", inputs[upper])
    if op == "DFM DV":
        if not n.constraints:
            v.error("semantic.dv.distance", "A separation bound is required", n)
        for c in n.constraints:
            value = constant_number(c.value)
            if c.op not in {"<", "<="} or value is not None and value < 0:
                v.error("semantic.dv.distance", "Expected a nonnegative upper separation bound", c)
    guards = v.symbol_table.guards or GuardIndex([n])
    query = guards.resolve(scope.branch_path)
    if query is None:
        return
    with_source = any(isinstance(x, ast.VoltageLayer) and x.mode for x in inputs)
    if op == "DFM DV INTERACT" and inputs and isinstance(inputs[0], ast.VoltageLayer) and inputs[0].mode:
        v.error("semantic.dv.source", "The interaction marker cannot select a voltage source", inputs[0])
    def named(x):
        x = x.layer if isinstance(x, ast.VoltageLayer) else x
        return layer_name_key(x.name if isinstance(x, ast.LayerRef) else x.value if isinstance(x, ast.StringLiteral) else None)

    names = {name for x in inputs if (name := named(x)) is not None}
    supplied, reports, modes, selections = set(), set(), set(), set()
    for m, region in guarded_fields(n.modifiers, guards, query):
        if isinstance(m, ast.VoltageParameters):
            supplied.add(region)
            if op != "DFM DV OVERRIDE":
                cs = m.constraints
                lower = any(c.op in {">", ">="} for c in cs)
                upper = any(c.op in {"<", "<="} for c in cs)
                if not (len(cs) == 1 and (lower or cs[0].op == "==") or len(cs) == 2 and lower and upper):
                    v.error("semantic.dv.voltage", "Expected a lower bound, equality or a voltage range", cs[0] if cs else m)
            continue
        if not isinstance(m, ast.VoltageOption):
            continue
        k = m.kind
        if k == "RDB" and m.arguments and m.arguments[0].value:
            reports.add(region)
        if k in {"OVERRIDE", "DVLAYER", "LOCALIZE"} and op == "DFM DV ANALYZE":
            if any(compatible(r, region) for r in modes):
                v.error("semantic.dv.mode", "Specify one analysis mode", m)
            modes.add(region)
        elif k in {"CONNECTED", "NOT CONNECTED", "OVERRIDE"} and with_source:
            v.error("semantic.dv.source", "Explicit input voltage sources exclude OVERRIDE and connectivity filters", m)
        if k in {"INSIDE ALSO", "MEASURE ALL"} and len(inputs) != 2:
            v.error("semantic.dv.two_layers", f"{k} requires two inputs", m)
        if k.startswith("EXCLUDE SHIELDED BY") and isinstance(m.arguments[0], ast.VoltageLayer):
            shield = m.arguments[0]
            key = named(shield)
            if key is not None and key in names:
                v.error("semantic.dv.shield_source", "A shield that is also an input cannot override its voltage source", shield)
        if k == "MAXIMUM" and op != "DFM DV ANALYZE":
            _validate_maximum(v, m.arguments[0], scoped_lookup(v.scalar_values, scope, guards, query=region))
        if op == "DFM DV OVERRIDE" and k in {"SELECTED", "INVALID"}:
            if any(compatible(r, region) for r in selections):
                v.error("semantic.dv.mode", "Specify one override output selection", m)
            selections.add(region)
    if op in {"DFM DV", "DFM DV INTERACT", "DFM DV ANALYZE"}:
        report = op == "DFM DV ANALYZE"
        owners = reports if report else supplied
        level = 2 if query in owners else coverage(owners, query)
        if level == 0:
            v.error("semantic.drc.missing_modifier" if report else "semantic.dv.parameters",
                    "DFM DV ANALYZE requires RDB and a filename" if report else "DVPARAMS is required", n)
        elif level == 1:
            v.warning("semantic.dv.conditional_report" if report else "semantic.dv.conditional_parameters",
                      ("RDB and a filename" if report else "DVPARAMS") + " is present on only some branches", n)
