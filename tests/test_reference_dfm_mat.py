"""Reference-driven MAT and OPTIMIZE checks, without embedding the listings."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import chapter_blocks, reference_pages


MAT = "DFM MAT"
OPT = "DFM OPTIMIZE"
_MAT_HEAD = re.compile(r"\s*(\w+)\s*=\s*(DFM\s+MAT)\s+(\w+)", re.I)
_MAT_FIELD = re.compile(
    r"((?:JOG|BUMP|NOTCH|NARROWTRACK|GAP)[XY]|ALIGNBY)\s+"
    r"(\[\s*)?(\d*\.\d+)(?(2)\s*\])", re.I
)
_SPEC = re.compile(r'\bDFM\s+SPEC\s+OPTIMIZE\s+(?:(DATA)\s+)?"([^"]+)"', re.I)
_CALL = re.compile(
    r'^[ \t]*(\w+)[ \t]*=[ \t]*(DFM[ \t]+OPTIMIZE)[ \t]+("[^"\n]+")'
    r'(?:[ \t]+(?!BALANCE\b)(\w+))?(?:[ \t]+BALANCE)?(?=[ \t]*(?://|$))', re.I | re.M
)
_BOUND = re.compile(r'(\[[^\]]+\])\s*(<\s*("[^"]+"|\d*\.?\d+))')
# Parentheses around a single call belong to it; around a sum they belong to the sum.
_AREA = re.compile(r"(?:(\()\s*)?\bAREA\s*\(\s*(\w*)\s*\)(?(1)\s*\))", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmMat(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={MAT, OPT}))

    def _roots(self, src):
        """Check both printers before comparing spans, then inspect each tree independently."""
        tree = parse(src, strict=True)
        roots = {"python": tree.to_dict()}
        outputs = [SvrfPrinter().emit(tree)]
        if os.getenv("SVRF_NATIVE_EXE"):
            roots["native"] = json.loads(self.native(src, "--strict", "--ast", "--spans"))
            outputs.append(self.native(src, "--strict", "--format").decode())
            native = json.loads(self.native(src, "--strict", "--ast"))
            self.assertTrue(native == json.loads(json.dumps(tree.to_dict(False))), "AST mismatch")
        for output in outputs:
            self.assertTrue(tree.structurally_equal(parse(output, strict=True)))
        if "native" in roots:
            def locations(root):
                return [(v["type"], offsets(v)) for v in descendants(root)]
            with self.subTest(contract="spans"):
                self.assertEqual(locations(roots["python"]), locations(roots["native"]))
        return roots.items()

    def test_mat_examples(self):
        counts = (2, 2, 2, 8, 10, 1)
        for index, (src, count) in enumerate(zip(self.pages[MAT], counts, strict=True), 1):
            with self.subTest(block=index):
                head = _MAT_HEAD.match(src)
                self.assertIsNotNone(head)
                fields = list(_MAT_FIELD.finditer(src, head.end()))
                self.assertEqual(len(fields), count)
                end = head.end()
                for m in fields:
                    self.assertTrue(src[end:m.start()].isspace())
                    self.assertEqual(bool(m[2]), m[1].upper().startswith("GAP"))
                    end = m.end()
                self.assertFalse(src[end:].strip())
                for parser, root in self._roots(src):
                    stmt, = root["statements"]
                    self.assertEqual(stmt["type"], "LayerAssignment")
                    self.assertTrue(stmt["name"] == head[1].upper())
                    self.assertEqual(offsets(stmt), (head.start(1), end))
                    op = stmt["expression"]
                    self.assertEqual((op["type"], op["op"], op["constraints"]), ("DRCOp", MAT, []))
                    layer, = op["operands"]
                    self.assertEqual((layer["type"], offsets(layer)), ("LayerRef", head.span(3)))
                    self.assertTrue(layer["name"] == head[3].upper())
                    for clause, m in zip(op["modifiers"], fields, strict=True):
                        self.assertEqual((clause["type"], clause["keywords"], offsets(clause)),
                                         ("DfmClause", [m[1].upper()], m.span()))
                        value, = clause["arguments"]
                        if m[2]:
                            self.assertEqual((value["type"], offsets(value)),
                                             ("BracketExpr", (m.start(2), m.end())))
                            value, = value["items"]
                        self.assertEqual((value["type"], offsets(value)), ("NumberLiteral", m.span(3)))
                        self.assertTrue(value["value"] == float(m[3]))
                    with self.subTest(parser=parser):
                        self.assertEqual(offsets(op), (head.start(2), end))

    def _check_data(self, spec, bound):
        bracket, = [v for v in spec["arguments"] if v["type"] == "BracketExpr"]
        self.assertEqual(offsets(bracket), bound.span(1))
        ratio, = bracket["items"]
        self.assertEqual((ratio["type"], ratio["op"]), ("BinaryOp", "/"))
        calls = [n for n in descendants(ratio) if n["type"] == "FuncCall"]
        matches = list(_AREA.finditer(bound.string, *bound.span(1)))
        self.assertTrue(matches)
        for call, m in zip(calls, matches, strict=True):
            self.assertEqual((call["name"], offsets(call)), ("AREA", m.span()))
            self.assertEqual(len(call["args"]), int(bool(m[2])))
            if m[2]:
                arg, = call["args"]
                self.assertEqual((arg["type"], offsets(arg)), ("LayerRef", m.span(2)))
                self.assertTrue(arg["name"] == m[2].upper())
        constraint, = [v for v in spec["arguments"] if v["type"] == "Constraint"]
        value = constraint["value"]
        quoted = bound[3].startswith('"')
        self.assertEqual(value["type"], "StringLiteral" if quoted else "NumberLiteral")
        self.assertTrue(value["value"] == (bound[3][1:-1] if quoted else float(bound[3])))
        self.assertEqual(offsets(value), bound.span(3))
        self.assertEqual((constraint["op"], offsets(constraint)), ("<", bound.span(2)))

    def _check_optimize(self, src, data_count, spec_count, call_count):
        headers = list(_SPEC.finditer(src))
        bounds = list(_BOUND.finditer(src))
        rows = list(_CALL.finditer(src))
        self.assertEqual((len(bounds), len(headers), len(rows)),
                         (data_count, data_count + spec_count, call_count))
        for parser, root in self._roots(src):
            stmts = root["statements"]
            specs = [s for s in stmts if s["type"] == "DfmSpec" and s["kind"] == "OPTIMIZE"]
            for spec, m in zip(specs, headers, strict=True):
                self.assertEqual((spec["variant"], offsets(spec)[0]), ((m[1] or "").upper(), m.start()))
                self.assertTrue(spec["name"] == m[2])
                if not m[1]:
                    self.assertEqual([c["keywords"] for c in spec["body"][:3]],
                                     [["GUARDED"], ["OPTIMIZABLE"], ["OPTIMIZER"]])
            data = [s for s in specs if s["variant"] == "DATA"]
            for spec, bound in zip(data, bounds, strict=True):
                with self.subTest(parser=parser, bound=bound.start()):
                    self._check_data(spec, bound)
            assignments = [s for s in stmts if s["type"] == "LayerAssignment"
                           and s["expression"].get("op") == OPT]
            for stmt, m in zip(assignments, rows, strict=True):
                self.assertTrue(stmt["name"] == m[1].upper())
                self.assertEqual(offsets(stmt), m.span())
                op = stmt["expression"]
                self.assertEqual((op["type"], offsets(op)), ("DRCOp", (m.start(2), m.end())))
                name = op["operands"][0]
                self.assertEqual((name["type"], offsets(name)), ("StringLiteral", m.span(3)))
                self.assertTrue(name["value"] == m[3][1:-1])
                if m[4]:
                    layer = op["operands"][1]
                    self.assertEqual((layer["type"], offsets(layer)), ("LayerRef", m.span(4)))
                    self.assertTrue(layer["name"] == m[4].upper())
                # BALANCE is an option, never an additional layer operand.
                with self.subTest(parser=parser, assignment=m.start()):
                    self.assertEqual(len(op["operands"]), 1 + int(bool(m[4])))
            if not headers and not rows:
                # The supporting block defines the fill inputs for the next example.
                self.assertEqual([s["type"] for s in stmts],
                                 ["LayerDef", "LayerDef", "DfmSpec", "LayerAssignment"])
                self.assertEqual((stmts[2]["kind"], stmts[3]["expression"]["op"]), ("FILL", "DFM FILL"))

    def test_optimize_examples(self):
        # DATA specifications, optimizer specifications, operation assignments.
        counts = ((2, 1, 1), (2, 1, 2), (0, 0, 1), (2, 1, 1), (2, 1, 1),
                  (2, 1, 2), (2, 0, 0), (2, 1, 1), (0, 0, 0), (2, 1, 1))
        for index, (src, expected) in enumerate(zip(self.pages[OPT], counts, strict=True), 1):
            with self.subTest(block=index):
                self._check_optimize(src, *expected)

    def test_unmarked_listings(self):
        # MAT starts with a schematic and gap syntax, not two more decks.
        schematic, syntax, *marked = chapter_blocks(self.root, "DFM MAT")
        self.assertIsNotNone(re.search(r"<[^>]+>", schematic))
        self.assertEqual(set(re.findall(r"\bGAP[XY]\b", syntax.upper())), {"GAPX", "GAPY"})
        self.assertTrue(marked == self.pages[MAT])
        single, multiple, formula, *marked = chapter_blocks(self.root, "DFM Optimize")
        self.assertTrue(marked == self.pages[OPT])
        for count, src in enumerate((single, multiple), 1):
            with self.subTest(outputs=count):
                self._check_optimize(src, 0, 1, count)
        # A bare density formula needs a DATA declaration; never count the wrapper as a deck.
        self.assertIsNotNone(_BOUND.fullmatch(formula.strip()))
        self._check_optimize('DFM SPEC OPTIMIZE DATA "trial_density" ' + formula, 1, 0, 0)

    def test_mat_input_scope(self):
        for index, src in enumerate(self.pages[MAT], 1):
            with self.subTest(block=index):
                layer = _MAT_HEAD.match(src)
                self.check_diagnostics(src, [("semantic.reference.undefined", "error", *layer.span(3))])
                self.check(f"LAYER {layer[3]} 17\n" + src)

    def test_optimize_standalone(self):
        # The special AREA selector in DATA is built in, not a user variable.
        for index in (1, 2, 4, 5, 9):
            with self.subTest(block=index):
                self.check(self.pages[OPT][index - 1])

    def test_optimize_with_context(self):
        blocks = self.pages[OPT]
        with self.subTest(block=3):
            name = _CALL.search(blocks[2])
            self.check_diagnostics(blocks[2], [("semantic.reference.undefined", "error", *name.span(3))])
        for index in (6, 7):
            with self.subTest(block=index):
                src = blocks[index - 1]
                inputs = dict.fromkeys(re.findall(
                    r"\b(?:AREA\s*\(\s*|INSIDE\s+OF\s+LAYER\s+)(\w+)", src, re.I
                ))
                self.assertEqual(len(inputs), 5 if index == 6 else 4)
                declarations = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(inputs, 1))
                self.check(declarations + src)
        with self.subTest(block=8):
            src = blocks[7]
            layer, = {m[2] for m in _AREA.finditer(src) if m[2] and m[2].upper() != "_FILL_"}
            self.check(f"LAYER {layer} 11\n" + src)
        with self.subTest(block=10):
            self.check(blocks[8] + "\n" + blocks[9])


class MatGrammar(CrossParserChecks):
    def test_separated_proximity_and_clause_order(self):
        tracks = ("NARROWTRACKX 7", "NARROWTRACKY 9")
        jogs = ("JOGX 1", "JOGY 2")
        proximity = "VPROXIMITY guideMetal"
        for rows in ((*tracks, *jogs, proximity), (*jogs, tracks[0], proximity, tracks[1])):
            with self.subTest(first=rows[0]):
                src = "\n".join(("LAYER drawnMetal 31", "LAYER guideMetal 32",
                                 "edited = DFM MAT drawnMetal", *rows, "afterEdit = COPY edited"))
                self.check(src)
                tree, _ = self.trees(src)
                op = tree.statements[-2].expression
                self.assertEqual(op.end_offset, src.index("\nafterEdit"))
                for clause, row in zip(op.modifiers, rows, strict=True):
                    self.assertIsInstance(clause, ast.DfmClause)
                    self.assertEqual((clause.keywords, clause.source_text), ([row.split()[0]], row))
                    if row == proximity:
                        layer, = clause.arguments
                        self.assertIsInstance(layer, ast.LayerRef)
                        self.assertEqual((layer.name, layer.source_text), ("GUIDEMETAL", "guideMetal"))

    def test_clause_keyword_as_following_rule_name(self):
        for expression in ("COPY conductor", "DFM MAT conductor JOGX 3 JOGY 5"):
            with self.subTest(operation=expression.split()[0]):
                src = f"LAYER conductor 6\nresult = {expression}\nBUMPX {{ COPY result }}"
                self.check(src)
                tree, _ = self.trees(src)
                _, assignment, rule = tree.statements
                self.assertEqual(assignment.end_offset, src.index("\nBUMPX"))
                self.assertIsInstance(rule, ast.RuleCheckBlock)
                self.assertEqual((rule.name, rule.start_offset), ("BUMPX", src.index("BUMPX")))

    def test_intervals_conditional_and_assignment_boundaries(self):
        src = ("LAYER conductor 6\nVARIABLE width 2\nVARIABLE length 5\n"
               "result = DFM MAT conductor NARROWTRACKX width\n"
               "NARROWTRACKY length\nPITCHX [2 4] [8 - 1] EXTEND BY 6 conductor\n"
               "#IFDEF FEATURE\nALIGNBY 1\n#ELSE\nALIGNBY 2\n#ENDIF\nALIGNBY = COPY result")
        self.check(src)
        tree = parse(src, strict=True)
        *_, result, following = tree.statements
        self.assertEqual(following.name, "ALIGNBY")
        op = result.expression
        self.assertEqual(op.end_offset, src.index("#ENDIF") + len("#ENDIF"))
        x, y, pitch, branch = op.modifiers
        self.assertEqual([c.keywords for c in (x, y, pitch)], [["NARROWTRACKX"], ["NARROWTRACKY"], ["PITCHX"]])
        self.assertEqual([c.arguments[0].name for c in (x, y)], ["WIDTH", "LENGTH"])
        interval, distance = pitch.arguments[:2]
        self.assertIsInstance(interval, ast.BracketExpr)
        self.assertEqual([v.value for v in interval.items], [2, 4])
        delta, = distance.items
        self.assertEqual((delta.op, delta.left.value, delta.right.value), ("-", 8, 1))
        self.assertEqual(pitch.end_offset, src.index("\n#IFDEF"))
        self.assertIsInstance(branch, ast.IfDef)
        for body, expected in ((branch.then_body, 1), (branch.else_body, 2)):
            clause, = body
            self.assertEqual((clause.keywords, clause.arguments[0].value), (["ALIGNBY"], expected))
        self.trees(src)

    def test_malformed_input_and_interval(self):
        for suffix, site in (("", ""), (" conductor GAPX [1 3", ""), (" conductor GAPY [1 3)", ")")):
            with self.subTest(suffix=suffix):
                self.check("LAYER conductor 6\nresult = DFM MAT" + suffix, "validation.parse_error", site)

    def test_required_mat_fields(self):
        for tail in ("", " JOGX", " BUMPY NOTCHX 5", " GAPX []"):
            with self.subTest(tail=tail):
                src = "LAYER conductor 6\nresult = DFM MAT conductor" + tail
                with self.subTest(parser="python"):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                if os.getenv("SVRF_NATIVE_EXE"):
                    with self.subTest(parser="native"):
                        self.native(src, "--strict", "--ast", rc=1)


class OptimizeGrammar(CrossParserChecks):
    def test_flags_and_following_definition(self):
        for layer, flags in (("", ["NOWARN", "NOPUSH"]), (" traceIn", ["BALANCE", "NOWARN", "NOPUSH"])):
            with self.subTest(has_layer=bool(layer)):
                mode = " BALANCE" if layer else ""
                formula = "[AREA(traceIn) / AREA(partner)] < 1.1" if layer else "[AREA(_FILL_) / AREA()] < 0.6"
                inputs = "traceIn partner" if layer else "traceIn"
                src = "\n".join([
                    "LAYER traceIn 8", "LAYER partner 9", "LAYER protectedMetal 10",
                    f'DFM SPEC OPTIMIZE DATA "coarse"{mode} {formula}',
                    f'DFM SPEC OPTIMIZE DATA "fine"{mode} {formula} WINDOW 3',
                    f'DFM SPEC OPTIMIZE "trial"{mode} GUARDED protectedMetal',
                    f'OPTIMIZABLE {inputs} OPTIMIZER "fine" "coarse"',
                    f'out = DFM OPTIMIZE "trial"{layer}', " ".join(flags), "BALANCE = COPY traceIn",
                ])
                self.check(src)
                tree, _ = self.trees(src)
                result, following = tree.statements[-2:]
                self.assertEqual(following.name, "BALANCE")
                op = result.expression
                self.assertEqual(len(op.operands), 1 + bool(layer))
                self.assertEqual(op.end_offset, src.rindex("\nBALANCE"))
                for flag, key in zip(op.modifiers, flags, strict=True):
                    self.assertIsInstance(flag, ast.GeometryOption)
                    self.assertEqual((flag.kind, flag.arguments, flag.source_text), (key, [], key))
                    self.assertEqual(flag.start_offset, src.index(key, op.start_offset))

    def test_invalid_optimize_fields(self):
        for tail, site in (("bare", "bare"), ('"trial" BALANCE', "BALANCE"),
                           ('"trial" NOWARN NOWARN', "NOWARN"), ('"trial" NOPUSH NOWARN', "NOWARN"),
                           ('"trial" traceIn other', "other")):
            with self.subTest(tail=tail):
                self.check("out = DFM OPTIMIZE " + tail, "validation.parse_error", site)

    def test_formula_scope_and_bounds(self):
        header = 'DFM SPEC OPTIMIZE DATA "metric" [AREA(_FILL_)/AREA()] '
        interval = header + "> 0.2 < 0.8"
        self.check(interval)
        tree, _ = self.trees(interval)
        _, lower, upper = tree.statements[0].arguments
        self.assertEqual((lower.source_text, upper.source_text), ("> 0.2", "< 0.8"))
        src = header + '< "target_value" WINDOW 3'
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[0].arguments[1].source_text, '< "target_value"')
        self.check(header + "< _FILL_", "semantic.reference.scalar_undefined", "_FILL_")
        self.check(src.replace("_FILL_", "missing"), "semantic.reference.scalar_undefined", "missing")
        self.check(src + "\nout = COPY _FILL_", "semantic.reference.undefined", "_FILL_")
