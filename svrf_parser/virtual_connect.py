"""Located names, cell selectors and reporting options for virtual connections."""

from . import ast
from .command_dictionary import match_tokens
from .name_syntax import ascii_name_key
from .preprocessor_guards import coverage
from .tokens import TokenType as T

NAME = ("VIRTUAL", "CONNECT", "NAME")
BOX_NAME = ("VIRTUAL", "CONNECT", "BOX", "NAME")
REPORT = ("VIRTUAL", "CONNECT", "REPORT")
DEPTH = ("VIRTUAL", "CONNECT", "DEPTH")
BOX_COLON = ("VIRTUAL", "CONNECT", "BOX", "COLON")
LIST = ("LVS", "CELL", "LIST")
HEADS = {NAME, BOX_NAME, REPORT, LIST}
TYPED_COMMANDS = frozenset(" ".join(h) for h in (*HEADS, (*REPORT, "MAXIMUM")))
_SELECTORS = {"CELL", "OPEN", "PORTS"}
_REPORT = {"YES", "NO", "UNSATISFIED"}
_SIDES = {"LAYOUT", "SOURCE"}
PREFIX = "semantic.virtual_connect."


def _word(p, i, choices):
    t = p.tokens[i]
    if (t.type == T.IDENT and t.value in choices and p._compact_field_end(i) == i + 1
            and not p._field_definition(i)):
        return t.value
    return None


def _name(p, i, *, virtual=False):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.NUMBER, T.STRING} and t.raw not in {"?", "*", "$", ":", "::"}:
        return None
    if p._field_definition(i):
        return None
    end = i + 1 if t.type == T.STRING else p._compact_field_end(i)
    plain = t.type == T.IDENT and end == i + 1
    if plain and p._field_starts_statement(i):
        return None
    if i != p.pos and virtual:
        # A continuation can precede a complete directive or start a layer operation.
        infix = p._filename_infix(i) if plain else p._directive_infix(i, plain=True)
        if infix:
            return None
    elif i != p.pos and plain and p._segmenter.starts_infix_line(i):
        return None
    p.pos = end
    field = (ast.StringLiteral(t.value) if t.type == T.STRING else
             ast.TraceName("".join(token.raw for token in p.tokens[i:end])))
    return p._finish_node(field, i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    head, args = tuple(words), []
    sides = head == LIST
    while True:
        i = p._next_non_newline_index()
        key = (_word(p, i, _SELECTORS) if head == NAME else _word(p, i, _REPORT) if head == REPORT
               else _word(p, i, _SIDES) if sides else None)
        if key and not (sides and match_tokens(p.tokens, i)):
            p.pos = i + 1
            j = p._next_non_newline_index()
            if key == "CELL" and _word(p, j, {"LIST"}):
                key = "CELL LIST"
                p.pos = j + 1
            elif key == "PORTS" and _word(p, j, {"ONLY"}):
                key = "PORTS ONLY"
                p.pos = j + 1
            fields = []
            if key in {"CELL", "CELL LIST"}:
                while not _word(p, j := p._next_non_newline_index(), _SELECTORS):
                    value = _name(p, j, virtual=True)
                    if value is None:
                        break
                    fields.append(value)
                    if key == "CELL LIST":
                        break
            args.append(p._finish_node(ast.GeometryOption(key, fields), i))
        else:
            field = _name(p, i, virtual=True)
            if field is None:
                break
            args.append(field)
            sides = False
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def name(field):
    return field.value if isinstance(field, ast.StringLiteral) else field.name


def bare_nets(node):
    for field in node.arguments:
        if isinstance(field, ast.GeometryOption):
            break
        if isinstance(field, ast.TraceName):
            yield field


def list_fields(node):
    args = node.arguments
    i = 0
    while i < len(args) and isinstance(args[i], ast.GeometryOption):
        i += 1
    return args[:i], args[i:]


def _check_name(v, field, cell=False):
    if not name(field):
        v.error(PREFIX + "empty_name", "Expected a nonempty name", field)
    elif cell and isinstance(field, ast.TraceName) and "*" in field.name:
        v.error(PREFIX + "cell_wildcard", "Cell names containing * must be quoted", field)


def validate(v, node):
    head, args = tuple(node.keywords), node.arguments
    if head == REPORT:
        flags = tuple(f.kind if isinstance(f, ast.GeometryOption) else None for f in args)
        if flags not in {("NO",), ("YES",), ("YES", "UNSATISFIED")}:
            i = 2 if flags[:2] == ("YES", "UNSATISFIED") else int(flags[:1] in {("NO",), ("YES",)})
            v.error(PREFIX + "report", "Expected NO or YES [UNSATISFIED]", args[i] if args else node)
        return
    if head == LIST:
        sides, fields = list_fields(node)
        if tuple(f.kind for f in sides) not in {(), ("LAYOUT",), ("SOURCE",), ("LAYOUT", "SOURCE")}:
            v.error(PREFIX + "list_side", "Expected LAYOUT, SOURCE or LAYOUT SOURCE", sides[-1])
        if len(fields) < 2:
            v.error(PREFIX + "list_fields", "LVS CELL LIST requires a list name and at least one cell", node)
        for i, f in enumerate(fields):
            _check_name(v, f, cell=i > 0)
        return
    if not args or isinstance(args[0], ast.GeometryOption):
        v.error(PREFIX + "missing_net", "Expected at least one net name", node)
    seen = set()
    for i, f in enumerate(args):
        if not isinstance(f, ast.GeometryOption):
            if seen and "PORTS ONLY" not in seen:
                v.error(PREFIX + "extra_name", "Net names must precede selectors", f)
            _check_name(v, f)
            continue
        key = f.kind
        if key in seen:
            v.error(PREFIX + "duplicate_option", "Repeated virtual connection option", f)
        if key == "PORTS ONLY" and (seen or i + 1 != len(args)):
            v.error(PREFIX + "ports_only", "PORTS ONLY must be last and cannot be combined with other options", f)
        if key == "PORTS":
            v.error(PREFIX + "ports_only", "Expected ONLY after PORTS", f)
        if key in {"CELL", "CELL LIST"}:
            if not f.arguments:
                v.error(PREFIX + "missing_selector", "Expected a name after " + key, f)
            for value in f.arguments:
                _check_name(v, value, cell=key == "CELL")
        seen.add(key)


class Configuration:
    """Collect providers first: a depth setting or list may follow the use."""

    def __init__(self):
        self.depth = set(), set()
        self.lists = {}
        self.members = {}
        self.singletons = {}

    def collect(self, node, words, region, certain):
        if words[:3] == DEPTH:
            if words == (*DEPTH, "ALL") and not node.arguments:
                _remember(self.depth, region, certain)
            return DEPTH
        if words[:4] == BOX_COLON:
            return BOX_COLON
        if words == LIST:
            _, fields = list_fields(node)
            if len(fields) >= 2 and name(fields[0]):
                paths = self.lists.setdefault(ascii_name_key(name(fields[0])), (set(), set()))
                _remember(paths, region, certain)
            return LIST
        return words if words == NAME else None

    def check(self, v, node, words, region, certain):
        if words == LIST:
            _, fields = list_fields(node)
            local = set()
            for f in fields[1:]:
                spelling = name(f)
                if not spelling or "*" in spelling or "$" in spelling or spelling in local:
                    continue  # Wildcard membership depends on the actual design.
                local.add(spelling)
                paths = self.members.setdefault(spelling, (set(), set()))
                if coverage(paths[1], region):
                    report = v.error if certain and coverage(paths[0], region) == 2 else v.warning
                    report(PREFIX + "duplicate_cell", "The same cell name appears in multiple LVS CELL LIST statements", f)
                _remember(paths, region, certain)
            return
        if words != NAME:
            if certain:
                prior = self.singletons.setdefault(words, set())
                level = coverage(prior, region)
                if level:
                    (v.error if level == 2 else v.warning)(PREFIX + "duplicate", "This configuration can be specified only once", node)
                prior.add(region)
            return
        if any(isinstance(f, ast.GeometryOption) and f.kind.startswith("PORTS") for f in node.arguments):
            return  # A locally invalid selector has no meaningful cell scope.
        scoped = False
        for f in node.arguments:
            if not isinstance(f, ast.GeometryOption) or f.kind not in {"CELL", "CELL LIST"} or not f.arguments:
                continue
            if not scoped:
                _require(v, self.depth, region, certain, f, "depth", "Cell selectors require VIRTUAL CONNECT DEPTH ALL")
                scoped = True
            if f.kind == "CELL LIST":
                site = f.arguments[0]
                if name(site):
                    _require(v, self.lists.get(ascii_name_key(name(site)), ((), ())), region, certain, site,
                             "cell_list", "No matching LVS CELL LIST")


def _remember(paths, region, certain):
    paths[1].add(region)
    if certain:
        paths[0].add(region)


def _require(v, paths, region, certain, site, code, message):
    if coverage(paths[0], region) != 2:
        report = v.error if certain and not coverage(paths[1], region) else v.warning
        report(PREFIX + code, message, site)
