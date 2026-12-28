import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


class PatternAnalyzeTests(CrossParserChecks):
    def test_output_modes_and_capture_groups(self):
        modes = ["PATTERN_ALL", "MARKER_ALL", "MARKER_AXIS_X", "MARKER_AXIS_Y",
                 "MARKER_CENTER", "MASK_CENTER", "MARKER_REP", "BBOX_REP_UNMERGED"]
        modes.extend(f"{base}_{axis}" for base in ("PATTERN_ALL", "DIFF_ALL", "MARKER_ALL")
                     for axis in ("180", "90", "X", "Y"))
        rows = [f"Hit{i} = DFM PATTERN ANALYZE {mode.lower()} Wire Clip(MASK)" for i, mode in enumerate(modes)]
        root, _ = self.trees("\n".join(rows))
        for stmt, mode in zip(root.statements, modes, strict=True):
            output, target, capture = stmt.expression.operands
            self.assertEqual((output.kind, target.name, capture.name), (mode, "WIRE", "CLIP"))
            self.assertEqual(capture.source_text, "Clip")
            group, = stmt.expression.modifiers
            self.assertEqual(group.source_text, "(MASK)")
            self.assertEqual([x.source_text for x in group.arguments], ["(", "MASK", ")"])
            self.assertFalse(any(isinstance(n, ast.FuncCall) for n in stmt.expression.walk()))

    def test_classification_and_local_bindings(self):
        source = ("Reps = DFM PATTERN ANALYZE marker_rep Wire WireB Clip(MARKER pitch)\n"
                  "Clips = DFM PATTERN ANALYZE PATTERN_SVRF Wire WireB Reps(MASK 0.1)\n"
                  "GuideLayer(GUIDE) FILE LocalJob ( Wire WireB : ResultA )\n"
                  "VARIABLES [ dx = -2 dy = 3 ]")
        root, _ = self.trees(source)
        first, second = [s.expression for s in root.statements]
        self.assertEqual([n.name for n in first.operands[1:]], ["WIRE", "WIREB", "CLIP"])
        marker = first.modifiers[0].arguments[1]
        self.assertEqual((marker.kind, marker.arguments[0].name), ("MARKER", "PITCH"))
        self.assertEqual(second.operands[-2].name, "GUIDELAYER")
        self.assertEqual(second.operands[-1].source_text, "(GUIDE)")
        file, variables = second.modifiers
        self.assertEqual(file.keywords, ["FILE"])
        self.assertEqual([n.name for n in file.arguments if isinstance(n, ast.LayerRef)], ["WIRE", "WIREB"])
        self.assertEqual([n.value for n in file.arguments if isinstance(n, ast.StringLiteral)], ["LOCALJOB", "RESULTA"])
        bindings = variables.arguments[0].items
        self.assertEqual([item.source_text for item in bindings], ["dx = -2", "dy = 3"])
        self.assertEqual([item.value.value for item in bindings], [-2, 3])

    def test_export_literals_and_smoothing(self):
        source = ("LAYER Wire 1\nVARIABLE Pitch 2\nProbe {\n"
                  "DFM PATTERN EXPORT embedded Wire ProductA.ext SPEC_NAME MyJob_3 OVERWRITE\n"
                  "DFM PATTERN EXPORT PMDB Wire \"Product B\"\n"
                  "DFM PATTERN SMOOTH Wire MAX_JOG (Pitch+1) MEASURE ALL\n"
                  "DFM PATTERN SMOOTH Wire\n}")
        root, _ = self.trees(source)
        self.check(source)
        embedded, pmdb, smooth, bare = root.statements[-1].body
        self.assertEqual([op.operands[0].kind for op in (embedded, pmdb)], ["EMBEDDED", "PMDB"])
        literals = [n for n in embedded.walk() if isinstance(n, ast.StringLiteral)]
        self.assertEqual([(n.value, n.source_text) for n in literals],
                         [("ProductA.ext", "ProductA.ext"), ("MyJob_3", "MyJob_3")])
        self.assertEqual(embedded.modifiers[-1].kind, "OVERWRITE")
        jog, measure = smooth.modifiers
        self.assertEqual((jog.kind, jog.arguments[0].op, measure.arguments[0].kind), ("MAX_JOG", "+", "ALL"))
        self.assertEqual(bare.modifiers, [])

    def test_wrapped_fields_and_statement_boundaries(self):
        for tail in ("ANALYZE PATTERN_ALL Mask Clip ( MARKER Pitch )",
                     "EXPORT EMBEDDED LibA OutputA SPEC_NAME CaseA OVERWRITE",
                     "SMOOTH LibA MAX_JOG 2 MEASURE ALL"):
            body = "\r\n// wrap\r\n".join(("DFM PATTERN " + tail).split())
            with self.subTest(operation=tail.split()[0]):
                source = "Probe {\n" + body + "\nMAX_JOG = Wire\nWire OR MAX_JOG\n}"
                root, _ = self.trees(source)
                op, following, union = root.statements[0].body
                self.assertEqual((op.source_text, following.name, union.op), (body, "MAX_JOG", "OR"))
        for suffix in (" OR Wire", "\nWire OR Clip"):
            root, _ = self.trees("Probe { DFM PATTERN SMOOTH LibA" + suffix + " }")
            body = root.statements[0].body
            self.assertEqual(body[-1].op, "OR")
            self.assertEqual((body[0].left if len(body) == 1 else body[0]).operands[0].name, "LIBA")

    def test_strict_errors_preserve_following_assignment(self):
        invalid = {
            "ANALYZE": ("BAD_MODE Wire Clip(MASK)", "PATTERN_ALL Wire (MASK)", "PATTERN_ALL Wire Clip",
                        "PATTERN_ALL Wire Clip(MARKER)", "PATTERN_ALL Wire Clip(MASK 1 2)",
                        "PATTERN_ALL Wire Clip(MASK MARKER)", "PATTERN_ALL Wire Clip(MARKER 1",
                        "PATTERN_SVRF Wire Clip(MASK)", "PATTERN_SVRF Wire Clip(MASK) FILE LocalJob ( Wire:OutA )",
                        "PATTERN_SVRF Wire Clip(MASK) FILE LocalJob ( Wire : OutA ) VARIABLES [ dx = 2",
                        'PATTERN_SVRF Wire Clip(MASK) FILE LocalJob ( Wire : OutA ) VARIABLES [ dx = "x" dy = 2 ]'),
            "EXPORT": ("PMDB Wire", "PMDB Wire OVERWRITE", "PMDB Wire Dest\nSPEC_NAME Named",
                       "EMBEDDED Wire Dest SPEC_NAME\nOVERWRITE", 'EMBEDDED Wire Dest SPEC_NAME "bad name"',
                       "EMBEDDED Wire Dest OVERWRITE OVERWRITE"),
            "SMOOTH": ("MEASURE ALL", "Wire MAX_JOG", "Wire MEASURE", "Wire MAX_JOG\nMEASURE ALL",
                       "Wire MAX_JOG 1\nMAX_JOG 2", "Wire MEASURE ALL MEASURE ALL"),
        }
        for kind, tails in invalid.items():
            for i, tail in enumerate(tails):
                with self.subTest(kind=kind, case=i):
                    src = f"Broken = DFM PATTERN {kind} {tail}\nKeep = Wire"
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    root, errors = parse_with_diagnostics(src)
                    self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                    broken, following = root.statements
                    self.assertIsInstance(broken, ast.ErrorNode)
                    self.assertEqual(following.name, "KEEP")
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.native(src, "--strict", "--ast", rc=1)
                        nodes = json.loads(self.native(src, "--ast"))["statements"]
                        self.assertEqual([n["type"] for n in nodes], ["ErrorNode", "LayerAssignment"])
                        self.assertEqual(nodes[1]["name"], "KEEP")
