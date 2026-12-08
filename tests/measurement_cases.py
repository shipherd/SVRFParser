"""Independent numeric-field, unit and property expectations shared by both backends."""

BASE = "LAYER W 1\nLAYER Mask 2\nE=ANGLE W == 0\n"


def cases():
    forms = [
        *(op+" W < {}" for op in ("AREA", "NOT AREA", "PERIMETER", "HOLES", "DONUT", "NOT DONUT", "VERTEX")),
        "LENGTH E < {}", "PATH LENGTH E < {}", "W WITH WIDTH < {}", "W NOT WITH WIDTH < {}",
        "W NOT WITH NEIGHBOR >= {} SPACE < 2", "W WITH NEIGHBOR == 2 SPACE >= 1 < {}",
        "OFFGRID W {}", "OFFGRID W 1 {}", "OFFGRID W 2 OFFSET {} 1", "OFFGRID W 2 OFFSET 1 {}",
        "OFFGRID E 2 OFFSET OUTSIDE BY {}", "OFFGRID W 2 REGION {}",
        "OFFGRID DIRECTIONAL W INSIDE OF LAYER Mask LEFT {} 0",
        "OFFGRID DIRECTIONAL W INSIDE OF LAYER Mask LEFT 2 {}",
        "GROW W TOP BY {} SEQUENTIAL", "SHRINK W LEFT BY {}",
        "SIZE W BY {}", "W SIZE BY 1 INSIDE OF Mask STEP {}", "SIZE W BY 1 TRUNCATE {}",
        "SIZE W BY 1 TRUNCATE 0 MAXANGLE {}", "SIZE W BY 1 BEVEL {}",
        "DFM SIZE W BY {} STEP PerShape", "DFM SIZE W BY PerShape STEP {}",
        "DFM SIZE W BY PerShape TRUNCATE {}", "DFM SIZE W BY PerShape BEVEL {}",
        "SHIFT W BY {} 2", "SHIFT W BY 2 {}", "EXTENTS W CENTERS {}",
        "ROTATE W BY {}", "SNAP W {}", "SNAP W 1 {}",
        "MAGNIFY W BY {}", "DEANGLE W {} SKEW ORTHOGONAL ONLY", 'EXPAND TEXT "Pin?" W BY {}',
        "DFM EXPAND EDGE E OUTSIDE BY {}", "DFM EXPAND EDGE E INSIDE BY {}",
        'DFM EXPAND EDGE E INSIDE BY "Inward" EXTEND BY {}', "DFM EXPAND EDGE E OUTSIDE BY 1 OFFSET {}",
        "DFM SHIFT EDGE E OUTSIDE BY {}", "DFM SHIFT EDGE [E] INSIDE BY 1 EXTEND BY {}",
        "DFM SHIFT EDGE E INSIDE BY 1 EXTEND PRODUCED BY {}", "DFM SHIFT EDGE E OUTSIDE BY 1 OFFSET {}",
        "DFM SHIFT EDGE [E] INSIDE BY 1 ENDSONLY {} RIGHT",
        *("DFM GROW W "+ " ".join(k+" "+("{}" if k==field else "2") for k in
          ("TARGETAREA","MINWIDTH","SPACE","STEP","ITERATIONS"))
          for field in ("TARGETAREA","MINWIDTH","SPACE","STEP","ITERATIONS")),
        "DFM WRAP W {} 1D H WIDTH 2 RECTLENGTH MAX ANCHORSPACE 2 STEP 1",
        "DFM WRAP W 1 1D H WIDTH {} RECTLENGTH MAX ANCHORSPACE 2 STEP 1",
        "DFM WRAP W 1 1D H WIDTH 2 RECTLENGTH {} ANCHORSPACE 2 STEP 1",
        "DFM WRAP W 1 1D H WIDTH 2 RECTLENGTH MAX ANCHORSPACE {} STEP 1",
        "DFM WRAP W 1 1D H WIDTH 2 RECTLENGTH MAX ANCHORSPACE 2 {} STEP 1",
        "DFM WRAP W 1 1D H WIDTH 2 RECTLENGTH MAX ANCHORSPACE 2 STEP {}",
        *("DFM WRAP W 1 1D H WIDTH 2 RECTLENGTH MAX ANCHORSPACE 2 STEP 1 "+field
          for field in ("{}", "MINANCHOR {}", "MINLENGTH {}", "MINGAP {}", "DISTRIBUTE {}",
                        "EXTEND BY {}", "BLOCK {} Mask")),
    ]
    for form in forms:
        for expr, code, site in [
            ("ABS(95)" if "MAXANGLE" in form else "ABS(2)", None, None),
            ("ABS(2,3)", "arity", "ABS(2,3)"), ("NoSuch(1)", "function", "NoSuch(1)"),
            ("(2 < 3)", "expression", "(2 < 3)"),
            ("(1+SQRT(ABS(1,2)))", "arity", "ABS(1,2)"),
        ]:
            yield BASE+"Out="+form.format(expr), [("semantic.numeric."+code, site)] if code else []

    for stmt, code, site in [
        ("SHIFT E BY 2 3", "transform.layer_kind", "E"), ("SNAP E 2", "transform.layer_kind", "E"),
        ("SNAP W 3 (-1)", "drc.geometry_value", "(-1)"), ("SNAP W (1/2)", "drc.geometry_value", "(1/2)"),
        ("ROTATE (OFFGRID W 2) BY 7", "transform.layer_kind", "(OFFGRID W 2)"),
        ("DFM GROW E TARGETAREA 1 MINWIDTH 2 SPACE 3 STEP 4 ITERATIONS 60", "grow.layer_kind", "E"),
        ('DFM SHIFT EDGE W OUTSIDE BY 1', "shift_edge.layer_kind", "W"),
        ('DFM SHIFT EDGE [E] INSIDE BY ""', "shift_edge.property", '""'),
        ('DFM SHIFT EDGE E INSIDE BY Missing', "reference.scalar_undefined", "Missing"),
        ('DFM SHIFT EDGE [E] INSIDE BY 0 ENDSONLY 2 ""', "shift_edge.property", '""'),
        ('DFM SHIFT EDGE [E] OUTSIDE BY 0 SINGLE', "shift_edge.output", "SINGLE"),
        ('DFM SHIFT EDGE [E] OUTSIDE BY 1 OFFSET 0', "shift_edge.output", "OFFSET 0"),
        ('DFM SHIFT EDGE [E] INSIDE BY 1 EXTEND PRODUCED BY 2', "shift_edge.output", "EXTEND PRODUCED BY 2"),
        *(('DFM SHIFT EDGE E OUTSIDE BY 0 '+k, "shift_edge.output", k) for k in ("BOTH","CONFLICTS","ENDSONLY 2 ALL")),
        *(('DFM SHIFT EDGE E OUTSIDE BY 2 '+a+' '+b, "shift_edge.conflict", b)
          for a,b in (("SINGLE","EXTEND PRODUCED BY 2"),("OFFSET 2","SINGLE"),("SINGLE","OFFSET 1"))),
        ('DFM SHIFT EDGE [E] INSIDE BY 2 BOTH CONFLICTS', "shift_edge.conflict", "CONFLICTS"),
    ]:
        yield BASE+"Out="+stmt, [("semantic."+code, site)]
    for before, stmt, expected in (
        ("VARIABLE N .5", "SNAP W N", [("semantic.drc.geometry_value","N")]),
        ("VARIABLE N ENVIRONMENT", "SNAP W N", []),
        ("#IFDEF Flag\nVARIABLE N 0\n#ELSE\nVARIABLE N 2\n#ENDIF", "SNAP W N", []),
        ("#IFDEF Flag\nVARIABLE N 0\n#ELSE\nVARIABLE N 0\n#ENDIF", "SNAP W N", [("semantic.drc.geometry_value","N")]),
        ("VARIABLE N .5", 'DFM GROW W TARGETAREA "A" MINWIDTH "M" SPACE 1 STEP "S" ITERATIONS N',
         [("semantic.grow.iterations","N")]),
        ("VARIABLE N 0", "DFM WRAP W 1 2D H WIDTH 1 RECTLENGTH MAX ANCHORSPACE N STEP 2",
         [("semantic.wrap.spacing","N")]),
        ("Rot=ROTATE E BY -900", "SNAP Rot 1", [("semantic.transform.layer_kind","Rot")]),
        ("Rot=ROTATE W BY 720", "DFM SHIFT EDGE Rot INSIDE BY 1", [("semantic.shift_edge.layer_kind","Rot")]),
        ("Err=DFM SHIFT EDGE [E] INSIDE BY 2", 'DFM SHIFT EDGE [Err] OUTSIDE BY 1 ENDSONLY 2 "UseEnd"', []),
        ("Err=DFM SHIFT EDGE E INSIDE BY 2", "DFM SHIFT EDGE [Err] OUTSIDE BY 1 ENDSONLY 2 LEFT",
         [("semantic.shift_edge.ends_input","Err")]),
        ("VARIABLE NonPositive -2", 'DFM SHIFT EDGE E OUTSIDE BY NonPositive OFFSET (-1) EXTEND BY -1', []),
    ):
        yield BASE+before+"\nOut="+stmt, expected

    for op in ("DEANGLE W {}", "MAGNIFY W BY {}", "EXPAND TEXT pinMark W BY {}"):
        for pre, val, code in (
            ("", "-1", "drc.geometry_value"), ("", "0", "drc.geometry_value"),
            ("", "(1-1)", "drc.geometry_value"), ("", "(-2*3)", "drc.geometry_value"),
            ("VARIABLE Units 1\nVARIABLE N (Units-1)\n", "N", "drc.geometry_value"),
            ("VARIABLE N ENVIRONMENT\n", "N", None),
            ("#IFDEF F\nVARIABLE N -2\n#ELSE\nVARIABLE N 2\n#ENDIF\n", "N", None),
            ("#IFDEF F\nVARIABLE N -2\n#ELSE\nVARIABLE N -2\n#ENDIF\n", "N", "drc.geometry_value"),
            ("", ".001", None), ("RESOLUTION 4000\n", ".0005", "deangle.precision" if op.startswith("DEANGLE") else None),
            ("", "Missing", "reference.scalar_undefined"),
        ):
            yield BASE+pre+"Out="+op.format(val), [("semantic."+code,val)] if code else []
    for before, after, bad in (
        ("", "\nPRECISION 2 4000", False), ("PRECISION 100\n", "", True),
        ("#IFDEF Flag\nPRECISION 2000\n#ELSE\nPRECISION 1000\n#ENDIF\n", "", False),
        ("#IFDEF Flag\nPRECISION 1000\n", "\n#ELSE\nPRECISION 2000\n#ENDIF", True),
        ("#IFDEF Flag\nPRECISION 1000\n#ELSE\nPRECISION 1000\n#ENDIF\n", "", True),
        ("#ENCRYPT\nPRECISION 2000\n#ENDCRYPT\n", "", False),
        ("#IFDEF Flag\nINCLUDE external\n#ENDIF\n", "", False),
    ):
        yield BASE+before+"Out=DEANGLE W .0005"+after, [("semantic.deangle.precision",".0005")] if bad else []
    for layer,code in (("W",None),("0",None),("+2",None),("1048575",None),("1048576","layer_number"),
                       ("1.5","layer_number"),("-1","layer_number"),("(-1)","layer_number"),
                       ("E","original_layer"),("(COPY W)","original_layer")):
        yield BASE+"Out=EXPAND TEXT Mark "+layer+" BY 1", [("semantic.expand_text."+code,layer)] if code else []
    for stmt, code, site in (
        ("MAGNIFY E BY 2", "transform.layer_kind", "E"), ("DEANGLE E .01", "transform.layer_kind", "E"),
        ("DFM EXPAND EDGE W OUTSIDE BY 1", "expand_edge.layer_kind", "W"),
        ('DFM EXPAND EDGE E INSIDE BY ""', "expand_edge.property", '""'),
        ("DFM EXPAND EDGE E INSIDE BY -1", "expand_edge.distance", "-1"),
        ("DFM EXPAND EDGE E OUTSIDE BY (1-2)", "expand_edge.distance", "(1-2)"),
        ("DFM EXPAND EDGE E OUTSIDE BY 0 INSIDE BY 0 OFFSET 1", "expand_edge.offset_direction", "OFFSET 1"),
        ('DFM EXPAND EDGE E OUTSIDE BY "Tag" OFFSET 0 INSIDE BY 2', "expand_edge.offset_direction", "INSIDE BY 2"),
        ("DFM EXPAND EDGE E INSIDE BY 1 OFFSET 0 CORNER FILL", "expand_edge.corner", "CORNER FILL"),
        ("DFM EXPAND EDGE E INSIDE BY 1 CORNER FILL EXTEND BY -2", "expand_edge.corner", "EXTEND BY -2"),
        ("DFM EXPAND EDGE E INSIDE BY Missing", "reference.scalar_undefined", "Missing"),
    ):
        yield BASE+"Out="+stmt, [("semantic."+code,site)]
    for tail in ('INSIDE BY "Property Name" EXTEND BY -1 OFFSET (-2) UNMERGED', "OUTSIDE BY 0 INSIDE BY 0",
                 'INSIDE BY "Tag" OUTSIDE BY "p" CORNER FILL', "OUTSIDE BY 0 OFFSET -2"):
        yield BASE+"Out=DFM EXPAND EDGE E "+tail, []
    for pre,stmt,expected in (
        ("VARIABLE N -.2", "DFM EXPAND EDGE E INSIDE BY N", [("semantic.expand_edge.distance","N")]),
        ('P=DFM EXPAND EDGE E INSIDE BY 1', "DFM PROPERTY MERGE P [ V = 1 ]", [("semantic.property.unmerged","P")]),
        ('P=DFM EXPAND EDGE E INSIDE BY 1 UNMERGED', "DFM PROPERTY MERGE P [ V = 1 ]", []),
        ('P=EXPAND TEXT name BY .02', "DFM PROPERTY MERGE P [ V = 1 ]", [("semantic.property.unmerged","P")]),
        ('P=MAGNIFY W BY 1', "DFM EXPAND EDGE P INSIDE BY 0", [("semantic.expand_edge.layer_kind","P")]),
        ('P=DFM EXPAND EDGE E INSIDE BY 1 UNMERGED', "EXPAND TEXT Mark P BY 1", [("semantic.expand_text.original_layer","P")]),
    ):
        yield BASE+pre+"\nOut="+stmt, expected

    for form in ("SIZE W BY {}", "W SIZE BY 1 OUTSIDE OF Mask STEP {}"):
        for before, after, expr, bad in [
            ("", "", ".0005", True), ("RESOLUTION 250\n", "", ".003", False),
            ("PRECISION 100\n", "", ".003", True), ("", "\nPRECISION 2 4000", ".0005", False),
            ("PRECISION 100\n", "", "(.29*1)", False),
            ("VARIABLE Base .00025\nVARIABLE D (Base*2)\n", "", "D", True),
            ("VARIABLE D ENVIRONMENT\n", "", "D", False),
            ("", "\n#IFDEF Flag\nPRECISION 2000\n#ELSE\nPRECISION 2000\n#ENDIF", ".00025", True),
            ("", "\n#IFDEF Flag\nPRECISION 1000\n#ELSE\nPRECISION 2000\n#ENDIF", ".0005", False),
            ("#IFDEF Flag\nPRECISION 2000\n#ELSE\n", "\n#ENDIF", ".0005", True),
            ("#IFDEF Flag\nINCLUDE external\n#ELSE\n", "\n#ENDIF", ".0005", True),
            ("#IFDEF Flag\nINCLUDE external\n#ENDIF\n", "", ".0005", False),
            ("#ENCRYPT\nPRECISION 2000\n#ENDCRYPT\n", "", ".0005", False),
        ]:
            yield BASE+before+"Out="+form.format(expr)+after, [("semantic.size.precision", expr)] if bad else []
    for stmt, code, site in [
        ("SIZE E BY 1", "size.layer_kind", "E"), ("SIZE W BY 1 INSIDE OF E", "size.layer_kind", "E"),
        ("DFM SIZE E BY ExtProp", "dfm_size.layer_kind", "E"),
        ("DFM SIZE W BY ExtProp OUTSIDE OF E", "dfm_size.layer_kind", "E"),
        ("DFM SIZE W BY 0", "dfm_size.property", "0"), ("DFM SIZE W BY 2 STEP 1", "dfm_size.property", "2"),
        ("DFM SIZE W BY -1 STEP PerShape OVERUNDER AVG", "dfm_size.distance", "-1"),
        ("DFM SIZE W BY -1 STEP PerShape UNDEROVER", "dfm_size.distance", "-1"),
        ("DFM SIZE W BY PerShape STEP -1", "dfm_size.step", "-1"),
        ("DFM SIZE W BY PerShape BEVEL 1.5", "dfm_size.bevel", "1.5"),
        ("DFM SIZE W BY PerShape TRUNCATE -1", "dfm_size.truncate", "-1"),
        *(("DFM SIZE W BY PerShape "+m+" BEVEL 2", "dfm_size.bevel_conflict", "BEVEL 2")
          for m in ("UNDEROVER", "OVERUNDER MAX", "OVERLAP ONLY")),
        ("DFM SIZE W BY ExternalProperty INSIDE OF Unbound", "reference.undefined", "Unbound"),
    ]:
        yield BASE+"Out="+stmt, [("semantic."+code, site)]
    for tail in ('OrdinaryName', '"Property With Spaces"', "Group::MiXeD STEP 0", "MIN(1, 2) STEP ExternalName",
                 '((-0.5)) STEP PerShape INSIDE OF Mask BEVEL 2 ALLOW 45 TRUNCATE 0',
                 "PerShape STEP (0+0) OVERLAP ONLY", "0 STEP PerShape UNDEROVER",
                 "PerShape OVERUNDER MIN", "PerShape OVERUNDER MAX", "PerShape OVERUNDER AVG"):
        yield BASE+"Out=DFM SIZE W BY "+tail, []
