"""Preprocessor reachability and macro effects, without environment lookup."""

from itertools import product

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.preprocessor_guards import GuardIndex
from svrf_parser.semantic_symbols import build_symbol_table
from svrf_parser.symbol_availability import Availability
from tests.parser_checks import CrossParserChecks, check_matrix


BASE = "LAYER Base 1\n"
DECL = "#IFDEF Mode\nWire = COPY Base\n#ENDIF\n"
USE = "#IFDEF Mode\nCheck { COPY Wire }\n#ENDIF"
CONDITIONAL = "semantic.reference.conditional"
UNDEFINED = "semantic.reference.undefined"


class ControlEffects(CrossParserChecks):
    def test_literal_truth_table(self):
        cases = []
        for control, directive, value, invert in product(
            ("Mode", "$mixedFlag"), ("#UNDEFINE", "#DEFINE", "#DEFINE blue", '#DEFINE "Blue Sky"'),
            ("", "BLUE", "red", '"blue SKY"'), (False, True)
        ):
            op, _, assigned = directive.partition(" ")
            prefix = BASE + f"{op} {control} {assigned}\n"
            test = "#IFNDEF" if invert else "#IFDEF"
            src = prefix + f"{test} {control} {value}\nCOPY FirstMissing\n#ELSE\nCOPY SecondMissing\n#ENDIF"
            equal = not value or value.casefold() == assigned.casefold()
            active = (op == "#DEFINE" and equal) != invert
            missing = "FirstMissing" if active else "SecondMissing"
            start = src.index(missing)
            cases.append((src, [(UNDEFINED, "warning", start, start+len(missing))]))
        check_matrix(self, cases)

    def test_shell_names_keep_case_and_namespace(self):
        for name in ("$mixedFlag", '$"Flag label"'):
            source = BASE + f"#DEFINE {name} Ready\n#IFNDEF {name} ready\nCOPY Missing\n#ENDIF"
            tree, _ = self.trees(source)
            self.assertEqual(tree.statements[1].name, name.replace('"', ""))
            self.assertEqual(len(tree.statements[2].then_body), 1)
            self.check(source)
        self.check(BASE + "#DEFINE $Flag 1\n#DEFINE $FLAG 2\n#DEFINE FLAG 3\n"
                   "#UNDEFINE $Flag\n#IFNDEF $FLAG 2\nCOPY Missing\n#ENDIF")
        self.check(BASE + "#DEFINE $Flag\n#UNDEFINE $FLAG\n#DEFINE $Flag")
        self.check(BASE + "#DEFINE $", "semantic.define.missing_name", "#DEFINE $")

    def test_latest_definition_controls_value_and_symbol(self):
        for name in ("MODE", "$mixedFlag"):
            for guard in ("", f"#IFDEF {name}\n"):
                src = BASE + f"#DEFINE {name} Old\n{guard}#DEFINE {name} New\n"
                if guard:
                    src += "#ENDIF\n"
                src += f"#IFNDEF {name} NEW\nCOPY Missing\n#ENDIF"
                self.check(src)
                table, issues = build_symbol_table(parse(src, strict=True).statements)
                self.assertFalse(issues)
                self.assertEqual(table.preprocessor[name].value.upper(), "NEW")
                self.assertEqual(table.definition_paths["preprocessor", name], [frozenset()])

    def test_value_dollar_is_literal(self):
        for assigned, expected in (("$Tint", '"$tINT"'), ('"$Tint"', "$tint"), ("pre$Tint", "PRE$tINT")):
            self.check(BASE + f"#DEFINE Mode {assigned}\n#IFNDEF Mode {expected}\nCOPY Missing\n#ENDIF")
            self.check(BASE + f"#DEFINE Mode {assigned}\n#IFDEF Mode other\nCOPY Missing\n#ENDIF")

    def test_overlapping_conditional_writes(self):
        src = "#DEFINE Mode Initial\n" + "".join(
            f"#IFDEF A{i}\n#IFDEF B{i}\n#DEFINE Mode V{i}\n#ENDIF\n#ENDIF\n"
            for i in range(100)
        ) + "#IFDEF Stop\n#UNDEFINE Mode\n#ENDIF"
        tree = parse(src, strict=True)
        table, issues = build_symbol_table(tree.statements)
        self.assertFalse(issues)
        stop = id(tree.statements[-1])
        self.assertEqual(table.availability(("preprocessor",), "Mode"), Availability.CONDITIONAL)
        self.assertEqual(table.availability(("preprocessor",), "Mode", [(stop, True)]), Availability.UNAVAILABLE)
        self.assertEqual(table.availability(("preprocessor",), "Mode", [(stop, False)]), Availability.DEFINITE)
        self.assertEqual(len(table._control_writes["MODE"]), 102)

    def test_rollback_and_unknown_inputs(self):
        prefix = BASE + "#DEFINE Mode\n#IFDEF Side\n#UNDEFINE Mode\n"
        arms = "#IFDEF Mode\nCOPY WrongA\n#ENDIF\n#ELSE\n#IFNDEF Mode\nCOPY WrongB\n#ENDIF\n#ENDIF\n"
        self.check(prefix + arms)
        # Both arms must remain possible after a conditional change.
        for name in ("#IFDEF", "#IFNDEF"):
            self.check(prefix + arms + name + " Mode\nCOPY Missing\n#ENDIF", UNDEFINED, "Missing")
        for control in ("#IFNDEF $external", "#IFDEF $external"):
            self.check(BASE + control + "\nCOPY Missing\n#ENDIF", UNDEFINED, "Missing")
        self.check(BASE + "#DEFINE Mode\nINCLUDE unknown\n#IFNDEF Mode\nCOPY Missing\n#ENDIF",
                   UNDEFINED, "Missing")

    def test_nested_calls_bind_at_invocation(self):
        leaf = "DMACRO Leaf Src { COPY Src }\n"
        wrapper = "DMACRO Wrap X { CMACRO Leaf X }\n"
        call = "CMACRO Wrap Base\n"
        for declarations in (
            wrapper + leaf, leaf + wrapper,
            wrapper + "#IFDEF Side\n" + leaf + "#ELSE\n" + leaf + "#ENDIF\n",
            wrapper + "DMACRO Leaf Src {\n#DEFINE Other 1\n COPY Src\n}\n",
            wrapper + "DMACRO Leaf Src {\n#IFDEF Side\n#UNDEFINE Other\n#ENDIF\n COPY Src\n}\n",
        ):
            self.check(BASE + DECL + declarations + call + USE)
        for op in ("#DEFINE Mode 1", "#UNDEFINE Mode"):
            declarations = wrapper + f"DMACRO Leaf Src {{\n{op}\n COPY Src\n}}\n"
            self.check(BASE + DECL + declarations + call + USE, CONDITIONAL, "Wire", False, "warning")

    def test_calls_in_expressions_can_change_controls(self):
        for name in ("Mode", "$mixedFlag"):
            prefix = ("#USING KEYWORD FMACRO\n" + BASE + f"#DEFINE {name}\n"
                      f"DMACRO Wipe X {{\n#UNDEFINE {name}\nCOPY X\n}}\n"
                      "DMACRO Pure X { COPY X }\n")
            tail = f"\n#IFNDEF {name}\nCOPY Missing\n#ENDIF"
            for expr in ("CMACRO Wipe Base", "FMACRO Wipe(Base)", "COPY (CMACRO Wipe Base)",
                         "Base AND FMACRO Wipe(Base)"):
                with self.subTest(name=name, expr=expr):
                    self.check(prefix + "Out = " + expr + tail, UNDEFINED, "Missing")
                    self.check(prefix + "Out = " + expr.replace("Wipe", "Pure") + tail)
            # An invalid numeric argument still contains a preprocessor call.
            nested = "CMACRO Wipe Base"
            src = prefix + f"Out = CMACRO Pure ({nested})" + tail
            start, missing = src.index(nested), src.index("Missing")
            self.check_diagnostics(src, [
                ("semantic.numeric.expression", "error", start, start + len(nested)),
                (UNDEFINED, "error", missing, missing + len("Missing")),
            ])

    def test_ambiguous_aliases_and_cycles_stay_unknown(self):
        for text in (
            "DMACRO Leaf X { COPY X }\nDMACRO Wrap Leaf { CMACRO Leaf Base }\n",
            "DMACRO Wrap X {\n#DEFINE X 1\n}\n",
            "DMACRO Wrap X { CMACRO Missing X }\n",
            "DMACRO Wrap X { CMACRO Leaf X }\nDMACRO Leaf X { CMACRO Wrap X }\n",
            "DMACRO Wrap X { CMACRO Leaf X }\nDMACRO Leaf A B { COPY A }\n",
            "DMACRO Wrap X { CMACRO Leaf X }\n#IFDEF Side\nDMACRO Leaf X { COPY X }\n#ENDIF\n",
        ):
            src = BASE + DECL + text + "CMACRO Wrap Base\n" + USE
            ds = validate_svrf(src, follow_includes=False).diagnostics
            self.assertIn((CONDITIONAL, src.rindex("Wire")), [(d.code, d.start_offset) for d in ds])
            self.check_diagnostics(src, [(d.code, d.severity, d.start_offset, d.end_offset) for d in ds], False)

    def test_deep_calls_and_shared_callees(self):
        # Use a DAG, not recursion or expansion of exponentially many calls.
        chain = [ast.DMacro("M0")]
        for i in range(1, 1300):
            chain.append(ast.DMacro(f"M{i}", body=[ast.MacroCall(name=f"M{i-1}") for _ in range(2)]))
        before, after = parse(DECL + USE, strict=True).statements
        guards = GuardIndex([before, *chain, ast.MacroCall(name="M1299"), after])
        self.assertIs(guards.arm(guards.root, id(before), True), guards.arm(guards.root, id(after), True))
