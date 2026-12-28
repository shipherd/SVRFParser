"""Option grammar for DFM DEFAULTS. A star denotes one scalar or grouped value."""

from .modifiers import QuotedScalar


# A query combines the effective destinations on reachable branches.
RDB_NO_FILE, RDB_FILE, RDB_NULL = 1, 2, 4

PATTERNS = {
    "RDB": (
        "FILE *", "NOFILE", "FILEDIR *", "NODAL", "NODAL ALL", "NODAL OTHER", "NODAL NULL",
        "NOPSEUDO", "NOPSEUDO NULL", "NOEMPTY", "NOEMPTY NULL", "OUTPUT", "OUTPUT NULL",
        "ALL CELLS", "ALL CELLS NULL", "CELL SPACE", "CELL SPACE NULL", "JOINED", "JOINED NULL",
        "RESULT CELLS *", "CHECKNAME *", "MAXIMUM *", "QUOTENAMES", "QUOTENAMES NULL",
    ),
    "LAYOUT": ("FILE *", "TOP", "PREFIX *", "PREFIX * FILLONLY", "APPEND *", "APPEND * FILLONLY"),
    "FILL": ("COMPRESS PREFIX *", "COMPRESS VERSION *", "COMPRESS LOWERCASE SUFFIX"),
    "DV": ("EXCLUDE SHIELDED RESTRICTED", "EXCLUDE SHIELDED UNRESTRICTED", "EXCLUDE SHIELDED NULL"),
}
_OPTIONS = {k: tuple(tuple(p.split()) for p in v) for k, v in PATTERNS.items()}


def matches_defaults(args, *, partial=False, file_changes=None):
    words = [v.upper() if isinstance(v, str) and not isinstance(v, QuotedScalar) else None for v in args]
    if not words or words[0] not in {"RDB", "FILL", "DV"}:
        return False
    group = words[0]
    start = 1
    if group == "RDB" and len(words) > 1 and words[1] in {"GDS", "OASIS"}:
        group, start = "LAYOUT", 2
    if start == len(words):
        return partial
    # NODAL ALL CELLS can mean NODAL followed by ALL CELLS. Keep both parses.
    good = {len(words)}
    ends = {} if file_changes is not None and not partial and words[0] == "RDB" else None
    for i in range(len(words) - 1, start - 1, -1):
        for pattern in _OPTIONS[group]:
            end = i + len(pattern)
            if end not in good and not (partial and end > len(words)):
                continue
            if all(key == "*" or key == words[i + j] for j, key in enumerate(pattern[:len(words)-i])):
                good.add(i)
                if ends is not None:
                    ends[i] = end
                break
    if ends is not None and start in good:
        i = start
        target = 0 if start == 1 else 1 if words[1] == "GDS" else 2
        while i < len(words):
            if words[i] == "FILE":
                file_changes.append((target, RDB_NULL if target == 0 and words[i+1] == "NULL" else RDB_FILE))
            elif words[i] == "NOFILE":
                file_changes.append((target, RDB_NO_FILE))
            i = ends[i]
    return start in good
