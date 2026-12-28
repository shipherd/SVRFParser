"""Output-mode, wrapped value and following-operation ownership for PEX NETLIST."""

from tests.parser_checks import CrossParserChecks


OUTPUT = "PEX NETLIST Result DSPF "
STACK = "PEX NETLIST 3DIC "
SYNTAX = "validation.parse_error"


class PexNetlistAccuracy(CrossParserChecks):
    def split_request(self, request, gap, following, prefix=""):
        src = prefix + request + gap + following
        tree, _ = self.trees(src)
        self.check(src)
        first, second = tree.statements[-2:]
        self.assertEqual((first.source_text, second.source_text), (request, following))
        self.assertEqual((first.end_offset, second.start_offset),
                         (len(prefix + request), len(prefix + request + gap)))
        return first

    def test_output_mapping_slot(self):
        for mode, values in (("LAYOUTNAMES", []), ("SOURCEBASED", []),
                             ("SOURCENAMES", ["Map Data"]), ("SCHEMATICONLY", ["Map Data"])):
            for gap in (" ", " // wrap\r\n"):
                with self.subTest(mode=mode, gap=gap):
                    request = OUTPUT + mode
                    if values:
                        request += gap + '"Map Data"'
                    node = self.split_request(request, gap, "LAYER Track 7")
                    naming = node.arguments[-1]
                    self.assertEqual(naming.kind, mode)
                    self.assertEqual([arg.value for arg in naming.arguments], values)
                    bad = request + gap + '"Extra"'
                    src = bad + " LAYER Track 7"
                    self.check(src, SYNTAX, '"Extra"')
                    self.check_diagnostics(src, [
                        ("parser.parse_error", "warning", len(request + gap), len(bad)),
                        ("semantic.error_node", "error", 0, len(bad)),
                    ], strict=False)

    def test_wrapped_values_before_prefix_operations(self):
        for request in (OUTPUT + 'SOURCENAMES\n"Map Data"', OUTPUT + "LAYOUTNAMES GROUND\n0",
                        OUTPUT + 'SOURCENAMES BUSDELIM\n"[]"', OUTPUT + "LAYOUTNAMES RSCALE\nFactor",
                        STACK + "Pair FILE\nModel", STACK + "CELL UnitA FILE Net.Sub CORNER\nFast",
                        STACK + "CALIBRATED Pair FILE Net.Sub SUBNODE\nRef"):
            for following in ("COPY 7", "AREA 7 < 2", "AND 7 8", "NOT INSIDE 7 8", 'NET 7 "N"'):
                with self.subTest(request=request, following=following):
                    self.split_request(request, " ", following)

    def test_layer_inputs_are_not_optional_fields(self):
        for request in (OUTPUT + "SOURCENAMES", OUTPUT + "SCHEMATICONLY", STACK + "Pair FILE Deck"):
            for following in ("7 COPY", "7 AREA < 2", "7 WITH WIDTH < 2", "7 AND > 2",
                              "7 SIZE BY 1", "(7 OR 8) AND 9", "7 RECTANGLE", "7 HOLES INNER",
                              '7 NET "N"', '7 WITH TEXT "N" PRIMARY ONLY'):
                for gap in (" ", "\n"):
                    with self.subTest(request=request, following=following, gap=gap):
                        self.split_request(request, gap, following)

    def test_compact_values_with_operator_prefixes(self):
        for head in (OUTPUT + "LAYOUTNAMES GROUND", STACK + "Pair FILE Deck SUBNODE"):
            for value in ("Net/Rail", "Copy/Pin", "And::Ref"):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, value=value, gap=gap):
                        request = self.split_request(head + gap + value, " ", "LAYER Track 7")
                        field, = request.arguments[-1].arguments
                        self.assertEqual((field.name, field.source_text), (value, value))

    def test_closed_slots_leave_all_boolean_inputs(self):
        for request in (OUTPUT + "LAYOUTNAMES", OUTPUT + 'SOURCENAMES "Map"', STACK + "Pair FILE Deck"):
            for gap in (" ", "\n"):
                with self.subTest(request=request, gap=gap):
                    self.split_request(request, gap, "7 AND 8 9")

    def test_option_and_suffix_spellings_as_layer_inputs(self):
        for request, following in (
            (OUTPUT + "SOURCENAMES", "LOCATION AREA > 1"),
            (OUTPUT + "LAYOUTNAMES LOCATION", "DBU COPY"),
            (OUTPUT + "LAYOUTNAMES RWIDTH", "MINIMUM AND > 1"),
            (STACK + "Pair FILE Deck", "CORNER SIZE BY 2"),
            (STACK + "Pair FILE Deck SUBNODE Mid", "FLIP WITH WIDTH > 1"),
        ):
            prefix = "LAYER " + following.split()[0] + " 7\n"
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    self.split_request(request, gap, following, prefix)

    def test_missing_required_field_preserves_layer_input(self):
        for request in (OUTPUT + "LAYOUTNAMES GROUND", OUTPUT + "SOURCENAMES RSCALE",
                        STACK + "Pair FILE", STACK + "CELL UnitA FILE Deck CORNER"):
            for gap in (" ", "\n"):
                with self.subTest(request=request, gap=gap):
                    src = request + gap + "7 AREA < 2\nLAYER Kept 9"
                    self.check(src, SYNTAX, "7")
                    pos = len(request + gap)
                    self.check_diagnostics(src, [
                        ("parser.parse_error", "warning", pos, pos + 1),
                        ("semantic.error_node", "error", 0, len(request)),
                    ], strict=False)

    def test_unterminated_values_preserve_next_declaration(self):
        for head in ("PEX NETLIST", OUTPUT + "SOURCENAMES", OUTPUT + "SCHEMATICONLY GROUND",
                     OUTPUT + "LAYOUTNAMES BUSDELIM", STACK + "CELL", STACK + "Pair FILE",
                     STACK + "CALIBRATED Pair FILE Deck CORNER"):
            for gap, value in ((" ", '"Open'), ("\r\n", "'Open\\'")):
                with self.subTest(head=head, gap=gap):
                    bad = head + gap + value
                    src = bad + "\nLAYER Kept 7"
                    self.check(src, SYNTAX, value)
                    self.check_diagnostics(src, [
                        ("parser.parse_error", "warning", len(head + gap), len(bad)),
                        ("semantic.error_node", "error", 0, len(bad)),
                    ], strict=False)
