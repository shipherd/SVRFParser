"""Declarative manual-backed directive contracts for semantic validation."""

from __future__ import annotations

from dataclasses import dataclass

from .svrf_spec import DIRECTIVE_CONTRACT_SPEC


@dataclass(frozen=True, slots=True)
class DirectiveContract:
    name: str
    keywords: tuple[str, ...]
    dialect: str
    family: str
    value_sets: dict[str, frozenset[str]]
    ordered_values: dict[str, tuple[str, ...]]
    clause_sequences: dict[str, tuple[tuple[str, ...], ...]]


class DirectiveContractRegistry:
    def __init__(self, contracts):
        self.contracts = tuple(sorted(contracts, key=lambda contract: (len(contract.keywords), contract.name)))
        self._by_keywords = {contract.keywords: contract for contract in self.contracts}
        if len(self._by_keywords) != len(self.contracts):
            raise ValueError("Duplicate directive contract head")

    def get(self, keywords):
        return self._by_keywords.get(tuple(keywords))


# Keep the registry's lookup maps independent of the cached specification.
DIRECTIVE_CONTRACTS = tuple(
    DirectiveContract(c.name, c.keywords, c.dialect, c.family, dict(c.value_sets),
                      dict(c.ordered_values), dict(c.clause_sequences))
    for c in DIRECTIVE_CONTRACT_SPEC.entries
)


DIRECTIVE_CONTRACT_REGISTRY = DirectiveContractRegistry(DIRECTIVE_CONTRACTS)
