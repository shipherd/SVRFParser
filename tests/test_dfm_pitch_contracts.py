from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class PitchContracts(CrossParserChecks):
    prefix = "result = DFM PITCH "
    complete = "tracks zones MINWIDTH 3 MINSPACE 4 HORIZONTAL"
    following = "kept = COPY tracks"

    def test_qualified_fields_and_outer_operation(self):
        body = ('MINWIDTH::"routeA" VERTICAL:zone\n'
                'MINSPACE HORIZONTAL::"gapB"\nMINWIDTH (MINSPACE:step + 1)\nVERTICAL')
        tree, _ = self.trees(self.prefix + body + " AND maskA\nMINWIDTH::later = COPY tracks")
        assignment, following = tree.statements
        outer = assignment.expression
        self.assertEqual((outer.op, following.name), ("AND", "MINWIDTH::LATER"))
        pitch = outer.left
        self.assertEqual([x.name for x in pitch.operands], ["MINWIDTH::routeA", "VERTICAL:ZONE"])
        space, width, axis = pitch.modifiers
        self.assertEqual((space.arguments[0].name, width.arguments[0].left.name, axis.kind),
                         ("HORIZONTAL::gapB", "MINSPACE:STEP", "VERTICAL"))

    def rejected(self, body, site):
        src = self.prefix + body + "\n" + self.following
        self.check(src, "validation.parse_error", site)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual([type(n) for n in tree.statements], [ast.ErrorNode, ast.LayerAssignment])
        self.assertEqual(tree.statements[-1].source_text, self.following)

    def test_no_extra_fields_or_property_assignment(self):
        for tail, site in ((" 7", "7"), (" extra", "extra"), (" [val = 5]", "["),
                           ("\n[val = 5]", "["),
                           (" >= 2", ">="), (" + 2", "+"), ("\nVERTICAL", "VERTICAL"),
                           ("\nMINSPACE 9", "MINSPACE")):
            with self.subTest(tail=tail):
                self.rejected(self.complete + tail, site)
        self.rejected("tracks zones VERTICAL MINWIDTH 2 MINSPACE 4 8", "8")

    def test_settings_require_numeric_expressions(self):
        for key, other in (("MINWIDTH", "MINSPACE"), ("MINSPACE", "MINWIDTH")):
            for value, site in (("(COPY tracks)", "("), ("(3 > 2)", "("),
                                ("6 + (tracks OR zones)", "6"), ('6 * "bad"', "6"),
                                ("6 + [val]", "6")):
                with self.subTest(key=key, value=value):
                    self.rejected(f"tracks zones {key} {value} {other} 2 VERTICAL", site)
        self.rejected("tracks zones VERTICAL MINWIDTH 3 MINSPACE [val = 4]", "[")

    def test_incomplete_inputs_do_not_capture_the_next_definition(self):
        for body, site in (("route::", "::"), ("tracks area:zone::", "::"),
                           ("tracks zones MINWIDTH cfg:", ":"),
                           ("tracks zones MINSPACE (", "(")):
            with self.subTest(body=body):
                self.rejected(body, site)
