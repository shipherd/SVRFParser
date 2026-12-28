"""Quoted layout-netlist destinations and statement boundaries."""

from svrf_parser import parse_with_diagnostics
from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks


HEADS = ("LVS WRITE LAYOUT NETLIST", "LVS WRITE INJECTED LAYOUT NETLIST")


class LvsLayoutOutputTests(CrossParserChecks):
    def test_wrapped_path_and_adjacent_output(self):
        for head in HEADS:
            with self.subTest(head=head):
                path = '"$OutDir/MiXeD Name.Sp.gz"'
                prefix = head.lower().replace(" ", "\n") + " // destination\r\n  "
                following = 'LVS WRITE SOURCE NETLIST "Source.Sp"'
                src = prefix + path + " " + following
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (prefix + path, following))
                self.assertEqual(node.keywords, head.split())
                value, = node.arguments
                self.assertIsInstance(value, QuotedScalar)
                self.assertEqual(value, path[1:-1])
                site = node.argument_site(0)
                self.assertEqual((site.start_offset, site.end_offset), (len(prefix), len(prefix + path)))
                self.check(src)

    def test_exactly_one_nonblank_quoted_path(self):
        for head in HEADS:
            with self.subTest(head=head):
                self.check(head, "semantic.directive.missing_argument", head)
                for value in ('""', '" \t "', "Bare.Sp", "34"):
                    self.check(head + "\n" + value, "semantic.directive.invalid_value", value)
                extra = head + ' "A.sp" "B.sp"'
                self.check(extra, "semantic.directive.argument_shape", extra)

    def test_missing_path_preserves_next_statement(self):
        for head in HEADS:
            for following in ("LAYOUT PRIMARY TopA", "Layout::NetList = COPY 1",
                              '"NetList" { COPY 1 }', 'LVS WRITE SOURCE NETLIST "S.sp"'):
                with self.subTest(head=head, following=following):
                    src = head + " " + following
                    tree, _ = self.trees(src)
                    node, kept = tree.statements
                    self.assertEqual((node.source_text, kept.source_text), (head, following))
                    self.assertEqual(node.arguments, [])
                    self.check(src, "semantic.directive.missing_argument", head)

    def test_unterminated_path_recovers_before_assignment(self):
        for head in HEADS:
            with self.subTest(head=head):
                path = '"MiXeD.sp'
                broken = head + "\n" + path
                src = broken + "\nKept = COPY 1"
                self.check(src, "validation.parse_error", path)
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                bad, kept = tree.statements
                self.assertEqual((bad.source_text, kept.source_text), (broken, "Kept = COPY 1"))
