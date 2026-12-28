import os

from svrf_parser import parse
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class ControlLiterals(CrossParserChecks):
    def test_literal_spacing(self):
        for value, expected in (("$MiX", "$MiX"), ("pre$Mid$end", "pre$Mid$end"),
                                ("$A\tB$ C", "$A B$ C"), ("one+two", "one + two")):
            with self.subTest(value=value):
                src = f"#DEFINE KEY {value}\n#IFDEF KEY {value}\n#ENDIF\n#IFNDEF KEY {value}\n#ENDIF"
                tree, _ = self.trees(src)
                self.assertEqual([node.value for node in tree.statements], [expected] * 3)
                self.assertEqual(SvrfPrinter().emit(tree).strip(), src.replace(value, expected))

    def test_expression_spacing(self):
        tree, _ = self.trees("#IFDEF_EXP KEY ^abc$\n#ENDIF")
        self.assertEqual(tree.statements[0].value, "^ abc $")

    def test_missing_conditional_name(self):
        for directive in ("#IFDEF", "#IFNDEF", "#IFDEF_EXP"):
            for name in ("$", '$""'):
                src = f"{directive} {name}\n#ENDIF"
                with self.subTest(src=src):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.native(src, "--strict", "--ast", rc=1)

    def test_missing_write_name_is_semantic(self):
        for suffix in ("", " $", ' $""'):
            for directive, code in (("#DEFINE", "semantic.define.missing_name"),
                                    ("#UNDEFINE", "semantic.preprocessor.undefine_name")):
                src = directive + suffix
                self.check(src, code, src)
