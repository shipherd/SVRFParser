"""Single-device netlist filters and their boundary with unused-device options."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX NETLIST FILTER"
SYNTAX = "validation.parse_error"


class PexNetlistFilterTests(CrossParserChecks):
    def test_selector_and_option_spans(self):
        gap = " // wrap\r\n "
        for side in ("", "LaYoUt", "sOurCe"):
            for action in ("", "sHoRt"):
                flags = [word for word in (side, action) if word]
                row = gap.join([*HEAD.lower().split(), "mP", "(", "FastN", ")", *flags])
                src = "  " + row + " // end"
                with self.subTest(side=side, action=action):
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    selector, *options = node.arguments
                    self.assertIsInstance(selector, ast.DeviceSelector)
                    self.assertEqual((selector.start_offset, selector.end_offset),
                                     (src.index("mP"), src.index(")") + 1))
                    for name, raw in ((selector.component_type, "mP"), (selector.component_subtype, "FastN")):
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertEqual((name.name, name.source_text), (raw, raw))
                        self.assertEqual((name.start_offset, name.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                    for opt, raw in zip(options, flags, strict=True):
                        self.assertIsInstance(opt, ast.GeometryOption)
                        self.assertEqual((opt.kind, opt.arguments, opt.source_text), (raw.upper(), [], raw))
                        self.assertEqual((opt.start_offset, opt.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_literal_names(self):
        for raw, component, model in (
            ("rC", "rC", None), ("Unused", "Unused", None), ("Unused(Bank)", "Unused", "Bank"),
            ('"Bank A" ( "Cold Cell" )', "Bank A", "Cold Cell"),
            ('Source::Mixed (sec:\n"Low V")', "Source::Mixed", 'sec:"Low V"'),
            ("Short:Unit (Layer)", "Short:Unit", "Layer"),
            ("Short:\nBank (Layer)", "Short:Bank", "Layer"), ("AG(Layout)", "AG", "Layout"),
        ):
            with self.subTest(raw=raw):
                src = HEAD + " " + raw + " SOURCE SHORT"
                tree, _ = self.trees(src)
                self.check(src)
                selector, side, action = tree.statements[0].arguments
                self.assertEqual((side.kind, action.kind), ("SOURCE", "SHORT"))
                self.assertEqual(selector.source_text, raw)
                for value, expected in ((selector.component_type, component), (selector.component_subtype, model)):
                    if expected is None:
                        self.assertIsNone(value)
                    elif raw.startswith('"'):
                        self.assertIsInstance(value, ast.StringLiteral)
                        self.assertEqual((value.value, value.source_text), (expected, '"' + expected + '"'))
                    else:
                        self.assertIsInstance(value, ast.TraceName)
                        self.assertEqual(value.name, expected)

    def test_unused_filter_disambiguation(self):
        for word in ("OPTION", "OPTIONS"):
            prefix = HEAD + " UNUSED"
            long = prefix + " " + word
            src = prefix + " " + word + "::Keep = COPY 1\n" + long + " AG\n" + prefix + " SHORT"
            tree, _ = self.trees(src)
            self.check(src)
            first, assignment, other, last = tree.statements
            self.assertEqual((first.source_text, assignment.source_text), (prefix, word + "::Keep = COPY 1"))
            self.assertEqual(other.keywords, long.split())
            self.assertEqual([opt.kind for opt in other.arguments], ["AG"])
            for node in (first, last):
                self.assertEqual(node.keywords, HEAD.split())
                selector = node.arguments[0]
                self.assertIsInstance(selector, ast.DeviceSelector)
                self.assertEqual((selector.component_type.name, selector.component_subtype), ("UNUSED", None))
            self.assertEqual(last.arguments[1].kind, "SHORT")
            self.check(long + "::Alias", SYNTAX, word)
            self.check(long + "\n::Alias", SYNTAX, word)
            tree, _ = self.trees(long + "\n::Keep = COPY 1")
            first, assignment = tree.statements
            self.assertEqual(first.source_text, prefix)
            self.assertEqual(assignment.source_text, word + "\n::Keep = COPY 1")
        for word in ("OPT", "OPTIONAL", "OPTIONSS", '"OPTIONS"'):
            self.check(HEAD + " UNUSED " + word + " AG", SYNTAX, word)

    def test_filter_prefix_in_netlist_filename(self):
        for filename in ("FiLter/Run.sp", "Filter-Mix.sp", "Filter::Deck", "FilterExtra.sp"):
            with self.subTest(filename=filename):
                src = "PEX NETLIST " + filename + " HSPICE LAYOUTNAMES"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.keywords, ["PEX", "NETLIST"])
                path = node.arguments[0]
                self.assertIsInstance(path, ast.TraceName)
                self.assertEqual((path.name, path.source_text), (filename, filename))
                self.assertEqual((path.start_offset, path.end_offset), (12, 12 + len(filename)))

    def test_missing_and_invalid_names(self):
        for tail in ("", " LAYER Keep 7", "\nLAYOUT PATH \"Next.gds\"", " R = COPY 1"):
            src = HEAD + tail
            tree, _ = self.trees(src)
            self.assertEqual((tree.statements[0].source_text, tree.statements[0].arguments), (HEAD, []))
            self.check(src, "semantic.directive.missing_argument", HEAD)
        for tail, site in (('""', '""'), ('R("")', '""'), ('"Cap*"(Cold)', '"Cap*"'), ("Mos?", "Mos?")):
            src = HEAD + " " + tail
            self.trees(src)
            self.check(src, "semantic.directive.invalid_value", site)

    def test_invalid_fields(self):
        for tail, site in (
            ("SOURCE", "SOURCE"), ("LAYOUT SHORT", "LAYOUT"), ("SHORT", "SHORT"),
            ("3", "3"), ("(Low)", "("), ("R()", ")"), ("R(5)", "5"), ("R(Cold Hot)", "Hot"),
            ("R(Cold::)", "Cold"), ("R(Cold", ""), ("R(Cold)(Hot)", "("), ("R, C", ","),
            ("R C", "C"), ("R OPEN", "OPEN"), ("R SHORT Pin", "Pin"), ('R "SHORT"', '"SHORT"'),
            ("R SOURCE LAYOUT", "LAYOUT"), ("R LAYOUT SOURCE", "SOURCE"), ("R SHORT SOURCE", "SOURCE"),
            ("R LAYOUT LAYOUT", "LAYOUT"), ("R SHORT SHORT", "SHORT"), ("R SHORTER", "SHORTER"),
            ("R Layout::Alias", "Layout"), ("R Short:Alias", "Short"), ("R[pin=g]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + " " + tail, SYNTAX, site)

    def test_adjacent_statements(self):
        for tail in ("Unused", "R(Cold) SOURCE", "M LAYOUT SHORT"):
            row = HEAD + " " + tail
            for following in ("Short = COPY A", "Source::Keep = COPY B", "Layout { COPY A }",
                              "1 AND Base", "Short AND Base", "(Base) OR Top", "Base AREA > 2",
                              'LAYOUT PATH "Run/Next.gds"', "SOURCE PRIMARY Top", "DEVICE M seed G D S",
                              HEAD + " C", HEAD + " UNUSED OPTIONS RE"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))

    def test_recovery_leaves_next_statement(self):
        for tail, site in (("R(", None), ("R(Cold", None), ("R() SHORT", ")"), ("R[pin=g]", "["),
                           ("R SHORT\nLAYOUT", "LAYOUT"), ("R::", "::"), ("R(Low:", ":")):
            bad = HEAD + " " + tail
            for following in ("Short = COPY 1", "LAYER Keep 9", 'LAYOUT PATH "Next.gds"', "UNIT LENGTH 1",
                              "Check { COPY 1 }", "1 AND 2", "Base AREA > 2", HEAD + " UNUSED OPTION RC"):
                for gap in (("\n",) if site in {":", "::"} else (" ", "\n")):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        src = bad + gap + following
                        pos = bad.rindex(site) if site else len(bad + gap)
                        stop = pos + len(site or following.split()[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, stop)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        warning, = diagnostics
                        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                         ("parser.parse_error", pos, stop))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))
