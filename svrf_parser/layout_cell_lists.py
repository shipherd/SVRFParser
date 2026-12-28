"""Layout cell list declarations, selectors and consumers."""

from . import ast
from .measurement_fields import atom_end, head
from .rule_groups import closed_string
from .semantic_macros import guarded_cycle_sites
from .symbol_availability import Availability
from .tokens import TokenType as T

DECLARE = ("LAYOUT", "CELL", "LIST")
PRESERVE = ("LAYOUT", "PRESERVE", "CELL", "LIST")
HEADS = {DECLARE, PRESERVE, ("PEX", "PRESERVE", "CELL", "LIST")}
_FILTERS = {"TEXTED", "LVS_BOX_BLACK", "LVS_BOX_REGULAR"}
_OPTIONS = _FILTERS | {"BY"}
_PREFIX = "semantic.cell_list."


def name_value(node):
    return node.name if isinstance(node, ast.LayerRef) else node.value


def valid_name(name):
    return bool(name and name.isascii() and name[0].isalpha()
                and all(c.isalnum() or c == "_" for c in name))


def local_owner(site, scope):
    """LOCAL(name) denotes one private name per macro invocation, not a global declaration."""
    if scope.macro_owner and isinstance(site, ast.StringLiteral):
        text = site.value
        if text[:6].upper() == "LOCAL(" and text.endswith(")") and valid_name(text[6:-1]):
            return scope.macro_owner
    return None


def regex_suffix(pattern):
    """Return the optional flags after the last unescaped delimiter outside a bracket expression."""
    start = 2 if pattern.startswith("!/") else 1
    first = special = None
    last = None
    i = start
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if special:
            if pattern.startswith(special+"]",i):
                special = None
                i += 1
        elif first is not None:
            if c == "[" and pattern[i+1:i+2] in (":", "=", "."):
                special = pattern[i+1]
                i += 1
            elif c == "]" and i > first:
                first = None
        elif c == "[":
            first = i+1+int(pattern[i+1:i+2] == "^")
        elif c == "/":
            last = i
        i += 1
    return pattern[last+1:] if last is not None else ""


def cell_field(p, i, options, *, layer=False, list_name=False):
    """Read one located literal, stopping before an option or independent statement."""
    t = p.tokens[i]
    keyword = head(p,i,options)
    if (p._field_definition(i) or not list_name and keyword or
            t.type not in {T.STRING, T.IDENT, T.NUMBER} and t.raw not in {"!", "$", "*", "/", "&"}):
        return None
    end = i+1 if t.type == T.STRING else p._compact_field_end(i)
    if layer and t.type == T.IDENT and p.tokens[p._next_non_newline_index(i+1)].raw in {":", "::"}:
        p.pos = i
        return p._finish_node(ast.LayerRef(p._parse_name()), i)
    if (t.type == T.IDENT and end == i+1 and not (list_name and keyword) and
            (p._field_starts_statement(i) or i != p.pos and p._segmenter.starts_infix_line(i))):
        return None
    p.pos = i
    if t.type == T.STRING:
        p.pos += 1
        return p._finish_node(ast.StringLiteral(t.value), i)
    if any(x.raw in {"*", "/", "&"} for x in p.tokens[i:end]) or t.raw == "!" and end == i+1:
        message = "Layer patterns must be quoted" if layer else "Cell wildcards, regexes and list references must be quoted"
        if options is _OPTIONS:
            _issue(p, i, message)
        p._field_error(message, i)
    value = "".join(x.raw for x in p.tokens[i:end])
    p.pos = end
    return p._finish_node(ast.LayerRef(value.upper() if layer else value), i)


def _issue(p, i, message):
    from .layer_fields import issue
    issue(p, i, message)


def _boundary(p, i):
    from .drc_print import _postfix
    from .layer_fields import boundary

    # Keep a field before a complete prefix operation, but not the left
    # operand of an infix operation or a postfix measurement.
    if boundary(p, i):
        return True
    end = atom_end(p, i)
    return end is not None and _postfix(p, end)


def _list_field(p, i, *, list_name=False):
    if p.tokens[i].type == T.STRING and not closed_string(p.tokens[i].raw):
        _issue(p, i, "Unterminated cell list field")
    # Ownership was resolved above, including a wrapped name before BY LAYER.
    p.pos = i
    value = cell_field(p, i, _OPTIONS, list_name=list_name)
    if value is None:
        _issue(p, i, "Expected a literal cell list name" if list_name else "Expected a cell pattern")
    return value


def _layer(p, i):
    from .layer_fields import operand

    t = p.tokens[i]
    if t.raw == "$" and p.tokens[i+1].type == T.IDENT and t.end_offset == p.tokens[i+1].offset:
        return cell_field(p, i, _OPTIONS, layer=True)
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a layer name in BY LAYER")
    return operand(p, i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    if _boundary(p, i):
        _issue(p, i, "Expected a literal cell list name")
    args = [_list_field(p, i, list_name=True)]
    declaration = tuple(words) == DECLARE
    selected = filtered = False
    while not _boundary(p, i := p._next_non_newline_index()):
        key = p.tokens[i].value if head(p,i,_OPTIONS) else None
        if key == "BY" and declaration:
            if selected or filtered:
                p._field_error("BY LAYER cannot be combined with cell patterns or filters", i)
            p.pos = i+1
            if not p._take_field_token(T.IDENT, "LAYER"):
                p._field_error("Expected LAYER after BY", p._next_non_newline_index())
            layers = []
            while not _boundary(p, j := p._next_non_newline_index()) and not head(p, j, _OPTIONS):
                layers.append(_layer(p, j))
            if not layers:
                _issue(p, j, "BY LAYER requires a layer name")
            args.append(p._finish_node(ast.GeometryOption("BY LAYER", layers), i))
            selected = True
        elif key in _FILTERS and declaration:
            if not selected:
                p._field_error("LAYOUT CELL LIST requires a pattern or BY LAYER", i)
            p.pos = i+1
            args.append(p._finish_node(ast.GeometryOption(key, []), i))
            filtered = True
        else:
            if not declaration or filtered:
                _issue(p, i, "Unexpected extra cell list field")
            args.append(_list_field(p, i))
            selected = True
    if declaration and not selected:
        _issue(p, i, "LAYOUT CELL LIST requires a pattern or BY LAYER")
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def check_exact_list(v, site, scope, prefix):
    name = name_value(site)
    namespace = local_owner(site, scope)
    if namespace is None and not valid_name(name):
        v.error(prefix+"list_name", "Invalid layout cell list name", site)
    elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
        v.cell_lists.use(site,name,scope.branch_path,prefix,exact=True,namespace=namespace)


class CellLists:
    def __init__(self):
        self.definitions = {}
        self.uses = []
        self.preserved = []

    def use(self, site, name, path, prefix, *, exact=False, owner=None, namespace=None):
        self.uses.append((site, name, path, prefix, exact, owner, namespace))

    def finish(self, v):
        graph = {}
        for site, name, path, prefix, exact, owner, namespace in self.uses:
            choices = self.definitions.get((namespace, name.upper()), ())
            if exact:
                choices = [(p, n) for p, n in choices if name_value(n.arguments[0]) == name]
            status = v.symbol_table.cover((p for p, _ in choices), path)
            if status == Availability.CONDITIONAL:
                v.warning(prefix+"conditional_cell_list", "Cell list exists on only some paths", site)
            elif status != Availability.DEFINITE:
                v.warning(prefix+"unknown_cell_list", "No matching LAYOUT CELL LIST", site)
            if owner is not None:
                graph.setdefault(owner, []).extend((n, site, p | path) for p, n in choices
                                                    if v.symbol_table.paths_overlap(p, path))
        seen = set()
        for _, site in guarded_cycle_sites(graph, v.symbol_table):
            if site not in seen:
                v.error(_PREFIX+"cycle", "Circular layout cell list reference", site)
                seen.add(site)

    def check(self, v, node, scope):
        words, args = tuple(node.keywords), node.arguments
        site, path = args[0], scope.branch_path
        name = name_value(site)
        namespace = local_owner(site, scope)
        valid = namespace is not None or valid_name(name)
        if not valid:
            v.error(_PREFIX+"name", "Invalid layout cell list name", site)
        if words != DECLARE:
            if words == PRESERVE and not scope.lexical_owners:
                if any(v.symbol_table.paths_overlap(path,p) for p in self.preserved):
                    v.error(_PREFIX+"duplicate_preserve", "LAYOUT PRESERVE CELL LIST may appear only once", site)
                self.preserved.append(path)
            if valid and not (scope.macro_owner and name.upper() in scope.macro_owner.params):
                self.use(site,name,path,_PREFIX,namespace=namespace)
            return
        defined = valid and (namespace is not None or not scope.lexical_owners)
        if defined:
            defs = self.definitions.setdefault((namespace,name.upper()), [])
            if any(v.symbol_table.paths_overlap(path,p) for p, _ in defs):
                v.error(_PREFIX+"duplicate", "Duplicate layout cell list", site)
            defs.append((path,node))
        seen = set()
        for index, arg in enumerate(args[1:]):
            if isinstance(arg, ast.GeometryOption):
                if arg.kind in seen or arg.kind.startswith("LVS_BOX_") and seen & {"LVS_BOX_BLACK","LVS_BOX_REGULAR"}:
                    v.error(_PREFIX+"filter", "Repeated or incompatible cell list filter", arg)
                seen.add(arg.kind)
                if arg.kind == "BY LAYER":
                    for layer in arg.arguments:
                        layer_name = name_value(layer)
                        if not layer_name:
                            v.error(_PREFIX+"layer_name", "Expected a nonempty layer name", layer)
                        elif isinstance(layer, ast.StringLiteral) or not layer_name.startswith("$"):
                            v._warn_unknown_layer(_PREFIX+"unknown_layer",layer_name,layer,scope,named=True)
                continue
            pattern = name_value(arg)
            if not pattern or pattern == "!":
                v.error(_PREFIX+"pattern", "Expected a nonempty cell pattern", arg)
                continue
            if index == 0 and pattern.startswith("!"):
                v.error(_PREFIX+"first_exclusive", "The first cell pattern must be inclusive", arg)
            value = pattern.removeprefix("!")
            if value.startswith("&"):
                if not valid_name(value[1:]):
                    v.error(_PREFIX+"list_reference", "Invalid referenced cell list name", arg)
                elif not (scope.macro_owner and value[1:].upper() in scope.macro_owner.params):
                    self.use(arg,value[1:],path,_PREFIX,owner=node if defined else None)
            elif value.startswith("/"):
                flags = regex_suffix(value)
                if (any(c not in "ebim" for c in flags) or len(set(flags)) != len(flags)
                        or {"e","b"} <= set(flags) or {"i","m"} <= set(flags)):
                    v.error(_PREFIX+"regex_flags", "Invalid or incompatible cell pattern regex flags", arg)
