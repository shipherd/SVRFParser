"""Conservative edit reuse for isolated, independent rule checks."""

from __future__ import annotations

from . import ast
from .exceptions import LexerError, ParseError
from .lexer import Lexer
from .parser import Parser
from .semantic import validate_semantics
from .snapshot import ValidationSnapshot
from .tokens import rebase_tokens
from .validation_common import ValidationResult
from .validation_pipeline import validate_svrf


def _simple_rule(rule):
    if not isinstance(rule, ast.RuleCheckBlock) or rule.comments or len(rule.body) != 1:
        return False
    op = rule.body[0]
    if isinstance(op, ast.UnaryOp):
        return op.op == "COPY" and isinstance(op.operand, ast.LayerRef)
    if (not isinstance(op, ast.DRCOp) or op.op not in ("INT", "EXT")
            or len(op.operands) != 1 or not isinstance(op.operands[0], ast.LayerRef)
            or op.modifiers or len(op.constraints) != 1):
        return False
    constraint = op.constraints[0]
    if not isinstance(constraint, ast.Constraint) or not isinstance(constraint.value, ast.NumberLiteral):
        return False
    number = constraint.value
    return bool(number.source_text) and number.source_text == number._number_text


def _layer_count(result):
    """Reject all decks with cross-rule state or nontrivial source mapping."""
    if not result.valid or result.warnings or result.program.source_text.startswith("#!"):
        return 0
    statements = result.program.statements
    layers = 0
    names = set()
    for i, node in enumerate(statements):
        if isinstance(node, ast.LayerDef):
            if i != layers or len(node.numbers) != 1 or not isinstance(node.numbers[0], int):
                return 0
            layers += 1
        elif not _simple_rule(node):
            return 0
        if not node.name.isidentifier() or node.name.casefold() in names:
            return 0
        names.add(node.name.casefold())
    return layers if len(statements) - layers >= 2 else 0


class IncrementalValidator:
    """Validate successive versions of one in-memory document.

    Equivalent to validate_svrf with follow_includes and classify_external
    disabled. A clean deck with simple LAYER declarations and independent
    COPY/INT/EXT rules can reuse checks after a single-line edit within one
    operation. All other edits go through full validation.
    """

    def __init__(self, filename="<input>", strict=False):
        self._filename = filename
        self._strict = strict
        self.clear()

    def clear(self):
        """Forget the current document without invalidating existing snapshots."""
        self._snapshot = None
        self._layers = ()
        self._rule_count = 0
        self.reused_rules = 0

    def validate(self, text: str) -> ValidationResult:
        """Return an independent result, safe to mutate even between edits."""
        return self.snapshot(text).materialize()

    def snapshot(self, text: str) -> ValidationSnapshot:
        """Validate a complete version and return a persistent, read-only result."""
        if self._snapshot is not None:
            previous = self._snapshot.text
            if previous == text:
                self.reused_rules = self._rule_count
                return self._snapshot
            if self._layers:
                start = next((i for i, (a, b) in enumerate(zip(previous, text)) if a != b),
                             min(len(previous), len(text)))
                # Prove that the rest of the document is unchanged before reuse.
                _, node = self._snapshot.program.statements.locate(start)
                end = node.end_offset
                delta = len(text) - len(previous)
                if end + delta >= start and text.endswith(previous[end:]):
                    while end > start and end + delta > start and previous[end-1] == text[end+delta-1]:
                        end -= 1
                    if self._update(start, end, text[start:end+delta], text):
                        return self._snapshot
        return self._full(text)

    def apply_edit(self, start: int, end: int, replacement: str) -> ValidationSnapshot:
        """Replace [start, end) in the latest version, using Python character offsets."""
        if self._snapshot is None:
            raise RuntimeError("Call snapshot() or validate() before applying edits")
        if not isinstance(start, int) or not isinstance(end, int) or not isinstance(replacement, str):
            raise TypeError("Expected integer offsets and a string replacement")
        size = self._snapshot.program.end_offset if self._layers else len(self._snapshot.text)
        if not 0 <= start <= end <= size:
            raise ValueError("Edit outside the current document")
        if self._layers and self._update(start, end, replacement):
            return self._snapshot
        previous = self._snapshot.text
        if previous[start:end] == replacement:
            self.reused_rules = self._rule_count
            return self._snapshot
        return self._full(previous[:start] + replacement + previous[end:])

    def _full(self, text):
        result = validate_svrf(
            text, filename=self._filename, strict=self._strict,
            follow_includes=False, classify_external=False,
        )
        count = _layer_count(result)
        snap = ValidationSnapshot._from_result(text, result, indexed=bool(count))
        self._layers = snap.program.statements[:count] if count else ()
        self._rule_count = len(snap.program.statements) - count if count else 0
        self._snapshot = snap
        self.reused_rules = 0
        return snap

    def _update(self, start, end, replacement, text=None):
        snap = self._snapshot
        index, rule = snap.program.statements.locate(start)
        if index < len(self._layers):
            return False
        op = rule.body[0]
        if not op.start_offset <= start <= end <= op.end_offset:
            return False
        a, b = start - rule.start_offset, end - rule.start_offset
        source = rule.source_text
        if source[a:b] == replacement:
            self.reused_rules = self._rule_count
            return True
        # No changes to line breaks, comments, quoting, or the rule boundary.
        change = source[a:b] + replacement
        if not change.isascii() or not all(c.isalnum() or c in " \t_.+-<>!=" for c in change):
            return False
        delta = len(replacement) - (end - start)
        edited = self._parse_rule(source[:a] + replacement + source[b:], rule)
        if edited is None:
            return False
        local = ast.Program(statements=[layer.materialize() for layer in self._layers] + [edited])
        diagnostics = validate_semantics(local, filename=self._filename, strict=self._strict)
        # Only unresolved operands belong exclusively to this rule. Other
        # diagnostics may depend on document-wide state or policy.
        if any(d.code != "semantic.reference.undefined"
               or not edited.start_offset <= d.start_offset < edited.end_offset for d in diagnostics):
            return False
        # A later statement can only share the operation's final physical line.
        tail = source[a:op.end_offset-rule.start_offset]
        line = 0 if "\n" in tail or "\r" in tail else op.end_line
        self._snapshot = snap._edited(index, edited, line, delta, text, diagnostics)
        self.reused_rules = self._rule_count - 1
        return True

    def _parse_rule(self, text, rule):
        try:
            tokens = Lexer(text, filename=self._filename).tokens()
            # Keep offsets local for source slices, but preserve indentation.
            rebase_tokens(tokens, rule.line, rule.col, 0)
            parser = Parser(tokens, filename=self._filename, source_text=text, strict=True)
            nodes = parser.parse().statements
        except (LexerError, ParseError):
            return None
        if len(nodes) != 1 or parser.warnings or not _simple_rule(nodes[0]):
            return None
        edited = nodes[0]
        if edited.name != rule.name or edited.start_offset != 0 or edited.end_offset != len(text):
            return None
        for node in edited.walk():
            node.start_offset += rule.start_offset
            node.end_offset += rule.start_offset
        return edited
