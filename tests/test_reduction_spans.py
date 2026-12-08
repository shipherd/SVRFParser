import json
import os
import pickle
import subprocess
import unittest

from svrf_parser import parse


class ReductionSpanTests(unittest.TestCase):
    def test_intermediate_reductions_own_full_subexpressions(self):
        prefix = "Result = SIZE BY "
        for text, expected in (
            ("2 * A + B", ["2 * A + B", "2 * A", "2", "A", "B"]),
            ("A - B - C", ["A - B - C", "A - B", "A", "B", "C"]),
            ("(A + B) * C / D", ["(A + B) * C / D", "(A + B) * C", "(A + B)", "A", "B", "C", "D"]),
            ("(2 * A +\n B)", ["(2 * A +\n B)", "2 * A", "2", "A", "B"]),
        ):
            src = prefix + text + " Shapes OVERUNDER"
            distance = parse(src, strict=True).statements[0].expression.modifiers[0][1]
            got = list(distance.walk())
            self.assertEqual([n.source_text for n in got], expected)
            for n, fragment in zip(got, expected):
                begin = src.index(fragment, len(prefix))
                end = begin + len(fragment)
                self.assertEqual((n.start_offset, n.end_offset), (begin, end))
                self.assertEqual(n.span, ((src.count("\n", 0, begin)+1, begin-src.rfind("\n", 0, begin)),
                                          (src.count("\n", 0, end)+1, end-src.rfind("\n", 0, end))))
            if exe := os.environ.get("SVRF_NATIVE_EXE"):
                run = subprocess.run([exe, "--strict", "--ast", "--spans", "-"], input=src.encode(),
                                     capture_output=True, check=True, timeout=30)
                op = json.loads(run.stdout)["statements"][0]["expression"]
                stack, slices = [op["modifiers"][0][1]], []
                while stack:
                    n = stack.pop()
                    spans = n["span"]
                    slices.append(src[spans["start_offset"]:spans["end_offset"]])
                    if n["type"] == "BinaryOp":
                        stack.extend([n["right"], n["left"]])
                self.assertEqual(slices, expected)

    def test_long_chain_and_detached_node_serialization(self):
        expression = " + ".join(["term"] * 4000)
        node = parse("O = SIZE L BY " + expression, strict=True).statements[0].expression.modifiers[0][1]
        for count in range(4000, 1, -1):
            self.assertEqual(node.end_offset-node.start_offset, len("term")*count + 3*(count-1))
            node = node.left
        self.assertEqual(node.source_text, "term")

        marker = "unrelated_rule_text"
        expression = " + ".join(["term"] * 44)
        node = parse("O = SIZE L BY " + expression + "\n// " + marker, strict=True).statements[0].expression
        fragment = node.modifiers[0][1].left
        data = pickle.dumps(fragment)
        self.assertNotIn(marker.encode(), data)
        restored = pickle.loads(data)
        self.assertTrue(restored.structurally_equal(fragment, include_position=True))
        self.assertEqual(restored.source_text, expression.rsplit(" + ", 1)[0])
        fragment.source_text = "explicit"
        self.assertEqual(fragment.to_dict()["source_text"], "explicit")
