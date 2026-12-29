"""Static TVF libraries: no Tcl evaluation, substitution, or external reads."""

import re

from .preprocessor_guards import coverage


_SPACE = " \t\r\n\f\v"
_PROC = re.compile(
    r"proc[ \t]+(?:::)?([a-zA-Z0-9_.-]+(?:::[a-zA-Z0-9_.-]+)*)[ \t]+"
    r"\{\s*\}[ \t]+\{([^{}]*)\}[ \t]*(?=[;\r\n]|\Z)", re.ASCII)
_RETURN = re.compile(r"return(?:[ \t]+[a-zA-Z0-9_.+-]+)?")


def literal_procedures(body):
    """Index only closed libraries of zero-argument procs with literal returns."""
    if not isinstance(body, str) or not body.startswith("[") or not body.endswith("]"):
        return None
    text = body[1:-1].strip(_SPACE)
    if not text.startswith("/*") or not text.endswith("*/") or "\\" in text:
        return None
    text = text[2:-2]
    names = set()
    i = 0
    while i < len(text):
        if text[i] in _SPACE + ";":
            i += 1
        elif text[i] == "#":
            while i < len(text) and text[i] not in "\r\n":
                i += 1
        else:
            match = _PROC.match(text, i)
            if not match:
                return None
            command = match[2].strip(_SPACE)
            if command and not _RETURN.fullmatch(command):
                return None
            names.add(match[1])
            i = match.end()
    return names or None


class Procedures:
    def __init__(self):
        self.names = {}
        self.opaque = set()

    def declare(self, body, region, certain):
        names = literal_procedures(body) if certain else None
        if names is None:
            self.opaque.add(region)
        else:
            for name in names:
                self.names.setdefault(name, set()).add(region)

    def check(self, validator, site, name, region, certain):
        if not name or coverage(self.opaque, region):
            return
        level = coverage(self.names.get(name.removeprefix("::"), ()), region)
        if level < 2:
            (validator.error if certain and not level else validator.warning)(
                "semantic.tvf.undefined_procedure", "Procedure not defined in TVF FUNCTION", site)
