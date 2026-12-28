"""LITHO setup files and convolution contracts, without external decks."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


def setup(name, parameters="SCALE 1 GAUSS 2"):
    return f"LITHO FILE {name} [\n{parameters}\n]\n"


class LithoDeclarations(CrossParserChecks):
    def test_spelling_boundaries_and_literal_text(self):
        body = '[ trailing\n // ]\n [nested] "a ]" /* ] */\n #DEFINE INNER 1\n %raw | &\nignored ]'
        for name in ("MiX.ed", "A-B", "Block:O", '"setup one"', "123"):
            with self.subTest(name=name):
                src = "litho /* note */\n file\n"+name+body+"\nLAYER Metal 2"
                tree, _ = self.trees(src)
                directive, layer = tree.statements
                self.assertEqual(directive.keywords, ["LITHO", "FILE"])
                ident, clause = directive.arguments
                self.assertIsInstance(ident, ast.StringLiteral)
                self.assertEqual((ident.value, ident.source_text), (name.strip('"'), name))
                self.assertEqual((clause.text, clause.source_text), (body, body))
                self.assertEqual((clause.start_offset, clause.end_offset),
                                 (src.index(body), src.index(body)+len(body)))
                self.assertEqual(layer.name, "METAL")
                self.assertEqual(SvrfPrinter().emit(directive), "LITHO FILE "+name+" "+body)
                self.check(src)

    def test_recovery_does_not_consume_the_following_assignment(self):
        for bad in ("LITHO FILE", "LITHO FILE [\nX\n]", 'LITHO FILE "" [\nX\n]', 'LITHO\nFILE\n"" [\nX\n]',
                    "LITHO FILE MyBlock", "LITHO FILE MyBlock [\nscale 1 gauss 1", "LITHO\nFILE\nBlock\n[\nX"):
            with self.subTest(bad=bad):
                src = bad + "\nKeep = COPY Src"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree = parse(src)
                error, keep = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertIn("directive:LITHO", error.message)
                self.assertEqual(keep.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_only_outer_includes_expand(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"layers").write_bytes(b"LAYER M 1\n")
            deck = root/"deck"
            src = setup("Config", 'INCLUDE "absent"\n#INCLUDE "missing"')
            src += 'INCLUDE "layers"\nOut = COPY M\n'
            deck.write_bytes(src.encode())
            report = validate_svrf(src, filename=str(deck), strict=True, follow_includes=True, run_directory=root)
            self.assertFalse(report.diagnostics)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                p = subprocess.run([str(Path(exe).resolve()), "--strict", "--validate", "--diagnostics", deck.name],
                                   cwd=root, capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 0)
                self.assertEqual(json.loads(p.stdout), [])

    def test_repeated_names_use_branch_coverage_not_textual_order_alone(self):
        a, b = setup("Filter.A"), setup('"fIlter.a"')
        name, code = '"fIlter.a"', "semantic.litho.duplicate"
        self.check(a+b, code, name)
        self.check(a+"LAYER Filter.A 2\n")
        self.check("#ifdef X\n"+a+"#else\n"+b+"#endif\n")
        self.check("#ifdef X\n"+a+"#endif\n#ifndef X\n"+b+"#endif\n")
        partial = "#ifdef X\n"+a+"#endif\n"+b
        self.check(partial, code, name, strict=False, severity="warning")
        self.check(partial, code, name)
        self.check("#ifdef X\n"+a+"#else\n"+a+"#endif\n"+b, code, name, strict=False)
        self.check("#ENCRYPT\n"+a+"#ENDCRYPT\n"+b, code, name)
        self.check("DMACRO A {\n"+a+"}\nDMACRO B {\n"+b+"}\n")


class ConvolutionParameters(CrossParserChecks):
    prefix = "LAYER M 1\nLAYER Tag 2\nResult = DENSITY CONVOLVE M "
    ref = prefix + "> 0 FILE cfg\n"
    mixed = "SCALE 1 GAUSS 2\nSCALE -2 FRACTAL 1 RMAX 4"

    def test_parameter_checks_apply_to_inline_and_forward_named_files(self):
        for parameters, code in (
            (self.mixed, "kernel"),
            ("scale -2 fractal -0.5 rmax 3", "fractal"),
            ("SCALE 1 FRACTAL 0.0e+9 RMAX 1", "fractal"),
            ("SCALE 1 FRACTAL 1.5 RMIN 2", "rmax"),
            ("SCALE 1 FRACTAL 1.5 RMAX", "rmax"),
            ("SCALE 1 FRACTAL 1.5 RMAX 3 PARTIAL AUTO", "partial"),
            ("SCALE 1 FRACTAL 1 RMAX 3 CONVOLUTION_GRID AUTO\nSCALE 1 FRACTAL 2 RMAX 4 PARTIAL AUTO", "partial"),
            ("SCALE 1 FRACTAL 1.5 RMAX 3 CONVOLUTION_GRID AUTO PARTIAL AUTO", None),
            ("SCALE 1 GAUSS", "kernel_fields"),
            ("GAUSS 2", "kernel_fields"),
            ("SCALE GAUSS 2", "kernel_fields"),
            ("SCALE 1 FRACTAL 1e-1000 RMAX 3", None),
            ("scale 1 gauss 1\nfill_layer 3", "marker"),
            ("scale -1 gauss 2\nSCALE 2 GAUSS 3", None),
            ('scale 1 fractal "sample.table" rmax 3', None),
            ("scale 1 fractal 2 rmax 3\nscale 2 fractal 1e-5 rmax 2", None),
        ):
            with self.subTest(parameters=parameters):
                diag = "semantic.density."+code if code else None
                definition = setup("Cfg", parameters)
                self.check(self.ref+definition, diag, "FILE cfg")
                self.check(definition+self.ref, diag, "FILE cfg")
                inline = "FILE [\n"+parameters+"\n]"
                self.check(self.prefix+"> 0 "+inline, diag, inline)

    def test_unrelated_payloads_and_external_names_remain_opaque(self):
        self.check(setup("Unused", self.mixed)+self.ref)
        self.check(self.ref.replace("cfg", '"not-a-local-file"'))
        self.check(self.ref+setup("Cfg", 'SCALE 1 GAUSS 2\n// '+self.mixed.replace("\n", " ") +
                                  '\n<SvrfStart>\n'+self.mixed+'\n<SVRFEND>\n"FILL_LAYER"\n/* fill_layer */'))
        self.check(self.ref+"LITHO FILE Cfg [ FILL_LAYER 1\nSCALE 1 GAUSS 2\nFILL_LAYER 2 ]")
        self.check(self.ref+setup("Cfg", "#ifdef X\n"+self.mixed+"\n#endif"))
        self.check(self.prefix+"Tag > 0 FILE cfg\n"+setup("cfg", "SCALE 1 GAUSS 2\nfill_layer 0.1"))
        self.check(self.prefix+"Tag > 0 FILE cfg\n"+setup("cfg"), "semantic.density.marker",
                   "Tag", strict=False, severity="warning")

    def test_conditional_name_resolution(self):
        def scenarios():
            for left in ("bad", "good", "external"):
                for right in ("bad", "good", "external"):
                    def arm(kind):
                        if kind == "external":
                            return ""
                        return setup("CfG", self.mixed) if kind == "bad" else setup("CFG")
                    src = "#ifdef X\n"+arm(left)+"#else\n"+arm(right)+"#endif\n"+self.ref
                    site = src.rindex("FILE cfg")
                    bad = (left, right).count("bad")
                    yield src, [] if not bad else [
                        ("semantic.density.kernel", "error" if bad == 2 else "warning", site, site+8)]
        check_matrix(self, list(scenarios()))
