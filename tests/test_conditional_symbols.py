"""Branch isolation and conservative symbol availability regressions."""

import unittest
import itertools
import random
import tempfile
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf, validate_svrf_file
from svrf_parser.printer import SvrfPrinter
from svrf_parser.semantic import validate_semantics
from svrf_parser.semantic_symbols import SymbolTable, ValidationScope, build_symbol_table
from svrf_parser.diagnostic_postprocess import summarize_conditional_references
from svrf_parser.diagnostics import Diagnostic
from svrf_parser.symbol_availability import Availability, guarded_availability
from audit_sample_corpus import classify_diagnostic


class GuardedAvailabilityTests(unittest.TestCase):
    def test_empty_and_unconditional_definitions(self):
        self.assertEqual(Availability.ABSENT, guarded_availability([], ()))
        self.assertEqual(Availability.DEFINITE, guarded_availability([()], ()))

    def test_exclusive_guard_is_unavailable(self):
        self.assertEqual(Availability.UNAVAILABLE, guarded_availability([((1, True),)], ((1, False),)))

    def test_selected_guard_is_definite(self):
        self.assertEqual(Availability.DEFINITE, guarded_availability([((1, True),)], ((1, True),)))

    def test_unselected_guard_is_conditional(self):
        self.assertEqual(Availability.CONDITIONAL, guarded_availability([((1, True),)], ()))

    def test_both_arms_cover_parent(self):
        paths = [((1, True),), ((1, False),)]
        self.assertEqual(Availability.DEFINITE, guarded_availability(paths, ()))

    def test_nested_alternatives_cover_parent(self):
        paths = [((1, True), (2, True)), ((1, True), (2, False)), ((1, False),)]
        self.assertEqual(Availability.DEFINITE, guarded_availability(paths, ()))

    def test_incomplete_nested_alternatives_are_conditional(self):
        paths = [((1, True), (2, True)), ((1, False),)]
        self.assertEqual(Availability.CONDITIONAL, guarded_availability(paths, ()))

    def test_explicit_unconditional_symbol_tables_remain_supported(self):
        table = SymbolTable(variables={"LIMIT": ast.VariableDef(name="LIMIT")})
        self.assertEqual(Availability.DEFINITE, table.availability(("variables",), "limit"))

    def test_explicit_conditional_symbol_tables_remain_conservative(self):
        table = SymbolTable(conditional_layers={"M1"})
        self.assertEqual(Availability.CONDITIONAL, table.availability(("layers",), "m1"))

    def test_summarizing_preserves_distinct_include_stacks_and_contexts(self):
        notices = [Diagnostic("warning", "semantic.reference.conditional", "Conditional M1",
                              filename="shared.svrf", include_stack=stack,
                              metadata={"symbol": "M1", "reference_context": context})
                   for stack, context in (((), "scalar"), (("root.svrf",), "scalar"), ((), "layer"))]
        self.assertEqual(notices, summarize_conditional_references(notices))


class ConditionalSymbolTests(unittest.TestCase):
    def test_standalone_quoted_layer_in_rule_and_macro_bodies(self):
        for command in ("CHECK_ONE", "DMACRO OPERATION"):
            for known in (False, True):
                src = ('LAYER "Named Wire" 1\n' if known else "") + command+' {\n "Named Wire"\n}'
                ds = validate_svrf(src, follow_includes=False).diagnostics
                start = src.rindex('"Named Wire"')
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                 [] if known else [("semantic.reference.undefined", start, start+12)])

    def test_dfm_property_names_are_not_layer_or_variable_declarations(self):
        for define in ("P = DFM PROPERTY M [ stored_value = 1 ]", "P = DFM TEXT M PROPERTY NUMBER stored_value"):
            for use in ("COPY stored_value", "[PROPERTY advertised\n out = ABS(stored_value)\n]"):
                for ordered in ((define, use), (use, define)):
                    for local in ("", "CHECK_ONE {\n stored_value = COPY M\n COPY stored_value\n}\n"):
                        src = "LAYER M 1\n" + local + "\nLAYER Spacer 9\n".join(ordered)
                        d, = validate_svrf(src, follow_includes=False).diagnostics
                        pos = src.index("stored_value", src.rindex(use))
                        self.assertEqual((d.code, d.start_offset, d.end_offset, d.snippet),
                                         ("semantic.reference."+("local_scope_only" if local else "undefined"),
                                          pos, pos+12, "stored_value"))

    def diagnostics(self, text, **kwargs):
        return validate_semantics(parse(text), **kwargs)

    def codes(self, text, **kwargs):
        return {diag.code for diag in self.diagnostics(text, **kwargs)}

    def test_repeated_guarded_layer_lookups(self):
        define = "#IFDEF FLAG\nLAYER WIRE 17\n#ENDIF\n"
        for condition, expected in (("#IFDEF FLAG", []), ("#IFNDEF FLAG", ["unavailable_branch"]),
                                    ("#IFDEF OTHER", ["conditional"])):
            use = "#IFDEF INNER\n" + condition + "\nR { COPY WIRE }\n#ENDIF\n#ENDIF\n"
            for src in (define + use, use + define):
                for strict in (False, True):
                    ds = self.diagnostics(src, strict=strict)
                    self.assertEqual([(d.code, d.snippet, d.severity) for d in ds],
                                     [("semantic.reference." + e, "WIRE", "error" if strict else "warning") for e in expected])
        self.assertFalse(self.codes(define + "#IFNDEF FLAG\nLAYER WIRE 18\n#ENDIF\nR { COPY WIRE }"))

    def test_guard_changes_and_ordinary_value_comparisons(self):
        define = "#IFDEF MODE red\nLAYER WIRE 17\n#ENDIF\n"
        use = "#IFDEF MODE RED\nR { COPY WIRE }\n#ENDIF"
        for barrier, expected in (("", set()), ("#DEFINE OTHER 1\n", set()),
                                  ("#DEFINE MODE blue\n", set()),
                                  ("#UNDEFINE MODE\n", set()),
                                  ("#DEFINE MODE red\n", {"semantic.reference.conditional"}),
                                  ("INCLUDE config_fragment\n", {"semantic.reference.conditional"})):
            self.assertEqual(self.codes(define + barrier + use), expected)
        self.assertFalse(self.codes("#IFDEF MODE\nLAYER WIRE 17\n#ENDIF\n" + use))
        self.assertEqual(self.codes(define + use.replace("MODE RED", "MODE blue")), {"semantic.reference.unavailable_branch"})
        self.assertFalse(self.codes('#IFDEF_EXP MODE "^red"\nLAYER WIRE 17\n#ENDIF\n'
                                    '#IFDEF_EXP MODE "^red"\nCOPY WIRE\n#ENDIF'))
        self.assertEqual(self.codes('#IFDEF_EXP MODE "^red"\nLAYER WIRE 17\n#ENDIF\n'
                                    '#IFDEF_EXP MODE "^RED"\nCOPY WIRE\n#ENDIF'), {"semantic.reference.conditional"})
        self.assertFalse(self.codes(define + use.replace("MODE RED", 'MODE "Red"')))
        self.assertFalse(self.codes(define.replace("MODE red", 'MODE "Low Power"') + use.replace("MODE RED", 'MODE "LOW POWER"')))

    def test_macro_effects_preserve_only_proven_predicates(self):
        prefix = "LAYER BASE 1\n#IFDEF MODE FAST\nGATE = COPY BASE\n#ENDIF\n"
        suffix = "#IFDEF MODE FAST\nDEVICE R GATE BASE(P) BASE(N)\n#ENDIF"
        pure = "DMACRO DUP SRC DST { DST = COPY SRC }\n"
        mutation = "DMACRO DUP SRC DST {\n#IFDEF X\n#UNDEFINE MODE\n#ENDIF\n}\n"
        call = "CMACRO DUP BASE AUX\n"
        for definition in (pure, "#IFDEF SIDE\n" + pure + "#ELSE\n" + pure + "#ENDIF\n",
                           "#ENCRYPT\n" + pure + "#ENDCRYPT\n"):
            self.assertFalse(self.codes(prefix + definition + call + suffix))
        for definition in (mutation, "#IFDEF SIDE\n" + pure + "#ELSE\n" + mutation + "#ENDIF\n",
                           "#IFDEF SIDE\n" + pure + "#ENDIF\n",
                           "DMACRO DUP SRC DST {\n#DECRYPT\nopaque\n#ENDCRYPT\n}\n",
                           "DMACRO DUP SRC DST {\nINCLUDE fragment\n}\n", ""):
            with self.subTest(definition=definition):
                src = prefix + definition + call + suffix
                start = src.index("GATE", src.index("DEVICE R"))
                self.assertIn(("semantic.reference.conditional", start, start + len("GATE")),
                              [(d.code, d.start_offset, d.end_offset) for d in self.diagnostics(src)])
        self.assertIn("semantic.reference.conditional", self.codes(prefix + pure + "CMACRO DUP BASE\n" + suffix))

    def test_undefining_shell_targets_preserves_case_and_namespace(self):
        for name, target in (("$mixedFlag", "$mixedFlag"), ('$"flag with space"', "$flag with space"), ('"file flag"', "file flag")):
            src = "#UNDEFINE " + name
            tree = parse(src, strict=True)
            self.assertEqual(tree.statements[0].arguments, [target])
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        decl = "#IFDEF $mixedFlag\nLAYER WIRE 17\n#ENDIF\n"
        use = "#IFNDEF $mixedFlag\nR { COPY WIRE }\n#ENDIF"
        for name, code in (("$mixedFlag", "conditional"), ("$MIXEDFLAG", "unavailable_branch"), ("mixedFlag", "unavailable_branch")):
            self.assertEqual(self.codes(decl+"#UNDEFINE "+name+"\n"+use), {"semantic.reference."+code})
        self.assertFalse(self.codes("#DEFINE FLAG 1\n#UNDEFINE $FLAG\n#IFDEF FLAG\nLAYER WIRE 17\n#ENDIF\n#IFDEF FLAG\nCOPY WIRE\n#ENDIF"))
        for s in ("#UNDEFINE", "#UNDEFINE $", "#UNDEFINE FLAG extra"):
            self.assertIn("semantic.preprocessor.undefine_name", self.codes(s))

    def test_guarded_layer_across_expanded_includes_reports_physical_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, defs, use = (Path(tmp)/n for n in ("top", "decls", "check"))
            defs.write_bytes(b'#IFDEF F\r\nLAYER WIRE 17\r\n#ENDIF\r\n')
            root.write_bytes(b'INCLUDE decls\r\nINCLUDE check\r\n')
            for guard, wanted in (("#IFDEF F", []), ("#IFNDEF F", ["semantic.reference.unavailable_branch"])):
                use.write_bytes(("#IFDEF G\r\n"+guard+"\r\nR { COPY WIRE }\r\n#ENDIF\r\n#ENDIF\r\n").encode())
                ds = validate_svrf_file(root, strict=True, run_directory=tmp).diagnostics
                self.assertEqual([(d.code, d.filename, d.include_stack, d.line, d.col, d.snippet) for d in ds],
                                 [(code, str(use), (str(root),), 3, 10, "WIRE") for code in wanted])

    def test_guarded_variable_order_is_not_layer_forward_visibility(self):
        decl = "#IFDEF F\nVARIABLE STEP 2\n#ENDIF\n"
        use = "#IFDEF G\n#IFDEF F\nVARIABLE SIZEVAL STEP\n#ENDIF\n#ENDIF\n"
        self.assertFalse(self.codes(decl + use))
        self.assertEqual(self.codes(use + decl), {"semantic.variable.before_definition"})
        self.assertEqual(self.codes(decl + use.replace("#IFDEF F", "#IFNDEF F")), {"semantic.reference.unavailable_branch"})

    def test_mutations_do_not_run_in_a_sibling_branch(self):
        decl = "#IFDEF F\nLAYER WIRE 17\n#ENDIF\n"
        use = "#IFDEF F\nR { COPY WIRE }\n#ENDIF\n"
        for mutation in ("#UNDEFINE F", "#DEFINE F 1", "INCLUDE unknown", "#IFDEF NEST\n#UNDEFINE F\n#ENDIF"):
            branch = "#IFDEF OPT\n"+mutation+"\n#ELSE\n"+use+"#ENDIF\n"
            self.assertFalse(self.codes(decl+branch))
            self.assertEqual(self.codes(decl+branch+use.replace("R {", "LATE {")), {"semantic.reference.conditional"})
        self.assertFalse(self.codes(decl+"#IFDEF OPT\n#DEFINE UNRELATED 1\n#ENDIF\n"+use))
        shared = ("#IFDEF OPT\nR_A {\n#ELSE\nR_B {\n#ENDIF\n"
                  "#IFDEF F\nCOPY WIRE\n#ENDIF\n#UNDEFINE F\n}\n")
        self.assertFalse(self.codes(decl + shared))

    def test_generated_layer_declarations_against_configurations(self):
        rng = random.Random(407)
        names = ("F", "G", "H", "MODE", "MODE red", "MODE BLUE")
        configs = [(*flags, mode is not None, mode == "red", mode == "blue")
                   for flags in itertools.product((False, True), repeat=3) for mode in (None, "red", "blue", "other")]
        def term():
            return [(i, rng.choice((False, True))) for i in rng.sample(range(6), rng.randint(1, 4))]
        def emit(path, row):
            for k, side in reversed(path):
                row = ("#IFDEF " if side else "#IFNDEF ") + names[k] + "\n" + row + "\n#ENDIF"
            return row
        def active(path):
            return {i for i, cfg in enumerate(configs) if all(cfg[k] == side for k, side in path)}
        for i in range(80):
            defs, path = [term() for _ in range(1+i%4)], term()
            scopes = set().union(*(active(t) for t in defs))
            needed = active(path)
            # A declaration in a contradictory path does not introduce a symbol.
            expected = set() if needed <= scopes else {"semantic.reference.conditional" if needed & scopes
                       else "semantic.reference.unavailable_branch" if scopes else "semantic.reference.undefined"}
            if any(active(a) & active(b) for a, b in itertools.combinations(defs, 2)):
                expected.add("semantic.duplicate_layer")
            text = "\n".join([emit(path, "R { COPY WIRE }"), *(emit(t, "LAYER WIRE 17") for t in defs)])
            with self.subTest(case=i):
                self.assertEqual(self.codes(text, strict=True), expected)

    def test_variable_does_not_leak_from_then_to_else(self):
        text = "#IFDEF FEATURE\nVARIABLE LIMIT 1\n#ELSE\nVARIABLE OTHER LIMIT\n#ENDIF\n"
        diags = self.diagnostics(text)
        self.assertEqual(["semantic.reference.unavailable_branch"], [diag.code for diag in diags])
        self.assertEqual(4, diags[0].line)
        self.assertEqual("LIMIT", diags[0].metadata["symbol"])

    def test_variable_does_not_leak_from_else_to_then(self):
        text = "#IFDEF FEATURE\nVARIABLE OTHER LIMIT\n#ELSE\nVARIABLE LIMIT 1\n#ENDIF\n"
        self.assertEqual({"semantic.reference.unavailable_branch"}, self.codes(text))

    def test_ifndef_has_same_isolation(self):
        text = "#IFNDEF FEATURE\nVARIABLE LIMIT 1\n#ELSE\nVARIABLE OTHER LIMIT\n#ENDIF\n"
        self.assertEqual({"semantic.reference.unavailable_branch"}, self.codes(text))

    def test_conditional_variable_after_join_is_not_definite(self):
        text = "#IFDEF FEATURE\nVARIABLE LIMIT 1\n#ENDIF\nVARIABLE OTHER LIMIT\n"
        self.assertEqual({"semantic.reference.conditional"}, self.codes(text))

    def test_variable_defined_in_all_branches_is_definite_after_join(self):
        text = "#IFDEF FEATURE\nVARIABLE LIMIT 1\n#ELSE\nVARIABLE LIMIT 2\n#ENDIF\nVARIABLE OTHER LIMIT\n"
        self.assertEqual(set(), self.codes(text, strict=True))

    def test_outer_variable_remains_definite_after_partial_redefinition(self):
        text = "VARIABLE LIMIT 1\n#IFDEF FEATURE\nVARIABLE LIMIT 2\n#ENDIF\nVARIABLE OTHER LIMIT\n"
        self.assertEqual(set(), self.codes(text, strict=True))

    def test_order_is_checked_inside_compatible_branch(self):
        text = "#IFDEF FEATURE\nVARIABLE OTHER LIMIT\nVARIABLE LIMIT 1\n#ENDIF\n"
        self.assertEqual({"semantic.variable.before_definition"}, self.codes(text))

    def test_variables_still_enter_in_source_order_after_join(self):
        text = "VARIABLE OTHER LIMIT\n#IFDEF FEATURE\nVARIABLE LIMIT 1\n#ELSE\nVARIABLE LIMIT 2\n#ENDIF\n"
        self.assertEqual({"semantic.variable.before_definition"}, self.codes(text))

    def test_forward_layer_is_visible_in_its_own_branch(self):
        text = "#IFDEF FEATURE\nCOPY M1\nLAYER M1 1\n#ENDIF\n"
        self.assertEqual(set(), self.codes(text, strict=True))

    def test_forward_layer_is_not_visible_in_exclusive_branch(self):
        text = "#IFDEF FEATURE\nCOPY M1\n#ELSE\nLAYER M1 1\n#ENDIF\n"
        self.assertEqual({"semantic.reference.unavailable_branch"}, self.codes(text))

    def test_layer_defined_in_all_branches_allows_forward_reference(self):
        text = "COPY M1\n#IFDEF FEATURE\nLAYER M1 1\n#ELSE\nLAYER M1 2\n#ENDIF\n"
        self.assertEqual(set(), self.codes(text, strict=True))

    def test_nested_partial_definition_is_conditional_after_outer_join(self):
        text = "#IFDEF A\n#IFDEF B\nVARIABLE LIMIT 1\n#ENDIF\n#ELSE\nVARIABLE LIMIT 2\n#ENDIF\nVARIABLE OTHER LIMIT\n"
        self.assertEqual({"semantic.reference.conditional"}, self.codes(text))

    def test_conditional_macro_is_reported_outside_its_branch(self):
        text = "#IFDEF FEATURE\nDMACRO CHECK A {}\n#ENDIF\nCMACRO CHECK M1\n"
        self.assertEqual({"semantic.reference.conditional"}, self.codes(text))

    def test_macro_forward_reference_inside_its_branch_remains_valid(self):
        text = "#IFDEF FEATURE\nCMACRO CHECK M1\nDMACRO CHECK A { COPY A }\n#ENDIF\n"
        self.assertEqual(set(), self.codes(text, strict=True))

    def test_rule_placeholders_do_not_predeclare_conditional_assignments(self):
        text = "LAYER M1 1\nR {\n#IFDEF FEATURE\nTMP = COPY M1\n#ELSE\nCOPY TMP\n#ENDIF\n}\n"
        self.assertEqual({"semantic.reference.unavailable_branch"}, self.codes(text))

    def test_guarded_forward_layers_stay_inside_their_rule_or_macro(self):
        d = "#IFDEF F\nTMP = COPY A\n#ENDIF\n"
        u = "#IFDEF G\n#IFDEF F\nCOPY TMP\n#ENDIF\n#ENDIF\n"
        for head in ("R {\n", "DMACRO WORK ARG {\n"):
            for body in (d+u, u+d):
                self.assertFalse(self.codes("LAYER A 1\n"+head+body+"}\n"))
            s = "LAYER A 1\n"+head+d+u.replace("#IFDEF F", "#IFNDEF F")+"}\nOTHER { COPY TMP }\n"
            self.assertEqual([d.code for d in self.diagnostics(s)],
                             ["semantic.reference.unavailable_branch", "semantic.reference.local_scope_only"])

    def test_correlated_macro_signatures_and_preprocessor_directives(self):
        define = "#IFDEF F\nDMACRO M A {}\n#ELSE\nDMACRO M A B {}\n#ENDIF\n"
        self.assertFalse(self.codes(define + "#IFDEF F\nCMACRO M A\n#ENDIF"))
        self.assertEqual(self.codes(define + "#IFNDEF F\nCMACRO M A\n#ENDIF"), {"semantic.macro.argument_count"})
        self.assertFalse(self.codes("#IFDEF F\n#DEFINE X 1\n#ENDIF\n#IFNDEF F\n#DEFINE X 2\n#ENDIF"))
        self.assertFalse(self.codes("#IFDEF F\n#DEFINE X 1\n#ENDIF\n#IFDEF F\n#UNDEFINE X\n#ENDIF\n#DEFINE X 2"))
        self.assertFalse(self.codes("#IFDEF F\n#DEFINE X 1\n#ENDIF\n#IFNDEF F\n#UNDEFINE X\n#ENDIF\n"
                                    "#DEFINE X 2\n#IFNDEF X 2\nCOPY Missing\n#ENDIF"))

    def test_runtime_if_scopes_are_joined_only_after_all_arms(self):
        conditional = ast.IfExpr(
            condition=ast.NumberLiteral(value=1),
            then_body=[ast.VariableDef(name="LIMIT", values=[ast.NumberLiteral(value=1)])],
            else_body=[ast.VariableDef(name="OTHER", values=[ast.LayerRef(name="LIMIT")])],
        )
        diags = validate_semantics(ast.Program(statements=[conditional]))
        self.assertEqual(["semantic.reference.scalar_undefined"], [diag.code for diag in diags])

    def test_runtime_if_without_else_has_an_empty_alternative(self):
        program = ast.Program(statements=[
            ast.IfExpr(condition=ast.NumberLiteral(value=1), then_body=[
                ast.VariableDef(name="LIMIT", values=[ast.NumberLiteral(value=1)])]),
            ast.VariableDef(name="OTHER", values=[ast.LayerRef(name="LIMIT")]),
        ])
        self.assertEqual(["semantic.reference.conditional"], [d.code for d in validate_semantics(program)])

    def test_strict_promotes_conditional_finding(self):
        text = "#IFDEF FEATURE\nVARIABLE LIMIT 1\n#ENDIF\nVARIABLE OTHER LIMIT\n"
        result = validate_svrf(text, strict=True, unresolved_policy="practical",
                               symbol_manifest={"scalar_parameters": ["LIMIT"]})
        self.assertFalse(result.valid)
        self.assertEqual(["semantic.reference.conditional"], [d.code for d in result.errors])

    def test_conditional_symbols_are_not_preloaded_as_definite(self):
        table, _ = build_symbol_table(parse("#IFDEF FEATURE\nLAYER M1 1\n#ENDIF\n").statements)
        scope = ValidationScope.from_symbol_table(table)
        self.assertFalse(scope.knows_layer_like("M1"))
        self.assertEqual(Availability.CONDITIONAL, scope.availability(("layers",), "m1"))

    def test_practical_mode_groups_notices_without_manifest_suppression(self):
        text = "#IFDEF FEATURE\nLAYER M1 1\n#ENDIF\nA = COPY M1\nB = COPY M1\n"
        result = validate_svrf(text, unresolved_policy="practical", symbol_manifest={"layer_like_symbols": ["M1"]})
        notices = [d for d in result.warnings if d.code == "semantic.reference.conditional"]
        self.assertEqual(1, len(notices))
        self.assertEqual(2, notices[0].metadata["occurrence_count"])
        self.assertEqual(4, notices[0].line)
        self.assertEqual("semantic_conditional_symbol", classify_diagnostic(notices[0]))
        self.assertEqual(0, result.policy_summary.manifest_resolved_count)

    def test_strict_mode_keeps_all_conditional_findings(self):
        text = "#IFDEF FEATURE\nLAYER M1 1\n#ENDIF\nA = COPY M1\nB = COPY M1\n"
        result = validate_svrf(text, strict=True, unresolved_policy="practical")
        notices = [d for d in result.errors if d.code == "semantic.reference.conditional"]
        self.assertEqual(2, len(notices))

    def test_strict_policy_keeps_all_notices_without_promoting_severity(self):
        text = "#IFDEF FEATURE\nLAYER M1 1\n#ENDIF\nA = COPY M1\nB = COPY M1\n"
        result = validate_svrf(text, unresolved_policy="strict")
        self.assertEqual(2, len(result.warnings))
        self.assertEqual([], result.errors)


if __name__ == "__main__":
    unittest.main()
