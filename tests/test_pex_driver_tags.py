"""Driver tag choices, command boundaries and mode compatibility."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX GENERATE DRIVER FILE TAG"
CONFLICT = "semantic.pex.driver_tags_peec"


class PexDriverTags(CrossParserChecks):
    def test_located_tags(self):
        tags = ["D", "s", "T", "c", "E", "neG", "Pos", "Drain", "sOuRce",
                "TeXt // split\r\n PoRt", "Collector", "emitter", "D"]
        src = " // wrap\r\n ".join([*HEAD.lower().split(), *tags])
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text), (HEAD.split(), src))
        for arg, spelling in zip(node.arguments, tags, strict=True):
            self.assertIsInstance(arg, ast.TraceName)
            self.assertEqual(arg.source_text, spelling)
            self.assertEqual(arg.name, spelling.replace(" // split\r\n ", " "))

    def test_following_statements(self):
        row = HEAD + " source text port"
        for tail in ("SOURCE PRIMARY Chip", "TEXT DEPTH ALL", "PORT DEPTH ALL", "TEXT label 1 2 3",
                     "source = COPY 1", "Text::Key = COPY 1", "Drain { COPY 1 }", "1 AND 2", "(1) AND 2"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_required_and_invalid_choices(self):
        for tail in ("", " SOURCE PRIMARY Chip", "\nDrain = COPY 1"):
            self.check(HEAD + tail, "semantic.directive.missing_argument", HEAD)
        self.check(HEAD + " e text s", "semantic.directive.invalid_value", "text")
        for bad in ("gate", "dr", "textport", "text", "port", "p", "n", "positive", "negative"):
            with self.subTest(bad=bad):
                src = HEAD + " e " + bad
                self.trees(src)
                self.check(src, "semantic.directive.invalid_value", bad)

    def test_malformed_tag_recovery(self):
        for tail, token in ((' "d"', '"d"'), (" 3", "3"), (" d , text port", ","),
                            (" d [ X = 4 ] source", "["), (" Bad::Layer", "Bad"), (" s::", "s")):
            with self.subTest(tail=tail):
                bad = HEAD + tail
                src = bad + "\nKeep = COPY 1"
                self.check(src, "validation.parse_error", token)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                roots = [tree.to_dict()]
                if os.getenv("SVRF_NATIVE_EXE"):
                    roots.append(json.loads(self.native(src, "--ast", "--spans")))
                for root in roots:
                    self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                     [("ErrorNode", (0, len(bad))), ("LayerAssignment", (len(bad)+1, len(src)))])

    def test_inductance_mode(self):
        row = HEAD + " t"
        mode = 'PEX INDUCTANCE MODE PEEC NETS "Coil"'
        self.check(row + "\nPEX INDUCTANCE MODE LOOP")
        self.check(mode + "\n" + row, CONFLICT, row)
        self.check(row + "\n" + mode, CONFLICT, row)
        branch = "#IFDEF UseMode\n" + mode
        self.check(branch + "\n#ELSE\n" + row + "\n#ENDIF")
        conditional = branch + "\n#ENDIF\n" + row
        self.check(conditional, CONFLICT, row, strict=False, severity="warning")
        self.check(conditional, CONFLICT, row)
