"""Field ownership and recovery for DFM READ."""

from svrf_parser import parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class DfmReadContracts(CrossParserChecks):
    def test_attribute_before_adjacent_operations(self):
        pre = "LAYER srcA 1\nVARIABLE idxA 4\ncheckA { DFM READ srcA PROPERTY NUMBER "
        for attr in ("idxA", "idxA+2", "idxA+ 2", "idxA+2 + 3"):
            for name in ("MiXeD", '"MiXeD"'):
                with self.subTest(attr=attr, name=name):
                    src = pre + attr + " " + name + " COPY srcA\nsrcA OR srcA }"
                    tree, _ = self.trees(src)
                    read, copy, union = tree.statements[-1].body
                    self.assertEqual((read.op, copy.op, union.op), ("DFM READ", "COPY", "OR"))
                    _, number, label = read.modifiers[0].arguments
                    self.assertEqual((number.source_text, label.value), (attr, "MiXeD"))
                    self.check(src)

    def test_compact_name_before_infix_line(self):
        src = "LAYER srcA 1\ncheckA { DFM READ srcA PROPERTY STRING MiX-2\nsrcA OR srcA }"
        tree, _ = self.trees(src)
        read, union = tree.statements[-1].body
        _, label = read.modifiers[0].arguments
        self.assertEqual((label.value, union.op), ("MiX-2", "OR"))
        self.check(src)

    def test_malformed_fields_preserve_assignment(self):
        pre = "LAYER srcA 1\nresultA = DFM READ srcA PROPERTY "
        tail = "keptA = COPY srcA"
        for fields, site in (('STRING ""', '""'), ('VECTOR 2 ""', '""'),
                             ('STRING "MiXeD" srcA', "srcA"), ("VSTRING 2 MiXeD srcA", "srcA"),
                             ("NUMBER (2 + 3", "("), ("NUMBER 2 * PROPERTY STRING MiXeD", "2")):
            with self.subTest(fields=fields):
                src = pre + fields + "\n" + tail
                pos = (pre + fields).rindex(site)
                self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos + len(site))])
                tree, _ = parse_with_diagnostics(src)
                self.assertEqual(tree.statements[-1].source_text, tail)

    def test_unclosed_attribute_stops_at_next_assignment(self):
        first = "resultA = DFM READ 1 PROPERTY NUMBER (2 + 3"
        second = "resultB = DFM READ 2 PROPERTY STRING NET"
        src = first + "\n" + second
        pos = first.index("(")
        self.check_diagnostics(src, [
            ("validation.no_svrf_constructs", "error", 0, len(src)),
            ("semantic.error_node", "error", 0, len(first)),
            ("parser.parse_error", "warning", pos, pos + 1),
            ("semantic.error_node", "error", len(first) + 1, len(src)),
            ("parser.parse_error", "warning", src.index("NET"), len(src)),
        ], strict=False)
