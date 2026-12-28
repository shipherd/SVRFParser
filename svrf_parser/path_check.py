"""PATHCHK flag expressions, report destinations and cell-qualified break nets."""

from . import ast
from .command_dictionary import match_tokens
from .measurement_fields import argument, head, phrase
from .tokens import TokenType as T

_NAMES = {"POWERNAME", "GROUNDNAME", "LABELNAME", "BREAKNAME"}
_OPTIONS = _NAMES | {"PRINT", "PORTS", "NOFLOAT", "BREAK", "EXCLUDE"}
_PRINT = {"BY", "FLAT"}
_FLAGS = {"POWER", "GROUND", "LABELED"}


def _key(p, choices):
    i = p._next_non_newline_index()
    if head(p, i, choices) and (i == p.pos or not p._segmenter.starts_infix_line(i)):
        return p.tokens[i].value, i
    return None, i


def _choice(p, choices, label):
    key, i = _key(p, choices)
    if not key:
        p._field_error(label, i)
    p.pos = i + 1
    return key


def _primitive(p, required=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.raw == "(":
        p.pos = i
        return p._parse_expression(90, context="scalar")
    neg = t.raw == "!" or head(p, i, {"NOT"})
    j = p._next_non_newline_index(i + 1) if neg else i
    name = p.tokens[j]
    if (name.type != T.IDENT or p._field_definition(j) or head(p, j, _OPTIONS)
            or name.value not in _FLAGS and j != p.pos and p._field_starts_statement(j)):
        if neg or required:
            p._field_error("Expected a PATHCHK condition", j)
        return None
    p.pos = j + 1
    flag = p._finish_node(ast.LayerRef(name.value), j)
    return p._finish_node(ast.UnaryOp("NOT", flag), i) if neg else flag


def _name(p, *, grouped=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.STRING, T.NUMBER} and t.raw not in {"?", "%", "$"}
            or p._field_definition(i)):
        return None
    end = i + 1 if t.type == T.STRING else p._compact_field_end(i, path=True)
    if not grouped and (end == i + 1 and t.type == T.IDENT and
                        (head(p, i, _OPTIONS) or p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words)
                        or i != p.pos and p._segmenter.infix_after_input(end)):
        return None
    value = t.value if t.type == T.STRING else "".join(t.raw for t in p.tokens[i:end])
    p.pos = end
    return p._finish_node(ast.StringLiteral(value), i)


def _names(p, key):
    values = []
    while True:
        i = p._next_non_newline_index()
        name = _name(p)
        if name is None:
            break
        if key == "BREAKNAME" and p._take_field_token(T.SYMBOL, "("):
            nets = []
            while (net := _name(p, grouped=True)) is not None:
                nets.append(net)
            if not nets or not p._take_field_token(T.SYMBOL, ")"):
                p._field_error("Expected a nonempty parenthesized list of break nets")
            name = p._finish_node(ast.PathBreakCell(name, nets), i)
        values.append(name)
    if not values:
        p._field_error(key + " requires a net name")
    return values


def parse(p, loc):
    start = p._next_non_newline_index()
    cond = _primitive(p)
    operands, options = [], []
    if cond is not None:
        i = p._next_non_newline_index()
        if p.tokens[i].raw in {"&&", "||"}:
            p.pos = i + 1
            cond = p._finish_node(ast.BinaryOp(p.tokens[i].raw, cond, _primitive(p, True)), start)
            if p.tokens[p._next_non_newline_index()].raw in {"&&", "||"}:
                p._field_error("PATHCHK combines at most two primitive conditions")
        operands.append(cond)
        i = p._next_non_newline_index()
        if i == p.pos or not p._segmenter.starts_infix_line(i):
            layer = argument(p, _OPTIONS, "PATHCHK", "a layer", layer=True, optional=True)
            if layer is not None:
                operands.append(layer)
    while True:
        key, i = _key(p, _OPTIONS)
        if not key or key == "EXCLUDE" and match_tokens(p.tokens, i):
            break
        p.pos = i + 1
        args = []
        if key in _NAMES:
            args = _names(p, key)
        elif key == "PRINT":
            key += " " + _choice(p, {"NETS", "POLYGONS"}, "PRINT requires NETS or POLYGONS")
            stop, j = _key(p, _OPTIONS | _PRINT)
            filename = None if stop else p._literal_field(path=True)
            if not filename:
                p._field_error(key + " requires a filename", j)
            args.append(p._finish_node(ast.StringLiteral(str(filename)), j))
            while True:
                flag, j = _key(p, _PRINT)
                if not flag:
                    break
                p.pos = j + 1
                if flag == "BY":
                    flag += " " + _choice(p, {"CELL", "LAYER"}, "BY requires CELL or LAYER")
                args.append(p._finish_node(ast.GeometryOption(flag, []), j))
        elif key == "EXCLUDE":
            key += " " + _choice(p, {"SUPPLY", "UNUSED"}, "EXCLUDE requires SUPPLY or UNUSED")
        elif key in {"PORTS", "BREAK"}:
            next_word = "ALSO" if key == "PORTS" else "FILTERED"
            phrase(p, (next_word,), key)
            key += " " + next_word
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    return ast.DRCOp("PATHCHK", operands, [], options, **loc)


def validate(v, n, scope):
    flags, positive = set(), set()
    unknown = False
    if n.operands:
        cond = n.operands[0]
        parts = (cond.left, cond.right) if isinstance(cond, ast.BinaryOp) and cond.op in {"&&", "||"} else (cond,)
        for part in parts:
            neg = isinstance(part, ast.UnaryOp) and part.op == "NOT"
            flag = part.operand if neg else part
            if isinstance(flag, ast.LayerRef) and flag.name in _FLAGS:
                flags.add(flag.name)
                if not neg:
                    positive.add(flag.name)
            elif isinstance(flag, ast.LayerRef) and scope.macro_owner and flag.name in scope.macro_owner.params:
                unknown = True
            else:
                v.error("semantic.pathchk.condition", "Expected POWER, GROUND or LABELED", part)
                unknown = True
        if len(parts) == 2 and "LABELED" in flags:
            v.error("semantic.pathchk.condition", "LABELED is a standalone condition", cond)
    seen = set()
    for opt in n.modifiers:
        key = opt.kind
        if key in seen:
            v.error("semantic.pathchk.option", "Repeated PATHCHK option", opt)
        if key not in _NAMES and seen & (_NAMES - {"BREAKNAME"}):
            v.error("semantic.pathchk.order", "Name overrides must be trailing options", opt)
        seen.add(key)
        if not unknown and n.operands:
            expected = {"POWERNAME":"POWER", "GROUNDNAME":"GROUND", "LABELNAME":"LABELED"}.get(key)
            if expected and expected not in flags or key == "EXCLUDE SUPPLY" and not positive & {"POWER", "GROUND"}:
                v.error("semantic.pathchk.flag_option", "Option does not apply to this condition", opt)
        if key.startswith("PRINT "):
            prior = set()
            for flag in opt.arguments[1:]:
                conflict = flag.kind == "FLAT" and "BY CELL" in prior or flag.kind == "BY CELL" and "FLAT" in prior
                if key != "PRINT POLYGONS" or flag.kind in prior or conflict:
                    v.error("semantic.pathchk.print", "Invalid or conflicting polygon reporting option", flag)
                prior.add(flag.kind)
        elif key == "BREAKNAME":
            for name in opt.arguments:
                if isinstance(name, ast.PathBreakCell) and "?" in name.cell.value:
                    v.error("semantic.pathchk.cell", "A break cell name cannot contain a wildcard", name.cell)
