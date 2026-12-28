"""Device statements from a local SVRF reference, not redistributed fixtures."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, chapter_blocks, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDevicePrograms(CrossParserChecks):
    def test_device_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, examples), = reference_pages(root, titles={"DEVICE"})
        for index in DECKS["DEVICE"]:
            with self.subTest(example=index):
                src = examples[index - 1]
                tree, _ = self.trees(src)
                device = tree.statements[0]
                self.assertIsInstance(device, ast.Device)
                self.assertEqual(len(device.pins), 4 if index == 8 else 2)
                self.assertEqual(bool(device.device_type), index in (2, 8))
                if index in (1, 2):
                    self.assertIsNotNone(device.text_model_layer)
                programs = list(re.finditer(r"\[([^\]]*)\]", src))
                self.assertEqual([p.span() for p in programs],
                                 [(b.start_offset, b.end_offset) for b in device.programs])
                for match, block in zip(programs, device.programs, strict=True):
                    declaration = re.search(r"(?im)^\s*PROPERTY\s+(.+)$", match[1])
                    self.assertEqual(block.properties, [name.strip().upper() for name in declaration[1].split(",")])
                    targets = re.findall(r"(?im)^\s*(\w+)\s*=", match[1])
                    self.assertEqual([n.name for n in block.body], [name.upper() for name in targets])
                if index == 8:
                    self.assertEqual(len(device.programs), 2)
                    layer, = device.annotation_layers
                    self.assertEqual(layer.source_text, re.search(r"<[^>]+>", src)[0])
                    self.assertEqual(len(tree.statements), 3)
                    self.assertIsInstance(tree.statements[1], ast.Directive)

    def test_property_language_sample(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        simple, numbered = chapter_blocks(root, "Sample Device Property Computation Program")
        simple_tree, _ = self.trees(simple)
        value, = simple_tree.statements[0].property_specification.values
        self.assertEqual(value.value, 0.5)
        # Remove display line numbers only after verifying the complete sequence.
        lines = numbered.splitlines()
        numbers = [int(line.split(maxsplit=1)[0]) for line in lines]
        self.assertEqual(numbers, list(range(1, len(lines) + 1)))
        src = re.sub(r"(?m)^[ \t]*\d+[ \t]{3}", "", numbered)
        tree, _ = self.trees(src)
        program = tree.statements[0].property_specification
        self.assertEqual(len(program.properties), 5)
        outer, inner = [n for n in program.walk() if isinstance(n, ast.IfExpr)]
        self.assertIs(outer.then_body[0], inner)
        self.assertEqual(len(inner.then_body), 1)
        self.assertEqual(len(inner.else_body), 1)
        self.assertIsInstance(program.body[-1].expression, ast.StringLiteral)

    def test_hidden_property_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        basic, annotated = chapter_blocks(root, "HIDDEN PROPERTY")
        for src in (basic, annotated):
            tree, _ = self.trees(src)
            dev = tree.statements[-1]
            layers = {dev.seed_layer, *dev.aux_layers, *(name for name, _ in dev.pins)}
            prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(layers), 1))
            if src == basic:
                self.check(prefix + src)
                continue
            labels = [n for n in dev.annotation_program.walk() if isinstance(n, ast.DfmPropertyLabel)]
            self.assertEqual([n.source_text for n in labels], ["AREA", "AREA", "PERIM", "PERIM"])
            # The example declares two hidden names but assigns two differently
            # spelled temporaries. Neither temporary is exported to the annotation.
            primary = dev.property_specification
            hidden, = [n for n in primary.body if isinstance(n, ast.PropertyDeclaration)]
            self.assertEqual(hidden.keyword, "HIDDEN PROPERTY")
            outputs = set(primary.properties + hidden.properties)
            locals_only = {n.name for n in primary.body if isinstance(n, ast.LayerAssignment)} - outputs
            self.assertEqual(len(locals_only), 2)
            references = [n for n in dev.annotation_program.walk() if isinstance(n, ast.LayerRef) and n.name in locals_only]
            self.assertEqual(len(references), 4)
            self.check_diagnostics(prefix + src, [
                ("semantic.reference.local_scope_only", "error", len(prefix) + n.start_offset, len(prefix) + n.end_offset)
                for n in references
            ])
