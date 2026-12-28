"""Cell-window grammar, guarded lookup and source-based field expectations."""
from itertools import product
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


BASE = 'LAYER Wire 1\nLAYER Ns::Mask 2\nVARIABLE Gap .5\nLAYOUT CELL LIST Bank Leaf\n'
HEADS = ('LAYOUT WINDOW CELL', 'LAYOUT WINDEL CELL')


class LayoutWindows(CrossParserChecks):
    def test_ownership_and_roles(self):
        for sep in (' ', '\n', '\r\n'):
            body = sep.join(('layout','windel','cell','MiX-Leaf','"Pin*"','$CellVar','HIER','PRESERVE',
                             '"Met*"','Ns :: Mask','BY','LAYER','Wire','PRIMARY','HALO','(2*Gap)'))
            src = BASE+body+'\nTail {COPY Wire}'
            tree, _ = self.trees(src)
            window, tail = tree.statements[-2:]
            self.assertEqual((window.keywords,window.source_text,tail.name),(HEADS[1].split(),body,'TAIL'))
            cell, pattern, var, hier, by, halo = window.arguments
            self.assertEqual((cell.name,pattern.value,var.name),('MiX-Leaf','Pin*','$CellVar'))
            preserve, = hier.arguments
            mask_pattern, mask = preserve.arguments
            self.assertEqual((hier.kind,preserve.kind,mask_pattern.value,mask.name),('HIER','PRESERVE','Met*','NS::MASK'))
            self.assertEqual((by.kind,by.arguments[0].name,by.arguments[1].kind),('BY LAYER','WIRE','PRIMARY'))
            self.assertEqual((halo.kind,halo.arguments[0].source_text),('HALO','(2*Gap)'))
            tags = annotate_expression_contexts(tree)
            for value, role in ((cell,'literal'),(pattern,'literal'),(var,'literal'),(mask_pattern,'literal'),
                                (mask,'layer'),(by.arguments[0],'layer'),(halo.arguments[0].right,'scalar')):
                self.assertEqual(tags.semantic_context_for(value),role)
            self.check(src)

    def test_mode_matrix(self):
        modes = ('','ORIGINAL','ORIGINAL OCCUPIED','BY LAYER Wire','BY LAYER Wire PRIMARY')
        for sep in (' ','\r\n'):
            rows, expected = [], []
            for command, selector, mode in product(HEADS, ('MiXeD','"Pin*" Top','LIST Bank'), modes):
                exclude = command == HEADS[1]
                for hier, halo in product(('','HIER','HIER PRESERVE Wire "Q*"') if exclude else ('',),
                                          ('','HALO Gap') if exclude else ('','HALO Gap','HALO OVER (2*Gap)')):
                    if exclude and mode.startswith('BY') and not hier:
                        continue
                    clauses = (hier,mode,halo) if exclude else (halo,mode)
                    body = sep.join(' '.join((command,selector,*clauses)).split())
                    rows.append(body)
                    expected.append((command,selector,mode,hier,halo,body))
            src = BASE+'\n'.join(rows)+'\nLast { COPY Wire }'
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual(tree.statements[-1].name,'LAST')
            self.assertEqual(len(expected),123)
            for node, (cmd,sel,mode,hier,halo,body) in zip(tree.statements[4:-1],expected,strict=True):
                self.assertEqual((node.keywords,node.source_text),(cmd.split(),body))
                if sel.startswith('LIST'):
                    first = node.arguments[0]
                    self.assertEqual((first.kind,first.arguments[0].name),('LIST','Bank'))
                    fields = node.arguments[1:]
                else:
                    names = sel.split()
                    self.assertEqual([x.source_text for x in node.arguments[:len(names)]],names)
                    fields = node.arguments[len(names):]
                parts = (hier,mode,halo) if cmd==HEADS[1] else (halo,mode)
                self.assertEqual([f.source_text for f in fields],[sep.join(p.split()) for p in parts if p])

    def test_wrapped_fields_before_by_layer(self):
        for sep in ('\n','\r\n'):
            for cmd, left, right in (
                (HEADS[0], '', 'Leaf'),
                (HEADS[0], ' Leaf', 'Other'),
                (HEADS[0], ' LIST', 'Bank'),
                (HEADS[0], ' Leaf HALO', '2'),
                (HEADS[0], ' Leaf HALO OVER', '(2*Gap)'),
                (HEADS[1], ' Leaf HIER PRESERVE', 'Wire'),
                (HEADS[1], ' Leaf HIER PRESERVE Wire', 'Ns::Mask'),
            ):
                body = cmd+left+sep+right+' BY LAYER Wire PRIMARY'
                with self.subTest(body=body):
                    tree, _ = self.trees(BASE+body)
                    node, = tree.statements[4:]
                    self.assertEqual(node.source_text,body)
                    self.assertEqual(node.arguments[-1].kind,'BY LAYER')
                    self.check(BASE+body)
        self.check(BASE+HEADS[0]+' Leaf HALO\n0 BY LAYER Wire','semantic.window_cell.distance','0')

    def test_required_field_preserves_infix_line(self):
        prefixes = (HEADS[0], HEADS[1]+' LIST', HEADS[0]+' Leaf BY LAYER',
                    HEADS[1]+' Leaf HIER PRESERVE', HEADS[0]+' Leaf HALO OVER')
        for prefix, row in product(prefixes, ('"Wire" AND Via','Ns::Mask OR Wire','1 XOR Wire')):
            src = prefix+'\r\n'+row+'\r\nKeep {COPY Wire}'
            with self.subTest(prefix=prefix,row=row):
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual(len(ds),1)
                bad, operation, keep = tree.statements
                self.assertIsInstance(bad,ast.ErrorNode)
                self.assertIsInstance(operation,ast.BinaryOp)
                self.assertEqual((bad.source_text,operation.source_text,keep.name),(prefix,row,'KEEP'))
                if os.getenv('SVRF_NATIVE_EXE'):
                    self.assertEqual(json.loads(self.native(src,'--ast')),json.loads(json.dumps(tree.to_dict(False))))

    def test_window_keywords_as_next_infix_input(self):
        for prefix, row in ((HEADS[0]+' Leaf','HALO AND Wire'),
                            (HEADS[0]+' Leaf BY LAYER Wire','PRIMARY OR Wire'),
                            (HEADS[1]+' Leaf HIER','PRESERVE XOR Wire'),
                            (HEADS[1]+' Leaf ORIGINAL','OCCUPIED AND Wire')):
            with self.subTest(row=row):
                tree, _ = self.trees(prefix+'\n'+row)
                a,b = tree.statements
                self.assertEqual((a.source_text,b.source_text),(prefix,row))

    def test_exact_forward_and_conditional_lists(self):
        for command in HEADS:
            self.check(command+' LIST Bank\nLAYOUT CELL LIST Bank "M*"')
            self.check(command+' LIST bank\nLAYOUT CELL LIST Bank Leaf','semantic.window_cell.unknown_cell_list','bank')
            self.check(command+' LIST "Bad-Name"','semantic.window_cell.list_name','"Bad-Name"')
            self.check('DMACRO Maker P {\n'+command+' LIST "LOCAL(Win)"\nLAYOUT CELL LIST "LOCAL(Win)" P\n}')
            self.check('LAYOUT CELL LIST Halo Leaf\n'+command+' LIST Halo')
            src = '#IFDEF F\nLAYOUT CELL LIST Bank Leaf\n#ELSE\nLAYOUT CELL LIST BANK Other\n#ENDIF\n'+command+' LIST Bank'
            for strict in (False,True):
                self.check(src,'semantic.window_cell.conditional_cell_list','Bank',strict,'error' if strict else 'warning')

    def test_domain_restrictions(self):
        self.check('LAYER "$" 1\n'+HEADS[0]+' Leaf BY LAYER "$"')
        self.check(HEADS[1]+' Leaf HIER PRESERVE $Dynamic')
        for cmd in HEADS:
            self.check(BASE+cmd+' Wire HALO (Gap-.5)','semantic.window_cell.distance','(Gap-.5)')
            self.check(BASE+cmd+' Wire HALO Missing','semantic.reference.scalar_undefined','Missing')
            self.check(BASE+cmd+' ""','semantic.window_cell.cell_name','""')
            self.check(BASE+cmd+' Leaf ORIGINAL ORIGINAL OCCUPIED','semantic.window_cell.conflict','ORIGINAL OCCUPIED')
            self.check(BASE+cmd+' Leaf HALO 1 HALO 2','semantic.window_cell.conflict','HALO 2')
        self.check(BASE+HEADS[0]+' Top ORIGINAL BY LAYER Wire','semantic.window_cell.conflict','BY LAYER Wire')
        self.check(BASE+HEADS[1]+' Top BY LAYER Wire PRIMARY','semantic.window_cell.hier','BY LAYER Wire PRIMARY')
        self.check(BASE+'Alias=COPY Wire\n'+HEADS[1]+' Top HIER PRESERVE Alias','semantic.window_cell.original_layer','Alias')
        self.check(BASE+HEADS[1]+' Top HIER PRESERVE Wire "Other*"')
        self.check(BASE+HEADS[0]+' Top BY LAYER Ns :: Missing','semantic.window_cell.unknown_layer','Ns :: Missing')
        self.check(BASE+'VARIABLE Over::Width 1\n'+HEADS[0]+' Top HALO Over::Width')
        self.check(BASE+HEADS[0]+' Core HALO MAX(2)','semantic.numeric.arity','MAX(2)')

    def test_guarded_halo_and_original_layer(self):
        prefix = ('LAYER Wire 1\n#IFDEF F\nVARIABLE Gap 0\nNs::Mask = COPY Wire\n'
                  '#ELSE\nVARIABLE Gap 3\nLAYER Ns::Mask 2\n#ENDIF\n')
        include = HEADS[0]+' Leaf HALO Gap BY LAYER Ns :: Mask\n'
        exclude = HEADS[1]+' Leaf HIER PRESERVE "Ns::Mask" HALO Gap\n'
        src = prefix+include+exclude+'#IFDEF F\n'+exclude+'#ELSE\n'+include+'#ENDIF'
        self.trees(src)
        name = '"Ns::Mask"'
        first = src.index(name)
        second = src.index(name,first+1)
        value = src.index('Gap',second)
        for strict in (False,True):
            self.check_diagnostics(src,[
                ('semantic.window_cell.original_layer','error' if strict else 'warning',first,first+len(name)),
                ('semantic.window_cell.original_layer','error',second,second+len(name)),
                ('semantic.window_cell.distance','error',value,value+len('Gap')),
            ],strict)

    def test_boundaries_and_recovery(self):
        for cmd,tail in ((HEADS[0],''),(HEADS[1],'LIST'),(HEADS[0],'LIST $Var'),(HEADS[1],'A LIST Names'),
                         (HEADS[0],'MiX*'),(HEADS[0],'A HALO OVER'),(HEADS[1],'A HALO OVER 2'),
                         (HEADS[0],'A HIER'),(HEADS[1],'A PRESERVE Wire'),(HEADS[1],'A HIER PRESERVE'),
                         (HEADS[0],'A BY LAYER $'),(HEADS[1],'A HIER PRESERVE Wire $'),
                         ('LAYOUT WINDOW LAYER','""'),('LAYOUT WINDEL LAYER','Wire\n("")'),
                         (HEADS[0],'A BY LAYER 2'),(HEADS[1],'A PRIMARY'),(HEADS[1],'A OCCUPIED'),
                         (HEADS[0],'A BY LAYER'),(HEADS[1],'A ORIGINAL Extra')):
            src = cmd+' '+tail+'\nKeep {COPY Wire}'
            with self.subTest(tail=tail):
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                bad, keep = tree.statements
                self.assertIsInstance(bad,ast.ErrorNode)
                self.assertEqual((keep.name,keep.start_offset),('KEEP',src.index('Keep')))
                if os.getenv('SVRF_NATIVE_EXE'):
                    self.assertEqual(json.loads(self.native(src,'--ast')),json.loads(json.dumps(tree.to_dict(False))))
        for row in ('HALO = COPY Wire','PRIMARY {COPY Wire}','LAYOUT WINDOW CLIP YES','LAYOUT WINDOW LAYER Wire'):
            for cmd in HEADS:
                src = cmd+' MiX\n'+row
                a,b = self.trees(src)[0].statements
                self.assertEqual((a.source_text,b.source_text),(cmd+' MiX',row))
        for sep in (' ','\n','\r\n'):
            windows = (HEADS[0]+' Leaf',HEADS[0]+' LIST Bank',HEADS[1]+' Leaf HIER PRESERVE Wire')
            pairs = list(product(windows,('Wire AND Mask','Ns::Wire XOR Mask','Wire OR Ns::Mask')))
            src = '\n'.join(a+sep+b for a,b in pairs)
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements],[s for pair in pairs for s in pair])


@unittest.skipUnless(os.getenv('SVRF_MANUAL_ROOT'),'local reference not configured')
class ReferenceWindows(CrossParserChecks):
    def test_whole_examples(self):
        counts = {}
        for topic, blocks in reference_pages(Path(os.environ['SVRF_MANUAL_ROOT'])):
            if topic not in HEADS:
                continue
            counts[topic] = len(blocks)
            for src in blocks:
                row = re.search(r'(?im)^\s*(layout\s+win(?:dow|del)\s+cell)\s+("[^"]+")\s+(\w+)\s+(original)\b',src)
                self.assertIsNotNone(row)
                _, trees = self.trees(src)
                self.check(src)
                for root in trees:
                    node, = root['statements']
                    self.assertEqual((node['keywords'],offsets(node)),(topic.split(),(row.start(1),row.end(4))))
                    a,b,c = node['arguments']
                    self.assertEqual((a['type'],a['value'],offsets(a)),('StringLiteral',row[2][1:-1],row.span(2)))
                    self.assertEqual((b['type'],b['name'],offsets(b)),('LayerRef',row[3],row.span(3)))
                    self.assertEqual((c['type'],c['kind'],c['arguments'],offsets(c)),('GeometryOption','ORIGINAL',[],row.span(4)))
        self.assertEqual(counts,dict.fromkeys(HEADS,1))
