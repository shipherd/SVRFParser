"""TSV and field solver operands, domain checks and recovery boundaries."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


COUPLING = "PEX 3DIC COUPLING"
REFERENCE = "PEX 3DREFERENCE"
MODEL = "PEX NETLIST 3DIC ViaA FILE ViaModel"
REQUEST = COUPLING + " ViaA ANALOG MAXDISTANCE 12.5"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexCouplingTests(CrossParserChecks):
    def test_wrapped_digital_request(self):
        src = ("pex\n3dic\ncoupling\nAnalog::Top\nDiGiTaL\n8.75e7\n"
               "maxdistance\n12.25\nPEX NETLIST 3DIC Analog::Top FILE ViaModel SUBNODE Mid")
        tree, _ = self.trees(src)
        self.check(src)
        request, model = tree.statements
        self.assertIsInstance(request, ast.Directive)
        self.assertEqual(request.keywords, COUPLING.split())
        self.assertEqual((request.start_offset, request.end_offset), (0, src.index("\nPEX")))
        self.assertEqual(model.keywords, ["PEX", "NETLIST", "3DIC"])
        layer, mode, distance = request.arguments
        self.assertIsInstance(layer, ast.TraceName)
        self.assertEqual((layer.name, layer.source_text), ("Analog::Top", "Analog::Top"))
        for option, spelling, number in ((mode, "DiGiTaL\n8.75e7", 8.75e7), (distance, "maxdistance\n12.25", 12.25)):
            key, raw = spelling.split()
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, option.source_text), (key.upper(), spelling))
            value, = option.arguments
            self.assertIsInstance(value, ast.NumberLiteral)
            self.assertEqual((value.value, value.source_text), (number, raw))
            self.assertEqual((value.start_offset, value.end_offset), (src.index(raw), src.index(raw) + len(raw)))

    def test_analog_layer_names(self):
        for name in ('"Mixed TSV"', "Copy::ViaB", "Analog.ViaB", "Maxdistance:ViaB"):
            with self.subTest(name=name):
                src = (f"PEX NETLIST 3DIC CALIBRATED {name} FILE ViaModel\n"
                       f"{COUPLING} {name}\nanalog maxdistance .125")
                tree, _ = self.trees(src)
                self.check(src)
                layer, mode, limit = tree.statements[1].arguments
                if name.startswith('"'):
                    self.assertIsInstance(layer, ast.StringLiteral)
                    self.assertEqual(layer.value, name[1:-1])
                else:
                    self.assertIsInstance(layer, ast.TraceName)
                    self.assertEqual(layer.name, name)
                self.assertEqual(layer.source_text, name)
                self.assertEqual((mode.kind, mode.arguments, mode.source_text), ("ANALOG", [], "analog"))
                self.assertEqual((limit.kind, limit.arguments[0].value), ("MAXDISTANCE", 0.125))

    def test_solver_settings_in_source_order(self):
        pairs = [("regrid_limit", "0"), ("GRID_SIZE", "27"), ("Regrid_Multiplier", "1.5"),
                 ("ITERATION_LIMIT", "1"), ("iteration_tolerance", "4e-9"), ("REGRID_ABORT_FACTOR", ".001")]
        src = REFERENCE.lower() + "\n" + "\n".join(k + "\n" + v for k, v in pairs)
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, REFERENCE.split())
        self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
        for opt, (key, raw) in zip(node.arguments, pairs, strict=True):
            self.assertIsInstance(opt, ast.GeometryOption)
            self.assertEqual((opt.kind, opt.source_text), (key.upper(), key + "\n" + raw))
            number, = opt.arguments
            self.assertIsInstance(number, ast.NumberLiteral)
            self.assertEqual((number.value, number.source_text), (float(raw), raw))

    def test_numeric_expressions_and_variables(self):
        src = ("VARIABLE steps 3\nVARIABLE pitch 0.25\n" + MODEL + "\n"
               + COUPLING + " ViaA DIGITAL steps * 2e6 MAXDISTANCE pitch\n"
               + REFERENCE + " GRID_SIZE (steps + 1) REGRID_MULTIPLIER 1")
        tree, _ = self.trees(src)
        self.check(src)
        _, mode, distance = tree.statements[-2].arguments
        self.assertIsInstance(mode.arguments[0], ast.BinaryOp)
        self.assertIsInstance(distance.arguments[0], ast.LayerRef)
        self.assertEqual(distance.arguments[0].name, "PITCH")
        for row in (REFERENCE + " GRID_SIZE countA", COUPLING + " ViaA ANALOG MAXDISTANCE countA"):
            self.check("VARIABLE countA 0\n" + MODEL + "\n" + row, INVALID, "countA")
        self.check(MODEL + "\n" + COUPLING + " ViaA DIGITAL MissingHz MAXDISTANCE 6",
                   "semantic.reference.scalar_undefined", "MissingHz")

    def test_solver_domains_and_duplicate_pairs(self):
        for key, value in (("GRID_SIZE", "0"), ("GRID_SIZE", "3.5"), ("ITERATION_LIMIT", "-2"),
                           ("ITERATION_LIMIT", "1.125"), ("ITERATION_TOLERANCE", "0"),
                           ("REGRID_ABORT_FACTOR", "-2e-8"), ("REGRID_LIMIT", "-1"),
                           ("REGRID_LIMIT", ".5"), ("REGRID_MULTIPLIER", ".999")):
            with self.subTest(key=key, value=value):
                src = f"{REFERENCE} {key} {value}"
                self.trees(src)
                self.check(src, INVALID, value)
        repeat = "grid_size\n8"
        src = REFERENCE + " GRID_SIZE 7 REGRID_LIMIT 0\n" + repeat
        self.trees(src)
        self.check(src, "semantic.directive.argument_shape", repeat)

    def test_coupling_domains(self):
        for fields, site in (('"" ANALOG MAXDISTANCE 4', '""'), ("ViaA ANALOG MAXDISTANCE 0", "0"),
                             ("ViaA DIGITAL 9e7 MAXDISTANCE -0.1", "-0.1")):
            with self.subTest(site=site):
                src = MODEL + "\n" + COUPLING + " " + fields
                self.trees(src)
                self.check(src, INVALID, site)

    def test_models_and_netlist_output(self):
        self.check(REQUEST, "semantic.pex.coupling_companion", REQUEST)
        self.check(REQUEST + "\n" + MODEL)
        for fmt in ("DSPF", "SPEF", "HSPICE"):
            src = f"{REQUEST}\nPEX NETLIST OutA {fmt} LAYOUTNAMES\n{MODEL}"
            self.check(src, "semantic.pex.coupling_subnode", REQUEST)
            self.check(src + " SUBNODE MidTap")
        self.check(MODEL + " SUBNODE Mid\nPEX NETLIST OutA ELDO LAYOUTNAMES\n" + REQUEST,
                   "semantic.pex.coupling_format", REQUEST)

    def test_configuration_paths(self):
        one, two = REFERENCE + " GRID_SIZE 9", REFERENCE + " REGRID_LIMIT 0"
        self.check(one + "\n" + two, "semantic.pex.duplicate_3dreference", two)
        src = f"#IFDEF Fast\n{one}\n{MODEL}\n#ELSE\n{two}\n{MODEL}\n#ENDIF\n{REQUEST}"
        self.trees(src)
        self.check(src)
        src = f"#IFDEF Fast\n{MODEL}\n#ENDIF\n{REQUEST}"
        self.check(src, "semantic.pex.conditional_companion", REQUEST, strict=False, severity="warning")
        self.check(src, "semantic.pex.conditional_companion", REQUEST)
        self.check(f"#IFDEF Fast\n{MODEL}\n#ELSE\n{REQUEST}\n#ENDIF", "semantic.pex.coupling_companion", REQUEST)

    def test_following_statements(self):
        for row in (REQUEST, REFERENCE + " GRID_SIZE 4"):
            for following in ("GRID_SIZE = COPY M1", "MAXDISTANCE { COPY M1 }", "Keep::Tile = COPY M1",
                              "LAYER Track 7", "GRID_SIZE AND M2"):
                for sep in (" ", "\n"):
                    with self.subTest(row=row, following=following, sep=sep):
                        tree, _ = self.trees(row + sep + following)
                        request, kept = tree.statements
                        self.assertEqual((request.source_text, kept.source_text), (row, following))

    def test_missing_fields_and_extra_options(self):
        for command in (COUPLING, REFERENCE):
            self.check(command, "semantic.directive.missing_argument", command)
        for tail, site in (("ANALOG MAXDISTANCE 1", "ANALOG"), ("ViaA", ""), ("ViaA DIGITAL", ""),
                           ("ViaA DIGITAL MAXDISTANCE 2", "MAXDISTANCE"), ("ViaA ANALOG 5 MAXDISTANCE 2", "5"),
                           ("ViaA DIGITAL 4 ANALOG MAXDISTANCE 2", "ANALOG"), ("ViaA ANALOG MAXDISTANCE", ""),
                           ("ViaA ANALOG MAXDISTANCE 2\nMAXDISTANCE 3", "MAXDISTANCE"),
                           ("ViaA ANALOG MAXDISTANCE 2 7", "7")):
            with self.subTest(tail=tail):
                self.check(COUPLING + " " + tail, SYNTAX, site)
        for tail, site in (("GRID_SIZE", ""), ("GRID_SIZE REGRID_LIMIT 3", "REGRID_LIMIT"),
                           ("GRID_SIZE 4 5", "5"), ("GRID_SIZE 2\nUNKNOWN_SETTING 6", "UNKNOWN_SETTING"),
                           ('ITERATION_LIMIT "large"', '"large"'), ("REGRID_LIMIT 1, GRID_SIZE 2", ",")):
            with self.subTest(tail=tail):
                self.check(REFERENCE + " " + tail, SYNTAX, site)

    def test_error_recovery(self):
        for row in (COUPLING + " ViaA\nDIGITAL", COUPLING + " ViaA ANALOG MAXDISTANCE",
                    REQUEST + "\nMAXDISTANCE\n8", REFERENCE + " GRID_SIZE 2\nREGRID_LIMIT",
                    REFERENCE + " GRID_SIZE\nREGRID_LIMIT\n3", REFERENCE + " GRID_SIZE 1 extra",
                    REFERENCE + " GRID_SIZE 1 [bad = 3]", REFERENCE + " GRID_SIZE -"):
            for following in ("Keep = COPY M1", "GRID_SIZE { COPY M1 }", "LAYER Track 7"):
                for sep in (" ", "\n"):
                    with self.subTest(row=row, following=following, sep=sep):
                        src = row + sep + following
                        with self.assertRaises(ParseError):
                            parse(src, strict=True)
                        roots = [parse(src).to_dict()]
                        if os.getenv("SVRF_NATIVE_EXE"):
                            self.native(src, "--strict", "--ast", rc=1)
                            roots.append(json.loads(self.native(src, "--ast", "--spans")))
                        for root in roots:
                            error, kept = root["statements"]
                            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(row))))
                            self.assertEqual(offsets(kept), (len(row) + len(sep), len(src)))
