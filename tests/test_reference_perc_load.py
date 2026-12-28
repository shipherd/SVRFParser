"""PERC LOAD selections and opaque TVF definitions in the local reference."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


# Consume the entire wrapper before looking for another SVRF statement. Brackets
# and comment lines inside the Tcl are data, not SVRF tokens.
_TVF = re.compile(r"\bTVF\s+FUNCTION\s+(\w+)\s*(\[\s*/\*.*?\*/\s*\])", re.I | re.S)
_LOAD = re.compile(
    r"^[ \t]*(PERC\s+LOAD\s+(\S+).*?)(?=^[ \t]*(?:PERC\b|LVS\b|TVF\b|//)|\Z)",
    re.I | re.M | re.S)
_ITEM = re.compile(
    r"\((?P<group>[^()]+)\)|(?P<option>INIT|PATTERN|XFORM|SELECTTYPE)\s+(?P<arg>\S+)"
    r"|(?P<flag>SELECT|PARALLEL)(?!\S)|\S+", re.I)
_NAME = re.compile(r"\S+")
_CONDITIONAL = re.compile(
    r"^[ \t]*#IFDEF[ \t]+(\w+)[ \t]*\n([^#]+?)"
    r"(?:^[ \t]*#ELSE[ \t]*\n([^#]+?))?^[ \t]*#ENDIF[ \t]*\n", re.I | re.M)


class PercLoadBoundaries(CrossParserChecks):
    def test_shared_selection_stops_before_following_statement(self):
        left = "PERC LOAD FirstLib SELECT"
        right = "PERC LOAD OtherLib SELECT PARALLEL"
        tail = "RunOne (RunTwo RunThree)"
        src = (f"#IFNDEF MODE\n{left} // header\n\n#ELSE\n{right}\n#ENDIF\n"
               f"{tail} // end\n\nVARIABLE STOP_HERE 1\n")
        tree, roots = self.trees(src)
        self.check(src)
        choice = tree.statements[0]
        self.assertIsNot(choice.then_body[0].body[-1], choice.else_body[0].body[-1])
        for root in roots:
            control, following = root["statements"]
            self.assertEqual(offsets(control), (0, src.index(tail) + len(tail)))
            self.assertEqual(following["type"], "VariableDef")
            for field, header in (("then_body", left), ("else_body", right)):
                load, = control[field]
                self.assertEqual(offsets(load), (src.index(header), src.index(header) + len(header)))
                name, group = load["body"][-2:]
                self.assertEqual((name["type"], name["value"]), ("StringLiteral", "RunOne"))
                self.assertEqual((group["type"], offsets(group)),
                                 ("PercGroup", (src.index("("), src.index(")") + 1)))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePercLoad(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, cls.blocks), = reference_pages(root, titles={"PERC LOAD"})

    def assert_name(self, node, value, span):
        self.assertEqual((node["type"], offsets(node)), ("StringLiteral", span))
        self.assertTrue(node["value"] == value, "Procedure name or case changed")

    def assert_wrapper(self, node, wrapper):
        self.assertEqual((node["type"], node["keywords"]), ("Directive", ["TVF", "FUNCTION"]))
        self.assertEqual(offsets(node), wrapper.span())
        self.assertTrue(node["arguments"] == [wrapper[1], wrapper[2]],
                        "TVF name or verbatim bracketed body changed")

    def assert_load(self, node, match):
        self.assertEqual(node["type"], "PercLoad")
        self.assertTrue(node["function"] == match[2].upper(), "Incorrect load function")
        items = list(_ITEM.finditer(match.string, match.end(2), match.end(1)))
        self.assertEqual(len(node["body"]), len(items))
        for child, item in zip(node["body"], items, strict=True):
            self.assertEqual(offsets(child), item.span())
            if item["group"]:
                self.assertEqual(child["type"], "PercGroup")
                names = _NAME.finditer(match.string, *item.span("group"))
                for member, name in zip(child["items"], names, strict=True):
                    self.assert_name(member, name[0], name.span())
            elif item["option"] or item["flag"]:
                self.assertEqual(child["type"], "Directive")
                keyword = (item["option"] or item["flag"]).upper()
                if keyword == "SELECTTYPE":
                    self.assertEqual(child["keywords"], [keyword, item["arg"].upper()])
                    self.assertEqual(child["arguments"], [])
                else:
                    self.assertEqual(child["keywords"], [keyword])
                    if item["arg"]:
                        arg, = child["arguments"]
                        self.assert_name(arg, item["arg"], item.span("arg"))
                    else:
                        self.assertEqual(child["arguments"], [])
            else:
                self.assert_name(child, item[0], item.span())
        self.assertEqual(offsets(node), (match.start(1), items[-1].end()))

    def test_full_examples(self):
        # 6 and 7 are transcript and report output. 8 has conditional headers.
        self.assertEqual(len(self.blocks), 8)
        for index, (total, count) in enumerate(((5, 1), (7, 4), (3, 2), (1, 1), (6, 1)), 1):
            with self.subTest(example=index):
                src = self.blocks[index-1]
                # Preserve offsets without treating any embedded line as a load.
                masked = _TVF.sub(lambda m: " " * len(m[0]), src)
                expected = list(_LOAD.finditer(masked))
                self.assertEqual(len(expected), count)
                _, roots = self.trees(src)
                for root in roots:
                    statements = root["statements"]
                    self.assertEqual(len(statements), total)
                    definitions = [n for n in statements if n.get("keywords") == ["TVF", "FUNCTION"]]
                    for node, wrapper in zip(definitions, _TVF.finditer(src), strict=True):
                        self.assert_wrapper(node, wrapper)
                    loads = [n for n in statements if n["type"] == "PercLoad"]
                    for node, match in zip(loads, expected, strict=True):
                        self.assert_load(node, match)

    def test_opaque_tvf_functions(self):
        for index, count in ((2, 2), (5, 1)):
            wrappers = list(_TVF.finditer(self.blocks[index-1]))
            self.assertEqual(len(wrappers), count)
            for number, wrapper in enumerate(wrappers, 1):
                with self.subTest(example=index, function=number):
                    src = wrapper[0]
                    _, roots = self.trees(src)
                    for root in roots:
                        node, = root["statements"]
                        self.assert_wrapper(node, _TVF.fullmatch(src))

    def test_full_example_diagnostics(self):
        for index in (1, 2, 3, 4, 5, 8):
            with self.subTest(example=index):
                src = self.blocks[index-1]
                # TVF support is reported once per deck, at the first definition.
                expected = []
                if index in (2, 5):
                    expected.append(("validation.support.limited_feature", "warning", *_TVF.search(src).span()))
                self.check_diagnostics(src, expected)

    def test_conditional_shared_list(self):
        src = self.blocks[7]
        header, group = _CONDITIONAL.finditer(src)
        names = list(_NAME.finditer(src, header.end(), group.start()))
        groups = [m.span() for m in re.finditer(r"\([^()]+\)", src)]
        _, roots = self.trees(src)
        for root in roots:
            choice, = root["statements"]
            self.assertEqual((choice["type"], offsets(choice)), ("IfDef", (header.start(), groups[-1][1])))
            self.assertTrue(choice["name"] == header[1].upper(), "Incorrect header condition")
            for field, arm in (("then_body", 2), ("else_body", 3)):
                load, = choice[field]
                prefix = _LOAD.search(src, *header.span(arm))
                self.assertEqual(load["type"], "PercLoad")
                self.assertEqual(offsets(load), (prefix.start(1), prefix.start(1) + len(prefix[1].rstrip())))
                shared = load["body"][-(len(names) + 2):]
                for node, name in zip(shared[:-2], names, strict=True):
                    self.assert_name(node, name[0], name.span())
                guard, last = shared[-2:]
                self.assertTrue(guard["type"] == "IfDef" and guard["name"] == group[1].upper())
                self.assertEqual(last["type"], "PercGroup")
                self.assertEqual([offsets(n) for n in descendants(load) if n["type"] == "PercGroup"], groups)

    def test_configured_selections(self):
        # Resolve the two independent switches in example 8 separately from
        # testing the unmodified conditional source and its shared list.
        src = self.blocks[7]
        header, group = _CONDITIONAL.finditer(src)
        self.assertNotEqual(header[1], group[1])
        for parallel in (False, True):
            for extra in (False, True):
                with self.subTest(parallel=parallel, extra=extra):
                    enabled = {header[1]: parallel, group[1]: extra}
                    selected = _CONDITIONAL.sub(lambda m: m[2 if enabled[m[1]] else 3] or "", src)
                    self.check_selection(selected, 1 + extra)

    def test_parallel_groups_in_description(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, listings), = reference_pages(root, titles={"PERC LOAD"}, all_pre=True)
        self.check_selection(listings[2], 2)

    def check_selection(self, src, groups):
        match, = _LOAD.finditer(src)
        _, roots = self.trees(src)
        self.check(src)
        for root in roots:
            load, = root["statements"]
            self.assert_load(load, match)
            self.assertEqual(sum(n["type"] == "PercGroup" for n in load["body"]), groups)
