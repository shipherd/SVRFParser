"""Packaged operation-head registry for generic DRC op parsing."""

from __future__ import annotations

from dataclasses import dataclass

from .command_dictionary import match_tokens
from .exceptions import ParseError
from .name_syntax import scan_name_end
from .svrf_spec import KEYWORD_SPEC, OPERATION_SCHEMA_SPEC, PARSER_SPEC
from .tokens import TokenType

TT = TokenType

# Operation and option families identified by the connectivity extraction reference.
CONNECTIVITY_DEPENDENCY = {
    "DFM CRITICAL AREA": "critical_area",
    **dict.fromkeys(("NET", "NOT NET", "NET AREA", "NET AREA RATIO", "NET AREA RATIO ACCUMULATE",
                     "NET AREA RATIO COUPLED", "STAMP", "NET INTERACT"), "always"),
    **dict.fromkeys(("CUT", "ENCLOSE", "INTERACT", "TOUCH", "NOT CUT", "NOT ENCLOSE",
                     "NOT INTERACT", "NOT TOUCH"), "by_net"),
    **dict.fromkeys(("AND", "INT", "EXT", "ENC", "DFM SPACE", "WITH NEIGHBOR", "NOT WITH NEIGHBOR"), "filter"),
}


def _lefdef_recovery_end(tokens, i, nonl):
    # A name, even a keyword, may start a definition or the next infix operation.
    while i < len(tokens):
        if tokens[i].raw in {"+", "-"}:
            i = nonl(i + 1)
            continue
        end = scan_name_end(tokens, i, len(tokens))
        if end is None:
            break
        if end < len(tokens) and tokens[end].raw in {"=", "{"}:
            break
        if (end < len(tokens) and tokens[end - 1].type != TT.NEWLINE and tokens[end].type == TT.IDENT
                and tokens[end].value != "BY" and tokens[end].value in PARSER_SPEC.table("infix_bp")):
            rhs = nonl(end + 1)
            if rhs < len(tokens) and tokens[rhs].type != TT.EOF and tokens[rhs].raw not in {":", "::", "=", "{"}:
                break
        if tokens[i].type == TT.IDENT and match_tokens(tokens, i):
            break
        i = end
    return i


def _reject_lefdef_head(tokens, index, nonl):
    """Keep broken limit controls out of the open-ended DFM operation fallback."""
    i = nonl(index)
    if i >= len(tokens) or tokens[i].type not in {TT.IDENT, TT.STRING}:
        return
    j = nonl(i + 1)
    second = tokens[j].value if j < len(tokens) and tokens[j].type == TT.IDENT else None
    if tokens[i].type == TT.IDENT and tokens[i].value == "WARNING":
        if second == "LIMIT":
            if j + 1 >= len(tokens) or tokens[j + 1].raw not in {":", "::"}:
                return
            site = j + 1
        else:
            site = j if j < len(tokens) and tokens[j].type != TT.EOF else i
    else:
        first = tokens[i].value.upper()
        if not (second == "LIMIT" and first in {"WARNINGS", "ERROR", "WARNING"}
                or second == "WARNING" and first == "LIMIT"):
            return
        site = i

    end = _lefdef_recovery_end(tokens, i, nonl)
    if end == i:
        return
    t = tokens[site]
    raise ParseError("Expected DFM LEFDEF WARNING LIMIT", t.line, t.col, t,
                     recovery_end=end, recovery_limit=end)


@dataclass(frozen=True, slots=True)
class OperationSchema:
    name: str
    head_prefix: tuple[str, ...]
    family: str
    parse_strategy: str
    modifier_family: str
    allow_nonstatement_expression_newline: bool
    bracket_modifier_mode: str
    parenthesized_scalar_modifiers: bool


@dataclass(frozen=True, slots=True)
class ResolvedOperationSchema:
    name: str
    words: tuple[str, ...]
    end_idx: int
    parse_strategy: str
    modifier_family: str
    allow_nonstatement_expression_newline: bool
    bracket_modifier_mode: str
    parenthesized_scalar_modifiers: bool


def _compile_heads(schemas):
    """Compile the operation trie used by resolve() and the native table emitter."""
    root = {}
    dynamic = {"DFM": "dfm", "RET": "ret"}
    for schema in schemas:
        words = schema.head_prefix
        if not words or any(not w.isascii() or not w.isidentifier() or w != w.upper() for w in words):
            raise ValueError(f"Invalid operation head: {words!r}")
        if any(word in KEYWORD_SPEC.keyword_aliases for word in words):
            raise ValueError(f"Operation head contains a noncanonical alias: {schema.name}")
        if schema.family != dynamic.get(schema.name, "fixed"):
            raise ValueError(f"Invalid operation family for {schema.name}: {schema.family}")
        branch = root
        for word in words:
            branch = branch.setdefault(word, {})
        if None in branch:
            raise ValueError(f"Duplicate operation head: {' '.join(words)}")
        if schema.name != " ".join(words):
            raise ValueError(f"Operation name does not match head: {schema.name}")
        branch[None] = schema
    return root


class OperationSchemaRegistry:
    def __init__(self, schemas, contracts=()):
        self.contracts = {}
        for entry in contracts:
            if entry.name in self.contracts:
                raise ValueError(f"Duplicate operation contract: {entry.name}")
            if entry.max_operands is not None and (entry.min_operands or 0) > entry.max_operands:
                raise ValueError(f"Inconsistent operand bounds: {entry.name}")
            self.contracts[entry.name] = entry
        self.schemas = tuple(
            sorted(
                schemas,
                key=lambda schema: (len(schema.head_prefix), schema.name),
                reverse=True,
            )
        )
        self.heads = _compile_heads(self.schemas)

    def contract_for(self, name):
        return self.contracts.get(str(name).upper())

    def operand_role(self, name, index, count):
        contract = self.contract_for(name)
        if contract is None:
            return None
        if count == 1 and contract.single_operand_role:
            return contract.single_operand_role
        if index < len(contract.operand_roles):
            return contract.operand_roles[index]
        if contract.name == "DFM RECTANGLES":
            return "scalar"
        return contract.variadic_operand_role

    @staticmethod
    def modifier_starters_for(schema):
        starters = PARSER_SPEC.table("modifier_starters")
        if schema.modifier_family == "dfm_property":
            return starters | PARSER_SPEC.table("dfm_property_modifiers")
        if schema.modifier_family == "ret":
            return starters | PARSER_SPEC.table("ret_option_starters") | {"EMULATION"}
        return starters

    @staticmethod
    def _resolved(schema, words, end_idx, **updates):
        return ResolvedOperationSchema(
            name=updates.get("name", schema.name),
            words=tuple(words),
            end_idx=end_idx,
            parse_strategy=updates.get("parse_strategy", schema.parse_strategy),
            modifier_family=updates.get("modifier_family", schema.modifier_family),
            allow_nonstatement_expression_newline=updates.get(
                "allow_nonstatement_expression_newline",
                schema.allow_nonstatement_expression_newline,
            ),
            bracket_modifier_mode=updates.get(
                "bracket_modifier_mode",
                schema.bracket_modifier_mode,
            ),
            parenthesized_scalar_modifiers=updates.get(
                "parenthesized_scalar_modifiers",
                schema.parenthesized_scalar_modifiers,
            ),
        )

    def _resolve_dynamic(self, schema, tokens, end_idx, next_non_newline_index, allow_suffix):
        def suffix(words, i):
            return (i < len(tokens) and tokens[i].type == TT.IDENT
                    and (i + 1 == len(tokens) or tokens[i + 1].raw not in {":", "::"})
                    and (allow_suffix is None or allow_suffix(words, i)))

        words = schema.head_prefix
        idx = next_non_newline_index(end_idx)
        if not suffix(words, idx):
            return self._resolved(schema, words, end_idx)

        second = tokens[idx].value
        words += (second,)
        idx += 1
        if schema.family == "ret":
            return self._resolved(schema, words, idx, name=" ".join(words))

        updates = {}
        if second == "LEFDEF":
            _reject_lefdef_head(tokens, idx, next_non_newline_index)
        elif second == "PROPERTY":
            updates = {
                "modifier_family": "dfm_property",
                "allow_nonstatement_expression_newline": True,
                "bracket_modifier_mode": "expression",
            }
        elif second == "RDB":
            updates = {
                "parse_strategy": "dfm_rdb",
                "parenthesized_scalar_modifiers": True,
            }
        elif second in {"DV", "DP", "RET"}:
            if second == "DP":
                updates = {"parenthesized_scalar_modifiers": True}
            elif second == "RET":
                updates = {"modifier_family": "ret"}
            j = next_non_newline_index(idx)
            if suffix(words, j) and (second != "DV" or tokens[j].value in {"OVERRIDE", "ANALYZE", "INTERACT"}):
                words += (tokens[j].value,)
                idx = j + 1

        return self._resolved(schema, words, idx, name=" ".join(words), **updates)

    def resolve(self, tokens, start_idx, next_non_newline_index, *, allow_suffix=None):
        token = tokens[start_idx]
        branch = self.heads
        schema = None
        idx = start_idx
        # A partial longer head must not consume words after the last terminal.
        while idx < len(tokens) and tokens[idx].type == TT.IDENT:
            branch = branch.get(tokens[idx].value)
            if branch is None:
                break
            if None in branch:
                schema, end_idx = branch[None], idx + 1
                if len(branch) == 1:
                    break
            idx = next_non_newline_index(idx + 1)
        if schema is not None:
            words = schema.head_prefix
            if schema.family == "fixed":
                return self._resolved(schema, words, end_idx)
            return self._resolve_dynamic(schema, tokens, end_idx, next_non_newline_index, allow_suffix)
        raw = token.value if token.type == TT.IDENT else str(token.raw)
        return ResolvedOperationSchema(
            name=raw,
            words=(raw,),
            end_idx=start_idx + 1,
            parse_strategy="default",
            modifier_family="default",
            allow_nonstatement_expression_newline=False,
            bracket_modifier_mode="none",
            parenthesized_scalar_modifiers=False,
        )


OPERATION_SCHEMAS = tuple(
    OperationSchema(
        name=entry.name,
        head_prefix=entry.head_prefix,
        family=entry.family,
        parse_strategy=entry.parse_strategy,
        modifier_family=entry.modifier_family,
        allow_nonstatement_expression_newline=entry.allow_nonstatement_expression_newline,
        bracket_modifier_mode=entry.bracket_modifier_mode,
        parenthesized_scalar_modifiers=entry.parenthesized_scalar_modifiers,
    )
    for entry in OPERATION_SCHEMA_SPEC.entries
)


OPERATION_SCHEMA_REGISTRY = OperationSchemaRegistry(OPERATION_SCHEMAS, OPERATION_SCHEMA_SPEC.contracts)
SELECTION_CONTRACTS = {c.name: c for c in OPERATION_SCHEMA_SPEC.contracts if c.selection_measure}
LENGTH_SELECTIONS = frozenset(name for name, c in SELECTION_CONTRACTS.items()
                              if c.selection_measure in {"edge_length", "path_length"})
POLYGON_CONTRACTS = {name: c for name, c in SELECTION_CONTRACTS.items() if name not in LENGTH_SELECTIONS}
SCALAR_SELECTION_MEASURES = frozenset({"AREA", "PERIMETER", "LENGTH"})
