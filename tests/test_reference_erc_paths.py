"""Check complete ERC path and TVF examples without interpreting embedded code."""
import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


def _rows(src):
    # Keep the bracketed TVF comment as one opaque field, including its newlines.
    row = []
    for token in re.finditer(r"\[\s*/\*.*?\*/\s*\]|/\*.*?\*/|\n|&&|\|\||[\w.]+|\S", src, re.S):
        if token[0].startswith("/*"):
            continue
        if token[0] == "\n":
            if row:
                yield row
                row = []
        else:
            row.append(token)
    if row:
        yield row


def _span(words):
    return words[0].start(), words[-1].end()


def _upper(words):
    return [word[0].upper() for word in words]


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceErcPaths(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        titles = {"ERC PATH ALSO", "ERC PATHCHK", "ERC TVF"}
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))

    def node(self, item, kind, words):
        src = words[0].string
        start, end = _span(words)
        self.assertEqual((item["type"], offsets(item)), (kind, (start, end)))
        loc = item.get("span", item)
        for prefix, pos in (("", start), ("end_", end)):
            self.assertEqual((loc[prefix+"line"], loc[prefix+"col"]),
                             (1 + src.count("\n", 0, pos), pos - src.rfind("\n", 0, pos)))

    def directive(self, item, words, head):
        self.node(item, "Directive", words)
        keywords = head.split()
        self.assertEqual(_upper(words[:len(keywords)]), keywords)
        self.assertEqual(item["keywords"], keywords)
        self.assertIsNone(item["property_block"])
        return item["arguments"]

    def option(self, item, words):
        self.node(item, "GeometryOption", words)
        self.assertEqual((item["kind"], item["arguments"]), (" ".join(_upper(words)), []))

    def literal_directive(self, item, words, head):
        literal, *options = self.directive(item, words, head)
        value, *flags = words[len(head.split()):]
        self.node(literal, "StringLiteral", [value])
        self.assertTrue(literal["value"] == value[0])
        for option, flag in zip(options, flags, strict=True):
            self.option(option, [flag])

    def test_path_also_and_selected_rule(self):
        src, = self.pages["ERC PATH ALSO"]
        path, rule, select, execute, database, report = _rows(src)
        self.assertEqual(path[2][0].upper(), "ALSO")
        self.assertEqual(set(_upper(path[3:])), {"CAPACITOR", "DIODE"})
        name, opening, op, neg1, first, join, neg2, second, closing = rule
        self.assertEqual((opening[0], closing[0]), ("{", "}"))
        self.assertEqual(op[0].upper(), "PATHCHK")
        self.assertEqual((neg1[0], join[0], neg2[0]), ("!", "&&", "!"))
        self.assertEqual(set(_upper([first, second])), {"POWER", "GROUND"})
        self.assertTrue(select[3][0] == name[0])

        _, roots = self.trees(src)
        self.check(src)
        for root in roots:
            settings, block, selection, switch, results, summary = root["statements"]
            devices = self.directive(settings, path, "ERC PATH ALSO")
            for option, word in zip(devices, path[3:], strict=True):
                self.option(option, [word])
            self.node(block, "RuleCheckBlock", rule)
            self.assertTrue(block["name"] == name[0].upper())
            check, = block["body"]
            self.node(check, "DRCOp", rule[2:-1])
            self.assertEqual((check["op"], check["constraints"], check["modifiers"]), ("PATHCHK", [], []))
            condition, = check["operands"]
            self.node(condition, "BinaryOp", rule[3:-1])
            self.assertEqual(condition["op"], join[0])
            for side, neg, flag in (("left", neg1, first), ("right", neg2, second)):
                term = condition[side]
                self.node(term, "UnaryOp", [neg, flag])
                self.assertEqual(term["op"], "NOT")
                self.node(term["operand"], "LayerRef", [flag])
                self.assertEqual(term["operand"]["name"], flag[0].upper())
            self.literal_directive(selection, select, "ERC SELECT CHECK")
            self.assertEqual(self.directive(switch, execute, "LVS EXECUTE ERC"), _upper(execute[3:]))
            self.literal_directive(results, database, "ERC RESULTS DATABASE")
            self.literal_directive(summary, report, "ERC SUMMARY REPORT")

    def test_pathchk_directive(self):
        src, = self.pages["ERC PATHCHK"]
        row, = _rows(src)
        _, operation, negation, flag, output, *options = _upper(row)
        self.assertEqual(operation, "PATHCHK")
        self.assertEqual((negation, flag), ("!", "LABELED"))
        self.assertEqual(output, "NETS")
        self.assertEqual(options, ["PORTS", "ALSO"])

        _, roots = self.trees(src)
        self.check(src)
        for root in roots:
            statement, = root["statements"]
            condition, mode, ports = self.directive(statement, row, "ERC PATHCHK")
            self.node(condition, "UnaryOp", row[2:4])
            self.assertEqual(condition["op"], "NOT")
            self.node(condition["operand"], "LayerRef", row[3:4])
            self.assertEqual(condition["operand"]["name"], flag)
            self.option(mode, row[4:5])
            self.option(ports, row[5:])

    def test_tvf_wrapper_and_following_statements(self):
        src, = self.pages["ERC TVF"]
        call, function, push, directory, *traces = _rows(src)
        _, keyword, check_name, reference, procedure = call
        self.assertEqual(keyword[0].upper(), "TVF")
        _, _, name, body = function
        self.assertTrue(reference[0] == name[0])
        self.assertTrue(body[0].startswith("[") and body[0].endswith("]"))
        self.assertEqual(len(traces), 4)

        _, roots = self.trees(src)
        self.check_diagnostics(src, [("validation.support.limited_feature", "warning", *_span(function))])
        for root in roots:
            request, definition, devices, output, *properties = root["statements"]
            args = self.directive(request, call, "ERC TVF")
            for arg, word in zip(args, (check_name, reference, procedure), strict=True):
                self.node(arg, "TraceName", [word])
                self.assertEqual(arg["name"], word[0])
            fields = self.directive(definition, function, "TVF FUNCTION")
            self.assertTrue(fields == [name[0], body[0]], "TVF function name or opaque body changed")
            setting, = self.directive(devices, push, "LVS PUSH DEVICES")
            self.option(setting, push[3:])
            self.literal_directive(output, directory, "MASK SVDB DIRECTORY")
            for item, words in zip(properties, traces, strict=True):
                self.node(item, "TraceProperty", words)
                self.assertEqual(_upper(words[:2]), ["TRACE", "PROPERTY"])
                device, source, layout = words[2:]
                self.assertTrue(item["device"] == device[0])
                selector = item["selector"]
                self.node(selector, "DeviceSelector", [device])
                self.assertIsNone(selector["component_subtype"])
                self.node(selector["component_type"], "TraceName", [device])
                self.assertTrue(selector["component_type"]["name"] == device[0])
                for field, kind, token in zip(item["args"], ("SOURCE", "LAYOUT"), (source, layout), strict=True):
                    self.node(field, "TraceField", [token])
                    self.assertEqual((field["kind"], field["parameter"]), (kind, None))
                    self.node(field["value"], "TraceName", [token])
                    self.assertTrue(field["value"]["name"] == token[0])
