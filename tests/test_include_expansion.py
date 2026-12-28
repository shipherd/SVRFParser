"""Textual INCLUDE expansion and original-source diagnostic coverage."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from svrf_parser import ast, parse_file, validate_svrf, validate_svrf_file, is_valid_svrf_file


class IncludeExpansionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def validate(self, text, *, strict=True):
        root = self.write("deck.15a", text)
        return validate_svrf_file(root, strict=strict, run_directory=self.root)

    def assertValid(self, result):
        self.assertTrue(result.valid, result.diagnostics)

    def test_rule_body_fragment_is_inserted_before_parsing(self):
        child = self.write("body.13a", "TMP = COPY M1\nINT TMP < WIDTH")
        result = self.validate('LAYER M1 1\nVARIABLE WIDTH 0.1\nR {\nINCLUDE "body.13a"\n}\n')
        self.assertValid(result)
        operation = result.program.statements[2].body[1]
        self.assertEqual(str(child), operation.filename)
        self.assertEqual(2, operation.line)
        self.assertEqual("INT TMP < WIDTH", operation.source_text)
        self.assertEqual(len("TMP = COPY M1\n"), operation.start_offset)

    def test_thickness_equation_can_cross_include_files(self):
        part = self.write("part", "Include = std::frexp(1,&Exp)\nInclude(Exp)\n#INCLUDE end-equation")
        end = self.write("end-equation", "Result = Include\n]")
        tail = self.write("tail", "LAYER Tail 11")
        r = self.validate("LAYER Wire 8\nPEX THICKNESS Wire EQN [\nInclude = 1\nINCLUDE part\nINCLUDE tail")
        self.assertEqual(r.diagnostics, [])
        _, eq, layer = r.program.statements
        self.assertEqual((layer.name, layer.filename), ("TAIL", str(tail)))
        a, b, c, d = eq.body
        self.assertEqual((a.target.name, b.target.name, c.name, d.value.name), ("Include",)*4)
        self.assertEqual((b.filename, b.target.source_text, c.filename), (str(part), "Include", str(part)))
        self.assertEqual((d.filename, d.source_text, d.include_stack[-1]),
                         (str(end), "Result = Include", str(part)))

    def test_include_can_supply_partial_rule_header_and_numeric_expression(self):
        self.write("header", "R {\n")
        self.write("expression", "(2 + 3) * 4")
        self.assertValid(self.validate('LAYER M1 1\nINCLUDE header\nCOPY M1\n}\n'))
        result = self.validate('LAYER M1 1\nVARIABLE X (\nINCLUDE expression\n)\n')
        self.assertValid(result)
        self.assertEqual("*", result.program.statements[1].values[0].op)

    def test_geometry_clause_values_keep_their_included_positions(self):
        child = self.write("options", 'EDGE COUNT 14\nRDB "NotOpened.Out"')
        result = self.validate("LAYER W 1\nR {\nDFM COG W ELLIPSEDEN > .5\nINCLUDE options\nCOPY W\n}")
        issue, = result.diagnostics
        self.assertEqual((issue.code,issue.filename,issue.snippet), ("semantic.cog.edges",str(child),"14"))
        dest = result.program.statements[1].body[0].modifiers[1].arguments[0]
        self.assertEqual((dest.value,dest.filename,dest.line), ("NotOpened.Out",str(child),2))

    def test_nested_include_uses_one_run_directory(self):
        self.write("sub/first", "INCLUDE second\n")
        self.write("second", "LAYER M1 1\n")
        self.assertValid(self.validate('INCLUDE sub/first\nR { COPY M1 }\n'))

    def test_measurement_constraints_and_report_keep_include_origins(self):
        child = self.write("metric-options", "WIDTH1 > 3\nRDB ONLY MiXeD.Out STEP 2")
        r = self.validate("LAYER W 1\nR { DFM MEASURE W SPACE < 2\nINCLUDE metric-options\nCOPY W }")
        issue, = r.diagnostics
        self.assertEqual((issue.code,issue.filename,issue.snippet), ("semantic.measure.window",str(child),"STEP 2"))
        op, copy = r.program.statements[1].body
        width = op.modifiers[0].arguments[-1]
        dest = op.modifiers[1].arguments[0]
        self.assertEqual((width.kind,width.filename,width.line), ("WIDTH1",str(child),1))
        self.assertEqual((dest.value,dest.filename,dest.line,copy.op), ("MiXeD.Out",str(child),2,"COPY"))

    def test_offgrid_restriction_from_include_points_to_the_mask(self):
        child = self.write("grid-piece", "  UnknownGridMask ABSOLUTE\n")
        result = self.validate("LAYER W 1\nX = OFFGRID W 2 INSIDE OF LAYER\nINCLUDE grid-piece\n")
        restriction, = result.program.statements[-1].expression.modifiers
        mask, mode = restriction.arguments
        self.assertEqual((mask.filename, mask.source_text, mode.kind), (str(child), "UnknownGridMask", "ABSOLUTE"))
        issue, = result.diagnostics
        self.assertEqual((issue.code, issue.filename, issue.line, issue.col, issue.snippet),
                         ("semantic.reference.external_candidate", str(child), 1, 3, "UnknownGridMask"))

    def test_shared_directional_step_from_include_keeps_physical_location(self):
        child=self.write("grid-tail","// shared measurement\r\nLEFT 1 (-2) FACE\r\n")
        head="OFFGRID DIRECTIONAL W INSIDE OF LAYER M"
        r=self.validate(f"LAYER W 1\nLAYER M 2\nR {{\n#IFDEF F\n{head} EDGE\n#ELSE\n{head}\n#ENDIF\nINCLUDE grid-tail\n}}")
        choice,=r.program.statements[-1].body
        step=choice.rows[0].arguments[1]
        issue,=r.diagnostics
        self.assertEqual((step.filename,step.source_text,step.line),(str(child),"(-2)",2))
        self.assertEqual((issue.code,issue.filename,issue.line,issue.col,issue.snippet),
                         ("semantic.directional_grid.distance",str(child),2,8,"(-2)"))

    def test_conditional_grid_row_uses_the_included_source(self):
        payload = "// \u03bc\r\n#IFDEF F\r\nTOP 1 0\r\n#ELSE\r\nRIGHT 1 (-2)\r\n#ENDIF\r\n"
        child = self.write("grid-choice", payload)
        result = self.validate("LAYER W 1\nLAYER M 2\nR {\nOFFGRID DIRECTIONAL W INSIDE OF LAYER M\n"
                               "INCLUDE grid-choice\nBOTTOM 1 0\n}")
        op, = result.program.statements[-1].body
        choice, tail = op.modifiers
        self.assertEqual((choice.filename, choice.else_body[0].arguments[1].source_text, tail.kind),
                         (str(child),"(-2)","BOTTOM"))
        d, = result.diagnostics
        self.assertEqual((d.code,d.filename,d.start_offset,d.line,d.col),
                         ("semantic.directional_grid.distance",str(child),payload.index("(-2)"),5,9))

    def test_analyze_measurement_uses_its_physical_formula_source(self):
        payload="// \u03bc\r\n[COUNT(M) / AREA()] < 5\r\n"
        child=self.write("statistic",payload)
        r=self.validate('LAYER W 1\nLAYER M 2\nR {\nDFM ANALYZE W WINDOW 4\nINCLUDE statistic\nCOMMENT "end"\n}')
        op,=r.program.statements[-1].body
        window,formula,comment=op.modifiers
        operand,=formula.expression.left.args
        self.assertEqual((operand.filename,operand.source_text,formula.constraints[0].filename,window.kind,comment.kind),
                         (str(child),"M",str(child),"WINDOW","COMMENT"))
        d,=r.diagnostics
        self.assertEqual((d.code,d.filename,d.start_offset,d.end_offset,d.line,d.col),
                         ("semantic.analyze.measurement_layer",str(child),payload.index("M"),payload.index("M")+1,2,8))

    def test_group_fields_have_physical_origins(self):
        payload = '// \u03bc\r\n  b?C "/NoFlags/i"\r\n'
        child = self.root / "members"
        child.write_bytes(payload.encode("utf8"))
        result = self.validate('GROUP Family A?X\nINCLUDE members\n#USING REGEXP GROUP')
        group = result.program.statements[0]
        self.assertEqual(group.members,["A?X","B?C","/NoFlags/i"])
        self.assertEqual((group.member_site(1).filename,group.member_site(1).source_text),(str(child),"b?C"))
        d, = result.diagnostics
        start = payload.index('"')
        self.assertEqual((d.code,d.filename,d.line,d.col,d.start_offset,d.end_offset),
                         ("semantic.group.regex_delimiter",str(child),2,7,start,start+len('"/NoFlags/i"')))

    def test_shift_axes_keep_distinct_sources(self):
        child = self.write("axis", "// movement\r\n(-Missing)")
        result = self.validate("LAYER W 1\nR {\nSHIFT W BY 4\nINCLUDE axis\nCOPY W\n}")
        op, following = result.program.statements[1].body
        x, y = op.modifiers[0].arguments
        issue, = result.diagnostics
        self.assertEqual((x.value, x.filename, y.filename, y.source_text, following.op),
                         (4, str(self.root / "deck.15a"), str(child), "(-Missing)", "COPY"))
        self.assertEqual((issue.code, issue.filename, issue.line, issue.snippet),
                         ("semantic.reference.scalar_undefined", str(child), 2, "Missing"))

    def test_edge_selector_keeps_included_layer_origin(self):
        child = self.write("selector", "// operand\r\n(Missing)")
        r = self.validate("LAYER A 1\nR {\nENC A\nINCLUDE selector\n< 1\nCOPY A\n}")
        op, following = r.program.statements[1].body
        plain, sel = op.operands
        self.assertEqual((plain.filename, sel.filename, sel.source_text, sel.layer.source_text, following.op),
                         (str(self.root / "deck.15a"), str(child), "(Missing)", "Missing", "COPY"))
        d, = r.diagnostics
        self.assertEqual((d.code,d.filename,d.line,d.snippet), ("semantic.reference.external_candidate",str(child),2,"Missing"))

    def test_guarded_measurement_report_from_include(self):
        child = self.write("guard-report", '// field\r\nRDB ONLY "DoNotOpen.out" MAXIMUM (3 - 3)')
        r = self.validate("LAYER W 1\nR {\nDFM MEASURE W WIDTH < 2\n#IFDEF OPT\nINCLUDE guard-report\n#ENDIF\nCOPY W\n}")
        d, = r.diagnostics
        self.assertEqual((d.code,d.filename,d.line,d.snippet), ("semantic.measure.maximum",str(child),2,"(3 - 3)"))
        op, following = r.program.statements[1].body
        report, = op.modifiers[1].then_body
        dest, limit = report.arguments
        self.assertEqual((dest.value,dest.filename,limit.arguments[0].line,following.op), ("DoNotOpen.out",str(child),2,"COPY"))

    def test_size_restriction_preserves_include_origins(self):
        child = self.write("limits","// restriction\r\nOUTSIDE OF MissingRegion\nSTEP (1 - 1)")
        r = self.validate("LAYER A 1\nCheck {\nSIZE A BY 2\nINCLUDE limits\nCOPY A\n}")
        op,keep = r.program.statements[1].body
        by,region = op.modifiers
        self.assertEqual((by[1].filename,region.filename,region.layer.source_text,region.step.line,keep.op),
                         (str(self.root/"deck.15a"),str(child),"MissingRegion",3,"COPY"))
        self.assertEqual({(d.code,d.filename,d.line,d.snippet) for d in r.diagnostics},
                         {("semantic.reference.external_candidate",str(child),2,"MissingRegion"),
                          ("semantic.size.step",str(child),3,"(1 - 1)")})

    def test_intermediate_expression_ranges_after_include_expansion(self):
        long_sum = " + ".join(["D"] * 80)
        child = self.write("counts", "// child\nDFM HISTOGRAM dist A PROPERTY metric\nBINS (" + long_sum + " + 0.5)")
        r = self.validate("LAYER W 1\nVARIABLE D 2\nA = DFM PROPERTY W [metric = AREA(W)]\nR {\nINCLUDE counts\n}")
        op, = r.program.statements[-1].body
        expr, = op.modifiers[-1].arguments
        self.assertEqual((expr.left.filename, expr.left.line, expr.left.source_text), (str(child), 3, long_sum))
        self.assertEqual((expr.left.left.filename, expr.left.left.source_text), (str(child), long_sum[:-4]))

    def test_default_include_base_is_cwd_not_the_rule_file_directory(self):
        run_dir = self.root / "run"
        run_dir.mkdir()
        self.write("run/defs", "LAYER M1 1\n")
        deck = self.write("rules/deck", "INCLUDE defs\nR { COPY M1 }\n")
        original_cwd = Path.cwd()
        try:
            os.chdir(run_dir)
            self.assertTrue(is_valid_svrf_file(deck, strict=True))
        finally:
            os.chdir(original_cwd)

    def test_missing_include_is_reported_inside_conditional_macro_and_plaintext_block(self):
        for text in (
            '#IFDEF ENABLE\nINCLUDE missing\n#ENDIF\nLAYER M1 1\n',
            'DMACRO CHECK {\nINCLUDE missing\n}\nLAYER M1 1\n',
            '#ENCRYPT\nINCLUDE missing\nLAYER M1 1\n#ENDCRYPT\n',
        ):
            with self.subTest(text=text):
                result = self.validate(text)
                self.assertIn("validation.include.missing_file", {d.code for d in result.errors})

    def test_only_expand_includes_in_plaintext_or_outside_a_wrapper(self):
        self.write("defs", "LAYER M1 1\n")
        self.write("more", "LAYER M2 2\n")
        self.write("last", "LAYER M3 3\n")
        source = (
            "#ENCRYPT #ENDCRYPT\nINCLUDE defs\n"
            "#DECRYPT\n|opaque #ENDCRYPT|\n#ENDCRYPT_extra\nINCLUDE missing\n#ENDCRYPT\n"
            "#ENCRYPT\nINCLUDE more\n#INCLUDE last\n#ENDCRYPT\n"
        )
        result = self.validate(source)
        self.assertValid(result)
        empty, layer, opaque, plain = result.program.statements
        self.assertEqual(["opaque", "opaque", "plaintext"],
                         [block.parse_status for block in (empty, opaque, plain)])
        self.assertEqual("M1", layer.name)
        self.assertEqual(["M2", "M3"], [item.name for item in plain.body])
        self.assertEqual("INCLUDE more\n#INCLUDE last", plain.content)

    def test_nested_semantic_diagnostic_preserves_original_location_and_stack(self):
        middle = self.write("mid", "INCLUDE leaf\n")
        leaf = self.write("leaf", "// comment\nVARIABLE SECOND FIRST * 0.5\n")
        result = self.validate('INCLUDE mid\nVARIABLE FIRST 4\n')
        diagnostic = next(d for d in result.errors if d.code == "semantic.variable.before_definition")
        self.assertEqual(str(leaf), diagnostic.filename)
        self.assertEqual(2, diagnostic.line)
        self.assertIn("FIRST", diagnostic.snippet)
        self.assertEqual((str(self.root / "deck.15a"), str(middle)), diagnostic.include_stack)

    def test_parse_and_lexer_errors_are_mapped_to_child_file(self):
        for content, expected_code in (("VARIABLE X (\n", "validation.parse_error"), ("LAYER M1 1\n|\n", "validation.lexer_error")):
            with self.subTest(content=content):
                child = self.write("bad", content)
                result = self.validate('LAYER M2 2\nINCLUDE bad\n')
                diagnostic = next(d for d in result.errors if d.code == expected_code)
                self.assertEqual(str(child), diagnostic.filename)
                self.assertEqual((str(self.root / "deck.15a"),), diagnostic.include_stack)

    def test_repeated_include_has_occurrence_specific_stack(self):
        first = self.write("first", "INCLUDE leaf\n")
        second = self.write("second", "INCLUDE leaf\n")
        leaf = self.write("leaf", "TMP = COPY MISSING\n")
        result = self.validate('INCLUDE first\nINCLUDE second\n', strict=False)
        diagnostics = [d for d in result.warnings if (d.metadata or {}).get("symbol") == "MISSING"]
        self.assertEqual(2, len(diagnostics))
        self.assertEqual(str(leaf), diagnostics[0].filename)
        self.assertEqual((str(self.root / "deck.15a"), str(first)), diagnostics[0].include_stack)
        self.assertEqual((str(self.root / "deck.15a"), str(second)), diagnostics[1].include_stack)

    def test_include_precedes_block_comments_but_not_line_comments(self):
        result = self.validate('/*\nINCLUDE missing\n*/\nLAYER M1 1\n')
        self.assertIn("validation.include.missing_file", {d.code for d in result.errors})
        self.assertValid(self.validate('// INCLUDE missing\nLAYER M1 1\n'))
        self.write("commented", "LAYER M2 2\n")
        result = self.validate('/*\nINCLUDE commented\n*/\nLAYER M1 1\n')
        self.assertValid(result)
        self.assertEqual(["M1"], [s.name for s in result.program.statements])

    def test_plaintext_encrypted_include_is_parsed_and_keeps_raw_payload(self):
        child = self.write("defs", "LAYER M1 1\n")
        result = self.validate('#DECRYPT\nINCLUDE defs\n#ENDCRYPT\nR { COPY M1 }\n')
        self.assertValid(result)
        block = result.program.statements[0]
        self.assertEqual("INCLUDE defs", block.content)
        self.assertEqual("plaintext", block.parse_status)
        self.assertEqual(str(child), block.body[0].filename)
        self.assertEqual((str(self.root / "deck.15a"),), block.body[0].include_stack)

    def test_opaque_encrypted_payload_is_not_expanded(self):
        result = self.validate('#ENCRYPT\nabc@!xyz\nINCLUDE missing\n#ENDCRYPT\nLAYER M1 1\n')
        self.assertValid(result)
        self.assertEqual("opaque", result.program.statements[0].parse_status)

    def test_protected_macro_includes_use_actual_parent_and_original_source(self):
        leaf = self.write("only_copy", "// comment\r\nCOPY X")
        src = ("DMACRO M X {\n#DECRYPT\nIF (1) {\n#INCLUDE only_copy\n} ELSE { COPY X }\n#ENDCRYPT\n}\n"
               "R {\n#ENCRYPT\nNoise\n#INCLUDE unread\n#ENDCRYPT\n}")
        result = self.validate(src)
        self.assertFalse(any(d.code.startswith("validation.include.") for d in result.diagnostics), result.diagnostics)
        plain, = result.program.statements[0].body
        self.assertIn("#INCLUDE only_copy", plain.content)
        cond, = plain.body
        item, = cond.then_body
        self.assertEqual((item.op, item.operand.name, item.filename, item.line, item.col, item.source_text),
                         ("COPY", "X", str(leaf), 2, 1, "COPY X"))
        self.assertEqual(result.program.statements[1].body[0].parse_status, "opaque")
        top = self.validate("#ENCRYPT\nIF (1) {\n#INCLUDE unread\n} ELSE { COPY X }\n#ENDCRYPT\nLAYER Tail 1")
        self.assertFalse(any(d.code.startswith("validation.include.") for d in top.diagnostics))
        self.assertEqual(top.program.statements[0].parse_status, "opaque")

    def test_same_protected_fragment_has_occurrence_specific_include_authority(self):
        from svrf_parser.include_resolver import expand_includes
        self.write("macro-head", "DMACRO M X {")
        leaf = self.write("only_copy", "// child\r\nCOPY X")
        macro = "INCLUDE macro-head\nINCLUDE frag\n}\n"
        top = "INCLUDE frag\n"
        for macro_first, spelling in ((False, "#INCLUDE"), (True, "#INCLUDE"), (False, "INCLUDE"), (True, "INCLUDE")):
            fragment = self.write("frag", f"#DECRYPT\nIF (1) {{\n{spelling} only_copy\n}} ELSE {{ COPY X }}\n#ENDCRYPT")
            src = macro+top if macro_first else top+macro
            root = self.write("deck.15a", src)
            expanded = expand_includes(src, str(root), run_directory=self.root)
            self.assertEqual(expanded.source_map.text.count(spelling+" only_copy"), 1)
            result = self.validate(src)
            declarations = result.program.statements
            opaque, host = declarations[::-1] if macro_first else declarations
            self.assertEqual((opaque.parse_status, opaque.body), ("opaque", []))
            plain, = host.body
            op, = plain.body[0].then_body
            self.assertEqual((plain.parse_status, op.op, op.filename, op.line), ("plaintext", "COPY", str(leaf), 2))
            self.assertEqual(op.include_stack, (str(root), str(fragment)))

    def test_embedded_cell_list_and_filename_includes_are_not_rule_files(self):
        result = self.validate('VARIABLE CELLS\nINCLUDE absent.list\nDRC RESULTS DATABASE\nINCLUDE absent.config\nLAYER M1 1\n')
        self.assertValid(result)
        self.assertTrue(result.program.statements[0].values[0].embedded)
        self.assertTrue(result.program.statements[1].arguments[0].embedded)

    def test_follow_includes_false_and_parse_file_preserve_include_nodes(self):
        deck = self.write("deck.15a", "INCLUDE absent\nLAYER M1 1\n")
        result = validate_svrf_file(deck, strict=True, follow_includes=False)
        self.assertValid(result)
        self.assertIsInstance(result.program.statements[0], ast.Include)
        self.assertIsInstance(parse_file(deck).statements[0], ast.Include)

    def test_anonymous_text_can_use_explicit_run_directory(self):
        self.write("defs", "LAYER M1 1\n")
        self.assertValid(validate_svrf("INCLUDE defs\nR { COPY M1 }\n", strict=True, run_directory=self.root))

    def test_environment_path_preserves_case(self):
        self.write("defs", "LAYER M1 1\n")
        with patch.dict(os.environ, {"MixedEnv": str(self.root)}):
            self.assertValid(self.validate('INCLUDE "$MixedEnv/defs"\n'))

    def test_invalid_include_syntax_is_a_diagnostic(self):
        for include in ('INCLUDE ""', 'INCLUDE "broken', 'INCLUDE one two', 'INCLUDE "one" "two"'):
            with self.subTest(include=include):
                result = self.validate(include + "\nLAYER M1 1\n")
                self.assertIn("validation.include.invalid_syntax", {d.code for d in result.errors})

    def test_newline_variants_preserve_include_locations(self):
        self.write("defs", "LAYER M1 1\n")
        for newline in ("\n", "\r\n", "\r"):
            with self.subTest(newline=newline):
                text = newline.join(("VARIABLE WIDTH 0.1", "INCLUDE defs", "R { COPY M1 }", ""))
                self.assertValid(validate_svrf(text, run_directory=self.root, strict=True))

    def test_file_apis_keep_physical_offsets_in_plaintext_encrypted_includes(self):
        content = "LAYER M1 1\r\nLAYER M2 2"
        source = "/* first\r\n   second */\r\n#ENCRYPT\r\n" + content + "\r\n#ENDCRYPT\r\n"
        child = self.write("definitions", source)
        root = self.write("parent", "INCLUDE definitions\r\nR { COPY M2 }")
        result = validate_svrf_file(root, strict=True, run_directory=self.root)
        self.assertValid(result)
        for block in (parse_file(child, strict=True).statements[0], result.program.statements[0]):
            self.assertEqual(content, block.content)
            layer = block.body[1]
            self.assertEqual((5, 1), (layer.line, layer.col))
            self.assertEqual(source.index("LAYER M2"), layer.start_offset)
            self.assertEqual("LAYER M2 2", source[layer.start_offset:layer.end_offset])

    def test_variable_order_is_checked_across_include_boundaries(self):
        self.write("defs", "VARIABLE WIDTH 0.1\n")
        self.assertValid(self.validate('INCLUDE defs\nLAYER M1 1\nR { INT M1 < WIDTH }\n'))
        result = self.validate('LAYER M1 1\nR { INT M1 < WIDTH }\nINCLUDE defs\n')
        self.assertIn("semantic.variable.before_definition", {d.code for d in result.errors})

    def test_empty_and_comment_only_include_files_are_allowed(self):
        self.write("empty", "")
        self.write("comment", "// no statements\n")
        self.assertValid(self.validate('INCLUDE empty\nINCLUDE comment\nLAYER M1 1\n'))

    def test_missing_include_in_rule_body_is_not_silently_ignored(self):
        result = self.validate('LAYER M1 1\nR {\nINCLUDE missing\nCOPY M1\n}\n')
        self.assertIn("validation.include.missing_file", {d.code for d in result.errors})

    def test_parent_locations_after_include_are_not_shifted(self):
        self.write("defs", "// extra lines\n\nLAYER M1 1\n")
        result = self.validate('INCLUDE defs\nVARIABLE X FUTURE * 2\nVARIABLE FUTURE 1\n')
        diagnostic = next(d for d in result.errors if d.code == "semantic.variable.before_definition")
        self.assertEqual(str(self.root / "deck.15a"), diagnostic.filename)
        self.assertEqual(2, diagnostic.line)
        self.assertEqual((), diagnostic.include_stack)

    def test_include_target_must_be_a_regular_file(self):
        (self.root / "directory").mkdir()
        result = self.validate('INCLUDE directory\nLAYER M1 1\n')
        self.assertIn("validation.include.missing_file", {d.code for d in result.errors})

    def test_point_diagnostic_at_child_boundary_is_not_the_entire_file(self):
        child = self.write("bad", "[/*\nLAYER M1 1\n")
        result = self.validate("TVF FUNCTION Abc\nINCLUDE bad\n")
        diagnostic = next(d for d in result.errors if d.code == "validation.lexer_error")
        self.assertEqual(str(child), diagnostic.filename)
        self.assertEqual((1, 1, 1, 1), (diagnostic.line, diagnostic.col, diagnostic.end_line, diagnostic.end_col))
        self.assertEqual((0, 0), (diagnostic.start_offset, diagnostic.end_offset))
        self.assertEqual("[/*", diagnostic.snippet)

    def test_illegal_character_has_a_one_character_range_in_child(self):
        child = self.write("bad", "|\nLAYER M1 1\n")
        result = self.validate('LAYER M2 2\nINCLUDE bad\n')
        diagnostic = next(d for d in result.errors if d.code == "validation.lexer_error")
        self.assertEqual(str(child), diagnostic.filename)
        self.assertEqual((1, 1, 1, 2), (diagnostic.line, diagnostic.col, diagnostic.end_line, diagnostic.end_col))
        self.assertEqual((0, 1), (diagnostic.start_offset, diagnostic.end_offset))
        self.assertEqual("|", diagnostic.snippet)

    def test_connect_operand_can_live_in_a_different_file_than_its_statement(self):
        for nl in ("\n", "\r", "\r\n"):
            prefix = nl.join(("// \u03b1", "LAYER U 1", "CONNECT U", ""))
            root_text = prefix + "INCLUDE mid" + nl + "LAYER Tail 4" + nl
            middle = self.write("mid", "INCLUDE child")
            child_text = nl.join(('// \u03b2', '"Missing A" BY "Missing Via"', 'MissingB'))
            child = self.write("child", child_text)
            with self.subTest(nl=nl):
                check = self.validate(root_text)
                item = check.program.statements[1]
                root = str(self.root / "deck.15a")
                self.assertEqual((item.filename, item.source_text), (root, "CONNECT U" + nl))
                self.assertEqual((item.layer_site(0).filename, item.layer_site(0).source_text), (root, "U"))
                for d in check.diagnostics:
                    self.assertEqual((d.filename, d.include_stack), (str(child), (root, str(middle))))
                    self.assertEqual(child_text[d.start_offset:d.end_offset], d.snippet)
                self.assertEqual(sorted((d.code, d.snippet) for d in check.diagnostics),
                                 [("semantic.connect.unknown_layer", '"Missing A"'),
                                  ("semantic.connect.unknown_layer", "MissingB"),
                                  ("semantic.connect.unknown_via", '"Missing Via"')])

    def test_and_mode_and_its_diagnostic_keep_the_included_source(self):
        child = self.write("option", "// \u03b2\r\nNOT CONNECTED")
        result = self.validate("LAYER M 1\r\nLAYER N 2\r\nX = M AND N CONNECTED\r\nINCLUDE option\r\n")
        site = result.program.statements[2].expression.modifier_site(1)
        diag, = result.diagnostics
        self.assertEqual((site.filename, site.line, site.source_text), (str(child), 2, "NOT CONNECTED"))
        self.assertEqual((diag.code, diag.filename, diag.snippet),
                         ("semantic.boolean.mode_conflict", str(child), "NOT CONNECTED"))
        self.assertEqual((diag.start_offset, diag.end_offset), (site.start_offset, site.end_offset))

    def test_deck_level_diagnostics_belong_to_the_original_root(self):
        root_source = "INCLUDE mid\r\n// \u2603\r\n"
        self.write("mid", "INCLUDE child")
        for child, code, full in (("  ", "empty_input", False), ("// comment", "no_statements", False),
                                  ("COPY X\n", "no_svrf_constructs", True),
                                  ("LAYER X 1\n" + "COPY X\n"*5, "low_svrf_ratio", True)):
            with self.subTest(code=code):
                self.write("child", child)
                source = root_source if code != "empty_input" else "INCLUDE mid\r\n"
                r = self.validate(source, strict=False)
                d, = (d for d in r.errors if d.code == "validation."+code)
                self.assertEqual((d.filename, d.include_stack), (str(self.root / "deck.15a"), ()))
                self.assertEqual((d.start_offset, d.end_offset, d.line, d.col, d.end_line, d.end_col),
                                 (0, len(source) if full else 0, 1, 1, 3 if full else 1, 1))

    def test_point_snippet_uses_svrf_line_breaks(self):
        leaf = self.write("child", "// \u2028 still a comment\r\n| here\r")
        error, = self.validate("INCLUDE child\n").errors
        self.assertEqual((error.filename, error.line, error.snippet), (str(leaf), 2, "| here"))


if __name__ == "__main__":
    unittest.main()
