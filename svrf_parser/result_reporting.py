"""Report filenames and cell signature controls shared by DRC and ERC."""

from . import ast
from .directive_contract import DIRECTIVE_CONTRACT_REGISTRY
from .measurement_fields import head, no_extra_field
from .results_database import destination, ordered_flags
from .tokens import TokenType as T

EXECUTE_ERC = ("LVS", "EXECUTE", "ERC")
DRC_REPORT = ("DRC", "SUMMARY", "REPORT")
REPORTS = frozenset(c.keywords for c in DIRECTIVE_CONTRACT_REGISTRY.contracts if c.family == "summary_report")
CELL_NAMES = {("DRC", "CELL", "NAME"), ("ERC", "CELL", "NAME")}
HEADS = REPORTS | CELL_NAMES


def _report_order(name):
    contract = DIRECTIVE_CONTRACT_REGISTRY.get(name)
    return {**dict.fromkeys(contract.value_sets["modes"], 1),
            **{flag: i for i, flag in enumerate(contract.ordered_values["flags"], 2)}}


_ORDERS = {name: _report_order(name) for name in REPORTS}
_REPORT_WORDS = frozenset().union(*_ORDERS.values())
_CELL_ORDER = {"CELL SPACE": 1, "XFORM": 2, "ALL": 3}
_CELL_WORDS = {"YES", "NO", "CELL", "SPACE", "XFORM", "ALL"}


def parse(p, words, end):
    name = tuple(words)
    if name in REPORTS:
        node = destination(p, words, end, include=name == DRC_REPORT)
        if not node.arguments or isinstance(node.arguments[0], ast.Include):
            return node
        keys = _REPORT_WORDS
    else:
        node = ast.Directive(keywords=words, arguments=[], **p._loc(p._cur()))
        p.pos = end
        keys = _CELL_WORDS
    while head(p, i := p._next_non_newline_index(), keys):
        word = p.tokens[i].value
        p.pos = i + 1
        if word == "CELL" and p._take_field_token(T.IDENT, "SPACE"):
            word = "CELL SPACE"
        node.arguments.append(p._finish_node(ast.GeometryOption(word, []), i))
    no_extra_field(p, " ".join(words))
    return node


def validate(v, node):
    name, args = tuple(node.keywords), node.arguments
    report = name in REPORTS
    if not args:
        v.error("semantic.directive.missing_argument", "Expected a report filename" if report else "Expected YES or NO", node)
        return
    if report:
        if isinstance(args[0], ast.Include):
            return
        if not args[0].value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty report filename", args[0])
        order = _ORDERS[name]
    else:
        if args[0].kind not in {"YES", "NO"}:
            v.error("semantic.directive.invalid_value", "Expected YES or NO before cell signature options", args[0])
            return
        order = _CELL_ORDER if args[0].kind == "YES" else {}
    ordered_flags(v, args[1:], order, "Unexpected, repeated or out-of-order output option")
