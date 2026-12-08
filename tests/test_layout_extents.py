"""Layout extent ownership, source locations, validation and whole reference examples."""
import json
import os
from itertools import product
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


BASE = "LAYER W 1\nLAYER M 2\nEdgeA=ANGLE W == 0\nVARIABLE Gap .25\n"


class LayoutExtents(CrossParserChecks):
    def test_extent_owns_at_most_one_layer(self):
        for layer in ("","W","EdgeA","(+12)","(W OR M)","COPY W","OR W M"):
            src=BASE+"Box=EXTENT"+(" "+layer if layer else "")+"\nKeep {COPY W}"
            box,keep=self.trees(src)[0].statements[-2:]
            self.assertEqual([v.source_text for v in box.expression.operands],[layer] if layer else [])
            self.assertEqual(keep.name,"KEEP")
            self.check(src)
        for body, outer in (("EXTENT W AND M","AND"),("EXTENT (W OR M) OR M","OR"),
                            ("(EXTENT) NOT W","NOT"),("EXTENT DRAWN W AND M","AND"),
                            ("EXTENT CELL Chip WITH WIDTH == 1","WITH WIDTH")):
            x=self.trees(BASE+"Box="+body)[0].statements[-1].expression
            self.assertEqual(x.op,outer)
        for body in ("MAGNIFY EXTENT BY 2","MAGNIFY (EXTENT (W OR M)) BY 2",
                     "MAGNIFY EXTENT DRAWN ORIGINAL BY 2","MAGNIFY EXTENT CELL Chip BY 2"):
            self.trees(BASE+"Box="+body)

    def test_drawn_layer_lists(self):
        for sep in (" ","\n","\r\n"):
            for fields, included, ignored in (
                ("",[],[]),("ORIGINAL",[],[]),("W M 1048575",["W","M","1048575"],[]),
                ("W IGNORE 22 M",["W"],["22","M"]),("ORIGINAL IGNORE M 4",[],["M","4"]),
                ("IGNORE W +3",[],["W","+3"]),
            ):
                raw=sep.join(("EXTENT DRAWN "+fields).split())
                src=BASE+"Box="+raw+"\nKeep {COPY W}"
                with self.subTest(raw=raw):
                    e=self.trees(src)[0].statements[-2].expression
                    self.assertEqual((e.op,e.source_text),("EXTENT DRAWN",raw))
                    self.assertEqual([v.source_text for v in e.operands],included)
                    self.assertEqual([f.kind for f in e.modifiers],
                                     (["ORIGINAL"] if fields.startswith("ORIGINAL") else [])+(["IGNORE"] if ignored else []))
                    if ignored:
                        self.assertEqual([v.source_text for v in e.modifiers[-1].arguments],ignored)
                    self.check(src)

    def test_cell_names_and_distances(self):
        for sep in (" ","\r\n"):
            parts=("EXTENT","CELL","MiXeD.Cell",'"Leaf*"',"MAPPED","OCCUPIED","UNDER","3*Gap","RING",".5","WINDOW","PRESERVE")
            raw=sep.join(parts)
            src=BASE+"Box="+raw+"\nKeep {COPY W}"
            op=self.trees(src)[0].statements[-2].expression
            self.assertEqual((op.op,op.source_text),("EXTENT CELL",raw))
            self.assertEqual([(type(x).__name__,x.source_text) for x in op.operands],
                             [("LayerRef","MiXeD.Cell"),("StringLiteral",'"Leaf*"')])
            self.assertEqual(op.operands[0].name,"MiXeD.Cell")
            self.assertEqual([f.kind for f in op.modifiers],["MAPPED OCCUPIED","UNDER","RING","WINDOW PRESERVE"])
            val=op.modifiers[1].arguments[0]
            self.assertEqual((val.op,val.left.value,val.right.name,val.source_text),("*",3,"GAP","3*Gap"))
            self.check(src)
        for body in ('"A*" WITH MATCH GOLDEN','Chip ORIGINAL WINDOW PRESERVE','"/^Cell[A-Z]" RING MAX(Gap,.5)',
                     'LIST GCells ORIGINAL OCCUPIED WITH MATCH', '001 "Core"', 'Analog-Top $CellName', '"/[a/b]"'):
            src=BASE+'LAYOUT CELL LIST GCells "Pin*"\nBox=EXTENT CELL '+body
            self.trees(src)
            self.check(src)

    def test_cell_option_combinations_next_to_other_extents(self):
        names = (("MiX", ["MiX"], []), ('"Pin*" SubCell', ['"Pin*"', "SubCell"], []),
                 ("LIST BankCells", [], ["LIST"]))
        modes = ("", "ORIGINAL", "ORIGINAL OCCUPIED", "MAPPED", "MAPPED OCCUPIED")
        distances = (("", []), ("OVER 1", ["OVER"]), ("UNDER .5", ["UNDER"]),
                     ("RING Gap", ["RING"]), ("OVER 1 RING .25", ["OVER", "RING"]),
                     ("UNDER 2 RING Gap", ["UNDER", "RING"]),
                     ("WITH MATCH", ["WITH MATCH"]), ("WITH MATCH GOLDEN", ["WITH MATCH GOLDEN"]))
        for sep in (" ", "\r\n"):
            rows = [BASE, 'LAYOUT CELL LIST BankCells "Leaf*"']
            expected = []
            for (name, operands, selectors), mode, (distance, fields), window in product(
                    names, modes, distances, ("", "WINDOW PRESERVE")):
                body = sep.join(("EXTENT CELL " + " ".join((name, mode, distance, window))).split())
                rows.append(f"Box{len(expected)} = " + body)
                expected.append((body, operands, selectors + ([mode] if mode else []) +
                                 fields + ([window] if window else [])))
            rows.extend(("Hull = EXTENT (Box0 OR W)", "Drawn = EXTENT DRAWN W IGNORE M",
                         "Keep {COPY Drawn}"))
            src = "\n".join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual(len(expected), 240)
            boxes = tree.statements[-len(expected)-3:-3]
            for stmt, (body, operands, fields) in zip(boxes, expected, strict=True):
                op = stmt.expression
                self.assertEqual((op.op, op.source_text), ("EXTENT CELL", body))
                self.assertEqual([x.source_text for x in op.operands], operands)
                self.assertEqual([f.kind for f in op.modifiers], fields)
            hull, drawn, keep = tree.statements[-3:]
            self.assertEqual(hull.expression.operands[0].source_text, "(Box0 OR W)")
            self.assertEqual(drawn.expression.modifiers[0].arguments[0].source_text, "M")
            self.assertEqual(keep.name, "KEEP")

    def test_invalid_fields_and_recovery(self):
        for body in ("EXTENT W M","EXTENT DRAWN ORIGINAL W","EXTENT DRAWN W ORIGINAL","EXTENT DRAWN IGNORE",
                     "EXTENT DRAWN IGNORE IGNORE W","EXTENT DRAWN W IGNORE M IGNORE W","EXTENT CELL","EXTENT CELL LIST",
                     "EXTENT CELL A LIST X","EXTENT CELL LIST X Chip","EXTENT CELL LIST $Cells",
                     "EXTENT CELL A*","EXTENT CELL A OCCUPIED","EXTENT CELL A GOLDEN","EXTENT CELL A WINDOW",
                     "EXTENT CELL A ORIGINAL ORIGINAL","EXTENT CELL A RING","EXTENT CELL A WITH MATCH GOLDEN GOLDEN"):
            with self.subTest(body=body):
                src="Box="+body+"\nKeep {COPY W}"
                t,ds=parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertIsInstance(t.statements[0],ast.ErrorNode)
                self.assertEqual((t.statements[-1].name,t.statements[-1].start_offset),("KEEP",src.index("Keep")))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src,"--ast")),json.loads(json.dumps(t.to_dict(False))))

    def test_semantic_limits(self):
        for body,code,site in (
            ("EXTENT (OFFGRID W 2)","extent.layer_kind","(OFFGRID W 2)"),("EXTENT -1","extent.layer_number","-1"),
            ("EXTENT DRAWN 1048576","extent_drawn.layer_number","1048576"),
            ("EXTENT DRAWN IGNORE 1.25","extent_drawn.layer_number","1.25"),
            ("EXTENT DRAWN EdgeA","extent_drawn.original_layer","EdgeA"),
            ("EXTENT DRAWN ORIGINAL IGNORE EdgeA","extent_drawn.original_layer","EdgeA"),
            ("EXTENT DRAWN (COPY W)","extent_drawn.original_layer","(COPY W)"),
            ("EXTENT DRAWN IGNORE (COPY W)","extent_drawn.original_layer","(COPY W)"),
            ("EXTENT DRAWN W IGNORE Missing","reference.undefined","Missing"),
            ("EXTENT CELL A OVER 0","extent_cell.distance","0"),("EXTENT CELL A UNDER (1-3)","extent_cell.distance","(1-3)"),
            ("EXTENT CELL A RING ABS(1,2)","numeric.arity","ABS(1,2)"),("EXTENT CELL A RING ZVal","reference.scalar_undefined","ZVal"),
            ('EXTENT CELL "/Chip" WITH MATCH GOLDEN',"extent_cell.match_pattern",'"/Chip"'),
            ('EXTENT CELL "!/Chip" WITH MATCH',"extent_cell.match_pattern",'"!/Chip"'),
            ('EXTENT CELL "/Chip/m"',"extent_cell.regex_flags",'"/Chip/m"'),
            ('EXTENT CELL "!/Chip/ei"',"extent_cell.regex_flags",'"!/Chip/ei"'),
            ('EXTENT CELL LIST ""',"extent_cell.list_name",'""'),("EXTENT CELL LIST Bad-Name","extent_cell.list_name","Bad-Name"),
            ("EXTENT CELL LIST 12","extent_cell.list_name","12"),
            ('EXTENT CELL ""',"extent_cell.name",'""'),("EXTENT CELL A RING .2 WITH MATCH","extent_cell.conflict","WITH MATCH"),
            ("EXTENT CELL A WITH MATCH OVER 1","extent_cell.conflict","OVER 1"),
            ("EXTENT CELL A ORIGINAL MAPPED OCCUPIED","extent_cell.conflict","MAPPED OCCUPIED"),
            ("EXTENT CELL A OVER 1 UNDER 2","extent_cell.conflict","UNDER 2"),
            ("EXTENT CELL LIST Missing","extent_cell.unknown_cell_list","Missing"),
        ):
            with self.subTest(body=body):
                src=BASE+"Box="+body
                self.trees(src)
                self.check(src,"semantic."+code,site)
        for use,pre,code,site in (
            ("EXTENT DRAWN IGNORE S","#IFDEF F\nS=COPY W\n#ELSE\nLAYER S 2\n#ENDIF\n","extent_drawn.original_layer","S"),
            ("EXTENT CELL LIST Names",'#IFDEF F\nLAYOUT CELL LIST Names "A*"\n#ENDIF\n',"extent_cell.conditional_cell_list","Names"),
        ):
            for strict in (False,True):
                self.check(BASE+pre+"Box="+use,"semantic."+code,site,strict,"error" if strict else "warning")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceLayoutExtents(CrossParserChecks):
    def test_examples(self):
        counts={}
        for topic,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if topic not in {"EXTENT","EXTENT DRAWN","EXTENT CELL"}:
                continue
            counts[topic]=len(blocks)
            for i,src in enumerate(blocks,1):
                with self.subTest(topic=topic,block=i):
                    clean=re.sub(r"//[^\n]*",lambda m:" "*len(m[0]),src)
                    lines=list(re.finditer(r"(?im)\bEXTENT\b[^\n)]*",clean))
                    self.assertTrue(lines)
                    _,roots=self.trees(src)
                    external=set()
                    for root in roots:
                        ops=[n for n in descendants(root) if n.get("op") in {"EXTENT","EXTENT DRAWN","EXTENT CELL"}]
                        for op,m in zip(ops,lines,strict=True):
                            words=list(re.finditer(r"[^ \t\r\n]+",m[0]))
                            head="EXTENT" if len(words)==1 else "EXTENT "+words[1][0].upper()
                            start,end=m.start(),m.start()+words[-1].end()
                            if start and clean[start-1]=="(":
                                start-=1
                                end=clean.index(")",end)+1
                            self.assertEqual((op["op"],offsets(op)),(head,(start,end)))
                            args,fs=[],[]
                            def leaf(word):
                                raw=word[0]
                                site=(m.start()+word.start(),m.start()+word.end())
                                if raw.isdigit():
                                    return "NumberLiteral",int(raw),site
                                if head=="EXTENT DRAWN":
                                    if not re.search(r"(?im)^\s*LAYER\s+"+re.escape(raw)+r"\b",clean):
                                        external.add(raw)
                                    raw=raw.upper()
                                return "LayerRef",raw,site
                            j=2
                            while j<len(words):
                                k=words[j][0].upper()
                                if k not in {"IGNORE","ORIGINAL","WITH"}:
                                    args.append(leaf(words[j])); j+=1; continue
                                a=m.start()+words[j].start(); vals=[]
                                if k=="IGNORE":
                                    vals=[leaf(w) for w in words[j+1:]];j=len(words)-1
                                elif k=="WITH":
                                    j+=1
                                    self.assertEqual(words[j][0].upper(),"MATCH")
                                    k="WITH MATCH"
                                fs.append((k,(a,m.start()+words[j].end()),vals));j+=1
                            def child(n):return n["type"],n.get("name",n.get("value")),offsets(n)
                            self.assertEqual([child(n) for n in op["operands"]],args)
                            self.assertEqual([(f["kind"],offsets(f),[child(n) for n in f["arguments"]]) for f in op["modifiers"]],fs)
                    if m:=re.search(r"(?im)=\s*(\w+)\s+AND\s+\(EXTENT\s+CELL",clean):
                        external.add(m[1])
                    self.check("".join(f"LAYER {name} {j}\n" for j,name in enumerate(sorted(external),1))+src)
        self.assertEqual(counts,{"EXTENT":2,"EXTENT CELL":2,"EXTENT DRAWN":6})
