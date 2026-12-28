"""Grammar, scalar and configuration checks for PEX netlist settings."""

import json
import os
from unittest import skipUnless

from svrf_parser import ast, parse_with_diagnostics, pex_netlist_limits as limits
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


UNIT = "PEX NETLIST CAPACITANCE UNIT"
WRAP = "PEX NETLIST LINEWRAP"
PREFIX = "PEX NETLIST NODE PREFIX"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
FORMAT = "semantic.pex.node_prefix_format"


class PexNetlistLimitsTests(CrossParserChecks):
    def test_heads_and_definition_guards(self):
        heads = (UNIT, WRAP, PREFIX)
        self.assertEqual(limits.HEADS, {tuple(h.split()) for h in heads})
        for head in heads:
            for suffix in ("::Result = COPY 1", " = COPY 2", " { COPY 3 }"):
                hit = match_tokens(list(Lexer(head + suffix).tokens()), 0)
                self.assertTrue(hit is None or hit[0].name != head)

    def field(self, head, text, kind, role):
        row = " /* split */\r\n ".join(head.lower().split()) + " // value\r\n  " + text
        src = "   " + row + " // done"
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text), (head.split(), row))
        end = 3 + len(row)
        self.assertEqual((node.start_offset, node.end_offset), (3, end))
        arg, = node.arguments
        self.assertIsInstance(arg, kind)
        self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text), (end-len(text), end, text))
        self.assertEqual(list(limits.fields(node)), [(role, arg)])
        if role == "scalar":
            self.assertEqual(annotate_expression_contexts(tree).semantic_context_for(arg), role)
        return arg

    def test_unit_symbols_and_scales(self):
        for symbol, exponent in zip("aF fF Pf nF uF mF F kF MegF gF tF".split(), range(-18, 13, 3)):
            with self.subTest(symbol=symbol):
                arg = self.field(UNIT, symbol, ast.GeometryOption, "literal")
                self.assertEqual((arg.kind, arg.arguments), (symbol.upper(), []))
                number = f"10E{exponent-1}"
                arg = self.field(UNIT, "+ /* sign */\n " + number, ast.NumberLiteral, "scalar")
                self.assertEqual(arg.value, float(number))
        for text in ("0", "-1e-9", "1.5e-12", "1e-5", "2e400", "2e-400"):
            src = UNIT + " " + text
            self.trees(src)
            self.check(src, INVALID, text)
        self.check("VARIABLE factor 1e-9\n" + UNIT + " factor", "validation.parse_error", "factor")

    def test_literal_prefix_case_and_quoting(self):
        for text in ("Tag_Ab", "nO", "Pex::Tag:MiXeD", 'Group::"Tag-A"', '"mIx-1"', "'Label:'", '"34"'):
            with self.subTest(text=text):
                if text[0] in "\"'":
                    self.assertEqual(self.field(PREFIX, text, ast.StringLiteral, "literal").value, text[1:-1])
                else:
                    self.assertEqual(self.field(PREFIX, text, ast.TraceName, "literal").name, text)
        for text in ('""', '"two words"', '"trailing "', '"x\\ty"', 'Scope::"with space"'):
            src = PREFIX + " " + text
            self.trees(src)
            self.check(src, INVALID, text, strict=False)

    def test_wrap_switch_and_count(self):
        option = self.field(WRAP, "nO", ast.GeometryOption, "literal")
        self.assertEqual((option.kind, option.arguments), ("NO", []))
        self.assertEqual(self.field(WRAP, "8E1", ast.NumberLiteral, "scalar").value, 80)
        for text in ("+81", "88.0", "(47 + 5) * 2", "ceil(79.1)", "max(79, 80)"):
            self.trees(WRAP + " " + text)
            self.check(WRAP + " " + text)
        for text in ("-89", "0", "79", "80.125", "161 / 2", "floor(79.9)", "1e500"):
            src = WRAP + " " + text
            self.trees(src)
            self.check(src, INVALID, text)
            self.check(src, INVALID, text, strict=False)
        for expr, reason in (("8 / 0", "domain"), ("MAX(93)", "arity"), ("OtherFn(3)", "function")):
            self.check(WRAP + " " + expr, "semantic.numeric." + reason, expr)

    def test_scoped_wrap_count(self):
        name = 'nO::"Wrap Field"'
        expr = f"max({name}, 48) // multiplier\r\n * 2"
        src = f"VARIABLE {name} 50\n{WRAP} {expr}"
        tree, _ = self.trees(src)
        self.check(src)
        _, node = tree.statements
        value, = node.arguments
        self.assertEqual(list(limits.fields(node)), [("scalar", value)])
        self.assertIsInstance(value, ast.BinaryOp)
        self.assertEqual((value.source_text, value.op, value.right.value), (expr, "*", 2))
        ref, minimum = value.left.args
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual((ref.name, ref.source_text, ref.start_offset), ("NO::Wrap Field", name, src.rindex(name)))
        self.assertEqual((value.left.name, minimum.value), ("MAX", 48))
        self.assertIn(name, SvrfPrinter().emit(node))
        self.check(f"VARIABLE Count::Columns 39\n{WRAP} Count::Columns * 2", INVALID, "Count::Columns * 2")
        self.check(f"{WRAP} Later\nVARIABLE LATER 95", "semantic.variable.before_definition", "Later")
        self.check(WRAP + " Absent", "semantic.reference.scalar_undefined", "Absent")
        self.check(WRAP + " Absent", "semantic.reference.scalar_undefined", "Absent", strict=False, severity="warning")

    def test_guarded_settings(self):
        for first, second, code in (
            (UNIT + " uF", UNIT + " 1e-9", "semantic.pex.duplicate_capacitance_unit"),
            (PREFIX + " Net_", PREFIX + ' "Line_"', "semantic.pex.duplicate_node_prefix"),
        ):
            self.check(first + " " + second, code, second, strict=False)
            split = f"#IFDEF Variant\n{first}\n#ELSE\n{second}\n#ENDIF"
            self.trees(split)
            self.check(split)
            self.check(split + "\n" + first, code, first)
            partial = f"#IFDEF Variant\n{first}\n#ENDIF\n{second}"
            self.check(partial, code, second, strict=False, severity="warning")
            self.check(partial, code, second)
        self.check(f"{UNIT} nF {PREFIX} Alt_ {WRAP} 120 {WRAP} nO")

    def test_format_context(self):
        prefix = PREFIX + " Blue_"
        view = "PEX NETLIST view.out CALIBREVIEW LAYOUTNAMES"
        other = 'PEX NETLIST DISTRIBUTED "Other.out" DSPF LAYOUTNAMES'
        for src in (prefix + "\n" + other, other + "\n" + prefix):
            self.trees(src)
            self.check(src, FORMAT, prefix, strict=False, severity="warning")
            self.check(src, FORMAT, prefix)
            self.check(src + "\n" + view)
        self.check(f"#IFDEF Select\n{prefix}\n{view}\n#ELSE\n{other}\n#ENDIF")
        self.check(f"{prefix}\n#IFDEF Select\n{view}\n#ELSE\n{other}\n#ENDIF",
                   FORMAT, prefix, strict=False, severity="warning")

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "SVRF_MANUAL_ROOT is not configured")
    def test_simple_prefix_format_and_recovery(self):
        prefix = PREFIX + " Q"
        view = "PEX NETLIST SIMPLE v CALIBREVIEW LAYOUTNAMES"
        other = "PEX NETLIST SIMPLE d DSPF LAYOUTNAMES"
        for outputs in (view, other, other + "\n" + view):
            src = prefix + "\n" + outputs
            self.trees(src)
            self.check_diagnostics(src, [(FORMAT, "error", 0, len(prefix))] if outputs == other else [])
            self.check_diagnostics(src, [(FORMAT, "warning", 0, len(prefix))] if outputs == other else [], strict=False)

        # An incomplete view must not suppress the warning for a recovered output.
        broken = view.rsplit(" ", 1)[0]
        start = len(prefix) + 1
        end = start + len(broken)
        src = prefix + "\n" + broken + "\n" + other
        self.check_diagnostics(src, [("validation.parse_error", "error", end+1, end+4)])
        self.check_diagnostics(src, [
            (FORMAT, "warning", 0, len(prefix)),
            ("semantic.error_node", "error", start, end),
            ("parser.parse_error", "warning", end+1, end+4),
        ], strict=False)

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "SVRF_MANUAL_ROOT is not configured")
    def test_selection_operand_after_limit(self):
        for tail in ('1 NET "x"', "1 WITH WIDTH < 5"):
            for gap in (" ", "\n"):
                for row in (WRAP + " 95", WRAP + " NO", UNIT + " nF", PREFIX + " Q"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        self.check_diagnostics(src, [])
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])
                row = WRAP + " (92 + )"
                src = row + gap + tail
                self.check_diagnostics(src, [("validation.parse_error", "error", len(row)-1, len(row))])
                recovered, _ = parse_with_diagnostics(src)
                error, kept = recovered.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertIsInstance(kept, ast.DRCOp)
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
        for tail in ("COPY 2", "NET::Q = COPY 2"):
            row = WRAP + " NO 7"
            src = row + " " + tail
            self.check_diagnostics(src, [("validation.parse_error", "error", len(row)-1, len(row))])
            recovered, _ = parse_with_diagnostics(src)
            self.assertEqual([n.source_text for n in recovered.statements], [row, tail])

    def test_statement_boundaries(self):
        for head, field in ((UNIT, " nF"), (PREFIX, " Hi_"), (WRAP, " 95"), (WRAP, " nO")):
            self.check(head, MISSING, head)
            for tail in ("NO = COPY 2", "Pex::Kept = COPY 3", "K { COPY 1 }", "LAYER Metal 5",
                         "AND 3 4", "3 AND 4", "(3 AND 4) OR 5", "4 AREA < 2", "4 COPY", "[ PROPERTY P ]"):
                for value in ("", field):
                    with self.subTest(head=head, value=value, tail=tail):
                        row = head + value
                        src = row + " // next\r\n " + tail
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])
                        self.check(src, None if value else MISSING, row)

    def test_malformed_fields_and_recovery(self):
        cases = (
            (UNIT, "pH", "pH"), (UNIT, '"nF"', '"nF"'), (UNIT, "uF::part", "uF"),
            (UNIT, "1 + 2", "+"), (UNIT, "1e-6 nF", "nF"), (UNIT, "1::part", "1"),
            (PREFIX, "26", "26"), (PREFIX, 'X "Y"', '"Y"'), (PREFIX, "[ nested = COPY 2 ]", "["),
            (WRAP, '"NO"', '"NO"'), (WRAP, "NO + 3", "+"), (WRAP, "90\n93", "93"),
            (WRAP, "18 // split\n+", "18"), (WRAP, "(92 + )", ")"), (WRAP, '97 + "a"', "97"),
            (WRAP, "88 [ nested = COPY 3 ]", "["), (WRAP, "89 (nested = 1)", "("),
            *((head, "Mixed::", "::") for head in (UNIT, WRAP, PREFIX)),
        )
        for head, field, site in cases:
            for gap, tail in ((" ", "Keep = COPY 2"), ("\r\n", "K { COPY 3 }"), (" ", "4 AND 5")):
                with self.subTest(head=head, field=field, gap=gap, tail=tail):
                    row = head + " " + field
                    src = row + gap + tail
                    start = row.rindex(site)
                    self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(site))])
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                     [("parser.parse_error", start, start+len(site))])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row+gap), len(src)))])
