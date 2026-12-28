"""Via capacitance extraction switch and optional diagonal coupling."""

from . import ast, pex_reduce_modes
from .measurement_fields import head
from .pex_inductance_mode import _bad, _boundary


HEADS = {("PEX", "VIA", "CAPACITANCE")}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    for choices in ({"YES", "NO"}, {"DIAGONAL"}):
        # Distinguish a following prefix operation from a layer named like the option.
        if not head(p, i, choices) or pex_reduce_modes._boundary(p, i, required=True):
            if not args:
                _bad(p, i, "Expected YES or NO in PEX VIA CAPACITANCE")
            break
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad(p, i, "Unexpected field after PEX VIA CAPACITANCE")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    """Both fields are closed keyword choices checked during parsing."""
