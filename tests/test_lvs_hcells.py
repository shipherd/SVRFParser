"""Typed cell lists and configuration-sensitive LVS flattening modes."""

import json
import os

from svrf_parser import ast, lvs_hcells, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


EXCLUDE = "LVS EXCLUDE HCELL"
FLATTEN = "LVS FLATTEN INSIDE CELL"
SYNTAX = "validation.parse_error"
MIXED = "semantic.lvs_hcells.mixed_flatten"


class LvsHcellsTests(CrossParserChecks):
    def directive(self, command, options, names=()):
        gap = " // continued\r\n  "
        head = gap.join(command.lower().split())
        body = gap.join([head, *options, *names])
        src = "  " + body + " // trailing"
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, command.split())
        self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2+len(body), body))
        fields = list(lvs_hcells.fields(node))
        self.assertEqual(fields, [("literal", arg) for arg in node.arguments])
        pos = 2 + len(head)
        for i, (arg, raw) in enumerate(zip(node.arguments, (*options, *names), strict=True)):
            pos += len(gap)
            self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (pos, pos+len(raw), raw))
            if i < len(options):
                want = ast.GeometryOption(raw.upper(), [])
            elif raw.startswith('"'):
                want = ast.StringLiteral(raw[1:-1])
            else:
                want = ast.TraceName(raw)
            self.assertTrue(arg.structurally_equal(want))
            pos += len(raw)

    def test_names_and_sides(self):
        names = ("BankSel.3", '"*Core*Aux*"', '"017"', '"NO"', 'Source::"Bit 2"', "Yes:7")
        self.directive(EXCLUDE, (), names)
        self.directive(EXCLUDE, (), ("yEs", "nO", "lAyOut", "sOUrce"))
        for sides in ((), ("laYout",), ("souRce",), ("Layout", "sourCe")):
            with self.subTest(sides=sides):
                self.directive(FLATTEN, sides, names)
                self.directive(FLATTEN, (*sides, "yEs"))
                if sides:
                    self.directive(FLATTEN, ("YeS", *sides))
        self.directive(FLATTEN, ("nO",))

    def test_qualified_command_words(self):
        for command, text, name in ((EXCLUDE, 'Layout\n::"Chip X"', 'Layout::"Chip X"'),
                                    (FLATTEN, "No /* gap */ : Layer", "No:Layer"),
                                    (FLATTEN + " LAYOUT", "Path::Unit", "Path::Unit"),
                                    (FLATTEN + " SOURCE", "Primary:Block", "Primary:Block")):
            with self.subTest(command=command, text=text):
                src = command + " " + text
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                field = node.arguments[-1]
                self.assertIsInstance(field, ast.TraceName)
                self.assertEqual((field.name, field.source_text), (name, text))
                self.assertEqual((field.start_offset, field.end_offset), (len(command)+1, len(src)))

    def test_additive_and_opposite_settings(self):
        exclusions = EXCLUDE + ' RowX "Buf*"\n' + EXCLUDE + " RowX"
        on = FLATTEN + " SOURCE YES"
        names = FLATTEN + " LAYOUT UnitK UnitK"
        off = FLATTEN + " NO"
        self.check("\n".join((exclusions, on, names, on, FLATTEN + ' "NO"', names)))
        self.check("\n".join((off, exclusions, off)))
        for enabled in (on, names, FLATTEN + " YES LAYOUT", FLATTEN + ' "NO"'):
            for left, right in ((enabled, off), (off, enabled)):
                with self.subTest(left=left, right=right):
                    src = "\n".join((left, exclusions, right))
                    self.trees(src)
                    self.check(src, MIXED, right)
                    self.check(src, MIXED, right, strict=False)

    def test_conditional_settings(self):
        on = FLATTEN + " RowK"
        off = FLATTEN + " NO"
        self.check("#IFDEF Opt\n" + on + "\n#ELSE\n" + off + "\n#ENDIF")
        self.check("#IFDEF Opt\n" + off + "\n#ENDIF\n#IFNDEF Opt\n" + on + "\n#ENDIF")
        partial = "#IFDEF Opt\n" + off + "\n#ENDIF\n" + on
        self.check(partial, MIXED, on, strict=False, severity="warning")
        self.check(partial, MIXED, on)
        both = "#IFDEF Opt\n" + on + "\n#ELSE\n" + FLATTEN + " YES\n#ENDIF\n" + off
        self.check(both, MIXED, off, strict=False)

    def test_boundaries(self):
        for row in (EXCLUDE + ' "Buf*"', FLATTEN + " SOURCE UnitK", FLATTEN + " YES",
                    FLATTEN + " YES LAYOUT", FLATTEN + " NO"):
            for tail in ("Layout = COPY 1", "No::Unit = COPY 1", "Yes { COPY 1 }",
                         "Source::Check { COPY 1 }", 'LAYOUT PATH "InputOne"', "SOURCE PRIMARY ChipX",
                         "HCELL TileX TileY", "LAYER Foil 2", "WireA AND WireB", "(WireA) NOT AND WireB",
                         "AND WireA WireB", EXCLUDE + " LowerK"):
                for gap in (" ", " // gap\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_invalid_names_and_modes(self):
        for prefix in (EXCLUDE, FLATTEN, FLATTEN + " LAYOUT SOURCE"):
            self.check(prefix + ' TileK ""', "semantic.directive.invalid_value", '""')
            for suffix, site in (("", ""), (" *Glob", "*"), (" UnitK*", "*"), (" 23", "23"),
                                 (" Leaf,Next", ","), (' Inner::"Bad', '"Bad'), (" Inner:Block::", "::"),
                                 (" (UnitK)", "("), (" [ name = 1 ]", "[")):
                with self.subTest(prefix=prefix, suffix=suffix):
                    self.check(prefix + suffix, SYNTAX, site)
        for suffix, site in (("LAYOUT", ""), ("SOURCE", ""), ("SOURCE LAYOUT YES", "LAYOUT"),
                             ("LAYOUT NO", "NO"), ("NO SOURCE", "SOURCE"), ("YES NO", "NO"),
                             ("NO NO", "NO"), ("YES YES", "YES"), ("YES UnitK", "UnitK"),
                             ("SOURCE SOURCE UnitK", "SOURCE"), ("LAYOUT YES SOURCE", "SOURCE"),
                             ("YES LAYOUT LAYOUT", "LAYOUT"), ("UnitK SOURCE", "SOURCE"),
                             ("UnitK\nYES", "YES"), ("UnitK NO", "NO")):
            with self.subTest(suffix=suffix):
                self.check(FLATTEN + " " + suffix, SYNTAX, site)

    def test_recovery(self):
        for bad, tail, site in ((EXCLUDE, "HCELL LeafK LeafS", "HCELL"),
                                (EXCLUDE + " Nest::", "Keep = COPY 1", "::"),
                                (EXCLUDE + " Leaf*Aux", "RuleK { COPY 1 }", "*"),
                                (FLATTEN + " LAYOUT", "Path = COPY 1", "Path"),
                                (FLATTEN + " SOURCE", "Primary { COPY 1 }", "Primary"),
                                (FLATTEN + " LAYOUT SOURCE", "LAYOUT PATH InputA", "LAYOUT"),
                                (FLATTEN + " YES NO", "WireA AND WireB", "NO"),
                                (FLATTEN + " NO [ Local = 1 ]", "LAYER Keep 3", "["),
                                (FLATTEN + " YES LAYOUT\nUnitK", "SOURCE PRIMARY TopK", "UnitK"),
                                (FLATTEN + " SOURCE\nSOURCE BadK", "(Foil) AND Wire", "SOURCE")):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, tail=tail, gap=gap):
                    src = bad + gap + tail
                    self.check(src, SYNTAX, site)
                    tree, ds = parse_with_diagnostics(src)
                    d, = ds
                    pos = src.rindex(site)
                    self.assertEqual((d.code, d.start_offset, d.end_offset),
                                     ("parser.parse_error", pos, pos+len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((b["type"], offsets(b)), (type(kept).__name__, (len(bad+gap), len(src))))
