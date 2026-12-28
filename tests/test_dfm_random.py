"""Random spot fault sections, names, layer roles and CAF consumers."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import LexerError, ParseError
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER Rail 21\nLAYER Pad 22\nLAYER Area.bound 23\n"
LISTS = ('LAYOUT CELL LIST Picks "unit*"\nLAYOUT PRESERVE CELL LIST Picks\n'
         'LAYOUT NET LIST SignalSet "sig*"\n')
HEADER = "DFM SPEC RANDOM SPOT FAULT Trial.set"
SHORT = "Bridge.x Rail Pad SHORT EXCLUDE FAULTS BETWEEN Rail & Pad ;"
OPEN = "Break.y Rail OPEN ;"
COMPLEX = "Delta.z Bridge.x EXCLUDING Break.y ;"
PRIMITIVES = "\n".join((HEADER, "PRIMITIVE FAULTS", SHORT, OPEN, "END PRIMITIVE FAULTS"))
SPEC = "\n".join((PRIMITIVES, "COMPLEX FAULTS", COMPLEX, "END COMPLEX FAULTS"))
CAF = "DFM CAF SPEC Trial.set Delta.z R .75 INSIDE OF LAYER Area.bound"


class DfmRandomTests(CrossParserChecks):
    def test_sections_and_dotted_names(self):
        src = LAYERS + SPEC + "\nOut.map = " + CAF
        tree, _ = self.trees(src)
        self.check(src)
        spec, use = tree.statements[-2:]
        self.assertIsInstance(spec, ast.DfmSpec)
        self.assertEqual((spec.kind, spec.variant, spec.name, spec.source_text),
                         ("RANDOM", "SPOT FAULT", "Trial.set", SPEC))
        self.assertEqual([n.source_text for n in spec.body], SPEC.splitlines()[1:])
        first, last = spec.body[1], spec.body[-2]
        label, a, b, mode, exclusion, end = first.arguments
        self.assertIsInstance(label, ast.TraceName)
        self.assertEqual((label.name, a.name, b.name, mode.kind, end.source_text),
                         ("Bridge.x", "RAIL", "PAD", "SHORT", ";"))
        self.assertEqual(exclusion.kind, "EXCLUDE FAULTS BETWEEN")
        self.assertEqual([arg.source_text for arg in exclusion.arguments], ["Rail", "&", "Pad"])
        self.assertEqual([n.name for n in last.walk() if isinstance(n, ast.TraceName)],
                         ["Delta.z", "Bridge.x", "Break.y"])
        self.assertEqual(use.name, "OUT.MAP")
        op = use.expression
        self.assertEqual((op.op, op.operands, op.source_text), ("DFM CAF", [], CAF))
        names, radius, extent = op.modifiers
        self.assertEqual([n.name for n in names.arguments], ["Trial.set", "Delta.z"])
        self.assertEqual(radius.arguments[0].value, .75)
        self.assertEqual(extent.arguments[0].name, "AREA.BOUND")
        self.assertEqual(extent.end_offset, len(src))

    def test_wrapped_and_quoted_fields(self):
        for sep in (" ", "\n", "\r\n// continuation\r\n"):
            with self.subTest(separator=repr(sep)):
                src = sep.join((SPEC + "\n" + CAF).split())
                tree, _ = self.trees(src)
                spec, use = tree.statements
                self.assertEqual(spec.body[-1].source_text, sep.join(("END", "COMPLEX", "FAULTS")))
                self.assertEqual(use.modifiers[-1].arguments[0].source_text, "Area.bound")
        src = (PRIMITIVES.replace("Trial.set", '"Trial set"').replace("Bridge.x", '"Bridge x"')
               .replace("Rail", "Deck::Rail").replace(" & ", "/* join */&"))
        tree, _ = self.trees(src)
        spec, = tree.statements
        self.assertEqual(spec.name, "Trial set")
        self.assertIsInstance(spec.body[1].arguments[0], ast.StringLiteral)
        self.assertEqual(spec.body[1].arguments[1].name, "DECK::RAIL")

    def test_multiple_layers_and_exclusions(self):
        row = ("Mix Rail Pad Tap SHORT EXCLUDE FAULTS BETWEEN Rail & Pad "
               "EXCLUDE FAULTS BETWEEN Tap & Rail ;")
        src = LAYERS + "LAYER Tap 24\n" + PRIMITIVES.replace(SHORT, row)
        tree, _ = self.trees(src)
        self.check(src)
        entry = tree.statements[-1].body[1]
        self.assertEqual(entry.source_text, row)
        self.assertEqual([n.name for n in entry.walk() if isinstance(n, ast.LayerRef)],
                         ["RAIL", "PAD", "TAP", "RAIL", "PAD", "TAP", "RAIL"])

    def test_direct_caf_modes_and_boundaries(self):
        for mode in ("OPEN", "SHORT", "SHORT EXCLUDING OPEN", "OPEN EXCLUDING SHORT"):
            with self.subTest(mode=mode):
                op = "DFM CAF Rail " + mode + " R .1 .3 D 2 INSIDE OF LAYER Area.bound"
                tree, _ = self.trees(LAYERS + op + "\nR OR Pad\nD = COPY Rail")
                use, following, assignment = tree.statements[-3:]
                self.assertEqual(use.source_text, op)
                self.assertEqual([n.kind for n in use.modifiers], [mode, "R", "D", "INSIDE OF LAYER"])
                self.assertEqual([n.name for n in use.walk() if isinstance(n, ast.LayerRef)],
                                 ["RAIL", "AREA.BOUND"])
                self.assertEqual((following.left.name, assignment.name), ("R", "D"))
        tree, _ = self.trees(PRIMITIVES + "\nCOMPLEX = COPY Pad\n" + CAF)
        self.assertEqual(tree.statements[1].name, "COMPLEX")
        tree, _ = self.trees(PRIMITIVES + "\nCOMPLEX OR Rail")
        self.assertEqual(tree.statements[1].left.name, "COMPLEX")
        for sep in (" ", "\n"):
            tree, _ = self.trees("DFM CAF Rail SHORT R 1" + sep + "EXCLUDE SKEW Pad")
            caf, directive = tree.statements
            self.assertEqual(caf.source_text, "DFM CAF Rail SHORT R 1")
            self.assertEqual(directive.source_text, "EXCLUDE SKEW Pad")
        for tail, name in (("PORTSLAYER Pad", "GROUPED"), ("RESULT CELLS Picks", "WITHOUT")):
            src = "DFM CAF Rail OPEN R 1 " + tail
            tree, _ = self.trees(src + "\n" + name + " OR Rail")
            caf, following = tree.statements
            self.assertEqual((caf.source_text, following.left.name), (src, name))

    def test_caf_options(self):
        for fields in ("Rail Pad SHORT R .2 EXCLUDE FAULTS BETWEEN Rail & Pad POLYGONAL",
                       "Rail OPEN R .5 PORTSLAYER Pad GROUPED BY Rail INSIDE OF EXTENT",
                       "Rail OPEN R .5 PORTSLAYER Pad\nGROUPED BY Rail RESULT CELLS Picks\nWITHOUT TOPCELL",
                       "Rail OPEN R 1 INSIDE OF EXTENT METRIC OCTAGONAL RESULT NETS SignalSet",
                       "Rail SHORT R 1 EXCLUDE FAULTS BETWEEN Rail & Rail INSIDE OF LAYER Pad METRIC SQUARE",
                       "Rail SHORT R 1 INSIDE OF 1 2 3 4 METRIC OCTAGONAL WINDOW 2 3",
                       "Rail OPEN R 1 RESULT CELLS Picks WITHOUT\nTOPCELL NUMWIN 4"):
            with self.subTest(fields=fields):
                src = LAYERS + LISTS + "Out.map = DFM CAF " + fields
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[-1].expression.source_text, "DFM CAF " + fields)
                self.check(src)

    def test_caf_open_layer_and_name_roles(self):
        fields = ("Rail Pad OPEN R .2 .4 D 3 INSIDE OF LAYER Area.bound Pad "
                  "PORTSLAYER Pad GROUPED BY Rail PORTSLAYER Rail RESULT NETS SignalSet")
        for sep in (" ", "\n"):
            src = LAYERS + LISTS + "Out.map = DFM CAF " + sep.join(fields.split())
            tree, _ = self.trees(src)
            self.check(src)
            op = tree.statements[-1].expression
            self.assertEqual([n.name for n in op.operands], ["RAIL", "PAD"])
            self.assertEqual([n.name for n in op.walk() if isinstance(n, ast.LayerRef)],
                             ["RAIL", "PAD", "AREA.BOUND", "PAD", "PAD", "RAIL", "RAIL"])
            self.assertEqual([n.value for n in op.walk() if isinstance(n, ast.NumberLiteral)], [.2, .4, 3])
            label, = op.modifiers[-1].arguments
            self.assertIsInstance(label, ast.StringLiteral)
            self.assertEqual(label.value, "SignalSet")

    def test_caf_reference_roles(self):
        prefix = LAYERS + "Out.map = DFM CAF Rail OPEN R "
        for tail in ("Missing", "1 D Missing", "1 INSIDE OF 0 0 4 Missing", "1 NUMWIN Missing"):
            self.check(prefix + tail, "semantic.reference.scalar_undefined", "Missing")
        for tail in ("INSIDE OF LAYER", "PORTSLAYER", "PORTSLAYER Pad GROUPED BY"):
            self.check(prefix + "1 " + tail + " Missing", "semantic.reference.undefined", "Missing")

    def check_caf_error(self, fields, following="Keep = COPY Rail", expected="LayerAssignment"):
        src = "Out.map = DFM CAF " + fields + "\n" + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, kept = tree.statements
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual((type(kept).__name__, kept.source_text), (expected, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([n["type"] for n in nodes], ["ErrorNode", expected])
            self.assertEqual(nodes[-1]["span"]["start_offset"], src.index(following))

    def test_caf_exclusive_options(self):
        for first, second in (("WINDOW 3", "NUMWIN 4"), ("RESULT NETS Signals", "HIERARCHICAL"),
                              ("RESULT NETS Signals", "WINDOW 3"), ("RESULT NETS Signals", "NUMWIN 2"),
                              ("EXCLUDE FAULTS BETWEEN Rail & Rail", "METRIC OCTAGONAL")):
            for a, b in ((first, second), (second, first)):
                with self.subTest(first=a, second=b):
                    self.check_caf_error("Rail SHORT R 1 " + a + "\n" + b)
        for mode in ("SHORT EXCLUDING OPEN", "OPEN EXCLUDING SHORT"):
            self.check_caf_error("Rail " + mode + " R 1 RESULT NETS Signals")

    def test_caf_missing_fields_and_recovery(self):
        self.check_caf_error("Rail OPEN D 2 R 1")
        for tail in ("EXCLUDE", "EXCLUDE FAULTS BETWEEN Rail & POLYGONAL",
                     'RESULT CELLS\n""', 'RESULT NETS\n""', "RESULT CELLS\nWITHOUT TOPCELL",
                     "WINDOW 2\nWINDOW 3", "PORTSLAYER\nPad"):
            with self.subTest(tail=tail):
                self.check_caf_error("Rail SHORT R 1 " + tail)
        for result in ("CELLS", "NETS"):
            self.check_caf_error("Rail OPEN R 1 RESULT " + result, "Rail OR Pad", "BinaryOp")

    def test_local_validation(self):
        self.check(LAYERS + SPEC.replace("Bridge.x EXCLUDING", "BRIDGE.X EXCLUDING"))
        for src, code, site in (
            (PRIMITIVES.replace("Break.y", "bridge.X"), "duplicate", "bridge.X"),
            (SPEC.replace("Delta.z", "BRIDGE.X"), "duplicate", "BRIDGE.X"),
            (SPEC.replace("EXCLUDING Break.y", "EXCLUDING Unknown"), "primitive", "Unknown"),
            (SPEC.replace("Delta.z Bridge.x", "Delta.z Delta.z"), "primitive", "Delta.z"),
            (SPEC.replace("& Pad", "& Area.bound"), "exclusion", "Area.bound"),
        ):
            with self.subTest(code=code, site=site):
                self.check(LAYERS + src, "semantic.dfm_random." + code, site)
        self.check(LAYERS + PRIMITIVES.replace("Rail OPEN", "OtherLayer OPEN"),
                   "semantic.reference.undefined", "OtherLayer")

    def test_invalid_entries_leave_next_definition(self):
        missing_name = "DFM SPEC RANDOM SPOT FAULT"
        for src in (missing_name, HEADER, HEADER + " PRIMITIVE FAULTS END PRIMITIVE FAULTS",
                    SPEC.replace("SHORT", "OPEN"), SPEC.replace("Rail & Pad", "Rail Pad"),
                    SPEC.replace(" & ", " && "), SPEC.replace("OPEN ;", "OPEN;"),
                    SPEC.replace("OPEN ;", "OPEN"), SPEC.replace("END PRIMITIVE", "END COMPLEX"),
                    SPEC.replace("EXCLUDING", ""), SPEC.replace("EXCLUDING Break.y", "EXCLUDING"),
                    SPEC.replace("END COMPLEX FAULTS", ""), SPEC + "\nCOMPLEX FAULTS",
                    "DFM CAF SPEC Trial.set R 1", "DFM CAF Rail OPEN EXCLUDING OPEN R 1",
                    "DFM CAF Rail SHORT R", "DFM CAF Rail SHORT R 1 INSIDE OF LAYER"):
            with self.subTest(case=src):
                text = src + "\nKeep = COPY Rail"
                with self.assertRaises(ParseError):
                    parse(text, strict=True)
                tree, errors = parse_with_diagnostics(text)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, keep = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(keep.name, "KEEP")
                if src == missing_name:
                    self.assertIn("[statement_head:DFM -> next_statement:KEEP]", broken.message)
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(text, "--strict", "--ast", rc=1)
                    recovered = json.loads(self.native(text, "--ast"))["statements"]
                    self.assertEqual([n["type"] for n in recovered], ["ErrorNode", "LayerAssignment"])
                    self.assertEqual(recovered[-1]["name"], "KEEP")
                    if src == missing_name:
                        self.assertEqual(recovered[0], broken.to_dict(False))

    def test_single_ampersand_is_not_a_general_operator(self):
        for src in ("Rail & Pad", "Rail | Pad", "EXCLUDE EDGE Rail & Pad"):
            with self.subTest(src=src), self.assertRaises(LexerError):
                Lexer(src)
        self.assertEqual(Lexer("Rail && Pad").tokens()[1].raw, "&&")
