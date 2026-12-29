"""Source-based checks for pattern controls, without embedding manual examples."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import chapter_blocks, reference_pages


# Counts include other pattern controls used in the same deck, e.g. EXPORT.
_COUNTS = {
    "ANALYZE": (1, 3, 4),
    "CAPTURE": (1, 1, 1, 1),
    "CLASSIFY": (1, 1, 1, 1),
    "CLUSTER": (3,),
    "EXPORT": (1, 1),
    "FILTER": (2,),
    "SMOOTH": (2, 0),
}
_TITLES = {"DFM PATTERN " + key for key in _COUNTS}
_PUZZLE = ('LibQ = DFM PATTERN IMPORT PMDB "LibQ"\n'
           'OutQ = DFM PUZZLE ANALYZE UNMERGED LibQ BBOX_MARKER ')
_HEAD = re.compile(r"^[ \t]*(?:\w+[ \t]*=[ \t]*)?(DFM\s+PATTERN\s+("
                   + "|".join(_COUNTS) + r"))\b", re.I | re.M)
_STOP = re.compile(r"^[ \t]*(?:\w+[ \t]*[={]|\}|DFM\b)", re.I | re.M)
_COMMENT = re.compile(r'"[^"]*"|//[^\r\n]*')
_WORD = re.compile(r"\w+")
_NUMBER = re.compile(r"(?<![\w.])(?:\d+(?:\.\d*)?|\.\d+)(?![\w.])")
_SIZE = re.compile(r"\b(?:MASK|MARKER)\s+([A-Za-z_]\w*)\b", re.I)
_LAYER = re.compile(r"\b(?:LAYER_TARGET|LAYER_HOTSPOT|LAYER_PATTERN_MASK|SEED|LAYER_MASK|"
                    r"PRESERVE(?!\s+ALLOW_TIES\b))\s+(\w+)\b", re.I)
_LABEL = re.compile(r"\b(?:PROPERTY|CLASSIFY_PROPERTY|REF_CLASSIFY_PROPERTY|CLASS_COUNT|PATTERN_COUNT|"
                    r"REF_DUP_COUNT|DUP_COUNT|INDEX_PROP|PATTERN_NAME_PROP|PATTERN_PROP)\s+(\w+)", re.I)
_FILE = re.compile(r'\b(?:OUTFILE|OUTREF_ALL|REFERENCE_LIB(?!\s+OUTREF_ALL\b)|'
                   r'(?:PMDB|EMBEDDED)\s+\w+)\s+("[^"]*"|\S+)', re.I)
_BOUND = re.compile(r"(<=|>=|==|<|>)\s*([\d.]+)")


def _mask_comments(source):
    return _COMMENT.sub(lambda m: " " * len(m[0]) if m[0].startswith("//") else m[0], source)


def _controls(text):
    for head in _HEAD.finditer(text):
        stop = _STOP.search(text, head.end())
        end = len(text[:stop.start() if stop else None].rstrip())
        yield head[2].upper(), head.start(1), head.end(), end


def _references(text, kind, start, end):
    """Positional inputs and named input clauses, not property names or flags."""
    words = list(_WORD.finditer(text, start, end))
    if kind == "ANALYZE":
        # The classification chapter has multiple targets before the capture layer.
        group = text.index("(", start, end)
        inputs = [w.span() for w in words[1:] if w.start() < group]
        # A symbolic MARKER size is a scalar reference, not a function argument.
        size = _SIZE.search(text, group, end)
        return inputs + ([size.span(1)] if size else [])
    if kind == "EXPORT":
        positional = words[1:2]
    elif kind == "FILTER":
        positional = words[:next(i for i, w in enumerate(words) if w[0].upper() == "PROPERTY")]
    elif kind in ("SMOOTH", "CLUSTER"):
        positional = words[:1]
    else:
        positional = []
    return [w.span() for w in positional] + [m.span(1) for m in _LAYER.finditer(text, start, end)]


class _PatternChecks(CrossParserChecks):
    def check_control(self, text, node, kind, start, body, end):
        self.assertEqual((node["type"], node["op"], offsets(node)),
                         ("DRCOp", "DFM PATTERN " + kind, (start, end)))
        fields = sorted(descendants(node), key=offsets)

        def sites(tag):
            return [(offsets(n), n) for n in fields if n["type"] == tag]

        if kind == "ANALYZE":
            self.assertFalse(any(n["type"] == "FuncCall" for n in fields),
                             "Parenthesized capture mode became a call on the capture layer")
        refs = _references(text, kind, body, end)
        layers = sites("LayerRef")
        self.assertEqual([span for span, _ in layers], refs, "Incorrect pattern input references")
        for span, arg in layers:
            self.assertTrue(arg["name"] == text[slice(*span)].upper())
        labels = sites("DfmPropertyLabel")
        self.assertEqual([span for span, _ in labels], [m.span(1) for m in _LABEL.finditer(text, body, end)])
        for span, label in labels:
            self.assertTrue(label["name"] == text[slice(*span)])
        literals = dict(sites("StringLiteral"))
        for name in _FILE.finditer(text, body, end):
            self.assertIn(name.span(1), literals.keys())
            self.assertTrue(literals[name.span(1)]["value"] == name[1].strip('"'))
        self.assertEqual([(span, n["value"]) for span, n in sites("NumberLiteral")],
                         [(m.span(), float(m[0])) for m in _NUMBER.finditer(text, body, end)])
        self.assertEqual([(span, c["op"], offsets(c["value"])) for span, c in sites("Constraint")],
                         [(m.span(), m[1], m.span(2)) for m in _BOUND.finditer(text, body, end)])

    def check_source(self, source, count):
        text = _mask_comments(source)
        expected = list(_controls(text))
        self.assertEqual(len(expected), count)
        _, roots = self.trees(source)
        for root in roots:
            ops = [n for n in descendants(root) if n.get("op") in _TITLES]
            self.assertEqual(len(ops), count)
            for op, row in zip(ops, expected, strict=True):
                self.check_control(text, op, *row)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePatternControls(_PatternChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles=_TITLES))
        cls.listings = dict(reference_pages(cls.root, titles=_TITLES, all_pre=True))

    def test_marked_decks(self):
        for kind, counts in _COUNTS.items():
            blocks = self.pages["DFM PATTERN " + kind]
            for index, (src, count) in enumerate(zip(blocks, counts, strict=True), 1):
                with self.subTest(kind=kind, block=index):
                    if count:
                        self.check_source(src, count)
                    else:
                        # The companion deck uses MATCH, not SMOOTH. Its MAP
                        # violates the layer-map rule for alphanumeric names.
                        self.assertEqual((kind, index), ("SMOOTH", 2))
                        self.assertEqual(list(_controls(_mask_comments(src))), [])
                        self.check_map_quoting(src)

    def check_map_quoting(self, original):
        # DFM SPEC PATTERN MATCH LAYER_MAP permits unquoted numeric keys
        # and unquoted layout bindings, but not unquoted pattern names.
        mapping, = re.finditer(r"(?i)\bMAP\s*\[([^\]]+)\]", original)
        bare = re.compile(r"\b[A-Za-z_]\w*(?=\s*\()")
        names = list(bare.finditer(original, *mapping.span(1)))
        self.assertEqual(len(names), 3)
        src = original
        for i, name in enumerate(names):
            start, end = name.start() + 2*i, name.end() + 2*i
            self.check_diagnostics(src, [("validation.parse_error", "error", start, end)])
            src = src[:start] + '"' + name[0] + '"' + src[end:]

        # Only the separately adapted deck is a strict positive.
        _, roots = self.trees(src)
        for root in roots:
            entries = [n for n in descendants(root) if n["type"] == "PatternMapEntry"]
            self.assertEqual(len(entries), 4)
            for entry in entries:
                pattern, layout = entry["pattern"], entry["layout"]
                self.assertEqual((pattern["type"], layout["type"]), ("StringLiteral", "LayerRef"))
                self.assertTrue(pattern["value"] == src[slice(*offsets(pattern))].strip('"'))
                self.assertTrue(layout["name"] == src[slice(*offsets(layout))].upper())

    def test_standalone_validation(self):
        # These supply their own inputs. In particular no option keyword, path,
        # symmetry mode or property key needs a synthetic layer declaration.
        for kind, indices in (("ANALYZE", (1, 2)), ("CAPTURE", (1, 2, 3)), ("CLASSIFY", (3,)),
                              ("EXPORT", (2,)), ("FILTER", (1,)), ("SMOOTH", (1,))):
            for index in indices:
                with self.subTest(kind=kind, block=index):
                    self.check(self.pages["DFM PATTERN " + kind][index-1])

    def test_prose_examples(self):
        for kind, indices in (("CAPTURE", (2, 3)), ("CLASSIFY", (1, 2, 3))):
            for index in indices:
                with self.subTest(kind=kind, listing=index):
                    self.check_source(self.listings["DFM PATTERN " + kind][index-1], 1)
        source, = chapter_blocks(self.root, "DFM Pattern Analyze (Pattern Classification)")
        self.check_source(source, 2)

    def test_fragments_with_context(self):
        bare = self.pages["DFM PATTERN CLASSIFY"][1]
        self.assertTrue(bare.lstrip().upper().startswith("DFM PATTERN CLASSIFY"))
        with self.subTest(kind="CLASSIFY"):
            text = _mask_comments(bare)
            (kind, _, body, end), = _controls(text)
            refs = _references(text, kind, body, end)
            self.assertEqual(len(refs), 2)
            for strict in (False, True):
                severity = "error" if strict else "warning"
                expected = [("validation.no_svrf_constructs", "error", 0, len(bare))]
                expected.extend(("semantic.reference.undefined", severity, *span) for span in refs)
                self.check_diagnostics(bare, expected, strict)
            self.check_source("Result = " + bare, 1)
        prefix = self.listings["DFM PATTERN CAPTURE"][0]
        with self.subTest(kind="CAPTURE"):
            self.check_source("Result = DFM PATTERN CAPTURE LAYER_PATTERN_MASK MaskLayer "
                              "LAYER_TARGET Wire\n" + prefix, 1)
        limits = self.listings["DFM PATTERN CLUSTER"][0]
        rows = [s for s in limits.splitlines() if s.strip() and not s.lstrip().startswith("//")]
        self.assertEqual(len(rows), 2)
        for i, row in enumerate(rows, 1):
            with self.subTest(kind="CLUSTER", row=i):
                self.check_source("Result = DFM PATTERN CLUSTER Groups REF_CLASSIFY_PROPERTY Tag "
                                  "EDGE_TOLERANCE LINE_ENDS\n" + row, 1)

    def test_filter_assignments(self):
        # Also exercise the two FILTERs independently of the upstream PUZZLE grammar.
        source, = self.pages["DFM PATTERN FILTER"]
        rows = list(_controls(_mask_comments(source)))
        self.assertEqual([kind for kind, *_ in rows], ["FILTER", "FILTER"])
        for index, (_, start, _, end) in enumerate(rows, 1):
            with self.subTest(assignment=index):
                self.check_source(source[source.rfind("\n", 0, start)+1:end], 1)

    def test_puzzle_inputs(self):
        # FILTER uses the older MARKERS list; the PUZZLE decks use UNMERGED.
        # The third PUZZLE listing is only a tolerance fragment.
        op = "DFM PUZZLE ANALYZE"
        (_, (first, second, fragment)), = reference_pages(self.root, titles={op})
        self.assertNotIn(op, fragment.upper())
        self.check(_PUZZLE + fragment)
        tree, _ = self.trees(_PUZZLE + fragment)
        windows, = tree.statements[-1].expression.modifiers[-1].arguments[0].items
        rows = re.findall(r"<([^<>]+)>", fragment)
        self.assertEqual(len(rows), 3)
        for row, text in zip(windows.args, rows, strict=True):
            self.assertEqual(row.kind, "WINDOW_ROW")
            self.assertEqual([field.value for field in row.arguments], list(map(float, text.split())))
        window = re.compile(r"\bWINDOWS\s*\(\s*([\d.]+)\s*::\s*([\d.]+)\s*\)", re.I)
        for index, (src, count) in enumerate(((self.pages["DFM PATTERN FILTER"][0], 2),
                                             (first, 2), (second, 3))):
            with self.subTest(deck=index):
                rows = list(window.finditer(_mask_comments(src)))
                self.assertEqual(len(rows), count)
                _, roots = self.trees(src)
                for root in roots:
                    operations = [n for n in descendants(root) if n.get("op") == op]
                    self.assertEqual(len(operations), count)
                    for n, row in zip(operations, rows, strict=True):
                        layer, = n["operands"]
                        if index:
                            self.assertEqual((layer["type"], layer["kind"]), ("GeometryOption", "UNMERGED"))
                            layer, = layer["arguments"]
                        self.assertEqual(layer["type"], "LayerRef")
                        self.assertTrue(layer["name"] == src[slice(*offsets(layer))].upper())
                        clauses = n["modifiers"]
                        self.assertTrue(all(c["type"] == "DfmClause" for c in clauses))
                        marker, = [c for c in clauses if c["keywords"][0] in
                                   {"MARKERS", "BBOX_MARKER", "XOR_MARKER"}]
                        self.assertTrue(src[slice(*offsets(marker))].upper().startswith(marker["keywords"][0]))
                        tolerance, = [c for c in clauses if c["keywords"] == ["TOLERANCE"]]
                        group, = tolerance["arguments"]
                        self.assertEqual(group["type"], "BracketExpr")
                        call = group["items"][0]
                        self.assertEqual((call["type"], call["name"], offsets(call)), ("FuncCall", "WINDOWS", row.span()))
                        pair, = call["args"]
                        self.assertEqual((pair["type"], pair["op"], offsets(pair)),
                                         ("BinaryOp", "::", (row.start(1), row.end(2))))
                        for i, key in enumerate(("left", "right"), 1):
                            value = pair[key]
                            self.assertEqual((value["type"], value["value"], offsets(value)),
                                             ("NumberLiteral", float(row[i]), row.span(i)))


class PatternControlSyntax(_PatternChecks):
    def test_puzzle_window_forms(self):
        for body in ("WINDOWS(9::0.85)", "WINDOWS(8::.7 DEFAULT::.2) CENTER(1)",
                     "WINDOWS(5::.7) CORNERS(.8)", "WINDOWS(4::.5) CORNERS(1) CENTER(1)",
                     "WINDOWS(<1 .5 1>\n<.6 .8 .3> <0 .1 .2>)"):
            with self.subTest(body=body):
                source = _PUZZLE + "TOLERANCE [" + body + "]"
                self.trees(source)
                self.check(source)

    def test_puzzle_rejects_invalid_counts_and_shapes(self):
        for body, site in (("WINDOWS(10::.8)", "10"), ("WINDOWS(0::.8)", "0"),
                           ("WINDOWS(3.5::.8)", "3.5"), ("WINDOWS(9::.8) CENTER(1)", "9"),
                           ("WINDOWS(6::.8) CORNERS(1)", "6"),
                           ("WINDOWS(5::.8) CENTER(1) CORNERS(1)", "5"),
                           ("WINDOWS(<1 1 1><1 1 1><1 1>)", ">"),
                           ("WINDOWS(<1 1 1><1 1 1>)", ")"),
                           ("WINDOWS(<1 1 1><1 1 1><1 1 1>) CENTER(1)", "CENTER"),
                           ("WINDOWS(2::.9 DEFAULT::)", ")")):
            with self.subTest(body=body):
                self.check(_PUZZLE + "TOLERANCE [" + body + "]", "validation.parse_error", site)

    def test_alternative_forms(self):
        variants = {
            "ANALYZE": ("PATTERN_ALL Wire MaskLayer (MASK 0.1)",),
            "CAPTURE": ("LAYER_PATTERN_MASK MaskLayer LAYER_TARGET Wire",
                        "LAYER_HOTSPOT SeedLayer PATTERN_HALO 2::3 LAYER_TARGET Wire"),
            "CLASSIFY": ("LAYER_TARGET Wire LAYER_MASK MaskLayer", "BY_POLYGON LAYER_TARGET Wire"),
            "CLUSTER": ("Groups REF_CLASSIFY_PROPERTY Tag EDGE_TOLERANCE EXACT_CG 1",
                        "Groups REF_CLASSIFY_PROPERTY Tag WINDOW_SIZE 2"),
            "EXPORT": ('EMBEDDED Library "Destination" SPEC_NAME Named OVERWRITE',),
            "FILTER": ("Boxes PROPERTY Score MIN PRESERVE ALLOW_TIES",),
            "SMOOTH": ("Library MAX_JOG 0.5 MEASURE ALL",),
        }
        for kind, tails in variants.items():
            for i, tail in enumerate(tails, 1):
                with self.subTest(kind=kind, case=i):
                    self.check_source("Probe {\nDFM PATTERN " + kind + " " + tail + "\n}", 1)

    def test_incomplete_or_conflicting_clauses(self):
        # A missing field must fail syntactically, not just yield unknown layers.
        cases = {
            "ANALYZE": ("PATTERN_ALL Wire MaskLayer (MARKER)", "PATTERN_ALL Wire MaskLayer"),
            "CAPTURE": ("LAYER_TARGET Wire", "LAYER_HOTSPOT SeedLayer PATTERN_HALO 2"),
            "CLASSIFY": ("LAYER_TARGET Wire SEED SeedLayer", "BY_POLYGON LAYER_TARGET Wire SEED SeedLayer HALO 2"),
            "CLUSTER": ("Groups REF_CLASSIFY_PROPERTY Tag", "Groups WINDOW_SIZE 2"),
            "EXPORT": ("PMDB Library", 'PMDB Library "Destination" SPEC_NAME Named'),
            "FILTER": ("Boxes PROPERTY Score", "Boxes PROPERTY Score MAX MIN"),
            "SMOOTH": ("Library MAX_JOG", "Library MEASURE"),
        }
        for kind, tails in cases.items():
            for i, tail in enumerate(tails, 1):
                src = "Probe {\nDFM PATTERN " + kind + " " + tail + "\n}"
                with self.subTest(kind=kind, case=i, parser="Python"):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                if os.getenv("SVRF_NATIVE_EXE"):
                    with self.subTest(kind=kind, case=i, parser="C"):
                        self.native(src, "--strict", "--ast", rc=1)
