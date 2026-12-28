"""The DENSITY option grammar, also used by option-only DMACRO bodies."""

from sys import float_info
from typing import NamedTuple

from . import ast
from . import measurement_fields as measure
from .macro_arguments import MacroConditions, _bind as bind_macro_argument
from .measurement_formula import MATH, brackets
from .name_syntax import ascii_name_key, layer_operand_key, name_from_span
from .preprocessor_guards import coverage, intersection
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as TT


_GRID = frozenset({"WINDOW", "STEP"})
_REPORT = frozenset({"PRINT", "RDB"})
_FLAGS = frozenset({"TRUNCATE", "BACKUP", "IGNORE", "WRAP", "INTERSECTING",
                    "RELATIVE", "ABSOLUTE", "EXTENDED"})
_BOUNDS = frozenset({"GRADIENT", "MAGNITUDE", "COMBINE"})
_SCALAR = frozenset({"CENTERED", "CENTERS", "MAG", "MAXIMUM"})
_OPTIONAL = frozenset({"CORNER", "BY EXTENT"})
_BY = frozenset({"EXTENT", "POLYGON", "RECTANGLE"})
_CALL = frozenset({"CMACRO", "FMACRO"})
_HEADS = _GRID | _REPORT | _FLAGS | _BOUNDS | _SCALAR | {"INSIDE", "BY", "CORNER"} | _CALL
_FRAGMENT_START = _HEADS - _CALL - _REPORT - {"WRAP", "BY", "MAG", "MAXIMUM", "EXTENDED"}
CONVOLVE = "DENSITY CONVOLVE"
_CONVOLVE_HEADS = _HEADS | {"FILE"}
_CONVOLVE_OPTIONS = {"WINDOW", "INSIDE OF EXTENT", "INSIDE OF LAYER", "INSIDE OF", "PRINT",
                     "TRUNCATE", "WRAP", "GRADIENT", "RELATIVE", "ABSOLUTE", "CORNER"}


def _head(p, i):
    if not measure.head(p, i, _HEADS) or p._macro_definition_boundary(i):
        return None
    return p.tokens[i].value


def _word(p, i, words):
    t = p.tokens[i]
    return t.value if t.type == TT.IDENT and t.value in words and not p._field_definition(i) else None


def _at_option(p, i):
    word = _head(p, i)
    if word == "INSIDE":
        return bool(_word(p, p._next_non_newline_index(i+1), {"OF"}))
    if word == "BY":
        return bool(_word(p, p._next_non_newline_index(i+1), _BY))
    return word is not None and word not in _CALL


def _macro_kind(p, i):
    j = p._macro_callee_at(i+1)
    if j is None:
        return None
    end = p._segmenter.scan_name_end(j)
    if end is None:
        return None
    key = ascii_name_key(name_from_span(p.tokens, j, end))
    return p._macro_signatures.get(key, (None, None))[1]


def macro_shape(statements, signatures):
    """A syntax hint for an already parsed DMACRO, not macro evaluation."""
    options = unknown = False
    todo = list(statements)
    while todo:
        n = todo.pop()
        if isinstance(n, ast.DensityOptions):
            options = True
            todo.extend(m for m in n.modifiers if isinstance(m, ast.MacroCall))
        elif isinstance(n, ast.MacroCall):
            kind = signatures.get(ascii_name_key(n.name), (None, None))[1]
            if kind is False:
                return False
            options |= kind is True
            unknown |= kind is None
        elif isinstance(n, ast.IfDef):
            todo.extend(n.then_body)
            todo.extend(n.else_body)
        elif isinstance(n, ast.EncryptedBlock) and n.parse_status == "plaintext":
            todo.extend(n.body)
        else:
            return False
    return True if options and not unknown else None


def take_option(p, *, allow_macro=False, fragment=False):
    i = p._next_non_newline_index()
    if not fragment and p.tokens[i].raw == "[":
        return brackets(p, i, allow_empty=True)
    word = _head(p, i)
    if allow_macro and word in _CALL and p._macro_callee_at(i+1) is not None:
        kind = _macro_kind(p, i)
        prev = p._segmenter.previous_non_newline_index(p.pos-1)
        adjacent = prev >= 0 and p.tokens[prev].end_line == p.tokens[i].line
        if kind is True or kind is None and adjacent:
            p.pos = i
            return p._finish_node(p._parse_macro_invocation(inline=True, stop_words=_HEADS), i)
    elif _at_option(p, i):
        p.pos = i
        return parse_field(p)
    return None


def parse_fragment(p):
    start = p.pos
    word = _head(p, start)
    if word not in _FRAGMENT_START or not _at_option(p, start):
        return None
    i = p._next_non_newline_index(start+1)
    if word in _GRID | _SCALAR and not _dimension_at(p, i):
        return None
    if word in _BOUNDS and p.tokens[i].raw not in _COMPARISONS:
        return None
    options = [parse_field(p)]
    while (option := take_option(p, allow_macro=True, fragment=True)) is not None:
        options.append(option)
    return p._finish_node(ast.DensityOptions(options), start)


def _dimension_at(p, i, heads=_HEADS):
    t = p.tokens[i]
    return ((t.type in {TT.NUMBER, TT.IDENT, TT.STRING} or
             t.type == TT.SYMBOL and t.value in {"(", "$", "+", "-"})
            and not p._macro_definition_boundary(i)
            and not (t.type == TT.IDENT and (t.value in heads or p._field_starts_statement(i))))


_COMPARISONS = PARSER_SPEC.table("comparison_symbols")


def parse_field(p, heads=_HEADS):
    start = p.pos
    kind = p._advance().value
    if kind in _REPORT:
        only = p._take_field_token(TT.IDENT, "ONLY")
        filename = p._literal_field("FILE" if "FILE" in heads else None, path=True)
        if filename is None:
            p._field_error(f"DENSITY {kind} requires a filename")
        return p._finish_node(ast.DensityReport(kind, only, filename), start)

    values = []
    if kind in _GRID:
        for _ in range(2):
            i = p._next_non_newline_index()
            if not _dimension_at(p, i, heads):
                break
            p.pos = i
            values.append(p._parse_expression(35, context="scalar"))
        if not values:
            p._field_error(f"DENSITY {kind} requires a dimension")
        node = ast.DensityDimensions(kind, values)
    else:
        if kind == "INSIDE":
            p._take_field_token(TT.IDENT, "OF")
            i = p._next_non_newline_index()
            last = _word(p, i, {"LAYER", "EXTENT"})
            kind = "INSIDE OF"
            if last:
                p.pos = i+1
                kind += " " + last
                if last == "LAYER":
                    values.append(measure.argument(p, heads, kind, "a layer", layer=True, keep_next=True))
            else:
                values.extend(measure.window_coordinates(p, heads))
        elif kind == "BY":
            p._skip_newlines()
            kind += " " + p._advance().value
        if kind in _BOUNDS:
            values.extend(measure.bounds(p, heads, "DENSITY "+kind, keep_next=True))
            if not values:
                p._field_error("DENSITY "+kind+" requires a constraint")
        elif kind in _SCALAR | _OPTIONAL:
            if value := measure.argument(p, heads, "DENSITY "+kind, "a value",
                                         optional=kind in _OPTIONAL, keep_next=True):
                values.append(value)
        node = ast.GeometryOption(kind, values)
    return p._finish_node(node, start)


def _convolve_file(p, start):
    p.pos = start+1
    i = p._next_non_newline_index()
    if p.tokens[i].raw != "[":
        name = None if measure.head(p, i, _CONVOLVE_HEADS) else p._literal_field(path=False)
        if not name:
            p._field_error("DENSITY CONVOLVE FILE requires a parameter block", i)
        return p._finish_node(ast.DensityFile(parameter_block=name), start)

    # The parameter language can itself contain SVRF and nested brackets.
    depth = 1
    j = i+1
    while j < p.length and p.tokens[j].type != TT.EOF:
        t = p.tokens[j]
        if t.raw == "[":
            depth += 1
        elif t.raw == "]":
            depth -= 1
            if not depth:
                break
        j += 1
    if depth:
        p._field_error("Unterminated DENSITY CONVOLVE FILE block", i)
    first = p._next_non_newline_index(i+1)
    last = p._segmenter.previous_non_newline_index(j-1)
    p.pos = j+1
    if first == j or p.tokens[first].line == p.tokens[i].line or p.tokens[last].end_line == p.tokens[j].line:
        p._field_error("Convolution parameters require lines between the brackets", i)
    return p._finish_node(ast.DensityFile(inline_text=p._verbatim_tokens(i, j+1)), start)


def parse_convolve(p, loc):
    inputs = [measure.argument(p, _CONVOLVE_HEADS, CONVOLVE, "an input layer", layer=True, keep_next=True)]
    bounds, options = [], []
    while True:
        i = p._next_non_newline_index()
        if measure.head(p, i, {"FILE"}):
            options.append(_convolve_file(p, i))
        elif p.tokens[i].raw == "[":
            options.append(brackets(p, i, allow_empty=True))
        elif p.tokens[i].raw in _COMPARISONS:
            bounds.extend(measure.bounds(p, _CONVOLVE_HEADS, CONVOLVE, numeric=True, keep_next=True))
        elif _at_option(p, i):
            p.pos = i
            options.append(parse_field(p, _CONVOLVE_HEADS))
        elif not bounds and not options:
            marker = measure.argument(p, _CONVOLVE_HEADS, CONVOLVE, None, layer=True, optional=True, keep_next=True)
            if marker is None:
                break
            inputs.append(marker)
        else:
            break
    if not bounds:
        p._field_error("DENSITY CONVOLVE requires a constraint")
    return ast.DRCOp(CONVOLVE, inputs, bounds, options, **loc)


class _Fields(NamedTuple):
    node: object
    binding: object
    previous: object


class _Binding(NamedTuple):
    definition: object
    args: dict
    layers: dict
    origin: object
    parent: object


class _Stream(NamedTuple):
    nodes: list
    index: int
    binding: object
    parent: object


def _layer_argument(layer, binding):
    # A literal forwarded by a nested call has a different diagnostic origin.
    if binding and isinstance(layer, ast.LayerRef):
        return binding.layers.get(ascii_name_key(layer.name), layer)
    return layer


def _field_number(expr, binding, prior):
    if binding is None:
        return constant_number(expr, lookup=prior), expr
    origins = set()

    def lookup(ref):
        actual = binding.args.get(ascii_name_key(ref.name))
        if actual is not None:
            origins.add(actual[2])
            return actual[1]
        return None

    value = constant_number(expr, lookup=lookup)
    return value, next(iter(origins)) if len(origins) == 1 else binding.origin


def _formula_areas(validator, node, in_macro):
    formulas = [m for m in node.modifiers if isinstance(m, ast.BracketExpr)]
    if not formulas:
        return {}
    convolve = node.op == CONVOLVE
    # An optional convolution marker is not a second density input.
    inputs = {layer_operand_key(v) for v in (node.operands[:1] if convolve else node.operands)}
    split = any(isinstance(m, (ast.OperationClause, ast.IfDef, ast.IfExpr)) for m in node.modifiers)
    known = bool(inputs) and None not in inputs and not in_macro and not split
    areas = {}
    for index, formula in enumerate(formulas):
        if index or not formula.items:
            validator.error("semantic.density.formula", "Expected at most one nonempty DENSITY formula", formula)
        for call in formula.walk():
            if convolve and isinstance(call, ast.BinaryOp) and call.op not in {"+", "-", "*", "/"}:
                validator.error("semantic.density.operator", "Operator is not defined for DENSITY CONVOLVE", call)
            if not isinstance(call, ast.FuncCall):
                continue
            arity = len(call.args)
            if call.name != "AREA" and (convolve or call.name not in MATH):
                validator.error("semantic.density.function", "Unknown DENSITY function", call)
            elif (arity > 1 if call.name == "AREA" else arity != (2 if call.name in {"MIN", "MAX"} else 1)):
                validator.error("semantic.density.arity", "Incorrect number of arguments to DENSITY function", call)
            elif call.name == "AREA" and arity:
                arg = call.args[0]
                key = layer_operand_key(arg)
                if (not isinstance(arg, (ast.LayerRef, ast.StringLiteral, ast.NumberLiteral))
                        or known and key is not None and key not in inputs):
                    validator.error("semantic.density.input", "AREA requires a DENSITY input layer", arg)
                elif key is not None:
                    areas.setdefault(key, []).append(arg)
    return areas


def _check_fields(fields, error, family, complete=True, areas=None, prior=None):
    grids, reports, options = {}, {}, {}
    for m, binding in fields:
        site = binding.origin if binding else m
        if isinstance(m, ast.DensityReport):
            other = reports.get("PRINT" if m.kind == "RDB" else "RDB")
            if other and (other.only or m.only):
                error("semantic.density.output", "PRINT and RDB cannot be combined with ONLY", site)
            reports[m.kind] = m
        elif isinstance(m, ast.DensityDimensions):
            values = [_field_number(v, binding, prior) for v in m.values]
            for value, arg in values:
                if value is not None and value <= 0:
                    error(f"semantic.{family}.dimension", "Grid dimensions must be positive", arg)
            grids[m.kind] = site, values
        elif family == "density" and isinstance(m, ast.GeometryOption):
            options[m.kind] = site
            if areas and m.kind == "INSIDE OF LAYER" and m.arguments:
                layer = _layer_argument(m.arguments[0], binding)
                for arg in areas.get(layer_operand_key(layer), ()):
                    error("semantic.density.input", "AREA cannot use the INSIDE OF LAYER boundary", arg)
    if family == "density":
        _check_dependencies(options, reports, complete, error)
    if "STEP" not in grids or not complete:
        return
    step, steps = grids["STEP"]
    if "WINDOW" not in grids:
        error(f"semantic.{family}.window", "STEP requires WINDOW", step)
        return
    windows = grids["WINDOW"][1]
    flagged = set()
    for axis in range(2):
        ix = min(axis, len(steps)-1)
        w, (s, arg) = windows[min(axis, len(windows)-1)][0], steps[ix]
        if w is None or s is None or w <= 0 or s <= 0 or ix in flagged:
            continue
        q = w/s
        if q < 2**52:
            nearest = round(q)
            if nearest < 1 or abs(q-nearest) > 8*float_info.epsilon*max(q, 1):
                error(f"semantic.{family}.step", "STEP must evenly divide WINDOW on each axis", arg)
                flagged.add(ix)


def _check_dependencies(options, reports, complete, error):
    for key, providers in (
        ("CORNER", {"GRADIENT"}), ("INTERSECTING", {"INSIDE OF LAYER"}),
        ("CENTERED", {"INSIDE OF LAYER"}), ("BY EXTENT", {"INSIDE OF LAYER"}),
        ("BY POLYGON", {"INSIDE OF LAYER"}), ("BY RECTANGLE", {"INSIDE OF LAYER"}),
        ("EXTENDED", {"BY RECTANGLE"}), ("MAG", {"RDB"}), ("MAXIMUM", {"RDB"}), ("COMBINE", {"RDB"}),
        ("RELATIVE", {"GRADIENT", "MAGNITUDE", "COMBINE"}),
        ("ABSOLUTE", {"GRADIENT", "MAGNITUDE", "COMBINE"}),
    ):
        if complete and key in options and not providers.intersection(options.keys() | reports.keys()):
            error("semantic.density.option_dependency", key+" requires "+" or ".join(sorted(providers)), options[key])
    for key, exclusions in (
        ("COMBINE", {"GRADIENT", "MAGNITUDE", "CENTERS", "BY POLYGON", "BY RECTANGLE"}),
        ("MAXIMUM", {"COMBINE", "MAGNITUDE"}),
    ):
        if key in options and exclusions.intersection(options):
            error("semantic.density.option_conflict", key+" is incompatible with another DENSITY option", options[key])


def _convolve_fields(validator, node):
    if len(node.operands) > 2:
        validator.error("semantic.density.layers", "Expected one input layer and at most one marker", node.operands[2])
    seen = False
    boundary = None
    for m in node.modifiers:
        if isinstance(m, ast.DensityFile):
            if seen:
                validator.error("semantic.density.file", "DENSITY CONVOLVE accepts only one FILE", m)
            seen = True
        elif isinstance(m, (ast.DensityDimensions, ast.DensityReport, ast.GeometryOption)):
            if m.kind not in _CONVOLVE_OPTIONS:
                validator.error("semantic.density.option", "Option is not defined for DENSITY CONVOLVE", m)
                continue
            if m.kind in {"TRUNCATE", "WRAP"}:
                if boundary is None:
                    boundary = m.kind
                elif boundary != m.kind:
                    validator.error("semantic.density.option_conflict", "TRUNCATE and WRAP are mutually exclusive", m)
            if isinstance(m, ast.DensityDimensions) and len(m.values) > 1:
                validator.error("semantic.density.axes", "DENSITY CONVOLVE requires a square WINDOW", m.values[1])
            yield m, None
    if not seen:
        validator.error("semantic.density.file", "DENSITY CONVOLVE requires FILE", node)


def validate_fields(validator, node, scope):
    areas = _formula_areas(validator, node, scope.macro_owner is not None)
    prior = scoped_lookup(validator.scalar_values, scope, validator.symbol_table.guards)
    if node.op == CONVOLVE:
        _check_fields(_convolve_fields(validator, node), validator.error, "density", areas=areas, prior=prior)
        validator.litho.convolve(node, scope)
    elif any(isinstance(m, ast.MacroCall) for m in node.modifiers):
        validator.density_calls.append((node, scope.branch_path, areas))
    else:
        _check_fields(((m, None) for m in node.modifiers), validator.error, "density", areas=areas, prior=prior)


def validate_cog_fields(validator, node):
    _check_fields(((m, None) for m in node.modifiers), validator.error, "cog")


def finish_macro_fields(validator, statements):
    if not validator.density_calls:
        return
    conditions = MacroConditions(statements, validator.symbol_table)
    root = conditions.guards.root
    enabled = [r for e in validator.fmacro_enable_paths if (r := conditions.join(root, e, {})) is not None]
    for node, path, areas in validator.density_calls:
        query = conditions.join(root, path, {})
        if query is not None:
            _validate_macro_fields(validator, node, conditions, query, enabled, areas)


def _validate_macro_fields(validator, node, conditions, query, enabled, areas):
    """Walk known option fragments only, leaving declarations and calls in the AST."""
    table, root = validator.symbol_table, conditions.guards.root
    pending = [(_Stream(node.modifiers, 0, None, None), query, None, True)]
    findings = {}
    budget = 16384
    while pending:
        stream, region, fields, complete = pending.pop()
        if stream is None:
            ordered = []
            while fields is not None:
                ordered.append((fields.node, fields.binding))
                fields = fields.previous

            def report(code, message, site):
                findings.setdefault((code, message, site), set()).add(region)

            _check_fields(reversed(ordered), report, "density", complete, areas)
            continue
        if budget == 0:
            validator.warning("semantic.density.macro_limit", "DENSITY option macro check exceeded its work limit", node)
            break
        budget -= 1
        if stream.index == len(stream.nodes):
            pending.append((stream.parent, region, fields, complete))
            continue
        item = stream.nodes[stream.index]
        bind = stream.binding
        rest = stream._replace(index=stream.index+1)
        if isinstance(item, ast.DensityOptions):
            rest = _Stream(item.modifiers, 0, bind, rest)
        elif isinstance(item, ast.IfDef) and bind is not None:
            for side, body in ((False, item.else_body), (True, item.then_body)):
                if (arm := conditions.arm(region, item, side, bind.args)) is not None:
                    pending.append((_Stream(body, 0, bind, rest), arm, fields, complete))
            continue
        elif isinstance(item, ast.EncryptedBlock) and item.parse_status == "plaintext" and bind is not None:
            rest = _Stream(item.body, 0, bind, rest)
        elif isinstance(item, ast.MacroCall):
            bound = bind.args if bind else {}
            origin = bind.origin if bind else item
            valid = True

            def invalid(*args):
                nonlocal valid
                valid = False  # General macro validation owns those diagnostics.

            args = [bind_macro_argument(a, bound, bind.origin if bind else None, invalid) for a in item.arguments]
            supplied = []
            if valid and all(a is not None for a in args):
                for declaration, d in table.macro_definitions.get(ascii_name_key(item.name), ()):
                    active = bind
                    while active is not None and active.definition is not d:
                        active = active.parent
                    if active is not None or len(args) != len(d.params):
                        continue
                    env = {ascii_name_key(p): a for p, a in zip(d.params, args)}
                    base = conditions.join(root, declaration, {})
                    if len(env) != len(args) or base is None or (target := intersection(region, base)) is None:
                        continue
                    regions = [target]
                    if item.kind == "FMACRO":
                        regions = [part for e in enabled if (part := intersection(target, e)) is not None]
                    layers = {key: _layer_argument(arg, bind) for key, arg in zip(env, item.arguments)} if areas else {}
                    instance = _Binding(d, env, layers, origin, bind)
                    for part in regions:
                        supplied.append(part)
                        pending.append((_Stream(d.body, 0, instance, rest), part, fields, complete))
            if coverage(supplied, region) == 2:
                continue
            complete = False
        elif isinstance(item, (ast.DensityDimensions, ast.DensityReport, ast.GeometryOption)):
            fields = _Fields(item, bind, fields)
        elif bind:
            complete = False
        pending.append((rest, region, fields, complete))
    for (code, message, site), regions in findings.items():
        report = validator.error if coverage(regions, query) == 2 else validator.warning
        report(code, message, site)
