"""SVRF compiler frontend with immutable native documents."""

from .compiler import Session, parse, parse_file, validate, validate_file, validate_files
from .document import Diagnostic, Document, Node, Origin, Position, Span, Status
from .semantics import Reference, SemanticModel, Symbol
from .workspace import Workspace

__all__ = [
    "Diagnostic", "Document", "Node", "Origin", "Position", "Session", "Span", "Status",
    "Reference", "SemanticModel", "Symbol", "Workspace", "parse", "parse_file",
    "validate", "validate_file", "validate_files",
]
