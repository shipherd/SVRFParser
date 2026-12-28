"""Attached XCELL selectors in the precedence examples."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "PEX XCELL "


class PexXcellWildcards(CrossParserChecks):
    def test_selector_and_modes(self):
        modes = ("iDeal", "Primitive IDEAL", "pcDef", "PCDEF intrinsic")
        for gap in (" ", " // wrap\r\n"):
            rows = [HEAD + f"Tile{i}*" + gap + mode for i, mode in enumerate(modes)]
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            for i, (node, row, mode) in enumerate(zip(tree.statements, rows, modes, strict=True)):
                self.assertEqual(node.source_text, row)
                cell, *options = node.arguments
                self.assertIsInstance(cell, ast.TraceName)
                name = f"Tile{i}*"
                start = src.index(name)
                self.assertEqual((cell.name, cell.start_offset, cell.end_offset),
                                 (name, start, start + len(name)))
                self.assertEqual([o.kind for o in options], mode.upper().split())
                self.assertEqual([o.source_text for o in options], mode.split())

    def test_bad_selectors(self):
        for body, site in (
            ("Tile*", "*"), ("* IDEAL", "*"), ("Tile * IDEAL", "*"), ("Tile** IDEAL", "*"),
            ("Tile*IDEAL", "*"), ("Tile*Other IDEAL", "*"), ("Tile?* IDEAL", "*"),
            ('"Tile"* IDEAL', "*"), ("Tile/* gap */* IDEAL", "*"),
            ("42* IDEAL", "*"), ("Bank::Tile* PCDEF", "*"), ("LIST Tile* IDEAL", "*"),
            ("Tile PCDEF DEVICELAYER Seed* IDEAL", "*"), ("Tile* NOBLOCK", "*"),
            ("Tile* PRIMITIVE", ""), ("Tile PRIMITIVE IDEAL", "IDEAL"),
            ("Tile* PCDEF IDEAL", "IDEAL"), ("Tile* PCDEF INTRINSIC INTRINSIC", "INTRINSIC"),
            ("Tile* PRIMITIVE IDEAL IDEAL", "IDEAL"),
        ):
            with self.subTest(body=body):
                src = HEAD + body
                start = src.index("**") if "**" in body else src.rindex(site)
                self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])

    def test_statement_boundaries(self):
        for gap in (" ", "\n"):
            for following in ("IDEAL = COPY 1", "INTRINSIC { COPY 2 }", HEAD + "NextTile IDEAL"):
                row = HEAD + "Tile* PCDEF"
                tree, _ = self.trees(row + gap + following)
                self.assertEqual([s.source_text for s in tree.statements], [row, following])
                bad = HEAD + "Tile* PRIMITIVE"
                src = bad + gap + following
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                self.assertIsInstance(tree.statements[0], ast.ErrorNode)
                self.assertEqual([s.source_text for s in tree.statements], [bad, following])
                self.check(src, "validation.parse_error", following.split()[0])
