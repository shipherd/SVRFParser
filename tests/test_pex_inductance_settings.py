"""Inductance settings: option ownership, names, references and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


FILTER = "PEX INDUCTANCE FILTER"
DRIVER = "PEX INDUCTANCE DRIVER FILE"
EXTRACT = "PEX INDUCTANCE EXTRACT LAYERS"
LAYERS = "LAYER TrackLo 81\nLAYER TrackHi 82\n"
DUPLICATE = "semantic.pex.duplicate_inductance_layers"


class PexInductanceSettingsTests(CrossParserChecks):
    def test_modes_and_adjacent_heads(self):
        for mode in ("aPpRoX", "OfF", "FiLe", "eXclusive"):
            with self.subTest(mode=mode):
                body = "pex\n Inductance fIlTer // mode\r\n " + mode
                tail = "PEX INDUCTANCE DRIVER SUMMARY ON"
                src = "  " + body + " " + tail
                tree, _ = self.trees(src)
                self.check(src)
                node, following = tree.statements
                self.assertEqual((node.keywords, node.source_text), (FILTER.split(), body))
                option, = node.arguments
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.arguments, option.source_text), (mode.upper(), [], mode))
                self.assertEqual(following.source_text, tail)

    def test_tags_are_literals(self):
        fields = ["CustomPin", "sOurCe", "TeXt\n pOrT", "c", "TAG::Xy", 'lib:"Input A"', '"OFF"']
        tags = "TaG\n " + " ".join(fields)
        src = FILTER + " file // selectors\n " + tags + ' SOURCE PATH "Block.spi"'
        tree, _ = self.trees(src)
        self.check(src)
        node, following = tree.statements
        file, option = node.arguments
        self.assertEqual((file.kind, file.source_text), ("FILE", "file"))
        self.assertEqual((option.kind, option.source_text), ("TAG", tags))
        for raw, value in zip(fields, option.arguments, strict=True):
            self.assertEqual(value.source_text, raw)
            if raw.startswith('"'):
                self.assertIsInstance(value, ast.StringLiteral)
                self.assertEqual(value.value, raw[1:-1])
            else:
                self.assertIsInstance(value, ast.TraceName)
                self.assertEqual(value.name, raw.replace("\n", ""))
        self.assertEqual(following.keywords, ["SOURCE", "PATH"])

    def test_driver_paths(self):
        for raw in ('"Case Mix.data"', "Layer/Block-2.io", "Net::Ports", "$RUN/Inputs.Rx", "../Test.A"):
            with self.subTest(raw=raw):
                prefix = "pex Inductance\nDriver fIle // input\n "
                src = prefix + raw
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.keywords, DRIVER.split())
                field, = node.arguments
                self.assertEqual((field.start_offset, field.end_offset), (len(prefix), len(src)))
                if raw.startswith('"'):
                    self.assertIsInstance(field, ast.StringLiteral)
                    self.assertEqual(field.value, raw[1:-1])
                else:
                    self.assertIsInstance(field, ast.TraceName)
                    self.assertEqual(field.name, raw)

    def test_named_layers(self):
        fields = [('tRackLo', 'TRACKLO'), ('"TrackHi"', 'TrackHi'), ('layer::Leaf', 'LAYER::LEAF'),
                  ('chip:7', 'CHIP:7'), ('ns::"Top Face"', 'NS::Top Face')]
        body = "pex inductance Extract\n layers " + " // next\n ".join(raw for raw, _ in fields)
        src = body + '\n' + LAYERS + 'LAYER layer::Leaf 11\nLAYER chip:7 12\nLAYER ns::"Top Face" 13'
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[0]
        self.assertEqual((node.keywords, node.source_text), (EXTRACT.split(), body))
        for (raw, name), arg in zip(fields, node.arguments, strict=True):
            self.assertEqual(arg.source_text, raw)
            self.assertIsInstance(arg, ast.StringLiteral if raw.startswith('"') else ast.LayerRef)
            self.assertEqual(arg.value if raw.startswith('"') else arg.name, name)
        for raw in ('"Unbound Face"', 'lib::Unknown'):
            self.check(EXTRACT + " " + raw, "semantic.reference.undefined", raw)
            self.check(EXTRACT + " " + raw, "semantic.reference.undefined", raw, strict=False, severity="warning")

    def test_statement_boundaries(self):
        for body in (FILTER + " FiLe", FILTER + " file tag PinZ", DRIVER + " In.dat", EXTRACT + " TrackLo"):
            for tail in ("TAG = COPY TrackHi", "tag:: Keep = COPY TrackLo", "FILE::Keep { COPY TrackLo }", "TrackLo AND TrackHi",
                         "LAYER Signal 93", "PEX INDUCTANCE RETURNPATH NONE"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        src = LAYERS + body + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (body, tail))

    def test_missing_and_empty_fields(self):
        for command in (FILTER, EXTRACT, DRIVER):
            for tail in ("", " FILE = COPY TrackLo", "\nLAYER Other 88", "\nTrackLo AND TrackHi"):
                with self.subTest(command=command, tail=tail):
                    src = LAYERS + command + tail
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[2].arguments, [])
                    self.assertEqual(len(tree.statements), 3 + bool(tail))
                    self.check(src, "semantic.directive.missing_argument", command)
        for prefix in (DRIVER, EXTRACT, FILTER + " file tag PinZ"):
            self.check(prefix + ' ""', "semantic.directive.invalid_value", '""')

    def test_malformed_fields_recover(self):
        for bad, token in (
            (FILTER + ' "OFF"', '"OFF"'), (FILTER + " FILE::flag", "FILE"),
            (FILTER + " unknown", "unknown"), (FILTER + " OFF APPROX", "APPROX"),
            (FILTER + " EXCLUSIVE\n TAG PinZ", "TAG"), (FILTER + " FILE Extra", "Extra"),
            (FILTER + " FILE TAG", None), (FILTER + " FILE TAG PinZ\nTAG PinY", "TAG"),
            (FILTER + " FILE TAG 9", "9"), (FILTER + " FILE TAG a::", "::"),
            (DRIVER + ' "Input.Data"\n Other', "Other"), (DRIVER + " [ A = 4\n B = 9 ]", "["),
            (EXTRACT + " TrackLo, TrackHi", ","), (EXTRACT + " 12", "12"),
            (EXTRACT + " TrackLo\n Bad::", "::"), (EXTRACT + " (TrackHi)", "("),
        ):
            gap = "\n" if bad.endswith("::") else " "
            for tail in (gap + "Keep = COPY TrackLo", "\nKeep { COPY TrackHi }"):
                with self.subTest(bad=bad, tail=tail):
                    src = bad + tail
                    self.check(src, "validation.parse_error", token or "Keep")
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    roots = {"Python": tree.to_dict()}
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots["C"] = json.loads(self.native(src, "--ast", "--spans"))
                    kept = "LayerAssignment" if "=" in tail else "RuleCheckBlock"
                    expected = [("ErrorNode", (0, len(bad))), (kept, (len(bad)+1, len(src)))]
                    for parser, root in roots.items():
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]], expected, parser)

    def test_one_layer_selection_per_configuration(self):
        first = EXTRACT + " TrackHi TrackLo"
        second = EXTRACT + " TrackLo"
        self.check(LAYERS + first + "\n" + second, DUPLICATE, second)
        self.check(LAYERS + "#IFDEF Choice\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        conditional = LAYERS + "#IFDEF Choice\n" + first + "\n#ENDIF\n" + second
        self.check(conditional, DUPLICATE, second, strict=False, severity="warning")
        self.check(conditional, DUPLICATE, second)
