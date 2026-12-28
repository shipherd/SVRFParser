"""Required PEX mappings, DEF layer pairs and layer replacement."""

from . import ast, pex_exception, pex_layer_map
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span, spelled_name
from .preprocessor_guards import compatible, configuration_rows, coverage
from .tokens import TokenType as T


REQUIRED = ("PEX", "MAP", "REQUIRED")
REPLACE = ("PEX", "REPLACE")
REPLACE_VIANAME = (*REPLACE, "VIANAME")
DEF_MAP = ("PEX", "DEF", "MAP")
HEADS = {REQUIRED, REPLACE, REPLACE_VIANAME, DEF_MAP}
_INSIDE = {"INSIDE"}


def _boundary(p, i, *, final_name=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    # Recover a misplaced flag with this row, but keep a following operation.
    if head(p, i, _INSIDE):
        return head(p, p._next_non_newline_index(i+1), {"CELL", "EDGE"}) or next_field_infix(p, i)
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    if not next_field_infix(p, i):
        return False
    # The final operand can be followed by a complete prefix operation.
    if final_name:
        op = atom_end(p, i)
        right = atom_end(p, p._next_non_newline_index(op+1))
        if (p._field_starts_statement(op) and right is not None
                and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _issue(p, i, command):
    end = i
    while p.tokens[end].type != T.NEWLINE and not _boundary(p, end):
        if p.tokens[end].raw == "[":
            p.pos = end
            reject_bracket_field(p, "A layer name in " + command)
        end += 1
    t = p.tokens[i]
    raise ParseError("Invalid layer name or field count in " + command, t.line, t.col, t,
                     recovery_end=end, recovery_limit=end)


def _name(p, command, external=False, *, final_name=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, command)
    # Check a dangling qualifier before definition lookahead can attach
    # the following row's assignment or rule to it.
    end = i + 1
    while p.tokens[end].raw in {":", "::"}:
        if p.tokens[end+1].type not in NAME_PART_TYPES:
            _issue(p, end, command)
        end += 2
    if head(p, i, _INSIDE) or _boundary(p, i, final_name=final_name):
        _issue(p, i, command)
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        arg = ast.StringLiteral(t.value)
    elif external:
        arg = ast.TraceName("".join(token.raw for token in p.tokens[i:end]))
    else:
        name = name_from_span(p.tokens, i, end)
        arg = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    return p._finish_node(arg, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    kind = tuple(words)
    args = []
    i = p._next_non_newline_index()
    if kind == REPLACE and head(p, i, _INSIDE):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("INSIDE", []), i))
        i = p._next_non_newline_index()
        if head(p, i, {"VIANAME"}):
            _issue(p, i, command)
    args.append(_name(p, command, kind == DEF_MAP))
    if kind != REQUIRED:
        args.append(_name(p, command, final_name=True))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, command)
    return ast.Directive(words, args, **p._loc(start))


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def fields(node):
    for i, arg in enumerate(node.arguments):
        literal = isinstance(arg, ast.GeometryOption) or i == 0 and tuple(node.keywords) == DEF_MAP
        yield ("literal" if literal else "layer"), arg


def validate(v, node, scope):
    for role, arg in fields(node):
        if isinstance(arg, ast.GeometryOption):
            continue
        name = _text(arg)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)


def finish(v, statements):
    """Check deck-wide relationships after forward declarations are available."""
    defs, targets = {}, {}
    mapped, vias, conductors, connected, physical = {}, {}, {}, {}, {}
    ignored, warnings = set(), set()
    uses = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, ast.Connect) and not node.soft:
            for table, names in ((conductors, node.layers), (vias, (node.via_layer,))):
                for name in names:
                    if name:
                        key = ascii_name_key(name)
                        table.setdefault(key, set()).add(region)
                        connected.setdefault(key, set()).add(region)
                        physical.setdefault(key, set()).add(region)
            continue
        if not isinstance(node, ast.Directive):
            continue
        head, args = tuple(node.keywords), node.arguments
        if head == DEF_MAP and certain:
            for arg, table, name, code in (
                (args[0], defs, _text(args[0]), "duplicate_def_layer"),
                (args[1], targets, ascii_name_key(_text(args[1])), "duplicate_svrf_layer"),
            ):
                if not name:
                    continue
                owners = table.setdefault(name, set())
                if any(compatible(owner, region) for owner in owners):
                    v.error("semantic.pex." + code, "Layer already mapped by PEX DEF MAP", arg)
                owners.add(region)
        elif head == ("PEX", "MAP"):
            for role, arg in pex_layer_map.fields(node):
                if role == "layer":
                    mapped.setdefault(ascii_name_key(_text(arg)), set()).add(region)
        elif head == pex_exception.HEAD and certain:
            level = pex_exception.setting(v, node, "LVS_REQUIRED_MODEL_LAYER")
            if level == 0:
                ignored.add(region)
            elif level == 1:
                warnings.add(region)
        elif head == ("LVS", "DB", "CONNECTIVITY", "LAYER"):
            for arg in args:
                physical.setdefault(ascii_name_key(_text(arg)), set()).add(region)
        elif head == REQUIRED:
            uses.append((args[0], region, mapped, "required_mapping", "Expected a physical layer in PEX MAP"))
        elif head in (REPLACE, REPLACE_VIANAME):
            if head == REPLACE_VIANAME:
                uses.append((args[0], region, vias, "via_layer", "Expected a via used by CONNECT BY"))
            elif isinstance(args[0], ast.GeometryOption):
                uses.append((args[1], region, conductors, "conductor_layer", "Expected a CONNECT conductor for INSIDE"))
            else:
                uses.append((args[0], region, connected, "lvs_layer", "Expected a conductor or via used by CONNECT"))
            uses.append((args[-1], region, physical, "physical_layer",
                         "Expected a CONNECT or LVS DB CONNECTIVITY LAYER input"))
    for arg, region, table, code, message in uses:
        name = _text(arg)
        if not name:
            continue
        providers = table.get(ascii_name_key(name), set())
        if table is mapped:
            providers = providers | ignored
        level = coverage(providers, region)
        if level < 2:
            warn = level or table is mapped and coverage(warnings, region)
            (v.warning if warn else v.error)("semantic.pex." + code, message, arg)
