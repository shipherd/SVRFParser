"""Check the supporting programs on the COPY and AND reference pages."""
import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


def tokens(src):
    return list(re.finditer(r"//[^\r\n]*|@[^\r\n]*|[\w.]+|\S", src))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceSetupCopy(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={"COPY", "AND"}))

    def node(self, actual, kind, first, last, **fields):
        self.assertEqual((actual["type"], offsets(actual)), (kind, (first.start(), last.end())))
        for key, value in fields.items():
            self.assertEqual(actual[key], value, key)

    def ref(self, actual, token):
        self.node(actual, "LayerRef", token, token, name=token[0].upper())

    def check_inputs(self, src, layers, scalar=None):
        want = [("semantic.reference.undefined", "error", *t.span()) for t in layers]
        names = dict.fromkeys(t[0].upper() for t in layers)
        prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1))
        if scalar is not None:
            code = "semantic.reference.scalar_undefined"
            want.append((code, "error", *scalar.span()))
            self.check_diagnostics(prefix + src, [
                (code, "error", len(prefix) + scalar.start(), len(prefix) + scalar.end())
            ])
            prefix += f"VARIABLE {scalar[0]} 1\n"
        self.check_diagnostics(src, want)
        self.check_diagnostics(prefix + src, [])

    def test_copy_1_annotated_rule(self):
        src = self.pages["COPY"][1 - 1]
        (rule, _, note1, note2, target, _, length, layer, lower, minimum,
         external, derived, upper, maximum, close) = tokens(src)
        self.assertEqual(derived[0].upper(), target[0].upper())
        comments = [[note[0][1:].strip()] for note in (note1, note2)]
        _, roots = self.trees(src)
        for root in roots:
            block, = root["statements"]
            self.node(block, "RuleCheckBlock", rule, close, name=rule[0].upper(), comments=comments)
            assignment, check = block["body"]
            self.node(assignment, "LayerAssignment", target, minimum, name=target[0].upper())
            for op, name, head, arg, comparison, number in (
                (assignment["expression"], "LENGTH", length, layer, lower, minimum),
                (check, "EXT", external, derived, upper, maximum),
            ):
                self.node(op, "DRCOp", head, number, op=name, modifiers=[])
                operand, = op["operands"]
                self.ref(operand, arg)
                bound, = op["constraints"]
                self.node(bound, "Constraint", comparison, number, op=comparison[0])
                self.node(bound["value"], "NumberLiteral", number, number, value=float(number[0]))
        self.check_inputs(src, [layer])

    def test_copy_4_declared_layers_and_not(self):
        src = self.pages["COPY"][4 - 1]
        head1, name1, num1, head2, name2, num2, target, _, left, _, right = tokens(src)
        self.assertEqual((left[0].upper(), right[0].upper()), (name2[0].upper(), name1[0].upper()))
        _, roots = self.trees(src)
        for root in roots:
            first, second, assignment = root["statements"]
            for definition, head, name, number in ((first, head1, name1, num1), (second, head2, name2, num2)):
                self.node(definition, "LayerDef", head, number, name=name[0].upper(), numbers=[int(number[0])])
            self.node(assignment, "LayerAssignment", target, right, name=target[0].upper())
            op = assignment["expression"]
            self.node(op, "BinaryOp", left, right, op="NOT")
            self.ref(op["left"], left)
            self.ref(op["right"], right)
        self.check_diagnostics(src, [])

    def test_copy_7_inside_edge(self):
        src = self.pages["COPY"][7 - 1]
        words = tokens(src)
        rows = words[:6], words[6:]
        _, roots = self.trees(src)
        for root in roots:
            for assignment, row in zip(root["statements"], rows, strict=True):
                target, _, inside, _, left, right = row
                self.node(assignment, "LayerAssignment", target, right, name=target[0].upper())
                op = assignment["expression"]
                self.node(op, "BinaryOp", inside, right, op="INSIDE EDGE")
                self.ref(op["left"], left)
                self.ref(op["right"], right)
        self.check_inputs(src, [token for row in rows for token in row[-2:]])

    def test_and_6_area_ratio(self):
        src = self.pages["AND"][6 - 1]
        (_, target, _, dfm, _, first, second, bracket, label, _, area1, _, numerator, end1,
         _, area2, _, denominator, end2, _, comparison, scalar) = tokens(src)
        self.assertEqual((numerator[0].upper(), denominator[0].upper()), (second[0].upper(), first[0].upper()))
        _, roots = self.trees(src)
        for root in roots:
            assignment, = root["statements"]
            self.node(assignment, "LayerAssignment", target, scalar, name=target[0].upper())
            op = assignment["expression"]
            self.node(op, "DRCOp", dfm, scalar, op="DFM PROPERTY", constraints=[])
            for operand, token in zip(op["operands"], (first, second), strict=True):
                self.ref(operand, token)
            prop, = op["modifiers"]
            self.node(prop, "DfmPropertyDefinition", bracket, scalar, negated=False, absolute=False, tolerance=None)
            self.node(prop["name"], "StringLiteral", label, label, value=label[0])
            ratio = prop["expression"]
            self.node(ratio, "BinaryOp", area1, end2, op="/")
            for call, head, arg, end in ((ratio["left"], area1, numerator, end1),
                                         (ratio["right"], area2, denominator, end2)):
                self.node(call, "FuncCall", head, end, name="AREA")
                operand, = call["args"]
                self.ref(operand, arg)
            bound, = prop["constraints"]
            self.node(bound, "Constraint", comparison, scalar, op=comparison[0])
            self.ref(bound["value"], scalar)
        self.check_inputs(src, [first, second, numerator, denominator], scalar)
