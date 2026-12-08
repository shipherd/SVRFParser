"""Independent integer-domain predictions for the documented measurement limits."""
import itertools
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from svrf_parser import validate_svrf


def angle_cases():
    for neg, obtuse, op, n in itertools.product(("", "NOT "), (False, True),
            ("<", "<=", ">", ">=", "==", "!="), (-1, 0, 45, 90, 91, 179, 180, 181)):
        base = "LAYER W 3\nR { " + neg + "ANGLE W " + op + " "
        literal = f"({n})" if n<0 else str(n)
        low, high = (0,179) if obtuse else (0,90)
        invalid = not low<=n<=high or not obtuse and (op,n)==(">",90)
        errors = [("semantic.angle.range",len(base),len(base)+len(literal))] if invalid else []
        yield base+literal+(" OBTUSE" if obtuse else "")+" }",errors


def cog_cases():
    grids = ((16,8,4,2),(12,9,5,3),(8,10,2,6))
    for mode, edges, (wx,wy,sx,sy), largest in itertools.product(
            ("", "RECTDEN ", "ELLIPSEDEN "), (None,4,5,12,14.5), grids, (False, True)):
        text = "LAYER W 3\nR { DFM COG W "+mode+"> .25"
        errors = []
        if edges is not None:
            start = len(text)+1
            text += " EDGE COUNT "+str(edges)
            if mode != "ELLIPSEDEN ":
                errors.append(("semantic.cog.ellipse",start,len(text)))
            if edges%4:
                errors.append(("semantic.cog.edges",len(text)-len(str(edges)),len(text)))
        text += f" WINDOW {wx} {wy} STEP"
        for w,s in ((wx,sx),(wy,sy)):
            text += " "+str(s)
            if w%s:
                errors.append(("semantic.cog.step",len(text)-len(str(s)),len(text)))
        center = min(sx,sy) if largest else 1
        text += " CENTERS "+str(center)
        if center>=min(sx,sy):
            errors.append(("semantic.cog.center",len(text)-len(str(center)),len(text)))
        yield text+' RDB "not-read" }',errors


def table_cases():
    start = "LAYER W 3\nVARIABLE Pitch 2\nR { "
    for props, count in itertools.product(itertools.product((False, True), repeat=3),
                                          ('"Count"', "1", "(-1)", "0", "3.5", "59", "60", "Pitch")):
        values = ['"Property'+str(i)+'"' if prop else "Pitch" for i,prop in enumerate(props)]
        text = start + f"DFM GROW W TARGETAREA {values[0]} MINWIDTH {values[1]} SPACE .25 STEP {values[2]} ITERATIONS "
        errors = [("semantic.grow.iterations", len(text),len(text)+len(count))] if count in {"(-1)", "0", "3.5"} else []
        yield text+count+" }",errors
    for bracket,region,level in itertools.product((False,True),(False,True),(None,"","0","4","5","(-1)","2.5","Pitch")):
        text = start + "TDDRC " + ("[W]" if bracket else "W")
        errors = []
        if region:
            at = len(text)+1
            text += " REGION"
            if bracket:
                errors.append(("semantic.measure.region",at,len(text)))
        text += " BY POLYGON MEASURE ALL SPACE < 3 WIDTH2 >= 1"
        if level is not None:
            text += " EXCLUDE SHIELDED"
            if level:
                at = len(text)+1
                text += " "+level
                if level in {"5","(-1)","2.5"}:
                    errors.append(("semantic.measure.shield",at,len(text)))
        yield text+"\n WIDTH < 1 SQUARE }",errors
    for limit,window,step,inside,cell in itertools.product(("ALL","3","Pitch","0","2.5"),(False,True),
                                                             (False,True),(False,True),(False,True)):
        text = start + "DFM MEASURE W WIDTH > 1 RDB ONLY Case.Rpt MAXIMUM "
        errors = []
        if limit in {"0","2.5"}:
            errors.append(("semantic.measure.maximum",len(text),len(text)+len(limit)))
        text += limit
        if window:
            text += " WINDOW 8 4"
        if step:
            at = len(text)+1
            text += " STEP 2 1"
            if not window:
                errors.append(("semantic.measure.window",at,len(text)))
        if inside:
            text += " INSIDE OF EXTENT"
        if cell:
            at = len(text)+1
            text += " BY CELL NOPSEUDO"
            if window or inside or step:
                errors.append(("semantic.measure.partition",at,len(text)))
        yield text+" }",errors


class MeasurementOracleTests(unittest.TestCase):
    def test_metrics_and_width_qualifiers_remain_on_their_row(self):
        from svrf_parser import parse
        from tests.reference_tree import offsets
        cases = []
        for op,metric,widths,project,metric_first in itertools.product(("TDDRC","DFM MEASURE"),
                ("","SQUARE","OPPOSITE","OPPOSITE EXTENDED"),((),("WIDTH1",),("WIDTH2",),("WIDTH1","WIDTH2")),
                (False,True),(False,True)):
            src = "R {\n"+op+" Wire SPACE < 2"
            items = [(w," > 3") for w in widths]
            metrics = ([(metric," 4" if metric=="OPPOSITE EXTENDED" else "")] if metric else [])
            if project:
                metrics.append(("PROJECTING"," <= 5"))
            expected = [("<",src.index("<"),src.index("2")+1)]
            for key,tail in (metrics+items if metric_first else items+metrics):
                at = len(src)+1
                src += "\n"+key+tail
                expected.append((key,at,len(src)))
            src += "\nWIDTH >= 9 SQUARE"
            if op=="DFM MEASURE":
                src += '\nRDB "Outcome.Rpt"'
            cases.append((src+"\nCOPY Wire\n}",op,expected))

        def check(tree,src,op,expected):
            table, after = tree["statements"][0]["body"]
            self.assertEqual((table["op"],after["op"]), (op,"COPY"))
            space,width,*report = table["modifiers"]
            self.assertEqual((space["kind"],width["kind"]), ("SPACE","WIDTH"))
            fields = [(n.get("kind",n.get("op")),*offsets(n)) for n in space["arguments"]]
            self.assertEqual(fields,expected)
            self.assertEqual([n.get("kind",n.get("op")) for n in width["arguments"]],[">=","SQUARE"])
            self.assertEqual(offsets(width)[0],src.index("\nWIDTH >=")+1)
            self.assertEqual([r["arguments"][0]["value"] for r in report],["Outcome.Rpt"] if op=="DFM MEASURE" else [])
        exe = os.environ.get("SVRF_NATIVE_EXE")
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for i,(src,op,expected) in enumerate(cases):
                check(parse(src,strict=True).to_dict(),src,op,expected)
                if exe:
                    path = Path(td)/str(i)
                    path.write_bytes(src.encode())
                    paths.append(str(path))
            if exe:
                r = subprocess.run([exe,"--strict","--ast","--spans","--files-from","-"],
                                   input=("\n".join(paths)+"\n").encode(),capture_output=True,timeout=90)
                self.assertEqual(r.returncode,0)
                trees = list(map(json.loads,r.stdout.splitlines()))
                self.assertEqual(len(trees),len(cases))
                for tree,case in zip(trees,cases):
                    check(tree,*case)

    def test_diagnostic_codes_severities_and_operand_positions(self):
        self.check_cases([*angle_cases(),*cog_cases()])

    def test_table_and_growth_constraints(self):
        self.check_cases(table_cases())

    def check_cases(self, cases):
        exe = os.environ.get("SVRF_NATIVE_EXE")
        with tempfile.TemporaryDirectory() as td:
            paths = []
            expected = []
            for idx,(src,errors) in enumerate(cases):
                want = sorted((code,"error",a,b) for code,a,b in errors)
                expected.append(want)
                for strict in (False, True):
                    ds = validate_svrf(src,strict=strict,follow_includes=False).diagnostics
                    self.assertEqual(sorted((d.code,d.severity,d.start_offset,d.end_offset) for d in ds),want,(idx,strict))
                if exe:
                    path = Path(td)/str(idx)
                    path.write_bytes(src.encode())
                    paths.append(str(path))
            if exe:
                files = ("\n".join(paths)+"\n").encode()
                for flags in ([],["--strict"]):
                    p = subprocess.run([exe,*flags,"--validate","--no-includes","--no-classify-external",
                                        "--diagnostics","--files-from","-"],input=files,capture_output=True,timeout=90)
                    rows = [sorted((d["code"],d["severity"],d["start_offset"],d["end_offset"]) for d in json.loads(row))
                            for row in p.stdout.splitlines()]
                    self.assertEqual(rows,expected)
