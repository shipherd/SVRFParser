"""Registry integrity and collisions between command heads and adjacent names."""

from svrf_parser.command_dictionary import COMMANDS, TYPED_DIRECTIVES, match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.typed_directives import CONFIGURATION_CHECKS, FAMILIES, MODULES, family_for
from tests.parser_checks import CrossParserChecks


class TypedDirectiveTests(CrossParserChecks):
    def test_command_registration(self):
        self.assertEqual(len(FAMILIES), sum(len(module.HEADS) for module in MODULES))
        self.assertEqual({" ".join(head) for head in FAMILIES}, TYPED_DIRECTIVES)
        for name in sorted(TYPED_DIRECTIVES):
            with self.subTest(name=name):
                cmd = COMMANDS[name]
                self.assertEqual(cmd.route, "statement")
                tokens = list(Lexer(name.lower().replace(" ", "\n")).tokens())
                found, end = match_tokens(tokens, 0)
                self.assertEqual(found, cmd)
                self.assertEqual(tokens[end - 1].end_offset, len(name))

    def test_configuration_checks_follow_registry_order(self):
        self.assertEqual(list(CONFIGURATION_CHECKS), [m for m in MODULES if m in CONFIGURATION_CHECKS])
        self.assertTrue(all(callable(f) for f in CONFIGURATION_CHECKS.values()))
        for module in MODULES:
            if hasattr(module, "finish") and not module.__name__.endswith(".layout_net_list"):
                self.assertIs(CONFIGURATION_CHECKS.get(module), module.finish)

    def test_pex_subcommands_have_explicit_routes(self):
        for name, command in COMMANDS.items():
            if not name.startswith(("PEX NETLIST ", "PEX REPORT ")):
                continue
            if name in {"PEX REPORT DISTRIBUTED NONE", "PEX REPORT LUMPED NONE"}:
                continue  # Legacy switches use the fixed-head parser.
            with self.subTest(name=name):
                self.assertIn(command.route, {"statement", "closed", "quoted"})
                if command.route == "statement":
                    self.assertIn(tuple(name.split()), FAMILIES)

    def test_report_paths_and_qualified_names_are_not_subcommands(self):
        for word in ("Opens", "Shorts", "Netsummary", "Point2Point"):
            for tail in ("/Caps.Rpt", "-Run", "::Batch", "+Part", "%Part", "$Part", "~Part"):
                path = word + tail
                with self.subTest(path=path):
                    src = "PEX REPORT " + path + " LAYOUTNAMES"
                    tree, _ = self.trees(src)
                    self.check(src)
                    report, = tree.statements
                    self.assertEqual(report.keywords, ["PEX", "REPORT"])
                    self.assertEqual(report.arguments[0].name, path)

    def test_netlist_filename_can_start_with_a_subcommand(self):
        for cmd in COMMANDS:
            if not cmd.startswith("PEX NETLIST ") or len(cmd.split()) != 3:
                continue
            for tail in ("/Chip.dspf", "-Batch", "::Run"):
                path = cmd.split()[-1] + tail
                with self.subTest(path=path):
                    src = "PEX NETLIST " + path + " DSPF LAYOUTNAMES"
                    tree, _ = self.trees(src)
                    self.check(src)
                    output, = tree.statements
                    self.assertEqual(output.keywords, ["PEX", "NETLIST"])
                    self.assertEqual(output.arguments[0].name, path)

    def test_longer_head_does_not_consume_an_operand_or_definition(self):
        short = "LVS BLACK BOX PORT"
        tree, _ = self.trees(short + " DEPTH::Via MarkA TrackA")
        port, = tree.statements
        self.assertEqual(port.keywords, short.split())
        self.assertEqual(port.arguments[0].source_text, "DEPTH::Via")
        for tail in ("DEPTH = COPY 1", "DEPTH { COPY 1 }"):
            with self.subTest(tail=tail):
                tree, _ = self.trees(short + " " + tail)
                port, following = tree.statements
                self.assertEqual(port.keywords, short.split())
                self.assertEqual(following.source_text, tail)
        tree, _ = self.trees("PERC REPORT OPTION/out.log")
        self.assertEqual(tree.statements[0].keywords, ["PERC", "REPORT"])

    def test_qualified_operand_wins_over_keyword_extension(self):
        for head, operand, tail in (
            ("PEX DENSITY", "OUTSIDE::Metal", " ACTUAL YES"),
            ("PEX INDUCTANCE", "VICTIM::Wire", " FREQUENCY 1"),
            ("PEX INDUCTANCE VICTIM", "PATH::Wire", ""),
            ("PERC LDL CD", "CONSTRAINT::Metal", " CONSTRAINT VALUE 3"),
        ):
            with self.subTest(head=head):
                for field in (operand, operand.split("::")[0] + " = COPY 1"):
                    cmd, _ = match_tokens(list(Lexer(head + " " + field).tokens()), 0)
                    self.assertEqual(cmd.name, head)
                tree, _ = self.trees(head + "\n" + operand + tail)
                node, = tree.statements
                self.assertEqual(node.keywords, head.split())
                self.assertEqual(node.arguments[0].source_text, operand)

    def test_duplicate_cell_spellings_share_a_closed_choice(self):
        for noun in ("CELL", "CELLS"):
            head = "LAYOUT ALLOW DUPLICATE " + noun
            for value in ("YES", "NO"):
                src = head + "\n" + value + " LAYER TrackA 9"
                tree, _ = self.trees(src)
                self.check(src)
                option, layer = tree.statements
                self.assertEqual(option.keywords + option.arguments, [*head.split(), value])
                self.assertEqual(layer.source_text, "LAYER TrackA 9")
            self.check(head, "semantic.directive.missing_argument", head)
            self.check(head + " INVALID", "semantic.directive.invalid_value", head + " INVALID")
            self.check(head + " YES NO", "semantic.directive.argument_shape", head + " YES NO")

    def test_fill_names_are_not_variant_headers(self):
        for variant in ("SPACEGROUP", "OPTIMIZER", "SHAPE", "REGION", "WRAP", "DATA"):
            for name in (f'"{variant}"', variant + "::Cell"):
                with self.subTest(name=name):
                    tree, _ = self.trees("DFM SPEC FILL " + name + " STRIPE 1")
                    spec, = tree.statements
                    self.assertEqual((spec.kind, spec.variant, spec.name), ("FILL", "", name.strip('"').upper()))
        tree, _ = self.trees('DFM SPEC FILL SPACEGROUP "S" SPACE 1 (COPY Metal)')
        self.assertEqual(tree.statements[0].arguments[1].arguments[-1].op, "COPY")

    def test_fixed_directive_before_infix_expression(self):
        for row in ("PERC VOLTAGE TRACE DISTANCE ENABLE YES", "PERC SUMMARY REPORT test.rep",
                    'LVS WRITE LAYOUT NETLIST "layout.net"'):
            for expr in ("1 AND 2", "Metal::Upper AND Via"):
                with self.subTest(row=row, expr=expr):
                    tree, _ = self.trees(row + " " + expr)
                    directive, operation = tree.statements
                    self.assertEqual((directive.source_text, operation.source_text), (row, expr))

    def test_legacy_report_switches_are_not_filenames(self):
        for mode in ("DISTRIBUTED", "LUMPED"):
            src = "PEX REPORT " + mode + " NONE"
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertEqual((node.keywords, node.arguments), (src.split(), []))

    def test_net_selectors_require_balanced_quotes(self):
        for head in ("PEX EXTRACT EXCLUDE", "PEX XACT LEFDEF IGNORE"):
            self.check(head + ' "Broken', "validation.parse_error", '"Broken')

    def test_netlist_fallback_is_not_a_typed_request(self):
        self.assertIsNone(family_for(("PEX", "NETLIST"), ["UNRECOGNIZED"]))
        self.assertIsNone(family_for(("PEX", "REPORT"), ["SHORTS", "OUT"]))
        self.assertIsNone(family_for(("TEXT",), ["PRINT", "MAXIMUM", 100]))
        self.assertIsNone(family_for(("POLYGON",), [0, 0, 1, 1, 7]))

    def test_qualified_secondary_words(self):
        # The fallback directive reader must agree with the dictionary matcher.
        heads = ("DRC DENSITY", "LAYOUT BASE CELL", "LVS COMPARE CASE", "LVS SPICE OPTION",
                 "PERC PROPERTY", "PEX IGNORE CAPACITANCE", "PEX IGNORE RESISTANCE",
                 "PEX POWER", "PEX GROUND")
        for head in heads:
            for sep in (":", "::"):
                with self.subTest(head=head, sep=sep):
                    src = f"{head}{sep}Alt\nKeep = COPY 1"
                    tree, _ = self.trees(src)
                    self.check(src)
                    directive, kept = tree.statements
                    self.assertEqual(directive.keywords, head.split()[:-1])
                    self.assertEqual(directive.arguments, [head.split()[-1], sep, "ALT"])
                    self.assertEqual(kept.source_text, "Keep = COPY 1")

    def test_qualified_supply_definitions(self):
        for word in ("POWER", "GROUND"):
            with self.subTest(word=word):
                self.assertIsNone(family_for(("PEX", word), ["::", "ALT"]))
                tree, _ = self.trees(f"PEX {word}::Alt = COPY 1")
                self.assertEqual(tree.statements[-1].name, word + "::ALT")
