"""LAYER MAP field recovery and adjacent statements."""
import json
import os

from svrf_parser import parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class LayerMapRecoveryTests(CrossParserChecks):
    def test_missing_field_preserves_next_statement(self):
        for prefix in ("LAYER MAP", "LAYER MAP 6", "LAYER MAP 6 DATATYPE",
                       "LAYER MAP 6 DATATYPE >", "LAYER MAP 6 TEXTTYPE 2",
                       "LAYER MAP 6 TEXTTYPE 2 +"):
            for tail in ("PRECISION 100", "COPY 7", "8:Next { COPY 7 }"):
                src = prefix + " " + tail
                with self.subTest(src=src):
                    tree, notes = parse_with_diagnostics(src)
                    self.assertEqual(len(notes), 1)
                    error, following = tree.statements
                    self.assertEqual(type(error).__name__, "ErrorNode")
                    self.assertEqual(offsets(following.to_dict()), (len(prefix)+1, len(src)))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast"))
                        self.assertEqual(native["statements"][-1], following.to_dict(False))

    def test_signed_target_before_copy(self):
        for row, text in (("+6 DATATYPE >=1<4 +1048575", None),
                          ("6 TEXTTYPE==2 1048575 +65535", 65535)):
            src = "LAYER MAP " + row + " COPY 7"
            with self.subTest(src=src):
                _, trees = self.trees(src)
                for tree in trees:
                    mapping, operation = tree["statements"]
                    self.assertEqual((mapping["internal_num"], mapping["target_texttype"]),
                                     (1048575, text))
                    self.assertEqual(src[slice(*offsets(operation))], "COPY 7")
        self.check("LAYER MAP 6 DATATYPE 2 -1 COPY 7", "semantic.layer_map.target_range", "-1")
