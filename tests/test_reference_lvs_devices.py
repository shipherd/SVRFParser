"""Check device mappings and comparison filters against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import LVS_DEVICE_EXAMPLES, reference_pages


# Only the UNUSED property example continues onto the next line. Match fields
# in the original buffer so offsets include indentation, quotes and delimiters.
_ROW = re.compile(r"(?im)^[ \t]*(LVS (?:DEVICE TYPE|MAP DEVICE|FILTER(?: UNUSED OPTION)?))\b"
                  r"[^\r\n/]*(?:\r?\n[ \t]*PROPERTY\b[^\r\n/]*)?")
_BOUND = re.compile(r"([<>]=?|==)\s*(\d+(?:\.\d+)?)")
_FIELD = re.compile(r'\[[^]]+\]|(?P<name>"[^"]+"|\w+)(?:\s*\(\s*(?P<sub>\w+)\s*\))?'
                    rf'(?P<bounds>(?:\s*{_BOUND.pattern})+)?')
_PIN = re.compile(r"(\w+)\s*=\s*(\w+)")


def _site(match, group=0):
    return dict(start_offset=match.start(group), end_offset=match.end(group))


def _name(match, group):
    text = match[group]
    if text.startswith('"'):
        return ast.StringLiteral(text[1:-1], **_site(match, group))
    return ast.TraceName(text, **_site(match, group))


def _selector(field):
    subtype = _name(field, "sub") if field["sub"] else None
    return ast.DeviceSelector(_name(field, "name"), subtype, **_site(field))


def _property(field):
    bounds = []
    for m in _BOUND.finditer(field.string, *field.span("bounds")):
        value = ast.NumberLiteral(float(m[2]), **_site(m, 2))
        bounds.append(ast.Constraint(m[1], value, **_site(m)))
    return ast.FilterProperty(_name(field, "name"), None, bounds, **_site(field))


def _option(word, *args):
    return ast.GeometryOption(word[0].upper(), list(args), start_offset=word.start(),
                              end_offset=args[-1].end_offset if args else word.end())


def _expected(row):
    title = row[1].upper()
    fields = list(_FIELD.finditer(row.string, row.end(1), row.end()))
    if title == "LVS DEVICE TYPE":
        builtin, user, *tail = fields
        args = [_name(builtin, "name"), _name(user, "name")]
        if tail and tail[0][0].startswith("["):
            bracket = tail.pop(0)
            pairs = [ast.DevicePinMapping(_name(m, 1), _name(m, 2), **_site(m))
                     for m in _PIN.finditer(row.string, *bracket.span())]
            args.append(ast.BracketExpr(pairs, **_site(bracket)))
    elif title == "LVS MAP DEVICE":
        old, new, *tail = fields
        args = [_selector(old), _selector(new)]
    elif title == "LVS FILTER":
        first, *tail = fields
        if first[0].upper() == "COMPONENTS":
            # Both component lists precede the side and action, in that order.
            *components, side, action = tail
            args = [_option(first, *map(_selector, components))]
            tail = [side, action]
        else:
            args = [_selector(first)]
            if tail[0]["bounds"]:
                args.append(_property(tail.pop(0)))
    elif len(fields) > 1 and fields[1][0].upper() == "PROPERTY":
        flag, keyword, prop, *tail = fields
        args = [_option(flag), _option(keyword, _property(prop))]
    else:
        args = []
        tail = fields
    args.extend(_option(word) for word in tail)
    return ast.Directive(title.split(), args, start_offset=row.start(1), end_offset=fields[-1].end())


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsDevices(CrossParserChecks):
    def check_listing(self, src):
        tree, _ = self.trees(src)
        expected = [_expected(row) for row in _ROW.finditer(src)]
        self.assertTrue(expected)
        # Some listings start with a DEVICE, TRACE PROPERTY or LVS BOX statement.
        prefix = int(bool(src[:expected[0].start_offset].strip()))
        self.assertEqual(len(tree.statements), prefix + len(expected))
        for node, want in zip(tree.statements[prefix:], expected, strict=True):
            self.assertTrue(want.structurally_equal(node), f"Incorrect fields at offset {want.start_offset}")
            self.assertEqual([(n.start_offset, n.end_offset) for n in node.walk()],
                             [(n.start_offset, n.end_offset) for n in want.walk()])
        return tree, expected

    def test_marked_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=LVS_DEVICE_EXAMPLES))
        listings = directives = 0
        for title, indices in LVS_DEVICE_EXAMPLES.items():
            for index in indices:
                with self.subTest(topic=title, block=index):
                    src = pages[title][index-1]
                    _, expected = self.check_listing(src)
                    self.assertIn(title.split(), [n.keywords for n in expected])
                    listings += 1
                    directives += len(expected)
                    if title == "LVS MAP DEVICE" and index == 7:
                        first, second = expected
                        old = second.arguments[0]
                        self.assertTrue(first.arguments[0].structurally_equal(old))
                        self.check_diagnostics(src, [("semantic.lvs_device.duplicate_map", "error",
                                                      old.start_offset, old.end_offset)])
                    else:
                        self.check(src)
        self.assertEqual((listings, directives), (18, 28))

    def test_device_types_in_description(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"LVS DEVICE TYPE"}, all_pre=True)
        for index in (5, 6, 9, 10):
            with self.subTest(listing=index):
                src = blocks[index-1]
                tree, expected = self.check_listing(src)
                if index == 6:
                    device, directive = tree.statements
                    self.assertEqual(len(directive.arguments[2].items), 4)
                    layers = {device.seed_layer, *(name for name, _ in device.pins)}
                    src = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(layers), 1)) + src
                self.check(src)
                if index == 9:
                    layout, source = (n.arguments for n in expected)
                    self.assertEqual((layout[-1].kind, source[-1].kind), ("LAYOUT", "SOURCE"))
                    self.assertTrue(all(a.structurally_equal(b) for a, b in zip(layout[:2], source[:2])))
                    self.assertFalse(layout[2].structurally_equal(source[2]))
                    # The same user type with different pin maps is legal only on disjoint sides.
                    name, side = source[1], source[-1]
                    overlap = src[:side.start_offset] + layout[-1].kind + src[side.end_offset:]
                    self.check_diagnostics(overlap, [("semantic.lvs_device.duplicate_type", "error",
                                                      name.start_offset, name.end_offset)])

    def test_unused_property_in_description(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"LVS FILTER UNUSED OPTION"}, all_pre=True)
        src = blocks[1]
        self.check_listing(src)
        self.check(src)
