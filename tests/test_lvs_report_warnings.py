"""Independent extraction-warning option, numeric-domain and scope tests."""
from itertools import product
import os
from pathlib import Path
import unittest

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages

HEAD = "LVS REPORT WARNINGS"
TYPES = ("AMBIGUOUS NAMES","GLOBAL NAMES","OPENS","PORTS ALSO","PROPERTY ACCESS","SHORTS","STAMPING CONFLICTS","UNATTACHED LABELS")
BAD = "semantic.directive.invalid_value"


class WarningReports(CrossParserChecks):
    def test_typed_fields_and_filename_boundaries(self):
        src = HEAD+' CELL LIST "MiX"\nPORTS ALSO 0\nSHORTS ALL (3+1)\nLAYOUT CELL LIST mix "*"'
        self.check(src)
        _, trees = self.trees(src)
        for tree in trees:
            report, decl = tree["statements"]
            scope, ports, shorts = report["arguments"]
            self.assertEqual((report["keywords"],decl["keywords"]), (HEAD.split(), ["LAYOUT","CELL","LIST"]))
            self.assertEqual((scope["kind"],scope["arguments"][0]["value"]), ("CELL LIST","MiX"))
            self.assertEqual((ports["warning_type"],ports["maximum"]["value"],ports["max_labels"]), ("PORTS ALSO",0,None))
            self.assertEqual((shorts["type"],shorts["maximum"]["kind"],shorts["max_labels"]["type"]),
                             ("ReportWarningLimit","ALL","BinaryOp"))
            self.assertEqual(src[slice(*offsets(shorts))],"SHORTS ALL (3+1)")
        for name in ("WARNINGS/Out","WARNINGS-Data",'"WARNINGS"'):
            text = "LVS REPORT "+name
            self.check(text)
            _, trees = self.trees(text)
            for tree in trees:
                d, = tree["statements"]
                self.assertEqual((d["keywords"],d["arguments"]),(["LVS","REPORT"],[name.strip('"')]))

    def test_type_and_count_matrix(self):
        cases = []
        for kind,primary,secondary in product(("",*TYPES),("0","4","ALL","(-1)","(1/2)"),("","0","3","ALL")):
            src = " ".join(filter(None,(HEAD,kind,primary,secondary)))
            p = len(" ".join(filter(None,(HEAD,kind))))+1
            want = [(BAD,"error",p,p+len(primary))] if primary in ("(-1)","(1/2)") else []
            if secondary and (kind not in ("","GLOBAL NAMES","OPENS","SHORTS") or secondary=="0"):
                want.append((BAD,"error",len(src)-len(secondary),len(src)))
            cases.append((src,want))
        self.assertEqual(len(cases),180)
        check_matrix(self,cases,strict=True)

    def test_duplicate_types_scopes_and_lists(self):
        self.check(HEAD,"semantic.directive.missing_argument",HEAD)
        self.check(HEAD+" TOP ONLY","semantic.directive.missing_argument",HEAD+" TOP ONLY")
        for arg,last in (("OPENS 3 OPENS ALL","OPENS ALL"), ("ALL SHORTS 3","SHORTS 3"),
                         ("TOP ONLY YES NO","YES"), ("YES","YES")):
            if arg.endswith("YES NO"):
                s=HEAD+" "+arg
                self.check_diagnostics(s,[(BAD,"error",s.index("YES"),s.index("YES")+3),(BAD,"error",len(s)-2,len(s))])
            else:
                self.check(HEAD+" "+arg,BAD,last)
        self.check(HEAD+" OPENS 4 CELL LIST Missing","semantic.cell_list.unknown_cell_list","Missing",False,"warning")
        self.check("VARIABLE MaxCount 6\n"+HEAD+" GLOBAL NAMES MaxCount (MaxCount/2)")
        self.check("VARIABLE ALL:Count 5\n"+HEAD+" OPENS ALL:Count")
        self.check(HEAD+" OPENS 1\nSHORTS 2\nLAYER A 1")

    def test_guarded_declaration_matrix(self):
        variants = (("HCELL ONLY NO",{0}),("TOP ONLY YES",{1}),("TOP ONLY ALL",{0,1}),("SHORTS 4",{0,1}))
        wraps = (("", "", {0,1}),("#IFDEF F\n","\n#ENDIF",{1}),("#IFNDEF F\n","\n#ENDIF",{0}))
        for strict in (False,True):
            cases=[]
            for (a,sa),(b,sb),(pre,post,ga),(p,q,gb) in product(variants,variants,wraps,wraps):
                second=HEAD+" "+b
                src=pre+HEAD+" "+a+post+"\n"+p+second+q
                pos=src.rindex(second)
                want=[("semantic.results.duplicate","error" if strict or gb<=ga else "warning",pos,pos+len(second))] if sa&sb and ga&gb else []
                cases.append((src,want))
            check_matrix(self,cases,strict=strict)

    def test_scope_conflicts_and_adjacent_user_names(self):
        decl = 'LAYOUT CELL LIST Valid "*"\n'
        for args in ("OPENS 2 CELL LIST Valid SHORTS 3", "HCELL ONLY CELL LIST Valid OPENS 1",
                     "TOP ONLY 2 CELL LIST Valid", "CELL LIST Valid 2 CELL LIST Valid"):
            self.check(decl + HEAD + " " + args, BAD, "CELL LIST Valid")
        for end in ("OPENS = COPY 1", "PROPERTY = COPY 1", "SHORTS { COPY 1 }"):
            src = HEAD + " SHORTS 2\n" + end
            self.check(src)
            _, roots = self.trees(src)
            for root in roots:
                report, following = root["statements"]
                self.assertEqual(offsets(report), (0, src.index("\n")))
                self.assertEqual(offsets(following), (src.index("\n")+1, len(src)))
        for prefix, field in (("OPENS", "OPENS"), ("SHORTS 2 CELL LIST", "LIST")):
            src = HEAD + " " + prefix + "\nNext=COPY 1"
            self.check(src, "validation.parse_error", field)
            from svrf_parser import parse_with_diagnostics
            tree, findings = parse_with_diagnostics(src)
            self.assertEqual((len(findings), tree.statements[-1].name), (1, "NEXT"))
            if os.getenv("SVRF_NATIVE_EXE"):
                import json
                root = json.loads(self.native(src, "--ast"))
                self.assertEqual(root["statements"][-1]["name"], "NEXT")

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
    def test_complete_reference_reports(self):
        expected = [[("HCELL ONLY","NO"),("TOP ONLY","NO")],[("TOP ONLY","YES"),("HCELL ONLY","YES")],
                    [("HCELL ONLY",(None,10,None))],[((None,10,"ALL"),)],
                    [(("PORTS ALSO",20,None),("UNATTACHED LABELS",20,None),"CELL LIST")]]
        def value(f):
            return None if f is None else f.get("kind",f.get("value"))
        found=[]
        for title,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title!=HEAD:
                continue
            for src in blocks:
                self.check(src)
                _,trees=self.trees(src)
                for tree in trees:
                    rows=[]
                    for n in tree["statements"]:
                        if n.get("keywords")!=HEAD.split():
                            continue
                        fields=[]
                        for f in n["arguments"]:
                            raw=src[slice(*offsets(f))]
                            if f["type"]=="ReportWarningLimit":
                                fields.append((f["warning_type"],value(f["maximum"]),value(f["max_labels"])))
                                self.assertEqual(raw.split(),[x for x in [*(f["warning_type"] or "").split(),str(value(f["maximum"])),
                                                                         str(value(f["max_labels"])) if f["max_labels"] else ""] if x])
                            else:
                                fields.append(f["kind"])
                                self.assertEqual(raw.upper().split()[:len(f["kind"].split())],f["kind"].split())
                        rows.append(tuple(fields))
                    self.assertEqual(rows,expected[len(found)])
                found.append(True)
        self.assertEqual(len(found),5)
