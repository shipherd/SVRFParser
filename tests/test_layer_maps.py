"""LAYER MAP grammar, source intervals and statement ownership."""
import json
import os
from decimal import Decimal
from itertools import product
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import parse_with_diagnostics, validate_svrf_file
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


class LayerMaps(CrossParserChecks):
    def test_field_boundaries_and_ranges(self):
        tokens = "LAYER MAP >= 1.25 < 7 TEXTTYPE <= 6 >= 0 1048575 65535".split()
        variants = ["\n".join(tokens), *(" ".join(tokens[:i])+"\n"+" ".join(tokens[i:]) for i in range(1,len(tokens)))]
        for src in variants:
            with self.subTest(src=src):
                self.check(src)
                _, trees = self.trees(src)
                for tree in trees:
                    m, = tree["statements"]
                    self.assertEqual((m["type"],m["map_type"],m["internal_num"],m["target_texttype"]),
                                     ("LayerMap","TEXTTYPE",1048575,65535))
                    for key,want in (("gds_num",[(">=",1.25),("<",7)]),("type_num",[("<=",6),(">=",0)])):
                        self.assertEqual([(c["op"],c["value"]["value"]) for c in m[key]],want)
                        for c in m[key]:
                            self.assertEqual(src[slice(*offsets(c))].split()[0],c["op"])

    def test_table_four_and_target_matrix(self):
        cases=[]
        for selector,code,site in [
                *[(op+" 2.5",None,"") for op in ("<","<=",">",">=","==","!=")],
                ("<= 0",None,""),(">= 4 <= 4",None,""),("< 4 >= 1",None,""),("123456789012345678901",None,""),
                ("> 9007199254740992 <= 9007199254740993",None,""),
                ("<= 9007199254740992 >= 9007199254740993","interval",">= 9007199254740993"),
                ("== "+"1"+"0"*325,None,""),
                ("< 0","bound","< 0"),(">= -0.25","bound",">= -0.25"),
                ("> 4 <= 4","interval","<= 4"),("< 4 > 9","interval","> 9"),(">= 4 > 7","interval","> 7"),
                ("== 3 < 9","interval","< 9"),("!= 4 >= 2","interval",">= 2"),("< 9 > 3 <= 10","interval","<= 10")]:
            for lhs in (True,False):
                src=f"LAYER MAP {selector if lhs else '2'} TEXTTYPE {'0' if lhs else selector} 4"
                want=[("semantic.layer_map."+code,"error",src.index(site),src.index(site)+len(site))] if code else []
                cases.append((src,want))
        for maximum,fmt in ((1048575,"LAYER MAP 9 DATATYPE 5 {}"),(65535,"LAYER MAP 9 TEXTTYPE 5 7 {}")):
            for value in ("+0","-0",str(maximum),str(maximum+1),"-2","9"*45):
                src=fmt.format(value)
                want=[] if 0<=int(value)<=maximum else [("semantic.layer_map.target_range","error",len(src)-len(value),len(src))]
                cases.append((src,want))
        check_matrix(self,cases,strict=True)
        self.check("LAYER MAP 2 DATATYPE 3 4\nLAYER MAP 2 DATATYPE 3 5")

        cases=[]
        ops=(">","<",">=","<=","==","!=")
        values=("-1","0","0.5","2")
        for op,a,q,b,lhs in product(ops,values,ops,values,(True,False)):
            pairs=((op,Decimal(a)),(q,Decimal(b)))
            prefix="LAYER MAP " if lhs else "LAYER MAP 7 TEXTTYPE "
            first,last=f"{op} {a}",f"{q} {b}"
            src=prefix+first+" "+last+(" DATATYPE 0 11" if lhs else " 11")
            sites=((len(prefix),len(prefix+first)),(len(prefix+first)+1,len(prefix+first+" "+last)))
            want=[("semantic.layer_map.bound","error",*site) for (cmp,x),site in zip(pairs,sites)
                  if x<0 or x==0 and cmp=="<"]
            lower=[(x,cmp==">=") for cmp,x in pairs if cmp in (">",">=")]
            upper=[(x,cmp=="<=") for cmp,x in pairs if cmp in ("<","<=")]
            if (len(lower)!=1 or len(upper)!=1 or lower[0][0]>upper[0][0] or
                    lower[0][0]==upper[0][0] and not (lower[0][1] and upper[0][1])):
                want.append(("semantic.layer_map.interval","error",*sites[1]))
            cases.append((src,sorted(want)))
        self.assertEqual(len(cases),1152)
        check_matrix(self,cases,strict=True)

    def test_compound_whitespace_and_optional_target(self):
        fields="LAYER MAP >= 2 TEXTTYPE 0 4 8".split()
        rows=["".join(("\n" if mask & 1<<(i-1) else " ")+v if i else v for i,v in enumerate(fields))
              for mask in range(1<<(len(fields)-1))]
        src="\n".join(rows)+"\n8:End { COPY 1 }"
        self.check(src)
        _, trees=self.trees(src)
        for tree in trees:
            *maps,final=tree["statements"]
            self.assertEqual(final["name"],"8:END")
            for node,row in zip(maps,rows,strict=True):
                self.assertEqual((node["type"],node["gds_num"][0]["op"],node["gds_num"][0]["value"]["value"],
                                  node["type_num"],node["internal_num"],node["target_texttype"]),("LayerMap",">=",2,0,4,8))
                self.assertEqual(src[slice(*offsets(node))],row)

    def test_both_target_locations_in_protected_include(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/"root"
            src="#DECRYPT\r\nLAYER MAP 1 TEXTTYPE 0\r\n1048576\r\n65536\r\n#ENDCRYPT\r\n"
            (base/"leaf.13a").write_bytes(src.encode());root.write_bytes(b'INCLUDE "leaf.13a"\n')
            expected=[("semantic.layer_map.target_range","leaf.13a",src.index(s),src.index(s)+len(s))
                      for s in ("1048576","65536")]
            ds=validate_svrf_file(root,strict=True,run_directory=base).diagnostics
            self.assertEqual([(d.code,Path(d.filename).name,d.start_offset,d.end_offset) for d in ds],expected)
            if exe:=os.getenv("SVRF_NATIVE_EXE"):
                proc=subprocess.run([exe,"--strict","--validate","--origins","--diagnostics","--run-directory",str(base),str(root)],
                                    capture_output=True,timeout=25)
                self.assertEqual(proc.returncode,1)
                self.assertEqual([(d["code"],Path(d["filename"]).name,d["start_offset"],d["end_offset"])
                                  for d in json.loads(proc.stdout)],expected)

    def test_following_rule_and_expression(self):
        for sep,tail in ((" ","2 { COPY 1 }"),("\n","2:Rule { COPY 1 }"),("\n","7 COPY"),
                         ("\n","1 ? 2 : 3"),("\n","1 + 2")):
            src="LAYER MAP 1 TEXTTYPE 2 3"+sep+tail
            _, trees=self.trees(src)
            for tree in trees:
                m,other=tree["statements"]
                self.assertIsNone(m["target_texttype"])
                self.assertEqual(offsets(other),(len(src)-len(tail),len(src)))
        for value in ("0.5","1e2","SomeVar","$SomeVar","(1+2)"):
            src="LAYER MAP 3 DATATYPE "+value+" 5"
            self.check(src,"validation.parse_error",value if value[0] not in "($" else value[0])
        for name in ('"MAP"',"MAP:Real"):
            _, trees=self.trees(f"LAYER {name} 3")
            for tree in trees:
                self.assertEqual(tree["statements"][0]["type"],"LayerDef")
        for prefix in ("LAYER MAP", "LAYER MAP 2 DATATYPE", "LAYER MAP 2 DATATYPE 0"):
            src=prefix+"\n2:Ready { COPY 1 }"
            tree,notes=parse_with_diagnostics(src)
            self.assertEqual((len(notes),tree.statements[-1].name),(1,"2:READY"))
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(json.loads(self.native(src,"--ast"))["statements"][-1],tree.statements[-1].to_dict(False))
        self.check("LAYER MAP 2 DATATYPE 0 3 8","validation.parse_error","8")

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
    def test_complete_reference_maps(self):
        for title,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title!="LAYER MAP":
                continue
            for index,source,kind,bounds,target in ((1,1,"DATATYPE",[(">=",7),("<=",32)],108),
                                                   (4,50,"TEXTTYPE",[("==",10)],10)):
                src=blocks[index-1]
                self.check(src)
                _, trees=self.trees(src)
                for tree in trees:
                    m, = [n for n in tree["statements"] if n["type"]=="LayerMap"]
                    self.assertEqual((m["gds_num"],m["map_type"],[(c["op"],c["value"]["value"]) for c in m["type_num"]],
                                      m["internal_num"],m["target_texttype"]),(source,kind,bounds,target,None))
            return
        self.fail("LAYER MAP reference page not found")
