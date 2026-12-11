import json
import os
import subprocess
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from svrf_parser import ast, validate_svrf_file
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


SINK = "DMACRO Sink Q { COPY 1 }\n"
DIVIDE = SINK + "DMACRO Inner P { CMACRO Sink (12 / P) }\nDMACRO Wrap X { CMACRO Inner X }\n"
DOMAIN = "semantic.numeric.domain"
VARIABLE = "semantic.macro.numeric_variable"


class MacroNumbers(CrossParserChecks):
    def test_groups_have_a_distinct_type_and_location(self):
        for call in ("CMACRO M MixedId (MAX(2, (1 + 4)))", "FMACRO M(MixedId (MAX(2, (1 + 4))))"):
            tree, _ = self.trees(call)
            name, arg = tree.statements[0].arguments
            self.assertEqual(name.name, "MIXEDID")
            self.assertIsInstance(arg, ast.MacroNumericArgument)
            self.assertEqual((arg.source_text, arg.expression.source_text), ("(MAX(2, (1 + 4)))", "MAX(2, (1 + 4))"))
            self.assertIn("MixedId", SvrfPrinter().emit(tree))
        self.trees("DMACRO M P { COPY 1 }\nLAYER Seed 1\nDEVICE T Seed CMACRO M (MAX(1,2)) NETLIST MODEL Tag")
        self.trees("CMACRO M (2\n+ 3)")

    def test_external_names_are_not_numeric_constants(self):
        for expression, code, site in (("valueId", None, ""), ("(valueId)", VARIABLE, "valueId"),
                ("(valueId * 2)", VARIABLE, "valueId"), ("-valueId", "semantic.macro.argument_expression", "-valueId"),
                ("(ABS(1,2))", "semantic.numeric.arity", "ABS(1,2)"),
                ("(mystery(2))", "semantic.numeric.function", "mystery(2)"),
                ("(1 / 0)", DOMAIN, "1 / 0"), ("(SQRT(-3))", DOMAIN, "SQRT(-3)"),
                ('("4")', "semantic.numeric.expression", '"4"'), ("(-5 % 2)", None, "")):
            for call in ("CMACRO Sink " + expression, "FMACRO Sink(" + expression + ")",
                         "LAYER Seed 1\nDEVICE Element Seed CMACRO Sink " + expression):
                self.check(SINK + "#USING KEYWORD FMACRO\nVARIABLE valueId 4\n" + call, code, site)

    def test_forwarding_through_top_rule_inline_and_device_calls(self):
        for template in ("CMACRO Wrap {}", "RuleA {{ CMACRO Wrap {} }}", "Out = CMACRO Wrap {}",
                         "FMACRO Wrap({})", "LAYER Seed 1\nDEVICE Part Seed CMACRO Wrap {}"):
            prefix = DIVIDE + "#USING KEYWORD FMACRO\nVARIABLE BoundId 4\n"
            for actual, code in (("(MAX(3,4))", None), ("BoundId", VARIABLE), ('"2"', VARIABLE), ("(4 - 4)", DOMAIN)):
                self.check(prefix+template.format(actual), code, actual)
        self.check(DIVIDE)
        dual = SINK + "DMACRO Fraction A B { CMACRO Sink (A / B) }\n"
        self.check(dual+"CMACRO Fraction 15 0",DOMAIN,"0")

    def test_included_device_reports_the_actual_in_its_physical_file(self):
        with TemporaryDirectory() as tmp:
            entry, child = Path(tmp) / "root", Path(tmp) / "body"
            entry.write_bytes((DIVIDE + 'LAYER Seed 1\nINCLUDE "body"\n').encode())
            for actual, code in (("0", DOMAIN), ("(3-3)", DOMAIN), ("VariableId", VARIABLE)):
                src = "DEVICE Part Seed CMACRO Wrap " + actual + "\n"
                child.write_bytes(src.encode())
                start = src.index(actual)
                want = [(code, child.name, [entry.name], start, start + len(actual))]
                ds = validate_svrf_file(entry, strict=True, run_directory=tmp, classify_external=False).diagnostics
                self.assertEqual([(d.code, Path(d.filename).name, [Path(f).name for f in d.include_stack],
                                   d.start_offset, d.end_offset) for d in ds], want)
                if exe := os.getenv("SVRF_NATIVE_EXE"):
                    p = subprocess.run([Path(exe).resolve(), "--strict", "--validate", "--no-classify-external",
                                        "--diagnostics", "--origins", str(entry)], cwd=tmp, capture_output=True, timeout=25)
                    self.assertEqual(p.returncode, 1)
                    self.assertEqual([(d["code"], Path(d["filename"]).name, [Path(f).name for f in d["include_stack"]],
                                       d["start_offset"], d["end_offset"]) for d in json.loads(p.stdout)], want)

    def test_case_and_number_survive_formatting_and_substitution(self):
        p = ("LAYOUT CASE YES\nSOURCE CASE YES\nLVS COMPARE CASE TYPES\n"
             "DMACRO SetTrace D N { TRACE PROPERTY D x y SCALE N UNITS \"nm\" }\n"
             "DMACRO WrapNum D V { CMACRO SetTrace D (V * 2) }\n")
        for actual in ("(2)", "(MAX(1,2))"):
            src = p + "CMACRO WrapNum ChipId " + actual + "\nTRACE PROPERTY CHIPID x z"
            tree, _ = self.trees(src)
            self.check(src)
            self.check(SvrfPrinter().emit(tree))
        self.check(p+"CMACRO WrapNum ChipId (1 - 1)", "semantic.trace_property.number", "(1 - 1)")

    def test_alternative_definitions_with_an_independent_truth_oracle(self):
        worlds = {0, 1, 2, 3}
        guards = (("", worlds), ("#IFDEF A", {1,3}), ("#IFNDEF A", {0,2}),
                  ("#IFDEF B", {2,3}), ("#IFNDEF B", {0,1}))
        def wrap(guard, body):
            return guard + "\n" + body + "\n#ENDIF\n" if guard else body + "\n"
        for strict in (False, True):
            cases = []
            for (guard, a), (use, b), numerator in product(guards, guards, (0, 12)):
                definition = "DMACRO Divide P { CMACRO Sink ("+str(numerator)+" / P) }"
                if guard:
                    definition = guard+"\n"+definition+"\n#ELSE\nDMACRO Divide P { COPY 1 }\n#ENDIF"
                src = SINK + definition + "\n" + wrap(use, "CMACRO Divide (5 - 5)")
                offset = src.index("(5 - 5)")
                want = [(DOMAIN, "error" if strict or b <= a else "warning", offset, offset+7)] if a & b else []
                cases.append((src, want))
            check_matrix(self, cases, strict=strict)

    def test_invocation_predicates_bind_names_values_and_declaration_guards(self):
        body = ("DMACRO Gate Which State P {\n#IFDEF Which State\n"
                "CMACRO Sink (12 / P)\n#ENDIF\n}\n")
        call = "CMACRO Gate ModeX Fast 0"
        for head, expected in (("#IFNDEF ModeX", None), ("#IFDEF ModeX Slow", None),
                               ("#IFDEF ModeX Fast", "error"), ("#IFDEF ModeX", "warning")):
            src = SINK + body + head + "\n" + call + "\n#ENDIF"
            self.check(src, DOMAIN if expected else None, "0", strict=False, severity=expected)
        # The similarly named guard outside a definition is not a formal parameter.
        src = (SINK+"#IFDEF OuterKey\nDMACRO Gate OuterKey P {\n#IFNDEF OuterKey\n"
               "CMACRO Sink (1 / P)\n#ENDIF\n}\n#ELSE\nDMACRO Gate OuterKey P { COPY 1 }\n#ENDIF\n"
               "#IFDEF OuterKey\n#IFNDEF Different\nCMACRO Gate Different 0\n#ENDIF\n#ENDIF")
        self.check(src, DOMAIN, "0", strict=False)

    def test_repeated_forwarding_does_not_require_expanding_every_call(self):
        rows = [SINK, "DMACRO Level0 V {CMACRO Sink (1/V)}"]
        for i in range(1,65):
            call = f"CMACRO Level{i-1} V"
            rows.append(f"DMACRO Level{i} V {{\n{call}\n{call}\n}}")
        rows.append("CMACRO Level64 (7-7)")
        self.check("\n".join(rows), DOMAIN, "(7-7)")
