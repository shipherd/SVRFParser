import copy
import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


def findings(source, strict=True):
    return [(d.code,d.severity,source[d.start_offset:d.end_offset]) for d in
            validate_svrf(source,strict=strict,follow_includes=False).diagnostics if d.code.startswith("semantic.group.")]


class RuleGroupTests(unittest.TestCase):
    def check_tree(self, source):
        tree = parse(source,strict=True)
        formatted = SvrfPrinter().emit(copy.deepcopy(tree))
        self.assertTrue(tree.structurally_equal(parse(formatted,strict=True)))
        return tree, formatted

    def test_source_fields_and_boundaries(self):
        source = ('GROUP "Mix Set" Ax??b ?.r.? 01.20:0.5v ? * word* pkg::"Leaf" "a b"\n'
                  '  Next?Layer // continuation\n GROUP T "GROUP" "LAYER" DRC SELECT CHECK T\n'
                  'GROUP g1 r\nG1:sub = COPY A\nGROUP g2 a\nA AND B\nGROUP g3 b\nMixedCheck { COPY A }')
        tree, formatted = self.check_tree(source)
        first, second, select, third, assignment, fourth, operation, fifth, rule = tree.statements
        self.assertEqual([first.name, second.name, third.name, fourth.name, fifth.name], ["Mix Set","T","G1","G2","G3"])
        self.assertEqual(first.members, ["AX??B","?.R.?","01.20:0.5V","?","*","WORD*","PKG::Leaf","a b","NEXT?LAYER"])
        self.assertEqual([first.member_site(i).source_text for i in range(len(first.members))],
                         ['Ax??b','?.r.?','01.20:0.5v','?','*','word*','pkg::"Leaf"','"a b"','Next?Layer'])
        self.assertEqual((first.name_site().source_text,first.member_site(-1).end_offset),
                         ('"Mix Set"',source.index(' //')))
        self.assertEqual((second.members, select.keywords[:2], assignment.name, operation.op,rule.name),
                         (["GROUP","LAYER"],["DRC","SELECT"],"G1:SUB","AND","MIXEDCHECK"))
        self.assertIn("MixedCheck {",formatted)
        self.assertIn('pkg::"Leaf" "a b" Next?Layer',formatted)
        first.members[0] = "Changed Case"
        self.assertIs(first.member_site(0), first)
        self.assertIn('"Changed Case"',SvrfPrinter().emit(first))

    def test_missing_name_does_not_consume_next_statement(self):
        source = 'GROUP\nGROUP Keep "good"\nNext { COPY W }'
        with self.assertRaises(ParseError):
            parse(source,strict=True)
        tree, ds = parse_with_diagnostics(source)
        error, keep, rule = tree.statements
        self.assertEqual((type(error),error.skipped_text,keep.members,rule.name,len(ds)),
                         (ast.ErrorNode,"GROUP",["good"],"NEXT",1))

    def test_reference_modes_and_literal_spelling(self):
        source = r'''GROUP "Rules" "/^mIx[0-9]\\.x$" "?B"'''+'\nmIx1.x { COPY W }\n#USING REGEXP GROUP'
        tree, formatted = self.check_tree(source)
        self.assertFalse(findings(source))
        self.assertIn(tree.statements[0].member_site(0).source_text, formatted)
        self.assertIn("mIx1.x {",formatted)
        output,_ = self.check_tree('DMACRO Build item {\nGROUP Local item?x\n}\nR { GROUP AND W }')
        self.assertEqual(output.statements[0].body[0].members,["ITEM?X"])
        self.assertEqual(output.statements[1].body[0].op,"AND")

    def test_field_errors_and_guarded_name_conflicts(self):
        for source, code, site in (('GROUP "" leaf',"name",'""'),('GROUP g ""',"member",'""'),
                                   ('GROUP g',"empty","GROUP g")):
            self.assertEqual(findings(source),[("semantic.group."+code,"error",site)])
        group,rule = 'GROUP "Mix" leaf','mIx { COPY W }'
        for source in (group+"\n"+rule,rule+"\n"+group):
            self.assertEqual(findings(source),[("semantic.group.rule_collision","error",'"Mix"')])
        conditional = group+'\n#IFDEF ENABLE\n'+rule+'\n#ENDIF'
        self.assertEqual(findings(conditional,False),[("semantic.group.rule_collision","warning",'"Mix"')])
        self.assertEqual(findings('#IFDEF A\n'+group+'\n#ELSE\n'+rule+'\n#ENDIF'),[])
        self.assertFalse(findings('GROUP Outer Inner\nGROUP Inner deep\nDeep { COPY W }'))

    def test_regex_enable_truth_table(self):
        directive = '#USING REGEXP GROUP'
        for field, issue in (('"/^MiX[0-9]"',None),('"/x/yLeaf"',None),(r'"/end\/"',None),
                             ('"/prefix/"',"regex_delimiter"),('"/prefix/im"',"regex_delimiter"),('"/prefix/gi"',"regex_delimiter"),
                             ('"!/name"',"regex_negation"),('/Name',"regex_quoted")):
            group = "GROUP G "+field
            arms = ("",directive)
            for left,right in product(arms,repeat=2):
                control=f"#IFDEF A\n{left}\n#ELSE\n{right}\n#ENDIF"
                for use, possible in ((group,(left,right)),('#IFDEF A\n'+group+'\n#ENDIF',(left,)),
                                      ('#IFNDEF A\n'+group+'\n#ENDIF',(right,))):
                    for src in (control+"\n"+use, use+"\n"+control):
                        want = [] if not issue or not any(possible) else [
                            ("semantic.group."+issue, "error" if all(possible) else "warning",field)]
                        self.assertEqual(findings(src,False),want)
                        self.assertEqual(findings(src),[(c,"error",s) for c,_,s in want])

    def test_compact_pattern_matrix(self):
        for left, right in product(("?", "Lo?", "N::", "Chk.0:", "a??"),("x", "?", "1.20v", ".Q?", "*")):
            for sep in (" ", "\t", "\n  ", " /* gap */ "):
                source = "GROUP Set "+left+right+sep+'"?Leaf"\nAnother { COPY W }'
                tree, formatted = self.check_tree(source)
                group, rule = tree.statements
                self.assertEqual(group.members,[(left+right).upper(),"?Leaf"])
                self.assertEqual(group.member_site(0).source_text,left+right)
                self.assertEqual(group.member_site(1).source_text,'"?Leaf"')
                self.assertIn(left+right+' "?Leaf"',formatted)

    def test_operator_words_inside_wrapped_patterns_are_members(self):
        for word in ("AND","OR","NOT","NET","INSIDE","INTERACT","XOR","OUTSIDE","TOUCH","CUT"):
            for pattern in ("m?"+word, "m?"+word+"::Branch", "?"+word+"?"):
                src = "GROUP Set base\n"+pattern+" Other\nW AND M\nTail { COPY W }"
                tree,fmt = self.check_tree(src)
                group, op, rule = tree.statements
                self.assertEqual((group.members,op.op,rule.name),(["BASE",pattern.upper(),"OTHER"],"AND","TAIL"))
                self.assertEqual(group.member_site(1).source_text,pattern)

    def test_keywords_in_claimed_names_are_not_statement_heads(self):
        for separator, suffix in product((":", "::"), ("gRoUp", "ATTACH", "CONNECT", "SCONNECT", "LAYOUT")):
            name = "Scope"+separator+suffix
            src = ("X = DFM\nREDUNDANT\nVIAS\nCOUNT\n"+name+"\n>=\n1\n<\n3\n"
                   "GROUP Actual Rule?\nTail { COPY W }")
            with self.subTest(name=name):
                tree, _ = self.check_tree(src)
                assignment, group, rule = tree.statements
                op = assignment.expression
                self.assertEqual((op.op, op.operands[0].value), ("DFM REDUNDANT VIAS COUNT", name))
                self.assertEqual([(c.op, c.value.value) for c in op.constraints], [(">=", 1), ("<", 3)])
                self.assertEqual((group.name, group.members, rule.name), ("ACTUAL", ["RULE?"], "TAIL"))


class GroupStringTests(CrossParserChecks):
    def test_group_only_pattern_requires_literal_name(self):
        enable = "#USING REGEXP GROUP\n"
        defs = "GROUP areaSet LeafQ\nGROUP OuterQ "
        pattern = '"/area.*"'
        self.check(enable + defs + pattern, "semantic.group.pattern_target", pattern)
        self.check(enable + defs + '"/^area.*$"', "semantic.group.pattern_target", '"/^area.*$"')
        self.check(enable + defs + "areaSet")
        self.check(enable + defs + pattern + "\nareaRule { COPY 1 }")
        self.check(enable + defs + '"/Area.*"')
        self.check(defs + pattern)
        self.check(enable + defs + pattern + "\n#IFDEF FlagQ\nareaRule { COPY 1 }\n#ENDIF")

    def test_line_terminated_fields_and_following_statement(self):
        for quote, nl in product(('"', "'"), ("\n", "\r\n", "\r")):
            with self.subTest(quote=quote, nl=nl):
                name = quote + "Mixed Set"
                member = quote + "One // literal"
                qualified = "pkg::" + quote + "Second Part"
                src = nl.join(("GROUP " + name, member, qualified, "Third", "LAYER NextQ 1"))
                tree, _ = self.trees(src)
                group, layer = tree.statements
                self.assertEqual((group.name, layer.name), ("Mixed Set", "NEXTQ"))
                self.assertEqual(group.members, ["One // literal", "PKG::Second Part", "THIRD"])
                self.assertEqual(group.name_site().source_text, name)
                self.assertEqual([group.member_site(i).source_text for i in range(3)],
                                 [member, qualified, "Third"])
                self.check(src)

    def test_eof_and_escaped_endings(self):
        for raw, value in (('"unfinished', "unfinished"), ('"escaped\\"', 'escaped"'),
                           ("'tail\\", "tail\\"), ("'tail\\\\", "tail\\"),
                           ('"Pkg"::"Leaf A', "Pkg::Leaf A")):
            with self.subTest(raw=raw):
                src = "GROUP SetQ " + raw
                tree, _ = self.trees(src)
                group, = tree.statements
                self.assertEqual(group.members, [value])
                self.assertEqual(group.member_site(0).source_text, raw)
                self.check(src)

    def test_implicit_end_does_not_hide_invalid_operands(self):
        self.check('GROUP "\nLeaf', "semantic.group.name", '"')
        self.check("GROUP SetQ '\nGROUP NextQ Leaf", "semantic.group.member", "'")
        self.check('GROUP SetQ "first\n42', "semantic.group.member", "42")

    def test_line_terminated_regex_uses_the_entire_spelling(self):
        for raw, issue in (('"/path/z', None), (r'"/end\/', None), ("'/node.*", None),
                           ('"/node/', "regex_delimiter"), ("'/node/gi", "regex_delimiter"),
                           ('"!/node', "regex_negation")):
            with self.subTest(raw=raw):
                src = "#USING REGEXP GROUP\nGROUP SetQ " + raw + "\nOtherQ\nGROUP NextQ Leaf"
                tree, _ = self.trees(src)
                _, group, following = tree.statements
                self.assertEqual((group.members[1], following.name), ("OTHERQ", "NEXTQ"))
                self.assertEqual(group.member_site(0).source_text, raw)
                code = "semantic.group." + issue if issue else None
                self.check(src, code, raw)
                self.assertEqual([d[:2] for d in findings(SvrfPrinter().emit(tree))],
                                 [(code, "error")] if issue else [])
