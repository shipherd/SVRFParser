"""Independent expected layer sites for simple, one-line DEVICE listings."""

import re


_HEADER = re.compile(r"(?im)^[ \t]*DEVICE[ \t]+\w+(?:[ \t]*\([ \t]*\w+[ \t]*\))?[ \t]+"
                     r"(?P<seed>\w+)(?P<inputs>(?:[ \t]+(?:\w+(?:\(\w+\))?|<\w+>))+)"
                     r"[ \t]*(?://[^\n]*)?\r?$")
_INPUT = re.compile(r"(?P<aux><\w+>)|(?P<pin>\w+)(?:\(\w+\))?")


def missing_device_layers(src, count):
    rows = list(_HEADER.finditer(src))
    if len(rows) != count:
        raise AssertionError(f"Expected {count} simple device headers; found {len(rows)}")
    expected = []
    for row in rows:
        expected.append(("semantic.device.unknown_seed_layer", "error", *row.span("seed")))
        for field in _INPUT.finditer(src, *row.span("inputs")):
            role = field.lastgroup
            expected.append((f"semantic.device.unknown_{role}_layer", "error", *field.span(role)))
    return expected
