import itertools
import random
import tempfile
import unittest
from pathlib import Path

from svrf_parser import parse, parse_with_diagnostics, validate_svrf, validate_svrf_file
from svrf_parser.printer import SvrfPrinter


def findings(ds):
    return [d for d in ds if d.code.rsplit(".", 1)[-1] in
            {"set_member", "set_overlap", "conditional_set_member", "conditional_set_overlap"}]


class ExtractionSetTests(unittest.TestCase):
    def check(self, src, *expected, strict=False):
        ds = findings(validate_svrf(src, strict=strict, follow_includes=False).diagnostics)
        self.assertEqual([(d.code.split(".")[-1], d.severity, src[d.start_offset:d.end_offset]) for d in ds],
                         [(code, "warning" if code.startswith("conditional") and not strict else "error", site)
                          for code, site in expected])

    def test_constituents_identity_and_direction(self):
        defs = 'LAYER X A B\nLAYER Y B C\nLAYER A 1\nLAYER B 2\nLAYER C 3\nLAYER SAME 2 1\n'
        self.check(defs+'CONNECT X Y', ("set_overlap", "Y"))
        self.check(defs+'CONNECT Y\nCONNECT X', ("set_overlap", "X"))
        self.check(defs+'CONNECT X SAME\nCONNECT SAME X')
        self.check(defs+'CONNECT X\nCONNECT 0002', ("set_member", "0002"))
        self.check(defs+'CONNECT A\nCONNECT X', ("set_member", "X"))
        self.check(defs+'CONNECT C X\nA_COPY = COPY A\nCONNECT A_COPY')
        self.check('LAYER PAIR 5 5\nLAYER SINGLE 5\nCONNECT PAIR SINGLE', ("set_member", "SINGLE"))
        self.check('LAYER "005" 9\nLAYER PAIR "005" 3\nCONNECT PAIR 005\nCONNECT 9', ("set_member", "9"))

    def test_all_extraction_inputs_but_not_link_names_or_definitions(self):
        defs = 'LAYER PAIR 1 2\nLAYER MIX 2 3\n'
        self.check(defs+'CONNECT 1')
        self.check(defs+'CONNECT 6 7 BY PAIR MIX', ("set_overlap", "MIX"))
        self.check(defs+'SCONNECT 6 7 BY PAIR\nATTACH 8 MIX', ("set_overlap", "MIX"))
        self.check(defs+'ATTACH PAIR 6\nLABEL ORDER 2', ("set_member", "2"))
        self.check(defs+'ATTACH 1 6\nSCONNECT 8 PAIR BY MIX',
                   ("set_member", "PAIR"), ("set_overlap", "MIX"))
        self.check(defs+'SCONNECT 6 7 LINK PAIR\nCONNECT MIX')
        self.check(defs+'DMACRO UNUSED {\nCONNECT PAIR\n}\nCONNECT 2')
        self.check(defs+'#ENCRYPT\nCONNECT PAIR\n#ENDCRYPT\nCONNECT MIX', ("set_overlap", "MIX"))

    def test_nested_forward_missing_and_cyclic_members(self):
        self.check('LAYER BIG SUB 4\nLAYER SAME 2 3 4\nLAYER ALIAS BIG\nLAYER SUB 2 3\nCONNECT SAME ALIAS')
        self.check('LAYER BIG SUB 4\nLAYER SUB 2 3\nCONNECT BIG SUB', ("set_overlap", "SUB"))
        self.check('LAYER BIG SUB 4\nLAYER SUB 2 3\nCONNECT BIG 2', ("set_member", "2"))
        self.check('LAYER X MISSING 2\nLAYER Y UNKNOWN 2\nCONNECT X Y')
        self.check('LAYER X MISSING 2 3\nLAYER Y 2 4\nCONNECT X Y', ("set_overlap", "Y"))
        self.check('LAYER X Y 2\nLAYER Y X\nCONNECT X 2', ("set_member", "2"))

    def test_conditional_conflicts_require_a_common_configuration(self):
        defs = '#IFDEF F\nLAYER X 1 2\n#ELSE\nLAYER X 3 4\n#ENDIF\n'
        self.check(defs+'#IFDEF F\nCONNECT 3\n#ELSE\nCONNECT 1\n#ENDIF\nCONNECT X')
        self.check(defs+'#IFDEF F\nCONNECT 1\n#ELSE\nCONNECT 3\n#ENDIF\nCONNECT X', ("set_member", "X"))
        self.check(defs+'CONNECT 1 X', ("conditional_set_member", "X"))
        self.check(defs+'CONNECT 1 X', ("conditional_set_member", "X"), strict=True)
        self.check(defs+'CONNECT X\n#IFNDEF F\nCONNECT 1\n#ENDIF')
        self.check(defs+'CONNECT X\n#IFDEF F\nCONNECT 1\n#ENDIF', ("set_member", "1"))
        self.check(defs+'#IFDEF F\nCONNECT X\n#ELSE\nCONNECT 2\n#ENDIF')
        self.check('LAYER X 1 2\nLAYER Y 2 3\n#IFDEF MODE A\nCONNECT X\n#ENDIF\n#IFDEF MODE B\nCONNECT Y\n#ENDIF')

    def test_attachment_spans_format_and_cross_file_operand_order(self):
        s = 'LAYER "007" 9\nLAYER Lib::Pair 9 10\nATTACH Lib::Pair "007"'
        self.check(s, ("set_member", '"007"'))
        d = parse(s).statements[-1]
        self.assertEqual([d.layer_site(i).source_text for i in (0, 1)], ['Lib::Pair', '"007"'])
        self.check(SvrfPrinter().emit(parse(s)), ("set_member", '"007"'))
        with tempfile.TemporaryDirectory() as tmp:
            root, child = Path(tmp, "main"), Path(tmp, "body")
            root.write_bytes(b'LAYER PAIR 1 2\r\nCONNECT 8 7 BY\r\nINCLUDE body\r\n  1\r\n')
            child.write_bytes(b'PAIR\r\n')
            ds = findings(validate_svrf_file(root, run_directory=tmp).diagnostics)
            self.assertEqual([(d.filename, d.line, d.col, d.snippet) for d in ds], [(str(root), 4, 3, "1")])
            root.write_bytes(b'LAYER PAIR 1 2\r\nCONNECT PAIR\r\nINCLUDE body\r\n')
            child.write_bytes(b'ATTACH 8 002\r\n')
            d, = findings(validate_svrf_file(root, run_directory=tmp).diagnostics)
            self.assertEqual((d.filename, d.line, d.col, d.snippet), (str(child), 1, 10, "002"))

    def test_attach_target_requires_an_input_not_a_net(self):
        head = 'LAYER TXT 3\nLAYER TOP 1\nLAYER LOW 2\n'
        cases = [
            ('ATTACH TXT TOP', [('target_not_connected', 'TOP')]),
            ('ATTACH\n TXT\n TOP\nCONNECT 1', []),
            ('CONNECT TOP\nSCONNECT TOP LOW BY TXT\nATTACH LOW TXT', []),
            ('CONNECT TOP\nSCONNECT TOP LOW LINK TxtOnly\nATTACH TXT TxtOnly', [('target_not_connected', 'TxtOnly')]),
            ('#IFDEF F\nCONNECT TOP\n#ENDIF\nATTACH TXT TOP', [('target_conditional', 'TOP')]),
            ('INCLUDE unresolved\nATTACH TXT TOP', []),
            ('ATTACH 1048576 1048577', [('layer_number_range', '1048576'), ('layer_number_range', '1048577')]),
            ('ATTACH TXT\nCONNECT TOP', [('missing_net', 'ATTACH TXT')]),
        ]
        for body, expected in cases:
            src = head + body
            for strict in (False, True):
                ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                self.assertEqual([(d.code.split(".")[-1], d.severity, src[d.start_offset:d.end_offset]) for d in ds],
                                 [(c, 'warning' if c=='target_conditional' and not strict else 'error', v)
                                  for c,v in expected], body)
        s = head+'ATTACH\n "Bus A"\n Lib::Route\nLAYER Lib::Route 5\nCONNECT 5'
        d = parse(s).statements[3]
        self.assertEqual([d.layer_site(i).source_text for i in (0, 1)], ['"Bus A"', 'Lib::Route'])
        self.assertFalse(validate_svrf(s, follow_includes=False).diagnostics)
        for tail in ('TXT TOP EXTRA', 'TXT bad::', 'TXT /'):
            tree, ds = parse_with_diagnostics(head+'ATTACH '+tail+'\nLAYER LAST 9')
            self.assertTrue(ds)
            self.assertEqual(tree.statements[-1].name, 'LAST')

    def test_deep_aliases_and_unconditional_members_of_a_wide_set(self):
        chain = '\n'.join(f'LAYER W{i} W{i+1}' for i in range(1200))
        self.check('CONNECT W0 19\n'+chain+'\nLAYER W1200 19 20', ("set_member", "19"))
        defs = '\n'.join(f'#IFDEF F{i}\nLAYER W{i} {i+10}\n#ELSE\nLAYER W{i} {i+50}\n#ENDIF' for i in range(34))
        group = 'LAYER MANY 1 '+' '.join('W'+str(i) for i in range(34))
        self.check(defs+'\n'+group+'\nCONNECT 1 MANY', ("set_member", "MANY"))
        self.check(defs+'\n'+group+'\nCONNECT MANY 1', ("set_member", "1"))
        self.check(defs+'\n'+group+'\nCONNECT 99 MANY')
        same = '\n'.join(f'#IFDEF F{i}\nLAYER W{i} {i+10} 96\n#ELSE\nLAYER W{i} 96 {i+10}\n#ENDIF' for i in range(34))
        pick = '#IFDEF SWITCH\nLAYER PICK 1\n#ELSE\nLAYER PICK 2\n#ENDIF'
        body = same+'\n'+pick+'\n'+group.replace('MANY 1', 'MANY PICK')+'\nCONNECT 1 MANY'
        self.check(body, ("conditional_set_member", "MANY"))
        self.check('#IFDEF RUN\n'+body+'\n#ENDIF', ("conditional_set_member", "MANY"))

    def test_against_flattened_configurations(self):
        rng = random.Random(40921)
        configs = list(itertools.product((0, 1), repeat=3))
        def guard(flag, row, other=None):
            return f"#IFDEF {flag}\n{row}\n" + (f"#ELSE\n{other}\n" if other else "") + "#ENDIF"
        for test in range(120):
            values = {str(i): [(False, {i})]*8 for i in range(1, 5)}
            defs = []
            for i in range(5):
                name = "WIRE" + str(i)
                f = rng.randrange(3)
                args = [rng.choices(list(values), k=rng.randrange(1, 4)) for _ in range(2)]
                defs.append(guard("FGH"[f], *(f"LAYER {name} "+' '.join(x) for x in args)))
                out = []
                for j, cfg in enumerate(configs):
                    children = args[not cfg[f]]
                    out.append((len(children)>1 or values[children[0]][j][0],
                                set.union(*(values[x][j][1] for x in children))))
                values[name] = out
            rng.shuffle(defs)
            src = "\n".join(defs)+"\n"
            history = [[] for _ in configs]
            expected = []
            for i in range(6):
                key = rng.choice(list(values))
                f = rng.randrange(4)
                row = "CONNECT " + key
                src += (guard("FGH"[f], row) if f<3 else row) + "\n"
                off = src.rindex(row)+8
                states = []
                for j, cfg in enumerate(configs):
                    if f<3 and not cfg[f]:
                        continue
                    kind, members = values[key][j]
                    states.append({("set_overlap" if kind==k else "set_member") for k, old in history[j]
                                   if members & old and (kind != k or kind and members != old)})
                    history[j].append((kind, members))
                for code in ("set_member", "set_overlap"):
                    if any(code in x for x in states):
                        expected.append((code if all(code in x for x in states) else "conditional_"+code, off))
            ds = findings(validate_svrf(src, follow_includes=False).diagnostics)
            with self.subTest(case=test):
                self.assertCountEqual([(d.code.split(".")[-1], d.start_offset) for d in ds], expected)
