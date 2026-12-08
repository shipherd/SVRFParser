"""DFM SIZE owns its property fields, but not an enclosing operation's operands."""
import json
import os
import subprocess
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets


class DfmSizeTests(unittest.TestCase):
    def native(self, src, *flags):
        return subprocess.run([os.environ["SVRF_NATIVE_EXE"], *flags, "-"], input=src.encode(),
                              capture_output=True, check=True, timeout=20).stdout

    def checked(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        if os.getenv("SVRF_NATIVE_EXE"):
            native = json.loads(self.native(src, "--strict", "--ast", "--spans"))
            def sites(t):
                return [(n["type"], offsets(n)) for n in descendants(t)]
            self.assertEqual(sites(native), sites(tree.to_dict()))
            formatted = self.native(src, "--strict", "--format").decode()
            self.assertTrue(tree.structurally_equal(parse(formatted, strict=True)))
            self.assertEqual(json.loads(self.native(formatted, "--strict", "--ast")),
                             json.loads(json.dumps(tree.to_dict(False))))
        return tree

    def test_names_masks_and_sites(self):
        for reference, label in (("mIxEd", "mIxEd"), ('"Spacing Value"', "Spacing Value"),
                                 ('(( "STEP" ))', "STEP"), ('Local::"My Step"', "Local::My Step")):
            src = 'Out = DFM SIZE Wire\nBY '+reference+'\nSTEP 0\nOUTSIDE OF (M OR W)\nBEVEL 2 ALLOW 45\nTRUNCATE 0'
            op = self.checked(src).statements[0].expression
            by, step, mask, bevel, truncate = op.modifiers
            self.assertEqual((op.op, op.operands[0].name, op.constraints), ("DFM SIZE", "WIRE", []))
            name, = by.arguments
            self.assertIsInstance(name, ast.DfmSizeName)
            self.assertEqual((name.name, name.source_text, by.source_text), (label, reference, "BY "+reference))
            self.assertEqual((step.arguments[0].value, mask.kind, mask.arguments[0].op), (0, "OUTSIDE OF", "OR"))
            self.assertEqual((bevel.arguments[1].source_text, truncate.arguments[0].value), ("ALLOW 45", 0))

    def test_recovery_and_boundaries(self):
        for tail in ("W STEP 2", "W BY", "W BY p STEP", "W BY p BY 2", "W BY p EXTRA",
                     "W BY p ALLOW 45", "W BY p BEVEL 2 ALLOW 44", "W BY p BEVEL 2 BEVEL 3",
                     "W BY p OVERUNDER MAX AVG", "W BY p UNDEROVER MIN", "W BY p UNDEROVER OVERLAP ONLY",
                     "W BY p OVERLAP", "W BY p INSIDE OF"):
            src = "R {\nOut=DFM SIZE "+tail+"\nKeep=COPY W\n}"
            tree, ds = parse_with_diagnostics(src)
            error, following = tree.statements[0].body
            self.assertEqual(([d.code for d in ds], type(error), following.name), (["parser.parse_error"], ast.ErrorNode, "KEEP"))
            if os.getenv("SVRF_NATIVE_EXE"):
                native = json.loads(self.native(src, "--ast", "--spans"))
                bad, keep = native["statements"][0]["body"]
                self.assertEqual((bad["type"], offsets(bad), keep["name"], offsets(keep)),
                                 ("ErrorNode", (error.start_offset, error.end_offset), "KEEP",
                                  (following.start_offset, following.end_offset)))
        for rhs, owner in (("MAGNIFY DFM SIZE W BY P BY 2", "MAGNIFY"), ("OR DFM SIZE W BY P Q", "OR"),
                           ("DFM SIZE W BY P INSIDE Q", "INSIDE")):
            out, keep = self.checked("Out="+rhs+"\nMAX::Tail=COPY W").statements
            self.assertEqual((out.expression.op, keep.name), (owner, "MAX::TAIL"))
