import json
import os
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import ast, parse_with_diagnostics, validate_svrf
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import LAYOUT_INPUT_EXAMPLES, reference_pages

BAD = "semantic.directive.invalid_value"
PLACE = "semantic.layout_input.place"
FORMAT = "semantic.layout_input.lefdef"
DUP = "semantic.layout_input.duplicate"
STREAM = "semantic.layout_input.stdin"


class LayoutInputs(CrossParserChecks):
    def test_per_file_option_pairs(self):
        opts = ("MAG 3","MAG AUTO","MAGX .5","MAGY 2","PREC .5","PREC 2 3","BUMP -2","GOLDEN")
        cases, shapes = [], []
        for one,two,split,sep in product(opts,opts,(False,True),(" ","\n")):
            src='LAYOUT PATH "A" '+one+sep+('"B" ' if split else '')+two
            a,b=one.split()[0],two.split()[0]
            conflict=not split and (a==b or {a,b} in ({"MAG","MAGX"},{"MAG","MAGY"}))
            i=src.rindex(two)
            cases.append((src, [(BAD,"error",i,i+len(two))] if conflict else []))
            x,y=(w if w=="MAG AUTO" else w.split()[0] for w in (one,two))
            shapes.append([[x],[y]] if split else [[x,y]])
        tree,_=self.trees("\n".join(s for s,_ in cases))
        self.assertEqual([[[f.kind for f in db.options] for db in stmt.arguments] for stmt in tree.statements],shapes)
        check_matrix(self,cases,strict=True)
        for key in ("BUMP","MAGX","PREC"):
            t,_=self.trees('LAYOUT PATH "A"\n'+key+' - 2')
            self.assertEqual(len(t.statements),2)
            self.assertEqual(t.statements[0].source_text,'LAYOUT PATH "A"')

    def test_file_ownership_and_case(self):
        src = ('layout\npath ${Root}/First.15a bump -3 magx 2 magy 4\n'
               '"STDIN" PREC 2 3 MAG AUTO golden 25.13a\nLAYOUT PRIMARY MiXeD')
        tree, _ = self.trees(src)
        files, primary = tree.statements
        a, b, c = files.arguments
        self.assertEqual((a.path.name, b.path.value, c.path.name, primary.arguments[0].name),
                         ("${Root}/First.15a", "STDIN", "25.13a", "MiXeD"))
        self.assertEqual([[f.kind for f in item.options] for item in (a,b,c)],
                         [["BUMP","MAGX","MAGY"],["PREC","MAG AUTO","GOLDEN"],[]])
        self.assertEqual([n.value for n in b.options[0].arguments], [2,3])
        for node, text in ((b, '"STDIN" PREC 2 3 MAG AUTO golden'), (b.path, '"STDIN"'),
                           (b.options[1], "MAG AUTO"), (primary.arguments[0], "MiXeD")):
            self.assertEqual((node.start_offset,node.end_offset), (src.index(text),src.index(text)+len(text)))
        self.check(src)
        for path in ("STDIN/data", "MAGX.13a", "GOLDEN-part", "LAYER:part", '"STDIN"', "15.3a", "extless"):
            with self.subTest(path=path):
                t,_ = self.trees("LAYOUT PATH "+path)
                self.assertIsInstance(t.statements[0].arguments[0], ast.LayoutInputFile)
                self.check("LAYOUT PATH "+path)
        t,_ = self.trees("LAYOUT PATH stdin")
        self.assertEqual(t.statements[0].arguments[0].kind,"STDIN")

    def test_wrapped_numeric_leading_layout_names(self):
        for suffix in ("", "2"):
            with self.subTest(suffix=suffix):
                src = (f"LAYOUT PATH{suffix}\n23/MiX.gds\n42-Other.gds MAG AUTO\n"
                       f"LAYOUT PRIMARY{suffix}\n23-Die\nLAYOUT SYSTEM{suffix} GDSII")
                tree, _ = self.trees(src)
                self.check(src)
                paths, primary, _ = tree.statements
                first, second = paths.arguments
                self.assertEqual(first.options, [])
                self.assertEqual([o.kind for o in second.options], ["MAG AUTO"])
                for node, name in ((first.path, "23/MiX.gds"), (second.path, "42-Other.gds"),
                                   (primary.arguments[0], "23-Die")):
                    self.assertIsInstance(node, ast.TraceName)
                    self.assertEqual(node.name, name)
                    self.assertEqual((node.start_offset, node.end_offset), (src.index(name), src.index(name)+len(name)))
                self.check(src.replace("23-Die", "23*Die"), "semantic.layout_input.wildcard", "23*Die")
                self.check(src.replace("23-Die", '"23*Die"'))
                for prior, expr in product(("", " Db"), ("2+3", "2 - 3")):
                    tree, _ = self.trees(f"LAYOUT PATH{suffix}{prior}\n{expr}")
                    path, operation = tree.statements
                    self.assertEqual(len(path.arguments), int(bool(prior)))
                    self.assertIsInstance(operation, ast.BinaryOp)

    def test_factor_domains_and_top_names(self):
        for s, code, site in (
                ("LAYOUT MAGNIFY 0", BAD, "0"), ("LAYOUT MAGNIFY Y -2", BAD, "-2"),
                ("LAYOUT MAGNIFY AUTO PLACE", BAD, "PLACE"), ("LAYOUT MAGNIFY X 2 X 3", BAD, "X 3"),
                ("LAYOUT MAGNIFY 2 Y 3", BAD, "Y 3"), ("LAYOUT MAGNIFY X 2 AUTO", BAD, "AUTO"),
                ("LAYOUT MAGNIFY 2 PLACE PLACE", BAD, "PLACE"),
                ("VARIABLE Scale 0\nLAYOUT PATH In MAG Scale", BAD, "Scale"),
                ("LAYOUT PATH In MAG (2 - 2)", BAD, "(2 - 2)"),
                ("LAYOUT PATH In PREC .5 2", BAD, ".5"), ("LAYOUT PATH In PREC 2 0", BAD, "0"),
                ("LAYOUT PATH In MAG AUTO MAGX 2", BAD, "MAGX 2"),
                ("LAYOUT PATH In MAGY 2 MAG AUTO", BAD, "MAG AUTO"),
                ("LAYOUT PATH In GOLDEN GOLDEN", BAD, "GOLDEN"),
                ("LAYOUT PATH STDIN Next", STREAM, "Next"), ("LAYOUT PATH Data STDIN", STREAM, "STDIN"),
                ("LAYOUT PATH STDIN MAG 2", STREAM, "MAG 2"),
                ("LAYOUT PATH GOLDEN", "semantic.layout_input.filename", "GOLDEN"),
                ('LAYOUT PATH ""', BAD, '""'), ('LAYOUT PRIMARY ""', BAD, '""'),
                ("LAYOUT PRIMARY *CoRe*", "semantic.layout_input.wildcard", "*CoRe*"),
                ("LAYOUT MAGNIFY FACTOR\nVARIABLE FACTOR 1","semantic.variable.before_definition","FACTOR")):
            if code.endswith("before_definition"):
                at = s.index(site)
                self.check_diagnostics(s, [(code,"error",at,at+len(site))])
            else:
                with self.subTest(s=s):
                    self.check(s,code,site)
        for s in ('LAYOUT MAGNIFY AUTO','LAYOUT MAGNIFY .2 PLACE','LAYOUT MAGNIFY Y 8 X (1 / 2)',
                  'VARIABLE Scale 4\nLAYOUT MAGNIFY Scale + 2','LAYOUT PATH A MAG AUTO B MAGX 2',
                  'LAYOUT PATH A PREC 2.5 B PREC 2 3','LAYOUT PATH A BUMP -2 GOLDEN B GOLDEN',
                  'LAYOUT PRIMARY "*CoRe*"','LAYOUT SYSTEM SPICE\nLAYOUT PRIMARY "*"',
                  'LAYOUT PATH A MAGX 2\nLAYOUT MAGNIFY 3 PLACE'):
            self.trees(s)
            self.check(s)

    def test_boundaries_and_recovery(self):
        for nxt in ("MAG = COPY 1", "BUMP { COPY 1 }", "Track OR Wire", "Track ? X : Y", "2 + 3", "LAYOUT PRIMARY Next"):
            t,_ = self.trees('LAYOUT PATH "One" PREC 2\n'+nxt)
            self.assertEqual(len(t.statements),2)
            self.assertEqual(t.statements[0].source_text,'LAYOUT PATH "One" PREC 2')
        for key in ("PATH","PRIMARY"):
            t,_ = self.trees("LAYOUT "+key+'\nINCLUDE "NameList"')
            self.assertTrue(t.statements[0].arguments[0].embedded)
        for bad in ("LAYOUT PATH A MAG", "LAYOUT MAGNIFY X", "LAYOUT PRIMARY First Second"):
            src=bad+"\nNext = COPY 1"
            tree, ds=parse_with_diagnostics(src)
            self.assertTrue(ds)
            self.assertEqual(tree.statements[-1].name,"NEXT")
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(json.loads(self.native(src,"--ast"))["statements"][-1],tree.statements[-1].to_dict(False))

    def test_system_formats_and_version_fields(self):
        for fmt in ("GDS","GDS2","GDSII","OASIS","AUTO","SPICE","LEFDEF","CNET","ASCII","MFG","OA","OPENACCESS"):
            self.check("LAYOUT SYSTEM "+fmt)
        for name,version in product(("OPENACCESS","OA"),("22.43","22.50","22.60")):
            src="layout\nsystem "+name+'\n"'+version+'"'
            self.trees(src)
            self.check(src)
        for tail, code, site in (("OA 22.50",BAD,"22.50"),('OA "22.00"',BAD,'"22.00"'),
                                 ('"GDSII"',BAD,'"GDSII"'),("Unlisted",BAD,"Unlisted"),
                                 ('SPICE "22.50"',"semantic.directive.argument_shape",'"22.50"'),
                                 ('OA "22.60" Extra',"semantic.directive.argument_shape","Extra")):
            self.check("LAYOUT SYSTEM "+tail,code,site)
        for key in ("WIDTH","EXTENSION"):
            src="LAYOUT PATH "+key+" MULTIPLE"
            t,_=self.trees(src+" 2")
            self.assertEqual(t.statements[0].keywords,src.split())
            self.assertEqual(t.statements[0].arguments[0].value,2)
            self.check(src,"semantic.directive.missing_argument",src)

    def test_reachable_configurations(self):
        worlds = {0,1,2,3}
        arms = (("",worlds), ("#IFDEF F",{1,3}), ("#IFNDEF F",{0,2}), ("#IFDEF G",{2,3}))
        def wrap(arm, body):
            return arm[0]+"\n"+body+"\n#ENDIF" if arm[0] else body
        for strict in (False, True):
            cases=[]
            for layout, mag, use, option, late in product(arms,arms,arms,("MAG 3","MAG AUTO","MAGX 2","MAGY 2"),(False,True)):
                inp=wrap(use,"LAYOUT PATH A "+option+" OtherDb")
                donors=wrap(layout,"LAYOUT SYSTEM LEFDEF")+"\n"+wrap(mag,"LAYOUT MAGNIFY 2 PLACE")
                src=inp+"\n"+donors if late else donors+"\n"+inp
                at=src.index(option)
                want=[]
                for code, arm in ((FORMAT,layout),(PLACE,mag)):
                    if (code!=PLACE or option.startswith("MAG ")) and use[1] & arm[1]:
                        want.append((code,"error" if strict or use[1]<=arm[1] else "warning",at,at+len(option)))
                cases.append((src,sorted(want)))
            self.assertEqual(len(cases),512)
            check_matrix(self,cases,strict=strict)
        for a,b in (('PRIMARY "A"','PRIMARY "B"'),("MAGNIFY AUTO","MAGNIFY 2"),("SYSTEM GDS","SYSTEM SPICE")):
            d1,d2="LAYOUT "+a,"LAYOUT "+b
            self.check(d1+"\n"+d2,DUP,d2)
            self.check("#IFDEF Mode\n"+d1+"\n#ELSE\n"+d2+"\n#ENDIF")
        self.check("LAYOUT PATH A\nLAYOUT PATH B")
        src = ("#IFDEF F\nLAYOUT MAGNIFY 2 PLACE\n#ELSE\nLAYOUT MAGNIFY 3 PLACE\n#ENDIF\n"
               "LAYOUT PATH A MAG AUTO")
        self.check(src,PLACE,"MAG AUTO",strict=False)

    def test_include_and_plaintext_origin(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp); part=base/"part.15a"; top=base/"deck"
            data='#DECRYPT\r\nLAYOUT PATH "Db" MAG 2\r\n#ENDCRYPT\r\n'
            part.write_bytes(data.encode())
            top.write_bytes(b'INCLUDE "part.15a"\nLAYOUT MAGNIFY 2 PLACE\n')
            ds=validate_svrf(top.read_text(),filename=str(top),run_directory=base,strict=True).diagnostics
            start=data.index("MAG 2")
            want=[(PLACE,"part.15a",start,start+5)]
            self.assertEqual([(d.code,Path(d.filename).name,d.start_offset,d.end_offset) for d in ds],want)
            if os.getenv("SVRF_NATIVE_EXE"):
                q=subprocess.run([os.environ["SVRF_NATIVE_EXE"],"--strict","--validate","--diagnostics","--origins",
                                  "--run-directory",str(base),str(top)],capture_output=True,timeout=25)
                self.assertEqual(q.returncode,1)
                self.assertEqual([(d["code"],Path(d["filename"]).name,d["start_offset"],d["end_offset"])
                                  for d in json.loads(q.stdout)],want)

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
    def test_worked_fields(self):
        count=0
        for title,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            for i in LAYOUT_INPUT_EXAMPLES.get(title,()):
                src=blocks[i-1]; tree,_=self.trees(src)
                self.check(src)
                rows={tuple(s.keywords[:2]):s for s in tree.statements if isinstance(s,ast.Directive)}
                stmt=rows[tuple(title.split())]
                if title=="LAYOUT MAGNIFY":
                    val,=stmt.arguments
                    self.assertEqual(val.kind if i==1 else val.value,("AUTO",5,.5,4.2)[i-1])
                else:
                    path=rows["LAYOUT","PATH"]
                    parts=re.search(r"(?mi)^LAYOUT PATH[ \t]+(.+)",src)[1].split("//")[0]
                    names=re.findall(r'"([^"]*)"|(\S+)',parts)
                    names=names[:2 if title=="LAYOUT PATH" and i in (2,3) else 1]
                    self.assertEqual([(type(f.path),f.path.value if isinstance(f.path,ast.StringLiteral) else f.path.name)
                                      for f in path.arguments],
                                     [(ast.StringLiteral,a) if a else (ast.TraceName,b) for a,b in names])
                    opts=[f for item in path.arguments for f in item.options]
                    self.assertEqual([f.kind for f in opts],["PREC","MAG AUTO"] if title=="LAYOUT PATH" and i==4 else [])
                    if opts:
                        self.assertEqual(opts[0].arguments[0].value,1000)
                    if title=="LAYOUT PRIMARY":
                        self.assertEqual(stmt.arguments[0].value,"ring")
                    if title=="LAYOUT SYSTEM":
                        self.assertEqual(stmt.keywords[2:]+stmt.arguments,{1:["GDS"],2:["SPICE"],6:["OA","22.50"],8:["MFG"]}[i])
                count+=1
        self.assertEqual(count,13)
