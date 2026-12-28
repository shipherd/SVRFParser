"""Check netlist path ownership at statement and recovery boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


SELECT = "PEX NETLIST SELECT FILE"
POSITION = "PEX NETLIST POSITION FILE"
POSTPROCESS = "PEX NETLIST POSTPROCESS"


class PexNetlistFilesAccuracy(CrossParserChecks):
    def test_path_types_before_prefix_operations(self):
        for head in (SELECT, POSITION):
            for path, operation in (("$ROOT", "AND 1 2"), ("${ROOT}/COPY", "COPY 1"),
                                    ("NO/Layer", "HOLES 2"), ("008", "AREA 1 > 2"),
                                    ('"YES"', "COPY 2")):
                with self.subTest(head=head, path=path):
                    row = head + " " + path
                    src = row + " " + operation
                    tree, _ = self.trees(src)
                    self.check(src)
                    file, following = tree.statements
                    self.assertEqual((file.source_text, following.source_text), (row, operation))
                    arg, = file.arguments
                    if path.startswith('"'):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual(arg.value, path[1:-1])
                    else:
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, path)

    def test_complete_field_leaves_the_next_layer_input_intact(self):
        for row in (SELECT + ' "map"', POSITION + " YES", POSTPROCESS + " [filter]"):
            for following in (("$SRC AND 2",), ("$TRACK AREA > 1",), ("$SIGNAL COPY",),
                              ("1 COPY AND 2",), ("1 HOLES OR 2",), ("1 DONUT", "COPY 2"),
                              ("1 NOT DONUT", "LAYER Keep 3")):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = row + gap + " ".join(following)
                        tree, _ = self.trees(src)
                        self.check(src)
                        self.assertEqual([s.source_text for s in tree.statements], [row, *following])

    def test_recover_a_compact_path_as_one_field(self):
        for bad, token in ((SELECT + " out.sel ${TMP}/COPY", "$"),
                           (SELECT + " out.sel /LAYER", "/"),
                           (POSITION + " NO, top/COPY", ","),
                           (POSTPROCESS + " [filter] opt/COPY", "opt"),
                           (POSTPROCESS + " [unfinished\n ${TMP}/Layer", "[")):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + "LAYER Keep 3"
                    self.check(src, "validation.parse_error", token)
                    i = bad.rindex(token)
                    self.check_diagnostics(src, [
                        ("semantic.error_node", "error", 0, len(bad)),
                        ("parser.parse_error", "warning", i, i + len(token)),
                    ], strict=False)
                    tree, _ = parse_with_diagnostics(src)
                    roots = [tree.to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(src, "--ast", "--spans")))
                    for root in roots:
                        error, kept = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((kept["type"], offsets(kept)), ("LayerDef", (len(bad + gap), len(src))))
