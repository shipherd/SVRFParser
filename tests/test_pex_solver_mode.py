"""Fieldsolver accuracy, selectors, statement ownership and configuration checks."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_solver_mode
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


MODE = "PEX FIELDSOLVER MODE"
SYNTAX = "validation.parse_error"
DUPLICATE = "semantic.pex.duplicate_solver_mode"
CONFLICT = "semantic.pex.solver_mode_conflict"


class PexSolverModeTests(CrossParserChecks):
    def test_wrapped_paths_and_options(self):
        self.assertEqual(pex_solver_mode.HEADS, {tuple(MODE.split())})
        gap = " // continued\r\n  "
        paths = ['"Core/SubUnit/Bus[7]?"', '"NetS"', '"Tile B/Leaf:Pin"']
        for mode, selector, flags in (
            ("200", "neTs", []), ("600", "NETS", ["sourceNames", "reCursive"]),
            ("mEmS", "exclude_nets", ["layoutNames", "TopLevel"]),
            ("600", "EXCLUDE_NETS", ["Recursive"]), ("MEMS", "NETS", ["SourceNames"]),
        ):
            with self.subTest(mode=mode, selector=selector, flags=flags):
                operands = [mode, selector, *flags, *paths]
                body = gap.join(["pex", "FieldSolver", "mode", *operands])
                src = "  " + body + "\n"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (MODE.split(), body))
                self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                start = src.index(mode)
                for field, raw in zip(node.arguments, operands, strict=True):
                    self.assertEqual((field.start_offset, field.end_offset), (start, start+len(raw)))
                    self.assertEqual(field.source_text, raw)
                    start += len(raw) + len(gap)
                    if raw.isdigit():
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual(field.value, int(raw))
                    elif raw in paths:
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual(field.value, raw[1:-1])
                    else:
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments), (raw.upper(), []))

    def test_net_and_layer_roles(self):
        src = MODE + ' 600 EXCLUDE_NETS RailA\nRailB "Spare?"'
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertEqual([type(arg) for arg in node.arguments[2:]], [ast.TraceName, ast.TraceName, ast.StringLiteral])
        self.assertEqual([arg.name for arg in node.arguments[2:4]], ["RailA", "RailB"])
        self.assertTrue(all(role == "literal" for role, _ in pex_solver_mode.fields(node)))
        body = MODE + ' mems Layers nets::Foil\n"Top Film"'
        tree, _ = self.trees(body)
        node, = tree.statements
        self.assertEqual([role for role, _ in pex_solver_mode.fields(node)], ["literal", "literal", "layer", "layer"])
        layer, quoted = node.arguments[2:]
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), ("NETS::FOIL", "nets::Foil"))
        self.assertIsInstance(quoted, ast.StringLiteral)
        self.assertEqual(quoted.value, "Top Film")
        self.check('LAYER nets::Foil 23\nLAYER "Top Film" 24\n' + body)
        self.check('LAYER nets::Foil 23\n' + body, "semantic.reference.undefined", '"Top Film"')

    def test_mode_is_not_always_a_head(self):
        for suffix in ("Mode = COPY 7", "MODE::Kept = COPY 3", "mOde { COPY 1 }"):
            src = "PEX FIELDSOLVER " + suffix
            tree, _ = self.trees(src)
            self.check(src)
            first, second = tree.statements
            self.assertEqual((first.keywords, first.source_text, second.source_text), (["PEX"], "PEX FIELDSOLVER", suffix))
        tree, _ = self.trees("PEX FIELDSOLVER Modeled 600")
        self.assertEqual(tree.statements[0].keywords, ["PEX"])

    def test_neighbors(self):
        for suffix in ("MEMS", '600 NETS "One"', '200 EXCLUDE_NETS RailA', '600 LAYERS Foil'):
            body = MODE + " " + suffix
            for tail in ("NETS = COPY 1", "LAYERS::Out = COPY 2", "RECURSIVE { COPY 4 }", '"Top" = COPY 2',
                         "LAYER Next 33", "1 AND 2", "AND 1 2", "(1 OR 2) AND 3", MODE + " 200"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (body, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(body), len(body+gap)))

    def test_missing_or_invalid_fields(self):
        for tail in ("", " 200 NETS", " MEMS EXCLUDE_NETS TOPLEVEL", " 600 LAYERS", " 600 NETS SOURCENAMES RECURSIVE"):
            self.check(MODE + tail, SYNTAX, "")
        for tail, site in (
            ("300", "300"), ("200.0", "200.0"), ("2e2", "2e2"), ('"MEMS"', '"MEMS"'),
            ("MEMS::x", "MEMS"), ("600 200", "200"), ("MEMS recursive", "recursive"),
            ("200 NETS Bare", "Bare"), ('200 NETS "n"::Tail', '"n"'), ('600 NETS "Bad', '"Bad'),
            ('MEMS NETS layoutnames sourcenames "x"', "sourcenames"),
            ('600 NETS toplevel recursive "x"', "recursive"), ('200 NETS recursive layoutnames "x"', "layoutnames"),
            ("200 EXCLUDE_NETS Rail?", "Rail?"), ('600 NETS "n" LAYERS Film', "LAYERS"),
            ('200 LAYERS Foil NETS "n"', "NETS"), ("600 LAYERS 77", "77"),
            ("600 LAYERS Plane::", "::"), ("MEMS LAYERS Route,Film", ","),
        ):
            with self.subTest(tail=tail):
                self.check(MODE + " " + tail, SYNTAX, site)
        for key in ("NETS", "EXCLUDE_NETS", "LAYERS"):
            self.check(MODE + " 600 " + key + ' ""', "semantic.directive.invalid_value", '""')

    def test_recovery_stops_before_following_statement(self):
        for suffix in ("", " 600 NETS", " 200 NETS LAYOUTNAMES\nSOURCENAMES \"Bad\"",
                       " MEMS LAYERS", " 600 EXCLUDE_NETS [ Bad = COPY 7 ]", " 200 LAYERS Film::"):
            body = MODE + suffix
            for gap in (("\n",) if body.endswith("::") else (" ", "\n")):
                tails = ("NETS = COPY 7", "LAYERS::Out = COPY 8", "MEMS { COPY 1 }", "LAYER Keep 9")
                if gap == "\n":
                    tails += ("Plane AND 2", '"Wire" OR 3')
                for tail in tails:
                    with self.subTest(suffix=suffix, gap=gap, tail=tail):
                        src = body + gap + tail
                        tree, errors = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in errors], ["parser.parse_error"])
                        roots = [tree.to_dict()]
                        if os.getenv("SVRF_NATIVE_EXE"):
                            roots.append(json.loads(self.native(src, "--ast", "--spans")))
                        for root in roots:
                            failed, kept = root["statements"]
                            self.assertEqual((failed["type"], offsets(failed)), ("ErrorNode", (0, len(body))))
                            self.assertEqual(offsets(kept), (len(body+gap), len(src)))

    def test_configuration_overlap(self):
        for a, b in (("200", "MEMS"), ("600 EXCLUDE_NETS Low", "200 EXCLUDE_NETS High")):
            first, second = MODE + " " + a, MODE + " " + b
            self.check(first + "\n" + second, DUPLICATE, second)
            self.check("#IFDEF A\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
            self.check("#IFDEF A\n" + first + "\n#ENDIF\n" + second, DUPLICATE, second,
                       strict=False, severity="warning")
        row = MODE + ' 600 NETS "Tile"'
        self.check(row + "\n" + MODE + ' mems NETS LAYOUTNAMES TOPLEVEL "tile"', CONFLICT, '"tile"',
                   strict=False, severity="warning")
        for selector in ("600 NETS", "200 NETS RECURSIVE", "MEMS NETS SOURCENAMES", "200 EXCLUDE_NETS"):
            self.check(row + "\n" + MODE + " " + selector + ' "Tile"')
