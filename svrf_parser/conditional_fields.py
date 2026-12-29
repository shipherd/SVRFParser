"""Claim a conditional as part of an operation only if every branch belongs to it."""

from . import ast
from .exceptions import NestingLimitError, ParseError
from .tokens import TokenType as T

OPENERS = frozenset({"#IFDEF", "#IFNDEF", "#IFDEF_EXP"})


def field_choice(p, i, read_field, owns_error=None):
    save, count = p.pos, len(p.warnings)
    frames, owned, fault, confirmed = [], False, None, False
    try:
        while True:
            p.pos = i
            t = p.tokens[i]
            if t.type == T.PREPROCESSOR and t.value in OPENERS:
                start, name, value, negated = p._ifdef_header()
                cls = ast.IfDefExp if t.value == "#IFDEF_EXP" else ast.IfDef
                n = cls(name=name or "", value=value, negated=negated, **p._loc(start))
                if frames:
                    frames[-1][1].append(n)
                frames.append((n, n.then_body, i))
            elif t.type == T.PREPROCESSOR and t.value in {"#ELSE", "#ENDIF"}:
                n, body, start = frames[-1]
                p._advance()
                p._collect_line_text()
                if t.value == "#ELSE":
                    if body is n.else_body:
                        break
                    frames[-1] = (n, n.else_body, start)
                else:
                    p._finish_node(n, start)
                    frames.pop()
                    if not frames:
                        if owned and len(p.warnings) == count:
                            if fault is None:
                                return n
                            fault.recovery_end = fault.recovery_limit = p.pos
                            confirmed = True
                        break
            else:
                try:
                    m = read_field(p, i)
                except NestingLimitError:
                    raise
                except ParseError as exc:
                    # Commit a malformed field only after the rest of the block
                    # is also known to belong to the same operation.
                    if not owns_error or not exc.recovery_limit or exc.recovery_limit <= i or not owns_error(p, i):
                        break
                    fault = fault or exc
                    p.pos = exc.recovery_limit
                else:
                    if m is None:
                        break
                    frames[-1][1].append(m)
                owned = True
            i = p._next_non_newline_index()
    except NestingLimitError:
        raise
    except ParseError:
        pass
    if confirmed:
        raise fault
    p.pos = save
    del p.warnings[count:]
    return None
