"""Exercise the corpus audit's failure conditions without private inputs."""
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import corpus
from reference import format_batch, roundtrip_mismatches
from connect_anchors import ConnectComparison
from group_anchors import actual as actual_group
from polyfill_anchors import actual as actual_polyfill
from pitch_anchors import actual as actual_pitch
from push_anchors import actual as actual_push
from measurement_anchors import actual as actual_measurement
from property_anchors import actual as actual_property


def property_check(reference,exe,root):
    sys.path.insert(0,reference)
    from svrf_parser import parse
    body="X = DFM PROPERTY A Prop OVERLAP ABUT ALSO GLOBALXY\n[+Mix = COUNT(Prop) ? 2 : 1] ! >= 0 <= 3"
    for wrapped in (False,True):
        src="#!tvf\ntvf::VERBATIM {\n"+body+"\n}" if wrapped else body
        path=root/"properties"
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        assert stats["source_property_headers_checked"]==stats["source_property_headers_matched"]==stats["python_source_property_headers_matched"]==1
        expected=corpus.source_anchors(path)[0][src.index("DFM")]
        assert [x[1] for x in expected[2]]==["A","PROP"]
        for native in (False,True):
            for damage in ("case","role","rhs","ternary","owner"):
                if native:
                    stmts=json.loads(subprocess.run([exe,"--ast","--spans",path],check=True,capture_output=True).stdout)["statements"]
                    op=(stmts[0]["body"] if wrapped else stmts)[0]["expression"]
                    layers,fields=op["operands"],op["modifiers"]
                    f=fields[-1]
                    if damage=="case": f["name"]["value"]="+MIX"
                    elif damage=="rhs": f["expression"]["span"]["start_offset"]-=1
                    elif damage=="ternary": f["expression"]["op"]="="
                else:
                    stmts=parse(src,strict=True).statements
                    op=(stmts[0].body if wrapped else stmts)[0].expression
                    layers,fields=op.operands,op.modifiers
                    f=fields[-1]
                    if damage=="case": f.name.value="+MIX"
                    elif damage=="rhs": f.expression.start_offset-=1
                    elif damage=="ternary": f.expression.op="="
                if damage=="role": layers.append(fields.pop(0))
                if damage=="owner": fields.pop()
                assert actual_property(op,native,expected)!=expected


def text_merge_check(reference, exe, root):
    sys.path.insert(0,reference)
    from svrf_parser import parse
    body=('R { DFM TEXT A PROPERTY STRING shortName }\n'
          'X = DFM TEXT A PRIMARY ONLY PROPERTY INVALID NUMBER "MiX"\n'
          'Y = DFM PROPERTY MERGE X A ABUT ALSO EXACT\n[OutName = PROPERTY(X, "MiX")]')
    for wrapped in (False,True):
        src="#!tvf\ntvf::VERBATIM {\n"+body+"\n}" if wrapped else body
        path=root/"mappings"
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for metric,count in (("text_mappings",2),("property_merge_headers",1)):
            k="source_"+metric
            assert stats[k+"_checked"]==stats[k+"_matched"]==stats["python_"+k+"_matched"]==count
        anchors=corpus.source_anchors(path)[0]
        x,y=(anchors[src.index(mark)] for mark in ("DFM TEXT A PRIMARY","DFM PROPERTY MERGE"))
        for native in (False,True):
            if native:
                nodes=json.loads(subprocess.run([exe,"--ast","--spans",path],check=True,capture_output=True).stdout)["statements"]
                _,tx,mg=nodes[0]["body"] if wrapped else nodes
                tx,mg=tx["expression"],mg["expression"]
                tx["span"]["end_offset"]-=1
                mg["modifiers"][-1]["name"]["value"]="OUTNAME"
            else:
                nodes=parse(src,strict=True).statements
                _,tx,mg=nodes[0].body if wrapped else nodes
                tx,mg=tx.expression,mg.expression
                tx.modifiers[-1].arguments[1].value="MIX"
                mg.operands.reverse()
            assert actual_property(tx,native,x)!=x and actual_property(mg,native,y)!=y


def layout_extent_check(reference,exe,root):
    import layout_extent_anchors as extent
    from copy import deepcopy
    sys.path.insert(0,reference)
    from svrf_parser import parse
    body=("LAYER Wire 1\nLAYER Keep 2\n"
          "A=EXTENT\nB=EXTENT Wire\nC=EXTENT (Wire OR Keep)\n"
          "D=EXTENT (EXTENT DRAWN Wire Keep)\nE=EXTENT DRAWN ORIGINAL IGNORE Keep 22\n"
          "F=(EXTENT CELL LeafMix) OR Keep\n// NotCode=(EXTENT CELL Comment) OR Keep\n"
          "/*\nAnother=(EXTENT CELL NotCode) OR Keep\n*/\n"
          "Ra { DRAWN ACUTE }\nAngledMark=DRAWN ANGLED\nRo {\nDRAWN OFFGRID }\n"
          "SkewEdges=DFM COPY (DRAWN SKEW) EDGE\n// Ignored=DRAWN SKEW\n")
    path=root/"layout_extents"
    for pre,post in (("",""),("#ENCRYPT\n","#ENDCRYPT\n"),("#!tvf\ntvf::VERBATIM {\n","}\n")):
        src=pre+body+post
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in extent.TAGS:
            key="source_"+tag
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==1
        anchors=corpus.source_anchors(path)[0]
        roots=(parse(src,strict=True).to_dict(),json.loads(subprocess.run([exe,"--ast","--spans",path],check=True,capture_output=True).stdout))
        for tree in roots:
            block=tree["statements"][0] if pre else tree
            assigned={v["name"]:v for v in block.get("body",block.get("statements")) if v["type"]=="LayerAssignment"}
            d,e=assigned["E"],assigned["F"]
            atom=assigned["SKEWEDGES"]["expression"]["operands"][0]
            expected=anchors[src.index("(DRAWN SKEW)")]
            assert extent.actual(atom,"drawn_skew")==expected
            for field in ("op","operand","range"):
                bad=deepcopy(atom)
                if field=="op": bad["op"]="DRAWN ANGLED"
                elif field=="operand": bad["operands"]=[atom]
                else: bad.get("span",bad)["start_offset"]+=1
                assert extent.actual(bad,"drawn_skew")!=expected
            drawn=d["expression"]
            expected=anchors[src.index("EXTENT DRAWN ORIGINAL")]
            assert extent.actual(drawn,"extent_drawn")==expected
            for damage in ("relative layer","ignore order","origin","modifier","number"):
                bad=deepcopy(drawn); flags=bad["modifiers"]; ignored=flags[1]["arguments"]
                if damage=="relative layer": bad["operands"].append(ignored.pop(0))
                elif damage=="ignore order": ignored.reverse()
                elif damage=="origin": flags[1].get("span",flags[1])["start_offset"]+=1
                elif damage=="modifier": flags[0]["kind"]="IGNORE"
                else: ignored[-1]["value"]=42
                assert extent.actual(bad,"extent_drawn")!=expected
            expected=anchors[src.index("F=(")]
            assert extent.actual(e,"extent_cell_union")==expected
            for damage in ("case","operand order","operator","literal site","assignment"):
                bad=deepcopy(e); expr=bad["expression"]; literal=expr["left"]["operands"][0]
                if damage=="case": literal["name"]=literal["name"].upper()
                elif damage=="operand order": expr["left"],expr["right"]=expr["right"],expr["left"]
                elif damage=="operator": expr["op"]="AND"
                elif damage=="assignment": bad["name"]="OTHER"
                else: literal.get("span",literal)["end_offset"]+=1
                assert extent.actual(bad,"extent_cell_union")!=expected

    # A quoted cell pattern is a string, while a possible continuation is not a whole-row witness.
    src=('One=(EXTENT CELL "Leaf*") OR Wire\n'
         'Two=(EXTENT CELL NextCell) OR Keep\n AND Wire\nRule {COPY Keep}\n')
    path.write_bytes(src.encode())
    anchors=corpus.source_anchors(path)[0]
    assert {pos for pos,val in anchors.items() if val[1]=="extent_cell_union"}=={0}
    stats=corpus.compare((reference,exe,str(path)))
    assert not corpus.has_differences(stats) and stats["source_extent_cell_union_matched"]==1


def stamp_direction_check(reference,exe,root):
    from copy import deepcopy
    import stamp_direction_anchors as sd
    sys.path.insert(0,reference)
    from svrf_parser import parse
    path=root/"stamp_direction"
    body='X=STAMP Wire BY Mask\nY=STAMP Mask BY Wire ABUT ALSO\nZ=DFM DIRECTION Wire UP EXTEND BY "MiX" INPLACE\n'
    for pre,post,nl in (("","","\n"),("#ENCRYPT\n","#ENDCRYPT\n","\n"),("#DECRYPT\n","#ENDCRYPT\n","\r\n"),
                        ("#!tvf\ntvf::VERBATIM {\n","}\n","\n")):
        src=(pre+body+post).replace("\n",nl)
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in sd.TAGS:
            k="source_"+tag
            assert stats[k+"_checked"]==stats[k+"_matched"]==stats["python_"+k+"_matched"]==1
        sites=corpus.source_anchors(path)[0]
        for root_node in (parse(src,strict=True).to_dict(),json.loads(subprocess.run(
                [exe,"--strict","--ast","--spans",path],check=True,capture_output=True).stdout)):
            parent=root_node["statements"][0] if pre else root_node
            for stmt in parent.get("body",parent.get("statements")):
                expected=sites[stmt.get("span",stmt)["start_offset"]];tag=expected[1]
                assert sd.actual(stmt,tag)==expected
                bad=deepcopy(stmt);n=bad["expression"]
                if tag=="stamp_abut":n["modifiers"][0]["kind"]="ABUT"
                elif tag=="stamp_by":n["left"],n["right"]=n["right"],n["left"]
                else:n["modifiers"][1]["arguments"][0]["name"]="MIX"
                assert sd.actual(bad,tag)!=expected
                bad=deepcopy(stmt);n=bad["expression"]
                n.get("span",n)["end_offset"]-=1
                assert sd.actual(bad,tag)!=expected
    path.write_bytes(b'/*\nX=STAMP A BY B\n*/\nY=STAMP (A OR B) BY C\nZ=DFM DIRECTION A RIGHT EXTEND BY X*2\n')
    assert not any(v[1] in sd.TAGS for v in corpus.source_anchors(path)[0].values())


def fill_singleton_check(reference,exe,root):
    from copy import deepcopy
    from geometry_anchor_tree import actual as geometry
    path=root/"fill-fields"
    body=('F=RECTANGLES 1 High Pitch - Delta High OFFSET 0 3 INSIDE OF LAYER MetalA MAINTAIN SPACING\n'
          'S=DFM PROPERTY SINGLETON MetalA MetalB GLOBALXY\n[MiX = COUNT(MetalB) ? 2 : 1]\n'
          'N=DFM PROPERTY NET MetalA MetalB [Label=PROPERTY(MetalA,MiX)]\nZ=DFM PROPERTY NET MetalB\n')
    body += 'Many=DFM PROPERTY NET '+' '.join('Term'+str(i) for i in range(320))+' [q=COUNT(Term319)]\n'
    for pre,post,nl in (("","","\n"),("#ENCRYPT\n","#ENDCRYPT\n","\n"),("#DECRYPT\n","#ENDCRYPT\n","\r\n"),
                        ("#!tvf\ntvf::VERBATIM {\n","}\n","\n")):
        src=(pre+body+post).replace("\n",nl)
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for key in ("source_rectangles_fill","source_property_singleton_headers","source_property_net_headers","source_property_net_empty"):
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==(2 if key=="source_property_net_headers" else 1)
        sites=corpus.source_anchors(path)[0]
        root_node=json.loads(subprocess.run([exe,"--strict","--ast","--spans",path],check=True,capture_output=True).stdout)
        stmts=root_node["statements"]
        f,s,n,z,many=stmts[0]["body"] if pre else stmts
        for assign,idx in ((n,"N="),(z,"Z="),(many,"Many=")):
            expect=sites[src.index("DFM",src.index(idx))]
            op=assign["expression"]
            assert actual_property(op,True,expect)==expect
            bad=deepcopy(op);bad["operands"].pop()
            assert actual_property(bad,True,expect)!=expect
        expect=sites[src.index("F=")]
        assert geometry(f,expect[1])==expect
        for damage in ("scalar","arg","offset"):
            bad=deepcopy(f);op=bad["expression"]
            if damage=="scalar":op["operands"][2]["op"]="+"
            elif damage=="arg":op["modifiers"][1]["arguments"][0]["name"]="METALB"
            else:op["modifiers"][0]["span"]["start_offset"]+=1
            assert geometry(bad,expect[1])!=expect
        expect=sites[src.index("DFM")];op=s["expression"]
        assert actual_property(op,True,expect)==expect
        for damage in ("op","order","label","root"):
            bad=deepcopy(op)
            if damage=="op":bad["op"]="DFM PROPERTY"
            elif damage=="order":bad["operands"].reverse()
            elif damage=="label":bad["modifiers"][-1]["name"]["value"]="MIX"
            else:bad["modifiers"][-1]["expression"]["op"]="="
            assert actual_property(bad,True,expect)!=expect
    path.write_bytes(b"/*\nF=RECTANGLES 1 2 3\n*/\n// S=DFM PROPERTY SINGLETON A [p=1]\n")
    assert not any(v[1] in {"rectangles_fill","property_singleton_head"} for v in corpus.source_anchors(path)[0].values())


def cell_list_check(reference,exe,root):
    import cell_list_anchors as cells
    from copy import deepcopy
    sys.path.insert(0,reference)
    from svrf_parser import parse
    path=root/"cell_lists"
    body=('PEX PRESERVE CELL LIST Bank\nLAYOUT CELL LIST Bank LeafMix "Pin*" TEXTED\n'
          'LAYOUT CELL LIST Metals BY LAYER Wire Other LVS_BOX_REGULAR\nLAYOUT PRESERVE CELL LIST Metals\n'
          'LAYOUT WINDOW CELL "P*" MiXeD HALO OVER .5 ORIGINAL OCCUPIED\n'
          'LAYOUT WINDEL CELL LIST Bank HIER PRESERVE "M*" Wire BY LAYER Wire PRIMARY HALO Gap\n'
          'LAYOUT WINDOW LAYER First::Wire 4 "Other"\nLAYOUT WINDEL LAYER "4" MetalA\n'
          '/*\nLAYOUT CELL LIST Fake NotCode\nLAYOUT WINDOW CELL NotCode\n*/\n')
    for pre,post,nl in (("","","\n"),("#ENCRYPT\n","#ENDCRYPT\n","\n"),("#DECRYPT\n","#ENDCRYPT\n","\r\n"),
                        ("#!tvf\ntvf::VERBATIM {\n","}\n","\n")):
        src=(pre+body+post).replace("\n",nl)
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in cells.TAGS:
            key="source_"+tag
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==1
        anchors=corpus.source_anchors(path)[0]
        py=parse(src,strict=True).to_dict()
        native=json.loads(subprocess.run([exe,"--ast","--spans",path],capture_output=True,check=True).stdout)
        for tree in (py,native):
            parent=tree["statements"][0] if pre else tree
            use,decl,layers,_,incl,excl,keep,remove=parent.get("body",parent.get("statements"))
            for stmt in (keep,remove):
                expected=anchors[stmt.get("span",stmt)["start_offset"]]
                bad=deepcopy(stmt);bad["arguments"].reverse()
                assert cells.actual(stmt,expected[1])==expected!=cells.actual(bad,expected[1])
            for field in ("consumer","case","quoting","order","filter","site","layer"):
                stmt=use if field=="consumer" else layers if field=="layer" else decl
                bad=deepcopy(stmt);args=bad["arguments"]
                if field=="consumer":bad["keywords"][0]="LAYOUT"
                elif field=="case":args[1]["name"]=args[1]["name"].upper()
                elif field=="quoting":args[2]["type"]="LayerRef"
                elif field=="order":args[1],args[2]=args[2],args[1]
                elif field=="filter":args[-1]["kind"]="LVS_BOX_BLACK"
                elif field=="site":args[1].get("span",args[1])["start_offset"]+=1
                else:args[1]["arguments"].pop()
                expected=anchors[stmt.get("span",stmt)["start_offset"]]
                assert cells.actual(stmt,expected[1])==expected!=cells.actual(bad,expected[1])
            for stmt in (incl,excl):
                expected=anchors[stmt.get("span",stmt)["start_offset"]]
                assert cells.actual(stmt,expected[1])==expected
                for idx,change in enumerate(("kind","child","end")):
                    bad=deepcopy(stmt)
                    opts=[f for f in bad["arguments"] if f["type"]=="GeometryOption" and f["arguments"]]
                    f=opts[idx%len(opts)]
                    if change=="kind": f["kind"]="ORIGINAL"
                    elif change=="child": f["arguments"].pop()
                    else: f.get("span",f)["end_offset"]-=1
                    assert cells.actual(bad,expected[1])!=expected
    # Outside the anchored subset: never manufacture evidence from these rows.
    for row in ("WINDOW CELL Leaf HIER","WINDEL CELL Leaf HALO OVER 2","WINDEL CELL Leaf BY LAYER Wire",
                "WINDOW CELL Leaf BY LAYER 2","WINDOW CELL Leaf HALO 2*Gap","WINDOW CELL LIST \"Bad-Name\""):
        path.write_bytes(("LAYOUT "+row+"\n").encode())
        assert not any(a[1] in {"window_cell","windel_cell"} for a in corpus.source_anchors(path)[0].values())


def marker_check(reference,exe,root):
    from copy import deepcopy
    from marker_anchors import actual
    sys.path.insert(0,reference)
    from svrf_parser import parse
    body="LAYER Input 5\nVARIABLE Scale 2\nA=EXPAND TEXT ? Input BY 3.25*Scale\n"
    path=root/"markers"
    for pre,post in (("",""),("#ENCRYPT\n","#ENDCRYPT\n"),("#!tvf\ntvf::VERBATIM {\n","}\n")):
        src=pre+body+post
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        assert stats["source_text_markers_checked"]==stats["source_text_markers_matched"]==stats["python_source_text_markers_matched"]==1
        expected=corpus.source_anchors(path)[0][src.index("EXPAND")]
        roots=(parse(src,strict=True).to_dict(),json.loads(subprocess.run([exe,"--ast","--spans",path],check=True,capture_output=True).stdout))
        for root_node in roots:
            stmt=root_node["statements"][0] if pre else root_node
            ops=stmt.get("body",stmt.get("statements"))
            op=ops[-1]["expression"]
            assert actual(op)==expected
            for damage in ("pattern","layer","value","variable","role","offset"):
                node=deepcopy(op)
                product=node["modifiers"][0][1]
                if damage=="pattern": node["operands"][0]["value"]="*"
                elif damage=="layer": node["operands"][1]["name"]="SCALE"
                elif damage=="value": product["left"]["value"]=3
                elif damage=="variable": product["right"]["name"]="INPUT"
                elif damage=="role": product["left"],product["right"]=product["right"],product["left"]
                else:
                    leaf=product["left"]
                    leaf.get("span",leaf)["end_offset"]+=1
                assert actual(node)!=expected


def growth_check(reference,exe,root):
    from directional_size_anchors import actual
    from copy import deepcopy
    sys.path.insert(0,reference)
    from svrf_parser import parse
    body = ('A=GROW Wire TOP BY -1 LEFT BY +.25 SEQUENTIAL\n'
            'B=(GROW Wire RIGHT BY 2 BOTTOM BY Gap)\nSHRINK LEFT BY .5 RIGHT BY 1\nTail=Wire')
    for wrapped in (False,True):
        src = '#!tvf\ntvf::VERBATIM {\n'+body+'\n}' if wrapped else body
        path = root/"directions"
        path.write_bytes(src.encode())
        stats = corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for key in ("source_directional_sizes","source_directional_chains"):
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==1
        anchors=corpus.source_anchors(path)[0]
        target=anchors[src.index("B=")]
        py=parse(src,strict=True).to_dict()
        native=json.loads(subprocess.run([exe,"--ast","--spans",path],check=True,capture_output=True).stdout)
        for tree in (py,native):
            rows=tree["statements"]
            n=(rows[0]["body"] if wrapped else rows)[1]
            assert actual(n,"directional_chain")==target
            for damage in ("distance","order","operand","position"):
                copy=deepcopy(n)
                op=copy["expression"]
                if damage=="distance": op["modifiers"][1][1]["value"]+=1
                if damage=="order": op["modifiers"]=op["modifiers"][2:]+op["modifiers"][:2]
                if damage=="operand": op["operands"]=[]
                if damage=="position":
                    x=op["operands"][0]["operands"][0]
                    x.get("span",x)["start_offset"]+=1
                assert actual(copy,"directional_chain")!=target
    for marker in ("#ENCRYPT","#DECRYPT"):
        # A chain printed inside a block comment is not an operation.
        pretend = "/*\nFake=(GROW Missing RIGHT BY 2)\nSHRINK LEFT BY .5\n*/\n"
        src = marker+"\n"+pretend+body+"\n#ENDCRYPT"
        for text in (src,'#!tvf\ntvf::VERBATIM {\n'+src+'\n}\ntvf::VERBATIM {LVS REPORT "After"}'):
            path.write_bytes(text.encode())
            stats = corpus.compare((reference,exe,str(path)))
            assert not corpus.has_differences(stats)
            key = "source_directional_chains"
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==1
            anchors=corpus.source_anchors(path)[0]
            assert set(k for k,v in anchors.items() if v[1]=="directional_chain")=={text.index("B=")}
            if text.startswith("#!"):
                assert anchors[text.index("LVS REPORT")][1]=="filename"


def extents_check(reference,exe,root):
    from copy import deepcopy
    from extents_anchors import actual, ALL_TAGS
    from svrf_parser import parse
    from tests.reference_tree import descendants
    body = ('P=EXTENTS 17\nS=EXTENTS Wire SQUARES\nC=EXTENTS Wire CENTERS .25\n'
            'M=EXTENTS 8 INSIDE OF LAYER "Mask"\nQ=EXTENTS (EXPAND EDGE Wire BY Gap) SQUARES\nKeep=Wire')
    path = root/"bounds"
    for src in (body, '#ENCRYPT\n'+body+'\n#ENDCRYPT', '#!tvf\ntvf::VERBATIM {\n'+body+'\n}',
                '#!tvf\ntvf::VERBATIM {\n#DECRYPT\n'+body+'\n#ENDCRYPT\n}'):
        path.write_bytes(src.encode())
        stats = corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in ALL_TAGS:
            key = "source_"+tag
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==1
        expected = corpus.source_anchors(path)[0][src.index("M=")]
        native = json.loads(subprocess.run([exe,"--ast","--spans",path],capture_output=True,check=True).stdout)
        for tree in (parse(src,strict=True).to_dict(),native):
            n = next(v for v in descendants(tree) if v["type"]=="LayerAssignment" and v["name"]=="M")
            assert actual(n)==expected
            for damage in ("input","restriction","location","raw","mode"):
                copy=deepcopy(n)
                op=copy["expression"]
                field=op["modifiers"][0]
                v=field["arguments"][0]
                if damage=="input": op["operands"].append(v)
                if damage=="restriction": v["value"]="OTHER"
                if damage=="location": v.get("span",v)["start_offset"]+=1
                if damage=="raw": op["modifiers"]=["INSIDE","OF","LAYER","MASK"]
                if damage=="mode": field["kind"]="CENTERS"
                assert actual(copy)!=expected
            q=next(v for v in descendants(tree) if v["type"]=="LayerAssignment" and v["name"]=="Q")
            nested=corpus.source_anchors(path)[0][src.index("Q=")]
            assert actual(q)==nested
            for damage in ("edge","distance","raw distance"):
                copy=deepcopy(q)
                expand=copy["expression"]["operands"][0]
                if damage=="raw distance": expand["modifiers"]=[["BY","GAP"]]
                else:
                    leaf=expand["operands"][0] if damage=="edge" else expand["modifiers"][0][1]
                    leaf["name"]="OTHER"
                assert actual(copy)!=nested


def width_check(reference,exe,root):
    from copy import deepcopy
    from width_anchors import actual, TAGS
    from svrf_parser import parse
    body = 'P=Wire WITH WIDTH < 3\nN=Wire NOT WITH WIDTH <= High > Low\nKeep=Wire'
    path = root/"widths"
    for src in (body, '#ENCRYPT\n'+body+'\n#ENDCRYPT', '#!tvf\ntvf::VERBATIM {\n'+body+'\n}',
                '#!tvf\ntvf::VERBATIM {\n#DECRYPT\n'+body+'\n#ENDCRYPT\n}'):
        path.write_bytes(src.encode())
        stats = corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in TAGS:
            key = "source_"+tag
            assert stats[key+"_checked"] == stats[key+"_matched"] == stats["python_"+key+"_matched"] == 1
    tree = parse(body,strict=True).statements[1].to_dict()
    path.write_bytes(body.encode())
    expected = corpus.source_anchors(path)[0][body.index("N=")]
    assert actual(tree) == expected
    for damage in ("op","layer","comparison","value","constraint range","value range","order","missing"):
        copy = deepcopy(tree)
        op = copy["expression"]
        c = op["constraints"][0]
        if damage == "op": op["op"] = "WITH WIDTH"
        elif damage == "layer": op["operands"][0]["name"] = "OTHER"
        elif damage == "comparison": c["op"] = "<"
        elif damage == "value": c["value"]["name"] = "OTHER"
        elif damage == "constraint range": c["start_offset"] += 1
        elif damage == "value range": c["value"]["end_offset"] -= 1
        elif damage == "order": op["constraints"].reverse()
        else: op["operands"].clear()
        assert actual(copy) != expected


def neighbor_check(reference,exe,root):
    from copy import deepcopy
    from neighbor_anchors import actual, TAGS
    from svrf_parser import parse
    body = ("P=Wire WITH NEIGHBOR >= 1 SPACE <= Dim CENTERS REGION OCTAGONAL ONLY\n"
            "N=NOT WITH NEIGHBOR Wire (OR A B) == 2 SPACE > Low < High INSIDE OF LAYER Mask\n"
            "R {\nNOT WITH NEIGHBOR Wire Gate == 2 SPACE < 3\n}")
    path = root/"neighbors"
    for src in (body, '#ENCRYPT\n'+body+'\n#ENDCRYPT', '#!tvf\ntvf::VERBATIM {\n'+body+'\n}',
                '#!tvf\ntvf::VERBATIM {\n#DECRYPT\n'+body+'\n#ENDCRYPT\n}'):
        path.write_bytes(src.encode())
        stats = corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag,n in zip(TAGS,(1,2)):
            key = "source_"+tag
            assert stats[key+"_checked"] == stats[key+"_matched"] == stats["python_"+key+"_matched"] == n
    path.write_bytes(body.encode())
    anchors = corpus.source_anchors(path)[0]
    source = parse(body,strict=True).statements[1].to_dict()
    expected = anchors[body.index("N=")]
    assert actual(source) == expected
    for damage in ("polarity","inputs","count","comparison","value","span","restriction","nested"):
        tree = deepcopy(source)
        op = tree["expression"]
        space, inside = op["modifiers"]
        if damage == "polarity": op["op"] = "WITH NEIGHBOR"
        elif damage == "inputs": op["operands"].reverse()
        elif damage == "count": op["constraints"], space["arguments"] = space["arguments"], op["constraints"]
        elif damage == "comparison": space["arguments"][0]["op"] = "=="
        elif damage == "value": space["arguments"][0]["value"]["name"] = "OTHER"
        elif damage == "span": space["start_offset"] += 1
        elif damage == "restriction": inside["arguments"].clear()
        else: op["operands"][1]["right"]["name"] = "OTHER"
        assert actual(tree) != expected


def polygon_check(reference,exe,root):
    from copy import deepcopy
    from polygon_anchors import actual, OPS
    from svrf_parser import parse
    body = ("H=HOLES Wire SINGULAR ALSO PRECISE\nA=AREA Wire < Hi >= .5\n"
            "D=Wire DONUT <= 2\nN=Wire NOT DONUT\nR {\nNOT AREA Tech::Wire == 4\n}\n"
            "V=VERTEX <= 11 Wire\nP=< Hi >= .25 Tech::PERIMETER PERIM\nDecoy=NET AREA RATIO Wire PERIMETER ONLY > 2")
    path = root/"polygons"
    for src in (body,'#ENCRYPT\n'+body+'\n#ENDCRYPT','#!tvf\ntvf::VERBATIM {\n'+body+'\n}',
                '#!tvf\ntvf::VERBATIM {\n#DECRYPT\n'+body+'\n#ENDCRYPT\n}'):
        path.write_bytes(src.encode())
        stats = corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in OPS.values():
            key = "source_"+tag
            assert stats[key+"_checked"] == stats[key+"_matched"] == stats["python_"+key+"_matched"] == 1
    path.write_bytes(body.encode())
    anchors = corpus.source_anchors(path)[0]
    assert anchors.get(body.index("Decoy="),(None,None))[1] not in OPS.values()
    holes, area = (s.to_dict() for s in parse(body, strict=True).statements[:2])
    for damage in ("child","group","range","layer","limits","comparison","value","negative","ownership"):
        first = damage in ("child","group","range")
        tree = deepcopy(holes if first else area)
        op = tree["expression"]
        expected = anchors[body.index("H=" if first else "A=")]
        assert actual(tree)==expected
        if damage=="child": op["modifiers"][0]["arguments"][0]["end_offset"]-=1
        elif damage=="group": op["modifiers"].append(op["modifiers"][0]["arguments"].pop())
        elif damage=="range": op["start_offset"]+=1
        elif damage=="layer": op["operands"][0]["name"]="OTHER"
        elif damage=="limits": op["constraints"].reverse()
        elif damage=="comparison": op["constraints"][0]["op"]="=="
        elif damage=="value": op["constraints"][0]["value"]["name"]="OTHER"
        elif damage=="negative": op["op"]="NOT AREA"
        else: op["type"]="ConstrainedExpr"
        assert actual(tree)!=expected
    # A completed count after a compound operand belongs to the interaction.
    src="R {\nFound=((A NOT B) AND (C OR D)) INTERACT Gate == 2\nAREA Mask < Limit\n}"
    path.write_bytes(src.encode())
    stats=corpus.compare((reference,exe,str(path)))
    assert not corpus.has_differences(stats)
    assert stats["source_polygon_area_matched"]==stats["python_source_polygon_area_matched"]==1
    interaction, selection=parse(src,strict=True).statements[0].body
    count,=interaction.expression.constraints
    assert interaction.expression.expr.op=="INTERACT" and count.op=="==" and count.value.value==2
    assert selection.operands[0].name=="MASK" and selection.constraints[0].value.name=="LIMIT"


def polygon_domains(exe):
    from collections import Counter
    from itertools import permutations
    from svrf_parser import validate_svrf
    lines, expected = ["LAYER Wire 1"], Counter()
    comparisons = ("<","<=",">",">=","==","!=")
    for op in ("AREA","NOT AREA","HOLES","DONUT","NOT DONUT","VERTEX","PERIMETER"):
        count = op.endswith("DONUT") or op=="VERTEX"
        for raw, invalid in (("0",("<",)),("2",()),("-1",comparisons),(".5",comparisons if count else ())):
            for cmp in comparisons:
                bound=cmp+" "+raw
                for order in permutations((op,"Wire",bound)):
                    row="Q"+str(len(lines))+" = "+" ".join(order)
                    lines.append(row)
                    if cmp in invalid:
                        col=row.index(bound)+1
                        code="semantic.polygon_selection."+("count" if count else "perimeter" if op=="PERIMETER" else "area")
                        expected[code,len(lines),col,col+len(bound)]+=1
    assert len(lines)==1009 and expected.total()==402
    src="\n".join(lines)
    ds=validate_svrf(src,strict=True,follow_includes=False).diagnostics
    assert Counter((d.code,d.line,d.col,d.end_col) for d in ds)==expected
    run=subprocess.run([exe,"--strict","--validate","--no-includes","--diagnostics","-"],
                       input=src.encode(),capture_output=True,timeout=30)
    assert run.returncode==1
    assert Counter((d["code"],d["line"],d["col"],d["end_col"]) for d in json.loads(run.stdout))==expected


def path_length_check(reference,exe,root):
    from copy import deepcopy
    from svrf_parser import ast, parse
    from single_layer_anchors import actual
    from path_length_anchors import EDGE_OPS, PATH_OPS
    body=("A=Ed PATH LENGTH < Lim ANGULAR TOLERANCE >= 2 < 11\n"
          "B=NOT PATH LENGTH (E OR EDGE F) < 7\n"
          "C=G COIN EDGE (PATH LENGTH (E OR EDGE F) >= 2.5)\nD=E NOT PATH LENGTH > 0\n"
          "S=Ns::Path LENGTH > Limit\nT=NOT LENGTH E < Limit\nU=E NOT LENGTH >= Cutoff\nV=LENGTH Ns::Edges <= Limit")
    path=root/"path-length"
    for src in (body,"#ENCRYPT\n"+body+"\n#ENDCRYPT","#!tvf\ntvf::VERBATIM {\n"+body+"\n}",
                "#!tvf\ntvf::VERBATIM {\n#DECRYPT\n"+body+"\n#ENDCRYPT\n}"):
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        for tag in (*PATH_OPS.values(), *EDGE_OPS.values()):
            key="source_"+tag
            assert stats[key+"_checked"]==stats[key+"_matched"]==stats["python_"+key+"_matched"]==2
    path.write_bytes(body.encode())
    anchors=corpus.source_anchors(path)[0]
    a,b,*_= [n for n in parse(body,strict=True).walk() if isinstance(n,ast.DRCOp) and n.op in PATH_OPS]
    for key,node in (("polarity",b),("input",b),("offset",b),("length",a),("angle",a)):
        original=node.to_dict()
        assert actual(original)==anchors[node.start_offset]
        n=deepcopy(original)
        if key=="polarity": n["op"]="PATH LENGTH"
        elif key=="input": n["operands"][0]["right"]["name"]="OTHER"
        elif key=="offset": n["operands"][0]["left"]["start_offset"]+=1
        elif key=="length": n["constraints"][0]["op"]="=="
        else: n["modifiers"][0]["arguments"].reverse()
        assert actual(n)!=anchors[node.start_offset]
    path.write_bytes(b'X="PATH LENGTH"\nY=Tech::PATH LENGTH < 4\n// Z=PATH LENGTH Layer < 2')
    assert not any(v[1] in PATH_OPS.values() for v in corpus.source_anchors(path)[0].values())

    # Retained probe trees must request the same validation facts as ordinary source.
    from svrf_parser import validate_svrf_file
    top,part=root/"path-top",root/"path-part"
    defs=("LAYER Wire 1\r\nP=COPY Wire\r\nE=ANGLE Wire == 0\r\n"
          "VARIABLE Base 180\r\nVARIABLE AngleLim MAX(Base, Base + !0)\r\n"
          "VARIABLE LengthLim (Base - AngleLim - 1)\r\n")
    uses=("X=PATH LENGTH P < 4\r\nY=DFM PROPERTY MERGE P Wire\r\nZ=PATH LENGTH E < 4\r\n"
          "DRC TOLERANCE LENGTH AngleLim\r\nW=Wire NOT LENGTH <= LengthLim\r\n"
          "DRC TOLERANCE WITH EDGE (1 + ABS(Base,2))\r\n")
    include='INCLUDE "path-part"\r\n'
    for main,child,origin in ((defs+include,uses,part),(include+uses,defs,top),
                              (include,"#ENCRYPT\r\n"+defs+uses+"#ENDCRYPT",part),
                              (include,"#!tvf\ntvf::VERBATIM {\n#DECRYPT\n"+defs+uses+"#ENDCRYPT\n}",part)):
        top.write_bytes(main.encode());part.write_bytes(child.encode())
        raw=main if origin==top else child
        expected=[(code,origin.name,raw.rindex(marker),raw.rindex(marker)+length) for code,marker,length in
                  (("semantic.path_length.layer_kind","P < 4",1), ("semantic.property.unmerged","P Wire",1),
                   ("semantic.drc_tolerance.angle","AngleLim",len("AngleLim")),
                   ("semantic.edge_length.length","<= LengthLim",len("<= LengthLim")),
                   ("semantic.numeric.arity","ABS(Base,2)",len("ABS(Base,2)")))]
        py=validate_svrf_file(top,strict=True,run_directory=root)
        assert [(d.code,Path(d.filename).name,d.start_offset,d.end_offset) for d in py.diagnostics]==expected
        run=subprocess.run([exe,"--strict","--validate","--origins","--no-classify-external","--run-directory",str(root),
                            "--diagnostics",str(top)],capture_output=True)
        ds=json.loads(run.stdout)
        assert run.returncode==1 and [(d["code"],Path(d["filename"]).name,d["start_offset"],d["end_offset"]) for d in ds]==expected


def path_length_domains(exe):
    from collections import Counter
    from itertools import permutations
    from svrf_parser import validate_svrf
    rows=["LAYER Wire 1","Ed = ANGLE Wire == 0","VARIABLE Pos 1.5"]
    expected=Counter()
    for op in ("PATH LENGTH","NOT PATH LENGTH"):
        for domain in ("length","angle"):
            for value in ("-2.5","0",".5","Pos"):
                for cmp in ("<","<=",">",">=","==","!="):
                    bound=cmp+" "+value
                    angle="ANGULAR TOLERANCE "+bound
                    fields=(op,"Ed",bound) if domain=="length" else (op,"Ed","<= 8",angle)
                    for order in permutations(fields):
                        if domain=="angle" and order.index(angle)+1==order.index("<= 8"): continue
                        row="Q"+str(len(rows))+" = "+" ".join(order)
                        rows.append(row)
                        if value=="-2.5" or value=="0" and cmp=="<":
                            start=row.index(bound)+1
                            expected["semantic.path_length."+domain,len(rows),start,start+len(bound)]+=1
    assert len(rows)-3==1152 and expected.total()==336
    src="\n".join(rows)
    ds=validate_svrf(src,strict=True,follow_includes=False).diagnostics
    assert Counter((d.code,d.line,d.col,d.end_col) for d in ds)==expected
    run=subprocess.run([exe,"--strict","--validate","--no-includes","--diagnostics","-"],
                       input=src.encode(),capture_output=True,timeout=30)
    assert run.returncode==1
    assert Counter((d["code"],d["line"],d["col"],d["end_col"]) for d in json.loads(run.stdout))==expected


def filename_check(reference,exe,root):
    from filename_anchors import actual
    body='PERC SUMMARY REPORT $ReportRoot/SubDir/3.Log\nLVS REPORT "Unit Test"\nLVS REPORT UNITS YES'
    for src in (body,'#!tvf\ntvf::VERBATIM {\n'+body+'\n}'):
        path=root/"paths"
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        assert stats["source_filenames_checked"]==stats["source_filenames_matched"]==stats["python_source_filenames_matched"]==2
        selected=corpus.source_anchors(path)[0][src.index("PERC")]
        _,_,head,args,end=selected
        assert args==("$ReportRoot/SubDir/3.Log",)
        assert actual(head,[args[0].upper()],end)!=selected
        assert actual(head[:-1],[head[-1],*args],end)!=selected
        assert actual(head,args,end-1)!=selected


def roundtrip_check(exe,root):
    separator=root/"test-boundary"
    separator.write_bytes(b"LAYER BOUNDARY 7\n")
    marker=subprocess.run([exe,"--format",separator],capture_output=True,check=True).stdout
    paths=[]
    outputs=[]
    for i,source in enumerate((b"",b"LAYER Mixed 1",b'#!tvf\r\nputs "\xce\xb2"',b"#!tvf\r\nputs end\r\n",
                               b"#!tvf\n"+marker+b"puts end")):
        p=root/f"format input {i}"
        p.write_bytes(source)
        out=root/f"single output {i}"
        subprocess.run([exe,"--format","--output",out,p],check=True)
        paths.append(p)
        outputs.append(out.read_bytes())
    with patch("reference.subprocess.run",wraps=subprocess.run) as calls:
        assert format_batch(exe,paths[:-1],separator,marker)==outputs[:-1]
        assert calls.call_count==1
    with patch("reference.subprocess.run",wraps=subprocess.run) as calls:
        assert format_batch(exe,paths[-2:],separator,marker)==outputs[-2:]
        assert calls.call_count==3  # Real in-band marker: fall back for both inputs.

    a,b=root/"first-formatted",root/"second-formatted"
    a.write_bytes(b"LAYER A 1")
    b.write_bytes(b"LAYER B 2")
    initial=subprocess.run([exe,"--ast",a],capture_output=True,check=True).stdout
    expected=[initial]*260
    # Keep sparse original indexes. A difference on either side of the
    # 128-file boundary must be reported against its own source.
    cases=[(2*i,b if i in (0,127,128) else a) for i in range(130)]
    assert list(roundtrip_mismatches(exe,cases,expected,root))==[0,254,256]
    with patch("reference.subprocess.run",return_value=subprocess.CompletedProcess([],0,b"")):
        try:
            list(roundtrip_mismatches(exe,cases,expected,root))
        except RuntimeError as err:
            assert "0/128" in str(err)
        else:
            raise AssertionError("an incomplete native batch must fail")


def push_check(reference, exe, root):
    sys.path.insert(0,reference)
    from svrf_parser import parse
    for wrapped in (False,True):
        src = ('#!tvf\ntvf::VERBATIM {Out = PUSH Medium A}\ntvf::VERBATIM {LOCATE "Case Layer" NOHCELLS}'
               if wrapped else 'Out = PUSH Medium A\nLOCATE "Case Layer" NOHCELLS\nTail = A')
        path=root/"push"
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        assert stats["source_push_operations_checked"]==stats["source_push_operations_matched"]==stats["python_source_push_operations_matched"]==1
        expected=corpus.source_anchors(path)[0][src.index("PUSH")]
        for native in (False,True):
            for mistake in ("source","target","extent","order"):
                if native:
                    root_stmts=json.loads(subprocess.run([exe,"--ast","--spans",path],capture_output=True,check=True).stdout)["statements"]
                    op=(root_stmts[0]["body"] if wrapped else root_stmts)[0]["expression"]
                    mods=op["modifiers"]
                    if mistake=="target": mods[1]["arguments"][0]["value"]="OTHER"
                    if mistake=="source": op["operands"][0]["name"]="OTHER"
                    if mistake=="extent": mods[1]["span"]["end_offset"]-=1
                else:
                    root_stmts=parse(src,strict=True).statements
                    op=(root_stmts[0].body if wrapped else root_stmts)[0].expression
                    mods=op.modifiers
                    if mistake=="target": mods[1].arguments[0].value="OTHER"
                    if mistake=="source": op.operands[0].name="OTHER"
                    if mistake=="extent": mods[1].end_offset-=1
                if mistake=="order": mods.reverse()
                assert actual_push(op,native,expected[2],expected)!=expected


def pitch_check(reference, exe, root):
    sys.path.insert(0,reference)
    from svrf_parser import parse
    cases = ("T = DFM\nPITCH Wire Zone\nMINWIDTH 1.25 MINSPACE 2 HORIZONTAL",
             "#!tvf\ntvf::VERBATIM {T = DFM PITCH Wire Zone}\ntvf::VERBATIM {MINWIDTH 1.25 MINSPACE 2 HORIZONTAL}")
    for i,src in enumerate(cases):
        path=root/("pitch"+str(i))
        path.write_bytes(src.encode())
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        assert stats["source_pitch_operations_checked"]==stats["source_pitch_operations_matched"]==stats["python_source_pitch_operations_matched"]==1
        expected=corpus.source_anchors(path)[0][src.index("DFM")]
        for native in (True,False):
            for mistake in ("inputs","value","extent","axis"):
                if native:
                    stmts=json.loads(subprocess.run([exe,"--ast","--spans",path],capture_output=True,check=True).stdout)["statements"]
                    op=(stmts[0]["body"] if i else stmts)[0]["expression"]
                    layers,fields,end=op["operands"],op["modifiers"],op["span"]["end_offset"]
                    if mistake=="value": fields[0]["arguments"][0]["value"]=2
                    if mistake=="extent": fields[1]["span"]["end_offset"]-=1
                    if mistake=="axis": fields[-1]["kind"]="VERTICAL"
                else:
                    stmts=parse(src,strict=True).statements
                    op=(stmts[0].body if i else stmts)[0].expression
                    layers,fields,end=op.operands,op.modifiers,op.end_offset
                    if mistake=="value": fields[0].arguments[0].value=2
                    if mistake=="extent": fields[1].end_offset-=1
                    if mistake=="axis": fields[-1].kind="VERTICAL"
                if mistake=="inputs":layers.reverse()
                assert actual_pitch(op,native,end)!=expected


def polyfill_check(reference, exe, root):
    sys.path.insert(0, reference)
    from svrf_parser import parse
    source = "DFM SPEC FILL SHAPE Test\r\nPOLYFILL 1 0\r\n (-2.5) 4 // point\r\n 0 6\r\nSTEP 2"
    path = root/"polygon"
    path.write_bytes(source.encode())
    stats = corpus.compare((reference,exe,str(path)))
    assert (stats["source_polyfill_coordinates_checked"],stats["source_polyfill_coordinates_matched"],
            stats["python_source_polyfill_coordinates_matched"]) == (1,1,1)
    assert not corpus.has_differences(stats)
    expected = corpus.source_anchors(path)[0][source.index("POLYFILL")]
    for native in (False,True):
        for mistake in ("sign","range","loss","order"):
            if native:
                tree = json.loads(subprocess.run([exe,"--ast","--spans",path],capture_output=True,check=True).stdout)
                clause = tree["statements"][0]["body"][0]
                args,end = clause["arguments"],clause["span"]["end_offset"]
                if mistake == "sign": args[2]["value"] *= -1
                elif mistake == "range": args[2]["span"]["start_offset"] += 1
            else:
                clause = parse(source,strict=True).statements[0].body[0]
                args,end = clause.arguments,clause.end_offset
                if mistake == "sign": args[2].value *= -1
                elif mistake == "range": args[2].start_offset += 1
            if mistake == "loss": args.pop()
            elif mistake == "order": args.reverse()
            assert actual_polyfill(clause,native,end) != expected


def group_check(reference, exe, root):
    sys.path.insert(0,reference)
    from svrf_parser import parse
    source = 'GROUP Team a?b "Two Words" ?.a.?\nGROUP Other ?z\n'
    sample = root / "groups"
    sample.write_bytes(source.encode())
    stats = corpus.compare((reference,exe,str(sample)))
    assert stats["source_group_fields_checked"] == stats["source_group_fields_matched"] == stats["python_source_group_fields_matched"] == 2
    assert not corpus.has_differences(stats)
    expected = corpus.source_anchors(sample)[0][0]
    for native in (False,True):
        for mistake in ("split","range","loss"):
            if native:
                j = json.loads(subprocess.run([exe,"--ast","--spans",sample],check=True,capture_output=True).stdout)
                g = j["statements"][0]; end = g["span"]["end_offset"]; sites = g["field_spans"]
                if mistake == "range": sites["members"][1]["start_offset"] += 1
                elif mistake == "loss": g["members"].pop(); sites["members"].pop()
                else: g["members"][:1] = ["A?","B"]; sites["members"][:1] = sites["members"][:1]*2
            else:
                g = parse(source,strict=True).statements[0]; end = g.end_offset; sites = None
                if mistake == "range": g.member_site(1).start_offset += 1
                elif mistake == "loss": g.members.pop()
                else: g.members[:1] = ["A?","B"]
            assert actual_group(g,native,expected,end,sites) != expected


def guard_check(reference, exe, root):
    sys.path.insert(0, reference)
    from svrf_parser import parse
    sample = root / "connectivity"
    source = ('CONNECT X Y BY V Z\nA OR B\n'
              '#IFNDEF FEATURE\nCONNECT "BY"\nLib::wire BY BY::Via\n#ELSE\n'
              '#IFDEF_EXP MODE "^on"\nSCONNECT U L LINK CaseSensitive ABUT ALSO\n#ELSE\n'
              'SCONNECT U\nL1 L2 BY V LINK "Rail A"\n#ENDIF\n#ENDIF\n'
              'CONNECT N1 N2\n"out" = COPY X\n'
              'CONNECT = A\nCHECK_X { COPY A }\n// CONNECT Ignore Comment\n')
    sample.write_bytes(source.encode())
    stats = corpus.compare((reference, exe, str(sample)))
    assert not corpus.has_differences(stats)
    assert stats["source_connections_checked"] == stats["source_connections_matched"] == stats["python_source_connections_matched"] == 5
    assert stats["source_connection_operands_checked"] == stats["source_connection_operands_matched"] == stats["python_source_connection_operands_matched"] == 15
    assert (stats["source_connections_guarded"], stats["source_connections_multiline"]) == (3, 2)
    _, expected = corpus.source_anchors(sample)
    for native in (False, True):
        for damage in ("guard", "arm", "order", "extent", "via", "link", "field_span"):
            if native:
                proc = subprocess.run([exe, "--ast", "--spans", sample], capture_output=True, check=True)
                stmts = json.loads(proc.stdout)["statements"]
                hard, outer = stmts[0], stmts[2]
                inner = outer["else_body"][0]
                if damage == "guard":
                    outer["negated"] = False
                elif damage == "arm":
                    inner["then_body"], inner["else_body"] = inner["else_body"], inner["then_body"]
                elif damage == "order":
                    hard["layers"].reverse()
                elif damage == "extent":
                    hard["span"]["end_offset"] -= 1
                elif damage == "via":
                    hard["via_layer"] = None
                elif damage == "field_span":
                    hard["field_spans"]["via_layer"]["start_offset"] -= 1
                else:
                    inner["then_body"][0]["link_name"] = "CASESENSITIVE"
            else:
                stmts = parse(source, strict=True).statements
                hard, outer = stmts[0], stmts[2]
                inner = outer.else_body[0]
                if damage == "guard":
                    outer.negated = False
                elif damage == "arm":
                    inner.then_body, inner.else_body = inner.else_body, inner.then_body
                elif damage == "order":
                    hard.layers.reverse()
                elif damage == "extent":
                    hard.end_offset -= 1
                elif damage == "via":
                    hard.via_layer = None
                elif damage == "field_span":
                    hard.via_site().start_offset -= 1
                else:
                    inner.then_body[0].link_name = "CASESENSITIVE"
            check = ConnectComparison(expected)
            for statement in stmts:
                check.inspect(statement, native)
            missing = check.tally("")["unmatched_source_connections"]
            assert missing == {"guard": 3, "arm": 2, "field_span": 0}.get(damage, 1), damage
            if damage == "field_span":
                assert check.tally("")["unmatched_source_connection_operands"] == 1


def main(reference, exe):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "arbitrary.15a").write_bytes(b'LAYER INPUT_A 1\r\nDFM DEFAULTS RDB FILE "Default.db"\n'
                                              b"ExampleCheck {\nOR EDGE INPUT_A INPUT_B\n"
                                              b"X = OR EDGE INPUT_B INPUT_A\n/*\nOR EDGE NOT A_CHECK\n*/\n"
                                              b'DFM RDB INPUT_A "Out.Csv" NOEMPTY\nDFM RDB (FLATTEN INPUT_A) NULL\n'
                                              b'DFM RDB INPUT_A NOEMPTY\nDFM RDB INPUT_A "NOEMPTY"\nDFM RDB INPUT_A }')
        invalid = root / "no_extension"
        invalid.write_bytes(b"LAYER INPUT_A 1\r\n  |")
        run = subprocess.run([sys.executable, "-B", corpus.__file__, reference, exe, root, "--jobs", "2"],
                             capture_output=True, check=True)
        assert all(private not in run.stdout for private in (b"arbitrary.15a", b"no_extension", b"INPUT_A", b"ExampleCheck"))
        counts = Counter(json.loads(run.stdout))
        assert counts["matching_lex_failures"] == counts["files_with_exact_ast"] == counts["rules_with_exact_ast"] == 1
        assert counts["source_aligned_exact_statements"] == 3 and not corpus.has_differences(counts)
        assert counts["source_edge_pairs_checked"] == counts["source_edge_pairs_matched"] == counts["python_source_edge_pairs_matched"] == 2
        assert counts["source_rdb_fields_checked"] == counts["source_rdb_fields_matched"] == counts["python_source_rdb_fields_matched"] == 5
        for key in ("unmatched_source_edge_pairs", "python_unmatched_source_edge_pairs",
                    "unmatched_source_rdb_fields", "python_unmatched_source_rdb_fields",
                    "unmatched_source_connections", "python_unmatched_source_connections",
                    "unmatched_source_connection_operands", "python_unmatched_source_connection_operands"):
            assert corpus.has_differences(counts + Counter({key: 1}))
        for key in ("rules_with_exact_ast", "source_aligned_exact_statements"):
            wrong_offset = counts.copy()
            wrong_offset[key] -= 1
            assert corpus.has_differences(wrong_offset)

        for code, col in (("parser.parse_error", 3), ("lexer.unexpected_character", 1)):
            diagnostic = [{"code": code, "severity": "error", "line": 2, "col": col}]
            different = subprocess.CompletedProcess([], 1, json.dumps(diagnostic).encode())
            with patch.object(corpus.subprocess, "run", return_value=different):
                stats = corpus.compare((reference, exe, str(invalid)))
            assert stats["disposition_differences"] == 1 and corpus.has_differences(stats)
        guard_check(reference, exe, root)
        group_check(reference, exe, root)
        polyfill_check(reference, exe, root)
        pitch_check(reference, exe, root)
        push_check(reference, exe, root)
        property_check(reference, exe, root)
        text_merge_check(reference, exe, root)
        marker_check(reference, exe, root)
        layout_extent_check(reference, exe, root)
        cell_list_check(reference, exe, root)
        stamp_direction_check(reference, exe, root)
        fill_singleton_check(reference, exe, root)
        filename_check(reference, exe, root)
        growth_check(reference, exe, root)
        extents_check(reference, exe, root)
        width_check(reference, exe, root)
        neighbor_check(reference, exe, root)
        polygon_check(reference, exe, root)
        polygon_domains(exe)
        path_length_check(reference, exe, root)
        path_length_domains(exe)
        roundtrip_check(exe, root)
        path=root/"bases"
        path.write_text("X = LENGTH A >= 2 <= 4\nY = B PERIMETER > 3\nR { AREA() < 5 }\nS { AREA C >= 1 < 5 }")
        stats=corpus.compare((reference,exe,str(path)))
        assert not corpus.has_differences(stats)
        assert stats["source_measurement_bases_matched"]==stats["python_source_measurement_bases_matched"]==4
        op=json.loads(subprocess.run([exe,"--ast","--spans",path],check=True,capture_output=True).stdout)["statements"][0]["expression"]
        expected=corpus.source_anchors(path)[0][4]
        assert actual_measurement(op,True)==expected
        op["constraints"][0]["span"]["end_offset"]-=2
        assert actual_measurement(op,True)!=expected
        path.write_text('Bad = "AREA"() > 5')
        assert not any(v[1]=="measure_base" for v in corpus.source_anchors(path)[0].values())
        boolean = root / "boolean"
        boolean.write_text("X = A AND B\nY = AND LVSCAREFUL B A\nZ = A B NOT CONNECTED AND\n")
        stats = corpus.compare((reference, exe, str(boolean)))
        assert stats["source_boolean_pairs_checked"] == stats["source_boolean_pairs_matched"] == stats["python_source_boolean_pairs_matched"] == 3
        for key in ("unmatched_source_boolean_pairs", "python_unmatched_source_boolean_pairs"):
            assert corpus.has_differences(stats + Counter({key: 1}))
        copies = root / "copies"
        copies.write_text('X = COPY Wire\nY = 003 COPY\nZ = COPY "001"\nOther = DFM COPY\nWire\n')
        stats = corpus.compare((reference, exe, str(copies)))
        assert stats["source_copy_operands_checked"] == stats["source_copy_operands_matched"] == stats["python_source_copy_operands_matched"] == 3
        for key in ("unmatched_source_copy_operands", "python_unmatched_source_copy_operands"):
            assert corpus.has_differences(stats + Counter({key: 1}))
        grids = root / "grids"
        grids.write_text('DENSITY A > 0 WINDOW W H STEP 1 2 BACKUP PRINT Log.Txt RDB "Case.Rdb"\n'
                         'DENSITY A > 0 WINDOW 8 STEP (2 + 2)\n')
        stats = corpus.compare((reference, exe, str(grids)))
        for key in ("source_density_dimensions", "source_density_outputs"):
            assert stats[key+"_checked"] == stats[key+"_matched"] == stats["python_"+key+"_matched"] == 2
            for prefix in ("unmatched_", "python_unmatched_"):
                assert corpus.has_differences(stats + Counter({prefix+key: 1}))
        angles = root / "angles"
        angles.write_text("LAYER W 3\nR {\nANGLE W > 0 < 90\nNOT ANGLE W == 120 OBTUSE\n"
                          "A = ANGLE W >= 45 PATH_CENTERLINE ONLY\nCOPY A\n}")
        stats = corpus.compare((reference,exe,str(angles)))
        assert stats["source_angles_checked"]==stats["source_angles_matched"]==stats["python_source_angles_matched"]==3
        assert not corpus.has_differences(stats) and corpus.has_differences(stats + Counter(unmatched_source_angles=1))
        shifts = root / "translations"
        grid = root / "grid-checks"
        grid.write_text("R { OFFGRID (A NOT OUTSIDE EDGE B) (PX * $Scale) (PY * $Scale) INSIDE OF LAYER Mask ABSOLUTE HINT }\n"
                        "X = OFFGRID A 2 * $Scale REGION 1\nY = OFFGRID A 2 CENTERS EDGE REGION\n"
                        "Z = OFFGRID A 2 REGION OFFSET 2 3\nTRACE PROPERTY Dev [\nX = OFFGRID A 1 REGION 99\n]\n")
        stats = corpus.compare((reference,exe,str(grid)))
        assert stats["source_offgrids_checked"]==stats["source_offgrids_matched"]==stats["python_source_offgrids_matched"]==4
        assert not corpus.has_differences(stats)
        for prefix in ("unmatched_", "python_unmatched_"):
            assert corpus.has_differences(stats+Counter({prefix+"source_offgrids":1}))
        grid.write_text('R {\n#IFNDEF F\nX = OFFGRID DIRECTIONAL (W AND A) INSIDE OF LAYER M EDGE\n'
                        '#ELSE\nOFFGRID DIRECTIONAL W INSIDE OF LAYER "Ref"\n#ENDIF\nLEFT Start+Delta Step FACE\n'
                        'TOP 2 1 NOFACE\nY = OFFGRID DIRECTIONAL W INSIDE OF LAYER M EDGE\nRIGHT 1 0\nCOPY Y\n}')
        stats = corpus.compare((reference,exe,str(grid)))
        assert stats["source_directional_grids_checked"]==stats["source_directional_grids_matched"]==stats["python_source_directional_grids_matched"]==2
        assert not corpus.has_differences(stats) and corpus.has_differences(stats+Counter(unmatched_source_directional_grids=1))
        shifts.write_text("LAYER W 1\nVARIABLE N 2\nA = SHIFT W BY 3 (-2)\nB = (SHIFT W BY (-N) 4) AND W\n")
        stats = corpus.compare((reference,exe,str(shifts)))
        assert stats["source_shifts_checked"]==stats["source_shifts_matched"]==stats["python_source_shifts_matched"]==2
        assert not corpus.has_differences(stats) and corpus.has_differences(stats + Counter(unmatched_source_shifts=1))
        rotations=root/"rotations"
        rotations.write_text("LAYER W 1\nR=ROTATE (ROTATE W BY 23) BY -23\n// rotated = ROTATE W BY 180\n"
                             "A=ROTATE W BY 5+3\n")
        stats=corpus.compare((reference,exe,str(rotations)))
        assert stats["source_rotations_checked"]==stats["source_rotations_matched"]==stats["python_source_rotations_matched"]==2
        assert not corpus.has_differences(stats) and corpus.has_differences(stats + Counter(unmatched_source_rotations=1))
        edges = root / "dimensions"
        edges.write_text("R {\nINT [A] < 1\nExternal A (B) >= LIMIT ABUT < 90\n"
                         "X = ENCLOSURE (B) A < 2\nINT A < 1\nEXT W [V] < 2*LIMIT\n}")
        stats = corpus.compare((reference,exe,str(edges)))
        assert stats["source_edge_outputs_checked"]==stats["source_edge_outputs_matched"]==stats["python_source_edge_outputs_matched"]==3
        assert not corpus.has_differences(stats)
        for prefix in ("unmatched_", "python_unmatched_"):
            assert corpus.has_differences(stats + Counter({prefix+"source_edge_outputs":1}))
        size = root / "sizing"
        size.write_text("R {\nX = SIZE A BY 2 INSIDE OF B STEP P TRUNCATE 0 MAXANGLE 135\n"
                        "W SIZE BY (-1)\nSIZE BY D A OVERUNDER\nSIZE W BY 2 BEVEL 5 ALLOW 45 BY POLYGON\n"
                        "SIZE A BY 1+2\nSIZE BY 2 * D + P A OVERUNDER\n"
                        "SIZE W BY 2\nOUTSIDE OF B STEP D\n}")
        stats = corpus.compare((reference,exe,str(size)))
        assert stats["source_sizes_checked"]==stats["source_sizes_matched"]==stats["python_source_sizes_matched"]==6
        assert not corpus.has_differences(stats)
        for prefix in ("unmatched_", "python_unmatched_"):
            assert corpus.has_differences(stats + Counter({prefix+"source_sizes":1}))
        rects = root / "rects"
        rects.write_text("R {\nX = RECTANGLE A > 1 BY <= K MEASURE EXTENTS\n"
                         "Y = B NOT RECTANGLE ASPECT != 1\nZ = B ENCLOSE RECTANGLE 2 K ORTHOGONAL ONLY\n"
                         "W = NOT ENCLOSE RECTANGLE A K 4\n}")
        stats = corpus.compare((reference,exe,str(rects)))
        assert stats["source_rectangles_checked"]==stats["source_rectangles_matched"]==stats["python_source_rectangles_matched"]==4
        assert not corpus.has_differences(stats)
        for prefix in ("unmatched_", "python_unmatched_"):
            assert corpus.has_differences(stats+Counter({prefix+"source_rectangles":1}))
        traces = root / "traces"
        traces.write_text('TRACE PROPERTY Dev(Sub) Src Dst 0 wid\nTRACE PROPERTY C "src X" "dst X" 2\n')
        stats = corpus.compare((reference,exe,str(traces)))
        assert stats["source_traces_checked"]==stats["source_traces_matched"]==stats["python_source_traces_matched"]==2
        assert not corpus.has_differences(stats)
        cmd = [sys.executable,"-B",corpus.__file__,reference,exe,str(traces),"--require-check","traces"]
        selected = subprocess.run([*cmd,"--expect-check","traces","2","--expect-check","rectangles","0"],
                                  capture_output=True,check=True)
        assert json.loads(selected.stdout)["source_traces_checked"]==2
        absent = subprocess.run([*cmd,"--require-check","rectangles"],capture_output=True)
        assert absent.returncode==1 and json.loads(absent.stdout)["missing_required_checks"]==["rectangles"]
        wrong = subprocess.run([*cmd,"--expect-check","traces","3"],capture_output=True)
        assert wrong.returncode==1 and json.loads(wrong.stdout)["source_count_mismatches"]=={"traces":{"expected":3,"observed":2}}
        for options in (("bad_metric","2"),("traces","-1"),("traces","0"),("traces","1","--expect-check","traces","2")):
            bad = subprocess.run([*cmd,"--expect-check",*options],capture_output=True)
            assert bad.returncode==2 and not bad.stdout
        for prefix in ("unmatched_", "python_unmatched_"):
            assert corpus.has_differences(stats+Counter({prefix+"source_traces":1}))
        traces.write_text("#IFDEF a\nA = [\n#ELSE\nB = [\n#ENDIF\n1 ]\n"
                          "TRACE PROPERTY Outer src dst 4\nTRACE PROPERTY Y [\n"
                          "TRACE PROPERTY Inner a b 1\nTRACE PROPERTY Inner c d 2\n]\n")
        anchors,_ = corpus.source_anchors(traces)
        assert [v[2] for v in anchors.values() if v[0]=="TraceProperty"]==["Outer"]
        traces.write_text("#!tvf\ntvf::VERBATIM {TRACE PROPERTY Part src dst}\n"
                          "tvf::VERBATIM {\n 1\nTRACE PROPERTY Static src dst 2\n}\n"
                          "set mode dynamic\ntvf::VERBATIM {TRACE PROPERTY Hidden src dst 3}\n")
        stats = corpus.compare((reference,exe,str(traces)))
        assert stats["source_traces_checked"]==stats["source_traces_matched"]==stats["python_source_traces_matched"]==1
        assert not corpus.has_differences(stats)
        selections = root / "text-checks"
        copies.write_text("X = DFM COPY Wire REGION UNMERGED\nY = DFM COPY Edges TIE CENTER CLUSTER\n"
                          "Z = DFM COPY Wire\nMore\nTRACE PROPERTY Dev [\nW = DFM COPY Shadow REGION\n]\n")
        stats = corpus.compare((reference,exe,str(copies)))
        assert stats["source_dfm_copies_checked"]==stats["source_dfm_copies_matched"]==stats["python_source_dfm_copies_matched"]==2
        assert not corpus.has_differences(stats)
        selections.write_text("R {\nA = Wire WITH TEXT pin Labels PRIMARY ONLY\n"
                              "B = (A NOT WITH TEXT ? Labels) NOT WITH TEXT ? OtherLabels\n}\n"
                              "TRACE PROPERTY Device [\nA = Shadow WITH TEXT Fake Labels PRIMARY ONLY\n]\n")
        stats = corpus.compare((reference,exe,str(selections)))
        assert stats["source_text_filters_checked"]==stats["source_text_filters_matched"]==stats["python_source_text_filters_matched"]==3
        assert not corpus.has_differences(stats)
        selections.write_text("#!tvf\ntvf::VERBATIM {A = Wire WITH TEXT Name Labels PRIMARY ONLY}\n"
                              "set mode dynamic\ntvf::VERBATIM {A = Wire WITH TEXT Never Labels PRIMARY ONLY}\n")
        stats = corpus.compare((reference,exe,str(selections)))
        assert stats["source_text_filters_checked"]==stats["source_text_filters_matched"]==stats["python_source_text_filters_matched"]==1
        assert not corpus.has_differences(stats)
        for prefix in ("unmatched_", "python_unmatched_"):
            assert corpus.has_differences(stats+Counter({prefix+"source_text_filters":1}))
        volts = root / "volts"
        volts.write_text('V = DFM DV A B < 2 NOT CONNECTED\n'
                         'DVPARAMS N "lo" -1 high 2 "sync" > 1 <= 2 ANNOTATE NETS\n'
                         'DFM DV ANALYZE V A RDB Out.Db NOPSEUDO\n'
                         'OTHER = COPY A\nDVPARAMS N lo 0 hi 1 sync > 1 ANNOTATE\n'
                         'Y = DFM DV A B < 1\n#IFNDEF F\nDVPARAMS N lo 0 hi 2 sync > 1 ANNOTATE NETS OVERRIDE S\n'
                         '#ELSE\nDVPARAMS M lo 1 hi 3 SYNC == 0 ANNOTATE\n#ENDIF\n')
        stats = corpus.compare((reference, exe, str(volts)))
        for key in ("source_voltage_parameters", "source_voltage_reports", "source_voltage_choices"):
            assert stats[key+"_checked"] == stats[key+"_matched"] == stats["python_"+key+"_matched"] == 1
            for prefix in ("unmatched_", "python_unmatched_"):
                assert corpus.has_differences(stats + Counter({prefix+key: 1}))


if __name__ == "__main__":
    main(*sys.argv[1:])
