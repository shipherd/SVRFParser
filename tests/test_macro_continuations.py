import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix


PREFIX = "LAYER BaseLayer 1\nDMACRO PickPair LeftId RightId { COPY 1 }\n#USING KEYWORD FMACRO\n"
TAIL = "\nKeepCheck { COPY BaseLayer }\nLAYER DoneLayer 3"
ARG_COUNT = "semantic.macro.argument_count"


class MacroContinuations(CrossParserChecks):
    def test_delimited_and_arity_delimited_calls_in_each_context(self):
        cmacro = "CMACRO\n PickPair\n +3\n // second actual\n (MAX(2,\n 4))"
        fmacro = "FMACRO\n PickPair\n (\n +3\n (MAX(2,\n 4))\n )"
        for call in (cmacro, fmacro):
            for wrap in ("{}", "CallerCheck {{ {}\n COPY BaseLayer }}",
                         "OutLayer = ({}) OR BaseLayer", "CallerCheck {{ COPY {} }}"):
                src = PREFIX + wrap.format(call) + TAIL
                tree, _ = self.trees(src)
                use, = (n for n in tree.walk() if isinstance(n, ast.MacroCall))
                self.assertEqual([a.source_text for a in use.arguments], ["+3", "(MAX(2,\n 4))"])
                self.assertEqual(use.source_text, "(" + call + ")" if "({})" in wrap else call)
                self.check(src)

    def test_reflowed_actuals_have_the_same_diagnostics(self):
        cases = []
        for name_space in (" ", "\n", " // callee\n   "):
            for first_space in (" ", "\n", "\n\n"):
                for second_space in (" ", "\n", " // actual\n   "):
                    for actual in ("(2+3)", "(2/0)"):
                        src = PREFIX + "CMACRO" + name_space + "PickPair" + first_space + "3" + second_space + actual + TAIL
                        start = src.index("2/0") if actual == "(2/0)" else None
                        expected = [] if start is None else [("semantic.numeric.domain", "error", start, start+3)]
                        cases.append((src, expected))
        check_matrix(self, cases, strict=True)

    def test_owned_arity_never_consumes_an_independent_statement(self):
        call = "CMACRO PickPair 7"
        for follow, kind in (("NextId = COPY BaseLayer", ast.LayerAssignment),
                             ("NextId\n = COPY BaseLayer", ast.LayerAssignment),
                             ("NextId { COPY BaseLayer }", ast.RuleCheckBlock),
                             ("COPY BaseLayer", ast.UnaryOp), ("BaseLayer OR BaseLayer", ast.BinaryOp),
                             ("LAYER NextId 2", ast.LayerDef), ("#IFDEF X\nCOPY BaseLayer\n#ENDIF", ast.IfDef)):
            src = PREFIX + call + "\n" + follow + TAIL
            tree, _ = self.trees(src)
            self.assertIsInstance(tree.statements[4], kind)
            self.check(src, ARG_COUNT, call)
        tree, _ = self.trees(PREFIX + "CMACRO PickPair 7\n 2\n 3" + TAIL)
        self.assertIsInstance(tree.statements[4], ast.NumberLiteral)
        self.assertEqual(tree.statements[4].value, 3)
        self.assertEqual(len(tree.statements[3].arguments), 2)
        for tail in ('"Named.Check" { COPY BaseLayer }', '"NextId" = COPY BaseLayer'):
            src = PREFIX + "CMACRO PickPair 7 2 " + tail + TAIL
            tree, _ = self.trees(src)
            self.assertEqual(len(tree.statements[3].arguments), 2)
            self.assertEqual(len(tree.statements), 7)
            self.check(src)
        prefix = "LAYER BaseLayer 1\n#USING KEYWORD FMACRO\n"
        definition = "DMACRO LaterPair A B { COPY 1 }"
        src = prefix + "FMACRO LaterPair\n (3 4)\n" + definition + TAIL
        self.trees(src)
        self.check(src)
        ambiguous = (prefix + "#IFDEF X\n" + definition +
                     "\n#ELSE\nDMACRO LaterPair A { COPY 1 }\n#ENDIF\nCMACRO LaterPair 3\n4" + TAIL)
        tree, _ = self.trees(ambiguous)
        self.assertEqual(len(tree.statements[3].arguments), 1)
        self.assertIsInstance(tree.statements[4], ast.NumberLiteral)

    def test_device_continuation_keeps_its_pin_swap_and_netlist_tail(self):
        head = "DEVICE Part BaseLayer CMACRO"
        call = head + "\n PickPair 3\n (MAX(1,2))\n ([P1 P2])\n NETLIST MODEL Kind"
        tree, _ = self.trees(PREFIX + call + TAIL)
        dev = tree.statements[3]
        self.assertEqual(dev.cmacro_args[0], 3)
        self.assertIsInstance(dev.cmacro_args[1], ast.MacroNumericArgument)
        self.assertEqual(dev.swap_lists, [[["P1", "P2"]]])
        self.assertEqual(dev.netlist_options, [("MODEL", "Kind")])
        self.check(PREFIX + call + TAIL)
        short = head + " PickPair 3\n ([P1 P2])"
        self.check(PREFIX + short + TAIL, ARG_COUNT, short)
        for tail, kind in (("NextId = COPY BaseLayer", ast.LayerAssignment),
                           ('"Named.Check" { COPY BaseLayer }', ast.RuleCheckBlock),
                           ("CMACRO PickPair 5 6", ast.MacroCall),
                           ("DEVICE Other BaseLayer BaseLayer(Positive) BaseLayer(Negative)", ast.Device)):
            src = PREFIX + head + " PickPair 3 4 " + tail + TAIL
            tree, _ = self.trees(src)
            self.assertIsInstance(tree.statements[4], kind)
            self.assertEqual(tree.statements[3].cmacro_args, [3, 4])
            self.check(src)

    def test_recovery_of_an_unclosed_argument_does_not_consume_next_rule(self):
        for call in ("CMACRO PickPair 3\n (2+\n", "CMACRO PickPair 3 (2+",
                     "FMACRO PickPair\n (3", "FMACRO PickPair(3 4"):
            src = PREFIX + call + TAIL
            tree, diags = parse_with_diagnostics(src)
            self.assertEqual(len(diags), 1)
            self.assertEqual(diags[0].start_offset, src.index("KeepCheck"))
            self.assertEqual([type(n) for n in tree.statements[3:]],
                             [ast.ErrorNode, ast.RuleCheckBlock, ast.LayerDef])
            self.check(src, "validation.parse_error", "KeepCheck")
            if os.getenv("SVRF_NATIVE_EXE"):
                ns = json.loads(self.native(src, "--ast"))["statements"]
                self.assertEqual([n["type"] for n in ns[3:]], ["ErrorNode", "RuleCheckBlock", "LayerDef"])

    def test_plaintext_protected_blocks_preserve_surrounding_signatures(self):
        call = "CMACRO PickPair 3\n (2+4)"
        for src in (PREFIX + "#ENCRYPT\n" + call + "\n#ENDCRYPT" + TAIL,
                    "LAYER BaseLayer 1\n#DECRYPT\nDMACRO PickPair A B { COPY 1 }\n#ENDCRYPT\n" + call + TAIL):
            tree, _ = self.trees(src)
            payload, = (n for n in tree.walk() if isinstance(n, ast.EncryptedBlock))
            self.assertEqual(payload.parse_status, "plaintext")
            use, = (n for n in tree.walk() if isinstance(n, ast.MacroCall))
            self.assertEqual(len(use.arguments), 2)
            self.check(src)
