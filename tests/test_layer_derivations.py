import itertools
import random
import tempfile
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf, validate_svrf_file
from svrf_parser.printer import SvrfPrinter


def findings(ds):
    return [d for d in ds if d.code.endswith(("dependent_layer", "derived_source"))]


class LayerDerivationTests(unittest.TestCase):
    def check(self, text, *expected, strict=False):
        ds = findings(validate_svrf(text, strict=strict, follow_includes=False).diagnostics)
        self.assertEqual(sorted((d.code.split(".")[-1], d.severity, text[d.start_offset:d.end_offset]) for d in ds),
                         sorted((code, "warning" if code.startswith("conditional") and not strict else "error", site)
                                for code, site in expected), text[:500])

    def test_documented_dependency_families(self):
        ops = ["NET M vdd", "NOT NET M vss", "NET AREA M > 1", "NET AREA RATIO M N > 2",
               "STAMP M BY N", "NET INTERACT M N > 1", "INTERNAL M < 1 CONNECTED",
               "EXTERNAL M N < 2 NOT CONNECTED", "ENCLOSURE M N < 2 CONNECTED",
               "WITH NEIGHBOR M > 1 SPACE < 2 NOT CONNECTED", "NOT WITH NEIGHBOR M N > 1 SPACE < 2 CONNECTED"]
        for op in ("CUT", "TOUCH", "INTERACT", "ENCLOSE"):
            ops.extend([f"{op} M N > 1 BY NET", f"M {op} N > 1 BY NET",
                        f"NOT {op} M N > 1 BY NET", f"M NOT {op} N > 1 BY NET"])
        for op in ops:
            with self.subTest(op=op):
                self.check("LAYER M 1\nLAYER N 2\nCONNECT RESULT\nRESULT = "+op, ("dependent_layer", "RESULT"))

    def test_options_keep_the_next_statement_and_survive_formatting(self):
        for op, cols in (("EXT M < 1", 1), ("WITH NEIGHBOR M > 1 SPACE < 1", 1), ("ENC M N < 2", 2)):
            for option in ("NOT CONNECTED", "\nNOT CONNECTED", "NOT\nCONNECTED", "\nNOT\n CONNECTED"):
                s = "X = "+op+" "+option+"\nLAYER NXT 7\nCONNECT M N BY X"
                for text in (s, SvrfPrinter().emit(parse(s))):
                    root = parse(text)
                    self.assertEqual(len(root.statements), 3)
                    expr = root.statements[0].expression
                    if op.startswith("WITH NEIGHBOR"):
                        self.assertEqual([m.kind for m in expr.modifiers], ["SPACE", "NOT CONNECTED"])
                    else:
                        self.assertEqual(expr.modifiers[-2:], ["NOT", "CONNECTED"])
                    self.assertEqual(len(expr.operands), cols)
                    self.check(text, ("dependent_layer", "X"))
        for op in ("CUT", "TOUCH"):
            s = f"X = {op}\n M\n N > 1 BY NET\nCONNECT X"
            expr = parse(s).statements[0].expression
            self.assertEqual([arg.name for arg in expr.operands], ["M", "N"])
            self.check(s, ("dependent_layer", "X"))
            self.assertIsInstance(parse(f"X = {op}\nLAYER NXT 7").statements[0].expression, ast.LayerRef)
        s = "R {\nX = EXT M < 1\nNOT CONNECTED::SRC\n}"
        assign, negation = parse(s).statements[0].body
        self.assertEqual(assign.expression.modifiers, [])
        self.assertEqual((negation.op, negation.operand.name), ("NOT", "CONNECTED::SRC"))
        self.check('X = M WITH NEIGHBOR N > 2 SPACE < 1\nNOT CONNECTED\nCONNECT X', ("dependent_layer", "X"))
        self.check('X = CUT "AND" N > 1 BY NET\nCONNECT X', ("dependent_layer", "X"))
        self.check('X = EXT M (NOT CONNECTED) < 1\nCONNECT X')

    def test_geometric_arguments_not_scalar_arguments_or_literals(self):
        prefix = 'BAD = NET M vdd\nLib::Derived = COPY BAD\n'
        for op in ('COPY BAD', 'M AND (COPY BAD)', 'SIZE "Bad" BY 2',
                   'WITH NEIGHBOR M > 1 SPACE < 2 INSIDE OF LAYER Lib::Derived'):
            self.check(prefix+'X = '+op+'\nSCONNECT U D BY X LINK NAME', ("dependent_layer", "X"))
        for op in ('SIZE M BY BAD', 'EXT M < BAD', 'EXPAND TEXT "BAD" BY 2', 'M WITH TEXT "BAD"',
                   'M TOUCH N > 0 BY "NET"', 'NOT CUT M N > 1', 'ORNET M N BY NET',
                   'INT M < 1', 'EXT M < 1 "CONNECTED"', 'WITH NEIGHBOR M > 1 SPACE < 2 INSIDE OF LAYER CONNECTED'):
            self.check(prefix+'X = '+op+'\nCONNECT X')
        self.check(prefix+'CONNECT U\nSCONNECT U D LINK BAD')
        self.check('R {\nX = NET M vdd\n}\nDMACRO UNUSED {\nX = NET M vss\n}\nCONNECT X')
        self.check('#ENCRYPT\nX = NET M vdd\n#ENDCRYPT\nCONNECT X', ("dependent_layer", "X"))

    def test_original_source_target_and_number_identity(self):
        s = 'LAYER TXT 3\nLAYER M 1\n"001" = COPY TXT\nCOPIED = COPY M\n'
        self.check(s+'CONNECT COPIED\nATTACH TXT COPIED\nATTACH 001 COPIED')
        self.check(s+'ATTACH "001" M\nATTACH COPIED M\nCONNECT M',
                   ("derived_source", '"001"'), ("derived_source", "COPIED"))
        self.check('ATTACH UNKNOWN M\nCONNECT M')
        s = '#IFDEF F\nLAYER T 2\n#ELSE\nT = COPY M\n#ENDIF\nCONNECT M\n'
        self.check(s+'ATTACH T M', ("conditional_derived_source", "T"))
        self.check(s+'#IFNDEF F\nATTACH T M\n#ENDIF', ("derived_source", "T"))
        self.check(s+'#IFDEF F\nATTACH T M\n#ENDIF')
        self.check('"001" = NET M vdd\nCONNECT 001 "001"', ("dependent_layer", '"001"'))

    def test_incremental_mode_correlates_with_the_derivation(self):
        yes, no = "DRC INCREMENTAL CONNECT YES\n", "DRC INCREMENTAL CONNECT NO\n"
        s = 'X = NET M vdd\nCONNECT X\n'
        self.check(s+yes)
        self.check(s+no, ("dependent_layer", "X"))
        self.check(s+yes+"LAYOUT SYSTEM SPICE", ("dependent_layer", "X"))
        self.check(s+yes+"LAYOUT SYSTEM GDSII")
        self.check(s+"DRC INCREMENTAL CONNECT WARNING ENABLE", ("dependent_layer", "X"))
        self.check(s+"DRC INCREMENTAL CONNECT $MODE", ("conditional_dependent_layer", "X"))
        self.check(s+"INCLUDE absent", ("conditional_dependent_layer", "X"))
        self.check(s+yes+no, ("conditional_dependent_layer", "X"))
        self.check(s+'#IFDEF F\n'+yes+'#ENDIF', ("conditional_dependent_layer", "X"), strict=True)
        defs = '#IFDEF F\nX = NET M vdd\n#ELSE\nX = COPY M\n#ENDIF\nY = COPY X\n'
        self.check(defs+'#IFDEF F\n'+yes+'#ENDIF\nCONNECT Y')
        self.check(defs+'#IFNDEF F\n'+yes+'#ENDIF\nCONNECT Y', ("conditional_dependent_layer", "Y"))
        self.check(defs+'#IFNDEF F\nZ = COPY Y\n#ENDIF\nCONNECT Z')
        self.check(defs+'#IFDEF F\nCONNECT Y\n#ENDIF', ("dependent_layer", "Y"))

    def test_cycles_depth_and_shared_subgraphs(self):
        chain = "\n".join(f"X{i} = X{i+1} OR X{i+1}" for i in range(1200))
        self.check('CONNECT X0\n'+chain+'\nX1200 = COPY X0')
        self.check('CONNECT X0\n'+chain+'\nX1200 = X0 OR (NET M vdd)', ("dependent_layer", "X0"))
        defs = "BASE = NET M vdd\n"
        for i in range(35):
            prev = "BASE" if not i else f"X{i-1}"
            defs += f"#IFDEF F{i}\nX{i} = {prev} AND M\n#ELSE\nX{i} = N OR {prev}\n#ENDIF\n"
        self.check(defs+"CONNECT X34", ("dependent_layer", "X34"))

    def test_expanded_operand_has_its_own_physical_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, child = Path(tmp, "main"), Path(tmp, "piece")
            root.write_bytes(b'X = NET M vdd\r\nCONNECT A B BY\r\nINCLUDE piece\r\n')
            child.write_bytes(b'  X\r\n')
            d, = findings(validate_svrf_file(root, run_directory=tmp).diagnostics)
            self.assertEqual((d.code, d.filename, d.line, d.col, d.snippet),
                             ("semantic.connect.dependent_layer", str(child), 1, 3, "X"))

    def test_against_concrete_configurations(self):
        rng = random.Random(31)
        def branches(flag, lhs, a, b):
            return f"#IFDEF F{flag}\n{lhs}{a}\n#ELSE\n{lhs}{b}\n#ENDIF\n"
        for _ in range(96):
            f, g, h, w = (rng.randrange(3) for _ in range(4))
            arms = [rng.choices(range(n), k=2) for n in (2, 3, 4, 2)]
            a,b,c,mode = arms
            expr = ["COPY M", "NET M vdd", "COPY X", "COPY Y"]
            src = (branches(f, "X = ", *(expr[i] for i in a))
                   + branches(g, "Y = ", *(expr[i] for i in b))
                   + branches(h, "Z = ", *(expr[i] for i in c))
                   + branches(w, "DRC INCREMENTAL CONNECT ", *(("NO","YES")[i] for i in mode))
                   + "CONNECT U V BY Z")
            cases = []
            for flags in itertools.product((0, 1), repeat=3):
                values = [False, True]
                for flag, choices in zip((f,g,h), arms):
                    values.append(values[choices[not flags[flag]]])
                cases.append(values[-1] and not mode[not flags[w]])
            expected = [("dependent_layer" if all(cases) else "conditional_dependent_layer", "Z")] if any(cases) else []
            self.check(src, *expected)
