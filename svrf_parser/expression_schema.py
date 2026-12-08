"""Declarative expression-operator registries for Pratt parser dispatch."""

from __future__ import annotations

from dataclasses import dataclass

from .svrf_spec import LED_EXPRESSION_SCHEMA_SPEC, PREFIX_EXPRESSION_SCHEMA_SPEC


@dataclass(frozen=True, slots=True)
class PrefixExpressionSchema:
    name: str
    priority: int
    tags: frozenset[str]
    parser_method: str

    def matches(self, active_tags):
        return bool(self.tags & active_tags)


class PrefixExpressionSchemaRegistry:
    def __init__(self, schemas):
        self.schemas = tuple(
            sorted(
                schemas,
                key=lambda schema: (schema.priority, len(schema.tags), schema.name),
                reverse=True,
            )
        )
        self._schema_order = {schema: idx for idx, schema in enumerate(self.schemas)}
        self._by_tag = {}
        for schema in self.schemas:
            for tag in schema.tags:
                self._by_tag.setdefault(tag, []).append(schema)

    def match(self, active_tags):
        active_tags = frozenset(active_tags)
        best_schema = None
        best_order = len(self.schemas)
        for tag in active_tags:
            for schema in self._by_tag.get(tag, ()):
                order = self._schema_order[schema]
                if order < best_order:
                    best_order = order
                    best_schema = schema
        return best_schema


@dataclass(frozen=True, slots=True)
class LedExpressionSchema:
    name: str
    priority: int
    tags: frozenset[str]
    parser_method: str
    binding_power: int | None = None
    binding_power_source: str = "static"

    def matches(self, active_tags):
        return bool(self.tags & active_tags)


class LedExpressionSchemaRegistry:
    def __init__(self, schemas):
        self.schemas = tuple(
            sorted(
                schemas,
                key=lambda schema: (schema.priority, len(schema.tags), schema.binding_power or 0, schema.name),
                reverse=True,
            )
        )
        self._schema_order = {schema: idx for idx, schema in enumerate(self.schemas)}
        self._by_tag = {}
        for schema in self.schemas:
            for tag in schema.tags:
                self._by_tag.setdefault(tag, []).append(schema)

    def match(self, active_tags):
        active_tags = frozenset(active_tags)
        best_schema = None
        best_order = len(self.schemas)
        for tag in active_tags:
            for schema in self._by_tag.get(tag, ()):
                order = self._schema_order[schema]
                if order < best_order:
                    best_order = order
                    best_schema = schema
        return best_schema


PREFIX_EXPRESSION_SCHEMAS = tuple(
    PrefixExpressionSchema(entry.name, entry.priority, entry.tags, entry.parser_method)
    for entry in PREFIX_EXPRESSION_SCHEMA_SPEC.entries
)


LED_EXPRESSION_SCHEMAS = tuple(
    LedExpressionSchema(
        entry.name, entry.priority, entry.tags, entry.parser_method,
        entry.binding_power, entry.binding_power_source,
    )
    for entry in LED_EXPRESSION_SCHEMA_SPEC.entries
)


PREFIX_EXPRESSION_SCHEMA_REGISTRY = PrefixExpressionSchemaRegistry(PREFIX_EXPRESSION_SCHEMAS)
LED_EXPRESSION_SCHEMA_REGISTRY = LedExpressionSchemaRegistry(LED_EXPRESSION_SCHEMAS)
