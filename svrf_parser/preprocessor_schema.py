"""Declarative preprocessor-head registry for parser dispatch."""

from __future__ import annotations

from dataclasses import dataclass

from .svrf_spec import PREPROCESSOR_SCHEMA_SPEC
from .tokens import TokenType


def pragma_arguments(tokens):
    """Read case-sensitive strings, joining contiguous parts of unquoted paths."""
    args = []
    end = None
    for token in tokens:
        if token.type in (TokenType.NEWLINE, TokenType.EOF):
            break
        part = token.value if token.type == TokenType.STRING else token.raw
        if token.offset == end:
            args[-1] += part
        else:
            args.append(part)
        end = token.end_offset
    return args


@dataclass(frozen=True, slots=True)
class PreprocessorSchema:
    name: str
    tags: frozenset[str]
    parser_method: str

    def matches(self, tag):
        return not self.tags or tag in self.tags


class PreprocessorSchemaRegistry:
    def __init__(self, schemas):
        self.schemas = tuple(schemas)
        self._fallback, = (s for s in self.schemas if not s.tags)
        self._by_tag = {tag: s for s in self.schemas for tag in s.tags}
        if len(self._by_tag) != sum(len(s.tags) for s in self.schemas):
            raise ValueError("Preprocessor tags must have a single owner")

    def match(self, tag):
        return self._by_tag.get(tag, self._fallback)


PREPROCESSOR_SCHEMAS = tuple(
    PreprocessorSchema(entry.name, entry.tags, entry.parser_method)
    for entry in PREPROCESSOR_SCHEMA_SPEC.entries
)
PREPROCESSOR_SCHEMA_REGISTRY = PreprocessorSchemaRegistry(PREPROCESSOR_SCHEMAS)
CONDITIONAL_OPENERS = PREPROCESSOR_SCHEMA_REGISTRY.match("#IFDEF").tags
THEN_BOUNDARY = frozenset({"#ELSE", "#ENDIF"})
ELSE_BOUNDARY = frozenset({"#ENDIF"})
