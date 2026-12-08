"""Original layer declarations: source fields, numeric IDs and guarded aliases."""
import os
from itertools import product
import json
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks, check_matrix
from svrf_parser import parse_with_diagnostics
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


class OriginalLayers(CrossParserChecks):
    def test_wrapped_fields_signs_and_next_definition(self):
        src = 'LAYER\n"Mixed Layer"\n  +1 1048575\n2\nLAYER Set "Mixed Layer"\n  0\n2:R { COPY Set }'
        _, trees = self.trees(src)
        for tree in trees:
            a,b,rule = tree["statements"]
            self.assertEqual((a["name"],a["numbers"],b["numbers"],rule["name"]), ("Mixed Layer",[1,1048575,2],["Mixed Layer",0],"2:R"))
            self.assertEqual(offsets(b), (src.index("LAYER Set"),src.index("\n2:R")))
        self.check(src)
        for name in ("MAP","RESOLUTION","DIRECTORY","AND","1"):
            src = f'LAYER "{name}" 4\nLAYER A "{name}" 7'
            self.trees(src)
            self.check(src)

    def test_range_notation_and_recovery(self):
        cases = []
        for raw, valid in (("0",True),("0003",True),("+7",True),("-0",True),("1048575",True),
                           ("1048576",False),("-2",False),("1.5",False),("1.0",False),("2e2",False),
                           ("99999999999999999999999",False)):
            for sep in (" ", "\n"):
                src = "LAYER A 0" + sep + raw + "\nLAYER Other 9"
                pos = src.index(raw,len("LAYER A 0"))
                cases.append((src, [] if valid else [("semantic.layer.number","error",pos,pos+len(raw))]))
        check_matrix(self,cases,strict=True)
        self.check("LAYER A\nOut = COPY A", "semantic.layer.missing_member", "LAYER A")
        self.check('LAYER "" 2', "semantic.layer.name", 'LAYER "" 2')
        self.check("LAYER A (2 + 3)\nLAYER B 7","validation.parse_error","(")
        for src in ("LAYER", "LAYER\n", "LAYER (", "LAYER\nNext=COPY 1"):
            tree, notes = parse_with_diagnostics(src)
            self.assertEqual(len(notes), 1)
            self.assertIn("Expected an original layer name", tree.statements[0].message)
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(tree.to_dict(False), json.loads(self.native(src, "--ast")))

    def test_alias_type_visibility_and_cycles(self):
        self.check("LAYER Set First 2\nLAYER First Later\nLAYER Later 3")
        for wrong in ("VARIABLE Miss 2","LAYER Seed 2\nMiss=COPY Seed", "GROUP Miss Rule\nRule { COPY 1 }"):
            src = wrong + "\nLAYER A Miss"
            self.check(src, "semantic.layer.member", "Miss")
        self.check("LAYER A Absent","semantic.layer.member","Absent")
        self.check("#IFDEF F\nLAYER B 1\n#ENDIF\nLAYER A B","semantic.layer.member","B",False,"warning")
        self.check("#IFDEF F\nLAYER B 1\n#ELSE\nLAYER B 2\n#ENDIF\nLAYER A B")
        self.check("LAYER A A","semantic.layer.cycle","A")
        src = "LAYER A B\nLAYER B A"
        self.check_diagnostics(src,[("semantic.layer.cycle","error",8,9),("semantic.layer.cycle","error",18,19)])
        self.check("#IFDEF F\nLAYER A B\nLAYER B 1\n#ELSE\nLAYER B A\nLAYER A 2\n#ENDIF")

    def test_duplicate_coverage_not_just_physical_repetition(self):
        self.check("#IFDEF F\nLAYER A 1\n#ENDIF\nLAYER A 2","semantic.duplicate_layer","LAYER A 2",False,"warning")
        self.check("#IFDEF F\nLAYER A 1\n#ELSE\nLAYER A 3\n#ENDIF\nLAYER A 2","semantic.duplicate_layer","LAYER A 2",False)
        self.check("#IFDEF F\nLAYER A 1\n#ENDIF\n#IFNDEF F\nLAYER A 2\n#ENDIF")
        self.check("Q=COPY 1\nLAYER Q 2\nLAYER A Q", "semantic.duplicate_layer", "LAYER Q 2")
        src = "LAYER Q 2\nLAYER Q Q"
        pos = src.index("\n") + 1
        self.check_diagnostics(src,[("semantic.duplicate_layer","error",pos,len(src)),
                                    ("semantic.layer.cycle","error",len(src)-1,len(src))])

    def test_following_ternary_is_not_a_layer_member(self):
        src = 'LAYER Wire 1\nChoice ? Wire COPY : 1 ? 2 : Wire'
        self.check(src, "semantic.reference.scalar_undefined", "Choice")
        _, trees = self.trees(src)
        for tree in trees:
            first, expr = tree["statements"]
            self.assertEqual(first["numbers"], [1])
            self.assertEqual(offsets(expr), (src.index("Choice"), len(src)))
            self.assertEqual(offsets(expr["right"]), (src.index("?"), len(src)))
            nested = expr["right"]["right"]
            self.assertEqual(offsets(nested), (src.index("1 ?"), len(src)))
            self.assertEqual(offsets(nested["right"]), (src.rindex("?"), len(src)))

    def test_cycle_requires_one_jointly_reachable_configuration(self):
        configurations = list(product((False, True), repeat=2))
        def enabled(choice, bits):
            return choice == 0 or bits[(choice-1)//2] == bool(choice % 2)
        cases = []
        for choices in product(range(5), repeat=3):
            rows, refs = [], []
            cyclic = any(all(enabled(choice,bits) for choice in choices) for bits in configurations)
            for src, dest, choice in zip("ABC", "BCA", choices):
                alias = f"LAYER {src} {dest}"
                if choice:
                    directive = "#IFDEF" if choice % 2 else "#IFNDEF"
                    rows.append(f"{directive} {'FG'[(choice-1)//2]}")
                rows.append(alias)
                pos = sum(len(row)+1 for row in rows)-2
                if cyclic:
                    refs.append(("semantic.layer.cycle", "error", pos, pos+1))
                if choice:
                    rows.extend(("#ELSE", f"LAYER {src} 1", "#ENDIF"))
            cases.append(("\n".join(rows),refs))
        check_matrix(self,cases,strict=True)

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
    def test_complete_reference_declarations(self):
        nblocks = 0
        row = re.compile(r"(?im)^[ \t]*(LAYER)[ \t]+(?!MAP\b)(\w+)[ \t]+((?:\w+[ \t]+)*\w+)")
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title != "LAYER":
                continue
            for src in blocks:
                self.check(src)
                _, trees = self.trees(src)
                for tree in trees:
                    defs = [d for d in tree["statements"] if d["type"] == "LayerDef"]
                    for d,m in zip(defs,row.finditer(src),strict=True):
                        self.assertEqual((d["name"],d["numbers"],offsets(d)),
                                         (m[2].upper(),[int(t) if t.isdigit() else t.upper() for t in m[3].split()],
                                          (m.start(1),m.end(3))))
                nblocks += 1
        self.assertEqual(nblocks,3)
