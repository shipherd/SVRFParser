"""Bounded symbolic macro calls over a semantic model, without rewriting source."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import TYPE_CHECKING

from .document import Node, Origin

if TYPE_CHECKING:
    from .semantics import SemanticModel


@dataclass(frozen=True, slots=True)
class Binding:
    """Immediate argument, forwarded actual and its original caller environment.

    Literal numbers are Decimal, names and strings are str. Compound numeric
    expressions stay as syntax nodes; resolve their formals in context, not
    the newly created frame. No expression or external variable is executed.
    """

    name: str
    argument: Node | Decimal | str = field(repr=False)
    actual: Node | Decimal | str = field(repr=False)
    value: Decimal | str | Node = field(repr=False)
    context: ExpansionFrame | None = field(repr=False)


def _origins(call, parent):
    chain = [call.origin]
    while parent is not None:
        chain.append(parent.call.origin)
        parent = parent.parent
    return tuple(reversed(chain))


@dataclass(frozen=True, slots=True, eq=False)
class ExpansionFrame:
    """One invocation. Bindings are keyed by canonical formal name."""

    name: str
    call: Node
    definition: Node
    bindings: Mapping[str, Binding]
    parent: ExpansionFrame | None = field(repr=False)
    depth: int

    @property
    def origins(self) -> tuple[Origin, ...]:
        """Physical call sites, outermost first. See definition.origin separately."""
        return _origins(self.call, self.parent)


@dataclass(frozen=True, slots=True)
class ExpansionDiagnostic:
    """A skipped invocation, not an additional compiler validation error."""

    reason: str
    name: str
    call: Node
    parent: ExpansionFrame | None = field(repr=False)

    @property
    def origins(self) -> tuple[Origin, ...]:
        return _origins(self.call, self.parent)


@dataclass(frozen=True, slots=True)
class Expansion:
    frames: tuple[ExpansionFrame, ...]
    diagnostics: tuple[ExpansionDiagnostic, ...]

    @property
    def complete(self) -> bool:
        return not self.diagnostics

    @property
    def truncated(self) -> bool:
        return any(d.reason in {"max_depth", "max_calls"} for d in self.diagnostics)


def _calls(model):
    # Calls inside a rule or a layer assignment can still belong to a macro.
    # Parameter symbols share their declaration with the DMACRO itself.
    scopes = {s.declaration: s.scope for s in model.symbols if s.kind != "parameter"}
    calls = {}
    for ref in model.references:
        if ref.role != "macro":
            continue
        owner = ref.owner
        while owner is not None and owner.kind != "DMacro":
            owner = scopes.get(owner)
        calls.setdefault(owner, []).append(ref)
    return calls


def _signature(definition):
    names = tuple(definition["params"])
    if len(set(names)) != len(names):
        return names, "duplicate_parameter"
    for statement in definition["body"]:
        if statement.kind in {"IfDef", "IfExpr"}:
            return names, "conditional"
        if statement.kind in {"DMacro", "EncryptedBlock", "TvfScript", "Include",
                              "UnknownStatement", "ErrorNode"}:
            return names, "unsupported"
    return names, None


def _binding(name, arg, parent):
    # DEVICE stores simple arguments as scalar fields, without separate spans.
    # Its string fields cannot distinguish quoted text from a forwarded formal.
    if isinstance(arg, (str, Decimal)):
        if parent is not None and isinstance(arg, str) and arg in parent.bindings:
            return None
        return Binding(name, arg, arg, arg, parent)
    if not isinstance(arg, Node):
        return None
    expr = arg["expression"] if arg.kind == "MacroNumericArgument" else arg
    if not isinstance(expr, Node):
        return None
    if expr.kind == "LayerRef":
        value = expr["name"]
        if parent is not None and value in parent.bindings:
            prior = parent.bindings[value]
            return Binding(name, arg, prior.actual, prior.value, prior.context)
    elif expr.kind == "StringLiteral" and expr is arg:
        value = expr["value"]
    elif expr.kind == "NumberLiteral":
        value = expr["value"]
        if not isinstance(value, Decimal):
            value = expr
    elif (expr.kind == "UnaryOp" and expr["op"] in {"+", "-"}
          and isinstance(expr["operand"], Node) and expr["operand"].kind == "NumberLiteral"):
        value = expr["operand"]["value"]
        if not isinstance(value, Decimal):
            value = expr
        elif expr["op"] == "-":
            value = value.copy_negate()
    elif expr is not arg and expr.kind in {"BinaryOp", "UnaryOp", "FuncCall"}:
        value = expr
    else:
        return None
    return Binding(name, arg, arg, value, parent)


def _resolve(ref, parent, active, signatures):
    if ref.status == "conditional" or getattr(ref, "conditional", False):
        return "conditional"
    if not ref.targets:
        return "missing" if ref.status == "unresolved" else "unsupported"
    if len(ref.targets) != 1:
        return "multiple"
    symbol = ref.targets[0]
    if symbol.conditional:
        return "conditional"
    definition = symbol.declaration
    if ref.status != "bound" or symbol.kind != "macro" or definition.kind != "DMacro":
        return "unsupported"
    if definition in active:
        return "recursive"
    call = ref.site
    if call.kind == "Device":
        args = call["cmacro_args"]
    elif call.kind == "MacroCall" and call["kind"] in {"CMACRO", "FMACRO"}:
        args = call["arguments"]
    else:
        return "unsupported"
    if definition not in signatures:
        signatures[definition] = _signature(definition)
    params, reason = signatures[definition]
    if reason:
        return reason
    if len(params) != len(args):
        return "arity"
    bindings = {}
    for name, arg in zip(params, args):
        binding = _binding(name, arg, parent)
        if binding is None:
            return "unsupported"
        bindings[name] = binding
    return ExpansionFrame(ref.name, call, definition, MappingProxyType(bindings), parent,
                          1 if parent is None else parent.depth + 1)


def expand(model: SemanticModel, *, max_depth: int = 64, max_calls: int = 10000) -> Expansion:
    """Visit reachable calls in depth-first preorder; root calls have depth one.

    Both limits are nonnegative. Each attempt (including a skipped call)
    consumes budget. Depth stops a branch; the first excess call ends the walk
    with one max_calls diagnostic. Uncalled definitions produce no frames.
    """
    for name, limit in (("max_depth", max_depth), ("max_calls", max_calls)):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError(f"{name} must be a nonnegative integer")

    calls = _calls(model)
    frames, diagnostics = [], []
    active = set()
    signatures = {}
    # Keep only the next sibling iterator for each live frame. Even a very
    # wide shared macro body is indexed once, never copied into the worklist.
    stack = [(None, iter(calls.get(None, ())))]
    while stack:
        parent, siblings = stack[-1]
        ref = next(siblings, None)
        if ref is None:
            stack.pop()
            if parent is not None:
                active.remove(parent.definition)
            continue
        if len(frames) + len(diagnostics) >= max_calls:
            diagnostics.append(ExpansionDiagnostic("max_calls", ref.name, ref.site, parent))
            break
        if len(stack) > max_depth:
            diagnostics.append(ExpansionDiagnostic("max_depth", ref.name, ref.site, parent))
            continue
        result = _resolve(ref, parent, active, signatures)
        if isinstance(result, str):
            diagnostics.append(ExpansionDiagnostic(result, ref.name, ref.site, parent))
            continue
        frames.append(result)
        active.add(result.definition)
        stack.append((result, iter(calls.get(result.definition, ()))))
    return Expansion(tuple(frames), tuple(diagnostics))
