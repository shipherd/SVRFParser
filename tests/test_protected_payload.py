"""Protected bodies must retain the grammar, content and coordinates of their owner."""

import itertools
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


class ProtectedPayloadTests(unittest.TestCase):
    def test_scoped_geometry_and_source_positions(self):
        cases = (
            ("COPY Signal", "UnaryOp", "COPY"), ("Wire OR Metal", "BinaryOp", "OR"),
            ("OR Wire Metal", "BinaryOp", "OR"), ("ANGLE Wire > 2", "ConstrainedExpr", "ANGLE"),
            ("EXTENT DRAWN", "DRCOp", "EXTENT DRAWN"), ("EXTENT", "DRCOp", "EXTENT"),
            ("TDDRC Wire SPACE < 1", "DRCOp", "TDDRC"),
            ("DFM MEASURE Wire WIDTH > 3 RDB MiXeD.Out", "DRCOp", "DFM MEASURE"),
            ("DFM GROW Wire TARGETAREA 1 MINWIDTH 1 SPACE 1 STEP 1 ITERATIONS 2", "DRCOp", "DFM GROW"),
        )
        for host, opener, (text, kind, op) in itertools.product(("R {", "DMACRO M Wire {"),
                                                                 ("#ENCRYPT", "#DECRYPT"), cases):
            with self.subTest(host=host, opener=opener, text=text):
                source = "\n".join((host, opener, text, "#ENDCRYPT", "COPY Tail", "}"))
                program = parse(source, strict=True)
                block, tail = program.statements[0].body
                item, = block.body
                self.assertEqual((block.directive, block.parse_status, block.content), (opener, "plaintext", text))
                self.assertEqual((type(item).__name__, getattr(item, "expr", item).op), (kind, op))
                self.assertEqual((item.line, item.col, item.source_text, item.start_offset), (3, 1, text, source.index(text)))
                self.assertEqual(tail.operand.name, "TAIL")
                self.assertEqual(program.to_dict(False), parse(SvrfPrinter().emit(program), strict=True).to_dict(False))

    def test_conditional_arms_and_same_line_operations(self):
        for nl in ("\n", "\r", "\r\n"):
            body = nl.join(("#IFNDEF Mode", "COPY Left COPY Right", "#ELSE", "TDDRC Alt WIDTH > 2", "#ENDIF"))
            src = nl.join(("R {", "#DECRYPT", body, "#ENDCRYPT", "}"))
            block, = parse(src, strict=True).statements[0].body
            arm, = block.body
            self.assertEqual((block.content, arm.negated, arm.name), (body, True, "MODE"))
            left, right = arm.then_body
            self.assertEqual([x.operand.name for x in (left, right)], ["LEFT", "RIGHT"])
            self.assertEqual((right.line, right.col, right.start_offset), (4, 11, src.index("COPY Right")))
            op, = arm.else_body
            self.assertEqual((op.op, op.operands[0].name, op.modifiers[0].kind), ("TDDRC", "ALT", "WIDTH"))

    def test_bare_include_is_a_statement_but_not_an_assignment_target(self):
        for host in ("R {", "DMACRO M X {"):
            src = host+'\n#ENCRYPT\nINCLUDE "Case.15a"\nINCLUDE = COPY X\nCOPY INCLUDE\n#ENDCRYPT\n}'
            block, = parse(src, strict=True).statements[0].body
            inc, assign, op = block.body
            self.assertEqual((inc.path, inc.preprocessor, inc.embedded, inc.line), ("Case.15a", False, False, 3))
            self.assertEqual((assign.name, assign.expression.op, op.operand.name), ("INCLUDE", "COPY", "INCLUDE"))

    def test_macro_control_flow_and_complete_deck_fallback(self):
        src = ("DMACRO Wrapped A {\n#ENCRYPT\nIF (Flag) { COPY A } ELSE IF (Other) { COPY B } ELSE { COPY C }\n"
               "#ENDCRYPT\n#DECRYPT\nLAYER Base 5\n#ENDCRYPT\n}")
        conditional, declaration = parse(src, strict=True).statements[0].body
        branch, = conditional.body
        self.assertIsInstance(branch, ast.IfExpr)
        self.assertEqual([branch.then_body[0].operand.name, branch.elseifs[0][1][0].operand.name,
                          branch.else_body[0].operand.name], ["A", "B", "C"])
        self.assertIsInstance(declaration.body[0], ast.LayerDef)
        self.assertEqual(declaration.body[0].name, "BASE")

    def test_misplaced_macro_if_keeps_its_branches_out_of_top_level(self):
        text = 'IF (1) {\n#INCLUDE unread\n} ELSE IF (2) { COPY A } ELSE { COPY B }'
        tree, ds = parse_with_diagnostics(text+"\nLAYER Tail 3")
        error, layer = tree.statements
        self.assertEqual((error.skipped_text, layer.name), (text, "TAIL"))
        self.assertEqual([(d.code, d.line, d.col) for d in ds], [("parser.misplaced_macro_if", 1, 1)])
        block, = parse("#ENCRYPT\n"+text+"\n#ENDCRYPT", strict=True).statements
        self.assertEqual((block.parse_status, block.body), ("opaque", []))

    def test_mixed_ambiguous_or_damaged_text_is_not_evidence(self):
        for host, opener, body in itertools.product(("R {", "DMACRO M X {"), ("#ENCRYPT", "#DECRYPT"), (
                "JustAName", "13", "A + B", "X > 4", "f(X)", "COPY", "DFM Unlisted X",
                "COPY X\nMaybeData", "COPY X\n|", "Noise\n#INCLUDE unread", "#unknown\n#INCLUDE unread",
                "#IFDEF FLAG\nNoise\n#ELSE\nCOPY X\n#ENDIF\n#INCLUDE unread")):
            src = "\n".join((host, opener, body, "#ENDCRYPT", "COPY Tail", "}"))
            with self.subTest(host=host, opener=opener, body=body):
                tree, ds = parse_with_diagnostics(src)
                block, following = tree.statements[0].body
                self.assertEqual((block.parse_status, block.body, block.content, ds), ("opaque", [], body, []))
                self.assertEqual(following.operand.name, "TAIL")
        top = parse("#ENCRYPT\nCOPY X\n#ENDCRYPT\n", strict=True).statements[0]
        self.assertEqual((top.parse_status, top.body), ("opaque", []))

    def test_convex_fields_are_not_standalone_layer_references(self):
        for prefix, opener in itertools.product(("CONVEX EDGE Metal", "Metal CONVEX EDGE"), ("#ENCRYPT", "#DECRYPT")):
            body = f"local = {prefix} WITH LENGTH <= Limit\nANGLE1 == 90\nANGLE2 > 89\nLENGTH2 >= 3 < 9"
            src = "R {\n"+opener+"\n"+body+"\n#ENDCRYPT\nCOPY local\n}"
            tree = parse(src, strict=True)
            protected, tail = tree.statements[0].body
            assignment, = protected.body
            op = assignment.expression
            self.assertEqual(([n.name for n in op.operands], op.constraints), (["METAL"], []))
            fields = [(o.kind, [(b.op, getattr(b.value, "value", getattr(b.value, "name", None)))
                                 for b in o.arguments]) for o in op.modifiers]
            self.assertEqual(fields, [("WITH LENGTH", [("<=", "LIMIT")]), ("ANGLE1", [("==", 90)]),
                                      ("ANGLE2", [(">", 89)]), ("LENGTH2", [(">=", 3), ("<", 9)])])
            self.assertEqual([o.start_offset for o in op.modifiers], [src.index(k) for k, _ in fields])
            self.assertEqual(tail.operand.name, "LOCAL")
            self.assertEqual(tree.to_dict(False), parse(SvrfPrinter().emit(tree), strict=True).to_dict(False))

    def test_validation_sees_only_real_source_operands_and_endpoint_options(self):
        src = "LAYER Known 1\nR {\n#ENCRYPT\nCONVEX EDGE Missing\nANGLE1 == 90\n#ENDCRYPT\n}"
        for strict in (False, True):
            ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
            self.assertEqual(sorted((d.code, src[d.start_offset:d.end_offset]) for d in ds),
                             [("semantic.convex.endpoints", "ANGLE1 == 90"), ("semantic.reference.undefined", "Missing")])
        for text, expected in (
                ("== 2 WITH LENGTH < 3", []), ("ANGLE2 <= 45 ANGLE1 > 20", []),
                ("== 1 ANGLE1 < 90 ANGLE2 > 90", [("semantic.convex.form", "ANGLE1 < 90")]),
                ("ANGLE1 > 0 ANGLE2 < 180 ANGLE2 == 90", [("semantic.convex.duplicate", "ANGLE2 == 90")]),
                ("LENGTH1 >= 2", [("semantic.convex.endpoints", "LENGTH1 >= 2")])):
            src = "LAYER Wire 1\nR { COPY (CONVEX EDGE Wire "+text+") }"
            for strict in (False, True):
                ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], expected)
