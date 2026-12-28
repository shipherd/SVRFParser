import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


OP = "DFM PATTERN MEASURE"
DEFS = "LAYER TraceA 3\nLAYER TraceB 4\nLAYER ViaCore 5\nVARIABLE Pad 0.7\nVARIABLE Rise 0.8\n"
HEAD = "TraceA TraceB SEED ViaCore HALO 3.75 "


class PatternMeasureTests(CrossParserChecks):
    def operation(self, tail):
        src = DEFS + "Hits = " + OP + " " + tail + "\nKeep = TraceB"
        tree, _ = self.trees(src)
        self.check(src)
        result, following = tree.statements[-2:]
        n = result.expression
        self.assertEqual((n.op, n.source_text, n.constraints, following.name), (OP, OP + " " + tail, [], "KEEP"))
        return n

    def test_seed_local_regions_global_defaults_and_comparisons(self):
        n = self.operation(
            HEAD + "ALLOWED_SHIFT 0.08\n"
            "V2V_DIST TraceA TraceB MIN NOT_INTERACT HALO RING 0.1::0.8 PROP GapOne KEEP_ORIGINAL INSIDE_ONLY\n"
            "ENC_DIST TraceB TraceA HALO CUSTOM LEFT Pad EXTEND BY (Rise+0.1) PROP WrapAmt\n"
            "CTR2CTR_DIST TraceA ViaCore THRESHOLD > Pad <= 2 MIN PROP pitchA\n"
            "MEASURE_HALO QUADRANT Q1 Q4\nCOMPARE GapOne WrapAmt pitchA OUTPUT_PROP nearGap\n"
            "COMPARE nearGap GapOne OUTPUT_PROP closest\nCLASS_SORT_KEY closest ASCENDING "
            "DUP_COUNT dup_count OUTPUT REP CONSISTENT NO_HIER STORE_PATTERNS")
        self.assertEqual([x.name for x in n.operands], ["TRACEA", "TRACEB"])
        seed, vertex, enc, ctr, default, compare, again, sort, count, output, store = n.modifiers
        self.assertEqual(seed.source_text, "SEED ViaCore HALO 3.75 ALLOWED_SHIFT 0.08")
        self.assertEqual([x.kind for x in vertex.arguments[2:]],
                         ["MIN", "NOT_INTERACT", "HALO", "PROP", "KEEP_ORIGINAL", "INSIDE_ONLY"])
        ring, = vertex.arguments[4].arguments
        self.assertEqual((ring.kind, [v.source_text for v in ring.arguments]), ("RING", ["0.1", "::", "0.8"]))
        custom, = enc.arguments[2].arguments
        direction, width, extend = custom.arguments
        self.assertEqual((direction.kind, width.name, extend.kind, extend.arguments[0].op), ("LEFT", "PAD", "EXTEND BY", "+"))
        self.assertEqual([x.source_text for x in ctr.arguments[2].arguments], ["> Pad", "<= 2"])
        self.assertEqual([q.kind for q in default.arguments[0].arguments], ["Q1", "Q4"])
        self.assertEqual([x.name for x in compare.arguments[:-1]], ["GapOne", "WrapAmt", "pitchA"])
        self.assertEqual(again.arguments[-1].arguments[0].name, "closest")
        self.assertEqual((sort.arguments[1].kind, count.arguments[0].name), ("ASCENDING", "dup_count"))
        self.assertEqual([v.kind for v in output.arguments], ["REP", "CONSISTENT", "NO_HIER"])
        self.assertEqual((store.kind, store.arguments), ("STORE_PATTERNS", []))

    def test_aggregate_calls_and_halo_expressions_are_not_layout_references(self):
        n = self.operation(
            'TraceA SEED ViaCore UNMERGED HALO EXPRESSION padX FROM_EXTENTS\n'
            'DENSITY_PROP TraceA HALO AVG(area) PROP "Local Fill"\n'
            'POLYGON_CNT TraceA HALO EXPRESSION padY\nMEASURE_HALO Pad::Rise\n'
            'HALO_EXPRESSION padX [ (MIN(OffsetA) + MAX("Y Pad")) / 2 ]\n'
            'HALO_EXPRESSION padY [ AVG(step) * Pad - 0.05 ]')
        seed, density, count, dims, first, second = n.modifiers
        self.assertEqual([x.kind for x in seed.arguments[1:]], ["UNMERGED", "HALO"])
        self.assertEqual(seed.arguments[2].arguments[-1].kind, "FROM_EXTENTS")
        call = density.arguments[1].arguments[0]
        self.assertIsInstance(call.args[0], ast.DfmPropertyLabel)
        self.assertEqual((call.name, call.args[0].name, density.arguments[2].arguments[0].name), ("AVG", "area", "Local Fill"))
        self.assertEqual(count.arguments[1].arguments[0].arguments[0].name, "padY")
        self.assertEqual([v.source_text for v in dims.arguments], ["Pad", "::", "Rise"])
        expr, = first.arguments[1].items
        self.assertEqual((expr.op, expr.left.op, expr.right.value), ("/", "+", 2))
        self.assertEqual([v.name for v in expr.walk() if isinstance(v, ast.DfmPropertyLabel)], ["OffsetA", "Y Pad"])
        self.assertEqual(second.arguments[1].items[0].left.right.name, "PAD")

    def test_polygon_mode_and_interleaved_classification(self):
        n = self.operation("BY_POLYGON TraceA CLASS_SORT_KEY biggest DESCENDING OUTPUT ALL\n"
                           "AREA_PROP TraceA PROP areaKey VERTEX_CNT TraceA PROP vertices\n"
                           "INT_DIST TraceA MAX PROP biggest CLASSIFY_PROPERTY family DUP_COUNT repeats")
        arg, = n.operands
        self.assertEqual((arg.kind, arg.arguments[0].name), ("BY_POLYGON", "TRACEA"))
        self.assertEqual([v.kind for v in n.modifiers], [
            "CLASS_SORT_KEY", "OUTPUT", "AREA_PROP", "VERTEX_CNT", "INT_DIST", "CLASSIFY_PROPERTY", "DUP_COUNT"])
        self.assertEqual(n.modifiers[4].arguments[-1].arguments[0].name, "biggest")

    def test_wrap_comments_and_boundaries(self):
        words = ("DFM", "pAtTeRn", "MEASURE", "TraceA", "TraceB", "SEED", "ViaCore", "HALO",
                 "MAX", "(", "windowX", ")", "FROM_EDGES", "EXT_DIST", "TraceA", "TraceB", "MIN", "PROP", "gAp")
        for sep in (" ", "\n", "\r\n // boundary\r\n "):
            with self.subTest(separator=sep):
                body = sep.join(words)
                source = DEFS + "R {\nHits = " + body + "\nHALO = TraceB\nTraceA OR HALO\n}"
                root, _ = self.trees(source)
                assign, following, union = root.statements[-1].body
                self.assertEqual((assign.expression.source_text, following.name, union.op), (body, "HALO", "OR"))
                self.assertEqual(assign.expression.modifiers[-1].arguments[-1].arguments[0].name, "gAp")
        for suffix in (" OR TraceB", "\nTraceB OR TraceA"):
            root, _ = self.trees("R { " + OP + " " + HEAD + "DIST TraceA" + suffix + " }")
            body = root.statements[0].body
            self.assertEqual(body[-1].op, "OR")
            measured = body[0] if len(body) == 2 else body[0].left
            self.assertEqual(measured.modifiers[-1].source_text, "DIST TraceA")

    def test_legacy_names_and_layer_names_that_are_keywords(self):
        src = ("LAYER Mask 2\nLAYER Seed 3\nHits = " + OP + " Mask SEED Seed HALO 4\n"
               "MIN_INT Mask MIN_EXT Mask MIN_ENC Seed Mask MIN_C2C Mask POLYGON_COUNT Mask\n"
               "MIN_CENTER_TO_CENTER Mask Seed PROP center THRESHOLD > 0 MIN\n"
               "CTR2CTR_DIST Mask PROP pitch MIN_VALUE center pitch OUTPUT_PROP small")
        root, _ = self.trees(src)
        self.check(src)
        ms = root.statements[-1].expression.modifiers
        self.assertEqual([v.kind for v in ms], ["SEED", "MIN_INT", "MIN_EXT", "MIN_ENC", "MIN_C2C",
                                               "POLYGON_COUNT", "MIN_CENTER_TO_CENTER", "CTR2CTR_DIST", "MIN_VALUE"])
        self.assertEqual([v.name for v in ms[3].arguments], ["SEED", "MASK"])

    def test_missing_and_invalid_clauses_preserve_the_next_definition(self):
        tails = ("", "TraceA", "TraceA SEED ViaCore", HEAD, "TraceA SEED ViaCore HALO AVG() INT_DIST TraceA",
                 "TraceA SEED ViaCore HALO 1::2 FROM_EDGES AREA_PROP TraceA",
                 "TraceA SEED ViaCore UNMERGED HALO 1 INT_DIST TraceA HALO CUSTOM TOP 1",
                 "TraceA SEED ViaCore HALO 2 FROM_EDGES AREA_PROP TraceA MEASURE_HALO RING 1::2",
                 "BY_POLYGON TraceA", "BY_POLYGON TraceA TraceB INT_DIST TraceA", "BY_POLYGON TraceA EXT_DIST TraceA",
                 "BY_POLYGON TraceA AREA_PROP TraceA HALO 2", "BY_POLYGON TraceA VERTEX_CNT TraceA STORE_PATTERNS",
                 *(HEAD + s for s in (
                     "ENC_DIST TraceA", "DIST", "AREA_PROP TraceA TraceB", "INT_DIST TraceA MAX MIN",
                     "V2V_DIST TraceA MAX NOT_INTERACT", "C2C_DIST TraceA NOT_INTERACT", "POLYGON_CNT TraceA PROP",
                     "AREA_PROP TraceA KEEP_ORIGINAL", "INT_DIST TraceA THRESHOLD > 1", "CTR2CTR_DIST TraceA THRESHOLD <",
                     "AREA_PROP TraceA HALO RING 1", "AREA_PROP TraceA HALO QUADRANT", "AREA_PROP TraceA HALO QUADRANT Q1 Q1",
                     "AREA_PROP TraceA MEASURE_HALO CUSTOM CENTER 2", "AREA_PROP TraceA COMPARE a OUTPUT_PROP b",
                     "INT_DIST TraceA COMPARE a b", "INT_DIST TraceA HALO_EXPRESSION h [AVG(x) + 2",
                     "INT_DIST TraceA HALO_EXPRESSION h [MAX(x,y)]", "INT_DIST TraceA HALO_EXPRESSION h [ABS(x)]",
                     "INT_DIST TraceA OUTPUT ALL CONSISTENT", "INT_DIST TraceA OUTPUT REP OUTPUT ALL")))
        for tail in tails:
            with self.subTest(tail=tail):
                src = "Broken = " + OP + " " + tail + "\nKeep = TraceA"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
