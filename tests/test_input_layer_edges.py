"""Statement boundaries and path-sensitive switches in layout input lists."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets


MERGE = "LAYOUT MERGE ON INPUT"
TOP = "LAYOUT TOP LAYER"
DUPLICATE = "semantic.layout_input_layers.duplicate"


class InputLayerEdges(CrossParserChecks):
    def split(self, row, tail):
        for gap in (" ", " // gap\r\n"):
            with self.subTest(row=row, tail=tail, gap=gap):
                tree, _ = self.trees(row + gap + tail)
                first, kept = tree.statements
                self.assertEqual((first.source_text, kept.source_text), (row, tail))
                self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_operations_after_settings(self):
        for row in (TOP + " Ink57", MERGE + " 31", MERGE + " YES"):
            for tail in ("43 NOT INSIDE 47", "(43) NOT INSIDE 47",
                         "43 AREA > 2", "43 WITH WIDTH > 2", '43 NET "Tap57"', "43 COPY",
                         "43 SIZE BY 2", "43 LENGTH < 2", "43 AND COPY 47"):
                self.split(row, tail)

    def test_qualified_inputs(self):
        for setting in (MERGE, TOP):
            self.split(setting + " Ink57 COPY\n::Tint57", "LAYER Kept57 43")
            self.split(setting + " Ink57", "yes::Tint57 AREA > 2")
            self.split(setting + " Ink57", "Band57\n::Tint57 AREA > 2")
            for name in ('yes // gap\n::"Ink 57"', "Layer\n:Band57::07"):
                self.split(setting + " " + name, "AND 43 47")
                self.split(setting + " Ink57", name + " = COPY 43")

    def test_prefix_operations(self):
        for row in (TOP + " Ink57", MERGE + " 31", MERGE + " +31", MERGE + " NO"):
            for tail in ("NOT INSIDE 43 47", "AND 43 > 1", "NOT AREA 43 > 1",
                         "AND Layer::Tint57 47", "AND 43 Layer::Tint57"):
                self.split(row, tail)

    def recovery(self, row, site, gap, tail):
        src = row + gap + tail
        pos = row.rindex(site)
        self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos+len(site))])
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src)))])

    def test_mixed_switch_recovery(self):
        for fields, site, tail in (("YES Layer\n::Tint57", "Layer", "LAYER Kept57 43"),
                                   ("NO 31", "31", "AND 43 47"),
                                   ("31 NO", "NO", "NOT INSIDE 43 47")):
            with self.subTest(fields=fields):
                self.recovery(MERGE + " " + fields, site, " ", tail)

    def test_switch_and_qualified_names(self):
        definitions = 'LAYER "NO" 31\nLAYER Yes::Tint57 37\n'
        name = "yes // gap\n::Tint57"
        lists = f'{MERGE} "NO" {name} {TOP} {name} {TOP} "NO" {MERGE} {name}'
        src = definitions + lists
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([len(s.arguments) for s in tree.statements[-4:]], [2, 1, 1, 1])
        switch = MERGE + " nO"
        self.check(src + "\n" + switch, DUPLICATE, switch)

    def test_switch_coverage(self):
        switch = MERGE + " YES"
        layers = MERGE + " 31 31"
        first = f"#IFDEF Pick57\n{switch} NOT INSIDE 43 47\n#else\n{layers}\n#endif\n"
        cases = []
        for tail, severity in ((switch, "error"), (layers, "warning")):
            cases.append((first + tail, [(DUPLICATE, severity, len(first), len(first + tail))]))
        cases.append((first + f"#IFNDEF Pick57\n{layers}\n#ENDIF", []))
        check_matrix(self, cases)

    def test_dangling_qualifiers(self):
        for setting in (MERGE, TOP):
            for name, gap in (("yes\n::", "\n"), ("Layer\n::Tint57:", " "), ("Ink57::Band57\n::", "\n")):
                for tail in ("Next57 = COPY 43", "Check57 { COPY 47 }"):
                    with self.subTest(setting=setting, name=name, tail=tail):
                        site = "::" if name.endswith("::") else ":"
                        self.recovery(setting + " " + name, site, gap, tail)
