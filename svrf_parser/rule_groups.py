"""Rule-check group fields are names and patterns, not scalar expressions."""

import re

from . import ast
from .keywords import _EXPR_STARTERS
from .modifiers import QuotedScalar
from .symbol_availability import Availability
from .tokens import TokenType as T

_REGEX_ERRORS = {
    "regex_negation": "Negation is not supported for GROUP regular expressions",
    "regex_quoted": "A GROUP regular expression must be quoted",
    "regex_delimiter": "Omit the trailing regex delimiter and flags",
}

# Only standalone conflicts count, not every word in a multiword command.
_NAME_CONFLICTS = _EXPR_STARTERS.union("""
    AND BY INSIDE NET OUT OUTSIDE TOUCH XOR IN ORNET
    ABUT ACUTE ANGLED COIN COINCIDENT CONNECTED CORNER DIRECT ENCLOSURE
    EXTERNAL INTERNAL INTERSECTING NOTCH OBTUSE OPPOSITE OVERLAP PARA PARALLEL
    PERP PERPENDICULAR PROJ PROJECTING REGION SINGULAR SPACE SQUARE
    ATTACH CONNECT DEV DEVICE DISCONNECT GROUP INCLUDE LAYER SCONNECT TRACE VARIABLE
    DRC ERC LAYOUT LVS PERC PEX SOURCE SVRF TVF UNIT VIRTUAL
    CAPACITANCE DBCLASSIFY DEANGLE EXCLUDE EXTEND FLAG FLATTEN FRACTURE FRINGE
    HCELL INDUCTANCE LABEL LITHO MAGNIFY MASK MEASURE OFFGRID OPCBIAS OPCLINEEND
    OPCSBAR PARASITIC PINS POLYGON PORT PORTS PRECISION RESISTANCE RESOLUTION
    ROTATE SBAR SNAP SRAF_FILL STEP TEXT TITLE TOPEX
""".split())
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")


def _needs_quotes(site):
    raw = site.source_text
    return bool(raw) and (raw.upper() in _NAME_CONFLICTS or _NUMBER.fullmatch(raw) is not None)


def part(token):
    return token.type in (T.IDENT, T.NUMBER, T.STRING) or (
        token.type == T.SYMBOL and token.value in {"?", "*", ":", "::", ".", "-", "+", "$", "/", "!", "%", "~", "^"})


def field_end(tokens, i, limit):
    end = i+1
    while end < limit and tokens[end-1].end_offset == tokens[end].offset and part(tokens[end]):
        end += 1
    return end


def extent(seg, i, option=None):
    while True:
        j = seg.next_non_newline_index(i)
        t = seg._token_at(j)
        if not part(t):
            return j
        end = field_end(seg.tokens, j, seg.length)
        if t.raw == "." and all(x.raw == "." for x in seg.tokens[j:end]):
            return j
        after = seg._token_at(seg.next_non_newline_index(end))
        if after.type == T.SYMBOL and after.value in {"=", "{"}:
            return j
        if option and (flag := option(j)):
            i = flag[1]
            continue
        if end == j+1 and t.type == T.IDENT and (
                seg.starts_same_line_statement_at(j, "top") or j != i and (
                    seg.starts_line_statement_at(j) or seg.starts_operation_at(j))):
            return j
        # Only a word after the whole field can start an operation. The AND
        # token inside a compact pattern such as "check?AND" is still a name.
        if j != i and seg.infix_after_input(end):
            return j
        i = end


def closed_string(raw):
    if len(raw) < 2 or raw[-1] != raw[0]:
        return False
    i = len(raw)-2
    while i > 0 and raw[i] == "\\":
        i -= 1
    return (len(raw)-2-i) % 2 == 0


def fields(tokens, start, end):
    i = start
    while i < end:
        t = tokens[i]
        if t.type == T.NEWLINE:
            i += 1
            continue
        j = field_end(tokens, i, end)
        # GROUP accepts the lexer's implicit string terminator at EOL or EOF.
        if t.type == T.STRING and j == i+1:
            value = QuotedScalar(t.value)
        else:
            value = "".join(str(x.value) if x.type in {T.STRING, T.IDENT} else x.raw for x in tokens[i:j])
        yield value, (i,j)
        i = j


def field_spelling(raw):
    """Make the implicit terminator explicit before joining fields on one line."""
    if '"' not in raw and "'" not in raw:
        return raw
    # A compact field may include several quoted components, e.g. a qualified name.
    quote = None
    escaped = False
    for ch in raw:
        if quote is None:
            if ch in ('"', "'"):
                quote = ch
        elif escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == quote:
            quote = None
    if quote is None:
        return raw
    return raw + ("\\" if escaped else "") + quote


def regex_issue(value, spelling, quoted):
    if value.startswith("!/"):
        return "regex_negation"
    if not value.startswith("/"):
        return None
    if not quoted:
        return "regex_quoted"
    body = value
    if spelling:
        body = spelling[1:-1] if closed_string(spelling) else spelling[1:]
    slash = body.rfind("/")
    if slash > 0 and all(c in "gimsuxy" for c in body[slash+1:]):
        pos = slash
        while pos and body[pos-1] == "\\":
            pos -= 1
        if (slash-pos) % 2 == 0:
            return "regex_delimiter"
    return None


def validate(v, node, scope):
    if not node.name:
        v.error("semantic.group.name", "Expected a nonempty group name", node.name_site())
    elif _needs_quotes(node.name_site()):
        v.error("semantic.group.name", "Quote a numeric or reserved group name", node.name_site())
    if node.name and not scope.lexical_owners:
        status = v.symbol_table.availability(("rules",), node.name, scope.branch_path)
        if status in (Availability.DEFINITE, Availability.CONDITIONAL):
            report = v.error if status == Availability.DEFINITE else v.warning
            report("semantic.group.rule_collision", "A rule check uses this group name", node.name_site())
    if not node.members:
        v.error("semantic.group.empty", "Group has no members", node)
    for i, member in enumerate(node.members):
        site = node.member_site(i)
        if not member:
            v.error("semantic.group.member", "Expected a nonempty group member", site)
        elif _needs_quotes(site):
            v.error("semantic.group.member", "Quote a numeric or reserved group member", site)
        elif member.startswith(("/", "!/")):
            issue = regex_issue(member, site.source_text if site is not node else None, isinstance(member, QuotedScalar))
            if issue:
                v.group_regex_uses.append((issue, site, scope.branch_path))


def _check_group_targets(v, statements):
    # A branch, macro or unresolved include may supply matching rule names.
    groups, rules = [], []
    for node in statements:
        if isinstance(node, (ast.IfDef, ast.Include, ast.MacroCall, ast.DMacro, ast.EncryptedBlock, ast.TvfScript)):
            return
        if isinstance(node, ast.Group):
            raw = node.name_site().source_text or ""
            groups.append((node, node.name if isinstance(node.name, QuotedScalar) else raw))
        elif isinstance(node, ast.RuleCheckBlock):
            rules.append(node.name.upper())
    if len(groups) < 2:
        return
    for node, _ in groups:
        for index, member in enumerate(node.members):
            if not isinstance(member, QuotedScalar):
                continue
            prefix = re.fullmatch(r"/\^?([A-Za-z0-9_]+)\.\*\$?", member)
            if not prefix or not any(g is not node and name.startswith(prefix[1]) for g, name in groups):
                continue
            # Normalized rule spellings may have lost case. Prefer a possible
            # rule match to an erroneous group-only diagnostic.
            if not any(prefix[1].upper() in rule for rule in rules):
                v.error("semantic.group.pattern_target", "A pattern cannot select another group", node.member_site(index))


def finish(v, statements):
    if v.group_regex_paths:
        _check_group_targets(v, statements)
    for issue, site, path in v.group_regex_uses:
        status = v.symbol_table.cover(v.group_regex_paths, path)
        if status in (Availability.DEFINITE, Availability.CONDITIONAL):
            report = v.error if status == Availability.DEFINITE else v.warning
            report("semantic.group."+issue, _REGEX_ERRORS[issue], site)
