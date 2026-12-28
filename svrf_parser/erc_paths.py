"""Device additions and flag-based ERC path reporting."""

from . import ast, layer_fields, lvs_devices
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _boundary as _statement, _name_end
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


ALSO = ("ERC", "PATH", "ALSO")
PATHCHK = ("ERC", "PATHCHK")
HEADS = {ALSO, PATHCHK}
_DEVICES = {"BIPOLAR", "CAPACITOR", "DIODE"}
_FLAGS = {"POWER", "GROUND", "LABELED"}
_TAILS = {"BY": {"LAYER", "CELL"}, "PORTS": {"ALSO"}, "BREAK": {"FILTERED"},
          "EXCLUDE": {"UNUSED", "SUPPLY"}}
_OPTIONS = {"POLYGONS", "NETS", "FLAT", "NOFLOAT", *_TAILS}
_ORDER = ("POLYGONS", "NETS", "BY LAYER", "BY CELL", "FLAT", "PORTS ALSO", "NOFLOAT",
          "BREAK FILTERED", "EXCLUDE UNUSED", "EXCLUDE SUPPLY")
_PREFIX = "semantic.erc_paths."


def _keyword(p, i, choices):
    if not head(p, i, choices):
        return False
    word = p.tokens[i].value
    if word == "EXCLUDE" and match_tokens(p.tokens, i):
        return False
    if word == "LAYER":
        # A complete layer declaration cannot finish an incomplete BY.
        match = match_tokens(p.tokens, i)
        if match and match[1] > i+1:
            return False
        name = p._next_non_newline_index(i+1)
        if p.tokens[name].type in NAME_PART_TYPES and not _statement(p, name):
            end = _name_end(p, name)
            member = p._next_non_newline_index(end)
            if p.tokens[member].raw in {"+", "-"}:
                number = p._next_non_newline_index(member+1)
                if p.tokens[number].type == T.NUMBER and not p._field_definition(number):
                    return False
            elif p.tokens[member].type in NAME_PART_TYPES:
                # A local pair such as BY CELL is not a named layer alias.
                local = head(p, name, _OPTIONS)
                boundary = layer_fields.boundary if member == end and not local else _statement
                if (not local or p.tokens[member].type == T.NUMBER) and not boundary(p, member):
                    return False
    return not next_field_infix(p, i) or _prefix_operation(p, i+1)


def _boundary(p, i):
    return _statement(p, i) and not _keyword(p, i, {"EXCLUDE"})


def _issue(p, i, message):
    # EXCLUDE and LAYER can also start commands. Recover through local
    # phrases, but never through a separate exclusion or a definition.
    end = i
    while True:
        if _keyword(p, end, {"BY"}) and _keyword(p, j := p._next_non_newline_index(end+1), {"LAYER"}):
            end = j + 1
        elif _boundary(p, end):
            break
        elif p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _primitive(p, i, join=None):
    negated = p.tokens[i].raw == "!"
    j = p._next_non_newline_index(i+1) if negated else i
    if not _keyword(p, j, _FLAGS):
        if _boundary(p, j):
            if not negated and join is None:
                return None
            j = i if negated else join
        _issue(p, j, "Expected POWER, GROUND or LABELED in ERC PATHCHK")
    p.pos = j + 1
    flag = p._finish_node(ast.LayerRef(p.tokens[j].value), j)
    return p._finish_node(ast.UnaryOp("NOT", flag), i) if negated else flag


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    check = tuple(words) == PATHCHK
    if check:
        condition = _primitive(p, i)
        if condition is None:
            return node
        join = p._next_non_newline_index()
        if p.tokens[join].raw in {"&&", "||"}:
            right = _primitive(p, p._next_non_newline_index(join+1), join)
            condition = p._finish_node(ast.BinaryOp(p.tokens[join].raw, condition, right), i)
        node.arguments.append(condition)
        i = p._next_non_newline_index()
    while _keyword(p, i, _OPTIONS if check else _DEVICES):
        kind = p.tokens[i].value
        p.pos = i + 1
        if kind in _TAILS:
            j = p._next_non_newline_index()
            if not _keyword(p, j, _TAILS[kind]):
                expected = " or ".join(sorted(_TAILS[kind]))
                _issue(p, i if _boundary(p, j) else j, "Expected " + expected + " after " + kind)
            p.pos = j + 1
            kind += " " + p.tokens[j].value
        node.arguments.append(p._finish_node(ast.GeometryOption(kind, []), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in " + " ".join(words))
    return node


def fields(node):
    # The LayerRef leaves here are predicates, not names in the layer table.
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    if tuple(node.keywords) == ALSO:
        return  # Device additions accumulate, including repeats.
    condition, *options = node.arguments
    parts = (condition.left, condition.right) if isinstance(condition, ast.BinaryOp) else (condition,)
    flags = [part.operand if isinstance(part, ast.UnaryOp) else part for part in parts]
    if len(parts) == 2 and any(flag.name == "LABELED" for flag in flags):
        v.error(_PREFIX + "condition", "LABELED is a standalone condition", condition)
    positive = any(isinstance(part, ast.LayerRef) and part.name != "LABELED" for part in parts)
    kinds = {opt.kind for opt in options}
    nets_only = "NETS" in kinds and "POLYGONS" not in kinds
    seen = set()
    last = -1
    for opt in options:
        key = opt.kind
        rank = _ORDER.index(key)
        if key in seen:
            v.error(_PREFIX + "option", "Repeated ERC PATHCHK option", opt)
        elif key in {"BY CELL", "FLAT"} and seen & {"BY CELL", "FLAT"}:
            v.error(_PREFIX + "output", "BY CELL and FLAT are mutually exclusive", opt)
        elif rank < last:
            v.error(_PREFIX + "order", "Out-of-order ERC PATHCHK option", opt)
        elif nets_only and key in {"BY LAYER", "BY CELL", "FLAT"}:
            v.error(_PREFIX + "output", "This option requires polygon output", opt)
        elif key == "EXCLUDE SUPPLY" and not positive:
            v.error(_PREFIX + "flag_option", "EXCLUDE SUPPLY requires a positive supply flag", opt)
        last = max(last, rank)
        seen.add(key)


def finish(v, statements):
    incompatible, possible, uses = set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == lvs_devices.UNUSED:
            keys = {a.kind for a in node.arguments}
            if "SOURCE" in keys and "LAYOUT" not in keys:
                continue
            if keys & {"P", "Q"} or "DEVICES" in keys and keys & {"H", "I", "IH", "O"}:
                (incompatible if certain else possible).add(region)
        elif words == PATHCHK:
            for opt in node.arguments[1:]:
                if opt.kind == "EXCLUDE UNUSED":
                    uses.append((opt, region, certain))
                    break
    for site, region, certain in uses:
        level = coverage(incompatible, region)
        if level or coverage(possible, region):
            report = v.error if certain and level == 2 else v.warning
            report(_PREFIX + "unused_filter", "Unsupported layout filter for EXCLUDE UNUSED", site)
