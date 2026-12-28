"""Keep the next complete operation outside a choice or a literal path."""

from svrf_parser import ast
from svrf_parser.command_dictionary import FILENAME_DIRECTIVES
from tests.parser_checks import CrossParserChecks


class DirectiveOperationEdges(CrossParserChecks):
    def test_netlist_requires_a_subcommand(self):
        for src in ("LVS NETLIST", "LVS NETLIST CONNECT PORT", "LVS NETLIST COMMENT CODED"):
            with self.subTest(src=src):
                self.check(src, "semantic.directive.missing_argument", src)
        src = "LVS NETLIST COMPILER - DIAGNOSTICS"
        self.check(src, "semantic.directive.invalid_value", src)
        tree, _ = self.trees("LVS NETLIST CONNECT PORT NAMES YES\nLAYER After 2")
        self.assertEqual([node.source_text for node in tree.statements],
                         ["LVS NETLIST CONNECT PORT NAMES YES", "LAYER After 2"])

    def test_filename_before_prefix_operation(self):
        for following in ("COPY 1", "DFM DATABASE output", "AREA 3 > 1", "MERGE 1"):
            for gap in (" ", " // wrapped\r\n"):
                with self.subTest(following=following, gap=gap):
                    rows = [head + gap + "ResultFile " + following for head in sorted(FILENAME_DIRECTIVES)]
                    tree, _ = self.trees("\n".join(rows))
                    self.assertEqual(len(tree.statements), 2 * len(rows))
                    for i, row in enumerate(rows):
                        directive, operation = tree.statements[2*i:2*i+2]
                        self.assertEqual(directive.arguments, ["ResultFile"])
                        self.assertEqual(directive.argument_site(0).source_text, "ResultFile")
                        self.assertEqual(directive.source_text + " " + operation.source_text, row)
                        self.assertEqual(operation.source_text, following)

    def test_infix_still_owns_its_left_operand(self):
        head = "PERC LDL WAIVER PATH"
        for operation in ("Wire AND 1", "Wire AREA > 0", "Wire ANGLE > 45", "Wire PERIMETER < 99"):
            for path in ("", " ResultFile", ' "Output"'):
                with self.subTest(operation=operation, path=path):
                    src = "LAYER Wire 1\n" + head + path + " " + operation
                    tree, _ = self.trees(src)
                    _, first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (head + path, operation))
                    self.check(src, None if path else "semantic.directive.missing_argument", head)

    def test_choice_and_missing_choice_before_measurement(self):
        for head, choice in (("LVS BUILTIN MOS NRD_NRS", "YES"), ("LVS SWAPPABLE HCELL PINS", "GENERAL")):
            for suffix in ("", " " + choice):
                for expr in ("1 AREA > 0", "1 ANGLE > 45", "1 LENGTH >= 2", "1 PERIMETER < 3"):
                    with self.subTest(head=head, suffix=suffix, expr=expr):
                        src = head + suffix + " " + expr
                        tree, _ = self.trees(src)
                        control, measurement = tree.statements
                        self.assertIsInstance(control, ast.Directive)
                        self.assertEqual((control.source_text, measurement.source_text), (head + suffix, expr))
                        self.check(src, None if suffix else "semantic.directive.missing_argument", head)
