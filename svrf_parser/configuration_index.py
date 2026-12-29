"""Reusable configuration rows for one semantic validation scope."""

from itertools import chain, islice

from . import ast


# Bound the extra row tuples even when a short root expands into a huge deck.
_ROW_LIMIT = 32768


class ConfigurationIndex:
    """An iterable of the original statements with a lazy, guarded row view.

    Only configuration consumers get this view. Neither the AST nor a reusable
    symbol table owns it, and local SVRF bodies get their own independent view.
    """

    def __init__(self, statements, guards, *, rows=None):
        self._statements = statements
        self._guards = guards
        self._rows = rows
        self._eligible = isinstance(statements, (list, tuple)) and len(statements) <= _ROW_LIMIT

    def __iter__(self):
        # Macro projection needs the original tree, not the flattened rows.
        return iter(self._statements)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._rows = None
        self._eligible = False

    def _read(self):
        if self._rows is not None:
            return iter(self._rows)
        stream = _walk_rows(self._statements, self._guards)
        if not self._eligible:
            return stream
        rows = list(islice(stream, _ROW_LIMIT + 1))
        if len(rows) > _ROW_LIMIT:
            self._eligible = False
            return chain(rows, stream)
        self._rows = rows
        return iter(rows)

    def directive_views(self, families):
        """Partition by disjoint directive heads, preserving order within each family."""
        if not self._eligible or len(families) < 2:
            return {}
        rows = self._read()
        if self._rows is None:  # Expansion exceeded the bound; do not index its tail.
            return {}
        by_head = {head: family for family in families for head in family.HEADS}
        groups = {family: [] for family in families}
        for row in rows:
            node = row[0]
            if isinstance(node, ast.Directive) and (family := by_head.get(tuple(node.keywords))):
                groups[family].append(row)
        return {family: ConfigurationIndex(self._statements, self._guards, rows=rows)
                for family, rows in groups.items()}


def configuration_rows(statements, guards, region=None):
    """Yield global statements in expansion order; runtime IF arms are only possible."""
    if isinstance(statements, ConfigurationIndex) and region is None and statements._guards is guards:
        return statements._read()
    return _walk_rows(statements, guards, region)


def _walk_rows(statements, guards, region=None):
    pending = [(iter(statements), guards.root if region is None else region, True)]
    while pending:
        rows, r, certain = pending[-1]
        n = next(rows, None)
        if n is None:
            pending.pop()
        elif isinstance(n, ast.IfDef):
            for yes, body in ((False, n.else_body), (True, n.then_body)):
                if body and (arm := guards.arm(r, id(n), yes)) is not None:
                    pending.append((iter(body), arm, certain))
        elif isinstance(n, ast.IfExpr):
            if n.else_body:
                pending.append((iter(n.else_body), r, False))
            pending.extend((iter(body), r, False) for _, body in reversed(n.elseifs) if body)
            if n.then_body:
                pending.append((iter(n.then_body), r, False))
        elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)) and n.parse_status in {"literal", "plaintext"}:
            pending.append((iter(n.body), r, certain))
        else:
            yield n, r, certain
