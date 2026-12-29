"""Shared stack for nested statement and expression parsers."""

from .exceptions import NestingLimitError, ParseError


def run_steps(root):
    """Drive generators that yield child parsers and receive their results."""
    stack = [root]
    value = error = None
    try:
        while stack:
            try:
                if error is None:
                    child = stack[-1].send(value)
                else:
                    try:
                        child = stack[-1].throw(error)
                    finally:
                        error = None
            except StopIteration as done:
                stack.pop()
                value = done.value
            except NestingLimitError:
                # A resource limit must not trigger syntax recovery or bracket fallback.
                raise
            except ParseError as exc:
                stack.pop()
                if not stack:
                    raise
                # Let the owning parser apply its normal recovery policy.
                error = exc
            else:
                stack.append(child)
                value = None
        return value
    finally:
        for frame in reversed(stack):
            frame.close()
