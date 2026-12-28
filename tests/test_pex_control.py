import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class PexControlTests(unittest.TestCase):
    def test_netlist_subcommand_retains_numeric_value(self):
        source = "PEX NETLIST LINEWRAP 100"
        tree = parse(source, strict=True)
        rendered = SvrfPrinter().emit(tree)
        self.assertEqual(rendered.strip(), source)
        self.assertTrue(tree.structurally_equal(parse(rendered, strict=True)))

    def check(self, source):
        tree = parse(source,strict=True)
        formatted = SvrfPrinter().emit(tree)
        self.assertTrue(tree.structurally_equal(parse(formatted,strict=True)))
        return tree,formatted

    def test_control_text_is_a_located_embedded_language(self):
        for nl,name in product(("\n","\r\n","\r"),('"?mIx?"','"bus[13]"','Ns::Pin?','"MODEL:"')):
            body = nl.join(("["," // whole-line control comment: ignored ]"," EXTRACT_CONTROL {",
                            " NET: "+name+" LAYOUTNAMES RECURSIVE"," MODEL: RCCL",
                            " R_LAYERS_SELECT: m0 VIA Top Low VIANAME CutA"," L_LAYERS_EXCLUDE:"," }",
                            " NETLIST_CONTROL { MODEL: RC NET: "+name+" MODEL: Cg }","]"))
            src = '// \u03bc'+nl+"PEX"+nl+"xAcT CONTROL "+body+nl+"Tail { COPY W }"
            tree,fmt = self.check(src)
            directive,rule = tree.statements
            self.assertEqual((directive.keywords,rule.name),(["PEX","XACT","CONTROL"],"TAIL"))
            arg, = directive.arguments
            self.assertIsInstance(arg,ast.OperationClause)
            self.assertEqual((arg.text,arg.source_text,arg.start_offset,arg.end_offset),
                             (body,body,src.index(body),src.index(body)+len(body)))
            self.assertIn(body,fmt)

    def test_filenames_and_explicit_targets(self):
        for raw,want in (('"Rules Dir/Mixed.ctrl"',"Rules Dir/Mixed.ctrl"),("Run/Sub.ctl","Run/Sub.ctl"),
                         ("${Home}/Net.rules","${Home}/Net.rules"),('"GROUP"',"GROUP")):
            src = "PEX XACT CONTROL FILE\n"+raw+"\nFILE = A"
            tree,_ = self.check(src)
            f = tree.statements[0].arguments
            self.assertEqual((f[0],f[1].value,f[1].source_text),("FILE",want,raw))
        for fmt,flags in product(("SPEF","DSPF","CALIBREVIEW","HSPICE","ELDO","SPECTRE"),
                                 ("", " SOURCEBASED", " LAYOUTNAMES TOPLEVEL", " SOURCENAMES RECURSIVE")):
            body="[ NETLIST_CONTROL { MODEL: RCC NETLIST: Mix.out NETLIST_FORMAT: "+fmt+flags+" NET: A? MODEL: NONE } ]"
            self.assertEqual(self.check("PEX XACT CONTROL "+body)[0].statements[0].arguments[0].text,body)

    def test_malformed_control_stops_before_following_rule(self):
        cases = ("", "FILE", "[", "[]","[ EXTRACT_CONTROL { NET: A } ]",
                 "[ EXTRACT_CONTROL { MODEL: RCC NET: A } ]", "[ EXTRACT_CONTROL{ NET: a MODEL: R } ]",
                 "[ EXTRACT_CONTROL { NET: A MODEL : RCC } ]","[ EXTRACT_CONTROL { NET: a[1] MODEL: RC } ]",
                 "[ EXTRACT_CONTROL { NET: A model: RCC } ]","[ EXTRACT_CONTROL { NET: A MODEL:RCC } ]",
                 "[ EXTRACT_CONTROL { NET: A MODEL: NONE } ]","[ NETLIST_CONTROL { MODEL: RCC NETLIST: f } ]",
                 "[ NETLIST_CONTROL { MODEL: RC NETLIST: F NETLIST_FORMAT: OTHER } ]",
                 "[ NETLIST_CONTROL { MODEL: RC NET: A RECURSIVE TOPLEVEL } ]",
                 "[ EXTRACT_CONTROL { NET: A MODEL: RC } EXTRACT_CONTROL { NET: B MODEL: R } ]",
                 "[ EXTRACT_CONTROL { NET: A MODEL: R }")
        for tail in cases:
            src="PEX XACT CONTROL "+tail+"\nNext { COPY W }"
            with self.subTest(tail=tail),self.assertRaises(ParseError):
                parse(src,strict=True)
            tree,ds = parse_with_diagnostics(src)
            self.assertEqual(([type(n) for n in tree.statements], tree.statements[-1].name,len(ds)),
                             ([ast.ErrorNode,ast.RuleCheckBlock],"NEXT",1))

    def test_fallback_does_not_normalize_foreign_programs(self):
        for key in ("LVS REDUCE PART (model) PARALLEL YES","PEX REDUCE PARALLEL MOS N YES SAMEWL"):
            for nl in ("\n","\r\n","\r"):
                body=nl.join(("["," // keep ] [ and case"," Mixed = Fn(lower, 2e+2)",
                              ' Text = "nets[?A?]"', " Nested = [ other ]","]"))
                src=key+" "+body+nl+"Tail { COPY W }"
                tree,fmt=self.check(src)
                self.assertEqual(tree.statements[0].arguments[-1],body)
                self.assertIn(body,fmt)

    def test_via_layers_names_and_comment_ranges(self):
        prefix='PEX XACT CONTROL [\n EXTRACT_CONTROL { NET: "a//b" MODEL: RC R_LAYERS_SELECT: '
        for value in ("", "low", 'VIA low up', 'VIA top bot VIANAME "cut A" cut2 VIA L V'):
            self.check(prefix+value+" }\n]")
        for value in ("VIANAME some", "VIA", "VIA Top", "VIA One VIA Two Three", "VIA A B VIANAME",
                      "VIA A B VIANAME VIA C D", "VIA A B unrelated"):
            src=prefix+value+" }\n]\nAfter { COPY W }"
            tree,ds=parse_with_diagnostics(src)
            self.assertEqual((type(tree.statements[0]),tree.statements[1].name,len(ds)),(ast.ErrorNode,"AFTER",1))
        for nl in ("\r\n","\r","\n"):
            for comment in ("// not a whole line", "/* block */"):
                src=prefix+'"\u03bc" '+comment+nl+" }"+nl+"]"+nl+"After { COPY W }"
                tree,ds=parse_with_diagnostics(src)
                self.assertEqual(len(ds),1)
                d,=ds
                self.assertEqual((src[d.start_offset:d.end_offset],d.start_offset,tree.statements[-1].name),
                                 (comment[:2],src.index(comment),"AFTER"))

    def test_logical_arguments_across_tvf_literals_keep_physical_locations(self):
        for nl in ("\n","\r\n","\r"):
            sep="; # Tcl wrapper, not SVRF \u03bc"+nl
            for head,parts in (
                    ("PEX XACT CONTROL", ("[", "", " // SVRF comment", ' NETLIST_CONTROL { MODEL: RC NET: "b[3]" MODEL: Cg }', "]")),
                    ("LVS REDUCE PART (model) PARALLEL YES", ("[ k =", "", ' MiX(2e2, "a[1]")', "]"))):
                pieces = (head+" "+parts[0], *parts[1:])
                src = "#!tvf"+nl+sep.join("tvf::VERBATIM {"+p+"}" for p in pieces)
                src += nl+"set later 1"+nl+"tvf::VERBATIM {Hidden { COPY L }}"
                tree,ds = parse_with_diagnostics(src)
                script, = tree.statements
                self.assertEqual((script.parse_status,script.content),("partial",src))
                self.assertEqual([d.code for d in ds],["parser.tvf.opaque_tcl"])
                directive, = script.body
                arg = directive.arguments[-1]
                logical = "\n".join(parts)
                if isinstance(arg,ast.OperationClause):
                    self.assertEqual((arg.text,arg.source_text),
                                     (logical,src[src.index("["):src.rindex("]")+1]))
                    self.assertEqual(src[arg.start_offset:arg.end_offset],arg.source_text)
                else:
                    self.assertEqual(arg,logical)
                self.assertTrue(directive.structurally_equal(self.check(SvrfPrinter().emit(directive))[0].statements[0]))

            parts = ("PEX XACT CONTROL [", "", "  /* bad */ NETLIST_CONTROL { MODEL: RC NET: N }", "]", "After { COPY L }")
            src = "#!tvf"+nl+sep.join("tvf::VERBATIM {"+p+"}" for p in parts)
            tree,ds = parse_with_diagnostics(src)
            self.assertEqual([type(s) for s in tree.statements[0].body],[ast.ErrorNode,ast.RuleCheckBlock])
            d, = ds
            self.assertEqual((d.start_offset,d.end_offset,d.col),(src.index("/*"),src.index("/*")+2,18))
