"""Grade the original property examples against their own tokens, not another AST."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import VALIDATE, reference_pages


_HEAD = re.compile(r"\bDFM\s+PROPERTY\b(?!\s+MERGE\b)",re.I)
_MERGE_HEAD = re.compile(r"\bDFM\s+PROPERTY\s+MERGE\b",re.I)
_BOUND = re.compile(r"(>=|<=|==|!=|>|<)\s*([.\w]+)")
_DEFINITION = re.compile(r'\[\s*(?P<label>"[^"]+"|[-+.\w:]+)\s*=\s*(?P<expr>[^\[\]]+?)\s*\]'
                         r'(?:\s*(?P<neg>!)?\s*(?P<bounds>(?:(?:>=|<=|==|!=|>|<)\s*[.\w]+\s*)+)'
                         r'(?:(?P<abs>ABSOLUTE)(?:\s+(?P<tol>[.\d]+))?)?)?',re.I)
_FLAGS = {"ABUT","MULTI","NOMULTI","PRESERVE","OVERLAP","GLOBALXY","DBU"}


def blank_comments(src):
    return re.sub(r'//[^\r\n]*|/\*[\s\S]*?\*/',lambda m: " "*len(m[0]),src)


def verify_source(case, src, tree, *, merge=False, check_expression=None):
    # These whole examples use simple input names, flat bracketed formulae and single-token bounds.
    blank = blank_comments(src)
    name="DFM PROPERTY MERGE" if merge else "DFM PROPERTY"
    actual={offsets(n)[0]:n for n in descendants(tree) if n.get("op")==name}
    starts=tuple((_MERGE_HEAD if merge else _HEAD).finditer(blank))
    case.assertEqual(set(actual),{m.start() for m in starts})
    count=0
    for m in starts:
        op=actual[m.start()]
        fields=iter(op["modifiers"])
        first=blank.index("[",m.end())
        tokens=iter(re.finditer(r"\S+",blank[m.end():first]))
        inputs=[]
        for t in tokens:
            site=(m.end()+t.start(),m.end()+t.end())
            word=t[0].upper()
            if word not in (_FLAGS | {"EXACT"} if merge else _FLAGS):
                inputs.append((word,site))
                continue
            if word=="ABUT":
                tail=next(tokens)
                case.assertEqual(tail[0].upper(),"ALSO")
                word="ABUT ALSO"
                site=site[0],m.end()+tail.end()
            f=next(fields)
            case.assertEqual((f["type"],f["kind"],f["arguments"],offsets(f)),("GeometryOption",word,[],site))
        case.assertEqual([(x["name"],offsets(x)) for x in op["operands"]],inputs)
        i=first
        case.assertIsNotNone(_DEFINITION.match(blank,i))
        while (definition:=_DEFINITION.match(blank,i)) is not None:
            f=next(fields)
            count+=1
            end=definition.end()
            while blank[end-1].isspace():
                end-=1
            case.assertEqual((f["type"],offsets(f)),("DfmPropertyDefinition",(i,end)))
            case.assertEqual((f["name"]["value"],offsets(f["name"])),(definition["label"].strip('"'),definition.span("label")))
            case.assertEqual(offsets(f["expression"]),definition.span("expr"))
            if check_expression:
                check_expression(case,blank,definition.span("expr"),f["expression"])
            case.assertEqual((f["negated"],f["absolute"]),(bool(definition["neg"]),bool(definition["abs"])))
            expected=[(c[1],(c.start(),c.end()),c.span(2)) for c in
                      _BOUND.finditer(blank,*definition.span("bounds"))] if definition["bounds"] else []
            case.assertEqual([(c["op"],offsets(c),offsets(c["value"])) for c in f["constraints"]],expected)
            case.assertEqual(offsets(f["tolerance"]) if f["tolerance"] else None,
                             definition.span("tol") if definition["tol"] else None)
            i=end
            while i<len(blank) and blank[i].isspace():
                i+=1
        case.assertEqual(list(fields),[])
        case.assertEqual(offsets(op),(m.start(),end))
    return len(starts),count


class ReferenceTraversal(unittest.TestCase):
    def test_modifier_tuple_children_match_json_children(self):
        src="X = SIZE A BY .25 INSIDE OF B STEP 2"
        t=parse(src,strict=True).to_dict()
        def sites(tree):
            return [(n["type"],offsets(n)) for n in descendants(tree)]
        self.assertEqual(sites(t),sites(json.loads(json.dumps(t))))
        i=src.index(".25")
        self.assertIn(("NumberLiteral",(i,i+3)),sites(t))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceProperty(unittest.TestCase):
    def test_original_examples(self):
        blocks=dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])))["DFM PROPERTY"]
        self.assertEqual(len(blocks),19)
        ops=defs=0
        for i,src in enumerate(blocks,1):
            with self.subTest(index=i):
                t=parse(src,strict=True)
                o,f=verify_source(self,src,t.to_dict())
                ops+=o
                defs+=f
                ds=validate_svrf(src,strict=True,follow_includes=False).diagnostics
                if i in VALIDATE["DFM PROPERTY"]:
                    self.assertFalse(ds)
                elif i==17:
                    self.assertEqual([d.code for d in ds],["semantic.select.macro_derivation"])
                outputs=[SvrfPrinter().emit(t)]
                if exe:=os.getenv("SVRF_NATIVE_EXE"):
                    def run(*args):
                        return subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,timeout=30)
                    verify_source(self,src,json.loads(run("--ast","--spans").stdout))
                    native=json.loads(run("--validate","--no-includes","--diagnostics").stdout)
                    self.assertCountEqual([(d.code,d.start_offset,d.end_offset) for d in ds],
                                          [(d["code"],d["start_offset"],d["end_offset"]) for d in native])
                    outputs.append(run("--format").stdout.decode())
                for out in outputs:
                    self.assertTrue(t.structurally_equal(parse(out,strict=True)))
        self.assertEqual((ops,defs),(26,32))
