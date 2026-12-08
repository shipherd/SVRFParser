"""Sparse primary positions for operations that can follow their own fields."""
from bisect import bisect_left

from .operation_schema import SELECTION_CONTRACTS
from .tokens import TokenType as T

SELECTION_WORDS = frozenset(name.split()[0] for name in SELECTION_CONTRACTS if not name.startswith("NOT "))
SELECTION_NEGATABLE = frozenset(name.split()[1] for name in SELECTION_CONTRACTS if name.startswith("NOT "))
_NEGATABLE = SELECTION_NEGATABLE | {"NEIGHBOR"}
_INDEXED = SELECTION_WORDS | {"NEIGHBOR"}
_BOUNDARY = {T.PREPROCESSOR, T.RULE_COMMENT, T.ENCRYPTED}


def index(tokens):
    neighbor, selection = ([], []), ([], [])
    for i, t in enumerate(tokens):
        if t.value not in _INDEXED or t.type != T.IDENT:
            continue
        if t.value == "PATH":
            j = i+1
            while tokens[j].type == T.NEWLINE:
                j += 1
            if tokens[j].type != T.IDENT or tokens[j].value != "LENGTH":
                continue
        sites = selection
        j = i-1
        while j >= 0 and tokens[j].type == T.NEWLINE:
            j -= 1
        if j >= 0 and tokens[j].raw in {":", "::"}:
            continue
        if t.value == "LENGTH" and j >= 0 and tokens[j].type == T.IDENT and tokens[j].value == "PATH":
            k = j-1
            while k >= 0 and tokens[k].type == T.NEWLINE:
                k -= 1
            if k < 0 or tokens[k].raw not in {":", "::"}:
                continue  # PATH LENGTH is one primary; Ns::Path LENGTH is not.
        if t.value == "NEIGHBOR":
            if j < 0 or tokens[j].type != T.IDENT or tokens[j].value != "WITH":
                continue
            sites, i = neighbor, j
            j -= 1
            while j >= 0 and tokens[j].type == T.NEWLINE:
                j -= 1
        if t.value in _NEGATABLE and j >= 0 and tokens[j].type == T.IDENT and tokens[j].value == "NOT":
            i = j
        heads, floors = sites
        floor = heads[-1]+1 if heads else 0
        j = i-1
        while j >= floor and tokens[j].type not in _BOUNDARY and tokens[j].raw not in {"=", "{", "}"}:
            j -= 1
        heads.append(i)
        floors.append(j+1)
    return neighbor, selection


def candidate(sites, start):
    heads, floors = sites
    j = bisect_left(heads, start)
    return heads[j] if j < len(heads) and floors[j] <= start else None


def led_primary(p, i, start, left, sites, family):
    """Return the postfix head, or -1 when a complete new statement owns it."""
    if not sites[0] or candidate(sites, i) is None:
        return None
    h = family.primary_at(p, i, left=True)
    if h is None:
        if i and p.tokens[i-1].type == T.NEWLINE:
            standalone = family.primary_at(p, i)
            if standalone is not None and family.separate(p, i, standalone):
                return -1
        return None
    completed = getattr(left, "op", None) in family.OPS and p.tokens[start].raw != "("
    return -1 if family.separate(p, i, h, after_selection=completed) else h
