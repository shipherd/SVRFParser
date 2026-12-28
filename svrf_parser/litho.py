"""Deck-local technology files and static DENSITY CONVOLVE parameter checks."""

import re

from . import ast
from .name_syntax import ascii_name_key
from .preprocessor_guards import coverage


_WORD = re.compile(r"""//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|[^\s/"']+|.""",
                   re.ASCII | re.DOTALL)
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_MESSAGES = {
    "kernel_fields": "Expected SCALE and either GAUSS or FRACTAL with their values",
    "kernel": "GAUSS and FRACTAL kernels cannot be combined",
    "fractal": "A numeric FRACTAL exponent must be positive",
    "rmax": "A FRACTAL kernel requires RMAX",
    "partial": "PARTIAL AUTO requires CONVOLUTION_GRID AUTO on the same kernel",
    "marker": "The marker layer and fill_layer must be specified together",
}


def _parameters(text):
    # LITHO ignores both delimiter lines. Embedded SVRF is not kernel syntax.
    lines = "\n".join(text.splitlines()[1:-1])
    embedded = False
    for match in _WORD.finditer(lines):
        token = match[0]
        if token.isspace() or token.startswith(("//", "/*")):
            continue
        key = ascii_name_key(token)
        if key == "<SVRFSTART>":
            embedded = True
        elif key == "<SVRFEND>":
            embedded = False
        elif not embedded:
            yield key


_KEYS = {"SCALE", "GAUSS", "FRACTAL", "RMAX", "RMIN", "PARTIAL", "CONVOLUTION_GRID",
         "NORMALIZATION", "SKIP", "FILL_LAYER", "DUMMY_FILL"}


def _issues(text, marker):
    words = iter(_parameters(text))
    gauss = fractal = needs_rmax = fill = False
    grid_auto = partial_auto = False
    issues = set()
    while True:
        key = next(words, "")
        if key.startswith("#"):
            return set()  # The parameter language can select kernels dynamically.
        if not key or key == "SCALE":
            if needs_rmax:
                issues.add("rmax")
            if partial_auto and not grid_auto:
                issues.add("partial")
            if not key:
                break
            grid_auto = partial_auto = False
            scale, family, value = next(words, ""), next(words, ""), next(words, "")
            if any(word.startswith("#") for word in (scale, family, value)):
                return set()
            if scale in _KEYS or family not in ("GAUSS", "FRACTAL") or not value or value in _KEYS:
                return {"kernel_fields"}
            gauss |= family == "GAUSS"
            needs_rmax = family == "FRACTAL"
            fractal |= needs_rmax
            if needs_rmax and _NUMBER.fullmatch(value) and (
                    value.startswith("-") or not value.partition("E")[0].strip("+0.")):
                issues.add("fractal")
        elif key == "RMAX":
            value = next(words, "")
            if not value or value in _KEYS:
                return {"rmax"}
            needs_rmax = False
        elif key == "CONVOLUTION_GRID":
            grid_auto = next(words, "") == "AUTO"
        elif key == "PARTIAL":
            partial_auto = next(words, "") == "AUTO"
        elif key in ("FILL_LAYER", "DUMMY_FILL"):
            fill = True
    if not (gauss or fractal):
        issues.add("kernel_fields")
    if gauss and fractal:
        issues.add("kernel")
    if fill != marker and (fill or gauss or fractal):
        issues.add("marker")
    return issues


class LithoFiles:
    def __init__(self):
        self.definitions = {}
        self.uses = []

    def declare(self, validator, node, scope):
        region = validator.symbol_table.guards.resolve(scope.branch_path)
        if region is None:
            return
        name, body = node.arguments
        key = ascii_name_key(name.value), scope.macro_owner
        entries = self.definitions.setdefault(key, [])
        level = coverage((r for r, _ in entries), region)
        if level:
            report = validator.error if level == 2 else validator.warning
            report("semantic.litho.duplicate", "Duplicate LITHO FILE name", name)
        entries.append((region, body.text))

    def convolve(self, op, scope):
        for field in op.modifiers:
            if isinstance(field, ast.DensityFile):
                self.uses.append((op, field, scope.macro_owner, scope.branch_path))

    def finish(self, validator):
        # Search the entire deck, including later declarations. Unmatched names
        # can designate external files and must not be opened or diagnosed.
        for op, field, owner, path in self.uses:
            query = validator.symbol_table.guards.resolve(path)
            if query is None:
                continue
            marker = len(op.operands) > 1
            if field.inline_text is not None:
                sources = [(query, field.inline_text)]
            else:
                key = ascii_name_key(field.parameter_block)
                if owner and key in owner.params:
                    continue
                sources = self.definitions.get((key, owner), [])
                if owner:
                    sources = sources + self.definitions.get((key, None), [])
            problems = {}
            for region, text in sources:
                for issue in _issues(text, marker):
                    problems.setdefault(issue, []).append(region)
            for issue in _MESSAGES:
                if issue in problems and (level := coverage(problems[issue], query)):
                    extra = issue == "marker" and marker
                    report = validator.error if level == 2 and not extra else validator.warning
                    report("semantic.density."+issue, _MESSAGES[issue], op.operands[1] if extra else field)
