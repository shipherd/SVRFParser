"""Short-result limits, seed-promotion limits and high-short exclusions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


SHORTS = "LVS MAXIMUM SHORT RESULTS"
SEEDS = "LVS SHOW SEED PROMOTIONS MAXIMUM"
CELLS = "LVS LAYOUT DISABLE HIGH SHORTS CELL LIST"
MISSING = "semantic.directive.missing_argument"


class LvsShortControlsTests(CrossParserChecks):
    def test_limit_fields_and_spans(self):
        for head, field, expected in ((SHORTS, "aLl", "ALL"), (SHORTS, "+\n17", 17),
                                      (SEEDS, "1", 1), (SEEDS, "24.0", 24)):
            for gap in (" ", " /* field */ ", " // wrap\r\n  "):
                with self.subTest(head=head, field=field, gap=gap):
                    src = gap.join([*head.lower().split(), field])
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), src))
                    arg, = node.arguments
                    self.assertEqual((arg.start_offset, arg.end_offset), (len(src)-len(field), len(src)))
                    self.assertEqual(arg.source_text, field)
                    if expected == "ALL":
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments), ("ALL", []))
                    else:
                        self.assertIsInstance(arg, ast.NumberLiteral)
                        self.assertEqual(arg.value, expected)

    def test_toggle_and_distinct_maxima(self):
        toggle = "LVS SHOW SEED PROMOTIONS"
        src = f"{toggle} YES\n{toggle}\nMAXIMUM 4\n{SHORTS} ALL"
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([s.keywords for s in tree.statements], [s.split() for s in (toggle, SEEDS, SHORTS)])
        self.assertEqual(tree.statements[0].arguments, ["YES"])

    def test_positive_integer_required(self):
        for head in (SHORTS, SEEDS):
            for field in ("0", "-3", "-\n 2", "0.5", "2.25"):
                with self.subTest(head=head, field=field):
                    src = head + " " + field
                    self.trees(src)
                    self.check(src, "semantic.directive.invalid_value", field)

    def test_once_per_configuration(self):
        for head, field, suffix in ((SHORTS, "ALL", "short_results"), (SEEDS, "7", "seed_promotions")):
            with self.subTest(head=head):
                code = "semantic.lvs_short_controls.duplicate_" + suffix
                first, second = head + " " + field, head.lower() + "\n 11"
                for repeated in (first, second):
                    src = first + "\n" + repeated
                    self.trees(src)
                    self.check(src, code, repeated)
                split = f"#IFDEF REPORT\n{first}\n#ELSE\n{second}\n#ENDIF"
                self.check(split)
                self.check(split + "\n" + first, code, first)
                partial = f"#IFDEF REPORT\n{first}\n#ENDIF\n{second}"
                self.check(partial, code, second, strict=False, severity="warning")
                self.check(partial, code, second)

    def test_cell_list_references(self):
        src = (CELLS.lower().replace(" ", "\n") + ' // list\n  Set_9\n' +
               CELLS + ' "sEt_9"\nLAYOUT CELL LIST set_9 Child')
        self.check(src)
        tree, _ = self.trees(src)
        bare, quoted, _ = tree.statements
        for node, field in ((bare, "Set_9"), (quoted, '"sEt_9"')):
            self.assertEqual(node.keywords, CELLS.split())
            arg, = node.arguments
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(field), src.index(field)+len(field)))
        self.assertIsInstance(bare.arguments[0], ast.LayerRef)
        self.assertEqual(bare.arguments[0].name, "Set_9")
        self.assertIsInstance(quoted.arguments[0], ast.StringLiteral)
        self.assertEqual(quoted.arguments[0].value, "sEt_9")
        self.check(f'DMACRO Skip X {{\n{CELLS} X\n{CELLS} "LOCAL(GroupA)"\n'
                   'LAYOUT CELL LIST "LOCAL(GroupA)" Leaf\n}')

    def test_cell_list_diagnostics(self):
        for value in ('""', '"Bad Name"', "9Bad", "Ns::GroupA"):
            with self.subTest(value=value):
                src = CELLS + " " + value
                self.trees(src)
                self.check(src, "semantic.cell_list.list_name", value)
        for prefix, code in (("", "unknown"), ("#IFDEF A\nLAYOUT CELL LIST Maybe Leaf\n#ENDIF\n", "conditional")):
            src = prefix + CELLS + " Maybe"
            diagnostic = "semantic.cell_list." + code + "_cell_list"
            self.check(src, diagnostic, "Maybe", strict=False, severity="warning")
            self.check(src, diagnostic, "Maybe")

    def test_boundaries_and_missing_arguments(self):
        prefix = "LAYER Wire 3\nLAYOUT CELL LIST SafeSet Child\n"
        for head, value in ((SHORTS, " ALL"), (SEEDS, " 3"), (CELLS, " SafeSet")):
            self.check(head, MISSING, head)
            for following in ("ALL::Saved = COPY Wire", '"RuleA" { COPY Wire }', "Wire AND Wire",
                              "(Wire AND Wire) AND Wire", "COPY Wire",
                              "LAYER Keep 5", "LVS SHOW SEED PROMOTIONS NO"):
                for gap in (" ", " // next\r\n"):
                    for tail in (value, ""):
                        with self.subTest(head=head, tail=tail, gap=gap, following=following):
                            row = head + tail
                            src = prefix + row + gap + following
                            self.check(src, None if tail else MISSING, row)
                            tree, _ = self.trees(src)
                            node, kept = tree.statements[2:]
                            self.assertEqual((node.source_text, kept.source_text), (row, following))
                            self.assertEqual(len(node.arguments), int(bool(tail)))

    def test_malformed_fields_keep_next_statement(self):
        for bad, token in ((SHORTS + ' "ALL"', '"ALL"'), (SHORTS + " ALL::Layer", "ALL"),
                           (SHORTS + " ALL\nALL", "ALL"), (SHORTS + " 1 4", "4"),
                           (SEEDS + " ALL", "ALL"), (SEEDS + "\nLimit", "Limit"),
                           (SEEDS + " 4 + 1", "+"), (CELLS + ' SetA "Extra"', '"Extra"'),
                           (CELLS + " PatternA*", "PatternA"), (SEEDS + " 9\n[inner=4\nother=6]", "[")):
            for gap, following in ((" ", "Next::Saved = COPY Wire"), ("\n", "RuleA { COPY Wire }"),
                                   (" ", "LAYER Keep 7")):
                with self.subTest(bad=bad, following=following):
                    src = bad + gap + following
                    self.check(src, "validation.parse_error", token)
                    tree, warnings = parse_with_diagnostics(src)
                    start = bad.rindex(token)
                    self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in warnings],
                                     [("parser.parse_error", start, start+len(token))])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in native["statements"]],
                                         [("ErrorNode", (0, len(bad))),
                                          (type(kept).__name__, (len(bad+gap), len(src)))])
