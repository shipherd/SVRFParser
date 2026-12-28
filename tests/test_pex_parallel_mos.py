"""PEX parallel MOS grammar, ownership, and effective property validation."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_parallel_mos
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


HEAD = "PEX REDUCE PARALLEL MOS "
INVALID = "semantic.directive.invalid_value"
PROGRAM = "semantic.pex.parallel_mos."


class ParallelMosTests(CrossParserChecks):
    def test_selectors_and_fields(self):
        for nl in ("\n", "\r\n", "\r"):
            src = ("// \u03bb" + nl + 'pEx Reduce' + nl + 'Parallel MOS Lib::"Q" /* skip */ '
                   '"Mixed name" NO:3' + nl + 'all::R yEs // comment' + nl + 'sAmEwL r + /* unit */ .75e1')
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual(node.keywords, HEAD.split())
            first, second, third, fourth, switch, size, resistance = node.arguments
            self.assertIsInstance(first, ast.TraceName)
            self.assertEqual((first.name, second.value, third.name, fourth.name),
                             ('Lib::"Q"', "Mixed name", "NO:3", "all::R"))
            self.assertIsInstance(second, ast.StringLiteral)
            self.assertEqual([a.kind for a in (switch, size, resistance)], ["YES", "SAMEWL", "R"])
            threshold, = resistance.arguments
            self.assertEqual((threshold.value, threshold.source_text), (7.5, "+ /* unit */ .75e1"))
            self.assertEqual(resistance.source_text, "r " + threshold.source_text)
            self.assertEqual(list(pex_parallel_mos.fields(node)), [
                ("literal", first), ("literal", second), ("literal", third),
                ("literal", fourth), ("scalar", threshold)])
            self.assertEqual(node.start_offset, src.index("pEx"))
            self.assertEqual(node.end_offset, len(src))
            self.assertIsNone(node.property_block)
            self.check(src)

    def test_independent_headers_and_disabled_options(self):
        src = ("PEX REDUCE PARALLEL YES\n" + HEAD + "ALL YES\n" +
               HEAD + "TypeZ NO SAMEWL R -3\nLVS REDUCE PARALLEL MOS YES [ TOLERANCE A 0 ]")
        tree, _ = self.trees(src)
        ordinary, enabled, disabled, lvs = tree.statements
        self.assertEqual(ordinary.keywords, "PEX REDUCE PARALLEL YES".split())
        self.assertEqual([a.kind for a in enabled.arguments], ["ALL", "YES"])
        self.assertEqual([a.kind for a in disabled.arguments[1:]], ["NO", "SAMEWL", "R"])
        self.assertEqual(lvs.property_block.controls[0].kind, "TOLERANCE")
        self.check(src)
        block = "[ EFF qty qty=COUNT() ]"
        self.check(HEAD + "NO " + block, PROGRAM + "disabled", block)
        for tail in ("YES", "ALL NO", "DeviceA DeviceB NO", "NO SAMEWL", "NO R ignored",
                     '"ALL" "YES" yes', 'yes/* gap */R/* gap */.25', 'YES R ns::"Limit" + 1'):
            with self.subTest(tail=tail):
                self.trees(HEAD + tail)
                self.check(HEAD + tail)

    def test_thresholds(self):
        for value in ("0", "- 2", "-1.5e-2", "(budget - 3)", "2 - budget"):
            src = "VARIABLE budget 2\n" + HEAD + "YES SAMEWL R " + value
            self.trees(src)
            self.check(src, INVALID, value)
        self.check(HEAD + '"" YES', INVALID, '""')
        self.check(HEAD + "YES R 4/0", "semantic.numeric.domain", "4/0")
        self.check(HEAD + "YES R missing", "semantic.reference.scalar_undefined", "missing")
        src = "VARIABLE scaleR 4\n" + HEAD + "YES R (scaleR + 1)\n / 2"
        self.trees(src)
        self.check(src)

    def test_property_control_spans_and_conditionals(self):
        body = ('[\r\n EFF STR Tag\r\n effective areaQ, // ]\r\n NumQ\r\n'
                ' DEBUG 1, 4-7,\r\n 10\r\n WARN /* [ */\r\n'
                ' temp = SUM (areaQ / 3)\r\n'
                ' IF (COUNT() > 1 && EQUAL(Tag) != 0) {\r\n'
                '   areaQ = SQRT(temp)\r\n   NumQ = PROD(NumQ)\r\n }\r\n'
                ' ELSE IF (temp < 2) areaQ = 1\r\n ELSE areaQ = 2\r\n'
                ' Tag = MIN(Tag)\r\n]')
        src = HEAD + "Demo YES SAMEWL R 0.5 " + body + "\r\nLAYER Other 5"
        tree, _ = self.trees(src)
        node, other = tree.statements
        self.assertEqual(other.name, "OTHER")
        self.assertEqual(node.arguments[-1], body)
        self.assertIn(body, SvrfPrinter().emit(tree))
        block = node.property_block
        self.assertEqual((block.start_offset, block.end_offset, block.source_text),
                         (src.index("["), src.rindex("]")+1, body))
        self.assertEqual(block.properties, ["TAG", "AREAQ", "NUMQ"])
        string, numeric, debug, warn = block.controls
        self.assertEqual((string.kind, numeric.kind, warn.kind), ("EFFECTIVE STRING", "EFFECTIVE", "WARN"))
        self.assertEqual(numeric.source_text, "effective areaQ, // ]\r\n NumQ")
        self.assertIsInstance(debug, ast.DeviceDebug)
        self.assertEqual([(a.value, b.value if b else None) for a, b in debug.ranges], [(1, None), (4, 7), (10, None)])
        self.assertEqual(debug.source_text, "DEBUG 1, 4-7,\r\n 10")
        temp, branch, tag = block.body
        self.assertEqual((temp.expression.name, tag.expression.name), ("SUM", "MIN"))
        self.assertIsInstance(branch, ast.IfExpr)
        self.assertEqual((len(branch.then_body), len(branch.elseifs), len(branch.else_body)), (2, 1, 1))
        self.check(src)

    def test_computation_variants(self):
        for text in ('EFF "WARN"\n"WARN" = MAX("WARN")',
                     'EFF qty\nDEBUG\n1 -\n 3, /* range */ 5\nqty = 1',
                     'EFFECTIVE STR tag\ntag = MAX(tag)',
                     'EFF valueQ\nvalueQ = ABS(LOG(EXP(POW(TRUNC(valueQ), 2))))',
                     'EFF total\nTVF_NUMERIC_FUNCTION::Calc::Run(total)',
                     'EFF height\nIF (!(height == 1)) height = 0'):
            with self.subTest(text=text):
                src = HEAD + "YES [ " + text + " ]"
                self.trees(src)
                self.check(src)

    def test_program_diagnostics(self):
        for newline in ("\n", "\r\n", "\r"):
            with self.subTest(newline=newline):
                body = "x = 1" + newline + "y = [ extra ]"
                src = HEAD + "YES [" + newline + body + newline * 2 + "]"
                self.trees(src)
                self.check(src, PROGRAM + "program", body)
        for text, suffix, site in (
            ("TOLERANCE item 1", "program", "TOLERANCE item 1"),
            ("VALUE item > 4", "program", "VALUE item > 4"),
            ("temp = 1", "program", "temp = 1"),
            ("EFF q, Q\nq = 1", "duplicate_property", "Q"),
            ("EFF q\nEFF STRING Q\nq = 1", "duplicate_property", "Q"),
            ("EFF q\nEFF y\nq = 1 y = 1", "repeated", "EFF y"),
            ("EFF q\nWARN\nDEBUG 3\nq = 1", "order", "DEBUG 3"),
            ("EFF q, never\nq = 1", "unassigned", "never"),
            ("EFF q\nq = SUM()", "function_arity", "SUM()"),
            ("EFF q\nq = COUNT(q)", "function_arity", "COUNT(q)"),
            ("EFF q\nq = POW(2)", "function_arity", "POW(2)"),
            ("EFF q\nq = OtherFn(q)", "function", "OtherFn(q)"),
            ("EFF q\nq = SUM(q + SQRT(2))", "vector", "SQRT(2)"),
            ("EFF q\ntmp = 1\nq = PROD(tmp)", "vector", "tmp"),
            ("EFF STRING txt\ntxt = EQUAL(txt)", "type", "EQUAL(txt)"),
            ("EFF STRING txt\ntxt = txt", "type", "txt"),
            ('EFF STRING txt\ntxt = "abc"', "type", '"abc"'),
            ("EFF STRING txt\ntxt = MAX(txt)\ntmp = MIN(txt)", "type", "MIN(txt)"),
            ("EFF q\nq = q > 0", "expression", "q > 0"),
            ("EFF q\nIF (q + 4) q = 1", "condition", "q + 4"),
            ("EFF q\nIF (q = 1) q = 2", "condition", "q = 1"),
            ("EFF q\nq = 1\nbad", "statement", "bad"),
        ):
            with self.subTest(text=text):
                src = HEAD + "YES [ " + text + " ]"
                self.check(src, PROGRAM + suffix, site)

    def test_boundaries(self):
        for tail, following in (
            ("YES", "AND A B"), ("YES R 2", "A AND B"), ("NO", "(A OR B) AND C"),
            ("YES", "R = COPY Input"), ("YES", "SAMEWL { COPY Input }"),
            ("ALL YES", "PEX REDUCE PARALLEL NO"), ("YES SAMEWL", "LAYER NewLayer 2"),
            ("YES [ EFF q q = COUNT() ]", "YES = COPY A"),
        ):
            for gap in (" ", " // comment\n"):
                with self.subTest(tail=tail, following=following, gap=gap):
                    tree, _ = self.trees(HEAD + tail + gap + following)
                    node, rest = tree.statements
                    self.assertEqual((node.source_text, rest.source_text), (HEAD + tail, following))
        src = "#IFDEF FLAG\n" + HEAD + "YES\n#ELSE\n" + HEAD + "NO\n#ENDIF"
        self.trees(src)
        self.check(src)

    def test_recovery(self):
        for tail, site in (
            ("TypeOnly", "After"), ("ALL typeQ YES", "typeQ"), ("typeQ ALL NO", "ALL"),
            ("3 YES", "3"), ("a::", "::"), ('"name"YES', "YES"), ("YES R-3", "-"),
            ("YES NO", "NO"), ("YES SAMEWL SAMEWL", "SAMEWL"), ("YES R 1 SAMEWL", "SAMEWL"),
            ("YES R 2 R 3", "R"), ("YES R", "After"), ("YES R pkg::", "::"),
            ("YES R +", "+"), ('YES R "word"', '"word"'), ("YES R 2 3", "3"),
            ("YES [ ]", "]"), ("YES [ EFF q, ]", "]"), ("YES [ EFF q(t) z = 1 ]", "q"),
            ("YES [ EFF q\nDEBUG 2,7\nq=0 ]", "7"), ("YES [ EFF q\nDEBUG 5-4\nq=0 ]", "4"),
            ("YES [ EFF q WARN\nq=0 ]", "WARN"), ("YES [ EFF q\nq=0 IF (q>0) q=1 ]", "IF"),
            ("YES [ EFF q\nIF (q < 1) q=0\nELSE { } ]", "}"),
            ("YES [ EFF q\nq=SUM(q)", "["), ("YES [ EFF q q=2 ] [ EFF z z=1 ]", "["),
            ("YES [ EFF q q=2 ] R 2", "R"),
        ):
            with self.subTest(tail=tail):
                prefix = HEAD + tail
                src = prefix + "\nAfter { COPY Input }"
                start = src.index(site) if site == "After" else prefix.rindex(site)
                self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(site))])
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                self.assertEqual((ds[0].start_offset, ds[0].end_offset), (start, start+len(site)))
                bad, rule = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual((bad.source_text, rule.name), (prefix, "AFTER"))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
