"""Operand ownership for PEX NETLIST files and bracketed shell commands."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import LexerError, ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets

SELECT = "PEX NETLIST SELECT FILE"
POSITION = "PEX NETLIST POSITION FILE"
POSTPROCESS = "PEX NETLIST POSTPROCESS"
SHAPE = "semantic.directive.argument_shape"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class PexNetlistFilesTests(CrossParserChecks):
    def test_file_roles_and_spans(self):
        for head in (SELECT, POSITION):
            for raw in ('"Out Map.sel"', '"YES"', "yEs", "No", "No::Layer", "yes-out",
                        "Layer/Map.A", "${OUT}/Run-01/Map.sel", "./Mixed/Tracks",
                        "$BASE/$RUN/Yes", '"/$ROOT/${CASE}.pos"', "cost$/No"):
                with self.subTest(head=head, raw=raw):
                    prefix = "\n".join(head.lower().split()) + " // field\r\n  "
                    src = prefix + raw
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), src))
                    arg, = node.arguments
                    self.assertEqual((arg.start_offset, arg.end_offset), (len(prefix), len(src)))
                    if raw.startswith('"'):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual(arg.value, raw[1:-1])
                    elif head == POSITION and raw.upper() in {"YES", "NO"}:
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))
                    else:
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, raw)

    def test_filename_environment_component_requires_a_name(self):
        for head in (POSITION, SELECT):
            for raw in ("$", "$/Out", "maps/$", '"maps/$/Out"', "${}", "maps/${RUN",
                        '"${}/Out"', '"${RUN/sub}/Out"'):
                with self.subTest(head=head, raw=raw):
                    row = head + " " + raw
                    src = row + "\nLAYER Kept 2"
                    tree, _ = self.trees(src)
                    self.check(src, INVALID, raw)
                    self.check(src, INVALID, raw, strict=False)
                    file, layer = tree.statements
                    self.assertEqual((file.source_text, layer.name), (row, "KEPT"))

    def test_command_is_one_verbatim_operand(self):
        for body in ("./Tools/Reformat", 'fix -e "a ] b"  && Next --tag=MiXeD',
                     "tool 'a [b]'\n  --use ${EXTRA}/Config", "step [nested] -n 42",
                     "filter | convert -p ']' | tidy", r"one \] | next @file & done",
                     "filter //tag/* | next [nested] #FLAG"):
            with self.subTest(body=body):
                arg = "[\n  " + body + "\n]"
                src = "pex netlist\npostprocess\n" + arg
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.source_text), (POSTPROCESS.split(), src))
                bracket, = node.arguments
                self.assertIsInstance(bracket, ast.BracketExpr)
                self.assertEqual(bracket.source_text, arg)
                command, = bracket.items
                self.assertIsInstance(command, ast.OperationClause)
                self.assertEqual((command.text, command.source_text), (body, body))
                self.assertEqual((command.start_offset, command.end_offset),
                                 (src.index(body), src.index(body) + len(body)))

    def test_shell_metacharacters_only_inside_the_command(self):
        prefix = "pEx /* gap */ NETLIST\nPOSTPROCESS [one|two] "
        src = prefix + "LAYER Kept 2"
        tree, _ = self.trees(src)
        command, layer = tree.statements
        self.assertEqual(command.arguments[0].items[0].text, "one|two")
        self.assertEqual((layer.name, layer.start_offset), ("KEPT", len(prefix)))
        for bad in (prefix + "|", "X = COPY Metal | Other", "PEX NETLIST POSTPROCESS_X [a|b]",
                    "PEX NETLIST SELECT FILE [a|b]", "X::PEX NETLIST POSTPROCESS [a|b]"):
            with self.subTest(bad=bad):
                with self.assertRaises(LexerError):
                    parse(bad, strict=True)
                self.check(bad, "validation.lexer_error", "|")

    def test_include_expansion_respects_command_boundaries(self):
        src = POSTPROCESS + ' [run |\nINCLUDE "absent"\n#INCLUDE "unused"\n]\n'
        src += 'INCLUDE "layers"\nOut = COPY Metal\n'
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "layers").write_bytes(b"LAYER Metal 2\n")
            deck = root / "deck"
            deck.write_bytes(src.encode())
            result = validate_svrf(src, filename=str(deck), strict=True, follow_includes=True, run_directory=root)
            self.assertFalse(result.diagnostics)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                p = subprocess.run([str(Path(exe).resolve()), "--strict", "--validate", "--diagnostics", deck.name],
                                   cwd=root, capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 0)
                self.assertEqual(json.loads(p.stdout), [])

    def test_statement_boundaries(self):
        prefix = "LAYER Metal 1\nLAYER Via 2\n"
        for row in (SELECT + " No", SELECT + ' "Run Map.sel"', POSITION + " Yes", POSTPROCESS + " [Format -v]"):
            for following in ("No::Layer = COPY Metal", '"YES" { COPY Via }', "Metal AND Via",
                              "(Metal OR Via) AND Via", "AND Metal Via", "OR 1 2", "NOT INSIDE Metal Via",
                              "Metal WITH WIDTH < 1", 'Metal NET "Sig"',
                              "LAYER NewLayer 3", SELECT + ' "Next.Map"'):
                for gap in (" ", " // next\r\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = prefix + row + gap + following
                        tree, _ = self.trees(src)
                        self.check(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))

    def test_file_arity_and_empty_values(self):
        for src, code, site in ((POSITION, SHAPE, POSITION), (SELECT, MISSING, SELECT),
                                (POSITION + " YES NO", SHAPE, POSITION + " YES NO"),
                                (POSITION + " NO\nNO", SHAPE, POSITION + " NO\nNO"),
                                (POSITION + ' "A" B', SHAPE, POSITION + ' "A" B'),
                                (POSITION + ' ""', INVALID, '""'), (SELECT + ' ""', INVALID, '""'),
                                (POSTPROCESS + ' [""]', INVALID, '""')):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src, code, site)
                self.check(src, code, site, strict=False)

    def test_missing_file_does_not_claim_a_statement(self):
        for head, code in ((POSITION, SHAPE), (SELECT, MISSING)):
            for following in ("YES = COPY Metal", "NO { COPY Metal }", "Metal AND Metal",
                              "(Metal) AND Metal", "Metal NOT INSIDE Metal", "Metal AND Metal OR Metal",
                              "Metal AND Metal CONNECTED", "LAYER Keep 9"):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, following=following, gap=gap):
                        src = "LAYER Metal 1\n" + head + gap + following
                        tree, _ = self.trees(src)
                        self.check(src, code, head)
                        missing, kept = tree.statements[1:]
                        self.assertEqual((missing.arguments, kept.source_text), ([], following))

    def test_unterminated_filename_preserves_next_declaration(self):
        for head in (SELECT, POSITION):
            for raw in ('"Open.sel', "'Open.sel", '"Escaped\\"'):
                with self.subTest(head=head, raw=raw):
                    bad = head + " " + raw
                    src = bad + "\nLAYER Kept 3"
                    self.check(src, SYNTAX, raw)
                    self.check_diagnostics(src, [
                        ("semantic.error_node", "error", 0, len(bad)),
                        ("parser.parse_error", "warning", len(head) + 1, len(bad)),
                    ], strict=False)
                    tree, _ = parse_with_diagnostics(src)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, "LAYER Kept 3"))

    def test_missing_and_malformed_command(self):
        for suffix, site in (("", ""), (" tool", "tool"), (' "tool"', '"tool"'),
                             (" []", "]"), (" [\n ]", "]"), (" [unfinished", "["),
                             (" [first] [second]", "["), (" [tool] extra", "extra")):
            with self.subTest(suffix=suffix):
                self.check(POSTPROCESS + suffix, SYNTAX, site)

    def test_prune_conflict_only_on_shared_paths(self):
        selected = SELECT + " Models.sel"
        pruned = "PEX NETLIST Out.Net DSPF LAYOUTNAMES PRUNE"
        for src in (selected + "\n" + pruned, pruned + " " + selected,
                    selected + "\n#IFDEF DETAIL\n" + pruned + "\n#ENDIF"):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src, SHAPE, "PRUNE")
        for src in ("#IFDEF DETAIL\n" + pruned + "\n#ELSE\n" + selected + "\n#ENDIF",
                    POSITION + " YES\n" + pruned, POSTPROCESS + " [Run]\n" + pruned,
                    selected + "\nPEX NETLIST Out.Net DSPF LAYOUTNAMES GROUND 'PRUNE'"):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src)

    def test_recovery_at_the_next_statement(self):
        for bad, site in ((POSTPROCESS, None), (POSTPROCESS + " [\n  command\n  -n 1", "["),
                          (POSTPROCESS + " [first]\n[name = value]", "["),
                          (SELECT + " Map.sel extra", "extra"), (SELECT + " Map.sel PRUNE", "PRUNE"),
                          (SELECT + " [x = y]", "["),
                          (POSITION + " YES, NO", ",")):
            for following, kind in (("Keep = COPY M1", "LayerAssignment"), ("RC { COPY M1 }", "RuleCheckBlock"),
                                    ("LAYER Keep 9", "LayerDef"), ("(1) AND 2", "BinaryOp")):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, following=kind, gap=gap):
                        src = bad + gap + following
                        token = site or ("(" if following.startswith("(") else following.split()[0])
                        self.check(src, SYNTAX, token)
                        with self.assertRaises(ParseError):
                            parse(src, strict=True)
                        tree, warnings = parse_with_diagnostics(src)
                        warning, = warnings
                        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                         ("parser.parse_error", src.rindex(token), src.rindex(token) + len(token)))
                        roots = [tree.to_dict()]
                        if os.getenv("SVRF_NATIVE_EXE"):
                            roots.append(json.loads(self.native(src, "--ast", "--spans")))
                        for root in roots:
                            error, kept = root["statements"]
                            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((kept["type"], offsets(kept)), (kind, (len(bad + gap), len(src))))
