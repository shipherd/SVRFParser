"""DRC RECON check names and original-layer selectors."""

from . import ast, drc_check_order, rule_groups, rule_selection
from .name_syntax import ascii_name_key, name_from_span, spelled_name
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .tokens import TokenType as T


HEADS = {("DRC", "RECON", action, "CHECK", *suffix)
         for action in ("ADD", "REMOVE") for suffix in ((), ("BY", "LAYER"))}
_SELECT = ("DRC", "SELECT", "CHECK")
_UNSELECT = ("DRC", "UNSELECT", "CHECK")
_CHECK_SETS = {"RECON_DEFAULT", "RECON_DENSITY", "RECON_OFFGRID", "RECON_CONNECT",
               "RECON_DV", "RECON_MP", "RECON_PM"}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    layers = words[-1] == "LAYER"
    p.pos = end
    if not layers:
        # LAYER::Pin is a compact check name. A detached qualifier is not.
        by = p._next_non_newline_index(end)
        if p.tokens[by].type == T.IDENT and p.tokens[by].value == "BY":
            i = p._next_non_newline_index(by+1)
            if (p.tokens[i].type == T.IDENT and p.tokens[i].value == "LAYER"
                    and p.tokens[i+1].raw in {":", "::"} and p.tokens[i].end_offset != p.tokens[i+1].offset
                    and not p._field_definition(i)):
                drc_check_order._issue(p, i+1, "Unexpected qualifier after BY LAYER")
    args = []
    while True:
        i = p._next_non_newline_index()
        end = drc_check_order._selector_end(p, i)
        if end is None:
            break
        t = p.tokens[i]
        if end == i or t.raw == "." and all(x.raw == "." for x in p.tokens[i:end]):
            drc_check_order._issue(p, i, "Expected a RECON selection name")
        if p.tokens[end-1].raw in {":", "::"}:
            drc_check_order._issue(p, end-1, "Incomplete qualified RECON name")
        for j in range(i, end):
            if p.tokens[j].type == T.STRING and not rule_groups.closed_string(p.tokens[j].raw):
                drc_check_order._issue(p, j, "Unterminated quoted selection name")
        if not layers or t.type == T.STRING and end == i+1:
            value = ast.StringLiteral(name_from_span(p.tokens, i, end, preserve_case=True))
        elif end == i+1 and t.type == T.NUMBER:
            value = ast.NumberLiteral(t.value)
        elif end == i+2 and t.raw in {"+", "-"} and p.tokens[i+1].type == T.NUMBER:
            value = ast.NumberLiteral(p.tokens[i+1].value * (-1 if t.raw == "-" else 1))
        else:
            name = name_from_span(p.tokens, i, end) or t.raw
            value = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        p.pos = end
        args.append(p._finish_node(value, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        layer = node.keywords[-1] == "LAYER" and not (isinstance(arg, ast.StringLiteral) and "*" in arg.value)
        yield "layer" if layer else "literal", arg


def validate(v, node, scope):
    rule_selection.validate(v, node, scope)


def bare_check_set(arg):
    return ascii_name_key(arg.value) in _CHECK_SETS and arg.source_text == arg.value


def _exact(name):
    return name and not any(c in name for c in "*?$/")


def finish(v, statements):
    # Only exact, closed check lists can prove a name was excluded. RECON
    # itself never contributes to DRC SELECT, regardless of statement order.
    selected, unselected, limits, uses = {}, {}, set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, (ast.Group, ast.Include, ast.MacroCall, ast.EncryptedBlock, ast.TvfScript)):
            return
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words in HEADS:
            if certain and words[-1] == "CHECK":
                uses.append((node, region))
        elif words in (_SELECT, _UNSELECT):
            if not certain or not node.arguments:
                return
            index = selected if words == _SELECT else unselected
            for arg in node.arguments:
                # A separated qualifier can split an ordinary selector into
                # multiple fields. Those fragments cannot prove exclusion.
                raw = arg.source_text or ""
                if not _exact(arg.value) or raw.startswith(":") or raw.endswith(":"):
                    return
                index.setdefault(ascii_name_key(arg.value), set()).add(region)
            if words == _SELECT:
                limits.add(region)
        elif words == (*_SELECT, "BY", "LAYER"):
            return
    if not selected and not unselected:
        return
    for node, region in uses:
        for arg in node.arguments:
            if not _exact(arg.value):
                continue
            key = ascii_name_key(arg.value)
            # Only bare set keywords refer to a subset of the selected checks.
            if bare_check_set(arg):
                continue
            level = max(coverage(unselected.get(key, ()), region),
                        coverage_excluding(limits, selected.get(key, ()), region))
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.drc_recon.not_selected", "RECON requires a selected DRC check", arg)
