import json
from itertools import product
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


class LayoutPreservation(CrossParserChecks):
    base = "LAYER Wire 1\nLAYER Ring 2\nLAYER Plain 3\n"
    keep = "semantic.dfm_copy.preserving_input"
    size = "semantic.size.preserving_input"

    def test_names_options_and_boundaries(self):
        src = ('layout\npath\nlayer skew\npath only Wire\n"MiX*" Lib::Track\n'
               'layout multigon layer "7" Ring\nR { COPY Wire }\nAfter=Wire')
        tree, _ = self.trees(src)
        path, multigon, rule, after = tree.statements
        option, wire, pattern, qualified = path.arguments
        self.assertEqual((path.keywords, multigon.keywords, rule.name, after.name),
                         (["LAYOUT","PATH","LAYER"], ["LAYOUT","MULTIGON","LAYER"], "R", "AFTER"))
        self.assertEqual((option.kind, wire.name, pattern.value, qualified.name),
                         ("SKEW PATH ONLY", "WIRE", "MiX*", "LIB::TRACK"))
        self.assertEqual((multigon.arguments[0].value, multigon.arguments[1].name), ("7", "RING"))
        for node, literal in ((option, "skew\npath only"), (wire, "Wire"), (pattern, '"MiX*"'),
                              (qualified, "Lib::Track"), (multigon.arguments[0], '"7"')):
            self.assertEqual((node.start_offset, node.end_offset), (src.index(literal), src.index(literal)+len(literal)))
        for sep in (" ", "\n"):
            for following in ("Ring OR Wire", "Ring=COPY Wire", "Ring { COPY Wire }"):
                t, _ = self.trees("LAYOUT PATH LAYER Wire" + sep + following)
                self.assertEqual(len(t.statements),2)
                self.assertEqual(t.statements[0].source_text, "LAYOUT PATH LAYER Wire")

    def test_layout_filenames_are_not_declarations(self):
        for name in ('"LAYER"', 'Layer.oas', 'LAYER:part', 'LAYER::part', 'LAYER/data', 'LAYER-part'):
            with self.subTest(name=name):
                tree, _ = self.trees("LAYOUT PATH " + name)
                self.assertEqual(tree.statements[0].keywords, ["LAYOUT","PATH"])
        for suffix in ("= Wire", "{ COPY Wire }"):
            tree, _ = self.trees("LAYOUT PATH LAYER " + suffix)
            self.assertEqual((tree.statements[0].keywords, tree.statements[1].name), (["LAYOUT","PATH"],"LAYER"))

    def test_recovery_does_not_consume_next_definition(self):
        for tail in ("PATH LAYER", "PATH LAYER SKEW PATH", "PATH LAYER Wire SKEW PATH ONLY",
                     "MULTIGON LAYER SKEW PATH ONLY Wire", "MULTIGON LAYER 4",
                     'PATH LAYER ""', "PATH LAYER Wi*", "MULTIGON LAYER *Ring"):
            src = "LAYOUT " + tail + "\nAfter=COPY Wire"
            with self.subTest(tail=tail):
                with self.assertRaises(ParseError):
                    parse(src,strict=True)
                t, ds = parse_with_diagnostics(src)
                self.assertEqual(len(ds),1)
                bad, good = t.statements
                self.assertIsInstance(bad,ast.ErrorNode)
                self.assertEqual(good.name,"AFTER")
                if os.getenv("SVRF_NATIVE_EXE"):
                    root = json.loads(self.native(src,"--ast","--spans"))
                    self.assertEqual([(v["type"],offsets(v)) for v in root["statements"]],
                                     [(type(v).__name__,(v.start_offset,v.end_offset)) for v in t.statements])

    def test_input_and_conversion_matrix(self):
        src = self.base + ('LAYOUT PATH LAYER SKEW PATH ONLY "w*"\nLAYOUT MULTIGON LAYER Ring\n'
            'TrackAlias=COPY Wire\nCurved=DFM COPY Ring SELECT MULTIGONS\n'
            'Flat=DFM COPY Wire Ring REGION SNAP BY .5 TOLERANCE .2\n'
            'Separate=DFM COPY Plain UNMERGED\nE=DRAWN ACUTE\n'
            'Unique=DFM PROPERTY SINGLETON Plain [p=COUNT(Plain)]\nIndexA=DFM PROPERTY NET Plain\n')
        want = []
        def add(rhs, code=None, site=None):
            nonlocal src
            start = len(src)
            src += f"Probe{start}=" + rhs + "\n"
            if code:
                a = src.rindex(site,start)
                want.append((code,"error",a,a+len(site)))
        for name, obj, wrong, fit, unfit in (("TrackAlias","PATHS","MULTIGONS","SNAP BY .5","STEP .1"),
                                               ("Curved","MULTIGONS","PATHS","STEP .1","SNAP BY .5")):
            for mode in ("", "SELECT " + obj, "SELECT POLYGONS " + obj, "REGION", "REGION " + fit):
                add(f"DFM COPY {name} {mode}")
            for mode in ("UID","OUTER","UNMERGED","SELECT "+wrong):
                add(f"DFM COPY {name} {mode}",self.keep,name)
            add(f"DFM COPY {name} REGION {unfit}", "semantic.dfm_copy.region_option", unfit)
            add(f"SIZE {name} BY 1", self.size, name)
            add(f"SIZE Flat BY 1 INSIDE OF {name} STEP 1", self.size, name)
        for left in ("Wire", "Ring"):
            for right in ("TrackAlias", "Curved"):
                add(f"DFM COPY {left} {right}",self.keep,right)
                add(f"DFM COPY {left} {right} REGION")
        add("DFM COPY Wire SELECT PATHS MULTIGONS", "semantic.dfm_copy.select", "MULTIGONS")
        for name in ("Unique","IndexA"):
            add("DFM COPY "+name)
            add("DFM COPY Plain "+name,"semantic.dfm_copy.virtual_input",name)
        for rhs in ("Separate", "Separate OUTER", "Separate Plain"):
            add("DFM COPY "+rhs,"semantic.dfm_copy.unmerged_input","Separate")
        add("DFM COPY Separate UNMERGED")
        add("DFM COPY Flat UID")
        add("DFM COPY Flat SELECT PATHS", self.keep, "Flat")
        add("SIZE Flat BY 1 INSIDE OF Plain STEP 1")
        add("SIZE (DFM COPY Ring REGION) BY 1")
        add("DFM COPY E REGION SNAP BY .5", "semantic.dfm_copy.region_option","SNAP BY .5")
        self.check_diagnostics(src,want)

    def test_preprocessor_alias_visibility_and_formats(self):
        decl = 'LAYOUT PATH LAYER "w*"\n'
        alias = self.base + "Alias=Wire\n"
        use = "Out=SIZE Alias BY 1\n"
        self.check(alias + use + decl,self.size,"Alias")
        conditional = "#IFDEF Mode\n" + decl + "#ENDIF\n"
        self.check(alias + conditional + use)
        self.check(alias + conditional + "#IFDEF Mode\n" + use + "#ENDIF", self.size, "Alias")
        self.check(alias + conditional + "#IFNDEF Mode\n" + use + "#ENDIF")
        self.check(alias + conditional + "#IFNDEF Mode\n" + decl + "#ENDIF\n" + use,self.size,"Alias")
        either = alias + '#IFDEF Mode\n' + decl + '#ELSE\nLAYOUT MULTIGON LAYER Wire\n#ENDIF\n'
        self.check(either + use,self.size,"Alias")
        self.check(either + "Out=DFM COPY Alias UID",self.keep,"Alias")
        self.check(either + "Out=DFM COPY Alias REGION\nCanSize=SIZE Out BY 1")
        self.check(either + "Out=DFM COPY Alias REGION SNAP BY 1")
        self.check(either + "Out=DFM COPY Alias SELECT PATHS")
        self.check(either + "#IFNDEF Mode\nOut=DFM COPY Alias SELECT PATHS\n#ENDIF",self.keep,"Alias")
        formatted = either.replace(decl, "LAYOUT SYSTEM GDSII\n"+decl).replace(
            "LAYOUT MULTIGON LAYER", "LAYOUT SYSTEM MFG\nLAYOUT MULTIGON LAYER")
        self.check(formatted + use,self.size,"Alias")
        self.check(formatted.replace("SYSTEM MFG","SYSTEM GDSII") + use)
        self.check(alias + decl + "DMACRO Local Wire { Probe=SIZE Wire BY 2 }")
        self.check(alias + "#DECRYPT\n" + decl + "#ENDCRYPT\n" + use,self.size,"Alias")
        self.check(alias + "LAYOUT SYSTEM GDSII\nLAYOUT MULTIGON LAYER Wire\n" + use)
        self.check(alias + "LAYOUT SYSTEM OASIS\nLAYOUT MULTIGON LAYER Wire\n" + use,self.size,"Alias")
        self.check(alias + 'LAYOUT PATH LAYER "W?*" "[WR]*"\n' + use)
        self.check(alias + 'LAYOUT PATH LAYER "W**IR*E"\n' + use,self.size,"Alias")

    def test_declaration_diagnostics(self):
        path = 'LAYOUT PATH LAYER "W*"\n'
        multi = "LAYOUT MULTIGON LAYER Wire"
        code = "semantic.preservation.conflict"
        self.check(self.base + path + multi,code,"Wire",strict=False)
        self.check(self.base + "#IFDEF M\n" + path + "#ENDIF\n" + multi,code,"Wire",strict=False,severity="warning")
        self.check(self.base + "#IFDEF M\n" + path + "#ELSE\n" + multi + "\n#ENDIF")
        self.check(self.base + "Derived=Wire OR Ring\nLAYOUT PATH LAYER Derived",
                   "semantic.preservation.original_layer","Derived")
        self.check(self.base + 'LAYOUT PATH LAYER "NoMatching*"\n' + multi)

    def test_settings_that_cannot_coexist(self):
        both = ('FLATTEN CELL "Top"', 'FLATTEN INSIDE CELL "Top"', 'PUSH CELL "Top"',
                "LAYOUT WINDOW LAYER Wire", "LAYOUT WINDEL LAYER Wire", 'LAYOUT WINDOW CELL "Top"',
                'LAYOUT WINDEL CELL "Top"', "LAYOUT MERGE ON INPUT YES", "SNAP OFFGRID YES")
        clip = "LAYOUT WINDOW CLIP YES"
        allowed = ("LAYOUT MERGE ON INPUT NO", "SNAP OFFGRID NO", "LAYOUT WINDOW CLIP NO")
        code = "semantic.preservation.setting_conflict"
        src, want, cases = self.base+"LAYOUT SYSTEM OASIS\n", [], 0
        for kind in ("PATH","MULTIGON"):
            decl = f"LAYOUT {kind} LAYER Wire"
            for setting in (*both,clip,*allowed):
                for first,last,disjoint in ((decl,setting,False),(setting,decl,False),(decl,setting,True)):
                    src += f"#IFDEF Scenario Case{cases}\n"
                    if disjoint:
                        src += "#IFDEF Choose\n"+first+"\n#ELSE\n"+last+"\n#ENDIF\n"
                    else:
                        src += first+"\n"
                        if setting in both or setting==clip and kind=="PATH":
                            want.append((code,"error",len(src),len(src)+len(last)))
                        src += last+"\n"
                    src += "#ENDIF\n"
                    cases += 1
        self.assertEqual((cases,len(want)),(78,38))
        self.check_diagnostics(src,want,strict=False)
        path = "LAYOUT PATH LAYER Wire"
        self.check(self.base+"#IFDEF M\n"+path+"\n#ENDIF\n"+clip,code,clip,strict=False,severity="warning")
        self.check(self.base+"#IFDEF M\n"+path+"\n#ELSE\nLAYOUT MULTIGON LAYER Wire\n#ENDIF\n"+both[0],
                   code,both[0],strict=False)
        self.check(self.base+"#IFDEF M\n"+both[2]+"\n#ELSE\n"+both[-1]+"\n#ENDIF\n"+path,
                   code,path,strict=False)
        self.check(self.base+path+"\nLAYOUT WINDOW 0 0 10 10")

    def test_all_two_switch_designations(self):
        # Each four-element row specifies the actual kind for each valuation of two switches.
        arms = list(product((False,True),repeat=2))
        tables = list(product((None,"PATH","MULTIGON"),repeat=len(arms)))
        names = [f"Tile{i}" for i in range(len(tables))]
        rows = [f"LAYER {name} {i+1}\n" for i,name in enumerate(names)]
        def opener(key,on):
            return ("#IFDEF " if on else "#IFNDEF ")+key+"\n"
        for col,(left,right) in enumerate(arms):
            rows.extend([opener("ModeL",left),opener("ModeR",right)])
            for kind in ("PATH","MULTIGON"):
                members = [n for n,t in zip(names,tables) if t[col]==kind]
                rows.append("LAYOUT "+kind+" LAYER "+" ".join(members)+"\n")
            rows.append("#ENDIF\n#ENDIF\n")
        want, count = [], 0
        offset = sum(map(len,rows))
        for left,right in product((None,False,True),repeat=2):
            prefix = "".join(opener(k,on) for k,on in (("ModeL",left),("ModeR",right)) if on is not None)
            rows.append(prefix)
            offset += len(prefix)
            visible = [i for i,(a,b) in enumerate(arms) if left in (None,a) and right in (None,b)]
            for name,table in zip(names,tables):
                possibilities = {table[i] for i in visible}
                definite = None not in possibilities
                for rhs, code, fragment, bad in (
                        ("SIZE "+name+" BY 1", self.size, name, definite),
                        ("DFM COPY "+name+" UID", self.keep, name, definite),
                        ("DFM COPY "+name+" SELECT PATHS", self.keep, name, possibilities=={"MULTIGON"}),
                        ("DFM COPY "+name+" SELECT MULTIGONS", self.keep, name, possibilities=={"PATH"}),
                        ("DFM COPY "+name+" REGION SNAP BY 1", "semantic.dfm_copy.region_option", "SNAP BY 1", possibilities=={"MULTIGON"}),
                        ("DFM COPY "+name+" REGION STEP 1", "semantic.dfm_copy.region_option", "STEP 1", possibilities=={"PATH"})):
                    row = f"Probe{count}="+rhs+"\n"
                    if bad:
                        start = offset + row.index(fragment)
                        want.append((code,"error",start,start+len(fragment)))
                    rows.append(row)
                    offset += len(row)
                    count += 1
            end = "#ENDIF\n" * sum(x is not None for x in (left,right))
            rows.append(end)
            offset += len(end)
        self.assertEqual((count,len(want)),(4374,1332))
        self.check_diagnostics("".join(rows),want)

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
    def test_complete_reference_decks(self):
        wanted = {"LAYOUT PATH LAYER": 3, "LAYOUT MULTIGON LAYER": 1}
        seen = set()
        for head, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if head not in wanted:
                continue
            src, = blocks
            with self.subTest(topic=head):
                m = re.search(r"(?im)^" + head.replace(" ",r"[ \t]+") + r"[ \t]+(\w+)",src)
                self.assertIsNotNone(m)
                name = m[1]
                defs = [(m[1].upper(),[int(m[2])]) for m in re.finditer(r"(?im)^LAYER[ \t]+(\w+)[ \t]+(\d+)",src)]
                rules = list(re.finditer(r"(?im)^(\w+)[ \t]*\{[ \t]*COPY[ \t]+(\w+)[ \t]*}",src))
                self.assertEqual(len(rules),wanted[head])
                tree, _ = self.trees(src)
                declaration, = (s for s in tree.statements if isinstance(s,ast.Directive) and s.keywords==head.split())
                value, = declaration.arguments
                self.assertIsInstance(value,ast.LayerRef)
                self.assertEqual((value.name,value.start_offset,value.end_offset),(name.upper(),*m.span(1)))
                self.assertEqual([(s.name,s.numbers) for s in tree.statements if isinstance(s,ast.LayerDef)],defs)
                self.assertIn(name.upper(),[key for key,_ in defs])
                actual = [(s.name,s.body[0].operand.name,s.body[0].operand.start_offset,s.body[0].operand.end_offset)
                          for s in tree.statements if isinstance(s,ast.RuleCheckBlock) and s.body[0].op=="COPY"]
                self.assertEqual(actual,[(r[1].upper(),r[2].upper(),*r.span(2)) for r in rules])
                converts = list(re.finditer(r"(?im)^(\w+)[ \t]*=[ \t]*DFM COPY[ \t]+(\w+)[ \t]+(REGION)",src))
                sizes = list(re.finditer(r"(?im)^\w+[ \t]*\{[ \t]*SIZE[ \t]+(\w+)[ \t]+BY[ \t]+([\d.]+)",src))
                self.assertEqual((len(converts),len(sizes)), (1,1) if head=="LAYOUT PATH LAYER" else (0,0))
                for cv, sz in zip(converts,sizes,strict=True):
                    op, = (s.expression for s in tree.statements if isinstance(s,ast.LayerAssignment) and s.name==cv[1].upper())
                    layer, = op.operands
                    opt, = op.modifiers
                    size, = (s.body[0] for s in tree.statements if isinstance(s,ast.RuleCheckBlock) and s.body[0].op=="SIZE")
                    self.assertEqual((op.op,layer.name,layer.start_offset,layer.end_offset),("DFM COPY",name.upper(),*cv.span(2)))
                    self.assertEqual((opt.kind,opt.start_offset,opt.end_offset),("REGION",*cv.span(3)))
                    self.assertEqual((size.operands[0].name,sz[1].upper()),(cv[1].upper(),cv[1].upper()))
                    self.assertEqual(size.modifiers[0][1].value,float(sz[2]))
                self.check(src)
                self.check(src + "\nProbe=DFM COPY " + name + " UID",self.keep,name)
                self.check(src + "\nProbe=SIZE " + name + " BY 1",self.size,name)
                self.check(src + "\nConverted=DFM COPY " + name + " REGION\nProbe=SIZE Converted BY 1")
            seen.add(head)
        self.assertEqual(seen,set(wanted))
