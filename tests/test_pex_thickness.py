"""A PEX equation is not a sequence of deck statements or geometric layer expressions."""
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class ThicknessTests(unittest.TestCase):
    layers = "LAYER Wire 8\nLAYER Shield 9\n"
    ordinary = "PEX THICKNESS Wire EQN [ Result = width() ]"
    ronly = "PEX THICKNESS Wire EQN ronly [ R = density() ]"

    def read(self, src):
        p = parse(src, strict=True)
        self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p), strict=True)))
        return p

    def assert_checks(self, src, want):
        self.read(src)
        for strict in (False, True):
            ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
            self.assertEqual([(d.code, d.severity, src[d.start_offset:d.end_offset]) for d in ds],
                             [(code, "error" if strict or hard else "warning", site) for code, hard, site in want])

    def test_case_preserving_math_and_boundaries(self):
        src = self.layers + ('pex\nthickness\nWire\neqn\n[\nPROPERTY Total, Scratch;\n'
                             'Scratch = hypot(width(), 3) + 4 * (-density());\n'
                             'IF (!(Scratch >= 1 && Scratch != 2)) {\n Total = fmax(Scratch, 0)\n}'
                             ' ELSE IF (Scratch == 5 || width() < .5) Total = 2; ELSE { Total = 0 }\n'
                             'Out = Scratch ? Total : (Total + 1)\n]\nAFTER = COPY Wire')
        p = self.read(src)
        n, after = p.statements[-2:]
        self.assertEqual((type(n), n.layer.name, n.kind, n.ronly, after.name), (ast.PexThickness, "WIRE", "EQN", None, "AFTER"))
        prop, setting, branch, last = n.body
        self.assertEqual([x.name for x in prop.names], ["Total", "Scratch"])
        self.assertEqual((setting.target.name, setting.value.op, setting.value.left.name, setting.value.right.op),
                         ("Scratch", "+", "hypot", "*"))
        self.assertEqual((branch.condition.op, branch.condition.operand.op, branch.elseifs[0][0].op), ("!", "&&", "||"))
        self.assertEqual([arm[0].target.name for arm in (branch.then_body, branch.elseifs[0][1], branch.else_body)],
                         ["Total"]*3)
        self.assertEqual((last.value.op, last.value.left.name, last.value.right.right.op), ("?:", "Scratch", "+"))
        for item in n.walk():
            if isinstance(item, ast.EquationName):
                self.assertEqual(src[item.start_offset:item.end_offset], item.name)
        self.assert_checks(src, [])

    def test_nominal_and_ronly_are_distinct_forms(self):
        src = 'LAYER "wire name" 8\nVARIABLE V 2\nPEX THICKNESS "wire name" NOMINAL (V / 2)\n'
        n = self.read(src).statements[-1]
        self.assertEqual((n.layer.value, n.kind, n.value.op, n.body), ("wire name", "NOMINAL", "/", []))
        self.assert_checks(src, [])
        raw = self.ronly.replace("Wire", "prop")
        n = self.read(raw).statements[0]
        self.assertEqual((n.layer.name, n.ronly.text, n.ronly.source_text), ("PROP", "RONLY", "ronly"))
        self.assertEqual(self.read("PEX = COPY Wire\nTHICKNESS { COPY Wire }").statements[0].name, "PEX")

    def test_operators_and_deck_wildcards_stay_in_their_own_language(self):
        src = self.layers + ("PEX THICKNESS Wire EQN [\nInclude = std::frexp(1,&Exp); Include(Exp);\n"
                             "Out = a?b:c?d:e; Mask = (1<<2)|4 & 7 >> 1\n]\nAFTER { COPY W? }")
        p = self.read(src)
        n, rule = p.statements[-2:]
        call, local, cond, mask = n.body
        self.assertEqual((call.value.name, call.value.args[1].op, call.value.args[1].operand.name),
                         ("std::frexp", "&", "Exp"))
        self.assertEqual((call.target.name, local.name), ("Include", "Include"))
        self.assertEqual((cond.value.op, cond.value.right.right.op), ("?:", "?:"))
        self.assertEqual((mask.value.op, mask.value.left.op, mask.value.right.op, mask.value.right.right.op),
                         ("|", "<<", "&", ">>"))
        self.assertEqual(rule.body[0].operand.name, "W?")
        broken = "PEX THICKNESS Wire EQN [\nX = 0\nAFTER { COPY W? }"
        err, rule = parse(broken).statements
        self.assertEqual((type(err), rule.body[0].operand.name), (ast.ErrorNode, "W?"))

    def test_unexpanded_fragments_and_plaintext_payloads(self):
        for keyword in ("INCLUDE", "#INCLUDE"):
            eq = f'PEX THICKNESS Wire EQN [\n{keyword} "fragment"\n]'
            n = self.read(self.layers + eq).statements[-1]
            inc, = n.body
            self.assertEqual((inc.path, inc.preprocessor), ("fragment", keyword.startswith("#")))
            self.assert_checks(self.layers + eq, [])
            payload = self.read(self.layers + "#ENCRYPT\n" + eq + "\n#ENDCRYPT").statements[-1]
            self.assertEqual((payload.parse_status, type(payload.body[0])), ("plaintext", ast.PexThickness))

    def test_binary_precedence_and_left_associativity(self):
        groups = ("||", "&&", "|", "^", "&", "== !=", "< <= > >=", "<< >>", "+ -", "* / %")
        rank = {op: level for level, group in enumerate(groups) for op in group.split()}
        pairs = [(a, b) for a in rank for b in rank]
        src = self.layers + "PEX THICKNESS Wire EQN [\n" + "\n".join(
            f"Result = a {a} b {b} c" for a, b in pairs) + "\n]"
        body = self.read(src).statements[-1].body
        self.assertEqual(len(body), len(pairs))
        for (a, b), row in zip(pairs, body):
            n = row.value
            if rank[a] >= rank[b]:
                self.assertEqual((n.op, n.left.op, n.right.name), (b, a, "c"))
            else:
                self.assertEqual((n.op, n.left.name, n.right.op), (a, "a", b))

    def test_layer_kind_and_companion_visibility(self):
        missing = [("semantic.pex.ronly_companion", True, "ronly")]
        partial = [("semantic.pex.conditional_companion", False, "ronly")]
        for text, want in (
                (self.ronly + "\n" + self.ordinary, []),
                (self.ronly + "\nPEX THICKNESS Wire NOMINAL 1", missing),
                (self.ronly + "\n" + self.ordinary.replace("Wire", "Shield"), missing),
                (self.ronly + "\n#IFDEF MODE\n" + self.ordinary + "\n#ENDIF", partial),
                (self.ronly + "\n#IFDEF MODE\n" + self.ordinary + "\n#ELSE\n" + self.ordinary + "\n#ENDIF", []),
                ("#IFDEF MODE\n" + self.ronly + "\n#ELSE\n" + self.ordinary + "\n#ENDIF", missing),
                (self.ronly + "\nDMACRO G {\n" + self.ordinary + "\n}", missing),
                ("Derived = COPY Wire\nPEX THICKNESS Derived NOMINAL 1", [("semantic.pex.original_layer", True, "Derived")]),
                ("#IFDEF F\nDerived = COPY Wire\n#ELSE\nLAYER Derived 7\n#ENDIF\nPEX THICKNESS Derived NOMINAL 1",
                 [("semantic.pex.original_layer", False, "Derived")]),
                ("PEX THICKNESS Wire EQN [ X = density(1) ]", [("semantic.pex.measurement_arity", True, "density(1)")]),
                ("PEX THICKNESS Wire EQN []", [("semantic.pex.empty_equation", True, "PEX THICKNESS Wire EQN []")])):
            with self.subTest(text=text):
                self.assert_checks(self.layers + text, want)

    def test_equation_errors_do_not_promote_local_assignments(self):
        for bad in ("WHILE (x) { x = 1 }", "FOR (x) { x = 1 }", "DO { x = 1 }", "SWITCH (x) { x = 1 }",
                    "x = fmax(,2)", "x = 1 +", "IF (x) { y = 3", "PROPERTY ,", "x = (1 + 2",
                    "x = 1 trailing", "x = 1.2 3", "x = left&", "x = a?b"):
            src = "PEX THICKNESS Wire EQN [\n" + bad + "\n]\nAFTER = COPY Wire"
            with self.subTest(bad=bad):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                nodes = parse(src).statements
                self.assertEqual([type(n) for n in nodes], [ast.ErrorNode, ast.LayerAssignment])
                self.assertEqual(nodes[-1].name, "AFTER")
        for prefix in ("PEX THICKNESS Wire EQN [\nX = width()\n", "PEX THICKNESS Wire NOMINAL\n",
                       "PEX THICKNESS Wire EQN\n", "PEX THICKNESS Wire\n"):
            for tail in ("AFTER = COPY Wire", "AFTER { COPY Wire }"):
                src = prefix + tail
                with self.subTest(prefix=prefix, tail=tail):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    nodes = parse(src).statements
                    self.assertEqual((type(nodes[0]), len(nodes), nodes[-1].name), (ast.ErrorNode, 2, "AFTER"))
        for missing in ("PEX THICKNESS", "PEX THICKNESS\nWire NOMINAL", "PEX THICKNESS Wire EQN RONLY"):
            for tail in ("LAYER After 3", "After { COPY Wire }"):
                src = missing + "\n" + tail
                with self.subTest(missing=missing, tail=tail):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    err, next_stmt = parse(src).statements
                    self.assertEqual((type(err), next_stmt.name), (ast.ErrorNode, "AFTER"))
