"""Named check selections and original-layer qualifiers, not execution of checks."""
from itertools import permutations, product
import os
from pathlib import Path
import re
import unittest

from svrf_parser.command_dictionary import CHECK_SELECTIONS
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import CHECK_EXAMPLES, reference_pages


class RuleSelections(CrossParserChecks):
    def test_names_are_whole_fields_in_every_family(self):
        for family in ("DRC","DFM","ERC"):
            for action in ("SELECT","UNSELECT"):
                head = family + " " + action + " CHECK"
                fields = ['Port.3:0.75V__1.2V', '01.20:0.5v', 'Match?AND', '"Mixed Case"', '"LAYER"']
                src = head + ' ' + fields[0] + '\n  ' + ' '.join(fields[1:]) + '\nLAYER Wire 1'
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), 2)
                node = tree.statements[0]
                self.assertEqual(node.keywords, head.split())
                self.assertEqual([x.value for x in node.arguments], [f.strip('"') for f in fields])
                self.assertEqual([src[x.start_offset:x.end_offset] for x in node.arguments], fields)
                self.check(src)

    def test_quoted_reserved_names_and_physical_option_line(self):
        s = 'ERC SELECT CHECK ABORT LVS SVDB ONLY "SVDB" Mixed.Name'
        t,_ = self.trees(s)
        self.assertEqual([f.kind for f in t.statements[0].arguments[:2]], ["ABORT LVS","SVDB ONLY"])
        self.check(s)
        self.check('DFM SELECT CHECK NODAL "NODAL" Rule')
        self.check('ERC SELECT CHECK\nSVDB ONLY Rule', 'semantic.rule_selection.option_line','SVDB ONLY')
        self.check('ERC SELECT CHECK ABORT\nLVS Rule', 'semantic.rule_selection.option_line','ABORT\nLVS')
        source = 'ERC SELECT CHECK\nABORT LVS Rule'
        tree,_ = self.trees(source)
        self.check(SvrfPrinter().emit(tree),'semantic.rule_selection.option_line','ABORT LVS')
        if os.getenv('SVRF_NATIVE_EXE'):
            self.check(self.native(source,'--strict','--format').decode(),'semantic.rule_selection.option_line','ABORT LVS')
        self.check('ERC SELECT CHECK SVDB ONLY ABORT LVS Rule','semantic.rule_selection.option_order','ABORT LVS')
        self.check('DFM SELECT CHECK Rule NODAL','semantic.rule_selection.option_order','NODAL')
        for src in ('ERC SELECT CHECK ABORT LVS SVDB ONLY','DFM SELECT CHECK NODAL','DRC SELECT CHECK'):
            self.check(src,'semantic.directive.missing_argument',src)
        self.check('ERC UNSELECT CHECK ""','semantic.rule_selection.empty_name','""')
        self.check('ERC SELECT CHECK ABORT\nLVS EXECUTE ERC YES')

    def test_layer_positions_and_statement_boundaries(self):
        base = 'LAYER Wire 1\nAlias = COPY Wire\n'
        for action in ('SELECT','UNSELECT'):
            head = f'DRC {action} CHECK BY LAYER '
            self.check(base + head + 'Wire "W*"')
            self.check(base + head + 'W*', 'semantic.rule_selection.layer_name', 'W*')
            self.check(base + head + '12', 'semantic.rule_selection.layer_name', '12')
            self.check(base + head + '-1', 'semantic.rule_selection.layer_name', '-1')
            self.check(base + head + 'Alias','semantic.rule_selection.original_layer','Alias')
        empty = 'DRC UNSELECT CHECK IF EMPTY '
        self.check(base + empty + 'Wire Sig.4:0.85V__2V')
        self.check(base + empty + '"W*" Name','semantic.rule_selection.layer_name','"W*"')
        self.check(base + empty + 'Wire','semantic.directive.missing_argument',empty+'Wire')
        s = 'DRC SELECT CHECK One\nA AND B\nDRC SELECT CHECK Two\nNext.1:0.1V { COPY Wire }'
        tree,_ = self.trees(s)
        self.assertEqual(len(tree.statements),4)
        self.assertEqual([tree.statements[i].arguments[0].value for i in (0,2)],['One','Two'])

    def test_protected_plaintext_and_conditionals(self):
        s = '#ENCRYPT\n#IFDEF Pick\nDRC SELECT CHECK My.4:0.8V__1.0V\n#ELSE\nDRC UNSELECT CHECK "Off"\n#ENDIF\n#ENDCRYPT'
        t,_ = self.trees(s)
        self.assertEqual(t.statements[0].parse_status,'plaintext')
        self.check(s)

    def test_selection_map_and_measurement_in_one_deck(self):
        name = 'Mix.9:0.8V__1.2V'
        output = f'DRC CHECK MAP {name} Out AREF Tile 2 4 SUBSTITUTE '
        crossed = '0 0 3 3 0 3 3 0'
        fixtures = (
            (f'ERC SELECT CHECK ABORT LVS {name}', f'ERC SELECT CHECK\nABORT LVS {name}',
             'semantic.rule_selection.option_line', 'ABORT LVS'),
            (output + '0 0 3 0 3 3 0 3', output + crossed,
             'semantic.check_map.substitute_polygon', 'SUBSTITUTE ' + crossed),
            ('Snapped = SNAP Raw 1', 'Snapped = SNAP Raw (-1)', 'semantic.drc.geometry_value', '(-1)'),
        )
        for order, bad, protected in product(permutations(range(3)), product((0, 1), repeat=3), (False, True)):
            with self.subTest(order=order, bad=bad, protected=protected):
                rows = [fixtures[i][bad[i]] for i in order]
                body = '\n'.join(rows)
                src = 'LAYER Raw 1\n' + ('#DECRYPT\n' + body + '\n#ENDCRYPT' if protected else body)
                want = []
                for i, (_, _, code, site) in enumerate(fixtures):
                    if bad[i]:
                        start = src.index(site)
                        want.append((code, 'error', start, start + len(site)))
                self.check_diagnostics(src, want)
                if not want:
                    _, roots = self.trees(src)
                    for root in roots:
                        stmts = root['statements'][1:]
                        if protected:
                            self.assertEqual(len(stmts), 1)
                            self.assertEqual(stmts[0]['parse_status'], 'plaintext')
                            stmts = stmts[0]['body']
                        self.assertEqual([src[slice(*offsets(n))] for n in stmts], rows)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"external reference not configured")
class ReferenceSelections(CrossParserChecks):
    def test_complete_examples_against_printed_heads_fields_and_ranges(self):
        counts = dict.fromkeys(CHECK_EXAMPLES,0)
        pattern = '|'.join(re.escape(s) for s in sorted(CHECK_SELECTIONS,key=len,reverse=True))
        for title, blocks in reference_pages(Path(os.environ['SVRF_MANUAL_ROOT'])):
            for i,src in enumerate(blocks,1):
                if i not in CHECK_EXAMPLES.get(title,()):
                    continue
                counts[title] += 1
                with self.subTest(topic=title,example=i):
                    _,roots = self.trees(src)
                    expected = []
                    for row in re.finditer(r'(?im)^[ \t]*(' + pattern + r')\b([^\r\n]*)',src):
                        head = row[1].upper()
                        tokens = list(re.finditer(r'\S+',row[2].partition('//')[0]))
                        args = []
                        while tokens:
                            t = tokens.pop(0); a = row.start(2)+t.start(); b = row.start(2)+t.end()
                            kind = 'StringLiteral'; value = t[0]
                            if head == 'ERC SELECT CHECK' and value.upper() == 'ABORT':
                                u = tokens.pop(0); self.assertEqual(u[0].upper(),'LVS')
                                b = row.start(2)+u.end(); kind,value = 'GeometryOption','ABORT LVS'
                            elif head.endswith('BY LAYER') or head.endswith('IF EMPTY') and not args:
                                kind,value = 'LayerRef',value.upper()
                            args.append((kind,value,a,b))
                        expected.append((head,args))
                    self.assertTrue(expected)
                    for root in roots:
                        actual = [(' '.join(n['keywords']),[(f['type'],f.get('value',f.get('name',f.get('kind'))),*offsets(f))
                                   for f in n['arguments']]) for n in root['statements']
                                  if n['type']=='Directive' and ' '.join(n['keywords']) in CHECK_SELECTIONS]
                        self.assertEqual(actual,expected)
                    if title.endswith('IF EMPTY'):
                        self.check('LAYER '+expected[0][1][0][1]+' 1\n'+src)
                    else:
                        self.check(src)
        self.assertEqual(counts,{k:len(v) for k,v in CHECK_EXAMPLES.items()})
