from itertools import product

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks, check_matrix


TRACE = "semantic.trace_property."
DEFINE = "DMACRO Install DeviceId PropId { TRACE PROPERTY DeviceId PropId result }\n"


def guarded(head, text):
    return f"{head}\n{text}\n#ENDIF\n" if head else text + "\n"


class ConfigurationMacros(CrossParserChecks):
    def test_forwarded_actuals_and_source_tree(self):
        wrap = "DMACRO Wrap D P { CMACRO Install D P }\n"
        call = "CMACRO Wrap Mixed wIdTh"
        direct = "TRACE PROPERTY mixed WIDTH value"
        self.check(DEFINE + wrap + call + "\n" + direct, TRACE + "duplicate_rule", "WIDTH")
        src = direct + "\n" + call + "\n" + wrap + DEFINE
        self.check(src, TRACE + "duplicate_rule", "wIdTh")
        tree, _ = self.trees(src)
        self.assertEqual([type(n) for n in tree.statements],
                         [ast.TraceProperty, ast.MacroCall, ast.DMacro, ast.DMacro])
        self.check(DEFINE + direct)
        literal = "DMACRO Emit { TRACE PROPERTY Mixed width another }\n"
        self.check(literal + direct + "\nCMACRO Emit", TRACE + "duplicate_rule", "CMACRO Emit")

    def test_argument_kinds_and_local_diagnostics(self):
        scale = "DMACRO SetScale F U { TRACE PROPERTY Part p b SCALE F UNITS U }\n"
        self.check(scale + 'CMACRO SetScale 2 "nm"')
        self.check(scale + 'CMACRO SetScale (1 - 1) "nm"', TRACE + "number", "(1 - 1)")
        self.check(scale + "CMACRO SetScale 3 bareUnit", TRACE + "units", "bareUnit")
        static = "DMACRO SetScale Unused { TRACE PROPERTY Part p b SCALE 1 UNITS bareUnit }\n"
        self.check(static + "CMACRO SetScale foo", TRACE + "units", "bareUnit")
        mode = "DMACRO Compare Opt { TRACE PROPERTY Part X Y Opt }\nCMACRO Compare STRING\n"
        self.check(mode + "TRACE PROPERTY Part X Z\nTRACE PROPERTY Part x out STRING",
                   TRACE + "duplicate_rule", "x")
        broken = mode.replace("CMACRO Compare STRING", "CMACRO Compare SCALE")
        self.check(broken + "TRACE PROPERTY Kept src dst", "semantic.macro.configuration_syntax",
                   "CMACRO Compare SCALE")

    def test_global_providers_and_invocation_private_names(self):
        provider = ("DMACRO Provider ListId MemId { LVS CELL LIST ListId MemId\n"
                    "VIRTUAL CONNECT DEPTH ALL }\n")
        self.check("VIRTUAL CONNECT NAME NetA CELL LIST GroupA\nCMACRO Provider GroupA CellB\n" + provider)
        self.check("DMACRO Use ListId { VIRTUAL CONNECT NAME NetA CELL LIST ListId }\n"
                   "VIRTUAL CONNECT DEPTH ALL\nCMACRO Use MissingList",
                   "semantic.virtual_connect.cell_list", "MissingList")
        private = ('DMACRO Place MemId { LVS CELL LIST "LOCAL(scope)" MemId\n'
                   'TRACE PROPERTY Chip X Y CELL LIST "LOCAL(scope)" }\n')
        self.check(private + "CMACRO Place CellA\nCMACRO Place CellB")
        policy = ("DMACRO Policy { LAYOUT CASE YES\nSOURCE CASE YES\nLVS COMPARE CASE TYPES }\n")
        self.check(policy + "TRACE PROPERTY chip w q\nCMACRO Policy\nTRACE PROPERTY Chip w q")

    def test_functional_and_alternative_definitions(self):
        call = "FMACRO Install(Part, Prop)"
        explicit = "TRACE PROPERTY Part PROP another"
        self.check(DEFINE + call + "\n" + explicit, "semantic.macro.fmacro_not_enabled", call)
        self.check(DEFINE + "#USING KEYWORD FMACRO\n" + call + "\n" + explicit,
                   TRACE + "duplicate_rule", "PROP")
        branches = ("#IFDEF Flag\nDMACRO Use P {TRACE PROPERTY Device P Q}\n"
                    "#ELSE\nDMACRO Use P {TRACE PROPERTY Other P Q}\n#ENDIF\nCMACRO Use W\n")
        self.check(branches + "TRACE PROPERTY Device w R", TRACE + "duplicate_rule", "w", False, "warning")
        self.check(branches + "#IFNDEF Flag\nTRACE PROPERTY Device w R\n#ENDIF")

    def test_guarded_invocations_and_cutoff_worlds(self):
        worlds = {0, 1, 2, 3}
        guards = [("", worlds), ("#IFDEF A", {1,3}), ("#IFNDEF A", {0,2}),
                  ("#IFDEF B", {2,3}), ("#IFNDEF B", {0,1})]
        defs = ("DMACRO AddIf Switch {\n#IFDEF Switch\nTRACE PROPERTY Part width q\n#ENDIF\n}\n"
                "DMACRO Stop { TRACE PROPERTY NO }\n")
        for strict in (False, True):
            cases = []
            for (use, u), (stop, s) in product(guards, repeat=2):
                src = defs + guarded(use, "CMACRO AddIf A") + guarded(stop, "CMACRO Stop") + "TRACE PROPERTY Part WIDTH q"
                conflict = (u & {1, 3}) - s
                offset = src.index("WIDTH")
                want = [(TRACE + "duplicate_rule", "error" if strict else "warning", offset, offset + 5)] if conflict else []
                cases.append((src, want))
            check_matrix(self, cases, strict=strict)
