"""Literal cell patterns, guarded list dependencies, and whole manual examples."""
import json
import os
from pathlib import Path
from random import Random
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.exceptions import LexerError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import ExampleBlocks, reference_pages


class LayoutCellLists(CrossParserChecks):
    def test_selection_ownership(self):
        for sep in (" ", "\n", "\r\n"):
            body=sep.join(('LAYOUT','CELL','LIST','MixedNames','MiXeD-Leaf','"Leaf*"','"!&OtherNames"',
                           'TEXTED','LVS_BOX_BLACK'))
            src=('PEX PRESERVE CELL LIST mixednames\nLAYOUT CELL LIST OtherNames "/Cell.*/ei"\n'+body+
                 '\nLAYER M1 1\nLAYOUT CELL LIST Layers BY LAYER M1 LVS_BOX_REGULAR\n'
                 'LAYOUT PRESERVE CELL LIST Layers\nTail {COPY M1}')
            tree,_=self.trees(src)
            self.check(src)
            p,_,s,_,by,keep,tail=tree.statements
            self.assertEqual((p.keywords,p.arguments[0].name),(["PEX","PRESERVE","CELL","LIST"],"mixednames"))
            self.assertEqual((s.keywords,s.source_text),(["LAYOUT","CELL","LIST"],body))
            self.assertEqual([v.name for v in s.arguments[:2]],["MixedNames","MiXeD-Leaf"])
            self.assertEqual([v.value for v in s.arguments[2:4]],["Leaf*","!&OtherNames"])
            self.assertEqual([v.kind for v in s.arguments[4:]],["TEXTED","LVS_BOX_BLACK"])
            self.assertEqual((by.arguments[1].kind,by.arguments[1].arguments[0].source_text),("BY LAYER","M1"))
            self.assertEqual((keep.arguments[0].name,tail.name),("Layers","TAIL"))

    def test_lookup_and_case(self):
        self.check('LAYOUT CELL LIST Mix "Leaf*"\nLAYOUT CELL LIST Nest "&mIX"\nX=EXTENT CELL LIST Mix')
        self.check('X=EXTENT CELL LIST mix\nLAYOUT CELL LIST Mix Leaf',
                   "semantic.extent_cell.unknown_cell_list","mix")
        for head in ("LAYOUT PRESERVE CELL LIST","PEX PRESERVE CELL LIST"):
            for strict in (False,True):
                self.check(head+" Missing","semantic.cell_list.unknown_cell_list","Missing",strict,
                           "error" if strict else "warning")
            self.check(head+" mIX\nLAYOUT CELL LIST Mix Leaf")
        self.check('LAYOUT CELL LIST One Leaf "!&Missing"',
                   "semantic.cell_list.unknown_cell_list",'"!&Missing"')
        self.check('LAYOUT CELL LIST M1Set BY LAYER Undeclared',
                   "semantic.cell_list.unknown_layer","Undeclared")

    def test_explicit_layer_names(self):
        for name in ('Ns :: Missing', '"Ns::Missing"', '"A*"', '"$Metal"'):
            self.check("LAYOUT CELL LIST SetA BY LAYER "+name,"semantic.cell_list.unknown_layer",name)
        self.check('LAYOUT CELL LIST SetA BY LAYER ""',"semantic.cell_list.layer_name",'""')
        self.check('LAYOUT CELL LIST SetA BY LAYER $Metal')
        src='#IFDEF F\nLAYER Ns::Met 1\n#ENDIF\nLAYOUT CELL LIST SetA BY LAYER "Ns::Met"'
        self.check(src,"semantic.reference.conditional",'"Ns::Met"')
        self.check('LAYER W 1\nOut = DFM ANALYZE W BY CELL RESULT CELLS "" [PERIMETER(W)] > 0',
                   "semantic.analyze.unknown_cell_list",'""')

    def test_macro_local_declarations(self):
        name = '"LOCAL(Mixed)"'
        declaration = 'LAYOUT CELL LIST '+name+' Leaf\n'
        use = 'PEX PRESERVE CELL LIST '+name+'\n'
        def macro(m, body):
            return f'DMACRO {m} P {{\n{body}}}\n'
        self.check(declaration,"semantic.cell_list.name",name)
        self.check(macro("A",declaration)+macro("B",use),"semantic.cell_list.unknown_cell_list",name)
        self.check(macro("A",declaration*2),"semantic.cell_list.duplicate",name)
        self.check(macro("A",'#IFDEF F\n'+declaration+'#ENDIF\n'+use),
                   "semantic.cell_list.conditional_cell_list",name)
        self.check(macro("A",'LAYOUT CELL LIST SetA "&P"\n'))
        body = use + 'Out = EXTENT CELL LIST '+name+'\n'+declaration
        self.trees(macro("A",body)+macro("B",body))
        self.check(macro("A",body)+macro("B",body))
        self.check(macro("A",'LAYOUT CELL LIST "LOCAL()" Leaf\n'),"semantic.cell_list.name",'"LOCAL()"')

    def test_pattern_validation(self):
        for suffix,code,site in (
            ('A "!Leaf*"','first_exclusive','"!Leaf*"'),('A "!/Leaf"','first_exclusive','"!/Leaf"'),
            ('A Leaf "!&A"','cycle','"!&A"'),('7Bad Leaf','name','7Bad'),
            ('"A-B" Leaf','name','"A-B"'),('A Leaf "&7Bad"','list_reference','"&7Bad"'),
            ('A ""','pattern','""'),('A Leaf "!"','pattern','"!"'),
            ('A Leaf TEXTED TEXTED','filter','TEXTED'),
            ('A Leaf LVS_BOX_BLACK LVS_BOX_REGULAR','filter','LVS_BOX_REGULAR'),
        ):
            src="LAYOUT CELL LIST "+suffix
            with self.subTest(suffix=suffix):
                self.trees(src)
                self.check(src,"semantic.cell_list."+code,site)
        for flags in ("e","b","m","i","ei","bm","im","be","ee","q","e i"):
            literal='"/[a/b].*/'+flags+'"'
            src="LAYOUT CELL LIST C "+literal
            if flags in {"im","be","ee","q","e i"}:
                self.check(src,"semantic.cell_list.regex_flags",literal)
            else:
                self.trees(src); self.check(src)
        self.check('LAYOUT CELL LIST A "/[a/b]" "!Other" !BareName')
        for pattern in ('"/[[:alpha:]/]"','"/[]/a]"','"/[^]/a]/ei"'):
            self.check("LAYOUT CELL LIST Texted "+pattern+"\nPEX PRESERVE CELL LIST texted")
        src="LAYER Ns::Metal 7\nLAYOUT CELL LIST X BY LAYER Ns :: Metal"
        self.assertEqual(self.trees(src)[0].statements[-1].arguments[1].arguments[0].source_text,"Ns :: Metal")
        self.check(src)

    def test_branch_compatible_dependencies(self):
        self.check('#IFDEF F\nLAYOUT CELL LIST A "&B"\nLAYOUT CELL LIST B Leaf\n'
                   '#ELSE\nLAYOUT CELL LIST A Leaf\nLAYOUT CELL LIST B "&A"\n#ENDIF')
        self.check('#IFDEF F\nLAYOUT CELL LIST Bag Leaf\nLAYOUT PRESERVE CELL LIST Bag\n'
                   '#ELSE\nLAYOUT CELL LIST bAg Other\nLAYOUT PRESERVE CELL LIST BAG\n#ENDIF')
        self.check('LAYOUT CELL LIST Bag Leaf\nLAYOUT CELL LIST bAg Other',
                   'semantic.cell_list.duplicate','bAg')
        self.check('LAYOUT CELL LIST Bag Leaf\nLAYOUT PRESERVE CELL LIST Bag\nLAYOUT PRESERVE CELL LIST BAG',
                   'semantic.cell_list.duplicate_preserve','BAG')
        for strict in (False,True):
            self.check('#IFDEF F\nLAYOUT CELL LIST Bag Leaf\n#ENDIF\nPEX PRESERVE CELL LIST BAG',
                       'semantic.cell_list.conditional_cell_list','BAG',strict,'error' if strict else 'warning')
        src=('LAYOUT CELL LIST One "&Two"\n#IFDEF F\nLAYOUT CELL LIST Two Leaf "!&Three"\n'
             'LAYOUT CELL LIST Three "&one"\n#ELSE\nLAYOUT CELL LIST Two Leaf\n#ENDIF')
        self.check_diagnostics(src,[("semantic.cell_list.cycle","error",src.index(s),src.index(s)+len(s))
                                    for s in ('"&Two"','"!&Three"','"&one"')])

        # The two graphs share spellings, not vertices.
        for macros in (False, True):
            for lists in (False, True):
                src = ('DMACRO First P {\nCMACRO Second P\n}\nDMACRO Second P {\n'
                       + ('CMACRO First P' if macros else 'Unit = COPY P') + '\n}\nLAYOUT CELL LIST First '
                       + ('"&Second"' if lists else 'Leaf') + '\nLAYOUT CELL LIST Second "&First"')
                sites = [("semantic.macro.recursive",s) for s in ("CMACRO First P","CMACRO Second P") if macros]
                sites.extend(("semantic.cell_list.cycle",s) for s in ('"&Second"','"&First"') if lists)
                expected = [(code,"error",src.index(s),src.index(s)+len(s)) for code,s in sites]
                for strict in (False,True):
                    self.check_diagnostics(src,expected,strict)

    def test_preprocessor_configurations(self):
        rng = Random(39)
        chunks, edges, expected = [], [], set()
        offset = 0

        def emit(text):
            nonlocal offset
            start = offset
            chunks.append(text)
            offset += len(text)
            return start, offset

        for family in range(24):
            names = [f"Pack{family}_{j}" for j in range(4)]
            emit(f"PEX PRESERVE CELL LIST {names[0]}\n")
            group = []
            for owner, name in enumerate(names):
                flag = rng.randrange(3)
                inverted = bool(rng.getrandbits(1))
                emit(f"#{'IFNDEF' if inverted else 'IFDEF'} {'FGH'[flag]}\n")
                for first in (True, False):
                    if not first:
                        emit("#ELSE\n")
                    emit(f"LAYOUT CELL LIST {name if first else name.lower()} Base")
                    for _ in range(rng.randrange(4)):
                        target = rng.randrange(4)
                        emit(" ")
                        literal = ('"!&' if rng.getrandbits(1) else '"&') + names[target].swapcase() + '"'
                        group.append((owner, target, flag, first != inverted, emit(literal)))
                    emit("\n")
                emit("#ENDIF\n")
            edges.extend(group)
            # Materialize each concrete graph; no symbolic branch or SCC code is shared with the parsers.
            for config in range(8):
                active = [(a,b,site) for a,b,f,on,site in group if bool(config & (1 << f)) == on]
                reachable = {(a,b) for a,b,_ in active}
                for via in range(4):
                    reachable.update({(a,b) for a in range(4) for b in range(4)
                                      if (a,via) in reachable and (via,b) in reachable})
                expected.update(site for a,b,site in active if (b,a) in reachable)

        self.assertGreater(len(expected), 100)
        self.assertGreater(len(edges) - len(expected), 20)
        src = "".join(chunks)
        want = [("semantic.cell_list.cycle", "error", *site) for site in expected]
        for strict in (False, True):
            self.check_diagnostics(src,want,strict)

    def test_error_recovery(self):
        for body in ("LAYOUT CELL LIST","LAYOUT CELL LIST A","LAYOUT CELL LIST A BY",
                     "LAYOUT CELL LIST A BY LAYER","LAYOUT CELL LIST A Leaf BY LAYER W",
                     "LAYOUT CELL LIST A Leaf*","LAYOUT CELL LIST A /Leaf",
                     "LAYOUT CELL LIST A TEXTED","LAYOUT CELL LIST A Leaf TEXTED After",
                     "LAYOUT PRESERVE CELL LIST","PEX PRESERVE CELL LIST A B"):
            with self.subTest(body=body):
                src=body+"\nKeep {COPY M}"
                tree,ds=parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertIsInstance(tree.statements[0],ast.ErrorNode)
                self.assertEqual((tree.statements[-1].name,tree.statements[-1].start_offset),("KEEP",src.index("Keep")))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src,"--ast")),json.loads(json.dumps(tree.to_dict(False))))
        raw="LAYOUT CELL LIST A &Other"
        with self.assertRaises(LexerError) as caught:
            parse_with_diagnostics(raw)
        self.assertEqual(caught.exception.col,raw.index("&")+1)
        if os.getenv("SVRF_NATIVE_EXE"):
            ds=json.loads(self.native(raw,"--diagnostics",rc=1))
            self.assertEqual([(d["code"],d["start_offset"]) for d in ds],[("lexer.unexpected_character",raw.index("&"))])


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceCellLists(CrossParserChecks):
    def test_macro_chapter(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pending = list(json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))["topics"])
        blocks = []
        while pending:
            page = pending.pop()
            pending.extend(page.get("children", ()))
            if page["title"].upper() != "MACROS":
                continue
            examples = ExampleBlocks(all_pre=True)
            examples.feed((root/page["href"].replace("\\","/")).read_text(encoding="utf-8"))
            examples.close()
            blocks.extend(s for b in examples.blocks if "LOCAL(" in (s := "".join(b).replace("\xa0"," ")).upper()
                          and "LAYOUT CELL LIST" in s.upper())
        self.assertEqual(len(blocks),1)
        src, = blocks
        tree, _ = self.trees(src)
        macro, first, second = tree.statements
        declaration, assignment = macro.body
        target = assignment.expression.modifiers[0].arguments[0]
        self.assertEqual((first.name,second.name),(macro.name,macro.name))
        self.assertIsInstance(declaration.arguments[0],ast.StringLiteral)
        self.assertEqual((target.value,target.source_text),
                         (declaration.arguments[0].value,declaration.arguments[0].source_text))
        self.check(src)

    def test_worked_blocks(self):
        counts={}
        for topic,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if topic not in {"LAYOUT CELL LIST","LAYOUT PRESERVE CELL LIST","PEX PRESERVE CELL LIST"}:
                continue
            counts[topic]=len(blocks)
            for i,src in enumerate(blocks,1):
                with self.subTest(topic=topic,block=i):
                    _,trees=self.trees(src)
                    rows=list(re.finditer(r"(?im)^[ \t]*(?:LAYOUT|PEX)\b[^\r\n]*",src))
                    deps=set(); layers=set(); defined=set()
                    for tree in trees:
                        for node,row in zip(tree["statements"],rows,strict=True):
                            words=list(re.finditer(r'"[^"]*"|[^\s]+',row[0]))
                            key=3 if words[1][0].upper()=="CELL" else 4
                            self.assertEqual(node["keywords"],[w[0].upper() for w in words[:key]])
                            self.assertEqual(offsets(node),(row.start()+words[0].start(),row.start()+words[-1].end()))
                            raw=words[key:]; args=node["arguments"]; j=0
                            def compare(n,w,kind,value):
                                self.assertEqual((n["type"],n.get("name",n.get("value",n.get("kind"))),offsets(n)),
                                                 (kind,value,(row.start()+w.start(),row.start()+w.end())))
                            if key==3: defined.add(raw[0][0].upper())
                            for arg in args:
                                w=raw[j];j+=1
                                if w[0].upper()=="BY":
                                    self.assertEqual(raw[j][0].upper(),"LAYER");j+=1
                                    self.assertEqual((arg["type"],arg["kind"],offsets(arg)),("GeometryOption","BY LAYER",
                                                     (row.start()+w.start(),row.start()+raw[-1].end())))
                                    for layer in arg["arguments"]:
                                        w=raw[j];j+=1;layers.add(w[0]);compare(layer,w,"LayerRef",w[0].upper())
                                elif w[0].upper() in {"TEXTED","LVS_BOX_BLACK","LVS_BOX_REGULAR"}:
                                    compare(arg,w,"GeometryOption",w[0].upper());self.assertEqual(arg["arguments"],[])
                                elif w[0].startswith('"'):
                                    value=w[0][1:-1];compare(arg,w,"StringLiteral",value)
                                    if value.lstrip("!").startswith("&"):deps.add(value.lstrip("!")[1:].upper())
                                else:
                                    compare(arg,w,"LayerRef",w[0])
                            self.assertEqual(j,len(raw))
                    pre="".join("LAYOUT CELL LIST "+v+" ExternalCell\n" for v in sorted(deps-defined))
                    pre+="".join(f"LAYER {v} {j}\n" for j,v in enumerate(sorted(layers),1))
                    self.check(pre+src)
        self.assertEqual(counts,{"LAYOUT CELL LIST":6,"LAYOUT PRESERVE CELL LIST":1,"PEX PRESERVE CELL LIST":1})
