"""Layer stamping and direction selection: source-owned fields and known input types."""
import json
import os
from itertools import product
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import ExampleBlocks, reference_pages


BASE = 'LAYER Wire 1\nLAYER Ns::Mask 2\nVARIABLE Gap -1\n'
MANHATTAN = ('LEFT','RIGHT','UP','DOWN','VERTICAL','HORIZONTAL','ORTHOGONAL')
ANGLED = ('A45','A135','A225','A315','POS45','NEG45')


class StampDirection(CrossParserChecks):
    def test_stamp_form_and_placement(self):
        for nl in (' ','\n','\r\n'):
            plain = nl.join(('STAMP','(Wire OR Ns::Mask)','BY','Ns::Mask'))
            with_abut = plain+nl+'ABUT'+nl+'ALSO'
            for body, wrapped in ((plain,False),(with_abut,True)):
                for prefix,suffix in (('',''),('Out=',''),('R {\n','\n}'),('DMACRO M {\n','\n}')):
                    src=BASE+prefix+body+suffix+'\nTail { COPY Wire }'
                    tree,_=self.trees(src)
                    stmt,tail=tree.statements[-2:]
                    n=stmt.expression if prefix=='Out=' else stmt.body[0] if prefix else stmt
                    self.assertEqual((tail.name,n.source_text),('TAIL',body))
                    op=n.expr if wrapped else n
                    self.assertIsInstance(op,ast.BinaryOp)
                    self.assertEqual((op.op,op.left.op,op.right.name,op.source_text),('STAMP','OR','NS::MASK',plain))
                    if wrapped:
                        field,=n.modifiers
                        self.assertEqual((field.kind,field.arguments,field.source_text),('ABUT ALSO',[],'ABUT'+nl+'ALSO'))
                    self.check(src)
        src=BASE+'Out = STAMP Wire BY Ns::Mask ABUT ALSO OR Wire'
        outer=self.trees(src)[0].statements[-1].expression
        self.assertEqual((outer.op,outer.left.expr.op,outer.right.name),('OR','STAMP','WIRE'))

    def test_direction_matrix(self):
        for sep in (' ','\r\n'):
            lines=[];expected=[]
            for mode in MANHATTAN+ANGLED:
                for inplace in (False,True):
                    for val in (None,'-1','0','(2*Gap)','"PrOp"') if mode in MANHATTAN else (None,):
                        parts=['DFM','DIRECTION','Wire',mode]
                        if val:parts.extend(('EXTEND','BY',val))
                        if inplace:parts.append('INPLACE')
                        rhs=sep.join(parts)
                        lines.append(f'Out{len(lines)} = '+rhs);expected.append((rhs,mode,val,inplace))
            src=BASE+'\n'.join(lines)+'\nLast {COPY Wire}'
            tree,_=self.trees(src);self.check(src)
            tags=annotate_expression_contexts(tree)
            for stmt,(rhs,mode,val,inplace) in zip(tree.statements[3:-1],expected,strict=True):
                n=stmt.expression;layer,=n.operands;flag,*rest=n.modifiers
                self.assertEqual((n.op,n.source_text,layer.name,flag.kind,flag.source_text),('DFM DIRECTION',rhs,'WIRE',mode,mode))
                self.assertEqual(tags.semantic_context_for(layer),'layer')
                if val:
                    ext=rest.pop(0);x,=ext.arguments
                    self.assertEqual((ext.kind,ext.source_text,x.source_text),('EXTEND BY',sep.join(('EXTEND','BY',val)),val))
                    if val=='"PrOp"':
                        self.assertIsInstance(x,ast.DfmPropertyLabel)
                        self.assertEqual(x.name,'PrOp')
                    self.assertEqual(tags.semantic_context_for(x),'literal' if val=='"PrOp"' else 'scalar')
                self.assertEqual([x.kind for x in rest],['INPLACE'] if inplace else [])

    def test_semantics_and_references(self):
        pre=BASE+'Edge=DFM DIRECTION Wire RIGHT\nE= COPY Edge\nBad=OFFGRID Wire 1\n'
        for s,site in (('O=STAMP E BY Wire','E'),('R { STAMP Wire BY E }','E'),
                       ('O=STAMP Bad BY Wire ABUT ALSO','Bad'),('O=STAMP 1.5 BY Wire','1.5')):
            self.check(pre+s,'semantic.stamp.layer_kind',site)
        self.check(pre+'O=DFM DIRECTION Bad RIGHT','semantic.dfm_direction.layer_kind','Bad')
        self.check(pre+'P=STAMP Wire BY Ns::Mask ABUT ALSO\nO=DFM DIRECTION P RIGHT\nQ=O PATH LENGTH < 3')
        self.check(pre+'O=DFM DIRECTION "NoLayer" LEFT','semantic.reference.undefined','"NoLayer"')
        self.check(pre+'O=DFM DIRECTION E UP EXTEND BY Missing','semantic.reference.scalar_undefined','Missing')
        self.check(pre+'O=DFM DIRECTION E DOWN EXTEND BY MAX(1)','semantic.numeric.arity','MAX(1)')
        self.check(pre+'O=DFM DIRECTION E LEFT EXTEND BY ""','semantic.dfm_direction.property','""')
        for mode in ANGLED:
            self.check(pre+f'O=DFM DIRECTION E {mode} EXTEND BY "MiX"','semantic.dfm_direction.extend','EXTEND BY "MiX"')
        self.check(pre+'S=STAMP Wire BY Ns::Mask ABUT ALSO\nCONNECT S Wire','semantic.connect.dependent_layer','S')

    def test_boundaries_and_errors(self):
        for rhs in ('STAMP','STAMP Wire','STAMP Wire BY','STAMP Wire BY Ns::Mask ABUT','STAMP Wire BY Ns::Mask ALSO',
                    'STAMP BY Wire','STAMP Wire BY Ns::Mask ABUT ALSO ABUT ALSO','DFM DIRECTION','DFM DIRECTION Wire',
                    'DFM DIRECTION Wire unknown','DFM DIRECTION Wire LEFT UP','DFM DIRECTION Wire UP EXTEND',
                    'DFM DIRECTION Wire UP EXTEND BY','DFM DIRECTION Wire UP INPLACE INPLACE'):
            src='Out='+rhs+'\nKeep {COPY Wire}'
            tree,ds=parse_with_diagnostics(src)
            with self.subTest(rhs=rhs):
                self.assertTrue(ds)
                err,keep=tree.statements
                self.assertIsInstance(err,ast.ErrorNode)
                self.assertEqual((keep.name,keep.start_offset),('KEEP',src.index('Keep')))
                if os.getenv('SVRF_NATIVE_EXE'):
                    self.assertEqual(json.loads(self.native(src,'--ast')),json.loads(json.dumps(tree.to_dict(False))))
        for tail in ('ABUT = COPY Wire','ALSO {COPY Wire}','EXTEND = COPY Wire','INPLACE {COPY Wire}',
                     'DFM DIRECTION Wire POS45','STAMP Wire BY Wire','Wire AND Mask'):
            for rhs in ('STAMP Wire BY Wire','STAMP Wire BY Wire ABUT ALSO','DFM DIRECTION Wire VERTICAL INPLACE'):
                for sep in (' ','\r\n'):
                    tree,_=self.trees('X='+rhs+sep+tail)
                    if sep==' ' and tail=='Wire AND Mask':
                        # The complete expression is itself a legal first input to a reordered AND.
                        stmt,=tree.statements
                        outer=stmt.expression
                        self.assertEqual((outer.op,outer.left.op,outer.left.left.source_text,
                                          outer.left.right.name,outer.right.name),('AND','AND',rhs,'WIRE','MASK'))
                        self.assertEqual(outer.left.source_text,rhs+' Wire AND')
                    else:
                        self.assertEqual([n.source_text for n in tree.statements],['X='+rhs,tail])
        for text,part in (('AND A B C','AND A B'),('A AND B C','A AND B'),('A B C AND','A B C AND')):
            self.assertEqual(self.trees('X='+text)[0].statements[0].expression.left.source_text,part)

    def test_guarded_input_kinds(self):
        declarations={'original':'LAYER {a} 3','edge':'{a}=DFM DIRECTION Wire UP',
                      'error':'{a}=OFFGRID Wire 1','polygon':'{a}=STAMP Wire BY Ns::Mask'}
        chunks=[BASE];findings=[];pos=len(BASE)
        for i,(yes,no) in enumerate(product(declarations,repeat=2)):
            alias=f'Alias{i}'
            block=('#IFDEF F\n'+declarations[yes]+'\n#ELSE\n'+declarations[no]+'\n#ENDIF\n').format(a=alias)
            chunks.append(block);pos+=len(block)
            for j,(guard,kind) in enumerate((('#IFDEF F\n',yes),('#IFNDEF F\n',no),('',yes if yes==no else None))):
                for k,rhs in enumerate((f'STAMP {alias} BY Wire',f'STAMP Wire BY {alias} ABUT ALSO',
                                        f'DFM DIRECTION {alias} LEFT')):
                    row=guard+f'Out{i}_{j}_{k}='+rhs+'\n'+('#ENDIF\n' if guard else '')
                    if kind=='error' or kind=='edge' and k!=2:
                        at=pos+row.index(alias);op='dfm_direction' if k==2 else 'stamp'
                        findings.append(('semantic.'+op+'.layer_kind','error',at,at+len(alias)))
                    chunks.append(row);pos+=len(row)
        src=''.join(chunks)
        for strict in (False,True):self.check_diagnostics(src,findings,strict)


@unittest.skipUnless(os.getenv('SVRF_MANUAL_ROOT'),'local reference not configured')
class ReferenceStampDirection(CrossParserChecks):
    def check_fields(self,src,op):
        if op=='STAMP':
            m=re.search(r'(?im)\b(STAMP\s+(\w+)\s+BY\s+(\w+))\b',src)
        else:
            m=re.search(r'(?im)\b(DFM\s+DIRECTION\s+(\w+)\s+(\w+)(?:\s+(EXTEND\s+BY\s+("[^"]+"|[\d.]+)))?)',src)
        self.assertIsNotNone(m)
        declarations=[m[2],m[3]] if op=='STAMP' else [m[2]]
        pre=''.join(f'LAYER {name} {i}\n' for i,name in enumerate(declarations,1))
        if op=='STAMP' and not re.search(r'(?im)^\s*CONNECT\b',src):
            pre+='CONNECT '+m[3]+'\n'
        deps=re.search(r'(?im)^\s*CONNECT\s+(\w+)\s+(\w+)',src)
        if deps:
            pre+=''.join(f'LAYER {name} {i}\n' for i,name in enumerate(deps.groups(),3) if name not in declarations)
        self.check(pre+src)
        for tree in self.trees(src)[1]:
            n,=(v for v in descendants(tree) if v.get('op')==op)
            self.assertEqual(offsets(n),m.span(1))
            if op=='STAMP':
                for value,i in ((n['left'],2),(n['right'],3)):
                    self.assertEqual((value['type'],value['name'],offsets(value)),('LayerRef',m[i].upper(),m.span(i)))
            else:
                layer,=n['operands'];f,*extra=n['modifiers']
                self.assertEqual((layer['name'],offsets(layer),f['kind'],offsets(f)),(m[2].upper(),m.span(2),m[3].upper(),m.span(3)))
                self.assertEqual(len(extra),int(bool(m[4])))
                if extra:
                    ext,=extra;val,=ext['arguments']
                    wanted=('DfmPropertyLabel',m[5][1:-1]) if m[5][0]=='"' else ('NumberLiteral',float(m[5]))
                    self.assertEqual((ext['kind'],offsets(ext),offsets(val)),('EXTEND BY',m.span(4),m.span(5)))
                    self.assertEqual((val['type'],val.get('name',val.get('value'))),wanted)

    def test_whole_examples_and_description(self):
        p=Path(os.environ['SVRF_MANUAL_ROOT']);counts={}
        for topic,blocks in reference_pages(p):
            if topic in {'STAMP','DFM DIRECTION'}:
                source=[s for s in blocks if re.search(r'(?i)\b'+topic+r'\b',s)]
                counts[topic]=len(source)
                for src in source:self.check_fields(src,topic)
        self.assertEqual(counts,{'STAMP':1,'DFM DIRECTION':5})
        # Two executable blocks precede the marked Examples section on the STAMP page.
        toc=json.loads((p/'toc.json').read_text(encoding='utf-8-sig'))
        page=next(x for x in dictionary_leaves(toc) if x['title'].upper()=='STAMP')
        blocks=ExampleBlocks(all_pre=True)
        blocks.feed((p/page['href'].replace('\\','/')).read_text(encoding='utf-8'))
        uses=[''.join(b) for b in blocks.blocks if re.search(r'(?i)\bSTAMP\s+\w+\s+BY\b',''.join(b))]
        self.assertEqual(len(uses),3)
        for src in uses[:2]:self.check_fields(src,'STAMP')
