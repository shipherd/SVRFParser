"""Recovery must respect independent operations, definitions and compact fields."""

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import COMMANDS
from tests.parser_checks import CrossParserChecks, check_matrix


MISSING = "semantic.directive.missing_argument"


class PrefixBoundaryTests(CrossParserChecks):
    def test_nonterminal_matrix(self):
        prefixes = set()
        for name in COMMANDS:
            words = name.split()
            if words[0] not in {"DRC", "ERC", "LAYOUT", "SOURCE", "PERC", "UNIT"}:
                continue
            for i in range(1, len(words)):
                head = " ".join(words[:i])
                if head in COMMANDS:
                    break
                prefixes.add(head)
        self.assertEqual(len(prefixes), 121)
        rows = []
        for head in sorted(prefixes):
            for gap in (" ", "\n"):
                spelling = head.replace(" ", gap)
                for following in ("", "Q::Next = COPY 1", "NextRule { COPY 1 }", "(1 OR 3) AND 2", "COPY 32"):
                    row = spelling + gap + following if following else spelling
                    rows.append((row, [(MISSING, "error", 0, len(spelling))]))
        for strict in (False, True):
            check_matrix(self, rows, strict=strict)

    def test_quantity_or_following_definition(self):
        for tail in ("LAYER K 7", "CAP = COPY 1", "RES::Next = COPY 1", "LENGTH { COPY 1 }"):
            with self.subTest(tail=tail):
                src = "UNIT " + tail
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], ["UNIT", tail])
                self.check(src, MISSING, "UNIT")
        self.check("UNIT CAP 1 UNIT RES 1")
        self.check("UNIT 10", "semantic.directive.invalid_value", "UNIT 10")

    def test_probe_definition_after_distribute(self):
        for gap in (" ", "\n"):
            head = gap.join(("PERC", "LDL", "DISTRIBUTE"))
            rule = "Probe { COPY 1 }"
            src = head + gap + rule
            self.check(src, "validation.parse_error", "Probe")
            tree, _ = parse_with_diagnostics(src)
            self.assertEqual([node.source_text for node in tree.statements], [head, rule])

    def test_layer_declaration_after_partial_pad_head(self):
        head = "PERC LDL PROBE PAD"
        for gap in (" ", "\n"):
            src = head + gap + "LAYER Route 7"
            tree, _ = self.trees(src)
            self.assertEqual([node.source_text for node in tree.statements], [head, "LAYER Route 7"])
            self.check(src, MISSING, head)

    def test_following_operation(self):
        for head, tail in (("LAYOUT", "NET AREA 1 > 0"), ("LAYOUT", "MERGE 17"),
                           ("DRC", "COPY 32"), ("DRC", "MAGNIFY 1 BY 2"),
                           ("LAYOUT INPUT EXCEPTION", "(3 OR 7) AND 2"),
                           ("SOURCE", "Scope::LayerA AND 7")):
            for gap in (" ", "\n"):
                with self.subTest(head=head, tail=tail, gap=gap):
                    tree, _ = self.trees(head + gap + tail)
                    first, second = tree.statements
                    self.assertIsInstance(first, ast.Directive)
                    self.assertEqual((first.source_text, second.source_text), (head, tail))

    def test_guarded_word_is_not_a_complete_command(self):
        for name in ("DRC DENSITY", "DRC NAR RDB", "DRC SELECT RDB", "DRC UNSELECT RDB",
                     "DRC CHECK TEXT", "ERC CHECK TEXT", "DRC PRINT AREA", "DRC PRINT EXTENT",
                     "DRC PRINT PERIMETER"):
            for suffix in ("-X", "::Alt", "/Run"):
                with self.subTest(name=name, suffix=suffix):
                    first = name + suffix
                    src = first + " Q { COPY 7 }"
                    tree, _ = self.trees(src)
                    node, rule = tree.statements
                    self.assertEqual((node.source_text, rule.source_text), (first, "Q { COPY 7 }"))
                    expected = [name.split()[-1], "::", "ALT"] if suffix == "::Alt" else [first.split()[-1]]
                    self.assertEqual(node.arguments, expected)
                    self.check(src)

    def test_qualified_operands_across_lines(self):
        for sep in (":", "::"):
            for gap in ("\n" + sep, sep + "\n", "\n" + sep + "\n"):
                for prefix in ("", "Out = ", "Out = COPY "):
                    with self.subTest(sep=sep, gap=gap, prefix=prefix):
                        name = "Wire" + gap + "Pin"
                        tree, _ = self.trees(prefix + name + " AND 2")
                        refs = [n for n in tree.walk() if isinstance(n, ast.LayerRef)]
                        self.assertEqual([(n.name, n.source_text) for n in refs], [("WIRE" + sep + "PIN", name)])

    def test_incomplete_qualification(self):
        for name in ("DRC PRINT AREA", "DRC PRINT EXTENT", "DRC PRINT PERIMETER"):
            for sep in (":", "::"):
                with self.subTest(name=name, sep=sep):
                    src = name + sep
                    tree, ds = parse_with_diagnostics(src)
                    self.assertIsInstance(tree.statements[0], ast.ErrorNode)
                    self.assertEqual([(d.start_offset, d.end_offset) for d in ds], [(len(name), len(src))])
                    self.check(src, "validation.parse_error", sep)
                    for gap in (" ", "\n"):
                        full = src + gap + "LAYER Kept 7"
                        tree, ds = parse_with_diagnostics(full)
                        self.assertEqual([n.source_text for n in tree.statements], [src, "LAYER Kept 7"])
                        self.check(full, "validation.parse_error", sep)

    def test_longer_head_cannot_steal_definition(self):
        for short, tail in (("DRC INCREMENTAL CONNECT", "WARNING = COPY 1"),
                            ("DRC MAXIMUM RESULTS", "NAR = COPY 1"),
                            ("DRC TOLERANCE COINCIDENT", "EDGE::X = COPY 1"),
                            ("DRC TOLERANCE WITH", "EDGE = COPY 1"),
                            ("DRC MAXIMUM RESULTS", "NAR::Kept { COPY 1 }")):
            with self.subTest(short=short, tail=tail):
                src = short + " " + tail
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], [short, tail])
                self.check(src, MISSING, short)

    def test_named_selection_before_definition(self):
        for action in ("SELECT", "UNSELECT"):
            head = f"DRC {action} CHECK"
            src = head + " BY LAYER = COPY 7"
            tree, _ = self.trees(src)
            select, kept = tree.statements
            self.assertEqual([v.value for v in select.arguments], ["BY"])
            self.assertEqual(kept.source_text, "LAYER = COPY 7")
            tree, _ = self.trees(head + " BY LAYER::X")
            self.assertEqual([v.value for v in tree.statements[0].arguments], ["BY", "LAYER::X"])
