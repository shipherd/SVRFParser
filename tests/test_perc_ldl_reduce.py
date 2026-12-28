"""PERC LDL reduction selectors, name resolution and recovery boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


REDUCE = "PERC LDL LAYOUT REDUCE"
CELLS = REDUCE + " CELL LIST"
TOP = REDUCE + " TOP LAYERS"
BELOW = REDUCE + " BELOW PROBE LAYERS"
MISSING = "semantic.directive.missing_argument"
UNDEFINED = "semantic.reference.undefined"


class PercLdlReduceTests(CrossParserChecks):
    def test_list_spelling_and_forward_references(self):
        first = "perc\n ldl layout /* wrap */ reduce cell\n list // name\r\n  Set_9"
        second = CELLS + ' "sEt_9"'
        src = first + " " + second + "\nLAYOUT CELL LIST set_9 Child"
        tree, _ = self.trees(src)
        self.check(src)
        contexts = annotate_expression_contexts(tree)
        bare, quoted, _ = tree.statements
        for node, row, field in ((bare, first, "Set_9"), (quoted, second, '"sEt_9"')):
            self.assertEqual((node.keywords, node.source_text), (CELLS.split(), row))
            arg, = node.arguments
            self.assertEqual(contexts.semantic_context_for(arg), "literal")
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(field), src.index(field)+len(field)))
            self.assertEqual(arg.source_text, field)
            self.assertEqual(SvrfPrinter().emit(node), CELLS + " " + field)
        self.assertIsInstance(bare.arguments[0], ast.LayerRef)
        self.assertEqual(bare.arguments[0].name, "Set_9")
        self.assertIsInstance(quoted.arguments[0], ast.StringLiteral)
        self.assertEqual(quoted.arguments[0].value, "sEt_9")

    def test_layer_names_and_repeated_selections(self):
        fields = [("rOutE", "ROUTE"), ('"Pad Rail"', "Pad Rail"), ("layer::Wire", "LAYER::WIRE"),
                  ("lib:7", "LIB:7"), ('perc::"Top Face"', "PERC::Top Face")]
        row = "PeRc LDL\n layout reduce TOP\n layers " + " // another\n ".join(raw for raw, _ in fields)
        src = row + " " + TOP + " Route " + BELOW + "\n"
        src += "\n".join(f"LAYER {raw} {i}" for i, (raw, _) in enumerate(fields, 10))
        tree, _ = self.trees(src)
        self.check(src)
        first, again, other = tree.statements[:3]
        self.assertEqual((first.keywords, first.source_text), (TOP.split(), row))
        self.assertEqual((again.keywords, again.arguments[0].name), (TOP.split(), "ROUTE"))
        self.assertEqual((other.keywords, other.arguments), (BELOW.split(), []))
        contexts = annotate_expression_contexts(tree)
        for (raw, name), arg in zip(fields, first.arguments, strict=True):
            self.assertEqual(contexts.semantic_context_for(arg), "layer")
            self.assertIsInstance(arg, ast.StringLiteral if raw.startswith('"') else ast.LayerRef)
            self.assertEqual(arg.value if raw.startswith('"') else arg.name, name)
            self.assertEqual((arg.start_offset, arg.end_offset), (row.index(raw), row.index(raw)+len(raw)))
            self.assertEqual(arg.source_text, raw)
        self.assertEqual(SvrfPrinter().emit(first), TOP + " " + " ".join(raw for raw, _ in fields))

    def test_original_layer_numbers_and_quoted_names(self):
        row = TOP + ' 0 Wire // next layer\n 0017 "17" 1048575'
        src = 'LAYER Wire 3\nLAYER "17" 4\n' + row + " " + TOP + " 17 " + BELOW
        tree, _ = self.trees(src)
        self.check(src)
        first, again, below = tree.statements[2:]
        self.assertEqual(first.source_text, row)
        self.assertEqual(below.keywords, BELOW.split())
        contexts = annotate_expression_contexts(tree)
        for arg, raw, value in ((first.arguments[0], "0", 0), (first.arguments[2], "0017", 17),
                                (first.arguments[4], "1048575", 1048575), (again.arguments[0], "17", 17)):
            self.assertIsInstance(arg, ast.NumberLiteral)
            self.assertEqual((arg.source_text, arg.value), (raw, value))
            self.assertEqual(contexts.semantic_context_for(arg), "layer")
        self.assertIsInstance(first.arguments[3], ast.StringLiteral)
        self.check(TOP + ' 17 "17"', UNDEFINED, '"17"')
        self.check(TOP + " 1048576 4", "semantic.perc_ldl_reduce.layer_number", "1048576")
        self.check(CELLS + " 17", "semantic.cell_list.list_name", "17")

    def test_distinct_namespaces_and_guards(self):
        for prefix, code in (("LAYER Chosen 3\n", "unknown"), ("LVS CELL LIST Chosen Child\n", "unknown"),
                             ("#IFDEF Option\nLAYOUT CELL LIST Chosen Leaf\n#ENDIF\n", "conditional")):
            src = prefix + CELLS + " Chosen"
            diagnostic = "semantic.cell_list." + code + "_cell_list"
            self.check(src, diagnostic, "Chosen", strict=False, severity="warning")
            self.check(src, diagnostic, "Chosen")
        for name in ("Chosen", 'lib::"Lost Wire"', '"Top Net"'):
            src = "LAYOUT CELL LIST Chosen Leaf\n" + TOP + " " + name
            self.check(src, UNDEFINED, name)
            self.check(src, UNDEFINED, name, strict=False, severity="warning")
        self.check(f"DMACRO Skip X Y {{\n{CELLS} X\n{TOP} Y\n{CELLS} \"LOCAL(SetA)\"\n"
                   'LAYOUT CELL LIST "LOCAL(SetA)" Leaf\n}')
        self.check(f"#IFDEF Choice\n{CELLS} LimitA\nLAYOUT CELL LIST LimitA Child\n#ENDIF")
        self.check(f"#IFDEF Choice\nLAYER Wire 4\n#ENDIF\n{TOP} Wire",
                   "semantic.reference.conditional", "Wire")
        self.check(f"LAYOUT SYSTEM LEFDEF\nLAYER Wire 4\n{TOP} Wire")

    def test_invalid_names(self):
        for value in ('""', '"Bad Name"', "9Bad", "lib::Cells", '"Pattern*"'):
            with self.subTest(value=value):
                src = CELLS + " " + value
                self.trees(src)
                self.check(src, "semantic.cell_list.list_name", value)
        self.check('LAYER Wire 3\n' + TOP + ' Wire ""', "semantic.directive.invalid_value", '""')

    def test_missing_and_adjacent_statements(self):
        prefix = "LAYER Wire 3\nLAYOUT CELL LIST SkipA Child\n"
        for command, value in ((CELLS, " SkipA"), (TOP, " Wire")):
            self.check(command, MISSING, command)
            for tail in ("LIST::Next = COPY Wire", '"Layers" { COPY Wire }', "COPY Wire", "Wire AND Wire",
                         "(Wire AND Wire) AND Wire", "LAYER Keep 4", BELOW, 'PERC REPORT "Case/Check.txt"'):
                for gap in (" ", " // next\r\n "):
                    for field in ("", value):
                        with self.subTest(command=command, field=field, tail=tail, gap=gap):
                            row = command + field
                            src = prefix + row + gap + tail
                            tree, _ = self.trees(src)
                            self.check(src, None if field else MISSING, row)
                            node, kept = tree.statements[2:]
                            self.assertEqual((node.source_text, kept.source_text), (row, tail))
                            self.assertEqual(len(node.arguments), int(bool(field)))

    def assert_recovery(self, bad, token, gap, following):
        src = bad + gap + following
        start = src.index(token, len(REDUCE))
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(token))])
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                         [("parser.parse_error", start, start+len(token))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            native = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(s["type"], offsets(s)) for s in native["statements"]],
                             [("ErrorNode", (0, len(bad))), (type(kept).__name__, (len(bad+gap), len(src)))])

    def test_malformed_fields_keep_following_statement(self):
        for bad, token in ((CELLS + " GroupA Extra::Layer", "Extra"), (CELLS + ' GroupA\n "Extra"', '"Extra"'),
                           (CELLS + " Block*", "Block"), (CELLS + " [x = 3\n y = 4]", "["),
                           (TOP + " Route, Other", ","), (TOP + " Route 17.5", "17.5"),
                           (TOP + " Route 17::Wire", "17"),
                           (TOP + " (Route)", "("), (TOP + " Grid [x = 4]", "[")):
            for gap, tail in ((" ", "Next = COPY Wire"), ("\n", "RuleA { COPY Wire }"), (" ", "LAYER Keep 3")):
                with self.subTest(bad=bad, tail=tail):
                    self.assert_recovery(bad, token, gap, tail)
        self.assert_recovery(TOP + " Route\n Bad::", "::", "\n", "Next = COPY Wire")
        self.assert_recovery(CELLS + " GroupA Extra::", "::", "\n", "Next = COPY Wire")
        self.assert_recovery(REDUCE + " TOP", "LAYERS", " ", "LAYERS = COPY Wire")
        self.assert_recovery(REDUCE + " CELL", "LIST", " ", "LIST { COPY Wire }")
