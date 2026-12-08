"""Ownership of a path's length and its optional angular tolerance."""
from itertools import permutations, product
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


OPS = ("PATH LENGTH", "NOT PATH LENGTH")
BASE = ("LAYER Wire 1\nE = ANGLE Wire == 0\nP = COPY Wire\n"
        "VARIABLE Lim 4.5\nVARIABLE Tol 12\n")


class PathLengthTests(unittest.TestCase):
    def node(self, source):
        tree = parse(source, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        n, = (n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op in OPS)
        return n

    def test_unambiguous_field_orders_and_source_ranges(self):
        for op, sep, angular in product(OPS, (" ", "\r\n"), (False, True)):
            parts = (op, "Ed", ">= Lim < 14")
            option = "ANGULAR TOLERANCE > 2 <= Tol"
            for fields in permutations((*parts, option) if angular else parts):
                # A contiguous comparison sequence following the secondary keyword
                # belongs to that option; it cannot supply a separate length field.
                if angular and fields.index(option)+1 == fields.index(parts[-1]):
                    continue
                with self.subTest(op=op, fields=fields, multiline=sep!=" "):
                    rhs = sep.join(fields)
                    src = "X = "+rhs
                    n = self.node(src)
                    self.assertEqual((n.op,n.source_text,n.start_offset,n.end_offset), (op,rhs,4,len(src)))
                    layer, = n.operands
                    self.assertEqual((layer.name,layer.source_text,layer.start_offset), ("ED","Ed",src.index("Ed")))
                    self.check_bounds(src, n.constraints, ((">=", "Lim"), ("<", "14")))
                    self.assertEqual([f.kind for f in n.modifiers], ["ANGULAR TOLERANCE"] if angular else [])
                    if angular:
                        f, = n.modifiers
                        self.assertEqual((f.source_text,f.start_offset), (option,src.index(option)))
                        self.check_bounds(src, f.arguments, ((">", "2"), ("<=", "Tol")))

    def check_bounds(self, src, cs, expected):
        self.assertEqual([(c.op,c.value.source_text) for c in cs], list(expected))
        for c, (op, value) in zip(cs, expected):
            text = op+" "+value
            start = src.index(text)
            self.assertEqual((c.start_offset,c.end_offset,c.value.start_offset,c.value.end_offset),
                             (start,start+len(text),start+len(op)+1,start+len(text)))

    def test_required_fields_and_recovery(self):
        for op in OPS:
            for rhs in (op,op+" E",op+" < 3",op+" E < 2 Extra",op+" E < 2 ANGULAR",
                        op+" E < 2 ANGULAR TOLERANCE",op+" E < 2 ANGULAR TOLERANCE <",
                        op+" E ANGULAR TOLERANCE >= 1 < 4",
                        op+" E < 4 ANGULAR TOLERANCE < 5 ANGULAR TOLERANCE < 6"):
                with self.subTest(rhs=rhs):
                    src = "X = "+rhs+"\nNext = COPY Wire"
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    err, nxt = parse(src).statements
                    self.assertIsInstance(err, ast.ErrorNode)
                    self.assertEqual((err.source_text,nxt.name,nxt.start_offset), ("X = "+rhs,"NEXT",src.index("Next")))

    def test_semantic_domains_and_ranges(self):
        def codes(src):
            result = validate_svrf(src, strict=True, follow_includes=False)
            return [(d.code,src[d.start_offset:d.end_offset]) for d in result.diagnostics]
        extra = "Cl = COPY E\nAlias = Cl\nP2 = COPY P\nBad = OFFGRID Wire 1\n"
        for op, layer, ang in product(OPS, ("Wire","1",'"Wire"',"E","Cl","Alias","P","P2","Bad"), (""," ANGULAR TOLERANCE < Tol")):
            src = BASE+extra+"X = "+op+" "+layer+" >= 0"+ang
            invalid = layer in {"Wire","1",'\"Wire\"',"Bad"} or op==OPS[0] and not ang and layer in {"P","P2"}
            with self.subTest(op=op, layer=layer, angle=ang):
                self.assertEqual(codes(src), [("semantic.path_length.layer_kind",layer)] if invalid else [])
        for tail, code, site in (
                ("< -1","length","< -1"), ("< 0","length","< 0"), (">= 0.2 < 0.1","length_interval","< 0.1"),
                ("< 4 ANGULAR TOLERANCE >= -Tol","angle",">= -Tol"),
                ("< 4 ANGULAR TOLERANCE <= 3 > 3","angle_interval","> 3"),
                ("< 4 ANGULAR TOLERANCE > 0 >= 2","angle_interval",">= 2")):
            for op in OPS:
                self.assertEqual(codes(BASE+"X = E "+op+" "+tail), [("semantic.path_length."+code,site)])
        for rhs in ("PATH LENGTH (COPY E) <= 0", "E PATH LENGTH < Lim ANGULAR TOLERANCE == 0",
                    "P NOT PATH LENGTH >= 0.01", "NOT PATH LENGTH (COPY Wire) != 0",
                    "PATH LENGTH (E OR EDGE E) > 1", "E PATH LENGTH < 4 ANGULAR TOLERANCE >= 1.25"):
            self.assertFalse(codes(BASE+"X = "+rhs), rhs)

    def test_boundaries_branches_and_output(self):
        src = "R {\nE PATH LENGTH < 4\nPATH LENGTH E < 3 ANGULAR\nTOLERANCE < 12\nE NOT PATH LENGTH > 2\n}"
        tree = parse(src, strict=True)
        self.assertEqual([n.op for n in tree.statements[0].body], [OPS[0],OPS[0],OPS[1]])
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
        for named in ('"PATH"', "PATH::lengths", "N::ANGULAR"):
            n = self.node("X = PATH LENGTH "+named+" >= Lim")
            self.assertEqual(n.operands[0].source_text, named)
        p = "#IFDEF UseEdge\nQ=COPY E\n#ELSE\nQ=COPY Wire\n#ENDIF\n"
        for guard, expected in (("",[]),("#IFDEF UseEdge",[]),("#IFNDEF UseEdge",["semantic.path_length.layer_kind"])):
            src = BASE+p+(guard+"\n" if guard else "")+"X=PATH LENGTH Q < 3"+("\n#ENDIF" if guard else "")
            self.assertEqual([d.code for d in validate_svrf(src,strict=True,follow_includes=False).diagnostics], expected)
        for op in OPS:
            src = BASE+"X = "+op+" E < 2\nY = VERTEX X > 2"
            d, = validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertEqual((d.code,src[d.start_offset:d.end_offset]), ("semantic.polygon_selection.layer_kind","X"))

    def test_retained_plaintext_and_literal_tvf(self):
        deck = "LAYER Wire 1\nP=COPY Wire\nX=PATH LENGTH P < 3\nY=DFM PROPERTY MERGE P Wire\n"
        for prefix,suffix in (("",""),("#ENCRYPT\n","#ENDCRYPT"),("#DECRYPT\r\n","#ENDCRYPT"),
                              ("#!tvf\ntvf::VERBATIM {\n","}"),("#!tvf\ntvf::VERBATIM {\n#ENCRYPT\n","#ENDCRYPT\n}")):
            src=prefix+deck+suffix
            got=[(d.code,d.start_offset,d.end_offset) for d in validate_svrf(src,strict=True,follow_includes=False).diagnostics]
            a,b = src.index("P < 3"), src.index("P Wire")
            self.assertEqual(got,[("semantic.path_length.layer_kind",a,a+1),("semantic.property.unmerged",b,b+1)])

    def test_scalar_names_do_not_become_layers(self):
        src=BASE+"X=PATH LENGTH E < Missing ANGULAR TOLERANCE <= Unknown"
        self.assertEqual([(d.code,src[d.start_offset:d.end_offset]) for d in
                          validate_svrf(src,strict=True,follow_includes=False).diagnostics],
                         [("semantic.reference.scalar_undefined","Missing"),("semantic.reference.scalar_undefined","Unknown")])
        for op, layer in product(OPS, ("(+1)","(1 + 2)","(Lim + 1)","Lim")):
            src=BASE+"X="+op+" "+layer+" < 5 ANGULAR TOLERANCE < 3"
            d,=validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertEqual((d.code,src[d.start_offset:d.end_offset]),("semantic.path_length.layer_kind",layer))
        for op in OPS:
            src=BASE+"X="+op+" (COPY .5) < 5 ANGULAR TOLERANCE < 3"
            d,=validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertEqual((d.code,src[d.start_offset:d.end_offset]),("semantic.copy.layer_kind",".5"))
        for layer in ("(COPY 2)","(COPY (1 + 2))"):
            self.assertFalse(validate_svrf(BASE+"X=NOT PATH LENGTH "+layer+" < 5",strict=True,follow_includes=False).diagnostics)
