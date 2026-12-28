"""Literal SPICE parameter names and scoped LVS renaming rules."""

import re

from . import ast, lvs_spice_cells
from .command_dictionary import match_selector_command
from .exceptions import ParseError
from .keywords import _KEYWORD_REGISTRY
from .lexer import Lexer
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key as fold, name_from_span
from .preprocessor_guards import compatible, configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T

IGNORE = ("LVS", "SPICE", "IGNORE", "PARAMETER")
RENAME = ("LVS", "SPICE", "RENAME", "PARAMETER")
HEADS = {IGNORE, RENAME}

_ELEMENTS = frozenset("CDJLMQRV")
_CIRCUITS = {"X", "SUBCKT"}
_TYPES = _ELEMENTS | _CIRCUITS | {"PARAM", "OPTIONS"}
_PAIRS = (("LEFT", "RIGHT"), ("LAYOUT", "SOURCE"), ("COMMENT", "NOCOMMENT"))
_FLAGS = tuple(word for pair in _PAIRS for word in pair)
_KEYS = _TYPES.union(_FLAGS)
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
_INVALID = "semantic.directive.invalid_value"


def _key(p, i):
    if not head(p, i, _KEYS) or lvs_spice_cells._qualified(p, i):
        return None
    word = p.tokens[i].value
    if word in _PAIRS[1] and match_selector_command(p.tokens, i):
        # A side option cannot form a command with the next declaration.
        second = p._next_non_newline_index(i+1)
        if not p._field_definition(second) and not lvs_spice_cells._qualified(p, second):
            return None
    return word


def _statement_head(p, i):
    return (p.tokens[i].type == T.IDENT and not lvs_spice_cells._qualified(p, i)
            and not _key(p, i) and p._field_starts_statement(i))


def _infix(p, i):
    op = atom_end(p, i)
    if lvs_spice_cells._postfix(p, op, can_be_name=p.tokens[i].type in {T.IDENT, T.STRING}):
        return True
    if p.tokens[i].raw == "(":
        if not lvs_spice_cells._boundary(p, i):
            return False
    elif not next_field_infix(p, i):
        return False
    # A complete prefix operation can immediately follow the final name or flag.
    return not lvs_spice_cells._prefix_operation(p, op)


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        return _infix(p, i)
    if t.type not in NAME_PART_TYPES:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
    return p._field_definition(i) or _statement_head(p, i) or _infix(p, i)


def _bad_field(p, i, message):
    # Recover through wrapped selectors and flags, not the next statement.
    end = i
    depth = 0
    while not _boundary(p, end):
        t = p.tokens[end]
        if t.type == T.NEWLINE:
            j = p._next_non_newline_index(end)
            if not depth and p.tokens[j].raw not in {"(", ")"} and not _key(p, j):
                break
            end = j
            continue
        if t.raw == "(":
            depth += 1
        elif t.raw == ")" and depth:
            depth -= 1
        end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name_end(p, i):
    end = i + 1
    while p.tokens[sep := p._next_non_newline_index(end)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        # Check an attached separator before definition lookahead can join it
        # to the name of the following assignment or rule.
        if (p.tokens[part].type not in NAME_PART_TYPES
                or (p.tokens[end-1].end_offset == p.tokens[sep].offset or part != sep+1)
                and p.tokens[sep].end_offset != p.tokens[part].offset and _boundary(p, part)):
            _bad_field(p, sep, "Expected a qualified name")
        end = part + 1
    return end


def _name(p, *, model=False, rename=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    # Keep an attached sign with the number for the invalid-name diagnostic.
    if (rename and t.raw in {"+", "-"} and p.tokens[i+1].type == T.NUMBER
            and t.end_offset == p.tokens[i+1].offset):
        p.pos = i + 2
        return p._finish_node(ast.TraceName(t.raw + p.tokens[i+1].raw), i)
    if t.type not in NAME_PART_TYPES:
        return None
    # An enclosed model is unambiguous even if a component starts a command.
    end = atom_end(p, i) if model else None
    if end is None or p.tokens[p._next_non_newline_index(end)].raw != ")":
        end = _name_end(p, i)
        if p._field_definition(i) or _infix(p, i):
            return None
        # AREA is also a documented SPICE property.
        if _statement_head(p, i) and not (rename and t.value == "AREA"
                                         and not lvs_spice_cells._prefix_operation(p, i)):
            return None
    if end == i + 1 and t.type == T.NUMBER and not rename:
        return None
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    # A physical line can terminate a string. Printing its raw spelling inline
    # would absorb the next component, parameter or closing parenthesis.
    if any(x.type == T.STRING and not closed_string(x.raw) for x in p.tokens[i:end]):
        value = name_from_span(p.tokens, i, end, preserve_case=True)
        return p._finish_node(ast.StringLiteral(value), i)
    raw = "".join(x.raw for x in p.tokens[i:end] if x.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(raw), i)


def _options(p, args):
    seen = set()
    last = -1
    qualified = False
    while True:
        i = p._next_non_newline_index()
        word = _key(p, i)
        if not word or _infix(p, i):
            return
        if word in seen:
            _bad_field(p, i, "Repeated LVS SPICE RENAME PARAMETER option")
        if word in _TYPES:
            if last >= 0 or qualified:
                _bad_field(p, i, "Unexpected SPICE statement type")
        else:
            rank = _FLAGS.index(word)
            if rank < last:
                _bad_field(p, i, "Out-of-order LVS SPICE RENAME PARAMETER option")
            last = rank
        p.pos = i + 1
        if word in _ELEMENTS or word in _CIRCUITS:
            component = p._finish_node(ast.TraceName(p.tokens[i].raw), i)
            model = None
            j = p._next_non_newline_index()
            if p.tokens[j].raw == "(" and not _infix(p, j):
                if seen or word == "V":
                    _bad_field(p, j, "Invalid subtype for these SPICE statement types")
                qualified = True
                p.pos = j + 1
                model = _name(p, model=True)
                if not model:
                    _bad_field(p, p._next_non_newline_index(), "Expected a model or subcircuit name")
                if not p._take_field_token(T.SYMBOL, ")"):
                    _bad_field(p, p._next_non_newline_index(), "Expected ')' after SPICE selector")
            field = ast.DeviceSelector(component, model)
        else:
            field = ast.GeometryOption(word, [])
        args.append(p._finish_node(field, i))
        seen.add(word)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    rename = tuple(words) == RENAME
    while not rename or len(args) < 2:
        name = _name(p, rename=rename)
        if name is None:
            break
        args.append(name)
    if rename and len(args) == 2:
        _options(p, args)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad_field(p, i, "Unexpected field in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _text(name):
    return name.value if isinstance(name, ast.StringLiteral) else name.name


def _comparison_name(name):
    # TraceName retains component quotes for printing, not for comparisons.
    text = _text(name)
    if isinstance(name, ast.TraceName) and ('"' in text or "'" in text):
        tokens = Lexer(text).tokens()
        return name_from_span(tokens, 0, len(tokens)-1, preserve_case=True)
    return text


def _invalid_parameter(name):
    text = _text(name)
    if not text or _NUMBER.fullmatch(text):
        return True
    key = fold(text)
    return (isinstance(name, ast.TraceName) and key != "AREA"
            and (key in _KEYWORD_REGISTRY or len(key) > 1 and key in _KEYS))


def validate(v, node, scope):
    args = node.arguments
    rename = tuple(node.keywords) == RENAME
    required = 2 if rename else 1
    if len(args) < required:
        v.error("semantic.directive.missing_argument",
                f"{' '.join(node.keywords)} requires at least {required} argument(s)", node)
        return
    for arg in args:
        if isinstance(arg, ast.DeviceSelector):
            model = arg.component_subtype
            if model and not _text(model):
                v.error(_INVALID, "Expected a nonempty model or subcircuit name", model)
        elif not isinstance(arg, ast.GeometryOption):
            if not _text(arg) or rename and _invalid_parameter(arg):
                v.error(_INVALID, "Invalid SPICE parameter name", arg)


def _domain(args):
    keys = set()
    model = None
    for arg in args[2:]:
        if isinstance(arg, ast.DeviceSelector):
            keys.add(fold(arg.component_type.name))
            if arg.component_subtype:
                model = _comparison_name(arg.component_subtype)
        else:
            keys.add(arg.kind)
    # Omitting a dimension selects its whole domain.
    axes = tuple(keys.intersection(pair) or set(pair) for pair in _PAIRS)
    return _comparison_name(args[0]), model, keys & _TYPES or _TYPES, axes


def check_renames(v, statements):
    """Detect overlapping input properties, not repeated destinations."""
    cases = {side: set() for side in _PAIRS[1]}
    rules = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == RENAME and len(node.arguments) >= 2:
            if not any(_invalid_parameter(n) for n in node.arguments[:2]):
                rules.append((node, region))
        elif words in {("SOURCE", "CASE", "YES"), ("LAYOUT", "CASE", "YES")}:
            cases[words[0]].add(region)

    previous = {}
    for node, region in rules:
        rule = _domain(node.arguments)
        name, model, types, axes = rule
        if model == "":
            continue  # An invalid selector is not an unrestricted rule.
        owners = previous.setdefault(fold(name), [])
        conflicts = set()
        possible = False
        for (old, subtype, kinds, filters), path in owners:
            common = types & kinds
            if not common or any(a.isdisjoint(b) for a, b in zip(axes, filters)):
                continue
            if model and subtype and fold(model) != fold(subtype):
                continue
            # Primitive property names ignore netlist case settings.
            if (model and subtype and model != subtype) or (old != name and not common & _ELEMENTS):
                if not compatible(path, region):
                    continue
                # Combine exact and case-insensitive matches before proving
                # coverage: different branches may conflict for different reasons.
                for side in axes[1] & filters[1]:
                    blocked = coverage(cases[side], region, within=path) if cases[side] else 0
                    if not blocked:
                        conflicts.add(path)
                        break
                    if blocked == 1:
                        possible = True
            else:
                conflicts.add(path)
        level = coverage(conflicts, region) or int(possible)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.lvs_spice.conflicting_rename", "Conflicting SPICE parameter rename", node.arguments[0])
        owners.append((rule, region))
