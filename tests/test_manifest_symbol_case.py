"""Practical policy folds ASCII letters without merging quoted lookalikes."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from svrf_parser import validate_svrf
from svrf_parser.diagnostic_postprocess import unresolved_diagnostic_key
from tests.parser_checks import CrossParserChecks


USES = 'R {\n COPY "M\u0131ssing"\n COPY "MISSING"\n COPY "m\u0131SSING"\n COPY "missing"\n}\n'
UNDEFINED = "semantic.reference.undefined"
CONDITIONAL = "semantic.reference.conditional"


class ManifestSymbolCaseTests(CrossParserChecks):
    def test_layer_declarations_match_only_ascii_case_variants(self):
        for name, other in (("M\u0131ssing", "MISSING"), ("Stra\u00dfe", "STRASSE")):
            with self.subTest(name=name):
                prefix = f'LAYER "{name}" 1\n'
                self.check(prefix + f'LAYER {other} 2')
                self.check(prefix + f'Y = COPY {other}', UNDEFINED, other)
                self.check(prefix + f'CONNECT {other}', "semantic.connect.unknown_layer", other)
                self.check(prefix + f'LAYER Alias {other}', "semantic.layer.member", other)
                self.check(prefix + f'LAYER Alias "{name.lower()}"\nY = COPY Alias')
                self.check(f'LAYER {other} 3\nY = COPY "{name}"', UNDEFINED, f'"{name}"')

    def check_practical(self, source, expected, manifest=None):
        result = validate_svrf(source, unresolved_policy="practical", follow_includes=False,
                               symbol_manifest=manifest)
        self.assertTrue(result.valid)
        self.assertEqual([(d.code, d.line, (d.metadata or {}).get("occurrence_count", 1))
                          for d in result.diagnostics], expected)
        if os.getenv("SVRF_NATIVE_EXE"):
            flags = ["--practical", "--no-includes", "--diagnostics"]
            if manifest is not None:
                tmp = TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                path = Path(tmp.name) / "manifest.json"
                path.write_text(json.dumps(manifest), encoding="utf-8")
                flags.extend(["--manifest", str(path)])
            native = json.loads(self.native(source, *flags))
            self.assertEqual([(d["code"], d["line"], d.get("occurrence_count", 1))
                              for d in native], expected)
        return result.policy_summary

    def test_unresolved_keeps_first_use_per_ascii_key(self):
        summary = self.check_practical(USES, [(UNDEFINED, 2, 1), (UNDEFINED, 3, 1)])
        self.assertEqual((summary.raw_unresolved_count, summary.deduped_unresolved_count), (4, 2))

    def test_conditional_counts_are_separate(self):
        guards = ('#IFDEF ENABLE\n#IFDEF SWITCH\nLAYER "M\u0131ssing" 1\n'
                  '#ELSE\nLAYER MISSING 2\n#ENDIF\n#ENDIF\n')
        self.check_practical(guards + USES, [(CONDITIONAL, 9, 2), (CONDITIONAL, 10, 2)])

    def test_manifest_suppresses_only_the_matching_spelling(self):
        for symbol, key, remaining in (("missing", "MISSING", 2), ("m\u0131ssing", "M\u0131SSING", 3)):
            with self.subTest(symbol=symbol):
                summary = self.check_practical(USES, [(UNDEFINED, remaining, 1)],
                                               {"external_symbols": [symbol]})
                self.assertEqual(summary.manifest_resolved_symbols, (key,))
                self.assertEqual((summary.manifest_resolved_count, summary.remaining_unresolved_count), (1, 1))

    def test_file_rules_and_dedup_keys_keep_the_source_filename(self):
        manifest = {"rules": [{"file_globs": ["first"], "layer_like_symbols": ["missing"]}]}
        for filename, lines in (("first", [2]), ("second", [2, 3])):
            with self.subTest(filename=filename):
                result = validate_svrf(USES, filename=filename, follow_includes=False, classify_external=False,
                                       unresolved_policy="practical", symbol_manifest=manifest)
                self.assertEqual([d.line for d in result.diagnostics], lines)
                self.assertEqual(unresolved_diagnostic_key(result.diagnostics[0]),
                                 (filename, "M\u0131SSING", UNDEFINED))
