import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.command_dictionary import FILENAME_DIRECTIVES
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter


class FilenameDirectives(unittest.TestCase):
    def check_tree(self,src):
        t=parse(src,strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t),strict=True)))
        return t

    def test_literal_filenames_and_sites(self):
        heads=sorted(FILENAME_DIRECTIVES)
        self.assertEqual(len(heads),11)
        for value,expected in (
                ('MixedFile','MixedFile'),('Folder/Part-2.Name','Folder/Part-2.Name'),
                ('$ReportRoot/MiX.rpt','$ReportRoot/MiX.rpt'),('${DataRoot}/3.Log','${DataRoot}/3.Log'),
                ('../12.Log','../12.Log'),('007','007'),('2e-2','2e-2'),
                ('"LAYER"','LAYER'),("'Case Name'","Case Name"),('"a(2)@b"','a(2)@b')):
            for sep in (' ','\r\n'):
                src='\n'.join(sep.join((*h.lower().split(),value)) for h in heads)
                nodes=self.check_tree(src).statements
                self.assertEqual(len(nodes),len(heads))
                for h,n in zip(heads,nodes):
                    self.assertEqual((n.keywords,n.arguments),(h.split(),[expected]))
                    a=n.argument_site(0)
                    self.assertEqual((a.source_text,src[a.start_offset:a.end_offset]),(value,value))
                self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)

    def test_missing_extra_and_empty_filenames(self):
        for head in sorted(FILENAME_DIRECTIVES):
            for suffix,code in (('','missing_argument'),(' ""','invalid_value'),
                                (' NameOne NameTwo','argument_shape')):
                s=head+suffix+'\nKeep=7\nNext { COPY Keep }'
                n,a,b=self.check_tree(s).statements
                self.assertEqual((a.name,b.name),('KEEP','NEXT'))
                self.assertEqual(n.source_text,head+suffix)
                for strict in (False,True):
                    ds=validate_svrf(s,strict=strict,follow_includes=False).diagnostics
                    expected_site='""' if suffix==' ""' else head+suffix
                    self.assertEqual([(d.code,d.severity,s[d.start_offset:d.end_offset]) for d in ds],
                                     [('semantic.directive.'+code,'error',expected_site)])

    def test_directive_and_infix_boundaries(self):
        for head in ('PERC SUMMARY REPORT','LVS REPORT','LAYOUT TEXT FILE'):
            for gap in (' ','\n','\r\n'):
                for next_stmt in ('LAYER M 7','UNITS = 2','UNITS::Check { COPY 7 }','NS::Report { COPY 7 }','LVS REPORT UNITS YES'):
                    for filename in ('',' Out/Mixed.Rpt'):
                        s=head+filename+gap+next_stmt
                        n,m=self.check_tree(s).statements
                        self.assertEqual((n.source_text,n.arguments,m.source_text),
                                         (head+filename,[filename.strip()] if filename else [],next_stmt))
            for filename in ('',' "Out"'):
                n,b=self.check_tree(head+filename+'\nW AND Z').statements
                self.assertEqual((n.source_text,b.op),(head+filename,'AND'))
        self.assertEqual(self.check_tree('LVS REPORT UNITS::Case.rpt').statements[0].arguments,['UNITS::Case.rpt'])
        for wrapper in ('ENCRYPT','DECRYPT'):
            n=self.check_tree('#'+wrapper+'\nPERC REPORT Named.Rpt\n#ENDCRYPT').statements[0].body[0]
            self.assertEqual(n.argument_site(0).source_text,'Named.Rpt')
        s='#!tvf\ntvf::VERBATIM {PERC SUMMARY REPORT}\ntvf::VERBATIM { "$OutputRoot/One.Rpt" }'
        n=self.check_tree(s).statements[0].body[0]
        self.assertEqual((n.arguments,n.argument_site(0).source_text),(['$OutputRoot/One.Rpt'],'"$OutputRoot/One.Rpt"'))

    def test_filename_is_not_a_numeric_expression(self):
        for s in ('1e3','1.e3','.125','12.','7.25E-2'):
            n,=self.check_tree('Q='+s).statements
            self.assertIsInstance(n.expression,ast.NumberLiteral)
        for s in ('3.Log','12.Log','x/5.Data','4.Variant'):
            tokens=Lexer(s).tokens()
            self.assertEqual(''.join(t.raw for t in tokens),s)
            self.assertEqual(self.check_tree('PERC REPORT '+s).statements[0].arguments,[s])
