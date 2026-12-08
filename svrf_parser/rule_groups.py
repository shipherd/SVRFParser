"""Rule-check group fields are names and patterns, not scalar expressions."""

from .exceptions import ParseError
from .modifiers import QuotedScalar
from .symbol_availability import Availability
from .tokens import TokenType as T

_REGEX_ERRORS = {
    "regex_negation": "Negation is not supported for GROUP regular expressions",
    "regex_quoted": "A GROUP regular expression must be quoted",
    "regex_delimiter": "Omit the trailing regex delimiter and flags",
}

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
        for token in tokens[i:j]:
            if token.type == T.STRING and not closed_string(token.raw):
                raise ParseError("Unterminated quoted GROUP field", token.line, token.col, token,
                                 recovery_end=j, recovery_limit=end)
        if t.type == T.STRING and j == i+1:
            value = QuotedScalar(t.value)
        else:
            value = "".join(str(x.value) if x.type in {T.STRING, T.IDENT} else x.raw for x in tokens[i:j])
        yield value, (i,j)
        i = j


def regex_issue(value, spelling, quoted):
    if value.startswith("!/"):
        return "regex_negation"
    if not value.startswith("/"):
        return None
    if not quoted:
        return "regex_quoted"
    body = spelling[1:-1] if spelling else value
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
    elif not scope.lexical_owners:
        status = v.symbol_table.availability(("rules",), node.name, scope.branch_path)
        if status in (Availability.DEFINITE, Availability.CONDITIONAL):
            report = v.error if status == Availability.DEFINITE else v.warning
            report("semantic.group.rule_collision", "A rule check uses this group name", node.name_site())
    if not node.members:
        v.error("semantic.group.empty", "Group has no members", node)
    for i, member in enumerate(node.members):
        if not member:
            v.error("semantic.group.member", "Expected a nonempty group member", node.member_site(i))
        elif member.startswith(("/", "!/")):
            site = node.member_site(i)
            issue = regex_issue(member, site.source_text if site is not node else None, isinstance(member, QuotedScalar))
            if issue:
                v.group_regex_uses.append((issue, site, scope.branch_path))


def finish(v):
    for issue, site, path in v.group_regex_uses:
        status = v.symbol_table.cover(v.group_regex_paths, path)
        if status in (Availability.DEFINITE, Availability.CONDITIONAL):
            report = v.error if status == Availability.DEFINITE else v.warning
            report("semantic.group."+issue, _REGEX_ERRORS[issue], site)
