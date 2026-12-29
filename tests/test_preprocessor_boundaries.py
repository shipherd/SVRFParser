"""Branch ownership and recovery across the Python and native parsers."""

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


class PreprocessorBoundaryTests(CrossParserChecks):
    def test_duplicate_else_in_each_opener(self):
        cases = []
        for opener in ("#IFDEF F", "#IFNDEF F", '#IFDEF_EXP F "^v"'):
            for wrapper in ("{}", "DMACRO ExampleQ {{\n{}\n}}"):
                text = wrapper.format(opener + "\nLAYER WireQ 1\n#ELSE\nLAYER CapQ 2\n"
                                      "#else\nLAYER PinQ 3\n#ENDIF")
                i = text.index("#else")
                cases.append((text, [("validation.parse_error", "error", i, i + 5)]))
        check_matrix(self, cases, strict=True)

    def test_stray_closers_and_unknown_heads(self):
        cases = []
        for line in ("#ENDIF", "#ELSE", "#ENDCRYPT", "#IFDEFF F", "#unregistered A 1"):
            text = "LAYER RailQ 1\n" + line + "\nLAYER NextQ 2"
            i = text.index("#")
            cases.append((text, [("validation.parse_error", "error", i, i + len(line.split()[0]))]))
        check_matrix(self, cases, strict=True)

    def test_tolerant_mode_keeps_bad_delimiter_and_following_declaration(self):
        bad = "#IFDEF F\nLAYER WireQ 1\n#ELSE\nLAYER CapQ 2\n#else\nLAYER PinQ 3\n#ENDIF"
        i = bad.index("#else")
        self.check_diagnostics(bad, [
            ("parser.preprocessor.unexpected_terminator", "warning", i, i + 5),
            ("semantic.error_node", "error", i, i + 5),
        ], strict=False)
        tree, _ = parse_with_diagnostics(bad)
        arm = tree.statements[0].else_body
        self.assertEqual([type(n) for n in arm], [ast.LayerDef, ast.ErrorNode, ast.LayerDef])
        self.assertEqual(arm[1].skipped_text, "#else")
        self.assertIn("#else", SvrfPrinter().emit(tree))
        extension = "#CUSTOM Flag 1\nLAYER NextQ 2"
        self.check(extension, "parser.preprocessor.unknown", "#CUSTOM", strict=False, severity="warning")
        tree, _ = parse_with_diagnostics(extension)
        self.assertIsInstance(tree.statements[0], ast.Directive)
        self.assertIsInstance(tree.statements[1], ast.LayerDef)

    def test_nested_control_owns_its_terminators(self):
        src = ("#IFDEF A\nLAYER RailQ 1\n#ELSE\n#IFNDEF B\nLAYER CapQ 2\n"
               "#ELSE\n#DECRYPT\nLAYER PinQ 3\n#ENDCRYPT\n#ENDIF\n#ENDIF")
        self.trees(src)
        self.check(src)
