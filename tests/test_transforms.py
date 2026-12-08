"""Transform fields, statement ownership, and negative-grid disambiguation."""
import itertools
import json
import os
import subprocess
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.numeric_expression import constant_number
from svrf_parser.printer import SvrfPrinter
from tests.measurement_cases import BASE
from tests.test_numeric_expressions import errors


class Transforms(unittest.TestCase):
    def native(self, src, *args):
        r = subprocess.run([os.environ["SVRF_NATIVE_EXE"], *args, "-"], input=src.encode(),
                           capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 0)
        return r.stdout

    def read(self, text):
        tree = parse(text, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        if os.getenv("SVRF_NATIVE_EXE"):
            expected = json.loads(json.dumps(tree.to_dict(False)))
            self.assertEqual(json.loads(self.native(text, "--strict", "--ast")), expected)
            self.assertTrue(tree.structurally_equal(parse(self.native(text, "--strict", "--format").decode(), strict=True)))
        return tree

    def test_grid_arity_and_signed_axes(self):
        for text, sites, values in (
            ("5 -2", ["5 -2"], [3]), ("5 (-2)", ["5", "(-2)"], [5,-2]),
            ("(1 + 4) (2 - 1)", ["(1 + 4)", "(2 - 1)"], [5,1]),
            ("5\n2", ["5","2"], [5,2]), ("MAX(2, 4) 1", ["MAX(2, 4)", "1"], [4,1]),
        ):
            with self.subTest(text=text):
                out, keep = self.read("Out=SNAP Wire "+text+"\nKeep { COPY Wire }").statements
                layer, *axes = out.expression.operands
                self.assertEqual((layer.name,keep.name), ("WIRE","KEEP"))
                self.assertEqual([a.source_text for a in axes], sites)
                self.assertEqual([constant_number(a) for a in axes], values)
        for body in ("MAGNIFY SNAP W 5 BY 2", "OR (SNAP W 5) W", "ROTATE E BY -450",
                     "SNAP W 2\nSNAP OFFGRID YES", "ROTATE\nW\nBY\nMIN(3, 5)"):
            src = BASE+"Z="+body
            self.read(src)
            self.assertFalse(errors(src))

    def test_edge_property_modes_and_source_order(self):
        for bracket, side, gap in itertools.product((False,True),("INSIDE","OUTSIDE"),(" ","\r\n")):
            layer = "[E]" if bracket else "E"
            fields = [(side+" BY", '"ShIfT"')]
            if bracket:
                fields += [("ENDSONLY", '"Len" "UseEnd"'), ("BOTH", ""), ("EXTEND BY", "-.5")]
            else:
                fields += [("OFFSET", '"d Off"'), ("FLIP",""), ("EXTEND PRODUCED BY", '"ExT"')]
            raw = gap.join(["DFM", "SHIFT", "EDGE", layer, *(k+(" "+val if val else "") for k,val in fields)])
            src = BASE+"O="+raw
            with self.subTest(bracket=bracket, side=side, wrapped=gap!=" "):
                op = self.read(src).statements[-1].expression
                self.assertEqual(op.source_text, raw)
                self.assertEqual([f.kind for f in op.modifiers], [k for k,_ in fields])
                self.assertEqual([f.source_text for f in op.modifiers], [k+(" "+v if v else "") for k,v in fields])
                self.assertEqual(op.operands[0].source_text, layer)
                for label in (v for v in op.walk() if isinstance(v, ast.DfmPropertyLabel)):
                    self.assertEqual(label.source_text, '"'+label.name+'"')
                self.assertFalse(errors(src))
        for sel in ("LEFT","RIGHT","ALL",'"MiXeD"'):
            self.assertFalse(errors(BASE+"A=DFM SHIFT EDGE [E] INSIDE BY 1 ENDSONLY 2 "+sel))
        for prefix, expr in (("VARIABLE Lib::Offset 1", "Lib::Offset"),
                             ("VARIABLE OFFSET::Dist 1", "OFFSET::Dist")):
            src=BASE+prefix+"\nA=DFM SHIFT EDGE E OUTSIDE BY "+expr
            self.assertFalse(errors(src))

    def test_bad_operation_keeps_next_rule(self):
        for body in ("ROTATE W", "ROTATE W 7", "ROTATE W BY", "ROTATE W BY 2 3", "SNAP W", "SNAP W 1 2 3",
                     "MAGNIFY W", "MAGNIFY BY 2", "MAGNIFY W BY 2 3", "DEANGLE W", "DEANGLE W SKEW",
                     "DEANGLE W 2 ORTHOGONAL ONLY", "DEANGLE W 2 SKEW ORTHOGONAL", "DEANGLE W 2 ALL SKEW",
                     "EXPAND TEXT", "EXPAND TEXT BY 2", "EXPAND TEXT name BY", "EXPAND TEXT name BY 1 PRIMARY",
                     "EXPAND TEXT label BY 1 CASE SENSITIVE PRIMARY ONLY", "EXPAND TEXT pin BY 1 CASE SENSITIVE CASE SENSITIVE",
                     "DFM EXPAND EDGE [E] OUTSIDE BY 1", "DFM EXPAND EDGE E EXTEND BY 1",
                     "DFM EXPAND EDGE E INSIDE BY FACTOR 2", "DFM EXPAND EDGE E OUTSIDE BY 1 INSIDE",
                     "DFM EXPAND EDGE E INSIDE BY 1 CORNER", "DFM EXPAND EDGE E INSIDE BY 0 UNMERGED UNMERGED",
                     "DFM EXPAND EDGE E OUTSIDE BY 1 EXTEND PRODUCED BY 2",
                     "DFM SHIFT EDGE [E", "DFM SHIFT EDGE [] INSIDE BY 1", "DFM SHIFT EDGE E OUTSIDE",
                     "DFM SHIFT EDGE E OUTSIDE BY", "DFM SHIFT EDGE E OUTSIDE BY 1 OFFSET",
                     "DFM SHIFT EDGE E INSIDE BY 1 EXTEND PRODUCED", "DFM SHIFT EDGE E INSIDE BY 1 FLIP FLIP",
                     "DFM SHIFT EDGE [E] INSIDE BY 1 ENDSONLY 2 VALUE", "DFM SHIFT EDGE E INSIDE BY 1 stray"):
            with self.subTest(body=body):
                src="Out="+body+"\nKeep { COPY W }"
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertIsInstance(tree.statements[0], ast.ErrorNode)
                self.assertEqual((tree.statements[-1].name,tree.statements[-1].start_offset), ("KEEP",src.index("Keep")))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), json.loads(json.dumps(tree.to_dict(False))))

    def test_scaled_parameters_own_the_arithmetic(self):
        for op, text, flags in (
            ("MAGNIFY", "W BY 3*.5", ()), ("DEANGLE", "W 3*.5 SKEW ORTHOGONAL ONLY", ("SKEW","ORTHOGONAL","ONLY")),
            ("EXPAND TEXT", "mIx W BY 3*.5 CASE SENSITIVE", ("CASE SENSITIVE",)),
            ("EXPAND TEXT", '"x?Z" BY 3*.5 PRIMARY ONLY CASE SENSITIVE', ("PRIMARY ONLY","CASE SENSITIVE")),
        ):
            for sep in (" ","\r\n"):
                rhs = sep.join((op+" "+text).split())
                with self.subTest(op=op, wrapped=sep!=" "):
                    src=BASE+"O="+rhs+"\nKeep { COPY W }"
                    out, keep = self.read(src).statements[-2:]
                    expr=out.expression
                    self.assertEqual((expr.source_text,keep.start_offset),(rhs,src.index("Keep")))
                    args, modes = expr.operands, expr.modifiers
                    if op=="DEANGLE":
                        layer,val=args
                        self.assertEqual(layer.name,"W")
                    else:
                        (key,val),*modes=modes
                        self.assertEqual(key,"BY")
                        if op=="EXPAND TEXT":
                            literal=args[0]
                            self.assertEqual(literal.source_text, text.split()[0])
                            self.assertEqual(getattr(literal,"name",getattr(literal,"value",None)), text.split()[0].strip('"'))
                    self.assertEqual((val.op,val.source_text,val.left.source_text,val.right.source_text),("*","3*.5","3",".5"))
                    self.assertEqual(tuple(modes),flags)
                    self.assertFalse(errors(src))
        for body in ("MAGNIFY DEANGLE W 1 SKEW BY 2", "MAGNIFY EXPAND TEXT Pin BY 3 BY 2",
                     "MAGNIFY DFM EXPAND EDGE E INSIDE BY 2 BY 3", "DEANGLE (MAGNIFY W BY 1) .001 ALL",
                     "DEANGLE W 1\nSKEW= COPY W", "EXPAND TEXT Pin BY 2\nCASE::Rule { COPY W }"):
            self.read(BASE+"O="+body)

    def test_expand_edge_distance_roles_and_modes(self):
        for side, sep in itertools.product(("INSIDE","OUTSIDE"),(" ","\r\n")):
            raw=sep.join(("DFM","EXPAND","EDGE","E",side,"BY",'"MiXeD"',"EXTEND","BY","-.5","OFFSET","Radius","UNMERGED"))
            src=BASE+"VARIABLE Radius .25\nO="+raw
            op=self.read(src).statements[-1].expression
            self.assertEqual((op.op,op.source_text,op.operands[0].source_text),("DFM EXPAND EDGE",raw,"E"))
            self.assertEqual([m.kind for m in op.modifiers],[side+" BY","EXTEND BY","OFFSET","UNMERGED"])
            label,=op.modifiers[0].arguments
            self.assertEqual((type(label), label.name, label.source_text),(ast.DfmPropertyLabel,"MiXeD",'"MiXeD"'))
            self.assertEqual(op.modifiers[1].arguments[0].value,-.5)
            self.assertEqual(op.modifiers[2].arguments[0].name,"RADIUS")
            self.assertFalse(errors(src))
        for body in ('DFM EXPAND EDGE E INSIDE BY 1 OUTSIDE BY "z" CORNER FILL',
                     'DFM EXPAND EDGE E OUTSIDE BY OFFSET::n UNMERGED', 'DFM EXPAND EDGE E INSIDE BY 0 OUTSIDE W',
                     'DFM EXPAND EDGE E OUTSIDE BY 0\nUNMERGED::Rule { COPY W }'):
            self.read(BASE+"VARIABLE OFFSET::n .1\nO="+body)

    def test_scalar_continuation_vs_next_layer_operation(self):
        for rhs in ("3*.5","Factor*3","(Factor+1)*3"):
            for sep in ("\n","\r\n"):
                src=BASE+"VARIABLE Factor 2\nO=MAGNIFY W BY"+sep+rhs+sep+"Keep { COPY W }"
                scaled,keep=self.read(src).statements[-2:]
                self.assertEqual((scaled.expression.modifiers[0][1].source_text,keep.name),(rhs,"KEEP"))
        for row in ("W AND E","W NOT INTERACT E","W WITH WIDTH == 1"):
            src="Check {\nMAGNIFY W BY\n"+row+"\n}"
            doc, diagnostics=parse_with_diagnostics(src)
            bad, following=doc.statements[0].body
            self.assertIsInstance(bad,ast.ErrorNode)
            self.assertEqual(following.source_text,row)
            self.assertEqual(len(diagnostics),1)
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(json.loads(self.native(src,"--ast")),json.loads(json.dumps(doc.to_dict(False))))

    def test_original_text_layer_follows_the_visible_branch(self):
        use = "Out=EXPAND TEXT ? TextX BY 1"
        derived, original = "TextX=COPY W", "LAYER TextX 2"
        for then, other, after, normal in (
            (derived, original, use, "warning"),
            (derived+"\n"+use, original, "", "error"),
            (derived, original+"\n"+use, "", None),
            (derived, derived, use, "error"),
        ):
            src = "\n".join(("LAYER W 1","#IFDEF F",then,"#ELSE",other,"#ENDIF",after))
            start = src.index("TextX",src.index(use))
            for strict in (False, True):
                severity = "error" if strict and normal else normal
                expected = [("semantic.expand_text.original_layer",severity,start,start+5)] if severity else []
                with self.subTest(normal=normal, strict=strict):
                    diagnostics = validate_svrf(src,strict=strict,follow_includes=False).diagnostics
                    self.assertEqual([(d.code,d.severity,d.start_offset,d.end_offset) for d in diagnostics],expected)
                    if exe := os.getenv("SVRF_NATIVE_EXE"):
                        flags = ["--strict"] if strict else []
                        proc = subprocess.run([exe,*flags,"--validate","--no-includes","--diagnostics","-"],
                                              input=src.encode(),capture_output=True,timeout=20)
                        self.assertEqual(proc.returncode,int(severity=="error"))
                        self.assertEqual([(d["code"],d["severity"],d["start_offset"],d["end_offset"])
                                          for d in json.loads(proc.stdout)],expected)
