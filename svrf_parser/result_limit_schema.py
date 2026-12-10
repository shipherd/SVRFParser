"""Static count rules and the settings that may affect a DRC check map."""
from typing import NamedTuple


class CountLimit(NamedTuple):
    minimum: int
    scope: str
    estimate: bool = False


RESULTS = ("DRC", "MAXIMUM", "RESULTS")
VERTEX = ("DRC", "MAXIMUM", "VERTEX")
LIMITS = {
    RESULTS: CountLimit(0, "drc_map", True),
    VERTEX: CountLimit(4, "drc_map"),
    ("ERC", "MAXIMUM", "RESULTS"): CountLimit(0, "deck"),
    ("ERC", "MAXIMUM", "VERTEX"): CountLimit(4, "deck"),
    (*RESULTS, "NAR"): CountLimit(0, "operation"),
    ("LVS", "PATHCHK", "MAXIMUM", "RESULTS"): CountLimit(1, "operation"),
    ("LVS", "REPORT", "MAXIMUM"): CountLimit(1, "deck"),
    ("PERC", "REPORT", "MAXIMUM"): CountLimit(1, "deck"),
    ("PERC", "REPORT", "PLACEMENT", "LIST", "MAXIMUM"): CountLimit(1, "deck"),
    ("VIRTUAL", "CONNECT", "REPORT", "MAXIMUM"): CountLimit(1, "report"),
}
COMMANDS = frozenset(" ".join(head) for head in LIMITS)
