"""Shorting options, scoped settings and adjacent statement recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS SHORT EQUIVALENT NODES"
PREFIX = "semantic.lvs_short_equivalent."
MATRIX_CONTROLS = ("LVS REDUCE PARALLEL MOS NO", "LVS REDUCE SPLIT GATES NO",
                   "LVS RECOGNIZE GATES NONE", "LVS INJECT LOGIC NO")


class LvsShortEquivalentTests(CrossParserChecks):
    def test_wrapped_options_and_list_spelling(self):
        for name in ("GroupA::Mix", "Sub.block-2", '"Scope Name/A"'):
            with self.subTest(name=name):
                row = ("lVs\nShort equivalent NODES sPlIt by // next\r\n subType "
                       "wiThin\nTolerance cEll List\n" + name)
                src = row + "\nLVS CELL LIST LAYOUT SOURCE " + name.lower() + " Leaf"
                tree, _ = self.trees(src)
                self.check(src)
                node, _ = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (HEAD.split(), row))
                mode, subtype, within, cells = node.arguments
                for arg, key, text in ((mode, "SPLIT", "sPlIt"), (subtype, "BY SUBTYPE", "by // next\r\n subType"),
                                       (within, "WITHIN TOLERANCE", "wiThin\nTolerance"),
                                       (cells, "CELL LIST", "cEll List\n" + name)):
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.source_text), (key, text))
                    self.assertEqual((arg.start_offset, arg.end_offset), (row.index(text), row.index(text)+len(text)))
                self.assertEqual([x.arguments for x in (mode, subtype, within)], [[], [], []])
                value, = cells.arguments
                self.assertEqual((value.start_offset, value.end_offset), (row.index(name), len(row)))
                expected = ast.StringLiteral(name[1:-1]) if name.startswith('"') else ast.TraceName(name)
                self.assertTrue(value.structurally_equal(expected))

    def test_modes(self):
        for mode in ("nO", "mAtrix", "paraLLel", "Split"):
            for suffix in ("", " WITHIN TOLERANCE"):
                with self.subTest(mode=mode, suffix=suffix):
                    src = HEAD + " " + mode + suffix
                    if mode.upper() == "MATRIX":
                        src += "\n" + "\n".join(MATRIX_CONTROLS)
                    tree, _ = self.trees(src)
                    self.check(src)
                    args = tree.statements[0].arguments
                    self.assertEqual([a.kind for a in args], [mode.upper()] + ([suffix.strip()] if suffix else []))
                    self.assertEqual(args[0].source_text, mode)

    def test_invalid_modes_and_options(self):
        for body, site in (
            ("", ""), (" YES", "YES"), (' "NO"', '"NO"'), (" 1", "1"), (" SPLITX", "SPLITX"),
            (" NO::x", "NO"), (" PARALLEL.out", "PARALLEL.out"), (" SPLIT NO", "NO"),
            (" BY SUBTYPE", "BY"), (" PARALLEL BY SUBTYPE", "BY"), (" MATRIX CELL LIST S", "CELL"),
            (" SPLIT BY", ""), (" SPLIT BY OTHER", "OTHER"), (" SPLIT BY SUBTYPE BY SUBTYPE", "BY"),
            (" SPLIT WITHIN TOLERANCE BY SUBTYPE", "BY"), (" NO WITHIN", ""),
            (" PARALLEL WITHIN TOLERANCE\nWITHIN TOLERANCE", "WITHIN"),
            (" NO WITHIN TOLERANCE::x", "TOLERANCE"), (" NO CELL", ""),
            (" NO CELL LIST", ""), (" NO CELL LIST S extra", "extra"),
            (" SPLIT CELL LIST S WITHIN TOLERANCE", "WITHIN"), (" NO CELL LIST S CELL LIST T", "CELL"),
        ):
            with self.subTest(body=body):
                self.check(HEAD + body, "validation.parse_error", site)
        self.check(HEAD + ' NO CELL LIST ""', "semantic.directive.invalid_value", '""')

    def test_scope_and_branch_conflicts(self):
        first, second = HEAD + " NO", HEAD + " SPLIT"
        arms = f"#IFDEF A\n{first}\n#ELSE\n{second}\n#ENDIF"
        self.check(arms)
        self.check(arms + "\n" + second, PREFIX + "duplicate", second)
        self.check(first + " " + first, PREFIX + "duplicate", first)
        partial = f"#IFDEF A\n{first}\n#ENDIF\n{second}"
        self.check(partial, PREFIX + "duplicate", second, strict=False, severity="warning")
        src = ("LVS CELL LIST SetA LeafA\nLVS CELL LIST SetB LeafB\n" + first + "\n" +
               second + " CELL LIST setA\n" + first + " CELL LIST setB")
        self.trees(src)
        self.check(src)
        for mode in ("NO", "SPLIT BY SUBTYPE", "SPLIT WITHIN TOLERANCE"):
            with self.subTest(mode=mode):
                self.check(src + "\n" + HEAD + " " + mode + ' CELL LIST "SETa"', PREFIX + "duplicate", '"SETa"')
        scoped = first + " CELL LIST Missing"
        self.check("LAYOUT CELL LIST Missing Leaf\n" + scoped, PREFIX + "cell_list", "Missing")
        self.check("#IFDEF D\nLVS CELL LIST Missing Leaf\n#ENDIF\n" + scoped,
                   PREFIX + "cell_list", "Missing", strict=False, severity="warning")

    def test_matrix_requires_compatible_controls(self):
        row = HEAD + " MATRIX"
        setup = "\n".join(MATRIX_CONTROLS)
        self.check(row, PREFIX + "matrix", "MATRIX")
        for missing in MATRIX_CONTROLS:
            with self.subTest(missing=missing):
                self.check(setup.replace(missing, "") + "\n" + row, PREFIX + "matrix", "MATRIX")
        for extra in ("LVS REDUCE SERIES MOS YES", "LVS REDUCE SEMI SERIES MOS YES",
                      "LVS REDUCE mN PARALLEL", "LVS REDUCE MP SERIES S D YES"):
            with self.subTest(extra=extra):
                self.check(setup + "\n" + row + "\n" + extra, PREFIX + "matrix", "MATRIX")
        self.check(setup + "\n" + row + "\nLVS REDUCE R PARALLEL\nLVS REDUCE M PARALLEL NO")
        self.check("#IFDEF A\n" + setup + "\n#ENDIF\n" + row, PREFIX + "matrix", "MATRIX",
                   strict=False, severity="warning")

    def test_neighbors(self):
        row = HEAD + " SPLIT"
        for tail in ("BY = COPY Wire", "CELL::Test = COPY Wire", "WITHIN { COPY Wire }",
                     "Wire AND Wire", "(Wire) AND Wire", "COPY Wire", "LVS INJECT LOGIC NO"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    src = "LAYER Wire 3\n" + row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    _, short, kept = tree.statements
                    self.assertEqual((short.source_text, kept.source_text), (row, tail))

    def test_prefix_and_infix_neighbors(self):
        for body in ("NO", "SPLIT BY SUBTYPE", "PARALLEL WITHIN TOLERANCE"):
            for tail in ("AND A B", "CELL AND B", "WITHIN AND B", "BY AND B"):
                with self.subTest(body=body, tail=tail):
                    row = HEAD + " " + body
                    tree, _ = self.trees(row + " " + tail)
                    short, operation = tree.statements
                    self.assertEqual((short.source_text, operation.source_text), (row, tail))

    def test_recovery(self):
        for body, tail, site in (
            ("", "SPLIT = COPY Wire", "SPLIT"), (" SPLIT BY", "SUBTYPE::next = COPY Wire", "SUBTYPE"),
            (" PARALLEL WITHIN", "TOLERANCE { COPY Wire }", "TOLERANCE"),
            (" NO CELL LIST", "LAYER Next 4", "LAYER"), (" NO CELL LIST", "Wire AND Wire", "Wire"),
            (" NO CELL LIST", "LVS CELL LIST Scope Name", "LVS"),
            (" NO\n[Fake = 2]", "LAYER Next 4", "["), (" NO CELL LIST Group::", "Next = COPY Wire", "Group"),
            (" SPLIT BY SUBTYPE\nBY SUBTYPE", "LAYER Next 4", "BY"),
        ):
            row = HEAD + body
            for gap in (" ", "\n"):
                with self.subTest(body=body, tail=tail, gap=gap):
                    src = row + gap + tail
                    pos = row.rindex(site) if site in body else len(row+gap)
                    self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+len(site))])
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics],
                                     [("parser.parse_error", pos, pos+len(site))])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row+gap), len(src)))])
