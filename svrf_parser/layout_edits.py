"""Bounded readers for layout text, layer and cell edits."""

from . import ast
from .layout_cell_lists import cell_field, local_owner, name_value, valid_name
from .measurement_fields import head, no_extra_field
from .preprocessor_guards import coverage
from .rule_groups import closed_string
from .semantic_layer_sets import OriginalLayerSets
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T

RENAME_TEXT = ("LAYOUT", "RENAME", "TEXT")
IGNORE_TEXT = ("LAYOUT", "IGNORE", "TEXT")
IGNORE_LAYER = ("LAYOUT", "IGNORE", "LAYER")
RENAME_CELL = ("LAYOUT", "RENAME", "CELL")
HEADS = {RENAME_TEXT, IGNORE_TEXT, IGNORE_LAYER, RENAME_CELL}
RENAME_ALL = ("LAYOUT", "RENAME", "ALL")
PRIMARIES = {("LAYOUT", "PRIMARY"), ("LAYOUT", "PRIMARY2")}
_PREFIX = "semantic.layout_edit."
_KEYS = {"BY", "TO", "CELL", "DATABASE", "RULES"}


def _edit(p, i):
    t = p.tokens[i]
    if p._field_definition(i):
        return None
    if t.type == T.STRING:
        if not closed_string(t.raw):
            p._field_error("Unterminated layout text edit", i)
        value = t.value
    elif t.type == T.IDENT and t.raw.count(t.raw[0]) == 3 and not p._field_starts_statement(i):
        value = t.raw
    else:
        return None
    if not value or value[0].isspace() or value.count(value[0]) != 3:
        p._field_error("Expected three matching delimiters in a layout text edit", i)
    _, search, replacement, flags = value.split(value[0])
    if not search:
        p._field_error("Expected a nonempty layout text search expression", i)
    p.pos = i+1
    return p._finish_node(ast.LayoutTextEdit(value[0], search, replacement, flags), i)


def valid_flags(flags):
    seen = set()
    i = 0
    while i < len(flags):
        ch = flags[i]
        i += 1
        if "0" <= ch <= "9":
            start = i-1
            while i < len(flags) and "0" <= flags[i] <= "9":
                i += 1
            if not flags[start:i].strip("0"):
                return False
            group = "g"
        elif ch == "M":
            if i == len(flags) or flags[i].isspace():
                return False
            i += 1
            group = ch
        elif ch in "gebim":
            group = "e" if ch == "b" else "i" if ch == "m" else ch
        else:
            return False
        if group in seen:
            return False
        seen.add(group)
    return True


def _text_fields(p, rename):
    args = []
    if rename:
        while (edit := _edit(p, p._next_non_newline_index())) is not None:
            args.append(edit)
    has_edits = bool(args)
    seen = set()
    while True:
        i = p._next_non_newline_index()
        if not head(p, i, _KEYS):
            break
        key = p.tokens[i].value
        p.pos = i+1
        values = []
        if key in {"CELL", "BY", "TO"}:
            if key == "TO" and (not rename or not args or getattr(args[-1], "kind", "") != "BY LAYER"):
                p._field_error("TO requires BY LAYER in LAYOUT RENAME TEXT", i)
            second = {"CELL": "LIST", "BY": "LAYER"}.get(key)
            if second and not p._take_field_token(T.IDENT, second):
                p._field_error("Expected "+second+" after "+key)
            j = p._next_non_newline_index()
            if key != "CELL" and p.tokens[j].type == T.NUMBER and not p._field_definition(j):
                p.pos = j+1
                value = p._finish_node(ast.NumberLiteral(p.tokens[j].value), j)
            else:
                value = cell_field(p, j, _KEYS, layer=key != "CELL", list_name=key == "CELL")
            if value is None:
                p._field_error("Expected a cell list name" if key == "CELL" else "Expected a layout text layer", j)
            values.append(value)
            if second:
                key += " "+second
        args.append(p._finish_node(ast.GeometryOption(key, values), i))
        seen.add(key)
    if rename and not has_edits and "TO" not in seen:
        p._field_error("LAYOUT RENAME TEXT requires a substitution or BY LAYER with TO")
    if not rename and "CELL LIST" not in seen:
        p._field_error("LAYOUT IGNORE TEXT requires CELL LIST")
    return args


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    mode = tuple(words)
    args = []
    if mode == IGNORE_LAYER:
        i = p._next_non_newline_index()
        if p._take_field_token(T.IDENT, "INVERSE"):
            args.append(p._finish_node(ast.GeometryOption("INVERSE", []), i))
        first = len(args)
        while True:
            i = p._next_non_newline_index()
            layer = cell_field(p, i, {"INVERSE"}, layer=True)
            if layer is None:
                break
            if p.tokens[i].type == T.NUMBER and p.pos == i+1:
                layer = p._finish_node(ast.NumberLiteral(p.tokens[i].value), i)
            args.append(layer)
        if len(args) == first:
            p._field_error("LAYOUT IGNORE LAYER requires a layer name")
    elif mode == RENAME_CELL:
        for _ in range(2):
            args.append(p._located_literal_field(path=False, required="LAYOUT RENAME CELL requires two cell names"))
        i = p._next_non_newline_index()
        if not (p.tokens[i].type == T.IDENT and p._field_starts_statement(i) and p._compact_field_end(i, path=True) == i+1):
            if (path := p._located_literal_field(path=True)) is not None:
                args.append(path)
    else:
        args = _text_fields(p, mode == RENAME_TEXT)
    no_extra_field(p, " ".join(words))
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            for item in arg.arguments:
                yield arg.kind in {"BY LAYER", "TO"}, item
        else:
            pattern = isinstance(arg, ast.StringLiteral) and "*" in arg.value
            yield tuple(node.keywords) == IGNORE_LAYER and not pattern, arg


def _report(v, regions, query, code, message, site):
    level = coverage(regions, query)
    if level:
        (v.error if level == 2 else v.warning)(_PREFIX+code, message, site)


def _layer(v, site, mode, scope, query):
    if isinstance(site, ast.NumberLiteral):
        if mode == "IGNORE":
            v.error(_PREFIX+"layer_name", "LAYOUT IGNORE LAYER requires a name, not a number", site)
        else:
            validate_original_operand(v, site, scope, mode, _PREFIX)
        return
    name = name_value(site)
    if not name:
        v.error(_PREFIX+"layer_name", "Expected a nonempty layer name", site)
    elif mode != "IGNORE" or "*" not in name:
        if isinstance(site, ast.StringLiteral) or not name.startswith("$"):
            v._warn_unknown_layer(_PREFIX+"unknown_layer", name, site, scope, named=True)
        validate_original_operand(v, site, scope, mode, _PREFIX)
        if mode == "TO":
            level = v.layout_edits.destination_status(v.symbol_table, name, query)
            if level:
                (v.error if level == 2 else v.warning)(_PREFIX+"destination_set",
                            "TO requires a single original layer, not a layer set", site)


def _check_text(v, node, scope, query):
    seen = set()
    for arg in node.arguments:
        if isinstance(arg, ast.LayoutTextEdit):
            if not valid_flags(arg.flags):
                v.error(_PREFIX+"flags", "Invalid or conflicting substitution flags", arg)
            continue
        if arg.kind in seen:
            v.error(_PREFIX+"repeated", "Repeated layout text option", arg)
        seen.add(arg.kind)
        if arg.kind == "CELL LIST":
            site, = arg.arguments
            name = name_value(site)
            namespace = local_owner(site, scope)
            if namespace is None and not valid_name(name):
                v.error(_PREFIX+"list_name", "Invalid layout cell list name", site)
            elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
                v.cell_lists.use(site, name, scope.branch_path, _PREFIX, namespace=namespace)
        elif arg.kind in {"BY LAYER", "TO"}:
            _layer(v, arg.arguments[0], arg.kind, scope, query)


class LayoutEdits:
    def __init__(self):
        self.ignored = {}
        self.sources = {}
        self.top_renames = {}
        self.rename_all = {}
        self.primaries = []
        self.sets = None

    def destination_status(self, table, destination, query):
        # Build the guarded alias index only for decks with a named TO destination.
        if self.sets is None:
            self.sets = OriginalLayerSets(table.guards.root)
            for name in table.layers.keys() | table.additional_originals.keys():
                for path, decl in table.original_definitions(name):
                    if (region := table.guards.resolve(path)) is not None:
                        self.sets.define(decl, region)
            self.sets.fold_definitions()
        return self.sets.set_status(destination, query)

    def record(self, v, node, words, scope):
        query = v.symbol_table.guards.resolve(scope.branch_path)
        if query is None:
            return
        owner, args = scope.macro_owner, node.arguments
        if words == IGNORE_LAYER:
            inverse = isinstance(args[0], ast.GeometryOption)
            _report(v, self.ignored.get((owner, not inverse), ()), query, "inverse",
                    "Cannot mix normal and INVERSE LAYOUT IGNORE LAYER", args[0])
            self.ignored.setdefault((owner, inverse), set()).add(query)
            for layer in args[int(inverse):]:
                _layer(v, layer, "IGNORE", scope, query)
        elif words == RENAME_CELL:
            for value in args:
                if not value.value:
                    v.error(_PREFIX+"empty", "Expected a nonempty cell name or filename", value)
            source, target = args[:2]
            if not source.value or "$" in source.value or owner and source.value.upper() in owner.params:
                return
            key = owner, source.value
            prior = self.sources.setdefault(key, set())
            _report(v, prior, query, "duplicate_cell", "Cell already has a rename declaration", source)
            prior.add(query)
            if len(args) == 2 and target.value and target.value != source.value and "$" not in target.value:
                self.top_renames.setdefault(key, set()).add(query)
        elif words == RENAME_ALL:
            if args == ["YES"]:
                self.rename_all.setdefault(owner, set()).add(query)
        elif words in PRIMARIES:
            if args and isinstance(args[0], (ast.TraceName, ast.StringLiteral)):
                self.primaries.append((args[0], owner, query))
        else:
            _check_text(v, node, scope, query)

    def finish(self, v):
        for site, owner, query in self.primaries:
            name = site.name if isinstance(site, ast.TraceName) else site.value
            if isinstance(site, ast.StringLiteral) and "*" in name:
                _report(v, self.rename_all.get(owner, ()), query, "wildcard",
                        "LAYOUT RENAME ALL YES does not allow a wildcard primary", site)
            elif "*" not in name:
                _report(v, self.top_renames.get((owner, name), ()), query, "primary",
                        "Specify the target cell name as the layout primary", site)
