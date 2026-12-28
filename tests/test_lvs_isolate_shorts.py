"""Short isolation options, text selectors, recovery and guarded settings."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS ISOLATE SHORTS"
SYNTAX = "validation.parse_error"


class LvsIsolateShortsTests(CrossParserChecks):
    def test_modes_and_option_spans(self):
        for options in (["nO"], ["yEs"], ["YES", "bY hCell Also", "by Layer", "No Contacts", "Unmerged", "Flat"],
                        ["Yes", "By Layer Also", "BY CELL", "Accumulate", "Cell Primary"],
                        ["YES", "BY CELL ALSO", "BY LAYER ALSO", "CELL ALL"]):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(options=options, gap=gap):
                    body = gap.join((HEAD.lower() + " " + " ".join(options)).split())
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                    for field, phrase in zip(node.arguments, options, strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments), (phrase.upper(), []))
                        raw = gap.join(phrase.split())
                        self.assertEqual(field.source_text, raw)
                        self.assertEqual((field.start_offset, field.end_offset),
                                         (src.index(raw), src.index(raw)+len(raw)))

    def test_connectivity_names_are_literals(self):
        names = ['"MiXeD /Path[4]"', "Tile/Branch?", "Net/Pin", "Cell/Lo?", "?Drive?Q", "?", "007", "lvs_Power_Name",
                 "LvS_Ground_Name", '"CELL"', '"FLAT"']
        for op, marker in (("&&", "Name"), ("||", "!nAme"), ("&&", "!\n NAME")):
            with self.subTest(op=op, marker=marker):
                body = marker + "\n " + " ".join(names)
                src = HEAD + " YES UNMERGED CELL ALL " + op + "\n" + body
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual([a.kind for a in node.arguments],
                                 ["YES", "UNMERGED", "CELL ALL", op, "!NAME" if "!" in marker else "NAME"])
                operator, selection = node.arguments[-2:]
                self.assertEqual(operator.source_text, op)
                self.assertEqual(selection.source_text, body)
                roles = annotate_expression_contexts(tree)
                cursor = selection.start_offset
                for item, name in zip(selection.arguments, names, strict=True):
                    start = src.index(name, cursor)
                    cursor = start+len(name)
                    self.assertEqual((item.start_offset, item.end_offset), (start, cursor))
                    self.assertEqual(item.source_text, name)
                    if name.startswith('"'):
                        self.assertIsInstance(item, ast.StringLiteral)
                        self.assertEqual(item.value, name[1:-1])
                        self.assertEqual(roles.semantic_context_for(item), "literal")
                    else:
                        self.assertIsInstance(item, ast.TraceName)
                        self.assertEqual(item.name, name)
        self.check(HEAD + ' YES CELL ALL || NAME ""', "semantic.directive.invalid_value", '""')

    def test_invalid_syntax(self):
        for suffix, site in (
            ("", ""), (" ON", "ON"), (' "YES"', '"YES"'), (" 1", "1"), (" YES_EXTRA", "YES_EXTRA"),
            (" NO YES", "YES"), (" NO BY LAYER", "BY"), (" NO FLAT", "FLAT"), (" YES YES", "YES"),
            (" YES NO", ""), (" YES NO CONTACT", "CONTACT"), (" YES BY", ""), (" YES BY NETS", "NETS"),
            (" YES ALSO", "ALSO"), (" YES BY LAYER ALSO ALSO", "ALSO"), (" YES BY CELL BY HCELL", "BY"),
            (" YES BY HCELL ALSO BY CELL", "BY"), (" YES BY LAYER BY LAYER", "BY"),
            (" YES NO CONTACTS NO CONTACTS", "NO"), (" YES UNMERGED\nUNMERGED", "UNMERGED"),
            (" YES ACCUMULATE ACCUMULATE", "ACCUMULATE"), (" YES CELL", ""), (" YES CELL OTHER", "OTHER"),
            (" YES CELL ALL FLAT", "FLAT"), (" YES FLAT CELL PRIMARY", "CELL"),
            (" YES NAME MiX", "NAME"), (" YES || NAME MiX", "||"), (" YES CELL ALL NAME ? ", "NAME"),
            (" YES CELL ALL &&", ""), (" YES CELL ALL || !", ""), (" YES CELL ALL || MiX", "MiX"),
            (" YES CELL PRIMARY && !NAME", ""), (" YES CELL ALL && NAME A,B", ","),
            (" YES CELL ALL && NAME A UNMERGED", "UNMERGED"), (" YES CELL ALL || NAME [ x = 1 ]", "["),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, SYNTAX, site)
        self.check(HEAD + " YES ACCUMULATE FLAT", "semantic.directive.argument_shape", "FLAT")

    def test_similar_heads_are_not_typed(self):
        for src in ("LVS ISOLATE SHORT YES", "LVS ISOLATE SHORTS_EXTRA NO", "LVS ISOLATED SHORTS ON"):
            with self.subTest(src=src):
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertNotEqual(node.keywords, HEAD.split())
                self.assertEqual(node.source_text, src)

    def test_adjacent_statements(self):
        for suffix in (" NO", " YES", " YES BY LAYER", " YES CELL ALL || NAME Sense?"):
            for following in ("BY = COPY Wire", "CELL::Kept = COPY Wire", "ALSO { COPY Wire }", "FLAT AND Other",
                              "Wire AND Other", "(Wire AND Foil) AND Other", "LAYER Kept 3",
                              "HCELL Child Mirror", HEAD + " NO"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, following=following, gap=gap):
                        body = HEAD + suffix
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))

    def test_recovery(self):
        for suffix, site in (("", None), (" YES BY", None), (" YES CELL PRIMARY && !NAME", None),
                             (" BAD BY LAYER", "BAD"), (" YES BY CELL BY HCELL", "BY"),
                             (" YES CELL ALL || NAME [ x = 0 ]", "[")):
            for following, first in (("LAYER Wire 3", "LAYER"), ("HCELL LeftA RightB", "HCELL"),
                                     ("LAYER RESOLUTION Wire 10", "LAYER"), ("LAYER MAP 9 DATATYPE 2 7", "LAYER"),
                                     ("CELL::Kept = COPY Wire", "CELL"), ("NAME { COPY Wire }", "NAME"),
                                     ("Wire AND Foil", "Wire"), (HEAD + " NO", "LVS")):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, following=following, gap=gap):
                        body = HEAD + suffix
                        src = body + gap + following
                        self.check(src, SYNTAX, site or first)
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body+gap), len(src))))

    def test_once_per_configuration(self):
        a, b = HEAD + " YES BY HCELL", HEAD.lower() + " no"
        code = "semantic.lvs_isolate_shorts.duplicate"
        self.check(a + "\n" + b, code, b)
        split = f"#IFDEF Mode\n{a}\n#ELSE\n{b}\n#ENDIF"
        self.check(split)
        self.check(split + "\n" + a, code, a)
        self.check(f"#IFDEF Mode\n{a}\n#ENDIF\n{b}", code, b, strict=False, severity="warning")

    def test_layout_format(self):
        code = "semantic.lvs_isolate_shorts.layout"
        a = HEAD + " YES CELL ALL"
        self.check("LAYOUT SYSTEM GDSII\n" + a)
        self.check("LAYOUT SYSTEM SPICE\n" + HEAD + " NO")
        self.check(a + "\nLAYOUT SYSTEM CNET", code, "YES")
        self.check("LAYOUT SYSTEM SPICE\n" + a, code, "YES")
        self.check("#IFDEF Spice\nLAYOUT SYSTEM SPICE\n#ELSE\n" + a + "\n#ENDIF")
        self.check("#IFDEF Spice\nLAYOUT SYSTEM SPICE\n#ENDIF\n" + a, code, "YES",
                   strict=False, severity="warning")
