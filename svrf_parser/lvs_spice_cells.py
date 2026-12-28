"""SPICE subcircuit exclusions and MOS source/drain property pairs."""

from . import ast, lvs_devices
from .command_dictionary import match_selector_command, match_tokens
from .exceptions import ParseError
from .lexer import Lexer
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span
from .preprocessor_guards import coverage
from .rule_groups import closed_string
from .tokens import TokenType as T

CELL = ("LVS", "SPICE", "EXCLUDE", "CELL")
CELLS = ("LVS", "SPICE", "EXCLUDE", "CELLS")
MOS = ("LVS", "MOS", "SWAPPABLE", "PROPERTIES")
HEADS = {CELL, CELLS, MOS}
_SIDES = {"LAYOUT", "SOURCE"}
_INVALID = "semantic.directive.invalid_value"


def _qualified(p, i):
    return p.tokens[p._next_non_newline_index(i+1)].raw in {":", "::"}


def _side(p, i, *, selecting=False):
    if not head(p, i, _SIDES) or _qualified(p, i):
        return None
    # A qualified name or a new definition cannot complete a command head.
    command = (match_selector_command if selecting else match_tokens)(p.tokens, i)
    if command and command[1] > i+1:
        second = p._next_non_newline_index(i+1)
        if not _qualified(p, second) and not p._field_definition(second):
            return None
    return p.tokens[i].value


def _postfix(p, op, *, can_be_name=True):
    # A comparison or an option in place of a layer requires a preceding input.
    if op is None or p.tokens[op].type != T.IDENT or _qualified(p, op) or p._field_definition(op):
        return False
    word = p.tokens[op].value
    kind, _, end = p._segmenter.expression_head(op)
    j = p._next_non_newline_index(end if kind else op+1)
    if word == "HOLES" and head(p, j, {"INNER", "EMPTY", "SINGULAR"}):
        return True
    if word in {"COPY", "DONUT", "HOLES"}:
        return (not p._segmenter.can_start_expression_token(p.tokens[j]) or p._field_definition(j)
                or j > op+1 and (p._starts_line_statement_at(j) or p._segmenter.starts_operation_at(j)))
    if kind in {"selection", "width"} or word in {"ANGLE", "AND"}:
        return p.tokens[j].raw in p._segmenter.config.comparison_symbols
    if word == "SIZE":
        return head(p, j, {"BY"})
    # Prefer a complete NET prefix only if the prior input can still be a name.
    if kind == "net_names" and p.tokens[j].type in {T.STRING, T.IDENT}:
        if not can_be_name:
            return True
        end = atom_end(p, j)
        if end is None:
            return False
        end = p._next_non_newline_index(end)
        return (p.tokens[end].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
                or p.tokens[end].raw == "}" or p._field_definition(end) or p._field_starts_statement(end))
    return False


def _name_end(p, i, *, guard=False):
    while p.tokens[sep := p._next_non_newline_index(i+1)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            return sep if guard else i+1
        # A trailing separator must not pull a separate statement into the name.
        if (guard and p.tokens[sep].end_offset != p.tokens[part].offset
                and (p.tokens[i].end_offset == p.tokens[sep].offset or part != sep+1)
                and _name_boundary(p, part, atom_end(p, part))):
            return sep
        i = part
    return i+1


def _prefix_operation(p, op):
    if not p._field_starts_statement(op):
        return False
    kind, words, end = p._segmenter.expression_head(op)
    left = p._next_non_newline_index(end if kind else op+1)
    # NOT AND/OR/XOR are not single expression heads. Count both words.
    if p.tokens[op].value == "NOT" and head(p, left, p._segmenter.config.prefix_boolean_ops):
        left = p._next_non_newline_index(left+1)
    if p.tokens[left].type == T.IDENT and not _qualified(p, left) and p._field_starts_statement(left):
        return False
    right = atom_end(p, left)
    if right is None:
        return False
    comparison = p.tokens[p._next_non_newline_index(right)].raw in p._segmenter.config.comparison_symbols
    if words == ("NOT", "DONUT"):
        return True  # The constraint is optional.
    if kind in {"selection", "width"} or words == ("NOT", "ANGLE"):
        return comparison
    if p.tokens[op].value == "AND" and comparison:
        return True
    # Compound binary heads can wrap between their two required inputs.
    if kind in {"negative", "edge", "with"} and p.tokens[right].type == T.NEWLINE:
        right = p._next_non_newline_index(right)
        if p._segmenter.starts_infix_line(right):
            return False
    return (atom_end(p, right) is not None and not head(p, right, p._segmenter.config.modifier_starters)
            and not p._field_definition(right) and (_qualified(p, right) or not p._field_starts_statement(right)))


def _name_boundary(p, i, end, *, full=False):
    if p._field_definition(i) or _postfix(p, end, can_be_name=not full and p.tokens[i].type != T.NUMBER):
        return True
    if next_field_infix(p, i) and not _prefix_operation(p, end):
        return True
    # A qualified name can begin with a statement keyword.
    return (p.tokens[i].type == T.IDENT and not _qualified(p, i)
            and p._field_starts_statement(i) and not _side(p, i))


def _boundary(p, i, *, measures=False, full=False):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING, T.NUMBER, T.SYMBOL} or t.raw in {"{", "}"}:
        return True
    if t.raw == "(":
        op = atom_end(p, i)
        if measures and _postfix(p, op, can_be_name=False):
            return True
        if op is None or not head(p, op, p._segmenter.config.infix_words | {"NOT"}):
            return False
        rhs = p._next_non_newline_index(op+1)
        return p._segmenter.can_start_expression_token(p.tokens[rhs]) and not p._field_definition(rhs)
    if t.type not in NAME_PART_TYPES:
        return False
    end = _name_end(p, i, guard=True)
    if p.tokens[end].raw in {":", "::"}:
        return False
    return _name_boundary(p, i, end, full=full)


def _error(p, i, message):
    # Wrapped list fields belong to the error, but LAYOUT PATH etc. do not.
    end = i
    while not _boundary(p, end, measures=True):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end+1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end, guard=True)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, end=None):
    t = p.tokens[i]
    p.pos = _name_end(p, i) if end is None else end
    if t.type == T.STRING and p.pos == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    # TraceName prints verbatim, including quotes on individual name parts.
    text = "".join(k.raw for k in p.tokens[i:p.pos] if k.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(text), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    mos = tuple(words) == MOS
    args = []
    if not mos:
        for side in ("LAYOUT", "SOURCE"):
            i = p._next_non_newline_index()
            if _side(p, i, selecting=True) == side:
                p.pos = i + 1
                args.append(lvs_devices._option(p, i, side))
    first = len(args)
    while True:
        full = mos and len(args) == 2
        i = p._next_non_newline_index()
        if _boundary(p, i, measures=True, full=full):
            break
        if _side(p, i) or full:
            _error(p, i, "Unexpected field in " + " ".join(words))
        if p.tokens[i].type not in {T.IDENT, T.STRING}:
            _error(p, i, "Expected a name in " + " ".join(words))
        stop = _name_end(p, i, guard=True)
        if p.tokens[stop].raw in {":", "::"}:
            _error(p, stop, "Incomplete qualified name in " + " ".join(words))
        line_ended = False
        for j in range(i, stop):
            if p.tokens[j].type == T.IDENT and p.tokens[j].raw.endswith("?"):
                _error(p, j, "Quote names containing ? in " + " ".join(words))
            if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
                line_ended = True
        if line_ended:
            # An open quote printed inline would absorb the next field.
            p.pos = stop
            value = name_from_span(p.tokens, i, stop, preserve_case=True)
            args.append(p._finish_node(ast.StringLiteral(value), i))
        else:
            args.append(_name(p, i, stop))
    if not mos and len(args) == first:
        _error(p, i, "Expected a subcircuit name in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _property_name(field):
    if isinstance(field, ast.StringLiteral):
        return field.value
    if '"' not in field.name and "'" not in field.name:
        return field.name
    # Compare decoded parts without changing the spelling used by TraceName.
    tokens = Lexer(field.source_text or field.name, _svrf_only=True).tokens()
    return name_from_span(tokens, 0, len(tokens)-1, preserve_case=True)


def validate(v, node, scope):
    args = node.arguments
    if tuple(node.keywords) != MOS:
        for arg in args:
            if isinstance(arg, ast.StringLiteral) and not arg.value:
                v.error(_INVALID, "Expected a nonempty subcircuit name", arg)
        return

    if len(args) < 2:
        v.error("semantic.directive.missing_argument", "LVS MOS SWAPPABLE PROPERTIES requires at least 2 argument(s)", node)
        return
    pair = []
    for field in args:
        name = _property_name(field)
        if not name or not (name[0].isascii() and name[0].isalpha()):
            v.error(_INVALID, "Expected a property name starting with a letter", field)
            return
        pair.append(ascii_name_key(name))
    if scope.lexical_owners:
        return
    region = v.symbol_table.guards.resolve(scope.branch_path)
    if region is None:
        return
    if not hasattr(v, "_lvs_mos_pairs"):
        v._lvs_mos_pairs = {}
    owners = v._lvs_mos_pairs.setdefault(tuple(pair), set())
    level = coverage(owners, region)
    if level:
        report = v.error if level == 2 else v.warning
        report("semantic.lvs_property.duplicate_pair", "Repeated MOS source/drain property pair", node)
    owners.add(region)
