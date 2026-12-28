"""Distinguish PEX rule statements from the files they describe."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_device_fields import missing_device_layers
from tests.reference_worked import reference_pages


MAPFILE = "PEX BA MAPFILE"
CMP = "PEX CMP MODE"
DEVICES = (25, 29)
# Mode, required operand keyword, DIRECTORY, DEFAULT_DENSITY.
CMP_FORMS = {
    1: ("VCMP", "SUFFIX", True, True),
    3: ("PRAESAGUS", "FILENAME", False, False),
    4: ("PRAESAGUS", "FILENAME", True, False),
    7: ("CMPA", "SUFFIX", True, False),
}


def span(node):
    return node.start_offset, node.end_offset


def site(src, text):
    start = src.index(text)
    return start, start + len(text)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexMapfile(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.blocks = dict(reference_pages(root, titles={MAPFILE, CMP}))

    def test_rule_blocks_not_file_data(self):
        statement = re.compile(r"^[ \t]*(?:PEX|DEVICE)\b", re.I | re.M)
        for title, count, indices in ((MAPFILE, 32, (6, *DEVICES)), (CMP, 7, tuple(CMP_FORMS))):
            with self.subTest(topic=title):
                blocks = self.blocks[title]
                self.assertEqual(len(blocks), count)
                self.assertEqual(tuple(i for i, src in enumerate(blocks, 1) if statement.search(src)),
                                 indices)

        # Dot cards delimit the circuit examples, not SVRF statements.
        circuits = tuple(i for i, src in enumerate(self.blocks[MAPFILE], 1)
                         if len(re.findall(r"(?m)^[ \t]*\.", src)) >= 2)
        self.assertEqual(circuits, (8, 10, 12, 13, 15, 16, 18, 19, 21, 23, 24, 26, 28, 30, 32))
        sections = tuple(i for i, src in enumerate(self.blocks[MAPFILE], 1)
                         if re.search(r"(?m)^[ \t]*%", src))
        self.assertEqual(sections, (1, 2, 4, 7, 9, 11, 14, 17, 20, 22, 27, 31))
        # Blocks 3 and 5 illustrate mapping records without a section header.
        self.assertCountEqual((*sections, 3, 5, *circuits, 6, *DEVICES), range(1, 33))
        for index in (2, 5):
            self.assertIsNotNone(re.fullmatch(r"\./\S+", self.blocks[CMP][index - 1]))
        self.assertEqual(len(self.blocks[CMP][5].splitlines()), 11)  # Directory listing

    def test_mapfile_and_companion_netlist(self):
        src = self.blocks[MAPFILE][5]
        rows = list(re.finditer(r"(?m)^[^\r\n]+", src))
        self.assertEqual(len(rows), 2)
        tree, _ = self.trees(src)
        netlist, mapping = tree.statements
        self.assertIsInstance(netlist, ast.Directive)
        self.assertEqual((netlist.keywords, span(netlist)), (["PEX", "NETLIST"], rows[0].span()))
        self.assertIsInstance(mapping, ast.Directive)
        self.assertEqual((mapping.keywords, span(mapping)), (MAPFILE.split(), rows[1].span()))
        self.assertIsNone(mapping.property_block)
        match = re.compile(r"PEX\s+BA\s+MAPFILE\s+(\w+)\s+(CALIBREVIEW)", re.I).fullmatch(src, rows[1].start())
        self.assertIsNotNone(match)
        name, flag = mapping.arguments
        self.assertIsInstance(name, ast.TraceName)
        self.assertTrue(name.name == match[1], "Mapfile spelling changed")
        self.assertEqual(span(name), match.span(1))
        self.assertIsInstance(flag, ast.GeometryOption)
        self.assertEqual((flag.kind, flag.arguments, span(flag)), ("CALIBREVIEW", [], match.span(2)))

    def test_mapfile_without_incomplete_netlist_context(self):
        # The NETLIST usage requires a naming choice absent from this example.
        netlist, mapping = self.blocks[MAPFILE][5].splitlines()
        self.check(mapping)
        self.check(netlist + " LAYOUTNAMES\n" + mapping)

    def test_device_statements(self):
        for index in DEVICES:
            with self.subTest(block=index):
                src = self.blocks[MAPFILE][index - 1]
                match = re.fullmatch(r"\s*(DEVICE\s+(\w+)\s+(\w+)(?:\s+\w+\(\w+\)){6})\s*", src, re.I)
                self.assertIsNotNone(match)
                pins = list(re.finditer(r"(\w+)\((\w+)\)", src))
                tree, _ = self.trees(src)
                device, = tree.statements
                self.assertIsInstance(device, ast.Device)
                self.assertEqual((device.start_offset, device.end_offset), match.span(1))
                self.assertIsNone(device.device_type)
                self.assertTrue(device.device_name == match[2].upper())
                self.assertTrue(device.seed_layer == match[3].upper())
                self.assertTrue(device.pins == [(p[1].upper(), p[2].upper()) for p in pins])
                self.assertFalse(device.aux_layers)
                for site in device._recognition_sites:
                    self.assertIsInstance(site, ast.LayerRef)
                self.assertEqual([(site.start_offset, site.end_offset) for site in device._recognition_sites],
                                 [match.span(3), *(p.span(1) for p in pins)])
                self.check_diagnostics(src, missing_device_layers(src, 1))

    def test_devices_with_layer_context(self):
        for index in DEVICES:
            with self.subTest(block=index):
                src = self.blocks[MAPFILE][index - 1]
                layers = {src.split()[2], *re.findall(r"(\w+)\(", src)}
                prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(layers), 1))
                self.check(prefix + src)

    def check_cmp(self, src, mode, operand, directory, density):
        pattern = rf'PEX\s+CMP\s+MODE\s+(?P<mode>{mode}\s+{operand}\s+(?P<value>"[^"]+"))'
        expected = [(mode + " " + operand, "mode", "value", ast.StringLiteral)]
        if directory:
            pattern += r'\s+(?P<directory>DIRECTORY\s+(?P<path>"[^"]+"))'
            expected.append(("DIRECTORY", "directory", "path", ast.StringLiteral))
        if density:
            pattern += r"\s+(?P<density>DEFAULT_DENSITY\s+(?P<number>\d+\.\d+))"
            expected.append(("DEFAULT_DENSITY", "density", "number", ast.NumberLiteral))
        match = re.fullmatch(pattern, src, re.I)
        self.assertIsNotNone(match)
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, span(node), node.property_block), (CMP.split(), match.span(), None))
        for option, (kind, clause, field, cls) in zip(node.arguments, expected, strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, span(option)), (kind, match.span(clause)))
            value, = option.arguments
            self.assertIsInstance(value, cls)
            self.assertEqual(span(value), match.span(field))
            want = float(match[field]) if cls is ast.NumberLiteral else match[field][1:-1]
            self.assertTrue(value.value == want, "CMP operand spelling or value changed")

    def test_cmp_statements(self):
        for index, form in CMP_FORMS.items():
            with self.subTest(block=index):
                self.check_cmp(self.blocks[CMP][index - 1], *form)

    def test_cmp_single_line_adaptation(self):
        first, continuation = self.blocks[CMP][0].splitlines()
        self.check_cmp(first + " " + continuation, *CMP_FORMS[1])


class PexMapfileAndModeContracts(CrossParserChecks):
    def test_optional_calibreview(self):
        for field, flag in (('"Mixed Case"', False), ('"CALIBREVIEW"', True),
                            ("CalibreView.Mix", True), ("$ROOT/Mixed-case", False)):
            with self.subTest(quoted=field.startswith('"'), calibreview=flag):
                src = MAPFILE + "\n " + field + ("\n calibreview" if flag else "")
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, span(node)), (MAPFILE.split(), (0, len(src))))
                name, *options = node.arguments
                self.assertEqual(span(name), site(src, field))
                if field.startswith('"'):
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, field[1:-1])
                else:
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual(name.name, field)
                self.assertEqual(len(options), int(flag))
                if flag:
                    option, = options
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.arguments, span(option)),
                                     ("CALIBREVIEW", [], site(src, "calibreview")))

    def test_multiline_mode_and_compact_paths(self):
        src = (CMP + "\n vCmp\n suffix Suffix.Mix\n directory\n $ROOT/Sub-Dir"
               "\n default_density\n +.25\nLAYER Next 8")
        self.check(src)
        tree, _ = self.trees(src)
        node, layer = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, span(node)), (CMP.split(), (0, src.index("\nLAYER"))))
        self.assertIsInstance(layer, ast.LayerDef)
        self.assertEqual((layer.name, span(layer)), ("NEXT", site(src, "LAYER Next 8")))
        fields = (
            ("VCMP SUFFIX", "vCmp\n suffix Suffix.Mix", "Suffix.Mix"),
            ("DIRECTORY", "directory\n $ROOT/Sub-Dir", "$ROOT/Sub-Dir"),
            ("DEFAULT_DENSITY", "default_density\n +.25", "+.25"),
        )
        for option, (kind, text, token) in zip(node.arguments, fields, strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, span(option)), (kind, site(src, text)))
            value, = option.arguments
            self.assertEqual(span(value), site(src, token))
            if kind == "DEFAULT_DENSITY":
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, 0.25)
            else:
                self.assertIsInstance(value, ast.TraceName)
                self.assertEqual(value.name, token)

    def test_option_words_can_start_definitions(self):
        for statement, definition in (
            (MAPFILE + ' "a"', "CALIBREVIEW = COPY M"),
            (CMP + ' CMPA SUFFIX "b"', "DIRECTORY = COPY M"),
            (CMP + ' VCMP SUFFIX "c"', "DEFAULT_DENSITY { COPY M }"),
        ):
            with self.subTest(keyword=definition.split()[0]):
                src = "LAYER M 1\n" + statement + "\n" + definition
                self.check(src)
                tree, _ = self.trees(src)
                _, node, following = tree.statements
                self.assertEqual(span(node), site(src, statement))
                self.assertEqual(span(following), site(src, definition))
                self.assertEqual(len(node.arguments), 1)

    def test_missing_operands(self):
        for text in (MAPFILE, CMP, CMP + " VCMP", CMP + " CMPA SUFFIX",
                     CMP + ' CMPA SUFFIX "data" DIRECTORY', CMP + ' VCMP SUFFIX "data" DEFAULT_DENSITY'):
            with self.subTest(length=len(text)):
                self.check(text, "validation.parse_error", "")

    def test_syntax_errors_retain_following_layer(self):
        cases = (
            (MAPFILE, "LAYER"),
            (MAPFILE + " CALIBREVIEW", "CALIBREVIEW"),
            (MAPFILE + ' "mapping" CALIBREVIEW CALIBREVIEW', "CALIBREVIEW"),
            (MAPFILE + ' "mapping" "extra"', '"extra"'),
            (MAPFILE + ' "mapping" [ A = 5 ]', "["),
            (CMP, "LAYER"),
            (CMP + ' UNKNOWN SUFFIX "data"', "UNKNOWN"),
            (CMP + ' VCMP FILENAME "data"', "FILENAME"),
            (CMP + ' PRAESAGUS SUFFIX "data"', "SUFFIX"),
            (CMP + " VCMP SUFFIX S\nCMPA SUFFIX T", "CMPA"),
            (CMP + ' CMPA SUFFIX "data" DIRECTORY', "LAYER"),
            (CMP + ' CMPA SUFFIX "data" DIRECTORY\nDIRECTORY "bad"', "DIRECTORY"),
            (CMP + " CMPA SUFFIX S\nDIRECTORY X\nDIRECTORY Y", "DIRECTORY"),
            (CMP + ' VCMP SUFFIX "data" DEFAULT_DENSITY 0.25 DIRECTORY "bad"', "DIRECTORY"),
            (CMP + " VCMP SUFFIX S\nDEFAULT_DENSITY 0.1\nDEFAULT_DENSITY 0.9", "DEFAULT_DENSITY"),
            (CMP + ' VCMP SUFFIX "data" DEFAULT_DENSITY "bad"', '"bad"'),
            (CMP + ' VCMP SUFFIX "data" DEFAULT_DENSITY 0.25 + 0.5', "+"),
            (CMP + " VCMP SUFFIX S\nDEFAULT_DENSITY 0.1 && 1", "&&"),
        )
        for index, (statement, error) in enumerate(cases):
            with self.subTest(case=index):
                src = statement + "\nLAYER Next 8"
                self.check(src, "validation.parse_error", error)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in errors], ["parser.parse_error"])
                bad, layer = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertIsInstance(layer, ast.LayerDef)
                self.assertEqual((layer.name, span(layer)), ("NEXT", site(src, "LAYER Next 8")))

    def test_empty_names(self):
        for prefix in (MAPFILE, CMP + " VCMP SUFFIX", CMP + " PRAESAGUS FILENAME",
                       CMP + ' CMPA SUFFIX "data" DIRECTORY'):
            with self.subTest(length=len(prefix)):
                self.check(prefix + ' ""', "semantic.directive.invalid_value", '""')

    def test_density_bounds(self):
        head = CMP + ' VCMP SUFFIX "data" DEFAULT_DENSITY '
        for value in ("0", "0.25", "1"):
            with self.subTest(value=value):
                self.check(head + value)
                self.trees(head + value)
        for value in ("-0.1", "1.1"):
            with self.subTest(value=value):
                self.check(head + value, "semantic.directive.invalid_value", value)
                self.trees(head + value)
        for mode in ("CMPA SUFFIX", "PRAESAGUS FILENAME"):
            with self.subTest(mode=mode):
                tail = "DEFAULT_DENSITY 0.5"
                self.check(CMP + " " + mode + ' "data" ' + tail, "semantic.directive.argument_shape", tail)
