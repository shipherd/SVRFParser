"""Array output contracts: cell identity, shape, and the automatic naming policy."""
from fractions import Fraction
from itertools import combinations, permutations, product
import json
import os
from pathlib import Path
import unittest

from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import ExampleBlocks
from tests.test_result_routing import DB, MAP, choice

BASE = "semantic.check_map."
DEF = BASE + "aref_definition"
AUTO = BASE + "autoref_prefix"


class MapArrays(CrossParserChecks):
    def test_same_map_cell_names_and_unordered_sizes(self):
        row = MAP + "R GDS Out AREF MiX 2 4 AREF "
        self.check(row + "MiX 3 4", BASE+"aref_name_duplicate","MiX")
        for width,length in ((2,4),(4,2)):
            field = f"AREF Other {width} {length}"
            self.check(row + field.removeprefix("AREF "), BASE+"aref_dimensions",field)
        self.check(row + "mix 3 4")
        self.check('VARIABLE CellName "MiX"\n' + row + "CellName 3 4",BASE+"aref_name_duplicate","CellName")
        self.check('VARIABLE CellName ENVIRONMENT\n' + row + "CellName 3 4")
        self.check('VARIABLE Bad 8\n' + MAP + 'R "$ROOT/f" AREF Bad 2 3',BASE+"array_name","Bad")
        self.check(MAP+'R GDS Out AREF "" 2 3',BASE+"array_name",'""')

    def test_shared_cell_definition_exact_fields_not_pitch_or_count(self):
        first = MAP + "A GDS 1 2 Left AREF Tile 2 4 3 MAXIMUM PITCH 20 SUBSTITUTE 0 0 2 4"
        second = MAP + 'B GDS 1 2 Right AREF "Tile" (1 + 1) 4 8 MAXIMUM PITCH 16 SUBSTITUTE 0 0 2 4'
        self.trees(first+'\n'+second)
        self.check(first+'\n'+second)
        for bad in (second.replace('GDS 1 2','GDS 1 3'),second.replace('GDS 1 2','GDS 0 2'),
                    second.replace('(1 + 1) 4','4 2'),second.partition(' SUBSTITUTE')[0],
                    second.replace('0 0 2 4','1 0 2 4'),second+' SUBSTITUTE 0 0 1 2'):
            self.check(first+'\n'+bad,DEF,'"Tile"')
        self.check(first+'\n'+second.replace('"Tile"','"tile"').replace('GDS 1 2','GDS 9 9'))
        self.check(MAP+'A GDS Left AREF Q 2 3\n'+MAP+'B GDS 0 0 Right AREF Q 2 3')
        self.check('VARIABLE W ENVIRONMENT\n'+first+'\n'+second.replace('(1 + 1)','W'))
        self.check('VARIABLE W ENVIRONMENT\n'+first+'\n'+second.replace('(1 + 1)','W').replace('GDS 1 2','GDS 1 3'),DEF,'"Tile"')

    def test_autoref_explicitness_strings_and_aliases(self):
        a, b = MAP+'First GDS Sink AUTOREF',MAP+'Next GDS Sink AUTOREF'
        self.check(a+'\n'+b)
        self.check(a+' A\n'+b,AUTO,'AUTOREF')
        self.check(a+'\n'+b+' A',AUTO,'A')
        self.check(a+' Alpha\n'+b+' alpha',AUTO,'alpha')
        self.check(a+' Alpha\n'+b.replace('Sink','sink')+' Beta')
        self.check(a+' Alpha\n'+b.replace(' AUTOREF',''))
        self.check('VARIABLE P "Tag"\n'+a+' P\n'+b+' Tag')
        self.check('VARIABLE P ENVIRONMENT\n'+a+' P\n'+b+' Tag')
        self.check('VARIABLE P ENVIRONMENT\n'+a+' P\n'+b,AUTO,'AUTOREF')
        db=choice(DB+'Sink GDS',DB+'Else GDS')
        self.check(db+'\n'+a+' Low\n'+b.replace(' Sink','')+' High',AUTO,'High',False,'warning')
        self.check(a.replace('Sink','"$ROOT/x"')+' Q\n'+b.replace('Sink','"$ALIAS/y"')+' P')
        self.check('DMACRO unused {\n'+a+' Lo\n}\n'+b+' Hi')
        self.check('#DECRYPT\n'+a+' Lo\n#ENDCRYPT\n'+b+' Hi',AUTO,'Hi')

    def test_conditional_cell_binding_and_duplicate_coverage(self):
        decl=choice('VARIABLE X "Alpha"','VARIABLE X "Beta"')
        a=MAP+'P Out1 AREF X 2 3'
        b=MAP+'R Out2 AREF Alpha 2 4'
        self.check(decl+'\n'+a+'\n'+b,DEF,'Alpha',False,'warning')
        self.check(decl+'\n'+choice(a)+'\n'+choice(b),DEF,'Alpha')
        self.check(decl+'\n'+choice(a,b))
        self.check(decl+'\n'+a+'\n'+a.replace('P Out1','Q Out2').replace('2 3','2 4'),DEF,'X')
        self.check(decl+'\n'+a+' AREF Alpha 3 4',BASE+'aref_name_duplicate','Alpha',False,'warning')

    def test_pitch_position_and_two_corner_substitutes(self):
        start=MAP+'R Out AREF Cell 2 4 '
        for p in ('SUBSTITUTE 4 1 1 3','SUBSTITUTE 0 1 2 1'):
            self.check(start+p,BASE+'substitute_rectangle',p)
        for tail in ('MAXIMUM PITCH 7','SUBSTITUTE 0 0 2 4'):
            self.check(start+tail+' MAXIMUM PITCH 8',BASE+'pitch_order','MAXIMUM PITCH 8')
        self.check(start+'MAXIMUM PITCH 7 SUBSTITUTE 0 0 2 4 SUBSTITUTE 0 0 2 0 1 3')
        self.check(start+'MAXIMUM PITCH 7 AREF Other 3 4 MAXIMUM PITCH 9')

    def test_ring_topology_and_unknown_coordinates(self):
        start=MAP+'R Out AREF Cell 2 3 '
        for coords in ('0 0 2 2 0 2 2 0','0 0 .25 .25 .5 .5','0 0 4 0 2 0 2 3',
                       '0 0 4 0 4 4 2 0 0 4','0 0 2 0 0 2 2 0 3 3'):
            field='SUBSTITUTE '+coords
            self.check(start+field,BASE+'substitute_polygon',field)
        for coords in ('0 0 4 0 4 4 1 1 0 4','0 0 1 0 2 0 2 1 0 1 0 0',
                       '1e-200 0 2e-200 0 1e-200 1e-200','0 0 0 1 1 0'):
            self.check(start+'SUBSTITUTE '+coords)
        self.check('VARIABLE X ENVIRONMENT\n'+start+'SUBSTITUTE 0 0 X 2 0 2 2 0')


def array_cases():
    worlds=tuple(product((False,True),repeat=2))
    guards=(('',lambda a,b:True),('#IFDEF A',lambda a,b:a),('#IFNDEF A',lambda a,b:not a),('#IFDEF B',lambda a,b:b))
    def wrap(g,src):
        return guards[g][0]+'\n'+src+'\n#ENDIF' if g else src
    def case(src,later,start,token,code,bad):
        pos=src.index(later)+start
        return src,[(code,'error' if all(bad) else 'warning',pos,pos+len(token))] if any(bad) else []
    def val(name,a):
        return ('Lo' if a else 'Hi') if name=='Var' else name
    decl=choice('VARIABLE Var "Lo"','VARIABLE Var "Hi"','A')
    first_shape='2 4 SUBSTITUTE 0 0 2 4'
    variants=((1,2,first_shape,False),(1,2,'2 4 3 MAXIMUM PITCH 7 SUBSTITUTE 0 0 2 4',False),
              (0,2,first_shape,True),(1,0,first_shape,True),(1,2,'4 2 SUBSTITUTE 0 0 2 4',True),
              (1,2,'2 4',True),(1,2,'2 4 SUBSTITUTE 0 0 4 2',True))
    for g,h,x,y,(layer,datatype,shape,changed) in product(range(4),range(4),('Var','Lo','Hi'),('Var','Lo','Hi'),variants):
        first=MAP+f'First GDS 1 2 One AREF {x} '+first_shape
        later=MAP+f'Second GDS {layer} {datatype} Two AREF {y} '+shape
        src='\n'.join((decl,wrap(g,first),wrap(h,later)))
        bad=[guards[g][1](a,b) and changed and val(x,a)==val(y,a) for a,b in worlds if guards[h][1](a,b)]
        yield case(src,later,later.index('AREF ')+5,y,DEF,bad)
    glob=choice(DB+'Sink GDS',DB+'Other GDS','A')
    for g,h,x,y,dest in product(range(4),range(4),(None,'Var','Lo'),(None,'Var','Hi'),('Sink','Other',None)):
        first=MAP+'First GDS Sink AUTOREF'+(' '+x if x else '')
        later=MAP+'Second GDS'+(' '+dest if dest else '')+' AUTOREF'+(' '+y if y else '')
        src='\n'.join((glob,decl,wrap(g,first),wrap(h,later)))
        bad=[guards[g][1](a,b) and (dest or ('Sink' if a else 'Other'))=='Sink' and val(x,a)!=val(y,a)
             for a,b in worlds if guards[h][1](a,b)]
        yield case(src,later,later.rindex(y or 'AUTOREF'),y or 'AUTOREF',AUTO,bad)


class ArrayMatrix(unittest.TestCase):
    def test_concrete_settings(self):
        cases=list(array_cases())
        self.assertEqual(len(cases),1440)
        check_matrix(self,cases)

    def test_simple_rings_against_exact_segment_parameters(self):
        grid=((0,0),(2,0),(0,2),(2,2),(1,1),(3,1))
        def cross(a,b):
            return a[0]*b[1]-a[1]*b[0]
        def sub(a,b):
            return a[0]-b[0],a[1]-b[1]
        def invalid(ring):
            edges=tuple(zip(ring,ring[1:]+ring[:1]))
            if not sum(cross(a,b) for a,b in edges):
                return True
            for (a,b),(c,d) in combinations(edges,2):
                u,v,offset=sub(b,a),sub(d,c),sub(c,a)
                den=cross(u,v)
                neighbor=b==c or a==d
                if den:
                    t,s=Fraction(cross(offset,v),den),Fraction(cross(offset,u),den)
                    if not neighbor and 0<=t<=1 and 0<=s<=1:
                        return True
                elif not cross(offset,u):
                    k=int(u[0]==0)
                    left=max(min(a[k],b[k]),min(c[k],d[k])); right=min(max(a[k],b[k]),max(c[k],d[k]))
                    if left<right or left==right and not neighbor:
                        return True
            return False
        start=MAP+'A Out AREF Tile 2 4 '
        cases=[]
        for n in (3,4,5):
            for ring in permutations(grid,n):
                field='SUBSTITUTE '+' '.join(str(x) for p in ring for x in p)
                want=[(BASE+'substitute_polygon','error',len(start),len(start+field))] if invalid(ring) else []
                cases.append((start+field,want))
        self.assertEqual(len(cases),1200)
        check_matrix(self,cases)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
class ReferenceArrays(CrossParserChecks):
    def test_array_directives_in_usage_fragments(self):
        root=Path(os.environ['SVRF_MANUAL_ROOT'])
        toc=json.loads((root/'toc.json').read_text(encoding='utf-8-sig'))
        page=next(p for p in dictionary_leaves(toc) if p['title'].upper()==MAP.strip())
        parser=ExampleBlocks(all_pre=True)
        parser.feed((root/page['href'].replace(chr(92),'/')).read_text(encoding='utf8'))
        found=0
        for block in parser.blocks:
            raw=''.join(block).replace('\xa0',' ')
            for line in raw.splitlines():
                words=line.split()
                if words[:3]!=MAP.split() or 'AREF' not in words:
                    continue
                self.assertIn('...',raw)
                tree,_=self.trees(line)
                opts=tree.statements[0].arguments
                array,=(a for a in opts if getattr(a,'kind',None)=='AREF')
                fields=words[words.index('AREF')+1:]
                self.assertEqual([a.value for a in array.arguments],[fields[0],*map(int,fields[1:])])
                self.assertEqual([line[a.start_offset:a.end_offset] for a in array.arguments],fields)
                self.check(line)
                found+=1
        self.assertEqual(found,2)
