import json
import os
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from svrf_parser import ast, parse_with_diagnostics, validate_svrf_file
from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "TRACE PROPERTY "
CODE = "semantic.trace_property."
LISTS = "LVS CELL LIST A First\nLVS CELL LIST B Second\n"
INPUTS = "LAYOUT CASE YES\nSOURCE CASE YES\n"
WORLDS = frozenset(range(4))
GUARDS = (("", WORLDS), ("#IFDEF A", {1, 3}), ("#IFNDEF A", {0, 2}),
          ("#IFDEF B", {2, 3}), ("#IFNDEF B", {0, 1}))


def guarded(g, text):
    return g+"\n"+text+"\n#ENDIF\n" if g else text+"\n"


class TraceConfigurationTests(CrossParserChecks):
    def test_selector_is_located_without_splitting_quoted_parentheses(self):
        src = 'TRACE PROPERTY "Dev(a)" ( "m(x)" ) val other\nTRACE PROPERTY NO\nTRACE PROPERTY "NO" prop result'
        tree, _ = self.trees(src)
        node, off, named = tree.statements
        sel = node.selector
        self.assertEqual(node.device, '"Dev(a)"("m(x)")')
        self.assertEqual(sel.source_text, '"Dev(a)" ( "m(x)" )')
        self.assertEqual((sel.component_type.value, sel.component_subtype.value), ("Dev(a)", "m(x)"))
        self.assertEqual((sel.component_type.source_text, sel.component_subtype.source_text), ('"Dev(a)"', '"m(x)"'))
        self.assertIsNone(off.selector)
        self.assertEqual(named.selector.component_type.value, "NO")
        self.check(src)

    def test_builtin_identity(self):
        base = LISTS + HEAD + 'Chip(Sub) p(w) q 1 CELL LIST A\n'
        for different in ('Chip(Sub) p(l) q CELL LIST A', 'Chip p(w) q CELL LIST A',
                          'Chip(Sub) other(w) q CELL LIST A', 'Chip(Sub) p(w) q CELL LIST B',
                          'Chip(Sub) p(w) q', 'Other(Sub) p(w) q CELL LIST A'):
            self.check(base+HEAD+different)
        self.check(base+HEAD+'chip(sub) "P"(W) another(l) 7 CELL LIST a', CODE+"duplicate_rule", '"P"(W)')
        self.check(base+HEAD+"Chip(Sub) P(W) other NO CELL LIST A", CODE+"duplicate_rule", "P(W)")
        self.check(HEAD+"Chip p q STRING\n"+HEAD+"Chip p q")
        self.check(HEAD+'Chip p q STRING\n'+HEAD+'Chip "P" changed STRING', CODE+"duplicate_rule", '"P"')
        self.check(HEAD+'"X(Y)" p q\n'+HEAD+'X(Y) p q')

    def test_program_and_builtin_scope(self):
        for first, second in (
            ("Part(One) [ compare ]", "Part(Two) v q"),
            ("Part v q CELL LIST A", "Part(Two) [ compare ]"),
            ("Part v q NO CELL LIST A", "Part(Two) [ compare ] CELL LIST A"),
            ("Part [ compare ] CELL LIST A", "Part(Two) v q CELL LIST A"),
        ):
            src = LISTS+HEAD+first+"\n"+HEAD+second
            self.check(src, CODE+"mixed_program", second.split()[0])
        for suffix in ("", " CELL LIST A"):
            self.check(LISTS+HEAD+"Part(s) [ first ]"+suffix+"\n"+HEAD+"Part(s) [ next ]"+suffix,
                       CODE+"duplicate_rule", "Part(s)")
        for first, second in (("Part(s) [ one ]", "Part(other) [ two ]"),
                              ("Part(s) [ one ]", "Part(s) [ two ] CELL LIST A"),
                              ("Part(s) [ one ] CELL LIST A", "Part(s) [ two ] CELL LIST B"),
                              ("Part [ one ] CELL LIST A", "Part(s) src dst CELL LIST B")):
            self.check(LISTS+HEAD+first+"\n"+HEAD+second)

    def test_case_categories_and_primitive_names(self):
        for flag, type_sensitive, subtype_sensitive in (("YES",True,True), ("TYPES",True,False),
                ("SUBTYPES",False,True), ("NAMES VALUES",False,False), ("NO",False,False)):
            policy = "\n"+INPUTS+"LVS COMPARE CASE "+flag
            for device, sensitive in (("chip(Core)",type_sensitive), ("Chip(core)",subtype_sensitive)):
                src = HEAD+"Chip(Core) p(w) q\n"+HEAD+device+" P(W) other"+policy
                self.check(src, None if sensitive else CODE+"duplicate_rule", "P(W)")
            self.check(HEAD+'mp(Core) p q\n'+HEAD+'MP(Core) "P" other'+policy, CODE+"duplicate_rule", '"P"')
        for partial in ("", "SOURCE CASE YES\n", "LAYOUT CASE YES\n"):
            self.check(HEAD+'PART a b\n'+partial+'LVS COMPARE CASE TYPES\n'+HEAD+'part A c', CODE+"duplicate_rule", "A")

    def test_cancelled_and_missing_lists(self):
        for op in ("CELL LIST", "NO CELL LIST"):
            use = HEAD+"Part p q "+op+" Missing"
            self.check("LAYOUT CELL LIST Missing X\n"+use, CODE+"cell_list", "Missing")
            self.check(use+"\nLVS CELL LIST Missing X")
            self.check(HEAD+"NO\n"+use)
            self.check(guarded("#IFDEF A", HEAD+"NO")+guarded("#IFNDEF A","LVS CELL LIST Missing X")+use)
        self.check(HEAD+"Part p q\n"+HEAD+"NO\n"+HEAD+"Part P r")
        self.check(HEAD+'Part p q\n'+HEAD+'Part "P" r\n'+HEAD+'NO', CODE+"duplicate_rule", '"P"')

    def test_ambiguous_scope_is_not_registered(self):
        for scopes, site in (("CELL LIST A NO CELL LIST Missing", "NO CELL LIST Missing"),
                             ("NO CELL LIST Missing CELL LIST A", "CELL LIST A"),
                             ("CELL LIST A CELL LIST Missing", "CELL LIST Missing")):
            src=LISTS+HEAD+"Part prop dest "+scopes+"\n"+HEAD+"Part prop other CELL LIST A"
            i=src.index(site, src.index(HEAD))
            self.check_diagnostics(src,[(CODE+"duplicate","error",i,i+len(site))])

    def test_duplicate_case_and_stop_worlds(self):
        for strict in (False, True):
            cases = []
            for (ga,a),(gb,b),(gc,c) in product(GUARDS, repeat=3):
                src = (guarded(ga,HEAD+"Unit src other")+guarded(gb,HEAD+"NO")+HEAD+"unit SRC result\n"+
                       INPUTS+guarded(gc,"LVS COMPARE CASE TYPES"))
                active = a-b-c
                start = src.index("SRC result")
                want = [(CODE+"duplicate_rule","error" if strict or active==WORLDS else "warning",start,start+3)] if active else []
                cases.append((src,want))
            check_matrix(self,cases,strict=strict)

    def test_complementary_predecessors_and_macro_scope(self):
        a, b = HEAD+"Part p q", HEAD+'Part "P" q'
        self.check("#IFDEF X\n"+a+"\n#ELSE\n"+a+"\n#ENDIF\n"+b, CODE+"duplicate_rule", '"P"', strict=False)
        self.check("DMACRO Idle {\n"+a+"\n}\n"+b)
        self.check("#ENCRYPT\n"+a+"\n#ENDCRYPT\n"+b, CODE+"duplicate_rule", '"P"')

    def test_opaque_program_owns_statement_looking_text(self):
        body = '[\n branch([nested])\n TRACE PROPERTY Hidden p q\n TRACE PROPERTY Hidden p q\n finish("]")\n]'
        for wrapper, end in (("", ""), ("DMACRO Compare {\n", "\n}"), ("Rule {\n", "\nCOPY 1\n}")):
            s = wrapper+HEAD+"Real(Sub) "+body+end+"\n"+HEAD+"Hidden p q"
            tree, _ = self.trees(s)
            items = [n for n in tree.walk() if isinstance(n, ast.TraceProperty)]
            self.assertEqual([n.device for n in items],["Real(Sub)","Hidden"])
            self.assertEqual(items[0].args[0].value,body)
            self.check(s)
        s = (HEAD+"Broken [\n")*80+HEAD+"Kept "+body+"\n"+HEAD+"NO"
        tree, diagnostics = parse_with_diagnostics(s)
        self.assertEqual(len(diagnostics),80)
        self.assertEqual([n.device for n in tree.statements if isinstance(n,ast.TraceProperty)],["Kept","NO"])
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(s,"--ast"))["statements"]
            self.assertEqual([n["type"] for n in nodes],["ErrorNode"]*80+["TraceProperty"]*2)
            self.assertEqual([n["device"] for n in nodes[-2:]],["Kept","NO"])

    def test_includes_report_the_second_source_field(self):
        with TemporaryDirectory() as tmp:
            root,child=Path(tmp)/"root",Path(tmp)/"child"
            root.write_bytes((HEAD+"Part a(x) b\nINCLUDE child\n").encode())
            s=HEAD+'part "A"(X) other'
            child.write_bytes(s.encode())
            err,=validate_svrf_file(root,strict=True,run_directory=Path(tmp)).errors
            self.assertEqual((err.code,s[err.start_offset:err.end_offset]),(CODE+"duplicate_rule",'"A"(X)'))
            self.assertEqual((Path(err.filename).name,[Path(p).name for p in err.include_stack]),("child",["root"]))
