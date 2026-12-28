"""Fill optimizer fields, expression roles, and statement boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DFM SPEC FILL OPTIMIZER"
INPUTS = "LAYER Data 1\nLAYER Region 2\nVARIABLE n 2\n"
BASE = HEAD + " Tune Data [AREA(_FILL_)]"
CODE = "semantic.dfm_optimizer."


class DfmSpecOptimizerTests(CrossParserChecks):
    def test_capture_options_and_spans(self):
        for gap in (" ", " // wrap\r\n  "):
            parts = ['"Case Label"', 'DaTa', 'Region', '[(AREA(Data) + AREA(_FILL_)) / AREA()]',
                     '[PROPERTY(Region, localLimit)]', 'toMax', 'NoEmpty n 8', 'Window 8 16',
                     'step n 4', 'Backup', gap.join("Inside of Layer By Polygon Region".split()),
                     'MERGED "Case A" "B"']
            src = INPUTS + gap.join([*HEAD.lower().split(), *parts])
            self.check(src)
            tree, _ = self.trees(src)
            node = tree.statements[-1]
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual((node.start_offset, node.end_offset), (len(INPUTS), len(src)))
            self.assertEqual([x.source_text for x in node.arguments], parts)
            name, data, region, formula, limit, *options = node.arguments
            self.assertEqual((name.value, data.name, region.name), ("Case Label", "DATA", "REGION"))
            self.assertIsInstance(formula, ast.BracketExpr)
            ratio, = formula.items
            self.assertIsInstance(ratio, ast.BinaryOp)
            self.assertEqual((ratio.op, ratio.left.op, ratio.right.name), ("/", "+", "AREA"))
            self.assertEqual(ratio.left.right.args[0].name, "_FILL_")
            call, = limit.items
            self.assertIsInstance(call, ast.FuncCall)
            self.assertEqual((call.name, call.args[0].name, call.args[1].value),
                             ("PROPERTY", "REGION", "localLimit"))
            self.assertEqual([x.kind for x in options], ["TOMAX", "NOEMPTY", "WINDOW", "STEP", "BACKUP",
                                                        "INSIDE OF LAYER BY POLYGON", "MERGED"])
            self.assertEqual([[v.source_text for v in opt.arguments] for opt in options],
                             [[], ["n", "8"], ["8", "16"], ["n", "4"], [], ["Region"], ['"Case A"', '"B"']])

    def test_goals_and_formulas(self):
        src = (INPUTS + HEAD + " Opt::Wide Data [IF(AREA(Data) > 0, AREA(_FILL_), n)]\n"
               "[n * .02] [.8] MAGNITUDE < .4 RELATIVE GRADIENT [.1] ABSOLUTE CORNER")
        tree, _ = self.trees(src)
        self.check(src)
        name, _, expr, lower, upper, mag, grad = tree.statements[-1].arguments
        self.assertIsInstance(name, ast.TraceName)
        self.assertEqual(name.name, "Opt::Wide")
        self.assertEqual((expr.items[0].name, lower.items[0].op, upper.items[0].value), ("IF", "*", .8))
        comparison, relative = mag.arguments
        self.assertIsInstance(comparison, ast.Constraint)
        self.assertEqual((comparison.op, comparison.value.value, relative.kind), ("<", .4, "RELATIVE"))
        self.assertEqual([x.source_text for x in grad.arguments], ["[.1]", "ABSOLUTE", "CORNER"])
        for goal in ("> n/8", ">= .1 < .8", "< .6 TOMAX NOEMPTY 2", "<= .8 TOMAX",
                     ">= .1 <= .8 TOMAX WINDOW 4 BACKUP", "[.5]", "[.5] TOMAX",
                     "> 0 WINDOW (n * 2) STEP n INSIDE OF LAYER Region MERGED ALL",
                     "MAGNITUDE [PROPERTY(Data, Weight)] RELATIVE GRADIENT < .1 CORNER",
                     "GRADIENT [1 / n] ABSOLUTE", "MAGNITUDE < .2"):
            with self.subTest(goal=goal):
                self.trees(BASE + " " + goal)
                self.check(INPUTS + BASE + " " + goal)

    def test_references(self):
        src = HEAD + ' Fit::"Wide Field" Metal::"Top Face" [AREA(Metal::"Top Face")+AREA(_FILL_)] > 0'
        tree, _ = self.trees(src)
        name, layer, formula, _ = tree.statements[0].arguments
        self.assertEqual(name.source_text, 'Fit::"Wide Field"')
        self.assertEqual((layer.name, formula.items[0].left.args[0].name), ("METAL::Top Face",)*2)
        self.check(INPUTS + BASE + " [missingLimit]", "semantic.reference.scalar_undefined", "missingLimit")
        self.check(INPUTS + BASE + " > 1 WINDOW missingSize", "semantic.reference.scalar_undefined", "missingSize")
        self.check(INPUTS + BASE + " > 1 INSIDE OF LAYER missingLayer", "semantic.reference.undefined", "missingLayer")
        self.check(INPUTS + HEAD + ' Tune "No Source" [AREA(_FILL_)] > 1',
                   "semantic.reference.undefined", '"No Source"')
        self.check(INPUTS + HEAD + " Tune Data data [AREA(_FILL_)] > 1", CODE+"input", "data")
        self.check(INPUTS + HEAD + " Tune Data [AREA(Region)+AREA(_FILL_)] > 1", CODE+"input", "Region")
        self.check(INPUTS + HEAD + " Tune Data [AREA(Data)] > 1", CODE+"fill", "[AREA(Data)]")
        self.check(INPUTS + BASE + " [AREA(_FILL_)]", CODE+"fill", "_FILL_")
        self.check(INPUTS + HEAD + " Tune Data [AREA(_FILL_) + PROPERTY(Data, V)] > 1",
                   CODE+"property", "PROPERTY(Data, V)")
        self.check(INPUTS + HEAD + " Tune Data [AREA(_FILL_) + ANGLE(Data)] > 1",
                   CODE+"measurement", "ANGLE(Data)")

    def test_semantic_sites(self):
        for tail, code, site in (
            ("", "goal", "[AREA(_FILL_)]"), (" < .7", "goal", "< .7"), (" > .1 TOMAX", "goal", "> .1"),
            (" < .8 TOMAX MAGNITUDE < .1", "goal", "TOMAX"), (" [.2] [.7] WINDOW 4", "goal", "WINDOW 4"),
            (" > .2 < .6 INSIDE OF LAYER Region", "goal", "INSIDE OF LAYER Region"),
            (" [.9] [.3]", "interval", "[.3]"), (" >= 4 <= n", "interval", "<= n"),
            (" > .1 WINDOW 4 9 STEP 2 n", "step", "n"), (" > .1 WINDOW 3 STEP n", "step", "n"),
            (" > 0 WINDOW 1 STEP 0", "dimension", "0"), (" < .8 TOMAX NOEMPTY -1", "dimension", "-1"),
            (" > .2 < .5 MAGNITUDE < .4", "magnitude", "< .4"), (" MAGNITUDE < 0", "magnitude", "< 0"),
            (" MAGNITUDE < .2 GRADIENT < .2", "gradient", "< .2"),
        ):
            with self.subTest(tail=tail):
                self.check(INPUTS + BASE + tail, CODE+code, site)

    def test_syntax_sites(self):
        for fields, site in (("", ""), ('"" M [0]', '""'), ("Fit [0]", "["), ("Fit M []", "]"),
                             ("Fit M [AREA(M) 2]", "2"), ("Fit M [AREA(M)", "")):
            self.check(HEAD + (" " + fields if fields else ""), "validation.parse_error", site)
        for fields, site in (
            ("== 1", "=="), ("[.2] [.5] [.7]", "["), ("> 0 [1]", "["), ("> .1 <= .5 > .4", ">"),
            ("> 0 STEP 2", "STEP"), ("> 0 NOEMPTY 2", "NOEMPTY"), ("> 1 BACKUP", "BACKUP"),
            ("< .8 TOMAX NOEMPTY 1 2 3", "3"), ("> 0 WINDOW STEP 1", "STEP"),
            ("> 0 WINDOW 2 BACKUP STEP 1", "STEP"), ("> 0 WINDOW 2 WINDOW 3", "WINDOW"),
            ("> 1 INSIDE OF LAYER BY Region", "Region"), ("> 1 MERGED Word", "Word"),
            ('> 1 MERGED ALL "extra"', '"extra"'), ("MAGNITUDE <= .2", "<="),
            ("MAGNITUDE < 1 CORNER", "CORNER"), ("GRADIENT < .1 MAGNITUDE < .3", "MAGNITUDE"),
            ("GRADIENT < .1 ABSOLUTE RELATIVE", "RELATIVE"),
        ):
            with self.subTest(fields=fields):
                self.check(BASE + " " + fields, "validation.parse_error", site)

    def test_neighboring_statements(self):
        for row in (BASE + " > 0 WINDOW 2", BASE + ' > 0 MERGED "pair"', BASE + " GRADIENT < .1"):
            for tail in ("STEP = COPY Data", "Window::dest = COPY Data", "GRADIENT { COPY Data }",
                         "Region AND Data", "Data INSIDE Region", "(Data) INSIDE Region",
                         "CORNER OR Data", "LAYER Kept 3", BASE + " > .1"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        left, right = tree.statements
                        self.assertEqual((left.source_text, right.source_text), (row, tail))
        for suffix in ('"OPTIMIZER"', 'Optimizer2', 'main OPTIMIZER Tune'):
            node, = parse("DFM SPEC FILL " + suffix, strict=True).statements
            self.assertFalse(isinstance(node, ast.Directive) and node.keywords == HEAD.split())

    def test_recovery(self):
        for bad in (HEAD + " Fit M [", HEAD + " Fit M [AREA(_FILL_)", BASE + " > 1 WINDOW",
                    BASE + " > 1 WINDOW 1\n+", BASE + " > 1 MERGED", BASE + " GRADIENT <",
                    BASE + " > 1 INSIDE OF LAYER Region INSIDE OF LAYER Region",
                    BASE + " > 1 INSIDE OF LAYER BY POLYGON", BASE + " > 1 WINDOW 2 WINDOW 3"):
            for tail in ("STEP = COPY Data", "Data AND Region", "LAYER X 1", "Check { COPY Data }"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        src = bad + gap + tail
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        left, right = tree.statements
                        self.assertIsInstance(left, ast.ErrorNode)
                        self.assertEqual((left.source_text, right.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            first, last = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((first["type"], offsets(first)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((last["type"], offsets(last)), (type(right).__name__, (len(bad+gap), len(src))))

    def test_dangling_qualifier(self):
        tail = "Kept = COPY Data"
        for bad in (HEAD + " Fit::", HEAD + " Fit Data::", BASE + " > 1 WINDOW n::",
                    BASE + " > 1 INSIDE OF LAYER Region::"):
            src = bad + "\n" + tail
            self.check(src, "validation.parse_error", "::")
            tree, diagnostics = parse_with_diagnostics(src)
            self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
            self.assertEqual([x.source_text for x in tree.statements], [bad, tail])
