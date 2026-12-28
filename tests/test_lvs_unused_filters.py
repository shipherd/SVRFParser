"""Named filter grammar, statement ownership and configuration coverage."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.lvs_unused_filters import fields
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CONFIG = "LVS CONFIGURE UNUSED FILTER"
APPLY = "LVS APPLY UNUSED FILTER"
PREFIX = "semantic.lvs_unused_filters."
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"


class LvsUnusedFiltersTests(CrossParserChecks):
    def test_option_vocabulary_and_accumulation(self):
        flags = ("AB AC AD AE AF AG AH AI AJ AK B C D E EG F FF FG FY G GF GG GY H I IH INV J K KF "
                 "L M MG N NP O P Q RB RC RD RE RF RG S T U V YB YC ZB ZC ZD ZE").split()
        rows = [CONFIG + " SetX " + flag.lower() for flag in flags]
        src = "\n".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        for node, row, flag in zip(tree.statements, rows, flags, strict=True):
            name, option = node.arguments
            self.assertIsInstance(name, ast.TraceName)
            self.assertEqual((name.name, node.source_text), ("SetX", row))
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, option.source_text, option.arguments), (flag, flag.lower(), []))
            self.assertEqual(option.end_offset, node.end_offset)

    def test_optional_fields_and_empty_filter(self):
        for option in ("", "ih"):
            for side in ("", "layout", "SOURCE", "layout Source"):
                with self.subTest(option=option, side=side):
                    words = (option + " " + side).split()
                    row = " ".join([CONFIG, "Scope", *words])
                    src = row + " // end\n" + APPLY + " scope CELL LIST Batch\nLVS CELL LIST Batch Leaf"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node = tree.statements[0]
                    self.assertEqual(node.source_text, row)
                    self.assertEqual([a.kind for a in node.arguments[1:]], [w.upper() for w in words])
                    self.assertEqual([a.source_text for a in node.arguments[1:]], words)

    def test_selectors_and_located_names(self):
        parts = ["dEvices // type\r\n mN ( /*model*/ Tech::\nLayer )", 'DEVICES "Long Type" ("Fast Model")',
                 'devices Devices::\nElement (Unit::"Slow Model")', "DEVICES R"]
        gap = " // wrap\r\n "
        config = gap.join(["lVs", "configure unused", "FILTER", "Area::\nGate", "p", "lAyOut", "SOURCE", *parts])
        scope = 'Cell /* break */\n LiSt "Scope Set"'
        use = APPLY + ' "AREA::gate" ' + scope
        src = config + "\n" + use + '\nLVS CELL LIST SOURCE "scope set" Branch'
        tree, _ = self.trees(src)
        self.check(src)
        first, second, _ = tree.statements
        for node, command, text in ((first, CONFIG, config), (second, APPLY, use)):
            self.assertEqual((node.keywords, node.source_text), (command.split(), text))
            self.assertEqual(list(fields(node)), [("literal", a) for a in node.arguments])
        name, flag, layout, source, *groups = first.arguments
        self.assertEqual((name.name, name.source_text), ("Area::Gate", "Area::\nGate"))
        self.assertEqual([a.kind for a in (flag, layout, source)], ["P", "LAYOUT", "SOURCE"])
        pairs = [("mN", "Tech::\nLayer"), ('"Long Type"', '"Fast Model"'),
                 ("Devices::\nElement", 'Unit::"Slow Model"'), ("R", None)]
        for group, part, (component, subtype) in zip(groups, parts, pairs, strict=True):
            start = src.index(part)
            self.assertIsInstance(group, ast.GeometryOption)
            self.assertEqual((group.kind, group.source_text), ("DEVICES", part))
            self.assertEqual((group.start_offset, group.end_offset), (start, start+len(part)))
            selector, = group.arguments
            self.assertIsInstance(selector, ast.DeviceSelector)
            self.assertEqual((selector.start_offset, selector.end_offset),
                             (src.index(component, start), start+len(part)))
            for atom, raw in ((selector.component_type, component), (selector.component_subtype, subtype)):
                if raw is None:
                    self.assertIsNone(atom)
                    continue
                pos = src.index(raw, start)
                self.assertEqual((atom.start_offset, atom.end_offset, atom.source_text), (pos, pos+len(raw), raw))
                if raw.startswith('"'):
                    self.assertIsInstance(atom, ast.StringLiteral)
                    self.assertEqual(atom.value, raw[1:-1])
                else:
                    self.assertIsInstance(atom, ast.TraceName)
                    self.assertEqual(atom.name, raw.replace("\n", ""))
        ref, cells = second.arguments
        self.assertEqual((ref.value, ref.source_text), ("AREA::gate", '"AREA::gate"'))
        self.assertEqual((cells.kind, cells.source_text), ("CELL LIST", scope))
        target, = cells.arguments
        self.assertEqual((target.value, target.start_offset, target.end_offset),
                         ("Scope Set", src.index('"Scope Set"'), src.index(scope)+len(scope)))

    def test_forward_references_and_namespaces(self):
        for name in ("Bank::Local", "Split.part-2", '"Scoped Group"'):
            with self.subTest(name=name):
                src = "\n".join((APPLY + " " + name + " CELL LIST " + name,
                                 CONFIG + " " + name.lower() + " DEVICES Kit(Tuned)",
                                 "LVS CELL LIST LAYOUT SOURCE " + name.lower() + " Base",
                                 CONFIG + " " + name + " AF", APPLY + " " + name + " CELL LIST Other",
                                 "LVS CELL LIST Other Extra"))
                self.trees(src)
                self.check(src)
        use = APPLY + " Missing CELL LIST Absent"
        src = CONFIG + " Absent\nLVS CELL LIST Missing Leaf\nLAYOUT CELL LIST Absent Pin\n" + use
        self.check_diagnostics(src, [(PREFIX+code, "error", src.rindex(site), src.rindex(site)+len(site))
                                     for code, site in (("filter", "Missing"), ("cell_list", "Absent"))])

    def test_configuration_paths(self):
        config = CONFIG + " Choice INV"
        cells = "LVS CELL LIST PoolSet Leaf"
        use = APPLY + ' "CHOICE" CELL LIST poolset'
        for provider, other, code, site in ((config, cells, "filter", '"CHOICE"'), (cells, config, "cell_list", "poolset")):
            with self.subTest(provider=provider):
                partial = f"{other}\n#IFDEF Switch\n{provider}\n#ENDIF\n"
                self.check(partial + use, PREFIX+code, site, strict=False, severity="warning")
                self.check(partial + use, PREFIX+code, site)
                self.check(partial + "#IFDEF Switch\n" + use + "\n#ENDIF")
                self.check(partial + "#IFNDEF Switch\n" + use + "\n#ENDIF", PREFIX+code, site, strict=False)
                self.check(f"{other}\n#IFDEF Switch\n{provider}\n#ELSE\n{provider}\n#ENDIF\n{use}")
        setup = f"{config}\n{cells}\n{CONFIG} Alternate\n"
        other = APPLY + " Alternate CELL LIST PoolSet"
        for prior in (other, use):
            self.check(setup + prior + "\n" + use, PREFIX+"duplicate", "poolset")
        partial = setup + "#IFDEF Mode\n" + other + "\n#ENDIF\n" + use
        self.check(partial, PREFIX+"duplicate", "poolset", strict=False, severity="warning")
        branches = setup + f"#IFDEF Mode\n{other}\n#ELSE\n{use}\n#ENDIF"
        self.check(branches)
        self.check(branches + "\n" + use, PREFIX+"duplicate", "poolset")

    def test_invalid_arguments(self):
        for body, site in (
            ("", ""), (" 42", "42"), (" LAYOUT", "LAYOUT"), (" DEVICES P", "DEVICES"),
            (" Tag AA", "AA"), (" Tag ZZ", "ZZ"), (" Tag A", "A"), (" Tag R", "R"),
            (' Tag "AB"', '"AB"'), (" Tag AB::Suffix", "AB"), (" Tag AB INV", "INV"),
            (" Tag AG PROPERTY Cost > 0", "PROPERTY"), (" Tag SOURCE LAYOUT", "LAYOUT"),
            (" Tag LAYOUT LAYOUT", "LAYOUT"), (" Tag SOURCE AB", "AB"),
            (" Tag DEVICES", ""), (" Tag DEVICES DEVICES", "DEVICES"), (" Tag DEVICES P SOURCE", "SOURCE"),
            (" Tag DEVICES 7", "7"), (" Tag DEVICES (Fast)", "("), (" Tag DEVICES P()", ")"),
            (" Tag DEVICES P(9)", "9"), (" Tag DEVICES P(Low High)", "High"),
            (" Tag DEVICES P(Low)(High)", "("), (" Tag DEVICES P(Low", ""), (" Tag DEVICES P(Sub::)", "::"),
            (" Tag DEVICES X, Y", ","), (" Tag DEVICES X[gate=p]", "["),
        ):
            with self.subTest(body=body):
                self.check(CONFIG + body, SYNTAX, site)
        for body, site in (
            ("", ""), (" CELL LIST Site", "CELL"), (" Tag", ""), (" Tag CELL", ""),
            (" Tag LIST Site", "LIST"), (" Tag CELL Site", "Site"), (" Tag CELL LIST", ""),
            (" Tag CELL LIST::Scope", "LIST"), (" Tag CELL LIST Site More", "More"),
            (" Tag CELL LIST Site CELL LIST Other", "CELL"), (" Tag CELL LIST Site::", "::"),
        ):
            with self.subTest(body=body):
                self.check(APPLY + body, SYNTAX, site)
        for row in (CONFIG + ' ""', CONFIG + ' SetX DEVICES ""', CONFIG + ' SetX DEVICES Box("")',
                    CONFIG + ' SetX\n' + APPLY + ' SetX CELL LIST ""',
                    'LVS CELL LIST Bin Leaf\n' + APPLY + ' "" CELL LIST Bin'):
            self.trees(row)
            self.check(row, INVALID, '""')

    def test_boundaries(self):
        for row in (CONFIG + " SetX", CONFIG + " SetX SOURCE", CONFIG + " SetX INV DEVICES MN(Short)",
                    APPLY + " SetX CELL LIST Bin"):
            for tail in ("AG = COPY Base", "Devices::Next = COPY Base", "Source { COPY Base }", "RC AND Top",
                         "1 AND Base", "(Base) AND Top", "AND Base Top", "COPY Base", "LAYER Upper 9",
                         'LAYOUT PATH "local"', "SOURCE PRIMARY Top", CONFIG + " Elsewhere"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, tail))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(row), len(row+gap)))

    def test_recovery(self):
        for bad, site in (
            (CONFIG, None), (CONFIG + " SetX DEVICES", None), (CONFIG + " SetX DEVICES MN(\nSlow", None),
            (CONFIG + " SetX DEVICES MN()\nDEVICES Box", ")"), (CONFIG + " SetX DEVICES MN(Bad::", "::"),
            (CONFIG + " SetX BAD\n[pin=gate]", "BAD"), (CONFIG + " SetX SOURCE\nSOURCE", "SOURCE"),
            (APPLY + " SetX CELL", None), (APPLY + " SetX CELL LIST", None), (APPLY + " SetX CELL LIST Bad:", ":"),
        ):
            for tail in ("Next = COPY Base", "LAYER Upper 9", "1 AND Base", 'LAYOUT PATH "local"',
                         "Next { COPY Base }", CONFIG + " Another"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        src = bad + gap + tail
                        pos = bad.rindex(site) if site else len(bad+gap)
                        end = pos + len(site or tail.split()[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, end)])
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                         [("parser.parse_error", pos, end)])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(bad))),
                                              (type(kept).__name__, (len(bad+gap), len(src)))])
