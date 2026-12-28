"""LVS report flags and regular expressions for non-user names."""

from . import ast, directive_scalars, rectangles
from .command_dictionary import match_tokens
from .conditional_fields import OPENERS
from .directive_contract import DIRECTIVE_CONTRACT_REGISTRY
from .exceptions import ParseError
from .lvs_spice_option import _prefix_operation as _report_prefix
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .pex_netlist_files import _prefix_operation
from .tokens import TokenType as T

REPORT = ("LVS", "REPORT", "OPTION")
NAMES = ("LVS", "NON", "USER", "NAME")
HEADS = {REPORT, NAMES}

_FLAGS = DIRECTIVE_CONTRACT_REGISTRY.get(REPORT).value_sets["options"]
_TARGETS = {"INSTANCE", "NET", "PORT"}
_INVALID = "semantic.directive.invalid_value"


def _bad_field(p, i, message):
    # Stop before the next statement even when it shares the malformed row.
    end = i
    while p.tokens[end].type not in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}:
        if (p.tokens[end].raw == "}" or p._field_definition(end) or p._field_starts_statement(end)
                or next_field_infix(p, end)):
            break
        end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _report_operand(p, i, op, scalar):
    if p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"} or p._field_definition(op):
        return scalar
    seg = p._segmenter
    kind, words, end = seg.expression_head(op)
    if not kind:
        end = op + 1
    arg = p._next_non_newline_index(end)
    word = p.tokens[end-1].value
    if word == "SIZE":
        return head(p, arg, {"BY"})
    if word == "RECTANGLE" and kind is None or words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    if word == "HOLES" and head(p, arg, {"INNER", "EMPTY", "SINGULAR"}):
        return True
    if word in {"HOLES", "DONUT"} and not seg.can_start_expression_token(p.tokens[arg]):
        return True
    # A prefix selection supplies its own layer before the comparison.
    comparison = p.tokens[arg].raw in seg.config.comparison_symbols
    if kind in {"selection", "width"} or word == "ANGLE":
        return comparison
    if word == "AND" and comparison:
        return True
    # Numeric and grouped layers cannot be flags, even with optional inputs.
    layer = p.tokens[i].type == T.NUMBER or p.tokens[i].raw == "("
    if kind == "neighbor":
        return comparison or layer
    if (kind in {"net_names", "net", "text", "with"} and p.tokens[arg].type in NAME_PART_TYPES
            and not p._field_starts_statement(arg)):
        return layer or not _report_prefix(p, op)
    return scalar and not _report_prefix(p, op)


def _boundary(p, i, *, report=False):
    scalar = directive_scalars.boundary(p, i)
    if not scalar and not report:
        return False
    t = p.tokens[i]
    if t.raw == "(" or (not scalar and t.type in NAME_PART_TYPES):
        op = atom_end(p, i)
    elif next_field_infix(p, i) and not p._field_starts_statement(i):
        op = i + 1
    else:
        return scalar
    if op is None:
        return scalar
    if report:
        return _report_operand(p, i, op, scalar)
    # A complete prefix operation owns both operands, even for multiword heads.
    if not _prefix_operation(p, op):
        return True
    kind, _, end = p._segmenter.expression_head(op)
    return p._field_starts_statement(p._next_non_newline_index(end if kind else op + 1))


def _issue(p, i, message, *, report=False):
    end = i
    while not _boundary(p, end, report=report):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _variable_key(t):
    if t.type == T.IDENT:
        return ascii_name_key(t.raw)
    if t.type == T.STRING:
        return ascii_name_key(t.value)


def _selector_variable(p, i):
    key = _variable_key(p.tokens[i])
    if not key or _boundary(p, i):
        return False
    # Only a preceding scalar string declaration can disambiguate a non-keyword
    # selector. Skip closed blocks and other conditional branches.
    depth = 0
    for j in range(i - 1, -1, -1):
        word = p.tokens[j]
        if word.raw in {"}", "]"} or word.type == T.PREPROCESSOR and (
                word.value == "#ENDIF" or not depth and word.value == "#ELSE"):
            depth += 1
        elif depth and (word.raw in {"{", "["} or word.type == T.PREPROCESSOR and word.value in OPENERS):
            depth -= 1
        elif not depth and word.type == T.IDENT and word.value == "VARIABLE":
            if _variable_key(p.tokens[j + 1]) != key:
                continue
            # Preprocessor payloads are literal text, not declarations.
            start = j
            while start and p.tokens[start - 1].type not in {T.NEWLINE, T.PREPROCESSOR}:
                start -= 1
            if start and p.tokens[start - 1].type == T.PREPROCESSOR:
                continue
            if p._segmenter.statement_slice(j, "top").end != p._next_non_newline_index(j + 3):
                return False
            value = p.tokens[j + 2]
            return (value.type == T.STRING and ascii_name_key(value.value) in _TARGETS
                    or value.type == T.IDENT and value.value == "ENVIRONMENT")
    return False


def _selector(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    # A bare NET is a selector here, but PORT LAYER TEXT starts a new command.
    command = match_tokens(p.tokens, i)
    if head(p, i, _TARGETS) and not (command and command[1] > i + 1):
        selector = ast.GeometryOption(t.value, [])
    elif _selector_variable(p, i):
        selector = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(t.raw)
    else:
        _issue(p, i, "Expected INSTANCE, NET or PORT in LVS NON USER NAME")
    p.pos = i + 1
    return p._finish_node(selector, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    report = tuple(words) == REPORT
    args = [] if report else [_selector(p)]
    while not _boundary(p, i := p._next_non_newline_index(), report=report):
        t = p.tokens[i]
        if t.type not in {T.IDENT, T.STRING, T.NUMBER}:
            _issue(p, i, "Unexpected option in " + " ".join(words), report=report)
        if report and t.type == T.NUMBER:
            _issue(p, i, "Expected an LVS report option", report=True)
        if not report and t.type == T.IDENT and "?" in t.raw:
            _issue(p, i, "Quote special characters in a regular expression")
        p.pos = i + 1
        if report and head(p, i, _FLAGS):
            field = ast.GeometryOption(t.value, [])
        elif t.type == T.STRING:
            field = ast.StringLiteral(t.value)
        else:
            # Keep bare expressions case-sensitive and unknown flags diagnosable.
            field = ast.TraceName(t.raw)
        args.append(p._finish_node(field, i))

    if not report and len(args) == 1:
        _issue(p, i, "Expected a regular expression in LVS NON USER NAME")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    args = node.arguments
    if tuple(node.keywords) == NAMES:
        for pattern in args[1:]:
            if isinstance(pattern, ast.StringLiteral) and not pattern.value:
                v.error(_INVALID, "Expected a nonempty regular expression", pattern)
        return

    if not args:
        v.error("semantic.directive.missing_argument", "Expected an LVS report option", node)
        return
    for i, field in enumerate(args):
        if not isinstance(field, ast.GeometryOption) or field.kind not in _FLAGS:
            v.error(_INVALID, "Unknown LVS report option", field)
        elif field.kind == "NONE" and len(args) > 1:
            v.error(_INVALID, "NONE must appear alone in LVS REPORT OPTION", field if i else args[1])
            return
