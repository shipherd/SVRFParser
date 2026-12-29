"""Black-box filesystem, CLI and validation policy tests. All inputs are synthetic."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch


def check(exe):
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "parts").mkdir()
        (home / "other").mkdir()
        (home / "root.15a").write_bytes(b"LAYER BASE 1\r\nR {\r\nINCLUDE parts/mid\r\n}\r\n")
        (home / "parts/mid").write_text("INCLUDE leaf", encoding="utf8")
        (home / "leaf").write_bytes(b"COPY BASE\r\nCOPY EXTERN_A\r\nCOPY EXTERN_A\r\nCOPY OTHER_B")
        (home / "companion.13a").write_text("// EXTERN_A\n// OTHER_B_INDEX\n", encoding="utf8")
        (home / "other/context").write_text("// OTHER_B\n", encoding="utf8")
        (home / "symbols").write_text('{"rules":[{"file_globs":["le[ae]f"], "layer_like_symbols":["extern_a"]}]}', encoding="utf8")

        def run(*args, status=0, data=None):
            p = subprocess.run([exe, *args], cwd=home, input=data, capture_output=True, timeout=20)
            assert p.returncode == status, (p.returncode, status, p.stderr[:150])
            return p.stdout

        def obj(*args, **kw):
            return json.loads(run(*args, **kw))

        # A pipe must preserve the same source bytes as a named file, including CRT end-of-file characters in comments.
        for i, nl in enumerate((b"\n", b"\r\n", b"\r")):
            source = nl.join((b"// \xce\xb2 \x1a comment", b"LAYER W 1", b"LAYER Ref 2", b"R {", b"#DECRYPT",
                              b"DFM ALIGN W Ref VERTICAL INSIDE BY 1", b"OUTSIDE BY 0 EXTEND BY 3 MAXLENGTH 8",
                              b"#ENDCRYPT", b"COPY W", b"}", b""))
            (home / "stream-deck").write_bytes(source)
            tree = obj("--strict", "--ast", "--spans", "-", data=source)
            assert tree == obj("--strict", "--ast", "--spans", "stream-deck")
            block, tail = tree["statements"][-1]["body"]
            assert block["parse_status"] == "plaintext" and block["content"].encode() in source
            assert tail["span"]["start_byte"] == source.index(b"COPY")
            assert tail["span"]["start_offset"] == source.decode().index("COPY")
            flags = ("--validate", "--strict", "--no-includes", "--diagnostics")
            issues = obj(*flags, "-", data=source, status=1)
            assert issues == obj(*flags, "stream-deck", status=1)
            assert [(d["code"], d["start_offset"]) for d in issues] == [
                ("semantic.align.zero_distance", source.decode().index("0 EXTEND"))]
            output = f"stream-output-{i}"
            run("--format", "--output", output, "stream-deck")
            formatted = run("--format", "-", data=source)
            assert formatted == (home / output).read_bytes() == run("--format", "stream-deck")
            assert b"INSIDE BY 1" + nl + b"OUTSIDE BY 0" in formatted
        invalid = b"LAYER M 1\r\n\x1a\r\nLAYER N 2"
        (home / "stream-deck").write_bytes(invalid)
        issues = obj("--diagnostics", "-", data=invalid, status=1)
        assert issues == obj("--diagnostics", "stream-deck", status=1)
        assert len(issues) == 1 and issues[0]["start_offset"] == invalid.index(b"\x1a")

        mode = ("--practical", "--companion", "companion.13a", "--companion", "parts/mid",
                "--companion", "leaf", "--companion", "other/context")
        diags = obj(*mode, "--diagnostics", "--origins", "root.15a")
        assert [d["code"] for d in diags] == ["semantic.reference.companion_candidate", "semantic.reference.external_candidate"]
        assert [d["line"] for d in diags] == [2, 4]
        assert all(d["filename"] == "leaf" and d["include_stack"] == ["root.15a", "parts/mid"] for d in diags)
        report = obj(*mode, "--manifest", "symbols", "--summary", "root.15a")
        assert (report["raw_unresolved"], report["deduped_unresolved"], report["manifest_resolved"],
                report["remaining_unresolved"], report["valid"]) == (3, 2, 1, 1, True)
        no_paths = obj(*mode, "--diagnostics", "root.15a")
        assert not any("filename" in d or "include_stack" in d for d in no_paths)
        assert len(run("--summary", "--files-from", "-", data=b"root.15a\ncompanion.13a\nleaf").splitlines()) == 3
        run("--format", "--output", "formatted", "root.15a")
        before = (home / "formatted").read_bytes()
        run("--format", "--output", "formatted", "leaf", status=2)
        assert before == (home / "formatted").read_bytes()
        assert obj("--validate", "--diagnostics", "absent", status=1)[0]["code"] == "validation.read_error"
        assert obj("--strict", "--validate", "--diagnostics", "-", status=1, data=b"X = (")[0]["severity"] == "error"
        recovered = obj("--fail-on-warnings", "--summary", "-", status=1, data=b"X = (1")
        assert recovered["status"] == 0 and recovered["diagnostics"] == 1
        library = b"TVF FUNCTION RunQ [/* proc BeginQ {} { return 1 } */]\n"
        for use in (b"DFM YS AUTOSTART RunQ ", b"MASK SVDB DIRECTORY OutQ CCI\nERC TVF TagQ RunQ "):
            assert not obj("--validate", "--diagnostics", "-", data=library + use + b"::BeginQ")
            missing, = obj("--validate", "--diagnostics", "-", status=1, data=library + use + b"beginq")
            assert (missing["code"], missing["start_offset"]) == ("semantic.tvf.undefined_procedure", len(library + use))
        opaque = b"TVF FUNCTION OtherQ [/* puts $v */]"
        warning, = obj("--validate", "--diagnostics", "-", data=library + opaque)
        assert (warning["code"], warning["start_offset"]) == ("validation.support.limited_feature", len(library))
        prefix = b"DMACRO PAIR P Q { COPY P }\nLAYER A 1\nLAYER B 2\n"
        inline = b"OUT = DFM DV OVERRIDE CMACRO PAIR A B\n  DVPARAMS B VMIN 0 VMAX 1 SYNC\n  RDB \"results with spaces\""
        formatted = run("--format", "-", data=prefix + inline)
        assert b'"results with spaces"' in formatted
        assert obj("--strict", "-", data=prefix + inline) == obj("--strict", "-", data=formatted)
        bad_call = obj("--validate", "--diagnostics", "-", status=1, data=prefix + b"OUT = DFM DV OVERRIDE CMACRO PAIR A")
        assert [d["code"] for d in bad_call] == ["semantic.macro.argument_count"]
        # The number of paths doubles at each stage, but none are recursive.
        chain = []
        for i in range(36):
            for side in "AB":
                body = "" if i == 35 else f"CMACRO A{i+1}\nCMACRO B{i+1}"
                chain.append(f"DMACRO {side}{i} {{\n{body}\n}}")
        assert obj("--validate", "--diagnostics", "-", data="\n".join(chain).encode()) == []
        cycle = b"DMACRO FIRST { CMACRO SECOND }\nDMACRO SECOND { CMACRO FIRST }"
        recursive = obj("--validate", "--diagnostics", "-", status=1, data=cycle)
        assert [d["code"] for d in recursive] == ["semantic.macro.recursive"] * 2
        def tree(text):
            return obj("--strict", "-", data=text.encode())["statements"]

        for suffix in ("gRoUp", "ATTACH", "CONNECT", "SCONNECT"):
            spec = "Scope::"+suffix
            source = "X = DFM\nREDUNDANT\nVIAS\nCOUNT\n"+spec+"\n>=\n1\n<\n3\nGROUP Actual Rule?\nTail { COPY W }"
            assignment, group, rule = tree(source)
            op = assignment["expression"]
            assert op["operands"][0]["value"] == spec
            assert [(c["op"], c["value"]["value"]) for c in op["constraints"]] == [(">=", 1), ("<", 3)]
            assert (group["members"], rule["name"]) == (["RULE?"], "TAIL")

        def codes(text, invalid=False):
            ds = obj("--validate", "--strict", "--no-includes", "--diagnostics", "-", data=text.encode(), status=int(invalid))
            return [d["code"] for d in ds]

        db = ('DFM DATABASE DIRECTORY NewOutput OVERWRITE REVISIONS\n'
              '[NOCONNECT ALL LAD]\nANNOTATE [Case = "one"]\nANNOTATE ["Case" = ""]')
        dbstmt, = tree(db)
        parent, path, overwrite, revisions, select, note, empty = dbstmt["arguments"]
        assert (parent,path["value"],overwrite,revisions) == ("DIRECTORY","NewOutput","OVERWRITE","REVISIONS")
        assert [v["kind"] for v in select["options"]] == ["NOCONNECT","ALL"]
        assert select["options"][1]["arguments"][0]["kind"] == "LAD"
        assert [(n["name"]["value"],n["value"]["value"]) for n in (note,empty)] == [("Case","one"),("Case","")]
        assert tree(run("--strict","--format","-",data=db.encode()).decode()) == [dbstmt]
        assert codes(db) == [] and not (home / "NewOutput").exists()
        assert codes(db.replace("ALL LAD","CONNECT"),True) == ["semantic.database.selector"]

        grid = ("LAYER W 1\nLAYER Box 2\nX = OFFGRID (W INSIDE EDGE Box) 3 (-1) CENTERS\n"
                "INSIDE OF LAYER Box ABSOLUTE OFFSET (-2) 0 OUTSIDE BY 1 HINT")
        _,_,assign=tree(grid)
        op=assign["expression"]
        assert [m["kind"] for m in op["modifiers"]]==["CENTERS","INSIDE OF LAYER","OFFSET","HINT"]
        assert op["modifiers"][1]["arguments"][0]["name"]=="BOX" and len(op["operands"])==3
        assert codes(grid,True)==["semantic.offgrid.resolution"]
        assert tree(run("--strict","--format","-",data=grid.encode()).decode())[-1]==assign
        (home/"grid-piece").write_text("  UnknownGridMask ABSOLUTE\n")
        (home/"grid-root").write_text("LAYER W 1\nX = OFFGRID W 2 INSIDE OF LAYER\nINCLUDE grid-piece\n")
        ds=obj("--strict","--validate","--diagnostics","--origins","grid-root",status=1)
        issue, = ds
        assert (issue["code"], issue["filename"], issue["include_stack"]) == (
            "semantic.reference.external_candidate", "grid-piece", ["grid-root"])
        assert (issue["line"], issue["col"], issue["end_col"]) == (1, 3, 18)

        header="OFFGRID DIRECTIONAL W INSIDE OF LAYER M"
        (home/"direction-root").write_text(f"LAYER W 1\nLAYER M 2\nR {{\n#IFDEF F\n{header} EDGE\n"
                                           f"#ELSE\n{header}\n#ENDIF\nINCLUDE direction-tail\n}}")
        payload=b"// shared measurement\r\nLEFT 1 (-2) FACE\r\n"
        (home/"direction-tail").write_bytes(payload)
        issue,=obj("--strict","--validate","--diagnostics","--origins","direction-root",status=1)
        assert (issue["code"],issue["filename"],issue["include_stack"])==("semantic.directional_grid.distance","direction-tail",["direction-root"])
        assert (issue["line"],issue["col"],payload[issue["start_offset"]:issue["end_offset"]])==(2,8,b"(-2)")

        payload="// \u03bc\r\n#IFDEF F\r\nTOP 1 0\r\n#ELSE\r\nRIGHT 1 (-2)\r\n#ENDIF\r\n"
        (home/"grid-choice").write_bytes(payload.encode("utf-8"))
        (home/"grid-head").write_text(f"LAYER W 1\nLAYER M 2\nR {{\n{header}\nINCLUDE grid-choice\nBOTTOM 1 0\n}}")
        issue,=obj("--strict","--validate","--diagnostics","--origins","grid-head",status=1)
        assert (issue["code"],issue["filename"],issue["include_stack"],issue["line"],issue["col"],
                issue["start_offset"])==("semantic.directional_grid.distance","grid-choice",["grid-head"],5,9,payload.index("(-2)"))
        source=f"LAYER W 1\nLAYER M 2\nR {{\n{header}\n"+payload+"BOTTOM 1 0\n}"
        formatted=run("--strict","--format","-",data=source.encode()).decode()
        assert "\n#IFDEF F\n" in formatted and "\n#ENDIF\nBOTTOM" in formatted
        assert tree(formatted)==tree(source)

        payload="// \u03bc\r\n[COUNT(M) / AREA()] < 5\r\n"
        (home/"statistic").write_bytes(payload.encode("utf8"))
        (home/"analysis-root").write_text('LAYER W 1\nLAYER M 2\nR {\nDFM ANALYZE W WINDOW 4\nINCLUDE statistic\nCOMMENT "end"\n}')
        d,=obj("--validate","--strict","--diagnostics","--origins","analysis-root",status=1)
        assert (d["code"],d["filename"],d["include_stack"],d["line"],d["col"],d["start_offset"])==(
            "semantic.analyze.measurement_layer","statistic",["analysis-root"],2,8,payload.index("M"))

        payload = '// \u03bc\r\n  b?C "/NoFlags/i"\r\n'
        (home/"members").write_bytes(payload.encode("utf8"))
        (home/"group-root").write_text('GROUP Family A?X\nINCLUDE members\n#USING REGEXP GROUP')
        d,=obj("--validate","--strict","--diagnostics","--origins","group-root",status=1)
        start=payload.index('"')
        assert (d["code"],d["filename"],d["include_stack"],d["line"],d["col"],d["start_offset"],d["end_offset"])==(
            "semantic.group.regex_delimiter","members",["group-root"],2,7,start,start+len('"/NoFlags/i"'))

        ratio = ('LAYER A 1\nLAYER B 2\nCONNECT A B\nCheck {\n'
                 ' T = NET AREA RATIO A OVER B > 1 [AREA(A)/AREA(B)] RDB ONLY Mixed.Output B MAXIMUM 2\n'
                 ' T NOT INSIDE B\n}')
        assignment, result = tree(ratio)[-1]["body"]
        op = assignment["expression"]
        bracket, report = op["modifiers"]
        assert op["operands"][1]["over"] and op["constraints"][0]["op"] == ">"
        assert bracket["type"] == "BracketExpr" and bracket["items"][0]["op"] == "/"
        assert report["only"] and report["destination"]["value"] == "Mixed.Output"
        assert report["fields"][0]["maximum"]["value"] == 2 and result["op"] == "NOT INSIDE"
        assert tree(run("--strict", "--format", "-", data=ratio.encode()).decode()) == tree(ratio)
        assert codes(ratio) == [] and not (home / "Mixed.Output").exists()
        assert codes(ratio.replace("MAXIMUM 2", "MAXIMUM (-1)"), True) == ["semantic.ratio.maximum"]

        rect = ("R {\nX = A NOT RECTANGLE > 1 BY <= 4 MEASURE EXTENTS\n"
                "X ENCLOSE RECTANGLE 2 3 ORTHOGONAL ONLY FIXED\n}")
        selection, enclosure = tree(rect)[0]["body"]
        op = selection["expression"]
        assert (op["op"],op["operands"][0]["name"],op["constraints"][0]["op"]) == ("NOT RECTANGLE","A",">")
        by, extent = op["modifiers"]
        assert by["arguments"][0]["value"]["value"] == 4 and extent["kind"] == "MEASURE EXTENTS"
        assert enclosure["op"] == "ENCLOSE RECTANGLE" and len(enclosure["operands"]) == 3
        assert tree(run("--strict","--format","-",data=rect.encode()).decode()) == tree(rect)
        (home/"rect-root").write_text("LAYER Wire 1\nINCLUDE rect-checks\n", encoding="ascii")
        child = b"Rule { Wire RECTANGLE > 0 BY > 3 ORTHOGONAL ONLY FIXED CORNER (1 - 1) }"
        (home/"rect-checks").write_bytes(child)
        err, = obj("--strict","--validate","--diagnostics","--origins","rect-root",status=1)
        assert (err["code"],err["filename"],err["include_stack"]) == ("semantic.rectangle.length","rect-checks",["rect-root"])
        assert child[err["start_offset"]:err["end_offset"]] == b"(1 - 1)"

        def roundtrip(text):
            result = tree(text)
            assert tree(run("--format", "-", data=text.encode()).decode()) == result
            return result

        path_src = ('LAYER M 1\nCONNECT M\nRule {\nPATHCHK !POWER || GROUND M\n'
                    'PRINT POLYGONS "MiX.trace" BY CELL\nBREAKNAME Top "Core A"(N1 "N 2")\n}')
        pathop = roundtrip(path_src)[-1]["body"][0]
        report, names = pathop["modifiers"]
        assert report["kind"] == "PRINT POLYGONS" and report["arguments"][1]["kind"] == "BY CELL"
        cell = names["arguments"][1]
        assert cell["type"] == "PathBreakCell" and cell["cell"]["value"] == "Core A"
        assert [n["value"] for n in cell["nets"]] == ["N1", "N 2"]
        assert codes(path_src) == [] and not (home/"MiX.trace").exists()
        child = b"X = DFM ARRAY REGION M\r\n VERTICAL ONLY SIZEY < 4 STEPX > 1"
        (home/"array-rule").write_bytes(child)
        (home/"array-root").write_text("LAYER M 1\nINCLUDE array-rule", encoding="ascii")
        issue, = obj("--strict","--validate","--diagnostics","--origins","array-root",status=1)
        assert (issue["code"],issue["filename"],issue["include_stack"]) == ("semantic.array_region.axis","array-rule",["array-root"])
        assert child[issue["start_offset"]:issue["end_offset"]] == b"STEPX > 1"

        spec='DFM SPEC VIA REDUNDANCY COUNT "ViaSet" TARGET V CONNECTIVITY Low _TARGET_ High END CONNECTIVITY\n'
        use='Fault = DFM REDUNDANT VIAS COUNT "viaset" >= 0 < 3\n RDB "MiX.rdb"\n'
        decl,assignment=roundtrip(spec+use)
        via=assignment["expression"]
        assert decl["variant"]=="REDUNDANCY COUNT" and via["op"]=="DFM REDUNDANT VIAS COUNT"
        assert via["operands"]==[{"type":"StringLiteral","value":"viaset"}] and [c["op"] for c in via["constraints"]]==[">=","<"]
        assert via["modifiers"][0]["arguments"][0]["value"]=="MiX.rdb" and codes(spec+use)==[]
        select,=roundtrip('X = DFM NON REDUNDANT VIAS V "Name" FLAT QUANTIFY RGID PRGFS')
        assert select["expression"]["op"]=="DFM NON REDUNDANT VIAS"
        assert [v["kind"] for v in select["expression"]["modifiers"][1]["arguments"]]==["RGID","PRGFS"]
        (home/"via-def").write_text(spec,encoding="ascii")
        (home/"via-use").write_bytes(use.replace("\n","\r\n").encode())
        (home/"via-root").write_text('INCLUDE via-use\nINCLUDE via-def',encoding="ascii")
        issue,=obj("--strict","--validate","--diagnostics","--origins","via-root",status=1)
        assert (issue["code"],issue["filename"],issue["include_stack"])==("semantic.via.spec_order","via-use",["via-root"])
        assert (home/"via-use").read_bytes()[issue["start_offset"]:issue["end_offset"]]==b'"viaset"'
        (home/"via-root").write_text('INCLUDE via-def\nINCLUDE via-use',encoding="ascii")
        assert obj("--strict","--validate","--diagnostics","via-root")==[] and not (home/"MiX.rdb").exists()

        defect = ("LAYER Wire 1\nLAYER Mask 2\nVARIABLE rad 3\nCheck {\n"
                  "X = DFM CRITICAL AREA Wire OPENVIA\nMask\nS 0\nS rad\nOUTPUT\nD (rad - 1)\nCOPY Wire\n}")
        assignment, following = roundtrip(defect)[-1]["body"]
        mode, small, chosen, depth = assignment["expression"]["modifiers"]
        assert mode["kind"] == "OPENVIA" and mode["arguments"][0]["name"] == "MASK"
        assert small["type"] == chosen["type"] == "DefectRadius" and small["output"] is None
        assert chosen["output"]["kind"] == "OUTPUT" and chosen["value"]["name"] == "RAD"
        assert depth["kind"] == "D" and following["op"] == "COPY" and codes(defect) == []
        text_deck = ('LAYER W 1\nLAYER Labels 2\nVARIABLE Lim 2\n'
                     'A = W WITH TEXT ?Pin Labels DEPTH >= Lim CASE SENSITIVE UNIQUE\n'
                     ' INSIDE OF CELL "Ab*"\nB = A NOT WITH TEXT Tag INSIDE W')
        a,b = roundtrip(text_deck)[-2:]
        selection = a["expression"]
        assert [o["kind"] for o in selection["modifiers"]]==["DEPTH","CASE SENSITIVE","UNIQUE","INSIDE OF CELL"]
        assert selection["modifiers"][-1]["arguments"][0]["value"]=="Ab*"
        assert selection["modifiers"][0]["arguments"][0]["value"]["name"]=="LIM"
        assert b["expression"]["op"]=="INSIDE" and b["expression"]["left"]["op"]=="NOT WITH TEXT" and codes(text_deck)==[]
        (home/"text-root").write_bytes(b"LAYER Wire 1\nINCLUDE text-checks")
        child = b'A = Wire NOT WITH TEXT "abc"\r\n UNIQUE'
        (home/"text-checks").write_bytes(child)
        err, = obj("--strict","--validate","--diagnostics","--origins","text-root",status=1)
        assert (err["code"],err["filename"],err["include_stack"])==("semantic.text_filter.unique","text-checks",["text-root"])
        assert err["start_offset"]==child.index(b"UNIQUE") and err["end_offset"]==len(child)
        (home/"defect-root").write_bytes(b"LAYER Wire 1\nINCLUDE defect-model\n")
        child = b"A = DFM CRITICAL AREA SHORT Wire S 1 OUTPUT\r\n S 2\r\n OUTPUT"
        (home/"defect-model").write_bytes(child)
        err, = obj("--strict","--validate","--diagnostics","--origins","defect-root",status=1)
        assert (err["code"],err["filename"],err["include_stack"]) == ("semantic.critical_area.output","defect-model",["defect-root"])
        assert err["start_offset"] == child.rindex(b"OUTPUT") and child[err["start_offset"]:err["end_offset"]] == b"OUTPUT"

        body = '[\n PROPERTY aa bb // keep separation\n if (aa) { f("]"); }\n]'
        trace = ('TRACE PROPERTY Dev(Mode) src(w) "lay name"(Width) 0 (below) lim (above) ABSOLUTE '
                 'CELL LIST Cells SCALE 1 UNITS "m V"\nTRACE PROPERTY Other '+body+'\nTRACE PROPERTY NO')
        comparison,program,disabled = roundtrip(trace)
        fields = comparison["args"]
        assert comparison["device"]=="Dev(Mode)" and disabled["selector"] is None
        assert comparison["selector"]["component_subtype"]["name"]=="Mode"
        assert codes(trace+'\nLVS CELL LIST Cells "Unit"')==[]
        assert codes(trace,True)==["semantic.trace_property.cell_list"]
        conflicting = "LVS CELL LIST SetA U\nTRACE PROPERTY Dev(K) p(w) q 4 CELL LIST SetA\n"
        assert codes(conflicting+'TRACE PROPERTY dev(k) P(W) result 2 CELL LIST seta',True)==["semantic.trace_property.duplicate_rule"]
        assert codes(conflicting+'TRACE PROPERTY Dev(Other) [ value ]',True)==["semantic.trace_property.mixed_program"]
        assert codes(conflicting+'TRACE PROPERTY NO\nTRACE PROPERTY Dev(Other) [ value ]')==[]
        macro = 'DMACRO AddTrace D P { TRACE PROPERTY D P result }\n'
        assert codes(macro+'CMACRO AddTrace "Dev" Width\nTRACE PROPERTY dev WIDTH other',True)==["semantic.trace_property.duplicate_rule"]
        scale = 'DMACRO Scaled F U { TRACE PROPERTY Part src dst SCALE F UNITS U }\n'
        assert codes(scale+'CMACRO Scaled 2 "nm"')==[]
        assert codes(scale+'CMACRO Scaled (MAX(1,2)) "nm"')==[]
        assert codes(scale+'CMACRO Scaled (1 / 0) "nm"',True)==["semantic.numeric.domain"]
        assert codes('VARIABLE Val 2\n'+scale+'CMACRO Scaled (Val * 2) "nm"',True)==["semantic.macro.numeric_variable"]
        forwarded='DMACRO Wrap N { CMACRO Scaled (1/N) "nm" }\n'
        assert codes(scale+forwarded+'CMACRO Wrap (3-3)',True)==["semantic.numeric.domain"]
        err, = obj("--validate","--strict","--no-includes","--diagnostics","-",
                   data=(scale+'CMACRO Scaled 2 missingUnits').encode(), status=1)
        assert (err["code"],err["start_offset"],err["end_offset"])==("semantic.trace_property.units",len(scale)+16,len(scale)+28)
        opaque='[\n inner([x])\n TRACE PROPERTY Shadow src dst\n TRACE PROPERTY Shadow src dst\n]'
        macro,actual=roundtrip('DMACRO Test {\nTRACE PROPERTY Real(S) '+opaque+'\n}\nTRACE PROPERTY Shadow src dst')
        assert macro["body"][0]["args"][0]["value"]==opaque and actual["device"]=="Shadow"
        assert [f["parameter"]["name"] for f in fields[:4]]==["w","Width","below","above"]
        assert fields[1]["value"]["value"]=="lay name" and fields[-1]["value"]["value"]=="m V"
        assert program["args"][0]["value"]==body
        (home/"trace-root").write_text("INCLUDE trace-child\n",encoding="ascii")
        child = b"TRACE PROPERTY DevA src dst SCALE 2 UNITS bareName"
        (home/"trace-child").write_bytes(child)
        err, = obj("--strict","--validate","--diagnostics","--origins","trace-root",status=1)
        assert (err["code"],err["filename"],err["include_stack"])==("semantic.trace_property.units","trace-child",["trace-root"])
        assert child[err["start_offset"]:err["end_offset"]]==b"bareName"
        (home/"trace-root").write_bytes(b"TRACE PROPERTY Part a(x) b\nINCLUDE trace-child\n")
        child=b'TRACE PROPERTY part "A"(X) other'
        (home/"trace-child").write_bytes(child)
        err, = obj("--strict","--validate","--diagnostics","--origins","trace-root",status=1)
        assert (err["code"],err["filename"],err["include_stack"])==("semantic.trace_property.duplicate_rule","trace-child",["trace-root"])
        assert child[err["start_offset"]:err["end_offset"]]==b'"A"(X)'

        def_rows = ("LAYER Feat 7\nCheckOutput { DFM RDB DEF data.def Feat\n"
                    "LAYERMAP Outer NET:VIA_CUT:013 Feat\nNETPROPERTYNAME label\n"
                    "DIEAREA (-1.5 *) (* +2)\n}")
        op, = roundtrip(def_rows)[1]["body"]
        dest, row, prop, area = op["modifiers"]
        assert (dest["value"], row["object_type"], row["mask"]["text"], row["layer"]["name"]) == (
            "data.def", "NET:VIA_CUT", "013", "FEAT")
        assert area["arguments"][0]["y"]["text"] == "*" and codes(def_rows) == []
        assert sorted(codes(def_rows.replace("NETPROPERTYNAME label", "NETMODE NETS"), True)) == [
            "semantic.rdb.def_example_spelling", "semantic.rdb.def_net_property"]
        bad = def_rows.replace(":013", ":1.5").replace("DIEAREA (-1.5 *) (* +2)", "COPY Feat")
        broken, following = obj("--ast", "-", data=bad.encode())["statements"][1]["body"]
        assert broken["type"] == "ErrorNode" and following["op"] == "COPY"

        for op in ("AND", "OR", "INSIDE", "NOT INSIDE"):
            assert roundtrip(f"X = (A\n {op} B)\nNEXT = B") == tree(f"X = (A {op} B)\nNEXT = B")
        for head in ("NOT INSIDE", "NOT INSIDE EDGE", "NOT WITH EDGE", "NOT TOUCH OUTSIDE EDGE", "OR EDGE"):
            wrapped = head.replace(" ", "\r\n // comment\r\n ")
            x, nxt = roundtrip("X = " + wrapped + " A B\nNEXT = A")
            expr = x["expression"]
            assert (expr["op"], expr["left"]["name"], expr["right"]["name"], nxt["name"]) == (head, "A", "B", "NEXT")
        for following in ("EDGE = A", "EDGE:SECOND { COPY A }"):
            x, independent = roundtrip("X = A OR\n" + following)
            assert x["expression"]["type"] == "UnaryOp" and independent["name"] == following.split()[0]
        source = b"X = NOT INSIDE A\nNEXT = B"
        run("--strict", "-", data=source, status=1)
        error, nxt = obj("--ast", "-", data=source)["statements"]
        assert "Expected a layer operand in NOT INSIDE" in error["message"] and nxt["name"] == "NEXT"
        for op in ("NOT CUT", "NOT ENCLOSE", "NOT INTERACT"):
            x, = roundtrip(f"X = A {op} EDGE")
            assert x["expression"]["op"] == op and x["expression"]["right"]["name"] == "EDGE"
        assert roundtrip("X = A OR INSIDE EDGE B C") == tree("X = A OR (INSIDE EDGE B C)")
        block, = roundtrip("R {\n EXT A < 2 ABUT < 3 SINGULAR REGION EXTENTS\n A NOT INSIDE B\n}")
        measure, select = block["body"]
        assert measure["modifiers"] == ["ABUT<3", "SINGULAR", "REGION EXTENTS"]
        assert (select["op"], select["left"]["name"], select["right"]["name"]) == ("NOT INSIDE", "A", "B")
        block, = roundtrip("R {\n X = A INTERACT B > 1 BY NET\n C NOT INSIDE B\n}")
        assign, select = block["body"]
        assert len(assign["expression"]["modifiers"]) == 1 and select["left"]["name"] == "C"
        text, precision, layout, database, variable, exclude = roundtrip("TEXT DEPTH PRIMARY\n\nPRECISION 100\nLAYOUT\n PRECISION 200\n"
            "DRC RESULTS DATABASE\n PRECISION 2 400\nVARIABLE SCALE_X 1\nEXCLUDE SKEW A B")
        assert [n["arguments"] for n in (text, precision, layout, database)] == [[], [100], [200], [2,400]]
        assert len(variable["values"]) == 1 and exclude["keywords"] == ["EXCLUDE", "SKEW"]
        block, = roundtrip("R { X = (EXT A < 2 OPPOSITE) OR EDGE\n (EXT B < 1 OPPOSITE)\n COPY X }")
        assign, following = block["body"]
        assert assign["expression"]["right"]["op"] == "EXT" and following["op"] == "COPY"
        block, = roundtrip("R {\n A NOT INTERACT B SINGULAR ALSO\n (A OR B) NOT ENCLOSE RECTANGLE 2 3 ORTHOGONAL ONLY\n (A CONVEX EDGE == 1)\n}")
        select, rect, corner = block["body"]
        assert select["modifiers"] == ["SINGULAR", "ALSO"] and [f["kind"] for f in rect["modifiers"]] == ["ORTHOGONAL ONLY"]
        assert [c["op"] for c in corner["constraints"]] == ["=="] and corner["modifiers"] == []
        for arg in ("./Mixed/Layers", "${ROOT}/layers", "LAYOUT/folder"):
            directory, following = roundtrip("LAYER DIRECTORY\n " + arg + "\nLAYER NEXT 2")
            assert directory["arguments"] == [arg] and following["name"] == "NEXT"
        assert codes('LAYER DIRECTORY "one" "two"', True) == ["semantic.directive.argument_shape"]
        assert codes('LAYER DIRECTORY ""', True) == ["semantic.directive.invalid_value"]
        with patch.dict("os.environ", {"svrf_test_units": " 1000 "}):
            for value in ("+1", "1.5", "2\n1000", "${svrf_test_units} 2", "$svrf_test_units", "svrf_test_units"):
                assert codes("PRECISION " + value) == []
                assert roundtrip("PRECISION " + value)[0]["keywords"] == ["PRECISION"]
        for tail, why in (("0", "invalid_value"), ("-1", "invalid_value"), ("1 2.5", "invalid_value"), ("1 2 3", "argument_shape")):
            assert codes("PRECISION " + tail, True) == ["semantic.directive." + why]
        layers = "LAYER A 1\nLAYER B 2\nVARIABLE DIST 1\n"
        grow = "X = DRC EXECUTE LUP_GROW A B D DIST\n WELL_STEP 0.1 RX1 DIST*2 RY1 1"
        for last, keys in (("DRCGRID 0.01", ["DRCGRID"]), ("RX2 1 RY2 2\n DRCGRID 0.01", ["RX2", "RY2", "DRCGRID"])):
            source = layers + grow + "\n" + last + "\nNEXT = A"
            op = roundtrip(source)[-2]["expression"]
            assert [item["name"] for item in op["operands"]] == ["A", "B"]
            assert [m[0] for m in op["modifiers"]] == ["D", "WELL_STEP", "RX1", "RY1", *keys]
            assert codes(source) == []
        assert codes(layers + "VARIABLE DRCGRID 1\n" + grow) == []
        assert codes(layers + grow, True) == ["semantic.drc.missing_modifier"]
        assert codes(layers + grow + " DRCGRID 0", True) == ["semantic.drc.geometry_value"]
        assert codes(layers + grow + " DRCGRID UNKNOWN", True) == ["semantic.reference.scalar_undefined"]
        for bad in ("", " D 1 RX1 2", " D 1 WELL_STEP 1 RX1 1 RY1 1 RX2 1"):
            source = "X = DRC EXECUTE LUP_GROW A B" + bad + "\nNEXT = A"
            run("--strict", "--ast", "-", data=source.encode(), status=1)
            assert obj("--ast", "-", data=source.encode())["statements"][-1]["name"] == "NEXT"

        report, rule = roundtrip('DFM PATTERN MATCH REPORT\n"LAYER"\n"DRC"\nR { DFM SELECT BY NET A B }')
        assert report["arguments"] == ["LAYER", "DRC"] and rule["body"][0]["op"] == "DFM SELECT BY NET"
        assert not codes("LVS REPORT TRIVIAL PORTS YES\nLVS REPORT UNITS NO")
        assert codes("DFM PATTERN MATCH REPORT A\nNEXT = 2", True) == ["semantic.directive.missing_argument"]
        source = ('LAYER A:Count 1\nR {\nDFM\n PATTERN MATCH\n REPORT A:Count\n'
                  ' ${OUT}/MiXeD.csv\n FIXED_PROP_VALUES\n}')
        report, = roundtrip(source)[-1]["body"]
        assert report["type"] == "Directive" and report["arguments"] == ["A:COUNT", "${OUT}/MiXeD.csv", "FIXED_PROP_VALUES"]
        assert not codes(source)
        assert not codes('DMACRO Delegate Marker { DFM PATTERN MATCH REPORT Marker "out" }')
        assert codes('DFM PATTERN MATCH REPORT Count "out"', True) == ["semantic.dfm.report_scope"]
        assert codes('R { DFM PATTERN MATCH REPORT Absent "out" }', True) == ["semantic.dfm.unknown_count_layer"]
        assert codes('LAYER Count 1\nR { DFM PATTERN MATCH REPORT Count\n COPY Count }', True) == ["semantic.directive.missing_argument"]
        source = ('LIB = DFM PATTERN IMPORT PMDB "Mixed.pmdb" INVALID_PATTERNS WARNING\n'
                  'LAYER BASE 1\nDFM SPEC PATTERN MATCH LAYER_MAP M\n MAP [ 001 (BASE) "Implicit" (3) ]\n'
                  'OUT = DFM PATTERN MATCH UNMERGED LIB DRAWN_MARKER("Mixed") LAYER_MAP_SPEC M\n'
                  ' TRAITS [MATCH_ID] PROPERTIES ["Key A"] MAG 2')
        imported, _, spec, selected = roundtrip(source)
        assert imported["expression"]["modifiers"][0]["arguments"][0]["value"] == "Mixed.pmdb" and not codes(source)
        rows = spec["body"][0]["arguments"][0]["items"]
        assert rows[0]["pattern"]["value"] == "001" and rows[1]["layout"]["value"] == 3
        assert selected["expression"]["modifiers"][0]["arguments"][0]["value"] == "Mixed"
        assert codes('LAYER M 1\nX = DFM PATTERN MATCH UNMERGED M BBOX_MARKER LAYER_MAP_SPEC M', True) == ["semantic.dfm.unknown_pattern_map"]
        assert codes('DFM SPEC PATTERN MATCH LAYER_MAP M MAP ["Absent"]', True) == ["semantic.dfm.unknown_layout_layer"]
        for bad in ('DFM SPEC PATTERN MATCH LAYER_MAP M MAP ["x" (BASE)',
                    'X = DFM PATTERN MATCH UNMERGED M MATCHED_MARKER(3',
                    'X = DFM PATTERN MATCH UNMERGED M BBOX_MARKER TRAITS [BAD]'):
            data = (bad + "\nNEXT = BASE").encode()
            run("--strict", "--ast", "-", data=data, status=1)
            error, following = obj("--ast", "-", data=data)["statements"]
            assert error["type"] == "ErrorNode" and following["name"] == "NEXT"
        assert codes("LVS REPORT UNITS UNKNOWN_OPTION", True) == ["semantic.directive.invalid_value"]
        assert tree("X = NET INTERACT A B > 1") == roundtrip("X = A NET INTERACT B > 1")
        assert codes("LAYER A 1\nR { A NET INTERACT ABSENT > 1 }", True) == ["semantic.reference.undefined"]
        for head in ("NET", "NOT NET"):
            names = 'Mix?Tap??0 "AND" ?low? LVS_POWER_NAME'
            assert tree(f"X = {head} (A OR B) {names}") == roundtrip(f"X = (A OR B) {head} {names}")
            sel, = tree(f"X = A {head} {names}")
            assert [v["value"] for v in sel["expression"]["operands"][1:]] == ["Mix?Tap??0", "AND", "?low?", "LVS_POWER_NAME"]
            assert codes(f"LAYER A 1\nX = A {head} {names}") == []
            assert codes(f"LAYER A 1\nX = A {head}\nAFTER = A", True) == ["semantic.drc.missing_operand"]
        for source, code in ((b"", "empty_input"), (b" \r\n", "empty_input"), (b"// header\n /* notes */\n", "no_statements")):
            diag, = obj("--validate", "--diagnostics", "-", data=source, status=1)
            assert diag["code"] == "validation." + code
            assert [diag[k] for k in ("line", "col", "end_line", "end_col", "start_offset", "end_offset")] == [1, 1, 1, 1, 0, 0]
        source = "X = (A OR B) NOT NET Rail AND C"
        node = obj("--strict", "--spans", "--ast", "-", data=source.encode())["statements"][0]["expression"]["left"]
        for value, expected in ((node, "(A OR B) NOT NET Rail"), (node["operands"][0], "(A OR B)"), (node["operands"][1], "Rail")):
            span = value["span"]
            assert source[span["start_offset"]:span["end_offset"]] == expected
        e, = roundtrip("X = EXPAND TEXT ? MARKERS BY 2*STEP\nPRIMARY ONLY CASE SENSITIVE")
        assert e["expression"]["operands"][0]["value"] == "?" and e["expression"]["modifiers"][0][1]["op"] == "*"
        d, = roundtrip('DFM SPEC VIA REDUNDANCY COUNT "ABC" TARGET V CONNECTIVITY [ A _TARGET1_ ] [ _TARGET2_ B ] END CONNECTIVITY')
        assert d["variant"] == "REDUNDANCY COUNT" and d["body"][-1]["keywords"] == ["END", "CONNECTIVITY"]
        block, = roundtrip('R {\nX = DFM COPY A\nB\n(C AND D)\n(ANGLE E == 0) NOT TOUCH EDGE F\nDFM RDB X "out.rdb"\n}')
        assignment, edge, rdb = block["body"]
        assert len(assignment["expression"]["operands"]) == 3 and edge["op"] == "NOT TOUCH EDGE" and rdb["op"] == "DFM RDB"
        x, snap = roundtrip("X = DFM COPY A B REGION UNMERGED\nSNAP BY 0.5 CELL LIST MiX\nSNAP A 2")
        region, cells = x["expression"]["modifiers"]
        assert ([f["kind"] for f in region["arguments"]], cells["kind"], cells["arguments"][0]["value"], snap["op"]) == (
            ["UNMERGED","SNAP BY"],"CELL LIST","MiX","SNAP")
        assert region["arguments"][1]["arguments"][0]["value"]==0.5
        assert codes("LAYER A 1\nX = DFM COPY A OUTER UID", True) == ["semantic.dfm_copy.option"]
        assert rdb["operands"][0]["name"] == "X" and rdb["modifiers"][0] == {"type":"RdbDestination","kind":"FILE","value":"out.rdb"}
        assert codes('R { DFM RDB Missing "out.rdb" }', True) == ["semantic.reference.undefined"]
        ascii_file = ('R { DFM RDB ASCII OUTPUT FILE "Result" TOP FORMAT SPECS\n'
                      'DBU FORMAT [ // header\n INCLUDE missing\n# text %(X) |\n] A ;\n'
                      'FORMAT FILE "Unread.fmt" ; END FORMAT SPECS\n}')
        block, = roundtrip(ascii_file)
        spec, trailer = block["body"][0]["operands"]
        assert spec["template"]["value"] == "[ // header\n INCLUDE missing\n# text %(X) |\n]"
        assert spec["dbu"] and trailer["layers"] == [] and trailer["template"]["kind"] == "FILE"
        (home / "ascii-layer").write_bytes(b"LAYER A 1\n")
        (home / "ascii-deck").write_bytes((ascii_file + "\nINCLUDE ascii-layer").encode())
        assert obj("--validate", "--strict", "--diagnostics", "ascii-deck") == []
        assert not (home / "Result").exists()
        raw_format = '[ // header\r\n  # \u03bb \U0001f9ed | %(Value)\r\n\t]'
        utf = 'LAYER A 1\r\nR { DFM RDB ASCII OUTPUT FILE "\u03bb.txt" FORMAT SPECS FORMAT ' + raw_format + ' A ; END FORMAT SPECS }'
        (home / "ascii-utf").write_bytes(utf.encode())
        tree_with_spans = obj("--strict", "--ast", "--spans", "ascii-utf")
        tmpl = tree_with_spans["statements"][1]["body"][0]["operands"][0]["template"]
        span = tmpl["span"]
        assert utf[span["start_offset"]:span["end_offset"]] == tmpl["value"] == raw_format
        run("--format", "--output", "ascii-formatted", "ascii-utf")
        assert raw_format.encode() in (home / "ascii-formatted").read_bytes()
        (home / "ascii-truncated").write_bytes(b'R { DFM RDB ASCII OUTPUT FILE out FORMAT SPECS FORMAT [\r\n# no close\r\n}')
        (home / "ascii-parent").write_bytes(b"INCLUDE ascii-truncated\r\n")
        d, = obj("--validate", "--strict", "--diagnostics", "--origins", "ascii-parent", status=1)
        assert d["code"] == "validation.lexer_error" and d["filename"] == "ascii-truncated"
        assert d["start_offset"] == (home / "ascii-truncated").read_bytes().index(b"[") and d["end_offset"] == d["start_offset"]+1

        (home / "mode-top.17a").write_bytes(b"LAYER TOP 1\r\nCONNECT TOP\r\nINCLUDE mode-use\r\n"
                                           b"DRC INCREMENTAL CONNECT YES\r\nLAYOUT SYSTEM GDSII\r\n")
        (home / "mode-use").write_bytes(b"// child\r\nLABEL ORDER TOP\r\n")
        d, = obj("--validate", "--diagnostics", "--origins", "mode-top.17a", status=1)
        assert (d["code"], d["filename"], d["include_stack"]) == ("semantic.connect.incremental_conflict", "mode-use", ["mode-top.17a"])
        assert (d["line"], d["col"], d["start_offset"], d["end_offset"]) == (2, 1, 10, 25)
        (home / "label-top.19a").write_bytes(b"LAYER TOP 1\r\nCONNECT TOP\r\nLABEL ORDER TOP\r\nINCLUDE label-list\r\n")
        (home / "label-list").write_bytes(b'// comments\r\n  "Bus A"\r\n')
        d, = obj("--validate", "--diagnostics", "--origins", "label-top.19a", status=1)
        assert (d["code"], d["filename"], d["include_stack"]) == ("semantic.connect.label_not_connected", "label-list", ["label-top.19a"])
        assert (d["line"], d["col"], d["start_offset"], d["end_offset"]) == (2, 3, 15, 22)
        (home / "guard-decls").write_bytes(b"#IFDEF F\r\nLAYER WIRE 17\r\n#ENDIF\r\n")
        (home / "guard-top").write_bytes(b"INCLUDE guard-decls\r\nINCLUDE guard-use\r\n")
        for test, expected in ((b"#IFDEF F", None), (b"#IFNDEF F", "semantic.reference.unavailable_branch")):
            body = b"#IFDEF G\r\n" + test + b"\r\nR { COPY WIRE }\r\n#ENDIF\r\n#ENDIF\r\n"
            (home / "guard-use").write_bytes(body)
            for strict in (False, True):
                flags = ("--strict",) if strict else ()
                ds = obj("--validate", *flags, "--diagnostics", "--origins", "guard-top", status=int(strict and bool(expected)))
                assert [d["code"] for d in ds] == ([expected] if expected else [])
                if ds:
                    d, = ds
                    assert (d["filename"], d["include_stack"], d["line"], d["col"]) == ("guard-use", ["guard-top"], 3, 10)
                    assert (d["start_offset"], d["end_offset"]) == (body.index(b"WIRE"), body.index(b"WIRE")+4)
        assert codes("LAYER A 1\n" + ascii_file + "\n" + ascii_file.replace("R {", "S {"), True) == ["semantic.rdb.duplicate_output"]
        assert not codes('LAYER A 1\nR { DFM RDB A NULL ANNOTATE [ key = "literal" ] }')
        assert codes('LAYER A 1\nR { DFM RDB A "out" MAXIMUM 0 }', True) == ["semantic.rdb.maximum"]
        assert codes('LAYER A 1\nR { DFM RDB A "out" TRANSITION }', True) == ["semantic.rdb.layer_count"]
        assert codes('LAYER A 1\nX = DFM RDB A "out"', True) == ["semantic.rdb.scope"]
        layout = ('DFM DEFAULTS RDB GDS FILE "g.db"\nLAYER A 1\nR {\n#IFDEF Mode\n DFM RDB GDS DEFAULT\n#ELSE\n DFM RDB OASIS "binary"\n#ENDIF\n'
                  '#IFNDEF Variant\n A 4 2\n#ENDIF\n A 7 0\n NOEMPTYDB\n COPY A\n}')
        op, following = roundtrip(layout)[-1]["body"]
        assert op["modifiers"][0]["type"] == "RdbLayoutChoice" and len(op["operands"]) == 2 and following["op"] == "COPY"
        assert op["operands"][0]["then_body"][0]["datatype"]["value"] == 2 and not codes(layout)
        assert not codes('LAYER A 1\nDFM DEFAULTS RDB FILE "file"\nR { DFM RDB A }')
        assert codes('LAYER A 1\nDFM DEFAULTS RDB FILE "file"\nDFM DEFAULTS RDB NOFILE\nR { DFM RDB A }', True) == ["semantic.rdb.missing_destination"]
        mixed = 'LAYER A 1\n#IFDEF F\nDFM DEFAULTS RDB FILE NULL\n#ELSE\nDFM DEFAULTS RDB FILE "NULL"\n#ENDIF\n'
        assert codes(mixed + 'R { DFM RDB A NOEMPTY }', True) == ["semantic.rdb.conditional_option"]
        assert not codes(mixed + 'R { DFM RDB A COMMENT "note" }')
        assert not codes('DFM DEFAULTS RDB FILE NULL\nDMACRO Write Arg { DFM RDB Arg NOEMPTY }')
        for newline in ("\n", "\r\n"):
            for tail in ('NULL ANNOTATE [', 'file ANNOTATE [ "Key" = "Value"'):
                fragment = "DFM RDB A " + tail
                source = newline.join(("R {", " " + fragment, "", " Next = A", " COPY Next", "}"))
                (home / "recovery").write_bytes(source.encode())
                ds = obj("--validate", "--no-includes", "--diagnostics", "recovery", status=1)
                recovered, = (d for d in ds if d["code"] == "semantic.error_node")
                assert source[recovered["start_offset"]:recovered["end_offset"]] == fragment
                assert (recovered["line"], recovered["end_line"]) == (2, 2)
        branch, directive = roundtrip('#IFDEF ENABLE\nX = DFM FILL WRAP A B output "One name" "Two" NEXT = A\n'
                                      '#ELSE\nX = DFM FILL WRAP A OUTPUT "MiXeD"\n#ENDIF\nOUTPUT "standalone"')
        wrapped, following = branch["then_body"]
        assert [n["name"] for n in wrapped["expression"]["operands"]] == ["A", "B"]
        assert wrapped["expression"]["modifiers"] == ["OUTPUT", "One name", "Two"] and following["name"] == "NEXT"
        assert branch["else_body"][0]["expression"]["modifiers"] == ["OUTPUT", "MiXeD"] and directive["keywords"] == ["OUTPUT"]
        wrapped, separate = roundtrip('X = DFM FILL WRAP A\nOUTPUT "outside"')
        assert not wrapped["expression"]["modifiers"] and separate["keywords"] == ["OUTPUT"]
        assert codes('LAYER A 1\nX = DFM FILL WRAP A OUTPUT "unknown name"') == []
        assign, = roundtrip('X = DFM DP MASK0 A (OPPOSITE 0) B (ANCHOR "a b")')
        assert [v.get("name", v.get("text")) for v in assign["expression"]["operands"]] == ["A", "(OPPOSITE 0)", "B", '(ANCHOR "a b")']
        block, = roundtrip('R {\nNET AREA RATIO A B > 1 ACCUMULATE M\n#IFDEF F\nEXTRA\n#ENDIF\n'
                           '[ AREA(A) ] RDB "a b.rdb"\n#IFNDEF H\nTAIL\n#ENDIF\nLAST BY LAYER\n'
                           '#IFDEF OTHER\nCOPY C\n#ENDIF\n}')
        ratio, other = block["body"]
        assert ratio["modifiers"][-4]["then_body"][0]["text"] == "EXTRA"
        assert ratio["modifiers"][-3]["text"] == '[ AREA(A) ] RDB "a b.rdb"'
        assert ratio["modifiers"][-1]["text"] == "LAST BY LAYER" and other["then_body"][0]["op"] == "COPY"
        device_macro = "DMACRO P {\n<A> <B> [PROPERTY V\n#IFDEF F\n, W\n#ENDIF\nHIDDEN PROPERTY X,Y\n#DECRYPT\nopaque\n#ENDCRYPT\n"
        macro, = roundtrip(device_macro + "]\n}")
        aux, prop = macro["body"]
        assert aux["layers"] == ["A", "B"] and prop["properties"] == ["V"]
        assert prop["body"][0]["then_body"][0]["properties"] == ["W"] and prop["body"][1]["properties"] == ["X", "Y"]
        damaged = (device_macro + "}\nLAYER NEXT 1").encode()
        macro, following = obj("--ast", "-", data=damaged)["statements"]
        assert macro["body"][1]["body"][-1]["parse_status"] == "opaque" and following["name"] == "NEXT"
        assert [d["code"] for d in obj("--strict", "--diagnostics", "-", data=damaged, status=1)] == ["parser.property.unterminated"]

        literal = "#!tvf\r\n# comment\r\n::tvf::VERBATIM {LAYER A 1}; tvf::VERBATIM {\r\nR { COPY A }\r\n}\r\n"
        (home / "literal").write_bytes(literal.encode())
        script, = obj("--strict", "literal")["statements"]
        assert (script["parse_status"], script["content"], [v["name"] for v in script["body"]]) == ("literal", literal, ["A", "R"])
        run("--format", "--output", "literal.printed", "literal")
        assert (home / "literal.printed").read_bytes() == literal.encode()
        assert codes(literal) == []
        for tail, code in (("set x 1\ntvf::VERBATIM {LAYER B 2}", "parser.tvf.opaque_tcl"),
                           ("tvf::VERBATIM {LAYER B 2} extra", "parser.tvf.opaque_tcl"),
                           ("tvf::VERBATIM {\n// {\n}", "parser.tvf.unterminated_verbatim")):
            src = (literal + tail).encode()
            (home / "mixed").write_bytes(src)
            script, = obj("--ast", "mixed")["statements"]
            assert script["parse_status"] == "partial" and len(script["body"]) == 2
            diag, = obj("--strict", "--diagnostics", "mixed", status=1)
            assert (diag["code"], diag["start_offset"], diag["end_offset"]) == (code, len(literal), len(literal)+1)
        (home / "literal_fragment").write_text("LAYER REAL 1\n", encoding="utf8")
        (home / "wrapped").write_text("#!tvf\n#INCLUDE missing_before\ntvf::VERBATIM {\nINCLUDE literal_fragment\n}\n"
                                      "set x {\nINCLUDE missing_after\n}\n", encoding="utf8")
        diags = obj("--validate", "--diagnostics", "wrapped", status=1)
        assert sorted(d["code"] for d in diags) == ["parser.tvf.opaque_tcl", "semantic.tvf.incomplete"]

        maps = tree("LAYER MAP >=6 <=8 DATATYPE <4 92\nLAYER MAP 5 TEXTTYPE 2 90 7")
        assert [c["op"] for c in maps[0]["gds_num"]] == [">=", "<="]
        assert (maps[1]["internal_num"], maps[1]["target_texttype"]) == (90, 7)
        base = "LAYER MET 1\nLAYER LABELS 2\n"
        for long, short, args in (("INTERNAL", "INT", "MET"), ("EXTERNAL", "EXT", "MET"), ("ENCLOSURE", "ENC", "MET LABELS")):
            assert tree(base + f"R {{ {long} {args} < 1 }}")[-1]["body"][0]["op"] == short
            assert codes(base + f"R {{ {long} {args} }}", True) == ["semantic.drc.missing_constraint"]
        script = b'[/*\r\nINCLUDE absent\r\nputs "[ok]"\r\n*/]'
        (home / "script").write_bytes(b"TVF FUNCTION EDGE Demo " + script + b"\nINCLUDE leaf")
        assert not any("include" in d["code"] for d in obj("--validate", "--diagnostics", "script"))
        assert obj("--strict", "script")["statements"][0]["arguments"] == ["EDGE", "Demo", script.decode()]
        run("--format", "--output", "script.formatted", "script")
        assert script in (home / "script.formatted").read_bytes()
        device = base + 'DEVICE T MET MET(G) (S D) BY SHAPE\nTEXT MODEL LAYER LABELS TEXT PROPERTY LAYER LABELS MET SIGNATURE ? MET LABELS'
        n = tree(device)[-1]
        assert n["pins"] == [["MET", "G"]] and n["swap_lists"] == [["S", "D"]] and n["connection_mode"] == "SHAPE"
        assert n["text_model_layer"] == "LABELS" and n["text_property_layers"] == ["LABELS", "MET"] and n["signature"] == [None, ["MET", "LABELS"]]
        assert codes(device) == []
        cap = base + "DEV C(Plate) MET MET LABELS [6.760e-2 0]"
        values = tree(cap)[-1]["property_specification"]["values"]
        assert [v["value"] for v in values] == [0.0676, 0]
        assert codes(cap.replace("C(Plate)", "R(Film)"), True) == ["semantic.device.parameter_count"]
        program = ('DEVICE R MET MET LABELS [PROPERTY A\nIF (A > 0) A=1 ELSE A=2\n]\n'
                   '<LABELS> [SELECT MET\nPROPERTY B\nB=AREA (MET)]')
        n = tree(base + program)[-1]
        assert n["property_specification"]["body"][0]["else_body"][0]["name"] == "A"
        assert n["annotation_layers"][0]["name"] == "LABELS"
        assert n["annotation_program"]["controls"][0]["type"] == "DeviceSelect"
        assert codes(base + program) == []
        assert codes("#DEFINE A 1\n#UNDEFINE A\n#DEFINE A 2") == []
        assert codes("#DEFINE A 1\n#DEFINE A 2\n#IFNDEF A 2\nCOPY Missing\n#ENDIF") == []
        pre = "#USING KEYWORD FMACRO\nDMACRO P X Y { X OR Y }\n" + base
        for call in ("CMACRO P MET LABELS", "FMACRO P(MET LABELS)"):
            assert codes(pre + "OUT = " + call + " OR MET") == []
            assert tree(pre + "OUT = " + call)[-1]["expression"]["name"] == "P"
        for call in ("CMACRO\n P\n MET\n LABELS", "FMACRO\n P\n (MET\n LABELS)"):
            deck = pre + "OUT = " + call + " OR MET\nKeep { COPY MET }"
            statements = tree(deck)
            assert statements[-1]["name"] == "KEEP"
            assert len(statements[-2]["expression"]["left"]["arguments"]) == 2
            assert codes(deck) == []
        density = base + "DMACRO GridOptions Side { WINDOW Side INSIDE OF LAYER MET }\n"
        check = 'CheckA {{ DENSITY MET > 0 CMACRO GridOptions {} STEP 4 RDB "Mixed.Db" }}'
        src = density + check.format(12)
        rows = tree(src)
        assert rows[-2]["body"][0]["type"] == "DensityOptions"
        assert [m["type"] for m in rows[-1]["body"][0]["modifiers"]] == ["MacroCall", "DensityDimensions", "DensityReport"]
        assert codes(src) == []
        assert codes(src.replace("GridOptions 12", "GridOptions 10"), True) == ["semantic.density.step"]
        calc = base + "CheckA { DENSITY MET [AREA(MET) / AREA()] > 0 WINDOW 4 }"
        op = tree(calc)[-1]["body"][0]
        assert len(op["operands"]) == 1 and op["modifiers"][0]["type"] == "BracketExpr"
        assert codes(calc) == []
        assert codes(calc.replace("AREA(MET)", "AREA(LABELS)"), True) == ["semantic.density.input"]
        assert codes(calc.replace("[AREA(MET) / AREA()]", "[]"), True) == ["semantic.density.formula"]
        conv = base + "OUT = DENSITY CONVOLVE MET [AREA(MET)/AREA()] > 0 WINDOW 8 FILE FilterA"
        assert tree(conv)[-1]["expression"]["modifiers"][-1]["parameter_block"] == "FilterA"
        assert codes(conv) == []
        assert codes(conv.replace(" FILE FilterA", ""), True) == ["semantic.density.file"]
        setup = "LITHO FILE filterA [\n scale -1 gauss 3\n]\n"
        name, body = tree(setup)[0]["arguments"]
        assert name["value"] == "filterA" and body["text"] == setup[setup.index("["):].strip()
        assert codes(conv + "\n" + setup) == []
        assert codes(setup + setup.upper(), True) == ["semantic.litho.duplicate"]
        assert codes("#ifdef X\n" + setup + "#else\n" + setup.upper() + "#endif") == []
        mixed = setup.replace("\n]", "\n scale 2 fractal 3 rmax 4\n]")
        assert codes(conv + "\n" + mixed, True) == ["semantic.density.kernel"]
        assert codes(conv.replace("FilterA", "[\n scale 1 fractal 2\n]"), True) == ["semantic.density.rmax"]
        edit = 'LAYOUT RENAME TEXT\n"/^Sig$/New/2m" BY LAYER 1 TO 2\nRULES DATABASE'
        step = tree(edit)[0]["arguments"][0]
        assert step == dict(type="LayoutTextEdit", delimiter="/", search="^Sig$", replacement="New", flags="2m")
        assert codes(edit) == []
        assert codes(edit.replace("2m", "2g"), True) == ["semantic.layout_edit.flags"]
        assert codes('LAYOUT IGNORE TEXT CELL LIST MyCells\nLAYOUT CELL LIST mycells "A*"') == []
        assert codes('LAYOUT PRIMARY "*"\nLAYOUT RENAME ALL YES', True) == ["semantic.layout_edit.wildcard"]
        assert codes('LAYOUT IGNORE LAYER "A*"\nLAYOUT IGNORE LAYER INVERSE "B*"', True) == ["semantic.layout_edit.inverse"]
        via = tree("DFM SPEC VIA V VIASHAPE 1 2 ENC1 0.1 ENC2 0.2")[0]
        assert via["kind"] == "VIA" and [c["keywords"][0] for c in via["body"]] == ["VIASHAPE", "ENC1", "ENC2"]
        defs = ["DFM SPEC VIA TEST."+str(i)+" VIASHAPE 1 ENC1 0 ENC2 .25" for i in range(3)]
        for sep in (" ", "\n"):
            specs = tree(sep.join(defs)+"\nheight_y\nA AND B")
            assert [s["name"] for s in specs[:3]] == ["TEST.0","TEST.1","TEST.2"]
            assert [len(s["body"][-1]["arguments"]) for s in specs[:3]] == [1,1,2]
            assert specs[-1]["type"] == "BinaryOp" and specs[-1]["op"] == "AND"
        for inner in ("LOCAL_RESULT = SIZE SRC BY GRID", "/*\nLOCAL_RESULT = SIZE SRC BY GRID\n*/"):
            local = base + "DFM SPEC SVRF W (SRC(NODAL) : LOCAL_RESULT) VARIABLES [GRID = 2] [\n" + inner + "\n] CENTER"
            spec = tree(local)[-1]
            assert spec["inputs"] == [["SRC", True]] and spec["outputs"] == ["LOCAL_RESULT"] and spec["center"]
            assert codes(local) == []
            assert codes(local + "\nBAD = COPY LOCAL_RESULT", True)
            assert codes(local.replace("SIZE SRC", "SIZE MET"), True)
        assert codes("RESOLUTION 0", True) == ["semantic.directive.invalid_value"]
        assert codes(base + 'OUT = DFM DV ANALYZE MET\nRDB "MiXeD.rdb"') == []
        assert codes(base + "OUT = DFM DV ANALYZE MET RDB NOPSEUDO", True) == ["semantic.drc.missing_modifier"]
        geom = base + "VARIABLE GAP 1\n"
        edge = tree(geom + "RESULT = EXPAND EDGE OUT BY GAP ((ANGLE == 90 MET) NOT TOUCH EDGE LABELS)")[-1]["expression"]
        assert len(edge["operands"]) == 1 and edge["operands"][0]["op"] == "NOT TOUCH EDGE"
        grow = tree(geom + "RESULT = GROW TOP BY GAP (INTERACT MET (OR MET LABELS))")[-1]["expression"]
        assert grow["operands"][0]["op"] == "INTERACT" and len(grow["operands"][0]["operands"]) == 2
        for op, direction in (("GROW", "TOP"), ("SHRINK", "BOTTOM"), ("EXPAND EDGE", "OUTSIDE")):
            src = f"OUT = {op} {direction} BY 2\n  (A OR B)\nLAYER NEXT 4"
            out, following = tree(src)
            operation = out["expression"]
            arg, = operation["operands"]
            assert (operation["op"], arg["op"], arg["left"]["name"], arg["right"]["name"]) == (op, "OR", "A", "B")
            assert operation["modifiers"][0] == direction and operation["modifiers"][1][1]["value"] == 2
            assert following["name"] == "NEXT"
            assert tree(run("--format", "-", data=src.encode()).decode()) == [out, following]
        check_rule, following = tree("CHECK_W {\nGROW A TOP BY 2\n(B OR C)\n}\nLAYER NEXT 4")
        first, second = check_rule["body"]
        assert (first["op"], first["operands"][0]["name"], second["op"], following["name"]) == ("GROW", "A", "OR", "NEXT")
        for op in ("CONNECT", "SCONNECT"):
            src = (op + ' M1 "wire B" MASK "BY" "TVF" "INCLUDE" LIB::M2\n  BY "LAYER"'
                   + (' LINK "rail A" ABUT ALSO' if op == "SCONNECT" else '') + "\nLAYER NEXT 4")
            connect, following = tree(src)
            assert connect["layers"] == ["M1", "wire B", "MASK", "BY", "TVF", "INCLUDE", "LIB::M2"]
            assert (connect["via_layer"], following["name"]) == ("LAYER", "NEXT")
            assert connect["link_name"] == ("rail A" if op == "SCONNECT" else None)
            assert connect["abut_also"] == (op == "SCONNECT")
            assert tree(run("--format", "-", data=src.encode()).decode()) == [connect, following]
        conn, after = tree('SCONNECT A "wire B"\n BY\n "via A"\n LINK\n "Net" ABUT\n ALSO\nLAYER NEXT 4')
        assert (conn["layers"], conn["via_layer"], conn["link_name"], conn["abut_also"], after["name"]) == (
            ["A", "wire B"], "via A", "Net", True, "NEXT")
        out, after = tree("OUT = EXPAND EDGE OUT BY FACTOR\n2\n (A OR B)\n CORNER\n FILL\nLAYER NEXT 4")
        op = out["expression"]
        assert (op["operands"][0]["op"], op["modifiers"][1][0], op["modifiers"][-1], after["name"]) == (
            "OR", "BY FACTOR", "CORNER FILL", "NEXT")
        for stem in ("CONNECT A B\n BY", "SCONNECT A B ABUT", "OUT = GROW TOP BY",
                     "OUT = GROW TOP BY 1\n (A OR B)\n BOTTOM BY",
                     "OUT = EXPAND EDGE OUT BY 2\n (A OR B)\n EXTEND BY FACTOR"):
            raw = (stem + "\nLAYER NEXT 4").encode()
            error, after = obj("--ast", "-", data=raw)["statements"]
            assert error["type"] == "ErrorNode" and "NEXT" not in error["skipped_text"] and after["name"] == "NEXT"
            assert [d["code"] for d in obj("--strict", "--diagnostics", "-", data=raw, status=1)] == ["parser.parse_error"]
        incomplete = b"OUT = GROW TOP BY 2\nCHECK_X { COPY B }\nLAYER NEXT 4"
        assert [d["code"] for d in obj("--strict","--diagnostics","-",data=incomplete,status=1)] == ["parser.parse_error"]
        out, rule, after = obj("--ast","-",data=incomplete)["statements"]
        assert (out["type"], rule["name"], after["name"]) == ("ErrorNode", "CHECK_X", "NEXT")
        incomplete = b"#IFDEF TEST\nOUT = GROW TOP BY 2\n#ELSE\nOUT = COPY A\n#ENDIF\nLAYER NEXT 4"
        assert [d["code"] for d in obj("--strict","--diagnostics","-",data=incomplete,status=1)] == ["parser.parse_error"]
        branch, after = obj("--ast","-",data=incomplete)["statements"]
        assert branch["then_body"][0]["type"] == "ErrorNode" and after["name"] == "NEXT"
        assert branch["else_body"][0]["expression"]["op"] == "COPY"
        counted = tree(base + "RESULT = (MET WITH EDGE == 1 LABELS) NOT WITH EDGE MET")[-1]["expression"]
        assert counted["op"] == "NOT WITH EDGE" and counted["left"]["expr"]["right"]["name"] == "LABELS"
        layers = [f"WIRE{i}" for i in range(33)]
        defs = "".join(f"LAYER {n} {i}\n" for i, n in enumerate(layers))
        assert codes(defs + "CONNECT " + " ".join(layers[:32])) == []
        assert codes(defs + "CONNECT " + " ".join(layers), True)


def release_paths(exe, library):
    roots = (Path.home(), Path(__file__).resolve().parents[1], exe.parent, library.parent)
    names = set()
    for path in roots:
        if path.parent == path:
            continue
        names.update((str(path), path.as_posix()))
        if len(path.drive) == 2 and path.drive[1] == ":":
            # MSYS GCC and a native Windows Python can spell the same directory differently.
            drive_path = path.drive[0].lower() + path.as_posix()[2:]
            names.update(("/" + drive_path, "/cygdrive/" + drive_path))
    needles = {name.lower().encode(encoding) for name in names for encoding in ("utf-8", "utf-16-le")}
    for path in (exe, library):
        data = path.read_bytes().lower()
        if any(needle in data for needle in needles):
            raise AssertionError(f"Local build path embedded in release file: {path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--release-library", metavar="PATH", help="also check the release executable and library for local paths")
    args = parser.parse_args()
    exe = args.executable.resolve()
    check(str(exe))
    if args.release_library:
        release_paths(exe, Path(args.release_library).resolve())
    print("CLI filesystem and policy tests passed.")
