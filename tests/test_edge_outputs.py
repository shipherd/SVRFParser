"""Edge-directed output belongs to a dimensional operand, not to its layer or bound."""
import itertools
import json
import os
import re
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import ExampleBlocks


DECL = "LAYER A 1\nLAYER B 2\nVARIABLE LIMIT 1\n"


class EdgeOutputTests(unittest.TestCase):
    def read(self, s):
        t = parse(s, strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        return t

    def test_forms_slots_bounds_and_source_spans(self):
        for head, slot, mode, sep in itertools.product(
                ("INT", "Internal", "EXT", "External", "ENC", "Enclosure"),
                (0,1), ("positive","negative"), (" ", "\n")):
            with self.subTest(head=head, slot=slot, mode=mode, multiline=sep=="\n"):
                names = ["A", "B"]
                sel = ("[ "+names[slot]+" ]") if mode=="positive" else ("( "+names[slot]+" )")
                names[slot] = sel
                s = DECL + "Check {\n" + sep.join([head, *names, "< LIMIT"]) + "\nCOPY B\n}"
                op, copy = self.read(s).statements[-1].body
                a, b = op.operands[slot], op.operands[1-slot]
                self.assertIsInstance(a, ast.EdgeDirectedLayer)
                self.assertEqual((op.op, a.mode, a.source_text, a.layer.source_text, b.source_text),
                                 (head.upper()[:3], mode, sel, sel[2], names[1-slot]))
                self.assertEqual((a.start_offset, a.end_offset), (s.index(sel), s.index(sel)+len(sel)))
                self.assertEqual((a.layer.start_offset, a.layer.end_offset), (a.start_offset+2, a.end_offset-2))
                self.assertEqual((op.constraints[0].value.name, copy.op), ("LIMIT", "COPY"))
                self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_plain_positive_and_negative_do_not_collapse(self):
        for head in ("INTERNAL", "EXTERNAL"):
            trees = [self.read(DECL+"O = "+head+" "+s+" < 2") for s in ("A", "[A]", "(A)")]
            self.assertTrue(all(not a.structurally_equal(b) for a,b in itertools.combinations(trees,2)))
        ref = self.read("O = ENC [A OR B] B < 2").statements[0].expression
        sel = ref.operands[0]
        self.assertEqual((sel.layer.op, sel.layer.left.name, sel.layer.right.name), ("OR","A","B"))
        sel.mode, sel.layer.left.name = "negative", "C"
        self.assertEqual(SvrfPrinter().emit(ref), "ENC (C OR B) B < 2")
        for s in ("EXT OR A B < 2", "EXT COPY A B < 2", 'EXT A(B) < 2', 'EXT A ("Mixed") < (1 + 2)',
                  "ENC [Lib::Wire] B < 2", "ENC ((A OR B) INTERACT B SINGULAR ALSO) B < 1"):
            self.read("O = "+s)

    def test_repeated_selectors_and_unknown_references(self):
        for first, second in itertools.product(("[A]","(A)"), ("[ B ]","( B )")):
            s = DECL+"Out = ENC "+first+" "+second+" < LIMIT\nNext { COPY B }"
            self.assertEqual(len(self.read(s).statements), 5)
            for strict in (False, True):
                issue, = validate_svrf(s, strict=strict, follow_includes=False).diagnostics
                self.assertEqual((issue.code,issue.severity,s[issue.start_offset:issue.end_offset]),
                                 ("semantic.dimensional.multiple_edge_outputs","error",second))
        s = DECL+"O = INT [Missing] A < Unknown"
        ds = validate_svrf(s,strict=True,follow_includes=False).diagnostics
        self.assertEqual({(d.code,s[d.start_offset:d.end_offset]) for d in ds},
                         {("semantic.reference.undefined","Missing"),("semantic.reference.scalar_undefined","Unknown")})
        for name in ("(D)", "[D]"):
            s = DECL + "D = NET A vss\nX = INT "+name+" < 1\nCONNECT X"
            issue, = validate_svrf(s,strict=True,follow_includes=False).diagnostics
            self.assertEqual((issue.code,s[issue.start_offset:issue.end_offset]), ("semantic.connect.dependent_layer","X"))

    def test_error_recovery_keeps_following_statement(self):
        for op in ("INT [] < 1", "EXT () < 1", "ENC [ A ) B < 1", "ENC A ( B ] < 1", "INT (A", "EXT ["):
            with self.subTest(op=op):
                s = "X = "+op+"\nNext = COPY B"
                with self.assertRaises(ParseError):
                    parse(s,strict=True)
                error, keep = parse(s).statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, keep.name, keep.start_offset), ("X = "+op, "NEXT", s.index("Next")))

    def test_rule_macro_and_protected_text(self):
        for s in ("R { EXT (A) < 1 }", "DMACRO M A {\nINT [A] < 2\n}",
                  "#ENCRYPT\nR { ENC A (B) < 2 }\n#ENDCRYPT"):
            t = self.read(s)
            (sel,) = [v for v in t.walk() if isinstance(v,ast.EdgeDirectedLayer)]
            self.assertEqual(sel.layer.source_text, sel.source_text[1:-1])
        s = "R {\nINT [A]\nCOPY B\n}"
        a,b = self.read(s).statements[0].body
        self.assertEqual((len(a.operands),len(a.constraints),b.op), (1,0,"COPY"))


class InterleavedEdgeTests(CrossParserChecks):
    def test_layer_slots_do_not_depend_on_bound_position(self):
        cases = []
        rules = []
        for head, position, slot, pair, sep in itertools.product(
                ("INT", "EXT", "ENC"), range(3), range(2), ("[]", "()"), (" ", "\n")):
            inputs = ["A", "B"]
            selected = pair[0] + inputs[slot] + pair[1]
            inputs[slot] = selected
            inputs.insert(position, "< LIMIT")
            rules.append(f"R{len(cases)} {{\n" + head + " " + sep.join(inputs) + "\nCOPY B\n}")
            cases.append((head, slot, selected, "positive" if pair == "[]" else "negative"))
        src = DECL + "\n".join(rules)
        tree, _ = self.trees(src)
        self.check(src)
        for rule, (head, slot, text, mode) in zip(tree.statements[3:], cases, strict=True):
            op, following = rule.body
            arg = op.operands[slot]
            self.assertIsInstance(arg, ast.EdgeDirectedLayer)
            self.assertEqual((op.op, arg.mode, arg.source_text, arg.layer.name, following.op),
                             (head, mode, text, text[1], "COPY"))
            self.assertEqual(arg.start_offset, src.index(text, op.start_offset))
            self.assertEqual(arg.end_offset, arg.start_offset + len(text))
            self.assertEqual(op.constraints[0].value.name, "LIMIT")

    def test_bounds_implicit_layers_and_following_statements(self):
        src = DECL + ("P=EXT < SQRT(4) (A) B\nQ=INT A < (LIMIT + 1) [B]\n"
                      "R { ENC < .5\n(A NOT B)\nB\nCOPY A }\n"
                      "M=ENC < 1 (A NOT B) [B]\nD=EXT [A] < LIMIT (B)\n"
                      "DMACRO Local A { INT < 1 (A) }\n"
                      "#ENCRYPT\nProtected { EXT A < 1 [B] }\n#ENDCRYPT")
        tree, _ = self.trees(src)
        p, q, rule = tree.statements[3:6]
        self.assertIsInstance(p.expression.constraints[0].value, ast.FuncCall)
        self.assertEqual((p.expression.operands[0].mode, q.expression.operands[1].mode), ("negative", "positive"))
        self.assertEqual(q.expression.constraints[0].value.op, "+")
        op, following = rule.body
        self.assertEqual((op.operands[0].op, op.operands[0].source_text, op.operands[1].name, following.op),
                         ("NOT", "(A NOT B)", "B", "COPY"))
        for statement, mode in zip(tree.statements[-2:], ("negative", "positive"), strict=True):
            edge, = (n for n in statement.walk() if isinstance(n, ast.EdgeDirectedLayer))
            self.assertEqual(edge.mode, mode)
        mixed, duplicate = src.rindex("(A NOT B)"), src.rindex("(B)")
        self.check_diagnostics(src, [("semantic.dimensional.implicit_edge_input", "error", mixed, mixed+9),
                                     ("semantic.dimensional.multiple_edge_outputs", "error", duplicate, duplicate+3)])
        call, _ = self.trees("X=EXT < Limit(A) B")
        op = call.statements[0].expression
        self.assertEqual(([a.name for a in op.operands], op.constraints[0].value.source_text), (["B"], "Limit(A)"))

    def test_bound_does_not_capture_the_next_infix_check(self):
        src = DECL + ("R {\nLocal=INT [A] == LIMIT\n\n"
                      "(EXT A B < 3 REGION) INTERACT B\n"
                      "EXT (B) < LIMIT\nA INTERACT B\n"
                      "EXT B < LIMIT\n(A)\nCOPY B\n}")
        tree, _ = self.trees(src)
        first, nested, second, plain, interleaved, following = tree.statements[-1].body
        for op in (first.expression, second):
            self.assertEqual(len(op.operands), 1)
            self.assertEqual(op.constraints[0].value.name, "LIMIT")
        self.assertEqual((nested.op, nested.left.op, plain.op, plain.left.name), ("INTERACT", "EXT", "INTERACT", "A"))
        self.assertEqual((interleaved.operands[1].mode, following.op), ("negative", "COPY"))
        self.check(src)

    @unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_bound_first_in_rule_file_format_section(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        todo = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))["topics"]
        while todo:
            page = todo.pop()
            if page["title"].upper() == "SVRF RULE FILE FORMAT":
                break
            todo.extend(page.get("children", ()))
        else:
            self.fail("Rule file format section missing")
        html = ExampleBlocks(all_pre=True)
        html.feed((root / page["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        pattern = re.compile(r"\bEXT\s*(<)\s*([.\d]+)\s*(\(\s*(\w+)\s+NOT\s+(\w+)\s*\))\s*(\w+)", re.I)
        (src, m), = [(s, m) for block in html.blocks if (m := pattern.search(s := "".join(block)))]
        tree, _ = self.trees(src)
        op, = tree.statements[0].body
        implicit, named = op.operands
        self.assertEqual((implicit.op, implicit.left.name, implicit.right.name, named.name),
                         ("NOT", m[4].upper(), m[5].upper(), m[6].upper()))
        self.assertEqual((implicit.start_offset, implicit.end_offset), m.span(3))
        bound, = op.constraints
        self.assertEqual((bound.op, bound.value.value, bound.value.start_offset), (m[1], float(m[2]), m.start(2)))
        decl = "".join(f"LAYER {n} {i}\n" for i, n in enumerate(dict.fromkeys(m.group(4, 5, 6)), 1))
        self.check(decl + src)
        self.check(decl + src[:m.start(6)] + "[" + m[6] + "]" + src[m.end(6):],
                   "semantic.dimensional.implicit_edge_input", m[3])
