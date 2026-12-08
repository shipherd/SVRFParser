import tempfile
import unittest
from itertools import product
from pathlib import Path

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf, validate_svrf_file
from svrf_parser.exceptions import LexerError, ParseError
from svrf_parser.printer import SvrfPrinter


def writer(specs, name="Report", dest='"Out.Txt"', flags=""):
    return (f"{name} {{ DFM RDB ASCII OUTPUT FILE {dest} {flags}\nFORMAT SPECS\n"
            + specs + "\nEND FORMAT SPECS\n}")


class RdbAsciiTests(unittest.TestCase):
    def test_inline_templates_and_multiple_specs(self):
        for nl, priority, dbu, head in product(("\n", "\r\n", "\r"), ("", "CELLS LAYERS", "LAYERS CELLS"),
                                              ("", "DBU"), ("DFM RDB ASCII", "dfm /*h*/\nrdb\nascii")):
            raw = ('[ // header note\n  # \u03bb \U0001f9ed\n\t%1 %4.2 %(someProperty) %e4 | " [ }\n'
                   'INCLUDE ghost\n#IFDEF NOT_A_DIRECTIVE\n literal ] inside\n\n\t]')
            first = ("PRIORITY " + priority + " " if priority else "") + dbu + " FORMAT " + raw + " Base ;"
            s = ("LAYER Base 2\n" + writer(first + '\nFORMAT FILE "Mixed.fmt" ;', flags="TOP HIGHPREC")
                 + "\nNEXT = Base").replace("DFM RDB ASCII", head).replace("\n", nl)
            with self.subTest(newline=repr(nl), priority=priority, dbu=dbu, head=head):
                tree = parse(s, strict=True)
                op, = tree.statements[1].body
                self.assertEqual((op.op, tree.statements[-1].name), ("DFM RDB ASCII", "NEXT"))
                self.assertEqual([m.keywords for m in op.modifiers[1:]], [["TOP"], ["HIGHPREC"]])
                a, b = op.operands
                self.assertIsInstance(a, ast.RdbAsciiSpec)
                self.assertEqual((a.priority, a.dbu, [v.name for v in a.layers]), (priority.split(), bool(dbu), ["BASE"]))
                tmpl = a.template
                self.assertEqual((tmpl.kind, tmpl.value, s[tmpl.start_offset:tmpl.end_offset]),
                                 ("INLINE", raw.replace("\n", nl), raw.replace("\n", nl)))
                self.assertEqual((b.template.kind, b.template.value, b.layers), ("FILE", "Mixed.fmt", []))
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
                self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_file_options_and_layer_scope(self):
        s = 'LAYER A 1\n' + writer('FORMAT FILE "Missing.fmt" (A OR Absent) ;', dest="${OUT}/Mix.Txt")
        v = validate_svrf(s, strict=True, follow_includes=False)
        self.assertEqual([(d.code, s[d.start_offset:d.end_offset]) for d in v.diagnostics],
                         [("semantic.reference.undefined", "Absent")])
        for op, code in ((writer('FORMAT FILE "template" ;'), "semantic.rdb.ascii_layers"),
                         ('DFM RDB ASCII OUTPUT FILE "out" FORMAT SPECS FORMAT FILE "t" A ; END FORMAT SPECS',
                          "semantic.rdb.scope")):
            self.assertEqual([d.code for d in validate_svrf('LAYER A 1\n'+op, strict=True).diagnostics], [code])

    def test_invalid_syntax_does_not_drop_next_rule(self):
        for specs in ("", 'FORMAT FILE bare A ;', 'DBU DBU FORMAT FILE "T" A ;',
                      'PRIORITY CELLS CELLS FORMAT FILE "T" A ;', 'FORMAT FILE "" A ;',
                      'FORMAT [ trailing text\n#\n] A ;', 'FORMAT FILE "T" A;', 'FORMAT FILE "T" A'):
            s = writer(specs) + "\nNext { COPY A }"
            with self.subTest(specs=specs):
                with self.assertRaises(ParseError):
                    parse(s, strict=True)
                tree, diagnostics = parse_with_diagnostics(s)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                bad, = tree.statements[0].body
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertTrue(bad.source_text.endswith("END FORMAT SPECS"))
                self.assertEqual(tree.statements[-1].name, "NEXT")
        with self.assertRaises(LexerError):
            parse(writer('FORMAT [\nonly an inline ] is not a terminator ;'), strict=True)
        with self.assertRaises(ParseError):
            parse(writer('FORMAT FILE "T" A ;', flags="TOP TOP"), strict=True)
        s = 'R { DFM RDB ASCII OUTPUT FILE out FORMAT SPECS FORMAT FILE "t" A\nAfter = A\nCOPY After\n}'
        tree, ds = parse_with_diagnostics(s)
        self.assertEqual(len(ds), 1)
        self.assertEqual([type(n) for n in tree.statements[0].body], [ast.ErrorNode, ast.LayerAssignment, ast.UnaryOp])

    def test_output_collisions_are_path_and_case_sensitive(self):
        spec = 'FORMAT FILE "fmt" A ;'
        first, second = writer(spec, "One"), writer(spec, "Two")
        for body, expected in ((first+"\n"+second, "semantic.rdb.duplicate_output"),
                               ("#IFDEF F\n"+first+"\n#ENDIF\n"+second, "semantic.rdb.conditional_output"),
                               ("#IFDEF F\n"+first+"\n#ELSE\n"+second+"\n#ENDIF", None),
                               (first+"\n"+writer(spec, "Two", '"OUT.TXT"'), None),
                               (writer(spec, "One", '"$OUT"')+"\n"+writer(spec, "Two", '"$OUT"'), None)):
            s = "LAYER A 1\n" + body
            for strict in (False, True):
                result = validate_svrf(s, strict=strict)
                expected_level = "warning" if not strict and expected == "semantic.rdb.conditional_output" else "error"
                self.assertEqual([(d.code, d.severity, s[d.start_offset:d.end_offset]) for d in result.diagnostics],
                                 [(expected, expected_level, '"Out.Txt"')] if expected else [])

    def test_includes_only_outside_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"real").write_bytes(b"LAYER A 1\n")
            raw = "FORMAT [\nINCLUDE not_a_file\n/*\nINCLUDE not_a_file_either\n*/\n#ENDIF\n] A ;"
            (root/"deck").write_bytes((writer(raw)+"\nINCLUDE real").encode())
            result = validate_svrf_file(root/"deck", strict=True, run_directory=root)
            self.assertFalse(result.diagnostics)
            self.assertEqual({p.name for p in root.iterdir()}, {"deck", "real"})

    def test_format_word_outside_ascii_is_not_literal_text(self):
        s = 'LAYER Format 1\nX = DFM PROPERTY Format [key = AREA(Format)]'
        self.assertFalse(any(isinstance(n, ast.RdbAsciiTemplate) for n in parse(s, strict=True).walk()))
        with self.assertRaises(LexerError):
            parse('DFM // RDB ASCII\nX = DFM PROPERTY FORMAT [\n|\n]', strict=True)

    def test_literal_wrappers_and_scope_exit(self):
        inner = 'LAYER A 1\n' + writer('FORMAT [\n# literal | %1\n] A ;')
        for source, status in (('#ENCRYPT\n'+inner+'\n#ENDCRYPT', 'plaintext'),
                               ('#!tvf\ntvf::VERBATIM {\n'+inner+'\n}', 'literal')):
            tree = parse(source, strict=True)
            self.assertEqual(tree.statements[0].parse_status, status)
            tmpl, = (n for n in tree.walk() if isinstance(n, ast.RdbAsciiTemplate))
            self.assertEqual(source[tmpl.start_offset:tmpl.end_offset], tmpl.value)
        with self.assertRaises(LexerError):
            parse(inner + '\nX = DFM PROPERTY FORMAT [\n|\n]', strict=True)

    def test_truncated_template_points_to_bracket_in_included_file(self):
        data = writer("FORMAT [\n# no closing line").replace("\n", "\r\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"main").write_bytes(b"INCLUDE child\r\n")
            (root/"child").write_bytes(data.encode())
            result = validate_svrf_file(root/"main", strict=True, run_directory=root)
            d, = result.diagnostics
            self.assertEqual((d.code, Path(d.filename).name, d.start_offset, d.end_offset),
                             ("validation.lexer_error", "child", data.index("["), data.index("[")+1))
            self.assertEqual((d.end_line, d.end_col), (d.line, d.col+1))
