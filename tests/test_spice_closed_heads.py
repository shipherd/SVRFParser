"""Full LVS SPICE heads and their single-keyword choices."""

from svrf_parser import ast
from svrf_parser.command_dictionary import COMMANDS
from tests.parser_checks import CrossParserChecks, check_matrix


YES_NO = ("NO", "YES")
CHOICES = {
    "LVS SPICE ALLOW DUPLICATE SUBCIRCUIT NAMES": YES_NO,
    "LVS SPICE ALLOW FLOATING PINS": YES_NO,
    "LVS SPICE ALLOW INLINE PARAMETERS": YES_NO,
    "LVS SPICE ALLOW UNQUOTED STRINGS": YES_NO,
    "LVS SPICE CONDITIONAL LDD": YES_NO,
    "LVS SPICE CULL PRIMITIVE SUBCIRCUITS": YES_NO,
    "LVS SPICE ERROR ON UNDEFINED PARAMETER": ("ALL", "M_ONLY", "NONE"),
    "LVS SPICE IMPLIED MOS AREA": YES_NO,
    "LVS SPICE OVERRIDE GLOBALS": YES_NO,
    "LVS SPICE PORT ANNOTATIONS": YES_NO,
    "LVS SPICE PREFER PINS": YES_NO,
    "LVS SPICE REDEFINE PARAM": YES_NO,
    "LVS SPICE REPLICATE DEVICES": ("LPI", "NO", "YES"),
    "LVS SPICE SCALE X PARAMETERS": ("MOS", "NO", "YES"),
    "LVS SPICE SLASH IS SPACE": YES_NO,
    "LVS SPICE STRICT WL": ("NO", "NONE", "YES"),
}


class SpiceClosedHeads(CrossParserChecks):
    def test_closed_inventory(self):
        actual = {
            name: tuple(sorted(" ".join(form) for form in command.forms))
            for name, command in COMMANDS.items()
            if name.startswith("LVS SPICE ") and command.route == "closed"
        }
        self.assertEqual(actual, CHOICES)

    def test_full_heads_and_layer_boundaries(self):
        forms = [(head, value) for head, values in CHOICES.items() for value in values]
        cases = []
        for separator in (" ", "\n"):
            rows = []
            for i, (head, value) in enumerate(forms, 1):
                statement = separator.join([*head.split(), value])
                row = f"{statement} LAYER L{i} {i}"
                rows.append(row)
                cases.append((row, []))

            tree, _ = self.trees("\n".join(rows))
            self.assertEqual(len(tree.statements), 2 * len(forms))
            for i, (head, value) in enumerate(forms, 1):
                with self.subTest(head=head, value=value, separator=separator):
                    directive, layer = tree.statements[2*i-2:2*i]
                    self.assertIsInstance(directive, ast.Directive)
                    words = head.split()
                    self.assertEqual(directive.keywords[:len(words)], words)
                    # The legacy AST can include a switch value in keywords.
                    self.assertEqual(directive.keywords[len(words):] + directive.arguments, [value])
                    self.assertIsInstance(layer, ast.LayerDef)
                    self.assertEqual((layer.name, layer.numbers), (f"L{i}", [i]))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_closed_tail_diagnostics(self):
        vocabulary = sorted({value for values in CHOICES.values() for value in values})
        cases = []
        for head, values in CHOICES.items():
            invalid = [word for word in vocabulary if word not in values]
            invalid.extend(["ON", "1", *(f'"{value}"' for value in values)])
            tails = [("", "missing_argument"), (" " + " ".join(values[:2]), "argument_shape")]
            tails.extend((" " + word, "invalid_value") for word in invalid)
            for spelling in (head, head.lower().replace(" ", "\n")):
                for tail, code in tails:
                    statement = spelling + tail
                    want = [("semantic.directive." + code, "error", 0, len(statement))]
                    cases.append((statement + " LAYER L1 1", want))
                    if not tail:
                        cases.append((statement, want))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)
