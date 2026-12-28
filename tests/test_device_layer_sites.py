"""DEVICE layer references keep their lexical sites without changing the AST."""

import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from svrf_parser import ast, validate_svrf
from tests.parser_checks import CrossParserChecks


class DeviceLayerSites(CrossParserChecks):
    def test_pin_layer_not_pin_id(self):
        src = "LAYER PLUM 11\nDEVICE KITE PLUM PLUM(THORN) THORN(PLUME)\n"
        self.check(src, "semantic.device.unknown_pin_layer", "THORN")
        self.check(src, "semantic.device.unknown_pin_layer", "THORN", strict=False, severity="warning")

    def test_repeated_unknown_pins(self):
        src = "LAYER PLUM 11\nDEVICE KITE PLUM REED(EAST) PLUM(CREST) REED(WEST)\n"
        self.check_diagnostics(src, [
            ("semantic.device.unknown_pin_layer", "error", *m.span())
            for m in re.finditer("REED", src)
        ])

    def test_seed_auxiliary_and_option_layers(self):
        src = (
            "LAYER PLUM 11\n"
            "DEVICE KITE BRAMBLE PLUM(PEAK) <PLUM> <FERN>\n"
            "  TEXT MODEL LAYER ORCHID\n"
            "  TEXT PROPERTY LAYER PLUM MOSS\n"
            "  TEXT PROPERTY LAYER LICHEN\n"
            '  SIGNATURE "sprout" PLUM IVY CLOVER\n'
        )
        expected = [
            ("seed", "BRAMBLE"), ("aux", "<FERN>"), ("text", "ORCHID"),
            ("text", "MOSS"), ("text", "LICHEN"), ("signature", "IVY"), ("signature", "CLOVER"),
        ]
        self.check_diagnostics(src, [
            (f"semantic.device.unknown_{kind}_layer", "error", src.index(token), src.index(token) + len(token))
            for kind, token in expected
        ])

    def test_declared_and_derived_layers(self):
        self.check(
            "LAYER PLUM 11\n"
            "TWIG = COPY PLUM\n"
            "DEVICE KITE TWIG PLUM(TIP) TWIG(ROOTLET) <PLUM>\n"
            "  TEXT MODEL LAYER PLUM TEXT PROPERTY LAYER TWIG PLUM SIGNATURE ? TWIG\n"
        )

    def test_macro_parameter_and_device_macro_argument(self):
        self.check(
            "DMACRO GRAFT CANE { DEVICE KITE CANE CANE(TIP) <CANE> }\n"
            "LAYER PLUM 11\nCMACRO GRAFT PLUM\n"
        )
        self.check(
            "DMACRO SPROUT STEM { LOCALBUD = COPY STEM }\n"
            "LAYER PLUM 11\n"
            "DEVICE KITE PLUM PLUM(TIP) <PETAL> CMACRO SPROUT PETAL\n"
        )

    def test_layer_in_same_branch(self):
        self.check(
            "#IFDEF BLOOM\nLAYER PLUM 11\n"
            "DEVICE KITE PLUM PLUM(TIP) <PLUM>\n#ENDIF\n"
        )

    def test_conditional_reference_points_to_pin(self):
        src = "LAYER PLUM 11\n#IFDEF BLOOM\nLAYER LILY 12\n#ENDIF\nDEVICE KITE PLUM LILY(TIP)\n"
        self.check(src, "semantic.reference.conditional", "LILY")

    def test_sites_are_private_and_fall_back_after_edits(self):
        src = (
            "DEVICE KITE FIR ELM(TIP) <PINE> TEXT MODEL LAYER OAK "
            "TEXT PROPERTY LAYER ASH SIGNATURE ? BIRCH\n"
        )
        tree, roots = self.trees(src)
        device = tree.statements[0]
        manual = ast.Device(
            device_name="KITE", seed_layer="FIR", pins=[("ELM", "TIP")], aux_layers=["PINE"],
            text_model_layer="OAK", text_property_layers=["ASH"], signature=(None, ["BIRCH"]),
        )
        self.assertEqual(device.to_dict(False), manual.to_dict(False))
        for root in roots:
            node = root["statements"][0]
            self.assertNotIn("_layer_sites", node)
            self.assertNotIn("layer_sites", node)

        fields = {
            "seed_layer": "FIR", "pins": "ELM", "aux_layers": "<PINE>",
            "text_model_layer": "OAK", "text_property_layers": "ASH", "signature": "BIRCH",
        }
        for field, token in fields.items():
            site = device.layer_site(field)
            self.assertIsInstance(site, ast.LayerRef)
            self.assertEqual(site.source_text, token)
            self.assertEqual((site.start_offset, site.end_offset), (src.index(token), src.index(token) + len(token)))
            self.assertIs(manual.layer_site(field), manual)

        pin_site = device.layer_site("pins")
        device.pins[0] = ("ELM", "BUD")
        self.assertIs(device.layer_site("pins"), pin_site)
        device.seed_layer = "WILLOW"
        device.pins[0] = ("WILLOW", "TIP")
        device.aux_layers.clear()
        device.text_model_layer = None
        device.text_property_layers[0] = "WILLOW"
        device.signature = ("bud", ["WILLOW"])
        for field in fields:
            self.assertIs(device.layer_site(field), device)

    def test_layer_in_included_continuation(self):
        src = 'LAYER PLUM 11\nDEVICE KITE PLUM PLUM(TIP)\nINCLUDE "twig.inc"\n'
        fragment = "  <PLUM>\r\n  TEXT PROPERTY LAYER PLUM AZALEA\r\n"
        start = fragment.index("AZALEA")
        expected = ("semantic.device.unknown_text_layer", "error", "twig.inc", start, start + len("AZALEA"))
        with TemporaryDirectory() as tmp:
            child = Path(tmp) / "twig.inc"
            child.write_bytes(fragment.encode())
            result = validate_svrf(src, strict=True, run_directory=tmp)
            self.assertEqual([
                (d.code, d.severity, Path(d.filename).name, d.start_offset, d.end_offset)
                for d in result.diagnostics
            ], [expected])
            site = result.program.statements[-1].layer_site("text_property_layers", 1)
            self.assertEqual((Path(site.filename), site.source_text), (child, "AZALEA"))
            if os.getenv("SVRF_NATIVE_EXE"):
                data = json.loads(self.native(src, "--strict", "--validate", "--origins", "--diagnostics",
                                              "--run-directory", tmp, rc=1))
                self.assertEqual([
                    (d["code"], d["severity"], Path(d["filename"]).name, d["start_offset"], d["end_offset"])
                    for d in data
                ], [expected])
