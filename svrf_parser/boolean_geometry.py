"""Free-order elements of a geometric AND; scalar logical operators use Pratt."""

from . import ast
from .numeric_expression import constant_number, integral_operand
from .scalar_values import scoped_lookup
from .exceptions import ParseError
from .measurement_fields import atom_end, check_count_interval
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as TT

COMPARISONS = PARSER_SPEC.table("comparison_symbols")
INFIX = PARSER_SPEC.table("infix_bp")
MODE_WORDS = frozenset(("CONNECTED", "LVSCAREFUL", "NOT"))


def _mode(seg, i, separator=None):
    t = seg.tokens[i]
    if t.type != TT.IDENT or t.value not in MODE_WORDS:
        return None, i
    end = i + 1
    if t.value == "NOT":
        end = seg.next_non_newline_index(end)
        if seg.tokens[end].type != TT.IDENT or seg.tokens[end].value != "CONNECTED":
            return None, i
        end += 1
    k = seg.next_non_newline_index(end)
    tail = seg.tokens[k]
    if k != separator and tail.type == TT.SYMBOL and tail.value in {":", "::", "=", "{"}:
        return None, i
    return ("NOT CONNECTED" if t.value == "NOT" else t.value), end


def mode_at(p, i):
    return _mode(p._segmenter, i, p._ternary_separator)


def and_head_after(seg, i, separator=None):
    """Locate a primary after a leading option/count, without crossing another operation."""
    depth = 0
    while i < seg.length and i != separator:
        t = seg.tokens[i]
        if t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT}:
            break
        if depth:
            if t.type == TT.SYMBOL:
                depth += int(t.value in {"(", "["}) - int(t.value in {")", "]"})
        elif t.type == TT.NEWLINE:
            break
        elif t.type == TT.IDENT:
            if seg.starts_assignment_at(i) or seg.starts_rule_check_at(i, "top"):
                break
            if t.value == "AND" and not (seg.tokens[i+1].type == TT.SYMBOL and seg.tokens[i+1].value in {":", "::"}):
                return i
            mode, end = _mode(seg, i, separator)
            if mode:
                i = end
                continue
            if t.value in INFIX or seg.starts_operation_at(i) or seg.starts_line_statement_at(i):
                break
        elif t.type == TT.SYMBOL:
            if t.value in {"(", "["}:
                depth = 1
            elif t.value not in COMPARISONS and t.value not in {"+", "-", "*", "/", "^", "%", ":", "::", "$"}:
                break
        i += 1
    return None


def later_and(p, i):
    return and_head_after(p._segmenter, i, p._ternary_separator)


def standalone_inputs(p, i, count, *, touch=False):
    """Only claim a new primary when its simple inputs finish the statement."""
    seg = p._segmenter
    for _ in range(count):
        t = p.tokens[i]
        if t.type == TT.IDENT and (t.value in INFIX or t.value in seg.config.expression_prefix_words
                                   or t.value == "ENDPOINT" or p._field_definition(i)):
            return False
        i = atom_end(p, i)
        if i is None:
            return False
    if (touch and p.tokens[i].type == TT.IDENT and p.tokens[i].value == "ENDPOINT"
            and p.tokens[i+1].type == TT.IDENT and p.tokens[i+1].value in {"ALSO", "ONLY"}):
        i += 2
    return p.tokens[i].type in {TT.NEWLINE, TT.EOF, TT.RULE_COMMENT, TT.PREPROCESSOR} or p.tokens[i].raw == "}"


def parse_and(p, left, head, stop_tokens, stop_on_newline):
    start = p._expression_start
    indent = p.tokens[start].col
    before = p._segmenter.previous_non_newline_index(start-1)
    if before > 0 and p.tokens[before].value == "=":
        indent = p.tokens[before-1].col
    args, counts, modes, sites, ends = [], [], [], [], []
    if left is not None:
        args.append(p._finish_node(left, start, p.pos))
    seg = p._segmenter
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if i == head:
            p.pos = i+1
            continue
        mode, end = mode_at(p, i)
        if mode:
            p.pos = end
            modes.append(mode)
            sites.append(p._finish_node(ast.AstNode(), i))
            continue
        if t.type == TT.SYMBOL and t.value in COMPARISONS:
            j = p._next_non_newline_index(i+1)
            if (not p._can_start_expression_token(p.tokens[j]) or seg.starts_assignment_at(j)
                    or seg.starts_rule_check_at(j, "top") or mode_at(p, j)[0] or j == head):
                raise ParseError("Expected an AND count", t.line, t.col, t)
            p.pos = j
            value = p._parse_expression(35, stop_tokens, stop_on_newline, context="scalar")
            counts.append(p._finish_node(ast.Constraint(op=t.value, value=value), i))
            continue
        if i != p.pos:
            need_rhs = left is not None and len(args) == 1 and not counts
            if need_rhs and p.pos == head + 1:
                if not seg.boolean_rhs_at(i, grouped=not stop_on_newline):
                    break
            elif not p._can_start_expression_token(t) or seg.starts_line_statement_at(i) or seg.starts_operation_at(i):
                break
            if i > head and args and not need_rhs:
                after = atom_end(p, i) if t.raw == "(" else seg.scan_name_end(i)
                if len(args) >= 2 or (after is not None and seg.infix_after_input(after) and not mode_at(p, after)[0]):
                    break
                if not modes and (after is None or not mode_at(p, after)[0]) and t.col <= indent:
                    break
        elif not p._can_start_expression_token(t) or seg.starts_assignment_at(i) or seg.starts_rule_check_at(i, "top"):
            break
        if t.type == TT.IDENT and t.value in INFIX and (args or i > head):
            break
        # An infix AND still needs its RHS, which may itself be COPY.
        if args and i > head and t.type == TT.IDENT and t.value == "COPY":
            bare = (start == head and not modes and not stop_tokens and isinstance(args[0], ast.LayerRef)
                    and (not start or p.tokens[start-1].type == TT.NEWLINE or p.tokens[start-1].raw == "{"))
            if (len(args) >= 2 or counts or bare) and standalone_inputs(p, i+1, 1):
                break
        p.pos = i
        # The infix right operand may contain a higher-precedence geometry operation.
        bp = 20 if left is not None and i > head else 50
        args.append(p._parse_expression(bp, stop_tokens, stop_on_newline, context="layer"))
        if len(args) >= 2:
            ends.append(p.pos)
    if modes or counts:
        result = ast.DRCOp(op="AND", operands=args, constraints=counts, modifiers=modes)
        result._modifier_sites = tuple(sites)
    elif len(args) > 2:
        # A folded pair covers its own operands and the AND, not later inputs.
        result = args[0]
        for arg, end in zip(args[1:], ends):
            result = p._finish_node(ast.BinaryOp("AND", result, arg), start, max(head+1, end))
    else:
        result = p._build_prefix_boolean_result(p.tokens[head], args)
    return p._finish_node(result, start)


def validate_and(validator, node, scope):
    modes, counts = node.modifiers, node.constraints
    if modes and len(node.operands) != 2:
        validator.error("semantic.boolean.arity", "An AND selection mode requires two layers", node.modifier_site(0))
    if len(modes) > 1:
        validator.error("semantic.boolean.mode_conflict", "Specify only one AND selection mode", node.modifier_site(1))
    if counts and len(node.operands) != 1:
        validator.error("semantic.boolean.arity", "A polygon count requires a single input layer", counts[0])
    lookup = scoped_lookup(validator.scalar_values, scope, validator.symbol_table.guards) if counts else None
    endpoints = []
    for c in counts:
        v = c.value
        x = constant_number(v, lookup=lookup)
        if not integral_operand(v, lookup, quoted_refs=True) or x is not None and (
                x < 0 or not x.is_integer() or c.op == "<" and x == 0):
            validator.error("semantic.boolean.count", "Expected a non-negative integer count; < 0 is not permitted", v)
            x = None
        if len(endpoints) < 2:
            endpoints.append(x)
    check_count_interval(validator, counts, "semantic.boolean.interval", endpoints)
