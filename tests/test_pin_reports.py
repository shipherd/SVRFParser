"""Pin report elements, database flags and preprocessor-dependent prerequisites."""
from itertools import product
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import parse_with_diagnostics, validate_svrf
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages

PIN="LVS REPORT PINSWAPPED"
DB="MASK SVDB DIRECTORY"
MODE="ORIGINAL SUBTYPE"
MISSING="semantic.pinswapped.missing_svdb"


class PinReports(CrossParserChecks):
    def test_literal_selectors_and_source_sites(self):
        src=PIN+' N0(Mix)\nR1\n(\n"copy"\n)\n"ORIGINAL" plain\nNext = COPY 1'
        self.check(src)
        _, trees=self.trees(src)
        for tree in trees:
            report,next_stmt=tree["statements"]
            self.assertEqual((report["keywords"],next_stmt["name"]),(PIN.split(),"NEXT"))
            fields=report["arguments"]
            self.assertEqual([f["type"] for f in fields],["DeviceSelector"]*4)
            def literal(n):
                return None if n is None else (n["type"],n.get("value",n.get("name")))
            self.assertEqual([(literal(f["component_type"]),literal(f["component_subtype"])) for f in fields],
                [(("TraceName","N0"),("TraceName","Mix")),(("TraceName","R1"),("StringLiteral","copy")),
                 (("StringLiteral","ORIGINAL"),None),(("TraceName","plain"),None)])
            self.assertEqual([src[slice(*offsets(f))] for f in fields],["N0(Mix)",'R1\n(\n"copy"\n)','"ORIGINAL"',"plain"])
        for path in ("PINSWAPPED/Out","PINSWAPPED-Case",'"PINSWAPPED"'):
            _, trees=self.trees("LVS REPORT "+path)
            for tree in trees:
                d,=tree["statements"]
                self.assertEqual((d["keywords"],d["arguments"]),(["LVS","REPORT"],[path.strip('"')]))
        self.check(PIN+" N0\n"+PIN+" N1")

    def test_database_options_conflicts_and_paths(self):
        flags=("QUERY","CCI","PINLOC","NOPINLOC","XRC","XACT","NOPEXPCELLS","RECON","SI","ANNOTATE DEVICES",
               "IXF","NXF","PHDB","GDSII","XDB","DV","SLPH","NETLIST","NOFLAT","BY GATE","OMN","MUWDB","XFORMS")
        for flag in flags:
            src=DB+" Dir/MiX "+flag
            self.check(src)
            _, trees=self.trees(src)
            for tree in trees:
                d,=tree["statements"]
                path,setting=d["arguments"]
                self.assertEqual((path["type"],path["value"],setting["kind"]),("StringLiteral","Dir/MiX",flag))
        self.check(DB+" out BY GATE")
        self.check(DB+" out QUERY BY GATE")
        for a,b in (("XACT","XRC"),("NOPINLOC","PINLOC"),("PINLOC","NOPINLOC"),("XRC","XACT")):
            self.check(f"{DB} out {a} {b}","semantic.svdb.conflict",b)
            self.check(f"{DB} out\n#IFDEF F\n{a}\n#ELSE\n{b}\n#ENDIF")
            self.check(f"{DB} out\n#IFDEF F\n{a}\n#ENDIF\n{b}","semantic.svdb.conflict",b,False,"warning")
        self.check(DB+" "+'""'+" QUERY","semantic.directive.invalid_value",'""')
        self.check(PIN,"semantic.directive.missing_argument",PIN)
        self.check(PIN+' D("")',"semantic.directive.invalid_value",'""')

    def test_following_arithmetic_is_not_a_selector_or_flag(self):
        for prior,tail in ((PIN+" D","X ? 1 : 2"),(PIN+" D","0 / 2"),(PIN+" D","(1) ? 2 : 3"),
                           (DB+" out SI","QUERY ? 1 : 0"),(PIN+" D","(1 OR 2) COPY")):
            src=prior+"\n"+tail
            _, trees=self.trees(src)
            for tree in trees:
                setting,stmt=tree["statements"]
                self.assertEqual((offsets(setting),offsets(stmt)),((0,len(prior)),(len(prior)+1,len(src))))

    def test_mode_matrix(self):
        cases=[]
        for spelling,mask,original,model in product(("QUERY",'"XDB"',"Dir/MiX"),range(8),(False,True),("","(Mixed)")):
            modes=[s for i,s in enumerate(("CCI","QUERY","XDB")) if mask & (1<<i)]
            row=PIN+(" "+MODE if original else "")+" C"+model
            src=row+"\n"+" ".join([DB,spelling,*modes])
            at=src.find(MODE)
            cases.append((src,[(MISSING,"error",at,at+len(MODE))] if original and not mask else []))
        check_matrix(self,cases,strict=True)

    def test_guarded_mode_and_mixed_statement_blocks(self):
        for strict in (False,True):
            cases=[]
            for yes,no,client in product(("CCI","SI"),("QUERY","XRC"),(0,1,2)):
                request=PIN+" "+MODE+" D"
                src=DB+" DBFile\n#IFDEF Flag\n"+yes+"\n#ELSE\n"+no+"\n#ENDIF\n"
                src+=request if not client else ("#IFDEF" if client==1 else "#IFNDEF")+" Flag\n"+request+"\n#ENDIF"
                bits=({1} if yes=="CCI" else set()) | ({2} if no=="QUERY" else set())
                required={client} if client else {1,2}
                at=src.index(MODE)
                want=[] if required<=bits else [(MISSING,"error" if strict or not bits & required else "warning",at,at+len(MODE))]
                cases.append((src,want))
            check_matrix(self,cases,strict=strict)
        src=DB+" db\n#IFDEF F\n#IFNDEF G\nCCI\n#ELSE\nXDB\n#ENDIF\n#ELSE\nQUERY\n#ENDIF\n"+PIN+" "+MODE+" D"
        self.check(src)
        _, trees=self.trees(src)
        for tree in trees:
            db,pins=tree["statements"]
            self.assertEqual((db["arguments"][1]["type"],pins["arguments"][0]["kind"]),("IfDef",MODE))
        src=DB+" db QUERY\n#IFDEF F\nLAYER M 1\n#ENDIF"
        _, trees=self.trees(src)
        for tree in trees:
            self.assertEqual([n["type"] for n in tree["statements"]],["Directive","IfDef"])

    def test_include_protected_origin_and_recovery(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp); source="#ENCRYPT\n"+PIN+" "+MODE+" D\n#ENDCRYPT\n"
            inner=base/"part.15a";inner.write_bytes(source.encode());root=base/"top";root.write_bytes(b'INCLUDE "part.15a"\n')
            def check(want):
                ds=validate_svrf(root.read_text(),filename=str(root),run_directory=base,strict=True).diagnostics
                self.assertEqual([(d.code,Path(d.filename).name,d.start_offset,d.end_offset) for d in ds],want)
                if os.getenv("SVRF_NATIVE_EXE"):
                    result=subprocess.run([os.environ["SVRF_NATIVE_EXE"],"--strict","--validate","--diagnostics","--origins",
                                           "--run-directory",str(base),str(root)],capture_output=True,timeout=25)
                    self.assertEqual(result.returncode,int(bool(want)))
                    self.assertEqual([(d["code"],Path(d["filename"]).name,d["start_offset"],d["end_offset"])
                                      for d in json.loads(result.stdout)],want)
            at=source.index(MODE)
            check([(MISSING,"part.15a",at,at+len(MODE))])
            root.write_bytes(b'INCLUDE "part.15a"\nMASK SVDB DIRECTORY out CCI\n')
            check([])
        for tail in ("D(","D(Model","D()","D(Model Extra)","(Model)","D(M) )"):
            src=PIN+" "+tail+"\nNext = COPY 1"
            tree,ds=parse_with_diagnostics(src)
            self.assertTrue(ds)
            self.assertEqual(tree.statements[-1].name,"NEXT")
            if os.getenv("SVRF_NATIVE_EXE"):
                got=json.loads(self.native(src,"--ast"))
                self.assertEqual(got["statements"][-1],tree.statements[-1].to_dict(False))

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
    def test_reference_pin_and_database_examples(self):
        found=0
        expected=[("QUERY",),("QUERY","CCI"),("IXF","NXF","SLPH"),("XRC","QUERY","CCI"),("SI","IfDef")]
        for title,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in (PIN,DB):
                continue
            for i,src in enumerate(blocks):
                self.check(src)
                _, trees=self.trees(src)
                for tree in trees:
                    stmt,=tree["statements"]
                    self.assertEqual(stmt["keywords"],title.split())
                    args=stmt["arguments"]
                    if title==PIN:
                        self.assertEqual([(n["component_type"]["name"],n["component_subtype"]["name"]) for n in args],
                                         [("MP","p_hv"),("MN","n_hv")])
                    else:
                        self.assertEqual(tuple(f.get("kind",f["type"]) for f in args[1:]),expected[i])
                        if i==4:
                            self.assertEqual(args[-1]["then_body"][0]["kind"],"RECON")
                found+=1
        self.assertEqual(found,6)
