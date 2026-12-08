import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class DatabaseTests(unittest.TestCase):
    def checked(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree.statements

    def test_wrapped_fields_and_literal_metadata(self):
        for sep in (" ", "\n"):
            src = sep.join(("DFM DATABASE", "DIRECTORY", "${DbRoot}/Mixed/Db", "OVERWRITE", "REVISIONS",
                            "[", "CONNECT", "DEVICES", "LAD", "PINLOC", "ORIGINAL", "ANALYZE", "MEASURE",
                            "PROPERTY", "DENSITY", "]", "ANNOTATE", "[", "Mixed.Key", "=", '"First Value"', "]",
                            "ANNOTATE", "[", '"Mixed.Key"', "=", '""', "]"))
            stmt, = self.checked(src)
            parent, path, overwrite, revisions, group, first, second = stmt.arguments
            self.assertEqual(stmt.keywords, ["DFM", "DATABASE"])
            self.assertEqual((parent, path.value, path.source_text, overwrite, revisions),
                             ("DIRECTORY", "${DbRoot}/Mixed/Db", "${DbRoot}/Mixed/Db", "OVERWRITE", "REVISIONS"))
            self.assertIsInstance(group, ast.DatabaseSelection)
            self.assertEqual([o.kind for o in group.options],
                             ["CONNECT","DEVICES","PINLOC","ORIGINAL","ANALYZE","MEASURE","PROPERTY","DENSITY"])
            devices = group.options[1]
            self.assertEqual((devices.source_text, devices.arguments[0].source_text), ("DEVICES"+sep+"LAD", "LAD"))
            self.assertIsInstance(first, ast.DatabaseAnnotation)
            self.assertEqual([(a.name.value, a.value.value) for a in (first, second)],
                             [("Mixed.Key", "First Value"), ("Mixed.Key", "")])
            self.assertEqual((first.name.source_text, second.name.source_text), ("Mixed.Key", '"Mixed.Key"'))
            self.assertEqual((first.value.source_text, second.value.source_text), ('"First Value"', '""'))
            self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)

    def test_boundaries_and_filenames_that_start_with_an_option(self):
        for filename in ("Directory/Db", "Overwrite.db", '"REVISIONS"', '"D with spaces"'):
            stmt, assign, rule = self.checked("DFM DATABASE "+filename+"\nANNOTATE = X\nOVERWRITE:After { COPY X }")
            path, = stmt.arguments
            self.assertEqual((path.value, assign.name, rule.name), (filename.strip('"'), "ANNOTATE", "OVERWRITE:AFTER"))
        stmt, op = self.checked('DFM DATABASE "D"\nANNOTATE AND Other')
        self.assertEqual((len(stmt.arguments), op.op, op.left.name), (1, "AND", "ANNOTATE"))
        macro, = self.checked('DMACRO Run { DFM DATABASE D ANNOTATE [K = "v"]\nCOPY L }')
        self.assertEqual((macro.body[0].arguments[-1].name.value, macro.body[1].op), ("K", "COPY"))

    def test_selector_conflicts_and_exceptions(self):
        for selector in ("ALL LAD NOCONNECT", "NOCONNECT ALL", "PINLOC", "DEVICES LAD"):
            src = f"DFM DATABASE Out [{selector}]"
            self.checked(src)
            self.assertFalse(validate_svrf(src, strict=True).diagnostics)
        for fields, site in (("CONNECT NOCONNECT","NOCONNECT"), ("NOCONNECT CONNECT","CONNECT"),
                             ("CONNECT CONNECT","CONNECT"), ("NOCONNECT PINLOC","PINLOC")):
            src = f"DFM DATABASE Out [{fields}]"
            for strict in (False, True):
                ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                self.assertEqual([(d.code,d.severity,d.start_offset,d.end_offset) for d in ds],
                                 [("semantic.database.selector","error",src.rindex(site),src.rindex(site)+len(site))])

    def test_invalid_syntax_preserves_the_next_declaration(self):
        for tail in ("", "OVERWRITE", "D REVISIONS", "D [LAD]", "D [BADSELECTOR]", "D [CONNECT", "D [] [ALL]",
                     "D ANNOTATE", "D ANNOTATE [", 'D ANNOTATE [= "v"]', 'D ANNOTATE [key "v"]',
                     "D ANNOTATE [key = bare]", 'D ANNOTATE [key = "v"', 'D ANNOTATE [key = "v"] OVERWRITE'):
            with self.subTest(tail=tail):
                src = "DFM DATABASE "+tail+"\nNEXT = X"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[-1].name, "NEXT")
                if "ANNOTATE" in tail:
                    self.assertEqual(len(tree.statements), 2)
        tree, ds = parse_with_diagnostics('DFM DATABASE D ANNOTATE [\nNEXT = "Layer"\nAFTER = X')
        self.assertTrue(ds)
        self.assertEqual([n.name for n in tree.statements[1:]], ["NEXT", "AFTER"])
