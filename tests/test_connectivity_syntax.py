import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class ConnectivitySyntaxTests(unittest.TestCase):
    def roundtrip(self, source):
        doc = parse(source, strict=True)
        self.assertTrue(doc.structurally_equal(parse(SvrfPrinter().emit(doc), strict=True)))
        return doc.statements

    def test_splices_and_extent(self):
        words = ["CONNECT", "MetA", "MetB", "BY", "V1", "MetC", "MetD"]
        for sep in ("\n", "\r\n", "\r", " /* gap */\n\n", " // gap\r\n"):
            for cut in range(1, len(words)):
                with self.subTest(sep=sep, cut=cut):
                    source = " ".join(words[:cut]) + sep + " ".join(words[cut:])
                    item, following = self.roundtrip(source + "\nLAYER Tail 5")
                    self.assertEqual((item.layers, item.via_layer, following.name),
                                     (["META", "METB", "METC", "METD"], "V1", "TAIL"))
                    self.assertEqual((item.start_offset, item.end_offset), (0, len(source)))

    def test_soft_links_are_external_names(self):
        for spelling, expected in [('mIxEd', 'mIxEd'), ('Group::vSs', 'Group::vSs'),
                                   ('"Rail A"', 'Rail A'), ('"Link"', 'Link'), ('"By"', 'By')]:
            for op, value in (("BY\nV\nLINK\n" + spelling, "V"), ("LINK\n" + spelling + "\nABUT\nALSO", None)):
                with self.subTest(spelling=spelling, op=op):
                    item, = self.roundtrip("SCONNECT\nUpper\nLower\n" + op)
                    self.assertEqual((item.soft, item.layers, item.via_layer, item.link_name, item.abut_also),
                                     (True, ["UPPER", "LOWER"], value, expected, value is None))

    def test_quoted_numeric_and_qualified_operands(self):
        item, = self.roundtrip('CONNECT "COPY"\n"AND" "NET" "LAYOUT" "CONNECT" "BY" 17\n'
                               'BY::upper LINK:portion BY V::\n"CaseSensitive"')
        self.assertEqual(item.layers, ["COPY", "AND", "NET", "LAYOUT", "CONNECT", "BY", "17",
                                       "BY::UPPER", "LINK:PORTION"])
        self.assertEqual(item.via_layer, "V::CaseSensitive")
        for spelling in ("Lib::\nWire", "Lib\n::\nWire", "Lib::\nLAYER", "Lib::LAYER"):
            with self.subTest(spelling=spelling):
                item, = self.roundtrip("CONNECT A B BY " + spelling)
                self.assertEqual(item.via_layer, spelling.replace("\n", "").upper())

    def test_next_statement_is_not_a_layer(self):
        for gap, following, kind in (
            (" ", "LAYER Z 3", ast.LayerDef), (" ", "OUT = COPY A", ast.LayerAssignment),
            ("\n", '"Next" = COPY A', ast.LayerAssignment), ("\n", "BY = A", ast.LayerAssignment),
            (" ", '"Odd Rule" { COPY A }', ast.RuleCheckBlock), ("\n", "7 { COPY A }", ast.RuleCheckBlock),
            ("\n", "BY { COPY A }", ast.RuleCheckBlock), ("\n", "A OR B", ast.BinaryOp),
            ("\n", "COPY A", ast.UnaryOp),
        ):
            with self.subTest(following=following):
                item, other = self.roundtrip("CONNECT X Y" + gap + following)
                self.assertEqual((item.layers, item.end_offset), (["X", "Y"], len("CONNECT X Y")))
                self.assertIsInstance(other, kind)

    def test_error_at_offending_token_and_recovery(self):
        for fragment, offset in (
            ("CONNECT A BY V", "BY"),
            ("CONNECT A B BY V BY W", "BY W"),
            ("SCONNECT A B LINK n LINK m", "LINK m"),
            ("SCONNECT A B ABUT ALSO ABUT ALSO", "ABUT ALSO"),
            ("CONNECT A B BY LINK", "LINK"),
            ('CONNECT A B BY ""', '""'),
            ("SCONNECT A B ABUT", "ABUT"),
            ("SCONNECT A B BY V C", "C"), ("SCONNECT A B LINK n Extra", "Extra"),
            ("CONNECT A B BY Broken::", "Broken"),
        ):
            with self.subTest(fragment=fragment):
                source = fragment + "\nOUT = COPY A"
                with self.assertRaises(ParseError):
                    parse(source, strict=True)
                doc, ds = parse_with_diagnostics(source)
                error, after = doc.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((after.name, error.end_offset), ("OUT", len(fragment)))
                self.assertEqual([(d.code, d.start_offset) for d in ds],
                                 [("parser.parse_error", fragment.rindex(offset))])

    def test_dangling_qualifier_does_not_eat_a_new_statement(self):
        for following, kind in (("LAYER After 4", ast.LayerDef), ("After = A", ast.LayerAssignment),
                                ("After { COPY A }", ast.RuleCheckBlock),
                                ("#IFDEF MODE\nLAYER After 4\n#ENDIF", ast.IfDef)):
            with self.subTest(following=following):
                fragment = "CONNECT A B BY Lib::"
                tree, ds = parse_with_diagnostics(fragment + "\n" + following)
                error, next_stmt = tree.statements
                self.assertEqual((error.end_offset, ds[0].start_offset), (len(fragment), fragment.index("Lib")))
                self.assertIsInstance(next_stmt, kind)
        tree, ds = parse_with_diagnostics("CONNECT A B BY\nCOPY A")
        self.assertIsInstance(tree.statements[1], ast.UnaryOp)
        self.assertIn("next_statement:COPY", ds[0].message)

    def test_guarded_layers_and_partial_directive(self):
        source = ('#IFNDEF OUTER\nCONNECT\nA B\n#ELSE\n#IFDEF_EXP FLAG "^on"\n'
                  'SCONNECT A\nB LINK Rail\n#ELSE\nCONNECT A B BY V\nC\n#ENDIF\n#ENDIF\nLAYER EndLayer 4')
        outer, after = self.roundtrip(source)
        hard, = outer.then_body
        inner, = outer.else_body
        soft, = inner.then_body
        extra, = inner.else_body
        self.assertEqual((outer.negated, hard.layers, soft.link_name, extra.layers, after.name),
                         (True, ["A", "B"], "Rail", ["A", "B", "C"], "ENDLAYER"))
        # Do not silently choose one of two source alternatives as the via.
        incomplete = "CONNECT A B BY\n#IFDEF FLAG\nV1\n#ELSE\nV2\n#ENDIF\nLAYER EndLayer 4"
        tree, ds = parse_with_diagnostics(incomplete)
        self.assertEqual([type(n) for n in tree.statements], [ast.ErrorNode, ast.IfDef, ast.LayerDef])
        self.assertEqual(tree.statements[-1].name, "ENDLAYER")
        self.assertTrue(any(d.code == "parser.parse_error" for d in ds))

    def test_validation_limits_and_soft_only_options(self):
        names = ["N" + str(i) for i in range(34)]
        prefix = "".join(f"LAYER {n} {i}\n" for i, n in enumerate(names)) + "LAYER VX 90\nCONNECT N0\n"
        for source, codes in (
            ("CONNECT " + " ".join(names[:32]), []),
            ("CONNECT " + " ".join(names[:32]) + " BY VX " + names[32], ["too_many_layers"]),
            ("SCONNECT " + " ".join(names[:33]) + " BY VX", []),
            ("SCONNECT " + " ".join(names) + " BY VX", ["too_many_lower_layers"]),
            ("SCONNECT", ["too_few_layers"]), ("CONNECT", ["too_few_layers"]),
            ("SCONNECT N0 N1 N2", ["invalid_layer_count"]),
            ("SCONNECT N0 N1 BY VX ABUT ALSO", ["invalid_abut"]),
            ("CONNECT N0 N1 LINK Rail ABUT ALSO", ["soft_option"]),
            ("SCONNECT N0 N1 LINK MiXeD ABUT ALSO", []),
        ):
            with self.subTest(source=source):
                ds = validate_svrf(prefix + source, strict=True, follow_includes=False).diagnostics
                self.assertEqual([d.code for d in ds], ["semantic.connect." + code for code in codes])

    def test_operand_sites_survive_validation_without_changing_the_tree_shape(self):
        text = ('// \u03b1\r\nLAYER Base 1\r\nCONNECT Base\r\n"Missing A"\r\nBY\r\n'
                '"Missing Via"\r\nMissingB\r\n"Missing A"\r\n')
        raw = parse(text, strict=True).statements[-1]
        self.assertEqual([raw.layer_site(i).source_text for i in range(4)],
                         ["Base", '"Missing A"', "MissingB", '"Missing A"'])
        self.assertEqual(raw.via_site().source_text, '"Missing Via"')
        self.assertEqual(raw.to_dict(False), {"type": "Connect", "soft": False,
                         "layers": ["BASE", "Missing A", "MISSINGB", "Missing A"], "via_layer": "Missing Via",
                         "link_name": None, "abut_also": False})
        self.assertEqual(list(raw.walk()), [raw])
        for strict in (False, True):
            ds = validate_svrf(text, strict=strict, follow_includes=False).diagnostics
            locations = sorted((d.start_offset, d.end_offset, d.snippet, d.code, d.severity) for d in ds)
            expected = []
            for word, start, code in (('"Missing A"', text.index('"Missing A"'), "unknown_layer"),
                                      ('"Missing Via"', text.index('"Missing Via"'), "unknown_via"),
                                      ("MissingB", text.index("MissingB"), "unknown_layer"),
                                      ('"Missing A"', text.rindex('"Missing A"'), "unknown_layer")):
                expected.append((start, start+len(word), word, "semantic.connect."+code, "error" if strict else "warning"))
            self.assertEqual(locations, expected)
        raw.layers[-1] = "REPLACED"
        self.assertIs(raw.layer_site(-1), raw)
        manual = ast.Connect(layers=["X"])
        self.assertIs(manual.layer_site(-1), manual)

    def test_conditional_and_excess_layer_point_to_name(self):
        text = "#IFDEF FLAG\nLAYER X 1\nLAYER V 3\n#ENDIF\nLAYER M 2\nCONNECT M\nSCONNECT M X BY V"
        ds = validate_svrf(text, strict=True, follow_includes=False).diagnostics
        self.assertEqual(sorted((d.code, d.start_offset, d.end_offset) for d in ds),
                         [("semantic.reference.conditional", i, i+1) for i in (text.index("X BY"), text.rindex("V"))])
        for n, soft in ((33, False), (34, True)):
            names = ["Wire" + str(i) for i in range(n)]
            source = ("".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1)) + "LAYER V 90\n"
                      + ("SCONNECT " if soft else "CONNECT ") + " ".join(names) + (" BY V" if soft else ""))
            diag, = validate_svrf(source, strict=True, follow_includes=False).diagnostics
            i = source.rindex(names[-1])
            self.assertEqual((diag.start_offset, diag.end_offset), (i, i+len(names[-1])))
