"""Calibrated corner declarations and XACT requests across configurations."""
import json
import os
from itertools import product

from svrf_parser import ast, parse
from tests.parser_checks import CrossParserChecks, check_matrix


class ProcessCornerTests(CrossParserChecks):
    def test_names_and_nested_fields(self):
        src = ('VARIABLE T 10\nPEX CORNER typical Slow 2nd "Hi Lo"\n'
               'PEX XACT CORNER Slow\nDP CornerA B::Typ "Mixed Name"\nTEMPERATURE -40 0 +25 (T - 5)')
        tree, _ = self.trees(src)
        self.check(src)
        _, foundry, xact = tree.statements
        self.assertEqual([a.name for a in foundry.arguments[:3]], ["typical", "Slow", "2nd"])
        self.assertIsInstance(foundry.arguments[-1], ast.StringLiteral)
        self.assertEqual(foundry.arguments[-1].value, "Hi Lo")
        name, dp, temperatures = xact.arguments
        self.assertEqual((name.name, dp.kind, temperatures.kind), ("Slow", "DP", "TEMPERATURE"))
        self.assertEqual([v.source_text for v in dp.arguments], ["CornerA", "B::Typ", '"Mixed Name"'])
        self.assertEqual([v.source_text for v in temperatures.arguments], ["-40", "0", "+25", "(T - 5)"])

    def test_qualified_names_and_boundaries(self):
        for row in ("PEX CORNER typical CUSTOM::opt", "PEX XACT CORNER DP::test TEMPERATURE 0",
                    "PEX XACT CORNER t DP DP::Two", "PEX XACT CORNER t TEMPERATURE 27"):
            for tail in ("Next = COPY 1", "Next { COPY 1 }", "1 AND 2"):
                with self.subTest(row=row, tail=tail):
                    tree, _ = self.trees(row + "\n" + tail)
                    self.assertEqual([s.source_text for s in tree.statements], [row, tail])

    def test_limits_and_domains(self):
        src = "PEX XACT CORNER run DP One Two Three Four Five"
        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements[0].arguments[1].arguments), 5)
        self.check(src, "semantic.pex.dp_corner_limit", "Four", strict=False, severity="warning")
        self.check(src, "semantic.pex.dp_corner_limit", "Four")
        self.check("PEX CORNER Fast", "semantic.pex.first_corner", "Fast")
        self.check("PEX CORNER typical _Foo", "semantic.directive.invalid_value", "_Foo")
        self.check("PEX CORNER typical Fast Fast", "semantic.pex.duplicate_corner", "Fast")
        self.check("PEX XACT CORNER run TEMPERATURE 4/0", "semantic.numeric.domain", "4/0")
        self.check("PEX XACT CORNER run TEMPERATURE Unknown", "semantic.reference.scalar_undefined", "Unknown")

    def test_configuration(self):
        use = "PEX XACT CORNER Fast"
        custom = "PEX CORNER CUSTOM Hot REFERENCE Fast VARIATION Wire WIDTH DELTA 5"
        self.check(use)
        self.check("PEX XACT CORNER Hot\n" + custom + "\nPEX CORNER typical Fast")
        self.check("PEX CORNER typical Slow\n" + custom, "semantic.pex.unknown_corner", "Fast")
        self.check("PEX CORNER typical Fast Hot\n" + custom, "semantic.pex.corner_conflict", "Hot")
        choices = "#IFDEF A\nPEX CORNER typical Fast\n#ELSE\nPEX CORNER typical Slow\n#ENDIF\n"
        self.check(choices + "#IFDEF A\n" + use + "\n#ENDIF")
        self.check(choices + "#IFNDEF A\n" + use + "\n#ENDIF", "semantic.pex.unknown_corner", "Fast")
        self.check(choices + use, "semantic.pex.unknown_corner", "Fast", strict=False, severity="warning")
        self.check(choices + use, "semantic.pex.unknown_corner", "Fast")
        self.check("#IFDEF A\nPEX CORNER typical Slow\n#ENDIF\n" + use)

    def test_guard_matrix(self):
        # Truth sets for all four assignments of two independent flags.
        guards = {"": {0, 1, 2, 3}, "#IFDEF A": {1, 3}, "#IFNDEF A": {0, 2},
                  "#IFDEF B": {2, 3}, "#IFNDEF B": {0, 1}}

        def wrap(guard, body, other=""):
            if not guard:
                return body + "\n"
            alt = "#ELSE\n" + other + "\n" if other else ""
            return f"{guard}\n{body}\n{alt}#ENDIF\n"

        cases = []
        for declared, added, used in product(guards, repeat=3):
            src = (wrap(declared, "PEX CORNER typical Fast", "PEX CORNER typical")
                   + wrap(added, "PEX CORNER CUSTOM Fast VARIATION Wire WIDTH DELTA 5")
                   + wrap(used, "PEX XACT CORNER Fast"))
            want = []
            if guards[declared] & guards[added]:
                pos = src.index("Fast", src.index("CUSTOM"))
                want.append(("semantic.pex.corner_conflict", "error", pos, pos + 4))
            available = guards[declared] | guards[added]
            if guards[used] - available:
                severity = "warning" if guards[used] & available else "error"
                pos = src.rindex("Fast")
                want.append(("semantic.pex.unknown_corner", severity, pos, pos + 4))
            cases.append((src, want))
        check_matrix(self, cases)

    def test_recovery(self):
        self.check("PEX XACT CORNER run TEMPERATURE 10 DP a", "validation.parse_error", "DP")
        self.check("PEX XACT CORNER run TEMPERATURE 10 TEMPERATURE 20", "validation.parse_error", "TEMPERATURE")
        for field in ("DP", "TEMPERATURE"):
            for tail in ("Keep = COPY 1", "Keep { COPY 1 }"):
                with self.subTest(field=field, tail=tail):
                    src = "PEX XACT CORNER run " + field + "\n" + tail
                    self.check(src, "validation.parse_error", "Keep")
                    tree = parse(src)
                    self.assertEqual(tree.statements[-1].source_text, tail)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
