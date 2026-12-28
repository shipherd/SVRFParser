"""Directory and flag boundaries for MASK SVDB DIRECTORY."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "MASK SVDB DIRECTORY"


class SvdbEdges(CrossParserChecks):
    def test_paths_and_wrapped_options(self):
        for path in ('"BY GATE"', "'Query'", "QUERY", "MASK-7", "Layer/Dir-7", "2/Db", "${ROOT}/Db", '"X$/Db"'):
            with self.subTest(path=path):
                row = HEAD + "\n" + path + " qUeRy ANNOTATE\nDevices BY // wrap\r\n Gate"
                self.check(row)
                node, = self.trees(row)[0].statements
                name, *flags = node.arguments
                self.assertEqual((name.value, name.source_text), (path.strip("\"'"), path))
                self.assertEqual([f.kind for f in flags], ["QUERY", "ANNOTATE DEVICES", "BY GATE"])

    def test_missing_variable_names(self):
        for path in ("$", "${}", '"Dir/$/Db"', '"${Open"'):
            with self.subTest(path=path):
                self.check(HEAD + " " + path + " QUERY", "semantic.directive.invalid_value", path)

    def test_following_statements(self):
        for suffix in ("", ' "Dir A"', " Db QUERY"):
            row = HEAD + suffix
            for tail in ("COPY 1", "AND 1 2", "NOT INSIDE 1 2", "AREA 1 > 0", "WITH WIDTH 1 > 0",
                         "1 AND 2", "(1 OR 2) AND 1", "1 COPY", "1 SIZE BY 2", "1 WITH WIDTH > 0",
                         'NET 1 "N"', '1 NET "N"', "BY = COPY 1", "QUERY::X { COPY 1 }", HEAD + " Db2 CCI"):
                with self.subTest(row=row, tail=tail):
                    src = row + " " + tail
                    first, kept = self.trees(src)[0].statements
                    self.assertEqual((first.source_text, kept.source_text), (row, tail))
                    self.check_diagnostics(src, [] if suffix else [
                        ("semantic.directive.missing_argument", "error", 0, len(HEAD))])

    def test_flag_named_inputs(self):
        row = HEAD + " Db SI"
        for tail in ("QUERY AND 2", "CCI AND COPY 2", "XDB COPY", "QUERY AREA > 0", "QUERY = COPY 1"):
            with self.subTest(tail=tail):
                first, kept = self.trees(row + "\n" + tail)[0].statements
                self.assertEqual((first.source_text, kept.source_text), (row, tail))

    def test_recovery(self):
        tail = "LAYER Kept 7"
        for bad, site in (('"Open', '"Open'), ('Db "QUERY"', '"QUERY"'), ('Db BY "GATE"', '"GATE"'),
                          ('Db ANNOTATE "DEVICES"', '"DEVICES"'), ("Db QUERY-7", "QUERY"),
                          ("Db BY GATE-X", "GATE"), ("Db ANNOTATE", "LAYER"), ("Db BY", "LAYER"),
                          ("Db QUER", "QUER"), ("Db [ X = COPY 1 ]", "[")):
            with self.subTest(bad=bad):
                row = HEAD + " " + bad
                src = row + ("\n" if bad.startswith('"') else " ") + tail
                self.check(src, "validation.parse_error", site)
                pos = src.rindex(site)
                self.check_diagnostics(src, [("semantic.error_node", "error", 0, len(row)),
                                             ("parser.parse_error", "warning", pos, pos+len(site))], strict=False)
                error, kept = parse_with_diagnostics(src)[0].statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
