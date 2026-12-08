"""Defect radius ownership, input roles and mode-specific static constraints."""
import tempfile
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf, validate_svrf_file
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts, LAYER_EXPRESSION, SCALAR_EXPRESSION
from svrf_parser.printer import SvrfPrinter

OP = "DFM CRITICAL AREA "
DEFS = "LAYER Wire 1\nLAYER Mask 2\nVARIABLE Rad 2\n"


class CriticalAreaTests(unittest.TestCase):
    def tree(self, source):
        tree = parse(source, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def test_selections_across_modes_and_lines(self):
        for mode in ("SHORT", "OPENWIRE", "OPENUWIRE", "OPENVIA"):
            for sep in (" ", "\n  "):
                for chosen in (None, 0, 1, 2):
                    head = "short Wire" if mode == "SHORT" else "Wire "+mode
                    if mode == "OPENVIA":
                        head += sep+"Mask"
                    fields = ["REGION OCTAGONAL"] + [
                        "s "+v+(sep+"output" if i == chosen else "") for i,v in enumerate(("0", "Rad", "(Rad + 1)"))]
                    fields.extend(["D (Rad - 1)"] + (["EXCLUDE EDGE Mask", "POLYGONAL"] if mode == "SHORT" else []))
                    src = DEFS+"Check {\nX = "+OP+head+sep+sep.join(fields)+"\nCOPY Wire\n}"
                    with self.subTest(mode=mode, multiline=sep != " ", chosen=chosen):
                        t = self.tree(src)
                        assign, following = t.statements[-1].body
                        op = assign.expression
                        self.assertEqual((op.op, op.operands[0].name, op.constraints, following.op),
                                         (OP.strip(), "WIRE", [], "COPY"))
                        m, region, *rest = op.modifiers
                        self.assertEqual((m.kind, [a.name for a in m.arguments], region.kind),
                                         (mode, ["MASK"] if mode == "OPENVIA" else [], "REGION OCTAGONAL"))
                        radii = rest[:3]
                        self.assertEqual([r.value.source_text for r in radii], ["0", "Rad", "(Rad + 1)"])
                        self.assertEqual([r.output is not None for r in radii], [i == chosen for i in range(3)])
                        for j,r in enumerate(radii):
                            self.assertIsInstance(r, ast.DefectRadius)
                            self.assertEqual(r.source_text, fields[j+1])
                            if r.output:
                                self.assertEqual((r.output.kind, r.output.source_text, r.output.end_offset),
                                                 ("OUTPUT", "output", r.end_offset))
                        self.assertEqual([f.kind for f in rest[3:]],
                                         ["D"] + (["EXCLUDE EDGE", "POLYGONAL"] if mode=="SHORT" else []))
                        ctx = annotate_expression_contexts(t)
                        self.assertIn(LAYER_EXPRESSION, ctx.get(op.operands[0]))
                        for layer in m.arguments + (rest[-2].arguments if mode == "SHORT" else []):
                            self.assertIn(LAYER_EXPRESSION, ctx.get(layer))
                        for scalar in [r.value for r in radii] + rest[3].arguments:
                            self.assertIn(SCALAR_EXPRESSION, ctx.get(scalar))
                        self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)

    def test_boundaries_and_editable_output_selection(self):
        src = ("X = "+OP+"Wire OPENVIA\nS 1\nOUTPUT\nS 2\nS AND Mask\n"
               "S = COPY Wire\nOUTPUT { COPY Mask }\nEXCLUDE SKEW Mask")
        t = self.tree(src)
        assign, binary, other, check, directive = t.statements
        mode, a, b = assign.expression.modifiers
        self.assertEqual((mode.arguments, binary.op, other.name, check.name, directive.keywords[:2]),
                         ([], "AND", "S", "OUTPUT", ["EXCLUDE", "SKEW"]))
        b.output, a.output = a.output, None
        b.value.value = 3
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        expr = self.tree("X = ("+OP+'Wire OPENVIA "enc mask" S Rad) OR Side').statements[0].expression
        self.assertEqual((expr.op, expr.left.modifiers[0].arguments[0].value), ("OR", "enc mask"))
        expr = self.tree("X = "+OP+"Wire OPENVIA S::Guard S OUTPUT::rad").statements[0].expression
        self.assertEqual((expr.modifiers[0].arguments[0].name, expr.modifiers[1].value.name), ("S::GUARD", "OUTPUT::RAD"))
        expr = self.tree("X = "+OP+"Wire SHORT S S D D").statements[0].expression
        self.assertEqual((expr.modifiers[1].value.name, expr.modifiers[2].arguments[0].name), ("S", "D"))

    def test_static_constraints_and_diagnostic_sites(self):
        cases = [
            ("OPENWIRE S 0 S 0 METRIC SQUARE", None, None), ("OPENUWIRE S Rad REGION OCTAGONAL", None, None),
            ("SHORT", "missing_radius", "SHORT"), ("OPENWIRE S (-2)", "radius", "(-2)"),
            ("SHORT S 4 S Rad S 3", "order", "3"), ("SHORT S 1 D (1 - 2)", "depth", "(1 - 2)"),
            ("SHORT S 1 OUTPUT S 2 OUTPUT", "output", "OUTPUT"), ("SHORT S 1 D 0 D Rad", "duplicate", "D Rad"),
            ("SHORT S 1 OPENWIRE", "mode", "OPENWIRE"), ("OPENVIA S 2 METRIC SQUARE", "option", "METRIC SQUARE"),
            ("OPENWIRE S 1 EXCLUDE EDGE Mask", "option", "EXCLUDE EDGE Mask"),
            ("OPENUWIRE S 1 POLYGONAL", "option", "POLYGONAL"),
            ("SHORT S 1 REGION OCTAGONAL REGION OCTAGONAL", "duplicate", "REGION OCTAGONAL"),
        ]
        for tail, code, text in cases:
            with self.subTest(tail=tail):
                src = DEFS+"A = "+OP+"Wire "+tail
                self.tree(src)
                ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
                self.assertEqual([(d.code, d.start_offset, src[d.start_offset:d.end_offset]) for d in ds],
                                 [("semantic.critical_area."+code, src.rindex(text), text)] if code else [])
        src = DEFS+"A = "+OP+"Wire OPENVIA MissingMask S MissingRadius D MissingDepth"
        ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds],
                         [("semantic.reference.undefined", "MissingMask"),
                          ("semantic.reference.scalar_undefined", "MissingRadius"),
                          ("semantic.reference.scalar_undefined", "MissingDepth")])

    def test_connectivity_depends_on_mode_and_layer_inputs_not_radii(self):
        defs = DEFS+"Linked = NET Wire VDD\nCONNECT Result\nResult = "+OP
        for tail, depends in (("Wire SHORT S 1", True), ("Wire SHORT S 1 POLYGONAL", False),
                              ("Wire OPENWIRE S 1", False), ("Wire OPENVIA Linked S 1", True),
                              ("Wire SHORT POLYGONAL EXCLUDE EDGE Linked S 1", True), ("Wire OPENWIRE S Linked", False)):
            with self.subTest(tail=tail):
                src = defs+tail
                ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds],
                                 [("semantic.connect.dependent_layer", "Result")] if depends else [])

    def test_malformed_clause_recovers_at_next_rule(self):
        for tail in ("SHORT", "Wire", "Wire S 1", "Wire SHORT S", "Wire SHORT S OUTPUT", "Wire SHORT OUTPUT S 1",
                     "Wire SHORT S 1 EXCLUDE EDGE", "Wire SHORT S 1 METRIC", "Wire SHORT S 1 REGION",
                     "Wire OPENWIRE S 1 OUTPUT D"):
            src = "Bad = "+OP+tail+"\nNext { COPY Wire }"
            with self.subTest(tail=tail):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.assertEqual(parse(src).statements[-1].name, "NEXT")

    def test_included_duplicate_reports_second_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, child = Path(tmp, "deck"), Path(tmp, "models")
            root.write_text("LAYER Wire 1\nINCLUDE models\n", encoding="ascii")
            src = "X = "+OP+"Wire SHORT S 0 OUTPUT\n S 1\n OUTPUT"
            child.write_bytes(src.encode("ascii"))
            d, = validate_svrf_file(root, strict=True, run_directory=Path(tmp)).diagnostics
            self.assertEqual((d.code, d.start_offset, src[d.start_offset:d.end_offset], Path(d.filename), d.include_stack),
                             ("semantic.critical_area.output", src.rindex("OUTPUT"), "OUTPUT", child, (str(root),)))
