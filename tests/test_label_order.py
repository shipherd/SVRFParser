import itertools
import random
import tempfile
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf, validate_svrf_file
from svrf_parser.printer import SvrfPrinter


class LabelOrderTests(unittest.TestCase):
    layers = "LAYER TOP 1\nLAYER LOW 2\nLAYER VIA1 3\n"
    order = "LABEL ORDER TOP"

    def check(self, src, expected=(), *, strict=False):
        ds = validate_svrf(src, follow_includes=False, strict=strict).diagnostics
        self.assertCountEqual([(d.code, d.severity, src[d.start_offset:d.end_offset]) for d in ds],
                              [("semantic.connect." + code, "error" if strict else severity, site)
                               for code, severity, site in expected])

    def test_both_connections_and_contacts_are_inputs_but_link_and_attach_are_not(self):
        self.check(self.layers + 'LABEL ORDER TOP LOW VIA1\nCONNECT TOP\nSCONNECT TOP LOW BY VIA1')
        self.check(self.layers + 'LABEL ORDER VIA1\nCONNECT TOP LOW BY VIA1')
        self.check(self.layers + 'CONNECT TOP\nSCONNECT TOP LOW LINK VIA1\nLABEL ORDER VIA1',
                   [("label_not_connected", "error", "VIA1")])
        self.check(self.layers + 'CONNECT TOP\nATTACH LOW TOP\nLABEL ORDER LOW', [("label_not_connected", "error", "LOW")])

    def test_simple_layer_identities_and_whole_sets(self):
        self.check(self.layers + 'LABEL ORDER 0001 low\nCONNECT 0002 TOP')
        self.check('LABEL ORDER WIRE\nCONNECT TOP\nLAYER WIRE ALIAS\nLAYER ALIAS 7\nLAYER TOP 7')
        self.check('LAYER PAIR 2 3\nLAYER EQUIV PAIR\nCONNECT PAIR\nLABEL ORDER EQUIV')
        self.check('LAYER PAIR 2 3\nCONNECT PAIR\nLABEL ORDER 2',
                   [("label_not_connected", "error", "2"), ("set_member", "error", "2")])
        self.check('LAYER PAIR 2 3\nCONNECT 2 3\nLABEL ORDER PAIR',
                   [("label_not_connected", "error", "PAIR"), ("set_member", "error", "PAIR")])
        self.check('LAYER "007" 9\nLABEL ORDER 7 "007"\nCONNECT "007"', [("label_not_connected", "error", "7")])
        self.check('LAYER "007" 9\nLAYER NAME "007"\nLABEL ORDER NAME\nCONNECT 0009')

    def test_formatter_preserves_numeric_identity_and_original_aliases(self):
        for s in ('LAYER "007" 9\nLAYER NAME "007"\nLABEL ORDER NAME 7\nCONNECT 0007 "007"',
                  'LAYER Lib::Route 51\nLAYER WIRE Lib::route\nCONNECT WIRE\nLABEL ORDER 51',
                  'LAYER "Long Name" 32\nLAYER OTHER "Long Name"\nCONNECT 32\nLABEL ORDER OTHER'):
            self.check(s)
            formatted = SvrfPrinter().emit(parse(s))
            self.check(formatted)
            self.assertTrue(parse(s).structurally_equal(parse(formatted)))
        self.check('CONNECT 0 1048575\nLABEL ORDER 1048575 0')
        self.check('CONNECT 1048576\nLABEL ORDER 1048576', [("layer_number_range", "error", "1048576")]*2)

    def test_order_duplicates_are_reported_at_the_later_statement(self):
        head = self.layers + 'CONNECT TOP LOW\n'
        self.check(head + self.order + '\nLABEL ORDER LOW', [("duplicate_label_order", "error", "LABEL ORDER LOW")])
        self.check(head + '#IFDEF F\n' + self.order + '\n#ELSE\nLABEL ORDER LOW\n#ENDIF')
        self.check(head + '#IFDEF F\n' + self.order + '\n#ELSE\nLABEL ORDER LOW\n#ENDIF\nLABEL ORDER LOW TOP',
                   [("duplicate_label_order", "error", "LABEL ORDER LOW TOP")])
        for strict in (False, True):
            self.check(head + '#IFDEF F\n' + self.order + '\n#ENDIF\n#IFDEF G\nLABEL ORDER LOW\n#ENDIF',
                       [("conditional_label_order", "warning", "LABEL ORDER LOW")], strict=strict)
        self.check(head + '#IFDEF F\n' + self.order + '\n#ENDIF\n#IFDEF F\nLABEL ORDER LOW\n#ENDIF',
                   [("duplicate_label_order", "error", "LABEL ORDER LOW")])

    def test_guarded_aliases_do_not_join_exclusive_branches(self):
        base = self.layers + '#IFDEF F\nLAYER WIRE TOP\n#ELSE\nLAYER WIRE LOW\n#ENDIF\n'
        self.check(base + '#IFDEF F\nCONNECT TOP\n#ELSE\nCONNECT LOW\n#ENDIF\nLABEL ORDER WIRE')
        self.check(base + '#IFDEF F\nCONNECT LOW\n#ELSE\nCONNECT TOP\n#ENDIF\nLABEL ORDER WIRE',
                   [("label_not_connected", "error", "WIRE")])
        self.check(base + 'CONNECT TOP\nLABEL ORDER WIRE', [("label_conditional", "warning", "WIRE")])
        self.check(base + 'CONNECT TOP\n#IFDEF F\nLABEL ORDER WIRE\n#ENDIF')

    def test_soft_connectivity_uses_the_same_layer_identities(self):
        self.check(self.layers + 'CONNECT 1\nSCONNECT TOP LOW')
        self.check(self.layers + 'CONNECT TOP\nSCONNECT 001 2')
        self.check(self.layers + 'LAYER ANOTHER 4\nLAYER OTHER_VIA VIA1\nCONNECT TOP\n'
                   'SCONNECT TOP LOW BY VIA1\nSCONNECT LOW ANOTHER BY OTHER_VIA',
                   [("contact_priority", "error", "OTHER_VIA")])
        self.check(self.layers + '#IFDEF F\nLAYER X TOP\n#ELSE\nLAYER X LOW\n#ENDIF\n'
                   'CONNECT 1\nSCONNECT X VIA1', [("upper_conditional", "warning", "X")])
        self.check(self.layers + '#IFDEF F\nLAYER X TOP\n#ELSE\nLAYER X LOW\n#ENDIF\n'
                   '#IFDEF F\nCONNECT TOP\n#ELSE\nCONNECT LOW\n#ENDIF\nSCONNECT X VIA1')

    def test_against_explicit_configurations(self):
        rng = random.Random(3294)
        flags = "FGH"
        configs = list(itertools.product((0, 1), repeat=3))
        for case in range(96):
            defs, values = [], {str(k): [k]*8 for k in range(1, 5)}
            for i in range(4):
                x, y = rng.choices(list(values), k=2)
                k = rng.randrange(3)
                name = "WIRE" + str(i)
                defs.append(f"#IFDEF {flags[k]}\nLAYER {name} {x}\n#ELSE\nLAYER {name} {y}\n#ENDIF")
                values[name] = [(values[x] if cfg[k] else values[y])[j] for j, cfg in enumerate(configs)]
            use, donor, fallback = rng.choices(list(values), k=3)
            on, q = rng.randrange(3), rng.randrange(4)
            conn = f"#IFDEF {flags[on]}\nCONNECT {donor}\n#ELSE\nCONNECT {fallback}\n#ENDIF"
            label = f"LABEL ORDER {use}"
            if q < 3:
                label = f"#IFDEF {flags[q]}\n{label}\n#ENDIF"
            wanted = [values[use][j] == values[donor if c[on] else fallback][j]
                      for j, c in enumerate(configs) if q == 3 or c[q]]
            rows = [*defs, label, conn]
            rng.shuffle(rows)
            with self.subTest(case=case):
                self.check("\n".join(rows), [] if all(wanted) else
                           [("label_conditional", "warning", use)] if any(wanted) else
                           [("label_not_connected", "error", use)])

    def test_opaque_inputs_are_not_evidence_of_absence(self):
        self.check(self.layers + 'INCLUDE missing\nLABEL ORDER LOW')
        self.check(self.layers + '#ENCRYPT\n| opaque |\n#ENDCRYPT\nLABEL ORDER LOW')
        self.check(self.layers + '#IFDEF F\nINCLUDE missing\n#ENDIF\nLABEL ORDER LOW', [("label_conditional", "warning", "LOW")])
        self.check(self.layers + '#IFDEF F\nINCLUDE missing\n#ELSE\nLABEL ORDER LOW\n#ENDIF', [("label_not_connected", "error", "LOW")])
        self.check(self.layers + 'DMACRO UNUSED {\nCONNECT LOW\n}\nLABEL ORDER LOW', [("label_not_connected", "error", "LOW")])
        self.check(self.layers + '#ENCRYPT\nCONNECT LOW\n#ENDCRYPT\nLABEL ORDER LOW')

    def test_operand_ranges_and_included_file(self):
        s = 'LABEL ORDER TOP\n  "Bus A" Lib::Route 019'
        d, = parse(s).statements
        self.assertEqual([d.argument_site(i).source_text for i in range(4)], ["TOP", '"Bus A"', "Lib::Route", "019"])
        self.assertEqual(d.argument_site(-1).source_text, "019")
        d.arguments[2] = "CHANGED"
        self.assertIs(d.argument_site(2), d)
        with tempfile.TemporaryDirectory() as tmp:
            root, child = Path(tmp) / "main.19a", Path(tmp) / "labels"
            root.write_bytes((self.layers + 'CONNECT TOP\nLABEL ORDER TOP\nINCLUDE labels\n').encode())
            child.write_bytes(b'// notes\r\n  "Bus A"\r\n')
            diag, = validate_svrf_file(root, run_directory=tmp).diagnostics
            self.assertEqual((diag.code, diag.filename, diag.include_stack, diag.line, diag.col, diag.snippet),
                             ("semantic.connect.label_not_connected", str(child), (str(root),), 2, 3, '"Bus A"'))
