"""Gate recognition modes, ordered flags and cell-list scope."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "LVS RECOGNIZE GATES"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
MISSING = "semantic.directive.missing_argument"
DUPLICATE = "semantic.lvs_gate_recognition.duplicate"
CONFLICT = "semantic.lvs_gate_recognition.conflict"


class LvsGateRecognitionTests(CrossParserChecks):
    def test_ordered_flags_and_spans(self):
        for mode in ("aLL", "sIMple", "None"):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(mode=mode, gap=gap):
                    flags = (mode, "MiX subTypes", "xAlso", "Within Tolerance", "with Substrate", "Cell List")
                    words = [flag.replace(" ", gap) for flag in flags]
                    name = "Core::Logic-A"
                    body = gap.join(["lVs", "recognize", "gAtes", *words, name])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    for field, flag, raw in zip(node.arguments, flags, words, strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual(field.kind, flag.upper())
                        if field.kind == "CELL LIST":
                            raw += gap + name
                            selector, = field.arguments
                            self.assertIsInstance(selector, ast.TraceName)
                            self.assertEqual((selector.name, selector.source_text), (name, name))
                        else:
                            self.assertEqual(field.arguments, [])
                        self.assertEqual(field.source_text, raw)

    def test_selector_is_a_literal(self):
        for name in ('"Logic Cells"', '"XALSO"', "Xalso", "With::Cells", "Layer::MiXeD", "Block-9", "$ListVar"):
            with self.subTest(name=name):
                src = HEAD + " Simple Cell List " + name
                tree, _ = self.trees(src)
                self.check(src)
                mode, scope = tree.statements[0].arguments
                self.assertEqual((mode.kind, scope.kind), ("SIMPLE", "CELL LIST"))
                value, = scope.arguments
                self.assertEqual(value.source_text, name)
                if name.startswith('"'):
                    self.assertIsInstance(value, ast.StringLiteral)
                    self.assertEqual(value.value, name[1:-1])
                else:
                    self.assertIsInstance(value, ast.TraceName)
                    self.assertEqual(value.name, name)

    def test_invalid_fields(self):
        self.check(HEAD, MISSING, HEAD)
        self.check(HEAD + " ALL cell\nlist", SHAPE, "cell\nlist")
        for body, site in (
            ("MAYBE", "MAYBE"), ('"ALL"', '"ALL"'), ("SIMPLE::suffix", "SIMPLE::suffix"),
            ("XALSO", "XALSO"), ("SIMPLE NONE", "NONE"), ("ALL MIX", "MIX"),
            ("ALL MIX SUBTYPES MIX SUBTYPES", "MIX SUBTYPES"), ("SIMPLE XALSO XALSO", "XALSO"),
            ("SIMPLE WITHIN TOLERANCE XALSO", "XALSO"), ("NONE WITH SUBSTRATE MIX SUBTYPES", "MIX SUBTYPES"),
            ("ALL WITHIN SUBSTRATE", "WITHIN"), ("ALL WITH SUBSTRATEX", "WITH"),
            ("ALL Xalso::opt", "Xalso::opt"), ("ALL CELL LIST A XALSO", "XALSO"),
            ("ALL CELL LIST A extra", "extra"), ("SIMPLE CELL LIST A CELL LIST B", "CELL LIST B"),
            ('NONE CELL LIST ""', '""'),
        ):
            with self.subTest(body=body):
                self.check(HEAD + " " + body, INVALID, site)

    def test_adjacent_statements(self):
        for tail in (" ALL", " SIMPLE WITH SUBSTRATE", " NONE CELL LIST Core::Mixed"):
            for following in ("CELL = COPY M1", "Xalso::a = COPY M1", "WITH { COPY M1 }",
                              "MIX AND Other", "WITH EDGE M1 M2", "LAYER Next 17",
                              "LVS CELL LIST GroupA LeafA", HEAD + " TOLERANCE Mos W 0.1"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        body = HEAD + tail
                        tree, _ = self.trees(body + gap + following)
                        first, second = tree.statements
                        self.assertEqual(first.keywords, HEAD.split())
                        self.assertEqual((first.source_text, second.source_text), (body, following))
                        if following.startswith(HEAD):
                            self.assertEqual(second.keywords, [*HEAD.split(), "TOLERANCE"])

    def test_mode_and_flag_before_prefix_operation(self):
        for tail in ("ALL", "SIMPLE MIX SUBTYPES", "NONE WITHIN TOLERANCE", "ALL WITH SUBSTRATE"):
            with self.subTest(tail=tail):
                body = HEAD + " " + tail
                tree, _ = self.trees(body + " AND A B")
                first, second = tree.statements
                self.assertEqual((first.source_text, second.source_text), (body, "AND A B"))

    def test_missing_fields_do_not_eat_definitions(self):
        for body, code, site in ((HEAD, MISSING, HEAD), (HEAD + " SIMPLE CELL LIST", SHAPE, "CELL LIST")):
            for following in ("TOLERANCE = COPY M1", "Tolerance::Local = COPY M1",
                              "Tolerance { COPY M1 }", "ALL = COPY M1", "LAYER Next 17"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = "LAYER M1 1\n" + body + gap + following
                        tree, _ = self.trees(src)
                        _, first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (body, following))
                        self.check(src, code, site)

    def test_syntax_error_recovery(self):
        for tail, site in (("A, B", ","), ("A + 2", "+"), ("[ Inner = 4 ]", "[")):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    body = HEAD + " ALL CELL LIST " + tail
                    following = "LAYER Next 17"
                    src = body + gap + following
                    self.check(src, "validation.parse_error", site)
                    tree, issues = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in issues], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, following))

    def test_scope_and_conflicts(self):
        default = HEAD + " SIMPLE"
        scoped = HEAD + " ALL XALSO CELL LIST Mixed"
        src = default + "\n" + scoped + "\n" + HEAD + " NONE CELL LIST Other"
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + scoped)
        self.check(src + "\n" + default, DUPLICATE, default)
        self.check(src + "\n" + HEAD + ' ALL CELL LIST "miXed"', CONFLICT, '"miXed"')
        self.check(src + "\n" + HEAD + " NONE CELL LIST mixed", CONFLICT, "mixed")

    def test_conditional_settings(self):
        for tail, code, site in (("", DUPLICATE, HEAD + " NONE"), (" CELL LIST Local", CONFLICT, "Local")):
            a, b = HEAD + " ALL" + tail, HEAD + " NONE" + tail
            src = "#IFDEF OptionA\n" + a + "\n#ELSE\n" + HEAD + " SIMPLE" + tail + "\n#ENDIF"
            self.check(src)
            self.check(src + "\n" + b, code, site)
            self.check("#IFDEF OptionA\n" + a + "\n#ENDIF\n" + b, code, site, strict=False, severity="warning")
