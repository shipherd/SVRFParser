"""Check DFM declarations and their consumers in the configured local reference."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser.exceptions import SVRFError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


FUNCTION = "DFM FUNCTION"
FILTER = "DFM FILTER"
BOUNDARY = "DFM CELLBOUNDARY"
FAULT = "DFM SPEC RANDOM SPOT FAULT"

_NUM = r"-?(?:\d+(?:\.\d+)?|\.\d+)"
_BOUND = re.compile(r"(<=|>=|==|!=|<|>)\s*(" + _NUM + r")")
_FUNCTION = re.compile(r"\bDFM\s+FUNCTION\s*(\[\s*(\w+)\s*\(([^)]*)\)[^]]+\])", re.I)
_TVF = re.compile(r"\bTVF\s+FUNCTION\s+(\w+)\s*(\[\s*/\*.*?\*/\s*\])", re.I | re.S)
_PROPERTY = re.compile(r"\[\s*([\w-]+)\s*=\s*(\w+\s*\([^]]*\)|" + _NUM + r")\s*\]"
                       r"(?:\s*" + _BOUND.pattern + r")?")
_CALL = re.compile(r"(\w+)\s*\((.*)\)", re.S)
# These calls nest one level. Keep commas in the inner call out of the outer argument list.
_ARG = re.compile(r'\w+\s*\([^()]*\)|"[^"]*"|' + _NUM + r"|[\w-]+")
_FILTER = re.compile(r"\b(\w+)\s*=\s*(DFM\s+FILTER)\s+(\(\s*\w+\s*\)|\w+)", re.I)
_CRITERION = re.compile(r"ORIENTATION\s+HORIZONTAL|"
                        r"(?:HOLECOUNT|SHAPEAREA|SIZEX|EDGECOUNT)(?:\s*" + _BOUND.pattern + r")+", re.I)
_SPEC = re.compile(r"\bDFM\s+SPEC\s+RANDOM\s+SPOT\s+FAULT\s+([\w.]+)", re.I)
_SECTION = re.compile(r"(PRIMITIVE|COMPLEX)\s+FAULTS\s+(.*?)\bEND\s+\1\s+FAULTS", re.I | re.S)
_PRIMITIVE = re.compile(r"([\w.]+)\s+(\w+)(?:\s+(\w+))?\s+(?:SHORT|OPEN)"
                        r"(?:\s+EXCLUDE\s+FAULTS\s+BETWEEN\s+(\w+)\s+&\s+(\w+))?\s*;", re.I)
_COMPLEX = re.compile(r"([\w.]+)\s+([\w.]+)\s+EXCLUDING\s+([\w.]+)\s*;", re.I)
_CAF = re.compile(r"(?:(?P<target>[\w.]+)\s*=\s*)?(?P<op>DFM\s+CAF)\s+"
                  r"(?:SPEC\s+(?P<spec>[\w.]+)\s+(?P<fault>[\w.]+)|"
                  r"(?P<input>\w+)\s+(?:SHORT|OPEN)(?:\s+EXCLUDING\s+(?:SHORT|OPEN))?)"
                  r"\s+R\s+(?P<radius>" + _NUM + r")\s+INSIDE\s+OF\s+LAYER\s+(?P<extent>[\w.]+)", re.I)


def _code(src):
    return re.sub(r"//[^\r\n]*|/\*.*?\*/", lambda m: " " * len(m[0]), src, flags=re.S)


def _layers(node):
    return [(n["name"], offsets(n)) for n in descendants(node) if n["type"] == "LayerRef"]


def _bounds(node):
    return [(n["op"], offsets(n), n["value"]["type"], n["value"]["value"], offsets(n["value"]))
            for n in descendants(node) if n["type"] == "Constraint"]


def _expected_bounds(code, start, end):
    return [(b[1], b.span(), "NumberLiteral", float(b[2]), b.span(2))
            for b in _BOUND.finditer(code, start, end)]


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmFunction(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        titles = {FUNCTION, FILTER, BOUNDARY, FAULT}
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))

    def roots(self, src):
        try:
            return self.trees(src)[1]
        except SVRFError as exc:
            raise self.failureException(f"Strict round trip failed: {type(exc).__name__} "
                                        f"at {exc.line}:{exc.col}") from None

    def check_value(self, code, span, node, *, label=False):
        self.assertEqual(offsets(node), span)
        text = code[slice(*span)]
        call = _CALL.fullmatch(code, *span)
        if call:
            self.assertEqual(node["type"], "FuncCall")
            name = call[1].upper()
            self.assertTrue(node["name"] == name)
            pos = call.start(2)
            labels = {"VPROPERTY": 1, "VPROPERTY_REF": 0, "SVPROPERTY_REF": 0, "SPROPERTY_REF": 0}
            args = _ARG.finditer(code, *call.span(2))
            for j, (arg, child) in enumerate(zip(args, node["args"], strict=True)):
                self.assertTrue(code[pos:arg.start()].strip() == ("," if j else ""))
                self.check_value(code, arg.span(), child, label=labels.get(name) == j)
                pos = arg.end()
            self.assertTrue(not code[pos:call.end(2)].strip(), "Unaccounted call argument")
        elif label or text.startswith('"'):
            self.assertEqual(node["type"], "StringLiteral")
            self.assertTrue(node["value"] == text.strip('"'))
        elif re.fullmatch(_NUM, text):
            self.assertEqual(node["type"], "NumberLiteral")
            self.assertTrue(node["value"] == float(text))
        else:
            self.assertEqual(node["type"], "LayerRef")
            self.assertTrue(node["name"] == text.upper())

    def check_function_bodies(self, root, signatures, tvf):
        directives = [n for n in root["statements"] if n["type"] == "Directive"]
        funcs = [n for n in directives if n["keywords"] == ["DFM", "FUNCTION"]]
        for m, fn in zip(signatures, funcs, strict=True):
            self.assertEqual(offsets(fn), m.span())
            body, = fn["arguments"]
            self.assertEqual((body["type"], offsets(body)), ("OperationClause", m.span(1)))
            self.assertTrue(body["text"] == " ".join(m[1].split()))
        # The SVRF wrapper owns the opaque TVF body; do not parse the script as SVRF.
        wrappers = [n for n in directives if n["keywords"] == ["TVF", "FUNCTION"]]
        for m, fn in zip(tvf, wrappers, strict=True):
            self.assertEqual(offsets(fn), m.span())
            self.assertTrue(tuple(fn["arguments"]) == m.groups())

    def test_function_declarations_and_property_calls(self):
        blocks = self.pages[FUNCTION]
        arities = (1, 0, 3, 1, 3, 3, 0, 3, 0, 1, 2)
        properties = (0, 1, 0, 0, 0, 0, 2, 0, 3, 4, 1)
        # The first three call sites follow their declarations in separate listings.
        declarations = {2: 1, 7: 6, 9: 8, 10: 10, 11: 11}
        for i, (src, arity, count) in enumerate(zip(blocks, arities, properties, strict=True), 1):
            with self.subTest(block=i):
                code = _code(src)
                signatures = list(_FUNCTION.finditer(code))
                tvf = list(_TVF.finditer(src))
                fields = list(_PROPERTY.finditer(code))
                self.assertEqual((len(signatures), len(tvf), len(fields)),
                                 (int(bool(arity)), int(i in (8, 10, 11)), count))
                for signature in signatures:
                    args = signature[3].split(",")
                    self.assertEqual(len(args), arity)
                    self.assertTrue(all(re.fullmatch(r"\s*(?:NUMBER|LAYER|STRING|VECTOR|VSTRING)\s+\w+\s*",
                                                     arg, re.I) for arg in args))
                for root in self.roots(src):
                    self.check_function_bodies(root, signatures, tvf)
                    defs = [n for n in descendants(root) if n["type"] == "DfmPropertyDefinition"]
                    for m, field in zip(fields, defs, strict=True):
                        self.assertEqual(offsets(field), m.span())
                        self.check_value(code, m.span(1), field["name"], label=True)
                        self.check_value(code, m.span(2), field["expression"])
                        self.assertEqual(_bounds(field), _expected_bounds(code, m.end(2), m.end()))
                    if count:
                        index = declarations[i]
                        signature, = _FUNCTION.finditer(_code(blocks[index-1]))
                        calls = [n for n in descendants(defs)
                                 if n["type"] == "FuncCall" and n["name"] == signature[2].upper()]
                        self.assertEqual([len(n["args"]) for n in calls], [arities[index-1]] * (2 if i == 9 else 1))
                if arity and not tvf:
                    self.check(src)

    def test_function_description_declarations(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        _, blocks = next(reference_pages(root, titles={FUNCTION}, all_pre=True))
        # Only complete declarations, not the matrix grammar or the illustrated output.
        extra = [s for s in blocks if s not in self.pages[FUNCTION] and _FUNCTION.search(_code(s))]
        for i, (src, arity) in enumerate(zip(extra, (2, 1, 3, 3, 1), strict=True), 1):
            with self.subTest(description=i):
                signature, = _FUNCTION.finditer(_code(src))
                self.assertEqual(len(signature[3].split(",")), arity)
                tvf = list(_TVF.finditer(src))
                for data in self.roots(src):
                    self.check_function_bodies(data, [signature], tvf)

    def test_function_malformed_data_delimiters(self):
        for index in (1, 6):
            src = self.pages[FUNCTION][index-1]
            code = _code(src)
            end = code.rindex("]")
            close = code.rindex("}", 0, end)
            cases = {
                "missing brace": (src[:close] + src[close+1:], end-1, end),
                "wrong closer": (src[:close] + ")" + src[close+1:], close, close+1),
                "extra brace": (src[:end] + "}" + src[end:], end, end+1),
                "missing bracket": (src[:end], end, end),
            }
            for case, (broken, start, stop) in cases.items():
                with self.subTest(block=index, case=case):
                    self.check_diagnostics(broken, [("validation.parse_error", "error", start, stop)])

    def test_filter_criteria_belong_to_one_operation(self):
        for i, (src, count) in enumerate(zip(self.pages[FILTER], (4, 4, 1, 2), strict=True), 1):
            with self.subTest(block=i):
                code = _code(src)
                head, = _FILTER.finditer(code)
                criteria = list(_CRITERION.finditer(code, head.end()))
                self.assertEqual(len(criteria), count)
                end = head.end()
                for m in criteria:
                    self.assertTrue(not code[end:m.start()].strip(), "Unaccounted filter input")
                    end = m.end()
                self.assertTrue(not code[end:].strip(), "Unaccounted filter suffix")
                for root in self.roots(src):
                    stmt = root["statements"][-1]
                    self.assertEqual((stmt["type"], offsets(stmt)), ("LayerAssignment", (head.start(), end)))
                    self.assertTrue(stmt["name"] == head[1].upper())
                    op = stmt["expression"]
                    self.assertEqual((op["type"], op["op"], offsets(op)), ("DRCOp", FILTER, (head.start(2), end)))
                    self.assertEqual(_bounds(op), _expected_bounds(code, head.end(), end))
                    self.assertTrue(_layers(op) == [(head[3].strip("() \t").upper(), head.span(3))],
                                    "Filter criteria must not become layer references")
                    for m, clause in zip(criteria, op["modifiers"], strict=True):
                        self.assertEqual(offsets(clause), m.span())
                        self.assertEqual(clause["kind"].split()[0], m[0].split()[0].upper())
                        self.assertEqual(_bounds(clause), _expected_bounds(code, *m.span()))
                if i in (3, 4):
                    self.check(src)

    def test_cellboundary_used_in_fill_spacing(self):
        src, = self.pages[BOUNDARY]
        code = _code(src)
        boundary, = re.finditer(r"(\w+)\s*=\s*(DFM\s+CELLBOUNDARY)\s+(\w+)\s+(USER)\b", code, re.I)
        spec, = re.finditer(r'DFM\s+SPEC\s+FILL\s+"(\w+)"\s+(\w+)', code, re.I)
        spacing, = re.finditer(r"\bSPACE\b[^\r\n]*?\b(\w+)[ \t]*$", code, re.I | re.M)
        use, = re.finditer(r"(\w+)\s*=\s*(DFM\s+FILL)\s+(\w+)", code, re.I)
        self.assertTrue(spacing[1].upper() == boundary[1].upper() and use[3] == spec[1])
        for root in self.roots(src):
            assignment, fill, result = root["statements"]
            self.assertEqual((assignment["type"], offsets(assignment)), ("LayerAssignment", boundary.span()))
            self.assertTrue(assignment["name"] == boundary[1].upper())
            self.assertEqual((fill["type"], fill["kind"]), ("DfmSpec", "FILL"))
            self.assertTrue(fill["name"] == spec[1])
            self.assertEqual(offsets(fill), (spec.start(), spacing.end(1)))
            source, = fill["arguments"]
            self.check_value(code, spec.span(2), source)
            clause = fill["body"][-1]
            self.assertEqual((clause["type"], clause["keywords"]), ("DfmClause", ["SPACE"]))
            self.assertEqual(offsets(clause), (spacing.start(), spacing.end(1)))
            self.check_value(code, spacing.span(1), clause["arguments"][-1])
            consumer = result["expression"]
            self.assertEqual((consumer["op"], offsets(consumer)), ("DFM FILL", (use.start(2), use.end())))
            name, = consumer["operands"]
            self.assertEqual((name["type"], offsets(name)), ("TraceName", use.span(3)))
            self.assertTrue(name["name"] == spec[1])
            op = assignment["expression"]
            self.assertEqual((op["type"], op["op"], offsets(op)),
                             ("DRCOp", BOUNDARY, (boundary.start(2), boundary.end())))
            self.assertTrue(_layers(op) == [(boundary[3].upper(), boundary.span(3))],
                            "Boundary mode must not become a second input layer")
            mode, = op["modifiers"]
            self.assertEqual((mode["kind"], offsets(mode)), ("USER", boundary.span(4)))

    def check_fault_spec(self, code, sections, consumers, spec):
        header, = _SPEC.finditer(code)
        self.assertEqual((spec["type"], offsets(spec)), ("DfmSpec", (header.start(), sections[-1].end())))
        self.assertEqual(" ".join((spec["kind"], spec["variant"])).strip(), "RANDOM SPOT FAULT")
        self.assertTrue(spec["name"].upper() == header[1].upper())
        body_spans = {offsets(n) for n in descendants(spec["body"])}
        primitive = list(_PRIMITIVE.finditer(code, *sections[0].span(2)))
        self.assertEqual(len(primitive), sections[0][2].count(";"))
        layers = [(m[j].upper(), m.span(j)) for m in primitive for j in range(2, 6) if m[j]]
        self.assertTrue(_layers(spec) == layers, "Primitive fault inputs or positions differ")
        names = {m[1].upper() for m in primitive}
        for entry in primitive:
            self.assertIn(entry.span(), body_spans)
        if len(sections) == 2:
            complex_faults = list(_COMPLEX.finditer(code, *sections[1].span(2)))
            self.assertEqual(len(complex_faults), sections[1][2].count(";"))
            for entry in complex_faults:
                self.assertIn(entry.span(), body_spans)
                self.assertTrue({entry[2].upper(), entry[3].upper()} <= names)
            names = {m[1].upper() for m in complex_faults}
        for m in consumers:
            self.assertTrue(m["spec"].upper() == header[1].upper() and m["fault"].upper() in names)

    def test_spot_fault_sections_and_caf_consumers(self):
        counts = ((1, 0), (0, 1), (0, 1), (2, 2), (2, 2), (0, 2))
        for i, (src, expected) in enumerate(zip(self.pages[FAULT], counts, strict=True), 1):
            with self.subTest(block=i):
                code = _code(src)
                sections = list(_SECTION.finditer(code))
                consumers = list(_CAF.finditer(code))
                self.assertEqual((len(sections), len(consumers)), expected)
                for root in self.roots(src):
                    statements = root["statements"]
                    if sections:
                        spec, *statements = statements
                        self.check_fault_spec(code, sections, consumers, spec)
                    for m, stmt in zip(consumers, statements, strict=True):
                        self.assertEqual(offsets(stmt), m.span())
                        if m["target"]:
                            self.assertEqual(stmt["type"], "LayerAssignment")
                            self.assertTrue(stmt["name"] == m["target"].upper())
                            stmt = stmt["expression"]
                        self.assertEqual((stmt["type"], stmt["op"], offsets(stmt)),
                                         ("DRCOp", "DFM CAF", (m.start("op"), m.end())))
                        radius, = [n for n in descendants(stmt) if n["type"] == "NumberLiteral"]
                        self.check_value(code, m.span("radius"), radius)
                        inputs = [(m[j].upper(), m.span(j)) for j in ("input", "extent") if m[j]]
                        self.assertTrue(_layers(stmt) == inputs, "CAF layer roles or source positions differ")
