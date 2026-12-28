"""Typed property mapping, initialization programs and statement ownership."""

from svrf_parser import ast, parse
from tests.parser_checks import CrossParserChecks


MAP = "LVS PROPERTY MAP "
INIT = "LVS PROPERTY INITIALIZE "
CODE = "semantic.lvs_property."


class LvsPropertyMap(CrossParserChecks):
    def test_spice_field_and_side_boundary(self):
        src = ('lvs property map\nTrMix\n"Target"\n"db key"\n(\nw\n)\nsource\n'
               'LAYOUT PRIMARY top\nSOURCE PRIMARY schematic')
        tree, _ = self.trees(src)
        node, layout, source = tree.statements
        self.assertEqual(node.keywords, MAP.split())
        self.assertIsNone(node.property_block)
        device, target, field, side = node.arguments
        self.assertIsInstance(field, ast.FilterProperty)
        self.assertEqual(field.constraints, [])
        self.assertIsInstance(side, ast.GeometryOption)
        self.assertEqual((side.kind, side.arguments), ("SOURCE", []))
        for item, kind, spelling in (
            (device, ast.TraceName, "TrMix"), (target, ast.StringLiteral, '"Target"'),
            (field.property_name, ast.StringLiteral, '"db key"'), (field.parameter, ast.TraceName, "w"),
        ):
            self.assertIsInstance(item, kind)
            self.assertEqual(item.name if kind is ast.TraceName else item.value, spelling.strip('"'))
            self.assertEqual((item.start_offset, item.end_offset), (src.index(spelling), src.index(spelling)+len(spelling)))
        self.assertEqual(src[field.start_offset:field.end_offset], '"db key"\n(\nw\n)')
        self.assertEqual((side.start_offset, side.end_offset), (src.index("source"), src.index("\nLAYOUT")))
        self.assertEqual((node.start_offset, node.end_offset), (0, side.end_offset))
        self.assertEqual(layout.keywords, ["LAYOUT", "PRIMARY"])
        self.assertEqual(source.keywords, ["SOURCE", "PRIMARY"])
        self.check(src)

    def test_one_to_one_per_device_and_database(self):
        rows = [MAP + f'R prop{i} "fields"({p}) LAYOUT' for i, p in enumerate("wLrCaP")]
        rows += [MAP + 'R prop0 "fields"(W) SOURCE', MAP + 'C prop0 "fields"(W) LAYOUT']
        src = "\n".join(rows)
        self.trees(src)
        self.check(src)
        for suffix, code, site in (
            ('r "PROP0" "fields"(w) layout', "duplicate_target", '"PROP0"'),
            ('R prop0 "other" layout', "duplicate_target", "prop0"),
            ('R another "FIELDS"(W) layout', "duplicate_input", '"FIELDS"(W)'),
        ):
            with self.subTest(code=code, field=site):
                self.check(src + "\n" + MAP + suffix, CODE + code, site)

    def test_selector_program_and_controls(self):
        src = ('lvs property initialize\n"Resistor"\n(\nPoly\n)\n[\nprop gain, temp\n'
               'debug 1-3, 5\nwarn\ngain=7\ntemp=2\n]\nLAYER after 9')
        tree, _ = self.trees(src)
        node, layer = tree.statements
        self.assertIsInstance(layer, ast.LayerDef)
        self.assertEqual(node.keywords, INIT.split())
        selector, original = node.arguments
        self.assertIsInstance(selector, ast.DeviceSelector)
        self.assertEqual(selector.component_type.value, "Resistor")
        self.assertEqual(selector.component_subtype.name, "Poly")
        self.assertEqual(src[selector.start_offset:selector.end_offset], '"Resistor"\n(\nPoly\n)')
        block = node.property_block
        self.assertIsInstance(block, ast.PropertyBlock)
        self.assertEqual((block.start_offset, block.end_offset), (src.index("["), src.index("]")+1))
        self.assertEqual(node.end_offset, block.end_offset)
        self.assertEqual(original, src[block.start_offset:block.end_offset])
        self.assertEqual(block.properties, ["GAIN", "TEMP"])
        decl, debug, warn = block.controls
        self.assertEqual((decl.kind, warn.kind, warn.arguments), ("PROPERTY", "WARN", []))
        self.assertEqual([x.name for x in decl.arguments], ["gain", "temp"])
        self.assertIsInstance(debug, ast.DeviceDebug)
        self.assertEqual([(lo.value, hi.value if hi else None) for lo, hi in debug.ranges], [(1, 3), (5, None)])
        self.assertEqual([src[x.start_offset:x.end_offset] for x in block.controls],
                         ["prop gain, temp", "debug 1-3, 5", "warn"])
        self.assertEqual([(x.name, x.expression.value) for x in block.body], [("GAIN", 7), ("TEMP", 2)])
        self.check(src)

    def test_selector_specificity_and_branches(self):
        body = ("[\nPROPERTY z\norig=inp_num_val(z)\n"
                "IF (is_missing(orig)) { z=0 } ELSE IF (orig<0) { z=abs(orig) } ELSE { z=pow(orig,2) }\n]")
        src = "\n".join(INIT + name + " " + body for name in ("R", "R(thin)", "R(wide)", "C(thin)"))
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + INIT + 'r("THIN") ' + body, CODE+"duplicate_initialize", 'r("THIN")')
        missing = INIT + "R " + body.replace("z=abs(orig)", "tmp=abs(orig)")
        start = missing.index("z")
        self.check_diagnostics(missing, [(CODE+"unassigned", "error", start, start+1)])

    def test_disjoint_arms(self):
        first = MAP + 'D area "db" LAYOUT'
        second = MAP + 'D area "other" LAYOUT'
        src = f"#IFDEF MODE\n{first}\n#ELSE\n{second}\n#ENDIF"
        self.trees(src)
        self.check(src)

    def test_semantic_sites(self):
        for src, code, site in (
            (MAP+'R q "bag"(z) layout', "parameter", "z"),
            (MAP+'R q "bag"(width) source', "parameter", "width"),
            (INIT+"R [PROPERTY gain, GAIN\ngain=2]", "duplicate_property", "GAIN"),
            (INIT+"R [PROPERTY x, absent\nx=1]", "unassigned", "absent"),
            (INIT+"R [PROPERTY x\nx=input_numeric_value(missing)]", "input", "missing"),
            (INIT+"R [PROPERTY x\nx=input_numeric_value(x+1)]", "input", "x+1"),
            (INIT+"R [PROPERTY x\nx=is_missing()]", "function_arity", "is_missing()"),
            (INIT+"R [PROPERTY x\nx=pow(1)]", "function_arity", "pow(1)"),
            (INIT+"R [PROPERTY x\nx=length(x)]", "function", "length(x)"),
            (INIT+"R [PROPERTY x\nx=1\nWARN\n]", "statement", "WARN"),
            (INIT+"R [PROPERTY x\nx=1\nPROPERTY y\ny=2]", "declaration", "PROPERTY y"),
        ):
            with self.subTest(code=code, site=site):
                self.check(src, CODE+code, site)

    def test_syntax_sites(self):
        for src, token in (
            (MAP+'R(t) width "db" LAYOUT', "("),
            (MAP+"R width SOURCE", "SOURCE"),
            (MAP+"R width 123 SOURCE", "123"),
            (MAP+'R width "db" LAYOUT SOURCE', "SOURCE"),
            (MAP+'R width "db"(w SOURCE', "SOURCE"),
            (MAP+'R width "db"() SOURCE', ")"),
            (MAP+'R width "db" SOURCE other', "other"),
            (INIT+"R () [PROPERTY x x=1]", ")"),
            (INIT+"R []", "]"),
            (INIT+"R [x=1]", "x"),
            (INIT+"R [PROPERTY x(w) x=1]", "("),
            (INIT+"R [PROPERTY x, y=2]", "y"),
            (INIT+"R [PROPERTY x\nPROPERTY y\nx=1]", "PROPERTY"),
            (INIT+"R [PROPERTY x\nWARN\nDEBUG 2\nx=1]", "DEBUG"),
            (INIT+"R [PROPERTY x\nDEBUG 6-4\nx=1]", "4"),
            (INIT+"R [PROPERTY x x=1] [PROPERTY y y=2]", "["),
        ):
            with self.subTest(case=src):
                self.check(src, "validation.parse_error", token)

    def test_recovery_boundaries(self):
        for bad, tail, token in (
            (MAP+'R width "db"', "SOURCE PRIMARY demo", "SOURCE"),
            (MAP+'R width', 'LAYOUT PATH "design"', "LAYOUT"),
            (INIT+"R", "LAYER next 1", "LAYER"),
            (INIT+"R () [PROPERTY v\nv=3]", "LAYER next 1", ")"),
            (INIT+"R [PROPERTY x(w)\nx=1]", "LAYER next 1", "("),
            (INIT+"R [PROPERTY x\nx=1", "LAYER next 1", "["),
        ):
            with self.subTest(case=bad):
                src = bad + "\n" + tail
                start = src.rindex(token)
                self.check_diagnostics(src, [
                    ("semantic.error_node", "error", 0, len(bad)),
                    ("parser.parse_error", "warning", start, start+len(token)),
                ], strict=False)
                error, following = parse(src).statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(following.start_offset, len(bad)+1)
