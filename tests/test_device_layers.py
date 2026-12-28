"""Device-layer selectors, annotation sources and extraction restrictions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


LAYERS = ("LAYER A 1\nLAYER B 2\nP = DFM PROPERTY A [ N = AREA(A) ]\n"
          "Q = DFM PROPERTY B [ K = AREA(B) ]\n")
DEVICE = LAYERS + "D = DEVICE LAYER MP ANNOTATE P\n"


class DeviceLayers(CrossParserChecks):
    def test_quoted_layer_is_a_device_name(self):
        for element in ('"LAYER"', '"LAYER"(MN)', 'MN("LAYER")'):
            with self.subTest(element=element):
                root, _ = self.trees(f"DEVICE {element} G P\nDEVICE LAYER M")
                declaration, operation = root.statements
                self.assertIsInstance(declaration, ast.Device)
                self.assertEqual(operation.op, "DEVICE LAYER")

    def test_multiline_program_and_ordered_options(self):
        src = (LAYERS + 'Seeds = DEVICE LAYER\nTEMPLATE\nGate\nANNOTATE\nP "Q"\n'
               '[DEBUG 1-3 SELECT A, B PROPERTY X, Y\n'
               'X = DFM_NUM_VAL(P,N)\nY = DFM_NUM_VAL(Q,K) + X ]\n'
               'EXCLUDE UNUSED\nPROPERTY\nLVS ANNOTATE DEVICES Seeds')
        root, _ = self.trees(src)
        assigned, directive = root.statements[-2:]
        op = assigned.expression
        self.assertEqual(op.op, "DEVICE LAYER")
        self.assertEqual(op.modifiers[:3], ["TEMPLATE", "Gate", "ANNOTATE"])
        self.assertEqual(op.modifiers[-2:], ["EXCLUDE UNUSED", "PROPERTY"])
        first, second, program = op.modifiers[3:6]
        self.assertIsInstance(first, ast.LayerRef)
        self.assertIsInstance(second, ast.StringLiteral)
        self.assertEqual((first.name, second.value), ("P", "Q"))
        self.assertEqual(program.properties, ["X", "Y"])
        self.assertEqual([type(n) for n in program.controls], [ast.DeviceDebug, ast.DeviceSelect])
        self.assertEqual([n.name for n in program.body], ["X", "Y"])
        self.assertEqual(directive.keywords, ["LVS", "ANNOTATE", "DEVICES"])
        self.assertEqual(directive.arguments[0].source_text, "Seeds")
        self.check(src)

    def test_preserve_selector_and_outer_operation(self):
        for selector in ("Mn(Case)", 'MN("Model A")', '"Custom Device"("Sub Type")', "TEMPLATE Mn(Case)"):
            with self.subTest(selector=selector):
                src = LAYERS + "D = DEVICE LAYER " + selector + " ANNOTATE P AND A"
                tree, _ = self.trees(src)
                expr = tree.statements[-1].expression
                self.assertIsInstance(expr, ast.BinaryOp)
                self.assertEqual(expr.op, "AND")
                self.assertEqual(expr.left.modifiers[-3], selector.removeprefix("TEMPLATE "))
                self.assertEqual(expr.left.modifiers[-1].name, "P")
                self.check(src)

    def test_blank_and_program_only_forms(self):
        for spec in ("ANNOTATE", "ANNOTATE []", "ANNOTATE P []", "ANNOTATE [ PROPERTY X X = 1 ]",
                     "ANNOTATE P [ PROPERTY X X = G ] EXCLUDE UNUSED", "PROPERTY"):
            with self.subTest(spec=spec):
                src = LAYERS + "D = DEVICE LAYER MP " + spec + "\nLAYER Next 4"
                root, _ = self.trees(src)
                self.assertEqual(root.statements[-1].name, "NEXT")
                self.assertEqual(root.statements[-2].expression.source_text, "DEVICE LAYER MP " + spec)
                self.check(src)

    def test_required_annotation_source_and_program(self):
        for row, code, site in (
            ("LVS ANNOTATE DEVICES A", "annotation_source", "A"),
            ("LVS ANNOTATE DEVICES P", "annotation_source", "P"),
            ("X=DEVICE LAYER MP PROPERTY\nLVS ANNOTATE DEVICES X", "annotation_source", "X"),
            ("X=DEVICE LAYER MP ANNOTATE A", "property_source", "A"),
            ("X=DEVICE LAYER MP ANNOTATE P Q", "annotation_program", "Q"),
            ("X=DEVICE LAYER MP ANNOTATE P Q []", "annotation_program", "Q"),
            ('LVS ANNOTATE DEVICES D\nLVS ANNOTATE DEVICES "d"', "duplicate_annotation", '"d"'),
            ("LVS LARGE DEVICE LAYER A P", "original_layer", "P"),
        ):
            with self.subTest(row=row):
                self.check(DEVICE + row, "semantic.device_layer." + code, site)
        self.check(DEVICE + "LVS ANNOTATE DEVICES Missing", "semantic.reference.undefined", "Missing")
        self.check("LVS ANNOTATE DEVICES D\n" + DEVICE)
        self.check(DEVICE + "LVS LARGE DEVICE LAYER A\nB")

    def test_branches_and_local_names(self):
        emit = "LVS ANNOTATE DEVICES D"
        self.check(DEVICE + "#IFDEF Mode\n" + emit + "\n#ELSE\n" + emit + "\n#ENDIF")
        self.check(DEVICE + "#IFDEF Mode\n" + emit + "\n#ENDIF\n" + emit,
                   "semantic.device_layer.duplicate_annotation", "D", strict=False, severity="warning")
        branches = LAYERS + "#IFDEF Mode\nD=DEVICE LAYER M ANNOTATE P\n#ELSE\nD=DEVICE LAYER M\n#ENDIF\n"
        self.check(branches + emit, "semantic.device_layer.annotation_source", "D", strict=False, severity="warning")
        self.check(branches + "#IFDEF Mode\n" + emit + "\n#ENDIF")
        self.check(DEVICE + "DMACRO Add D {\n" + emit + "\n}\n" + emit)

    def test_program_has_its_own_declarations(self):
        prefix = LAYERS + "X = DEVICE LAYER M ANNOTATE "
        duplicate = "[ PROPERTY V, v V=1 ]"
        self.check(prefix + duplicate, "semantic.device.duplicate_property", duplicate)
        self.check(prefix + "[ SELECT Unknown PROPERTY K K=0 ]",
                   "semantic.device.unknown_selection_layer", "Unknown")
        self.check(prefix + "[ PROPERTY X, Y X=Y\nY=1 ]")

    def test_extraction_follows_derived_inputs_not_annotation_auxiliaries(self):
        prefix = DEVICE + "J=COPY D\nK=A AND J\n"
        for tail, site in (("CONNECT K B", "K"), ("DEVICE R K A B", "K"),
                           ("DEVICE M A A(G) K(S) B(D)", "K"), ("DEVICE R A A B <K>", "<K>"),
                           ("CONNECT A\nSCONNECT A B BY J LINK linkA", "J"),
                           ("DRC INCREMENTAL CONNECT YES\nCONNECT D", "D")):
            with self.subTest(tail=tail):
                self.check(prefix + tail, "semantic.device_layer.extraction_input", site)
        for expr in ("J AND X", "COPY X"):
            src = prefix + f"T={expr}\nX=COPY T\nCONNECT T"
            cycle = "semantic.assignment.cycle"
            sites = [src.index("X\nX="), src.index("T\nCONNECT")]
            want = [(cycle, "error", start, start + 1) for start in sites]
            if expr == "J AND X":
                want.append(("semantic.device_layer.extraction_input", "error", len(src)-1, len(src)))
            self.check_diagnostics(src, want)
        self.check(prefix + "DEVICE R A A B [PROPERTY Z Z=1] <D>")
        guarded = prefix + "#IFDEF Mode\nT=COPY K\n#ELSE\nT=COPY A\n"
        self.check(guarded + "#ENDIF\nCONNECT T", "semantic.device_layer.extraction_input", "T",
                   strict=False, severity="warning")
        self.check(guarded + "CONNECT T\n#ENDIF")

    def test_push_forms_and_separation(self):
        push = "LVS PUSH DEVICES "
        for setting in ("YES", "NO", "YES LDE", "LDE", "SEPARATE PROPERTIES YES",
                        "SEPARATE PROPERTIES YES AGF", "SEPARATE PROPERTIES NO"):
            with self.subTest(setting=setting):
                tree, _ = self.trees(push + setting)
                self.assertEqual(tree.statements[0].arguments[0].kind, setting)
                self.check(push + setting)
        on = push + "SEPARATE PROPERTIES YES"
        off = push + "NO"
        for src in (on + "\n" + off, off + "\n" + on):
            self.check(src, "semantic.device_layer.push_disabled", "SEPARATE PROPERTIES YES")
        self.check(off + "\n" + push + "LDE", "semantic.device_layer.duplicate_push", "LDE")
        self.check(on + "\n" + push + "SEPARATE PROPERTIES NO",
                   "semantic.device_layer.duplicate_push", "SEPARATE PROPERTIES NO")
        self.check("#IFDEF Mode\n" + off + "\n#ELSE\n" + on + "\n#ENDIF")
        self.check("#IFDEF Mode\n" + off + "\n#ENDIF\n" + on,
                   "semantic.device_layer.push_disabled", "SEPARATE PROPERTIES YES", strict=False, severity="warning")

    def test_errors_retain_following_declaration(self):
        for src, site in (
            ("D=DEVICE LAYER TEMPLATE", "LAYER"), ("D=DEVICE LAYER M()", ")"),
            ("D=DEVICE LAYER M EXCLUDE", "LAYER"), ("D=DEVICE LAYER M EXTRA", "EXTRA"),
            ("D=DEVICE LAYER M PROPERTY EXCLUDE UNUSED", "EXCLUDE"),
            ("D=DEVICE LAYER M ANNOTATE P ANNOTATE Q", "ANNOTATE"),
            ("D=DEVICE LAYER M ANNOTATE [ BAD X\nX=1 ]", "BAD"),
            ("D=DEVICE LAYER M ANNOTATE [ PROPERTY X X=1", "["),
            ("D=DEVICE LAYER M [ PROPERTY X X=1 ]", "["),
            ("LVS ANNOTATE DEVICES A B", "B"), ("LVS LARGE DEVICE LAYER 1", "1"),
            ("LVS PUSH DEVICES NO LDE", "LDE"), ("LVS PUSH DEVICES SEPARATE PROPERTIES YES OTHER", "OTHER"),
            ("LVS PUSH DEVICES SEPARATE PROPERTIES NO AGF", "AGF"),
        ):
            with self.subTest(src=src):
                src += "\nLAYER Next 8"
                self.check(src, "validation.parse_error", site)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                bad, layer = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual(layer.name, "NEXT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
