"""Invocation-order projection of whole LVS configuration statements.

The source tree remains a declaration/call tree. Only a call that can reach
a relevant statement needs an instance; unrelated geometry is not expanded.
"""

from collections import defaultdict
from copy import copy
from dataclasses import dataclass

from . import ast, virtual_connect
from .lexer import Lexer
from .macro_arguments import signed_literal
from .name_syntax import ascii_name_key as fold
from .numeric_expression import constant_number
from .preprocessor_guards import GuardIndex, compatible, configuration_rows, coverage, guaranteed, intersection, split_query
from .tokens import TokenType as T


def selected(n):
    if isinstance(n, ast.TraceProperty):
        return True
    if isinstance(n, ast.Directive):
        w = tuple(n.keywords)
        return (w == virtual_connect.LIST or w[:2] in {("VIRTUAL","CONNECT"), ("LAYOUT","CASE"), ("SOURCE","CASE")}
                or w[:3] == ("LVS","COMPARE","CASE"))
    return False


def depends_on_formals(node, definition):
    """Defer local checks whose grammar can change after substitution."""
    if definition is None or not definition.params:
        return False
    names = {fold(p) for p in definition.params}
    return any(t.type == T.IDENT and fold(t.raw) in names
               for t in Lexer(node.source_text or "", recover_invalid=True).tokens())


def _blocks(n):
    if isinstance(n, ast.IfDef):
        return (n.then_body, n.else_body)
    if isinstance(n, ast.IfExpr):
        return (n.then_body, *(b for _, b in n.elseifs), n.else_body)
    if isinstance(n, (ast.EncryptedBlock, ast.TvfScript)) and n.parse_status in {"plaintext", "literal"}:
        return (n.body,)
    return ()


def _leaves(rows):
    stack = [iter(rows)]
    while stack:
        n = next(stack[-1], None)
        if n is None:
            stack.pop()
        elif arms := _blocks(n):
            stack.extend(iter(b) for b in reversed(arms) if b)
        else:
            yield n


def _barrier(n):
    return (isinstance(n, (ast.Define, ast.Include, ast.ErrorNode, ast.EncryptedBlock, ast.TvfScript))
            or isinstance(n, ast.Directive) and n.keywords[:1] in (["#UNDEFINE"], ["#PRAGMA"]))


def _closure(names, parents):
    seen, stack = set(names), list(names)
    while stack:
        for parent in parents.get(stack.pop(), ()):
            if parent not in seen:
                seen.add(parent)
                stack.append(parent)
    return seen


@dataclass(slots=True, eq=False)
class _Frame:
    definition: object
    parent: object
    call: object
    args: dict
    serial: int
    function: bool


@dataclass(slots=True, eq=False)
class _Event:
    node: object
    frame: object
    limit: bool = False


@dataclass(slots=True)
class _Arg:
    text: str
    site: object
    number: float | None = None


def _enabled(owners, region):
    pending = [region]
    while pending:
        r = pending.pop()
        level = coverage(owners,r)
        if level == 2:
            yield r
        elif level:
            witness = next(o for o in owners if compatible(o,r) and not guaranteed(o,r))
            pending.extend(split_query(r,witness))


class Projection:
    LIMIT = 65536

    def __init__(self, statements):
        self.defs = defaultdict(list)
        roots, parents, effects, impure = set(), defaultdict(set), set(), set()
        for n in _leaves(statements):
            if isinstance(n, ast.MacroCall):
                roots.add(fold(n.name))
            elif isinstance(n, ast.DMacro):
                self.defs[fold(n.name)].append(n)
        self.active = False
        if not roots.intersection(self.defs):
            return
        for name, definitions in self.defs.items():
            for d in definitions:
                for n in _leaves(d.body):
                    if selected(n):
                        effects.add(name)
                    elif isinstance(n, ast.MacroCall):
                        target = fold(n.name)
                        parents[target].add(name)
                        if target not in self.defs:
                            impure.add(name)
                    elif _barrier(n):
                        impure.add(name)
        self.effects = _closure(effects, parents)
        if not roots.intersection(self.effects):
            return
        self.active = True
        self.impure = _closure(impure, parents)
        self.tokens = {}
        self.serial = 0
        self.local_prefix = None
        self.statements = statements
        self.rows = self._build(statements)

    def _local(self, frame, name):
        if self.local_prefix is None:
            prefix = "__SVRF_CALL_LOCAL_"
            texts = [fold(n.source_text or "") for n in self.statements]
            while any(prefix in text for text in texts):
                prefix += "_"
            self.local_prefix = prefix
        # Encode the name so punctuation, quotes and nested calls cannot alias.
        return '"'+self.local_prefix+str(frame.serial)+"_"+fold(name).encode("utf-8").hex()+'"'

    def _render(self, n, frame):
        source = n.source_text or ""
        tokens = self.tokens.get(n)
        if tokens is None:
            tokens = self.tokens[n] = Lexer(source, recover_invalid=True).tokens()
        pieces, spans, pos, length = [], [], 0, 0
        for t in tokens:
            if t.type == T.IDENT and fold(t.raw) in frame.args:
                arg = frame.args[fold(t.raw)]
                value, site = arg.text, arg.site
            elif t.type == T.STRING and fold(t.value).startswith("LOCAL(") and t.value.endswith(")") and t.value[6:-1]:
                value, site = self._local(frame, t.value[6:-1]), frame.call
            else:
                continue
            pieces.append(source[pos:t.offset])
            length += t.offset-pos
            pieces.append(value)
            spans.append((length, length+len(value), site))
            length += len(value)
            pos = t.end_offset
        pieces.append(source[pos:])
        return "".join(pieces), spans

    def _argument(self, n, outer):
        if outer and isinstance(n, ast.LayerRef) and fold(n.name) in outer.args:
            return outer.args[fold(n.name)]
        text, spans = self._render(n, outer) if outer else (n.source_text or "", ())
        site = spans[0][2] if spans else outer.call if outer else n
        value = None
        if isinstance(n, ast.MacroNumericArgument) or signed_literal(n):
            def lookup(ref):
                arg = outer.args.get(fold(ref.name)) if outer else None
                return arg.number if arg else None
            expr = n.expression if isinstance(n, ast.MacroNumericArgument) else n
            value = constant_number(expr, lookup=lookup)
            if value is not None:
                text = format(value, ".17g")
            else:
                return None
        elif isinstance(n, ast.NumberLiteral):
            value = constant_number(n)
        elif not isinstance(n, (ast.LayerRef, ast.StringLiteral)):
            return None
        return _Arg(text, site, value)

    def _build(self, statements):
        out = []
        stack = [(iter(statements), out, None)]
        while stack:
            stream, dest, frame = stack[-1]
            n = next(stream, None)
            if n is None:
                stack.pop()
                continue
            if arms := _blocks(n):
                if len(arms) == 1 and not isinstance(n, ast.IfExpr):
                    stack.append((iter(arms[0]),dest,frame))
                    continue
                h = copy(n)
                bodies = [[] for _ in arms]
                h.then_body, h.else_body = bodies[0], bodies[-1]
                if isinstance(n, ast.IfExpr):
                    h.elseifs = [(expr,b) for (expr,_),b in zip(n.elseifs,bodies[1:-1])]
                elif frame:
                    for k in ("name","value"):
                        old = getattr(h,k)
                        if old and fold(old) in frame.args:
                            setattr(h,k,frame.args[fold(old)].text)
                dest.append(h)
                stack.extend((iter(body),new,frame) for body,new in reversed(list(zip(arms,bodies))) if body)
            elif isinstance(n, ast.DMacro):
                if frame is None:
                    dest.append(_Event(n,None))
            elif isinstance(n, ast.MacroCall):
                name = fold(n.name)
                if name not in self.effects:
                    if name not in self.defs or name in self.impure:
                        dest.append(n)
                    continue
                if frame is None:
                    left, limited = self.LIMIT, False
                if left == 0:
                    if not limited:
                        dest.append(_Event(frame.call if frame else n,frame,True))
                        limited = True
                    continue
                choices = []
                for d in self.defs[name]:
                    if not left:
                        if not limited:
                            dest.append(_Event(frame.call if frame else n,frame,True))
                            limited = True
                        break
                    if len(d.params)!=len(n.arguments) or len({fold(p) for p in d.params})!=len(d.params):
                        continue
                    cur = frame
                    while cur and cur.definition is not d:
                        cur = cur.parent
                    if cur:
                        continue
                    left -= 1
                    self.serial += 1
                    args = {fold(p): self._argument(a,frame) for p,a in zip(d.params,n.arguments)}
                    if any(arg is None for arg in args.values()):
                        continue
                    child = _Frame(d,frame,frame.call if frame else n,args,self.serial,n.kind=="FMACRO")
                    choices.append((iter(d.body),dest,child))
                stack.extend(reversed(choices))
            elif selected(n) or isinstance(n, ast.Directive) and n.keywords[:1] == ["#USING"]:
                dest.append(_Event(n,frame))
            elif _barrier(n):
                if frame and isinstance(n, ast.Define) and fold(n.name) in frame.args:
                    n = copy(n)
                    n.name = frame.args[fold(n.name)].text
                elif (frame and isinstance(n, ast.Directive) and n.keywords == ["#UNDEFINE"]
                      and len(n.arguments) == 1 and fold(n.arguments[0]) in frame.args):
                    n = copy(n)
                    n.arguments = [frame.args[fold(n.arguments[0])].text]
                dest.append(n)
        return out

    def _instance(self, n, frame):
        from .include_resolver import parse_document
        text, spans = self._render(n, frame)
        doc, errors = parse_document(text, "<macro>")
        def at(a,b):
            return next((s for lo,hi,s in spans if lo<b and a<hi),frame.call)
        errors = errors or (doc.warnings if doc else ())
        if errors:
            first = errors[0]
            return None, at(first.start_offset,first.end_offset) if first.start_offset is not None and first.end_offset is not None else frame.call
        if not doc or len(doc.program.statements) != 1 or not selected(doc.program.statements[0]):
            return None, frame.call
        node = doc.program.statements[0]
        for item in node.walk():
            site = at(item.start_offset,item.end_offset)
            item.set_span(site.line,site.col,site.end_line,site.end_col,site.start_offset,site.end_offset,site.source_text)
            item.filename, item.include_stack = site.filename, site.include_stack
        return node, None

    def events(self, v):
        guards = GuardIndex(self.rows)
        found, using, events = {}, set(), []
        for e,r,c in configuration_rows(self.rows,guards):
            if not isinstance(e,_Event):
                continue
            if isinstance(e.node, ast.DMacro):
                found[e.node] = r,c
            elif isinstance(e.node, ast.Directive) and e.node.keywords[:1] == ["#USING"]:
                if not e.frame and e.node.keywords == ["#USING","KEYWORD"] and e.node.arguments == ["FMACRO"] and c:
                    using.add(r)
            else:
                events.append((e,r,c))
        for e,r,c in events:
            frame, function = e.frame, False
            while frame and r is not None:
                d = frame.definition
                if d not in found:
                    r = None
                    break
                owner, sure = found[d]
                r = intersection(r,owner)
                if r is not None and any(other is not d and other in found and compatible(found[other][0],r)
                                         for other in self.defs[fold(d.name)]):
                    r = None  # A duplicate definition is already diagnosed; do not execute both.
                c &= sure
                function |= frame.function
                frame = frame.parent
            if r is None:
                continue
            regions = [r] if not function else list(_enabled(using,r))
            if not regions:
                continue
            if e.limit:
                v.warning("semantic.macro.configuration_limit","Macro configuration expansion limit reached",e.node)
                continue
            node, invalid = self._instance(e.node,e.frame) if e.frame else (e.node,None)
            if invalid:
                v.error("semantic.macro.configuration_syntax","Macro arguments do not form a configuration statement",invalid)
                continue
            local_check = bool(e.frame) and any(t.type == T.IDENT and fold(t.raw) in e.frame.args
                                                for t in self.tokens[e.node])
            for region in regions:
                yield node,region,c,local_check
                local_check = False
