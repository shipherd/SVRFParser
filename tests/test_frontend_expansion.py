"""Symbolic expansion retains native call sites and never executes macro bodies."""

from decimal import Decimal
import os
import unittest

import svrf
from svrf.expansion import expand


def analyze(text):
    return svrf.validate(text, analyze=True).semantics


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Requires the shared SVRF runtime")
class FrontendExpansionTests(unittest.TestCase):
    def test_forwarding_is_positional_and_invocation_local(self):
        model = analyze("DMACRO LeafQ InputQ AmountQ { COPY InputQ }\n"
                        "DMACRO RelayQ X N { CMACRO LeafQ X N }\n"
                        "DMACRO OuterQ A B { CMACRO RelayQ B A }\n"
                        "CMACRO OuterQ -1.25 WireQ\nCMACRO OuterQ +2 OtherQ")
        result = model.expand()
        self.assertTrue(result.complete)
        self.assertEqual([f.name for f in result.frames], ["OUTERQ", "RELAYQ", "LEAFQ"] * 2)
        for i, layer, amount in ((0, "WIREQ", "-1.25"), (3, "OTHERQ", "+2")):
            root, relay, leaf = result.frames[i:i + 3]
            self.assertIsNone(root.parent)
            self.assertIs(leaf.parent, relay)
            self.assertEqual(leaf.depth, 3)
            self.assertEqual(leaf.origins, (root.call.origin, relay.call.origin, leaf.call.origin))
            self.assertEqual(leaf.bindings["INPUTQ"].value, layer)
            bound = leaf.bindings["AMOUNTQ"]
            self.assertEqual(bound.argument.source, "N")
            self.assertEqual(bound.actual.source, amount)
            self.assertEqual(bound.value, Decimal(amount))
            self.assertIsNone(bound.context)
        with self.assertRaises(TypeError):
            leaf.bindings["INPUTQ"] = bound
        with self.assertRaises(AttributeError):
            leaf.depth = 0

    def test_expression_retains_original_environment(self):
        result = expand(analyze("DMACRO SinkQ Q { COPY 1 }\n"
                                "DMACRO MiddleQ X { CMACRO SinkQ X }\n"
                                "DMACRO OuterQ N { CMACRO MiddleQ (N + 1) }\n"
                                "CMACRO OuterQ 5"))
        root, _, leaf = result.frames
        expression = leaf.bindings["Q"]
        self.assertEqual(expression.actual.source, "(N + 1)")
        self.assertEqual(expression.value.kind, "BinaryOp")
        self.assertIs(expression.context, root)
        self.assertEqual(expression.context.bindings["N"].value, Decimal(5))

    def test_device_inline_and_function_calls(self):
        result = analyze("#USING KEYWORD FMACRO\nDMACRO LeafQ InputQ { COPY InputQ }\n"
                         "LAYER RailQ 1\nDEVICE PartQ RailQ CMACRO LeafQ RailQ\n"
                         "FMACRO LeafQ(RailQ)\nResultQ = CMACRO LeafQ RailQ").expand()
        self.assertTrue(result.complete)
        self.assertEqual([f.call.kind for f in result.frames], ["Device", "MacroCall", "MacroCall"])
        self.assertEqual([f.bindings["INPUTQ"].value for f in result.frames], ["RAILQ"] * 3)

    def test_unreachable_calls_are_not_roots_and_cycles_do_not_poison_siblings(self):
        result = analyze("DMACRO NotCalledQ X { CMACRO MissingQ X }\n"
                         "DMACRO LeafQ A { COPY A }\nDMACRO LoopQ A { CMACRO LoopQ A }\n"
                         "CMACRO MissingQ 1\nCMACRO LeafQ 1 2\nCMACRO LoopQ 3\nCMACRO LeafQ 1").expand()
        self.assertFalse(result.complete)
        self.assertFalse(result.truncated)
        self.assertEqual([f.name for f in result.frames], ["LOOPQ", "LEAFQ"])
        self.assertEqual([d.reason for d in result.diagnostics], ["missing", "arity", "recursive"])
        cycle = result.diagnostics[-1]
        self.assertEqual(cycle.origins, (result.frames[0].call.origin, cycle.call.origin))

    def test_uncertain_or_unsupported_calls_do_not_guess(self):
        decl = "DMACRO CheckQ N { COPY N }\n"
        for prefix, reason in (
            ("#IFDEF FlagQ\n" + decl + "#ENDIF\n", "conditional"),
            (decl + decl, "multiple"),
            ("DMACRO CheckQ N N { COPY N }\n", "duplicate_parameter"),
            ("DMACRO CheckQ N { IF (N > 1) { CMACRO UnknownQ N } }\n", "conditional"),
            ("DMACRO CheckQ N { INCLUDE fragment }\n", "unsupported"),
        ):
            with self.subTest(reason=reason):
                result = analyze(prefix + "CMACRO CheckQ 1").expand()
                self.assertFalse(result.frames)
                self.assertEqual([d.reason for d in result.diagnostics], [reason])
                self.assertEqual(result.diagnostics[0].call.source, "CMACRO CheckQ 1")

    def test_width_depth_and_exact_budget(self):
        rows = ["DMACRO Level0 V { COPY V }"]
        for i in range(1, 21):
            child = f"CMACRO Level{i-1} V"
            rows.append(f"DMACRO Level{i} V {{\n{child}\n{child}\n}}")
        model = analyze("\n".join(rows + ["CMACRO Level20 1"]))
        limited = model.expand(max_calls=25)
        self.assertTrue(limited.truncated)
        self.assertEqual(len(limited.frames), 25)
        self.assertEqual([d.reason for d in limited.diagnostics], ["max_calls"])
        shallow = model.expand(max_depth=1)
        self.assertEqual(len(shallow.frames), 1)
        self.assertEqual([d.reason for d in shallow.diagnostics], ["max_depth"] * 2)
        self.assertEqual(model.expand(max_calls=0).diagnostics[0].reason, "max_calls")
        self.assertTrue(analyze(rows[0] + "\nCMACRO Level0 1").expand(max_calls=1).complete)
        for invalid in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                model.expand(max_depth=invalid)

    def test_include_origins_survive_workspace_edits(self):
        workspace = svrf.Workspace({"root": "INCLUDE defs\nCMACRO OuterQ 3",
                                    "defs": "DMACRO LeafQ V { COPY 1 }\n"
                                            "DMACRO OuterQ X { CMACRO LeafQ X }\n"})
        result = workspace.validate("root", analyze=True).semantics.expand()
        workspace.update("defs", "")
        root, leaf = result.frames
        self.assertEqual([o.filename for o in leaf.origins], ["root", "defs"])
        self.assertEqual(leaf.origins[1].include_stack, ("root",))
        self.assertEqual(leaf.definition.origin.filename, "defs")
        self.assertEqual(leaf.bindings["V"].actual, root.call["arguments"][0])
