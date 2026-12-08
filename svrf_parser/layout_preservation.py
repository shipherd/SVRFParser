"""Named original layers whose path or multigon objects are preserved."""

from . import ast
from . import layout_exceptions, result_magnification
from .layout_cell_lists import cell_field, name_value
from .measurement_fields import head, phrase
from .preprocessor_guards import compatible, configuration_rows, coverage
from .semantic_original_layers import require_original
from .tokens import TokenType as T

PATH = ("LAYOUT", "PATH", "LAYER")
MULTIGON = ("LAYOUT", "MULTIGON", "LAYER")
HEADS = {PATH, MULTIGON}
_FORMATS = {"PATH": {"OASIS", "GDS", "GDSII", "GDS2"}, "MULTIGON": {"OASIS", "MFG"}}
_BOTH = ("PATH","MULTIGON")
_INCOMPATIBLE = {("FLATTEN","CELL"), ("FLATTEN","INSIDE","CELL"), ("PUSH","CELL")}
_INCOMPATIBLE.update(("LAYOUT",window,shape) for window in ("WINDOW","WINDEL") for shape in ("CELL","LAYER"))
_ENABLED = {("LAYOUT","MERGE","ON","INPUT","YES"): _BOTH, ("SNAP","OFFGRID","YES"): _BOTH,
            ("LAYOUT","WINDOW","CLIP","YES"): ("PATH",)}


def _setting(words, args):
    if words in result_magnification.HEADS and result_magnification.directional(args):
        return ("PATH",)
    if words in _INCOMPATIBLE:
        return _BOTH
    if words[:1] in {("LAYOUT",),("SNAP",)} and len(words)+len(args)<=5 and all(type(v) is str for v in args):
        return _ENABLED.get((*words,*args), ())
    return ()


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if tuple(words) == PATH and head(p, i, {"SKEW"}):
        p.pos = i+1
        phrase(p, ("PATH", "ONLY"), "SKEW PATH ONLY")
        args.append(p._finish_node(ast.GeometryOption("SKEW PATH ONLY", []), i))
    first = len(args)
    while True:
        i = p._next_non_newline_index()
        if head(p, i, {"SKEW"}):
            p._field_error("SKEW PATH ONLY must precede the path layer names", i)
        if (i != p.pos or len(args) > first) and p._segmenter.starts_infix_line(i):
            break
        field = cell_field(p, i, (), layer=True)
        if field is None:
            break
        if p.tokens[i].type == T.NUMBER and p.pos == i+1:
            p._field_error("Expected a layer name, not a layer number", i)
        if isinstance(field, ast.StringLiteral) and not field.value:
            p._field_error("Expected a nonempty layer name", i)
        args.append(field)
    if len(args) == first:
        p._field_error("Expected an original layer name", i)
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def _matches(pattern, name):
    parts = pattern.split("*")
    if len(parts) == 1:
        return name == pattern
    if not name.startswith(parts[0]) or not name.endswith(parts[-1]):
        return False
    start, end = len(parts[0]), len(name)-len(parts[-1])
    for part in parts[1:-1]:
        at = name.find(part, start, end)
        if at < 0:
            return False
        start = at + len(part)
    return start <= end


class Declarations:
    def __init__(self, statements, guards):
        self.rows, self.systems, self.cache = [], [], {}
        self.events, self.has_settings = [], False
        self.severity_sites = {}
        for node, region, certain in configuration_rows(statements, guards):
            if not isinstance(node, ast.Directive):
                continue
            words = tuple(node.keywords)
            if certain:
                if words in HEADS:
                    self.events.append((node,region,0,(words[1],)))
                elif words == layout_exceptions.SEVERITY and node.arguments[0].name in layout_exceptions.PATH_BLOCKED:
                    self.severity_sites[id(node), region] = len(self.events)
                    self.events.append(None)  # Activated after the severity value is resolved.
                elif kinds := _setting(words,node.arguments):
                    self.events.append((node,region,1,kinds))
                    self.has_settings = True
            if words in HEADS:
                for arg in node.arguments:
                    if not isinstance(arg, ast.GeometryOption):
                        self.rows.append((name_value(arg).upper(), words[1], region, certain, arg))
            elif words[:2] == ("LAYOUT", "SYSTEM"):
                fmt = [*words[2:], *node.arguments]
                self.systems.append((fmt[0] if len(fmt)==1 and isinstance(fmt[0],str) else None, region))

    def block_path(self, node, region):
        i = self.severity_sites.get((id(node), region))
        if i is not None:
            self.events[i] = (node, region, 1, ("PATH",))
            self.has_settings = True

    def kind(self, name, region):
        if not name or region is None:
            return None
        key = name, region
        if key not in self.cache:
            rows = [(kind,r,certain) for pat,kind,r,certain,_ in self.rows if compatible(r,region) and _matches(pat,name)]
            covered = {r for kind,r,certain in rows if certain and all(fmt in _FORMATS[kind] for fmt,s in self.systems
                       if compatible(s,region) and compatible(s,r))}
            kinds = frozenset(k for k,_,_ in rows)
            # Different arms may guarantee preservation without guaranteeing a single object kind.
            conflict = len(kinds)>1 and any(compatible(a,b) and compatible(b,a) for k,a,_ in rows if k=="PATH"
                                            for j,b,_ in rows if j=="MULTIGON")
            self.cache[key] = kinds if covered and not conflict and coverage(covered,region)==2 else None
        return self.cache[key]

    def check_settings(self, v):
        if not self.has_settings:
            return
        seen = [{k:set() for k in _BOTH} for _ in range(2)]
        for event in self.events:
            if event is None:
                continue
            site,region,side,kinds = event
            opposite = seen[1-side]
            level = coverage(set().union(*(opposite[k] for k in kinds)),region)
            if level:
                report = v.error if level==2 else v.warning
                report("semantic.preservation.setting_conflict",
                       "A preserving-layer declaration and this layout setting cannot be active together",site)
            for k in kinds:
                seen[side][k].add(region)

    def conflict(self, kind, name, arg, region):
        rows = set()
        for pat,k,r,certain,site in self.rows:
            if site is arg:
                level = coverage(rows,region)
                return level if certain else min(level,1)
            if k != kind and certain and (name == pat or "*" not in name and _matches(pat,name)
                                          or "*" not in pat and _matches(name,pat)):
                rows.add(r)
        return 0


def validate(v, node, scope):
    region = v.symbol_table.guards.resolve(scope.branch_path)
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            continue
        name = name_value(arg).upper()
        if "*" not in name:
            v._validate_value(arg, scope, context="layer")
            require_original(v,arg,scope,"semantic.preservation.original_layer","Preservation requires an original input layer")
        if v.preservation and not scope.lexical_owners and region is not None:
            level = v.preservation.conflict(node.keywords[1],name,arg,region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.preservation.conflict","A layer cannot be both path- and multigon-preserving",arg)


def source(expr, lookup):
    """Keep the original name through copies; resolve its declaration at the use site."""
    while True:
        if isinstance(expr, ast.UnaryOp) and expr.op == "COPY":
            expr = expr.operand
        elif isinstance(expr, ast.DRCOp) and expr.op == "DFM COPY":
            if any(f.kind in {"REGION", "OUTER", "UNMERGED"} for f in expr.modifiers):
                return ""  # A conversion produces ordinary polygons.
            if len(expr.operands) != 1 or any(f.kind not in {"SELECT","CELL LIST","UID"} for f in expr.modifiers):
                return None
            expr = expr.operands[0]
        else:
            break
    if isinstance(expr, (ast.LayerRef, ast.StringLiteral)):
        return lookup(expr)
    return None
