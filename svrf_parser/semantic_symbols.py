"""Symbol-table and reference helper utilities for semantic validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ast
from .diagnostics import Diagnostic, SEVERITY_ERROR, SEVERITY_WARNING
from .keywords import _DIRECTIVE_HEADS, _DRC_MODIFIERS, _SVRF_KEYWORDS
from .macro_layers import MacroLayers
from .name_syntax import ascii_name_key
from .preprocessor_guards import GuardIndex, compatible, control_key, coverage, guaranteed, source_presence
from .symbol_availability import Availability, guarded_availability

_SCOPE_KINDS = ("layers", "variables", "macros", "groups", "rules", "preprocessor", "pattern_maps")

_SEMANTIC_REFERENCE_SKIP_NAMES = frozenset(
    {
        "ALL",
        "ANCHOR",
        "ANGLED",
        "BAD",
        "BOTTOM",
        "CENTERLINE",
        "CHECKNAME",
        "CELLS",
        "CLUSTER",
        "COMMENT",
        "DIRECTIONAL",
        "DV",
        "DVPARAMS",
        "ENDPOINT",
        "EVEN",
        "FACTOR",
        "FACE",
        "FILE",
        "GLOBALXY",
        "GOOD",
        "HORIZONTAL",
        "IN",
        "INVALID",
        "LABELED",
        "LEFT",
        "LOOP",
        "MAP",
        "MAXIMUM",
        "MEDIUM",
        "MASK0",
        "MASK1",
        "MULTI",
        "NEG",
        "NOFACE",
        "NODAL",
        "NOEMPTY",
        "NOPSEUDO",
        "NUMBER",
        "ODD",
        "OVER",
        "OVERLAP",
        "OUT",
        "POS",
        "RIGHT",
        "SKEW",
        "SQUARES",
        "SPACE",
        "SYNC",
        "SYNCID",
        "TIE",
        "TOP",
        "UNFILTERED",
        "GROUND",
        "POWER",
        "VERTICAL",
        "WELL",
    }
)
_SEMANTIC_PARAMETER_NAME_RE = re.compile(r"^(ANGLE|LENGTH|OPPOSITE)\d+$")
_PROPERTY_BLOCK_IMPLICIT_TERMINALS = frozenset({"B", "D", "G", "NEG", "POS", "S"})


def _node_diagnostic(severity, code, message, node, filename, metadata=None):
    return Diagnostic(
        severity=severity,
        code=code,
        message=message,
        filename=getattr(node, "filename", None) or filename,
        line=getattr(node, "line", 0),
        col=getattr(node, "col", 0),
        end_line=getattr(node, "end_line", 0),
        end_col=getattr(node, "end_col", 0),
        start_offset=getattr(node, "start_offset", 0),
        end_offset=getattr(node, "end_offset", 0),
        snippet=getattr(node, "source_text", None),
        include_stack=getattr(node, "include_stack", ()),
        metadata=metadata,
    )


def _coerce_argument_text(argument):
    if isinstance(argument, ast.StringLiteral):
        return argument.value
    if isinstance(argument, ast.NumberLiteral):
        return str(argument.value)
    if isinstance(argument, (int, float)):
        return str(argument)
    if isinstance(argument, ast.LayerRef):
        return argument.name
    if isinstance(argument, str):
        return argument
    return None


def _normalized_directive_tail(node, prefix_len):
    normalized = [str(part).upper() for part in node.keywords[prefix_len:]]
    for argument in node.arguments:
        text = _coerce_argument_text(argument)
        if text is None:
            return None
        normalized.append(str(text).upper())
    return normalized


@dataclass
class SymbolTable:
    layers: dict = field(default_factory=dict)
    variables: dict = field(default_factory=dict)
    macros: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    rules: dict = field(default_factory=dict)
    preprocessor: dict = field(default_factory=dict)
    _control_writes: dict = field(default_factory=dict, repr=False, compare=False, init=False)
    conditional_layers: set = field(default_factory=set)
    conditional_variables: set = field(default_factory=set)
    conditional_macros: set = field(default_factory=set)
    conditional_groups: set = field(default_factory=set)
    conditional_rules: set = field(default_factory=set)
    conditional_preprocessor: set = field(default_factory=set)
    pattern_maps: dict = field(default_factory=dict)
    conditional_pattern_maps: set = field(default_factory=set)
    local_only_references: set = field(default_factory=set)
    definition_paths: dict = field(default_factory=dict)
    macro_definitions: dict = field(default_factory=dict)
    macro_layers: MacroLayers = field(default_factory=MacroLayers, init=False, repr=False, compare=False)
    additional_originals: dict = field(default_factory=dict)
    guards: GuardIndex | None = field(default=None, repr=False, compare=False)

    def cover(self, paths, branch_path):
        if not self.guards:
            return guarded_availability(paths, branch_path)
        owners = {r for p in paths if (r := self.guards.resolve(p)) is not None}
        if not owners:
            return Availability.ABSENT
        query = self.guards.resolve(branch_path)
        status = coverage(owners, query) if query is not None else 0
        return (Availability.UNAVAILABLE, Availability.CONDITIONAL, Availability.DEFINITE)[status]

    def original_definitions(self, name):
        direct = self.layers.get(name)
        if isinstance(direct, ast.LayerDef):
            yield frozenset(), direct
        yield from self.additional_originals.get(name, ())

    def paths_overlap(self, left, right):
        if not self.guards:
            return all((key, not side) not in right for key, side in left)
        a, b = self.guards.resolve(left), self.guards.resolve(right)
        return a is not None and b is not None and compatible(a, b)

    def availability(self, kinds, name, branch_path=()):
        name = control_key(name) if kinds == ("preprocessor",) else _normalized_scope_name(name)
        if kinds == ("preprocessor",) and name in self._control_writes:
            query = self.guards.resolve(branch_path)
            present = query is not None and source_presence(self._control_writes[name], query)
            if present is None:
                return Availability.CONDITIONAL
            return Availability.DEFINITE if present else Availability.UNAVAILABLE
        if any(name in getattr(self, kind) for kind in kinds):
            return Availability.DEFINITE
        paths = [path for kind in kinds for path in self.definition_paths.get((kind, name), ())]
        if not paths and any(name in getattr(self, f"conditional_{kind}") for kind in kinds):
            return Availability.CONDITIONAL
        return self.cover(paths, branch_path)

    @property
    def layer_like_names(self):
        # GROUP collects rule checks; it does not declare a layer or a layer set.
        return set(self.layers) | self.conditional_layers

    def knows_layer_like(self, name):
        name = _normalized_scope_name(name)
        return name in self.layers or name in self.conditional_layers

    def knows_macro(self, name):
        name = _normalized_scope_name(name)
        return name in self.macros or name in self.conditional_macros

    def knows_variable(self, name):
        name = _normalized_scope_name(name)
        return name in self.variables or name in self.conditional_variables

    def knows_preprocessor(self, name):
        name = control_key(name)
        return name in self.preprocessor or name in self.conditional_preprocessor

    def knows_reference(self, name):
        return self.knows_layer_like(name) or self.knows_variable(name)


@dataclass
class ValidationScope:
    parent: "ValidationScope | None" = None
    layers: set = field(default_factory=set)
    variables: set = field(default_factory=set)
    macros: set = field(default_factory=set)
    groups: set = field(default_factory=set)
    rules: set = field(default_factory=set)
    preprocessor: set = field(default_factory=set)
    defer_variable_order: bool = False
    symbol_table: SymbolTable | None = None
    branch_path: frozenset = frozenset()
    lexical_owners: tuple = ()
    macro_owner: ast.DMacro | None = None
    in_rule: bool = False
    in_property: bool = False
    # Guarded writes share a history across preprocessor arms, not lexical scopes.
    rdb_defaults: dict = field(default_factory=dict)
    pattern_maps: set = field(default_factory=set)
    conditional: dict = field(default_factory=dict)
    conditional_paths: dict = field(default_factory=dict)

    @classmethod
    def from_symbol_table(cls, symbol_table):
        # Layers permit forward lookup; variables enter scope in source order.
        return cls(
            layers=set(symbol_table.layers),
            macros=set(symbol_table.macros),
            groups=set(symbol_table.groups),
            rules=set(symbol_table.rules),
            preprocessor=set(symbol_table.preprocessor),
            pattern_maps=set(symbol_table.pattern_maps),
            symbol_table=symbol_table,
        )

    def child(self, branch=None, *, owner=None):
        path = self.branch_path if branch is None else self.branch_path | {branch}
        return ValidationScope(
            parent=self, defer_variable_order=self.defer_variable_order,
            symbol_table=self.symbol_table, branch_path=frozenset(path), macro_owner=self.macro_owner, in_rule=self.in_rule,
            lexical_owners=self.lexical_owners if owner is None else (*self.lexical_owners, id(owner)),
            in_property=self.in_property or isinstance(owner, ast.PropertyBlock),
            rdb_defaults=self.rdb_defaults if branch is not None else self.rdb_defaults.copy(),
        )

    def merge_branches(self, branches):
        for kind in _SCOPE_KINDS:
            definite = set.intersection(*(getattr(branch, kind) for branch in branches))
            possible = set.union(*(getattr(branch, kind) | branch.conditional.get(kind, set())
                                   for branch in branches))
            getattr(self, kind).update(definite)
            self.conditional.setdefault(kind, set()).update(possible - definite)
            self.conditional[kind].difference_update(getattr(self, kind))
            for name in possible - definite:
                sites = self.conditional_paths.setdefault((kind, name), set())
                for branch in branches:
                    if name in getattr(branch, kind):
                        sites.add(branch.branch_path if branch.branch_path != self.branch_path else None)
                    elif name in branch.conditional.get(kind, ()):
                        sites.update(branch.conditional_paths.get((kind, name), (None,)))

    def availability(self, kinds, name):
        name = control_key(name) if kinds == ("preprocessor",) else _normalized_scope_name(name)
        possible, sites = False, set()
        scope = self
        while scope is not None:
            if any(name in getattr(scope, kind) for kind in kinds):
                return Availability.DEFINITE
            for kind in kinds:
                if name in scope.conditional.get(kind, ()):
                    for site in scope.conditional_paths.get((kind, name), (None,)):
                        if site is None:
                            possible = True
                        else:
                            sites.add(site)
            scope = scope.parent
        if self.symbol_table is not None:
            forward_kinds = tuple(kind for kind in kinds if kind != "variables")
            forward = self.symbol_table.availability(forward_kinds, name, self.branch_path)
            if forward == Availability.DEFINITE:
                return forward
            if sites:
                for kind in forward_kinds:
                    sites.update(self.symbol_table.definition_paths.get((kind, name), ()))
                forward = self.symbol_table.cover(sites, self.branch_path)
                if forward == Availability.DEFINITE:
                    return forward
            if not possible:
                return forward
        return Availability.CONDITIONAL if possible or sites else Availability.ABSENT

    def define_layer(self, name):
        if name:
            self.layers.add(_normalized_scope_name(name))

    def define_variable(self, name, path=None):
        if not name:
            return
        key = _normalized_scope_name(name)
        if path is None or path == self.branch_path:
            self.variables.add(key)
        else:
            # A declaration inside a guarded rule body retains the inner guard.
            self.conditional.setdefault("variables", set()).add(key)
            self.conditional_paths.setdefault(("variables", key), set()).add(path)

    def define_macro(self, name):
        if name:
            self.macros.add(_normalized_scope_name(name))

    def define_group(self, name):
        if name:
            self.groups.add(_normalized_scope_name(name))

    def define_rule(self, name):
        if name:
            self.rules.add(_normalized_scope_name(name))

    def define_preprocessor(self, name):
        if name:
            self.preprocessor.add(control_key(name))

    def define_placeholder(self, name):
        if not name:
            return
        self.layers.add(_normalized_scope_name(name))
        self.variables.add(_normalized_scope_name(name))

    def knows_layer_like(self, name):
        return self.availability(("layers",), name) == Availability.DEFINITE

    def knows_macro(self, name):
        return self.availability(("macros",), name) == Availability.DEFINITE

    def knows_variable(self, name):
        return self.availability(("variables",), name) == Availability.DEFINITE

    def knows_preprocessor(self, name):
        name = control_key(name)
        scope = self
        while scope is not None:
            if name in scope.preprocessor:
                return True
            scope = scope.parent
        return False

    def knows_reference(self, name):
        return self.knows_layer_like(name) or self.knows_variable(name)


def _should_skip_symbol_name(name):
    if not name:
        return True
    if name.startswith("$"):
        return True
    if any(ch in name for ch in "*?[]\\/"):
        return True
    if ":" in name:
        return True
    return False


def _should_skip_expression_reference(name):
    if not name:
        return True
    if name.startswith("$"):
        return True
    upper_name = _normalized_scope_name(name)
    if _SEMANTIC_PARAMETER_NAME_RE.match(upper_name):
        return True
    if upper_name in _SVRF_KEYWORDS or upper_name in _DIRECTIVE_HEADS or upper_name in _DRC_MODIFIERS:
        return True
    if upper_name in _SEMANTIC_REFERENCE_SKIP_NAMES:
        return True
    return _should_skip_symbol_name(name)


def _normalized_scope_name(name):
    if name is None:
        return None
    text = str(name)
    return text.upper() if text.isascii() else ascii_name_key(text)


def _collect_statement_placeholders(statements, *, include_conditionals=True):
    names = set()
    pending = list(reversed(statements or []))
    while pending:
        current = pending.pop()
        if isinstance(current, ast.LayerAssignment):
            if current.name:
                names.add(current.name)
            continue
        if isinstance(current, ast.PropertyDeclaration):
            names.update(current.properties)
            continue
        if isinstance(current, ast.PropertyBlock):
            names.update(name for name in current.properties if name)
            pending.extend(reversed(current.body))
            continue
        if isinstance(current, ast.IfDef):
            if include_conditionals:
                pending.extend(reversed(current.else_body))
                pending.extend(reversed(current.then_body))
            continue
        if isinstance(current, (ast.EncryptedBlock, ast.TvfScript)):
            pending.extend(reversed(current.body))
            continue
        if isinstance(current, ast.IfExpr):
            if not include_conditionals:
                continue
            pending.extend(reversed(current.else_body))
            for branch in reversed(current.elseifs):
                if isinstance(branch, tuple) and len(branch) == 2:
                    _, body = branch
                    pending.extend(reversed(body))
            pending.extend(reversed(current.then_body))
    return names


def prepare_local_layers(scope, statements, *, declarations_only=False):
    """Predeclare forward local layers without promoting guarded assignments."""
    if not declarations_only and scope.lexical_owners and scope.symbol_table:
        for instance, path in scope.symbol_table.macro_layers.exports.get(scope.lexical_owners[-1], ()):
            if path == scope.branch_path:
                scope.define_layer(instance.name)
            else:
                scope.conditional.setdefault("layers", set()).add(instance.name)
                scope.conditional_paths.setdefault(("layers", instance.name), set()).add(path)
    if not declarations_only:
        for name in _collect_statement_placeholders(statements, include_conditionals=False):
            scope.define_placeholder(name)
    pending = [(iter(statements), scope.branch_path)]
    while pending:
        stream, path = pending[-1]
        n = next(stream, None)
        if n is None:
            pending.pop()
        elif isinstance(n, ast.IfDef):
            for side, items in ((False, n.else_body), (True, n.then_body)):
                child = path | {(id(n), side)}
                if items and (not scope.symbol_table.guards or scope.symbol_table.guards.resolve(child) is not None):
                    pending.append((iter(items), child))
        elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)):
            pending.append((iter(n.body), path))
        elif isinstance(n, (ast.LayerAssignment, ast.LayerDef, ast.PropertyDeclaration)):
            declaration = isinstance(n, ast.PropertyDeclaration)
            if declarations_only and not declaration:
                continue
            for name in n.properties if declaration else (n.name,):
                if not name:
                    continue
                if path == scope.branch_path:
                    (scope.define_placeholder if declaration else scope.define_layer)(name)
                    continue
                key = _normalized_scope_name(name)
                for kind in ("layers", "variables") if declaration else ("layers",):
                    scope.conditional.setdefault(kind, set()).add(key)
                    scope.conditional_paths.setdefault((kind, key), set()).add(path)


def _collect_local_scope_reference_candidates(statements):
    names = set()
    pending = list(reversed(statements or []))
    while pending:
        current = pending.pop()
        if isinstance(current, tuple) and len(current) == 2 and isinstance(current[0], ast.AstNode):
            current = current[0]
        if isinstance(current, ast.RuleCheckBlock):
            names.update(_collect_statement_placeholders(current.body))
            pending.extend(reversed(current.body))
            continue
        if isinstance(current, ast.DMacro):
            names.update(name for name in current.params if name)
            names.update(_collect_statement_placeholders(current.body))
            pending.extend(reversed(current.body))
            continue
        if isinstance(current, ast.Device):
            pending.extend(reversed(current.programs))
            continue
        if isinstance(current, ast.PropertyBlock):
            names.update(name for name in current.properties if name)
            names.update(_PROPERTY_BLOCK_IMPLICIT_TERMINALS)
            names.update(_collect_statement_placeholders(current.body))
            pending.extend(reversed(current.body))
            continue
        if isinstance(current, ast.IfDef):
            pending.extend(reversed(current.else_body))
            pending.extend(reversed(current.then_body))
            continue
        if isinstance(current, (ast.EncryptedBlock, ast.TvfScript)):
            pending.extend(reversed(current.body))
            continue
        if isinstance(current, ast.IfExpr):
            pending.extend(reversed(current.else_body))
            for branch in reversed(current.elseifs):
                if isinstance(branch, tuple) and len(branch) == 2:
                    _, body = branch
                    pending.extend(reversed(body))
            pending.extend(reversed(current.then_body))
    return names


def _collect_property_modifier_placeholders(modifiers):
    names = set()
    pending = list(reversed(modifiers or []))
    while pending:
        current = pending.pop()
        if isinstance(current, ast.ConstrainedExpr):
            pending.append(current.expr)
            pending.extend(reversed(current.constraints))
            pending.extend(reversed(current.modifiers))
            continue
        if isinstance(current, ast.BinaryOp):
            if current.op == "=" and isinstance(current.left, ast.LayerRef) and current.left.name:
                names.add(current.left.name)
            pending.append(current.right)
            pending.append(current.left)
            continue
        if isinstance(current, ast.UnaryOp):
            pending.append(current.operand)
            continue
        if isinstance(current, ast.FuncCall):
            pending.extend(reversed(current.args))
            continue
        if isinstance(current, (list, tuple)):
            pending.extend(reversed(current))
    return names


def _property_function_skipped_arg_indexes(node):
    name = (getattr(node, "name", "") or "").upper()
    if "PROPERTY" not in name:
        return ()
    if "PROPERTY_REF" in name or (name.startswith("SET_") and "PROPERTY" in name):
        return tuple(range(len(node.args)))
    return tuple(range(1, len(node.args)))


def _collect_property_function_source_placeholders(values):
    names = set()
    pending = [values]
    while pending:
        current = pending.pop()
        if isinstance(current, ast.FuncCall):
            name = (current.name or "").upper()
            if "PROPERTY" in name and "PROPERTY_REF" not in name and current.args:
                source = current.args[0]
                if isinstance(source, ast.LayerRef) and source.name:
                    names.add(source.name)
            pending.extend(reversed(current.args))
            continue
        if isinstance(current, ast.ConstrainedExpr):
            pending.append(current.expr)
            pending.extend(reversed(current.constraints))
            pending.extend(reversed(current.modifiers))
            continue
        if isinstance(current, ast.BinaryOp):
            pending.append(current.right)
            pending.append(current.left)
            continue
        if isinstance(current, ast.UnaryOp):
            pending.append(current.operand)
            continue
        if isinstance(current, (list, tuple)):
            pending.extend(reversed(current))
    return names


def _directive_argument_skip_indexes(node):
    keywords = tuple(node.keywords)
    if keywords in {("LVS", "FILTER"), ("LVS", "REDUCE")}:
        return {1}
    return set()


def build_symbol_table(statements, filename="<input>", strict=False):
    """Build a top-level symbol table from an ordered statement stream."""

    if not isinstance(statements, (tuple, list)):
        statements = list(statements)
    table = SymbolTable(guards=GuardIndex(statements))
    diagnostics = []

    def preprocessor(stmt, name, path):
        name = control_key(name)
        owner = table.guards.resolve(path)
        history = table._control_writes.setdefault(name, [])
        # Keep one record per write, not every combination of earlier arms.
        if owner is table.guards.root:
            history.clear()
        history.append((owner, stmt))

    def add_symbol(kind, name, stmt, stmt_filename, branch_path=()):
        if not name:
            return
        name = _normalized_scope_name(name)
        if kind == "layer":
            bucket = table.layers
            conditional_bucket = table.conditional_layers
            if isinstance(stmt, ast.LayerDef) and (branch_path or name in bucket or name in table.additional_originals):
                path = frozenset(branch_path)
                if branch_path or name not in bucket:
                    status = table.cover((p for p, _ in table.original_definitions(name)), path)
                    if status in (Availability.CONDITIONAL, Availability.DEFINITE):
                        severity = SEVERITY_ERROR if strict or status == Availability.DEFINITE else SEVERITY_WARNING
                        diagnostics.append(_node_diagnostic(severity, "semantic.duplicate_layer",
                                                           f"Duplicate layer definition for {name}", stmt, stmt_filename))
                # The ordinary layer bucket holds only the first unconditional definition.
                if branch_path or name in bucket:
                    table.additional_originals.setdefault(name, []).append((path, stmt))
        elif kind == "variable":
            bucket = table.variables
            conditional_bucket = table.conditional_variables
            prior = table.definition_paths.get(("variables", name))
            if prior and (branch_path or name not in bucket):
                # Preserve partial guarded overrides. Diagnose repeats in the
                # same configuration or after an exhaustive set of alternatives.
                query = table.guards.resolve(branch_path)
                owners = (table.guards.resolve(path) for path in prior)
                if coverage((r for r in owners if guaranteed(query, r)), query) == 2:
                    diagnostics.append(_node_diagnostic(SEVERITY_ERROR, "semantic.duplicate_variable",
                                                       f"Duplicate variable definition for {name}", stmt, stmt_filename))
        elif kind == "macro":
            bucket = table.macros
            conditional_bucket = table.conditional_macros
            table.macro_definitions.setdefault(name, []).append((frozenset(branch_path), stmt))
        elif kind == "group":
            bucket = table.groups
            conditional_bucket = table.conditional_groups
        elif kind == "rule":
            bucket = table.rules
            conditional_bucket = table.conditional_rules
        elif kind == "pattern_map":
            bucket = table.pattern_maps
            conditional_bucket = table.conditional_pattern_maps
        else:
            bucket = table.preprocessor
            conditional_bucket = table.conditional_preprocessor

        plural = kind + "s" if kind != "preprocessor" else kind
        table.definition_paths.setdefault((plural, name), []).append(frozenset(branch_path))
        if branch_path:
            if name not in bucket:
                conditional_bucket.add(name)
            return

        previous = bucket.get(name)
        if previous is not None:
            diagnostics.append(
                _node_diagnostic(
                    SEVERITY_ERROR,
                    f"semantic.duplicate_{kind}",
                    f"Duplicate {kind} definition for {name}",
                    stmt,
                    stmt_filename,
                )
            )
            return
        bucket[name] = stmt

    def visit_statements(stream, default_filename):
        pending = []

        def push_stream(items, item_filename, branch_path, in_rule=False):
            for entry in reversed(list(items)):
                if in_rule and not isinstance(entry, (ast.VariableDef, ast.IfDef, ast.EncryptedBlock, ast.TvfScript)):
                    continue
                pending.append((entry, item_filename, branch_path, in_rule))

        push_stream(stream, default_filename, ())
        while pending:
            item, item_default_filename, branch_path, in_rule = pending.pop()
            if isinstance(item, tuple):
                stmt, stmt_filename = item
            else:
                stmt, stmt_filename = item, item_default_filename

            if isinstance(stmt, (ast.LayerDef, ast.LayerAssignment)):
                add_symbol("layer", stmt.name, stmt, stmt_filename, branch_path)
            elif isinstance(stmt, ast.DfmSpec) and stmt.kind == "PATTERN MATCH":
                add_symbol("pattern_map", stmt.name, stmt, stmt_filename, branch_path)
            elif isinstance(stmt, ast.VariableDef):
                add_symbol("variable", stmt.name, stmt, stmt_filename, branch_path)
            elif isinstance(stmt, ast.DMacro):
                add_symbol("macro", stmt.name, stmt, stmt_filename, branch_path)
            elif isinstance(stmt, ast.Group):
                add_symbol("group", stmt.name, stmt, stmt_filename, branch_path)
            elif isinstance(stmt, ast.RuleCheckBlock):
                add_symbol("rule", stmt.name, stmt, stmt_filename, branch_path)
                push_stream(stmt.body, stmt_filename, branch_path, True)
            elif isinstance(stmt, ast.Define) and stmt.name:
                preprocessor(stmt, stmt.name, branch_path)
            elif isinstance(stmt, ast.Directive) and stmt.keywords == ["#UNDEFINE"] and len(stmt.arguments) == 1:
                preprocessor(stmt, str(stmt.arguments[0]), branch_path)

            if isinstance(stmt, ast.IfDef):
                for side, body in ((False, stmt.else_body), (True, stmt.then_body)):
                    path = (*branch_path, (id(stmt), side))
                    if body and table.guards.resolve(path) is not None:
                        push_stream(body, stmt_filename, path, in_rule)
            elif isinstance(stmt, (ast.EncryptedBlock, ast.TvfScript)) and stmt.body:
                push_stream(stmt.body, stmt_filename, branch_path, in_rule)

    visit_statements(statements, filename)
    table.macro_layers.build(statements, table)
    for owner, exports in table.macro_layers.exports.items():
        for instance, path in exports:
            if owner is None:
                add_symbol("layer", instance.name, instance, filename, path)
            else:
                table.local_only_references.add(instance.name)
    for name, history in list(table._control_writes.items()):
        owner, stmt = history[-1]
        if owner is table.guards.root:
            del table._control_writes[name]
            if isinstance(stmt, ast.Define):
                table.preprocessor[name] = stmt
                table.definition_paths["preprocessor", name] = [frozenset()]
        elif source_presence(history, table.guards.root) is False:
            del table._control_writes[name]
        else:
            table.conditional_preprocessor.add(name)
    table.local_only_references.update(
        _normalized_scope_name(name)
        for name in _collect_local_scope_reference_candidates(statements)
    )
    table.local_only_references.difference_update(table.layer_like_names)
    table.local_only_references.difference_update(table.variables)
    table.local_only_references.difference_update(table.conditional_variables)
    return table, diagnostics
