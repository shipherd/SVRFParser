"""DFM ASSERT field ownership, static restrictions and statement recovery."""

import json
import os

from svrf_parser import ast, dfm_assert, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DFM ASSERT "
SYNTAX = "validation.parse_error"
CODE = "semantic.dfm_assert."
INPUTS = "LAYER Rail 11\nLAYER Stud 12\n"


class DfmAssertTests(CrossParserChecks):
    def test_layer_fields(self):
        for gap in (" ", " // wrap\r\n  "):
            names = ['Deck::"Lower Line"', '"Top Line"', "Layer::Post", "Edge:17"]
            bracket = gap.join(["[", "Original", "PoLyGon", "]"])
            fields = gap.join(["layERS", bracket, *names])
            body = gap.join(["dfm", "aSsErT", fields])
            src = "  " + body + " // tail"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, ["DFM", "ASSERT"])
            self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2+len(body), body))
            clause, = node.arguments
            self.assertIsInstance(clause, ast.GeometryOption)
            self.assertEqual((clause.kind, clause.source_text), ("LAYERS", fields))
            group, *layers = clause.arguments
            self.assertIsInstance(group, ast.BracketExpr)
            self.assertEqual(group.source_text, bracket)
            for flag, raw in zip(group.items, ("Original", "PoLyGon"), strict=True):
                self.assertIsInstance(flag, ast.GeometryOption)
                self.assertEqual((flag.kind, flag.arguments, flag.source_text), (raw.upper(), [], raw))
            self.assertEqual(list(dfm_assert.fields(node)), [("layer", n) for n in layers])
            self.assertEqual([n.source_text for n in layers], names)
            self.assertIsInstance(layers[1], ast.StringLiteral)
            self.assertEqual(layers[1].value, "Top Line")
            self.assertEqual([n.name for n in layers if isinstance(n, ast.LayerRef)],
                             ["DECK::Lower Line", "LAYER::POST", "EDGE:17"])
            self.assertEqual(layers[-1].end_offset, node.end_offset)

    def test_number_fields(self):
        prefix = "VARIABLE adj 2\nVARIABLE Tune::factor 4\n"
        fields = ["Tune::factor\n * 2", "(adj + 6)", "ABS(-3)", "1.1e1"]
        body = "number [Positive\nInteger GRID] " + "\n".join(fields)
        src = prefix + HEAD + body
        self.check(src)
        tree, _ = self.trees(src)
        node = tree.statements[-1]
        clause, = node.arguments
        self.assertEqual((clause.kind, clause.source_text), ("NUMBER", body))
        group, *values = clause.arguments
        self.assertEqual([f.source_text for f in group.items], ["Positive", "Integer", "GRID"])
        self.assertEqual([type(x) for x in values], [ast.BinaryOp, ast.BinaryOp, ast.FuncCall, ast.NumberLiteral])
        self.assertEqual([x.source_text for x in values], fields)
        self.assertEqual((values[0].left.name, values[0].left.source_text), ("TUNE::FACTOR", "Tune::factor"))
        self.assertEqual(list(dfm_assert.fields(node)), [("scalar", x) for x in values])
        self.assertEqual((values[-1].value, values[-1].end_offset), (11, len(src)))
        self.trees(HEAD + 'NUMBER Gain::"Coarse Trim" + 2 (3 - 0.5) (Gain::"Fine Trim")')

    def test_scope_fields_and_context(self):
        for role, prefix, suffix in (("Global", "", ""), ("LOCAL", "R { ", "\nCOPY Rail }")):
            src = INPUTS + prefix + HEAD + "Scope\n" + role + suffix
            self.check(src)
            tree, _ = self.trees(src)
            node = tree.statements[-1].body[0] if prefix else tree.statements[-1]
            clause, = node.arguments
            self.assertEqual((clause.kind, clause.source_text), ("SCOPE", "Scope\n" + role))
            field, = clause.arguments
            self.assertEqual((field.kind, field.arguments, field.source_text), (role.upper(), [], role))
            self.assertEqual(field.end_offset, node.end_offset)
        self.check(HEAD + "SCOPE Local", CODE + "scope", "Local")
        self.check(INPUTS + "R { DFM ASSERT SCOPE GLOBAL\n COPY Rail }", CODE + "scope", "GLOBAL")

    def test_named_layers_and_kinds(self):
        self.check(INPUTS + HEAD + "LAYERS [EDGE] Rail", CODE + "layer", "Rail")
        prefix = (INPUTS + "BoundaryA = INSIDE EDGE Rail Stud\nPatches = COPY Stud\n"
                  "Issues = EXTERNAL Rail < .21\n")
        for spec in ("Rail Stud", "[ORIGINAL POLYGON] Rail Stud", "[EDGE] BoundaryA",
                     "[GLOBAL POLYGON] Patches", "[ERROR] Issues", '[POLYGON] "Rail" Patches'):
            with self.subTest(spec=spec):
                src = prefix + HEAD + "LAYERS " + spec
                self.trees(src)
                self.check(src)
        for flag, name in (("POLYGON", "Issues"), ("EDGE", "Rail"), ("ERROR", "BoundaryA"),
                           ("ORIGINAL", "Patches"), ("POLYGON", "BoundaryA")):
            self.check(prefix + HEAD + "LAYERS [" + flag + "] " + name, CODE + "layer", name)
        self.check(prefix + HEAD + 'LAYERS Rail "Unknown Wire"', "semantic.reference.undefined", '"Unknown Wire"')
        self.check(prefix + HEAD + 'LAYERS ""', "semantic.directive.invalid_value", '""')

    def test_layer_scope(self):
        prefix = INPUTS + "OutsideA = COPY Stud\n"
        rule = "R { InnerA = COPY Rail\nDFM ASSERT LAYERS "
        self.check(prefix + rule + "[LOCAL] InnerA\nCOPY Rail }")
        self.check(prefix + rule + "[GLOBAL] OutsideA\nCOPY Rail }")
        for field, name in (("[GLOBAL] InnerA", "InnerA"), ("[LOCAL] OutsideA", "OutsideA"),
                            ("[GLOBAL] Stud", "Stud")):
            self.check(prefix + rule + field + "\nCOPY Rail }", CODE + "layer_scope", name)

    def test_nodal_with_aliases_and_guards(self):
        prefix = INPUTS + "LAYER AliasA 11\nLAYER LinkA 13\n"
        use = HEAD + "LAYERS [NODAL POLYGON] AliasA"
        self.check(prefix + use, CODE + "nodal", "AliasA")
        connection = "CONNECT Rail Stud BY LinkA"
        src = prefix + use + " Stud LinkA\n" + connection
        self.trees(src)
        self.check(src)
        self.check(prefix + "#IFDEF cfg\n" + connection + "\n" + use + "\n#ENDIF")
        self.check(prefix + "#IFDEF cfg\n" + connection + "\n#ELSE\n" + use + "\n#ENDIF",
                   CODE + "nodal", "AliasA")

    def test_scalar_references_and_restrictions(self):
        prefix = "VARIABLE extra 4\n" + HEAD + "NUMBER "
        for value in ("-3.5 .75 (1 + 2)", "[NONZERO] -1 2", "[NONNEGATIVE INTEGER] 0 (extra / 2)",
                      "[POSITIVE NONZERO GRID] 0.125 (extra - 1)"):
            self.trees(prefix + value)
            self.check(prefix + value)
        for flag, bad in (("POSITIVE", "0"), ("NONNEGATIVE", "-.25"), ("INTEGER", "extra / 3"),
                          ("NONZERO", "(extra - 4)"), ("GRID", ".00001"), ("POSITIVE INTEGER", "(1 / 3)")):
            with self.subTest(flag=flag):
                src = prefix + "[" + flag + "] " + bad
                self.trees(src)
                self.check(src, CODE + "number", bad)
        self.check(prefix + "[GRID] .25 .375\nPRECISION 8")
        self.check(prefix + "[GRID] .25 .3\nPRECISION 8", CODE + "number", ".3")
        self.check(prefix + "extra drift", "semantic.reference.scalar_undefined", "drift")
        self.check(prefix + "lateA\nVARIABLE LateA 7", "semantic.variable.before_definition", "lateA")
        self.check(prefix + "extra / 0", "semantic.numeric.domain", "extra / 0")
        self.check(prefix + "abs(1,2)", "semantic.numeric.arity", "abs(1,2)")
        self.check(prefix + "foreignFn(9)", "semantic.numeric.function", "foreignFn(9)")

    def test_macro_parameters_are_not_caller_values(self):
        src = ("DMACRO VerifyA trackA factorA {\nDFM ASSERT SCOPE LOCAL\n"
               "DFM ASSERT LAYERS [POLYGON] trackA\nDFM ASSERT NUMBER [POSITIVE] factorA\n}")
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual([s.arguments[0].kind for s in tree.statements[0].body], ["SCOPE", "LAYERS", "NUMBER"])

    def test_direct_macro_call_scope(self):
        call = "CMACRO VerifyScope Rail"
        inside = "InspectA { " + call + "\n COPY Rail }"
        for required, valid, invalid in (("LOCAL", inside, call), ("GLOBAL", call, inside)):
            prefix = (INPUTS + "DMACRO VerifyScope trackA { DFM ASSERT SCOPE " + required +
                      "\nDFM ASSERT LAYERS trackA }\n")
            self.trees(prefix + valid)
            self.check(prefix + valid)
            self.check(prefix + invalid, CODE + "scope", call)

    def test_direct_macro_layer_arguments(self):
        for flags, before, actual, code in (
            ("", "", "MissingQ", "semantic.reference.undefined"),
            ("[POLYGON]", "EdgeQ = LENGTH Rail > 1\n", "EdgeQ", CODE + "layer"),
            ("[ORIGINAL]", "CopyQ = COPY Rail\n", "CopyQ", CODE + "layer"),
            ("[GLOBAL]", "", "Rail", CODE + "layer_scope"),
            ("[NODAL]", "CONNECT Rail Stud\nUnionQ = Rail OR Stud\n", "UnionQ", CODE + "nodal"),
            ("[NODAL]", "CONNECT Rail Stud\n", "Stud", None),
            ("[NODAL]", "LAYER AliasQ 11\nCONNECT Rail Stud\n", "AliasQ", None),
            ("[POLYGON]", "", '"Rail"', None),
        ):
            with self.subTest(flags=flags, actual=actual):
                src = (INPUTS + "DMACRO CheckQ OtherQ PinQ { DFM ASSERT LAYERS " + flags + " PinQ }\n"
                       + before + "CMACRO CheckQ Rail " + actual)
                self.check(src, code, actual)

    def test_direct_macro_number_arguments(self):
        prefix = (INPUTS + "DMACRO VerifyQ WireQ AmountQ { DFM ASSERT LAYERS [POLYGON] WireQ\n"
                  "DFM ASSERT NUMBER [POSITIVE] AmountQ }\nVARIABLE BaseQ 4\n")
        for actual, code in (("BaseQ-7", CODE + "number"), ("BaseQ-4", CODE + "number"),
                             ("BaseQ-3", None), ("BaseQ+2", None), ("-7", CODE + "number"),
                             ("(2 - 5)", CODE + "number"), ("(BaseQ - 7)", CODE + "number"), ("BaseQ", None)):
            with self.subTest(actual=actual):
                src = prefix + "CMACRO VerifyQ Rail " + actual
                tree, _ = self.trees(src)
                wire, amount = tree.statements[-1].arguments
                self.assertEqual((wire.source_text, amount.source_text), ("Rail", actual))
                self.assertEqual((amount.start_offset, amount.end_offset), (len(src)-len(actual), len(src)))
                self.check(src, code, actual)
        self.check(prefix + "CMACRO VerifyQ Rail (2 / 0)", "semantic.numeric.domain", "2 / 0")
        self.check(prefix + "CMACRO VerifyQ Rail BaseQ -7", "semantic.macro.argument_count",
                   "CMACRO VerifyQ Rail BaseQ -7")
        ordinary = prefix + "DMACRO OtherQ AmountQ { COPY Rail }\nCMACRO OtherQ BaseQ-7"
        self.check(ordinary, "semantic.macro.numeric_variable", "BaseQ")

    def test_macro_number_whitespace_and_precision(self):
        pair = ("DMACRO PairQ A B { DFM ASSERT NUMBER [NONZERO] A B }\n"
                "VARIABLE BaseQ 4\nCMACRO PairQ BaseQ")
        for gap in (" ", "\n", " /* gap */ "):
            src = pair + gap + "-4"
            tree, _ = self.trees(src)
            self.assertEqual([arg.source_text for arg in tree.statements[-1].arguments], ["BaseQ", "-4"])
            self.check(src)
        for flag, field, code in (("GRID", "BaseQ-.125", None), ("GRID", "BaseQ-.1", CODE + "number"),
                                  ("INTEGER", "1.00000000000000001", CODE + "number"),
                                  ("INTEGER", "RoundedQ", CODE + "number"),
                                  ("POSITIVE", "UnknownQ-7", None)):
            src = ("DMACRO ValueQ N { DFM ASSERT NUMBER [" + flag + "] N }\nVARIABLE BaseQ 4\n"
                   "VARIABLE RoundedQ 1.00000000000000001\nVARIABLE UnknownQ ENVIRONMENT\n"
                   "CMACRO ValueQ " + field + "\nPRECISION 8")
            self.trees(src)
            self.check(src, code, field)

    def test_direct_macro_does_not_guess_a_branch_or_expand_a_body(self):
        head = "DMACRO CheckQ PinQ { DFM ASSERT LAYERS [NODAL] PinQ"
        call = "CMACRO CheckQ Rail"
        src = INPUTS + "#IFDEF ModeQ\n" + head + " }\n#ELSE\nDMACRO CheckQ PinQ { COPY PinQ }\n#ENDIF\n"
        self.check(src + call)
        self.check(INPUTS + head + "\nCONNECT PinQ Stud\n}\n" + call)
        self.check(INPUTS + head + " }\n" + call + "\nCONNECT Rail Stud")

    def test_invalid_fields(self):
        for body, site in (
            ("", ""), ("LAYERX Rail", "LAYERX"), ("LAYERS", ""), ("LAYERS [] Rail", "]"),
            ("LAYERS [EDGE", ""), ("LAYERS [EDGE] 9", "9"), ("LAYERS (Rail)", "("),
            ("LAYERS [UNKNOWN] Rail", "UNKNOWN"), ("LAYERS [INTEGER] Rail", "INTEGER"),
            ("LAYERS [EDGE EDGE] Rail", "EDGE"), ("LAYERS [v = 2] Rail", "v"),
            ("LAYERS [LOCAL, EDGE] Rail", ","), ("LAYERS Rail [EDGE] Stud", "["),
            ("LAYERS Rail NUMBER 3", "NUMBER"), ("LAYERS Rail::", "::"),
            ("NUMBER", ""), ("NUMBER [INTEGER]", ""), ("NUMBER [] .5", "]"),
            ("NUMBER [EDGE] 2", "EDGE"), ("NUMBER [GRID] [INTEGER] 2", "["),
            ("NUMBER POSITIVE 2", "POSITIVE"), ('NUMBER "8"', '"8"'), ("NUMBER 1,2", ","),
            ("SCOPE", ""), ("SCOPE [LOCAL]", "["), ("SCOPE GLOBAL LOCAL", "LOCAL"),
            ("SCOPE Elsewhere", "Elsewhere"), ("SCOPE GLOBAL::scope", "GLOBAL"),
        ):
            with self.subTest(body=body):
                self.check(HEAD + body, SYNTAX, site)

    def test_following_statements(self):
        for body in ("LAYERS [EDGE] Fence", "NUMBER [GRID] rate * 3", "SCOPE GLOBAL"):
            for following in ("Rail AND Stud", "1 AND Rail", "NUMBER = COPY Rail", "Local::a = COPY Rail",
                              "DFM::Assert = COPY Rail", "ASSERT = COPY Rail",
                              "ASSERT { COPY Rail }", "LAYER Added 23", HEAD + "LAYERS Rail",
                              "GROUP Batch CheckA", "(COPY Rail) AND Stud"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(HEAD + body + gap + following)
                        self.assertEqual([n.source_text for n in tree.statements], [HEAD + body, following])

    def test_recovery(self):
        for body in ("LAYERS", "NUMBER [GRID]", "NUMBER 1 +", "NUMBER [x = 2] 3",
                     "LAYERS [POLYGON", "LAYERS [LOCAL] Rail [EDGE] Stud", "SCOPE", "SCOPE GLOBAL extra"):
            for following in ("Scope = COPY Rail", "Local::a = COPY Rail", "Next { COPY Rail }",
                              "LAYER Added 23", "Rail AND Stud", HEAD + "NUMBER 3"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        self.assert_recovery(HEAD + body, gap, following)
        self.assert_recovery(HEAD + "LAYERS Route::", "\n", "Keep = COPY Rail")

    def test_group_recovery(self):
        for body in ("NUMBER (1 + )", "NUMBER MAX(2,)", "NUMBER (3 4)",
                     "NUMBER (tmp = 4)", "NUMBER MAX(2, (tmp = 4))",
                     "NUMBER 3 * (tmp = 4)", "LAYERS Rail (tmp = 4)", "SCOPE GLOBAL (tmp = 4)"):
            for following in ("Keep = COPY Rail", "GROUP Batch CheckA", "(COPY Rail) AND Stud"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        self.assert_recovery(HEAD + body, gap, following)
        self.assert_recovery(HEAD + "NUMBER (2 +", "\n", "Keep = COPY Rail")

    def assert_recovery(self, bad, gap, following):
        src = bad + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            left, right = root["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)),
                             (type(kept).__name__, (len(bad + gap), len(src))))
