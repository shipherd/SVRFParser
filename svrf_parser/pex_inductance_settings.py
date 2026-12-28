"""PEX inductance filtering, driver input and extraction layer selection."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


FILTER = ("PEX", "INDUCTANCE", "FILTER")
DRIVER = ("PEX", "INDUCTANCE", "DRIVER", "FILE")
EXTRACT = ("PEX", "INDUCTANCE", "EXTRACT", "LAYERS")
HEADS = {FILTER, DRIVER, EXTRACT}
_MODES = {"APPROX", "OFF", "FILE", "EXCLUSIVE"}
_KEYS = _MODES | {"TAG"}


def _boundary(p, i, *, path=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and (not path or p._compact_field_end(i, path=True) == i+1) and p._field_starts_statement(i))


def _bad_field(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES:
            # A suffix that happens to be a command is still part of this name.
            while p.tokens[end+1].raw in {":", "::"} and p.tokens[end+2].type in NAME_PART_TYPES:
                end += 2
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _names(p, *, tags):
    fields = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type not in {T.IDENT, T.STRING}:
            break
        # Check qualifiers before definition lookahead can join the next row.
        end = i + 1
        while p.tokens[end].raw in {":", "::"}:
            if p.tokens[end+1].type not in NAME_PART_TYPES:
                _bad_field(p, end, "Expected a qualified name")
            end += 2
        if p._field_definition(i) or next_field_infix(p, i):
            break
        if end == i+1 and t.type == T.IDENT:
            # Full tag names can also start SOURCE or TEXT statements.
            j = p._next_non_newline_index(end)
            if tags and t.value == "TEXT" and head(p, j, {"PORT"}) and not next_field_infix(p, j):
                p.pos = j + 1
                fields.append(p._finish_node(ast.TraceName(t.raw + " " + p.tokens[j].raw), i))
                continue
            if p._field_starts_statement(i) and not (
                    tags and t.value == "SOURCE" and match_tokens(p.tokens, i) is None):
                break
            if tags and t.value in _KEYS:
                _bad_field(p, i, "Unexpected option in TAG list")
        p.pos = end
        if t.type == T.STRING and end == i+1:
            field = ast.StringLiteral(t.value)
        elif tags:
            field = ast.TraceName("".join(token.raw for token in p.tokens[i:end]))
        else:
            name = name_from_span(p.tokens, i, end)
            field = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        fields.append(p._finish_node(field, i))
    return fields


def _filter(p, i):
    if not head(p, i, _MODES):
        _bad_field(p, i, "Expected an inductance filter mode")
    mode = p.tokens[i].value
    p.pos = i + 1
    args = [p._finish_node(ast.GeometryOption(mode, []), i)]
    j = p._next_non_newline_index()
    if mode == "FILE" and head(p, j, {"TAG"}) and not next_field_infix(p, j):
        p.pos = j + 1
        tags = _names(p, tags=True)
        if not tags:
            _bad_field(p, p._next_non_newline_index(), "Expected a name after TAG")
        args.append(p._finish_node(ast.GeometryOption("TAG", tags), j))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    kind = tuple(words)
    i = p._next_non_newline_index()
    args = []
    if kind == EXTRACT:
        args = _names(p, tags=False)
    elif not _boundary(p, i, path=kind == DRIVER):
        if kind == FILTER:
            args = _filter(p, i)
        else:
            value = p._literal_field(path=True)
            if value is None:
                _bad_field(p, i, "Expected a driver filename")
            name = ast.StringLiteral(str(value)) if p.tokens[i].type == T.STRING else ast.TraceName(value)
            args.append(p._finish_node(name, i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad_field(p, i, "Unexpected field in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    args = node.arguments
    if not args:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    kind = tuple(node.keywords)
    if kind == FILTER:
        args = args[-1].arguments
    for field in args:
        name = field.value if isinstance(field, ast.StringLiteral) else field.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", field)
        elif kind == EXTRACT:
            v._warn_unknown_layer("semantic.reference.undefined", name, field, scope, named=True)


def finish(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != EXTRACT or not node.arguments:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.pex.duplicate_inductance_layers", "Repeated PEX INDUCTANCE EXTRACT LAYERS", node)
        seen.add(region)
