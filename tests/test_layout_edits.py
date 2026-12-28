"""Typed layout input edits, declaration constraints and recovery."""
import json
import os
from itertools import product

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks, check_matrix


class LayoutEdits(CrossParserChecks):
    prefix = "semantic.layout_edit."

    def test_commands_keep_order_flags_case_and_escaped_delimiters(self):
        commands = [r'"/^Aa$/B/2em"', r'"|c/d||gi"', r'"_\\(_<_g"', r'"/(.)/new-1/M-"',
                    r'"/(.)/\\1/gbm"', '"\u00a7a\u00a7b\u00a7M\u03bb"']
        text = "LAYOUT RENAME TEXT\n"+"\n".join(commands)+"\nRULES DATABASE"
        tree, _ = self.trees(text)
        args = tree.statements[0].arguments
        self.assertEqual([(e.delimiter, e.search, e.replacement, e.flags) for e in args[:-2]],
                         [("/", "^Aa$", "B", "2em"), ("|", "c/d", "", "gi"), ("_", r"\(", "<", "g"),
                          ("/", "(.)", "new-1", "M-"), ("/", "(.)", r"\1", "gbm"), ("\u00a7", "a", "b", "M\u03bb")])
        self.assertEqual([e.source_text for e in args[:-2]], commands)
        self.assertEqual([a.kind for a in args[-2:]], ["RULES", "DATABASE"])
        self.check(text)

    def test_option_order_empty_replacement_and_case_insensitive_list(self):
        prefix = 'LAYER M1 1\nLAYER M2 2\nLAYER Pair M1 M2\nLAYOUT CELL LIST Chip "Cell*"\n'
        for expr in ('"/label//" BY LAYER Pair CELL LIST CHIP RULES', 'CELL LIST chip BY LAYER Pair TO M1',
                     'BY LAYER 1 TO 1048575 CELL LIST "CHIP" DATABASE RULES', '_abc_xyz_g'):
            with self.subTest(expr=expr):
                src = prefix+"LAYOUT RENAME TEXT "+expr+"\nOut = COPY M1"
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[-1].name, "OUT")
                self.check(src)
        self.check(prefix+'LAYOUT IGNORE TEXT CELL LIST chip DATABASE BY LAYER Pair')
        self.check(prefix+'LAYOUT IGNORE LAYER INVERSE "fill*" M1 M2')

    def test_names_and_optional_file_stop_at_the_next_statement(self):
        for gap in (" ", "\n"):
            src = "LAYOUT RENAME CELL OldName NewName"+gap+"LAYOUT PRIMARY NewName"
            tree, _ = self.trees(src)
            first, second = tree.statements
            self.assertEqual([a.value for a in first.arguments], ["OldName", "NewName"])
            self.assertEqual(second.keywords, ["LAYOUT", "PRIMARY"])
            self.check(src)
        src = 'LAYOUT RENAME CELL "old cell" Mixed-Name inputs/MiX.oas'
        tree, _ = self.trees(src)
        self.assertEqual([a.value for a in tree.statements[0].arguments], ["old cell", "Mixed-Name", "inputs/MiX.oas"])
        self.check(src)

    def test_substitution_flags(self):
        for flags in ("0", "00", "g2", "1g", "gg", "bee", "mi", "M", "M ", "MaMb", "z"):
            with self.subTest(flags=flags):
                site = '"/old/new/'+flags+'"'
                self.check("LAYOUT RENAME TEXT "+site, self.prefix+"flags", site)
        for flags in ("", "01", "gie", "2bmM#", "M!", "9"*120):
            self.check('LAYOUT RENAME TEXT "/old/new/'+flags+'"')

    def test_diagnostics_point_to_the_offending_field(self):
        for src, code, site in (
            ('LAYOUT RENAME TEXT "/a/b/" RULES DATABASE RULES', "repeated", "RULES"),
            ('LAYOUT IGNORE TEXT CELL LIST Absent', "unknown_cell_list", "Absent"),
            ('LAYOUT IGNORE TEXT CELL LIST "12"', "list_name", '"12"'),
            ("LAYOUT RENAME TEXT BY LAYER 17 TO 1048576", "layer_number", "1048576"),
            ("LAYOUT RENAME TEXT BY LAYER 1.5 TO 2", "layer_number", "1.5"),
            ("LAYOUT RENAME TEXT BY LAYER 2 TO Unknown", "unknown_layer", "Unknown"),
            ("LAYER SetA 1 2\nLAYER AliasA SetA\nLAYOUT RENAME TEXT BY LAYER SetA TO AliasA", "destination_set", "AliasA"),
            ("LAYER A 1\nB = COPY A\nLAYOUT RENAME TEXT BY LAYER B TO A", "original_layer", "B"),
            ("LAYOUT IGNORE LAYER 8", "layer_name", "8"),
            ('LAYOUT IGNORE LAYER "a*"\nLAYOUT IGNORE LAYER INVERSE "b*"', "inverse", "INVERSE"),
            ("LAYOUT RENAME CELL A B\nLAYOUT RENAME CELL A C", "duplicate_cell", "A"),
            ('LAYOUT RENAME CELL A ""', "empty", '""'),
            ('LAYOUT PRIMARY "*"\nLAYOUT RENAME ALL YES', "wildcard", '"*"'),
            ("LAYOUT PRIMARY OldName\nLAYOUT RENAME CELL OldName NewName", "primary", "OldName"),
        ):
            with self.subTest(src=src):
                pos = src.index(site) if code == "primary" else src.rindex(site)
                self.check_diagnostics(src, [(self.prefix+code, "error", pos, pos+len(site))])

    def test_missing_fields_do_not_consume_assignments(self):
        for tail in ("RENAME TEXT", "RENAME TEXT BY LAYER M", "RENAME TEXT BY M TO 4", "RENAME TEXT TO 2",
                     'RENAME TEXT "/a/b"', 'RENAME TEXT "//b/"', 'RENAME TEXT "/a/b/', 'RENAME TEXT "/a/b/" CELL LIST',
                     'RENAME TEXT "/a/b/"\nCELL LIST C\nBY LAYER 1 TO', "IGNORE TEXT", "IGNORE TEXT CELL L",
                     "IGNORE TEXT BY LAYER 3", "IGNORE LAYER", "IGNORE LAYER INVERSE", "IGNORE LAYER Metal*",
                     "RENAME CELL", "RENAME CELL A", "RENAME CELL A B C D"):
            with self.subTest(tail=tail):
                src = "LAYOUT "+tail+"\nKeep = COPY Src"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree = parse(src)
                fault, keep = tree.statements
                self.assertIsInstance(fault, ast.ErrorNode)
                self.assertEqual(keep.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_aliases_to_sets_depend_on_the_destination_branch(self):
        use = "LAYOUT RENAME TEXT BY LAYER 1 TO Target"
        defs = "LAYER Pair 1 2\n#ifdef X\nLAYER Target Pair\n#else\nLAYER Target 3\n#endif\n"
        self.check(defs+use, self.prefix+"destination_set", "Target", strict=False, severity="warning")
        self.check(defs+"#ifdef X\n"+use+"\n#endif", self.prefix+"destination_set", "Target", strict=False)
        self.check(defs+"#ifndef X\n"+use+"\n#endif")
        chain = "".join(f"LAYER Alias{i} Alias{i+1}\n" for i in range(1100))
        self.check(chain+"LAYER Alias1100 3 4\nLAYER Target Alias0\n"+use, self.prefix+"destination_set", "Target")

    def test_conditional_settings(self):
        pairs = [
            ('LAYOUT IGNORE LAYER "a*"', 'LAYOUT IGNORE LAYER INVERSE "b*"', "inverse", "INVERSE"),
            ("LAYOUT RENAME CELL Old New", "LAYOUT RENAME CELL Old Other", "duplicate_cell", "Old"),
            ("LAYOUT RENAME ALL YES", 'LAYOUT PRIMARY "Top*"', "wildcard", '"Top*"'),
            ("LAYOUT RENAME CELL Old New", "LAYOUT PRIMARY Old", "primary", "Old"),
        ]
        def guard(line, state):
            if state is None:
                return line+"\n"
            return ("#ifdef" if state else "#ifndef")+" A\n"+line+"\n#endif\n"
        for strict in (True, False):
            cases = []
            for (first, second, code, site), left, right in product(pairs, (None, True, False), (None, True, False)):
                src = guard(first, left)+guard(second, right)
                offset = src.rindex(site)
                active = [value for value in (True, False) if right is None or right == value]
                hits = [value for value in active if left is None or left == value]
                severity = "error" if strict or hits == active else "warning"
                cases.append((src, [(self.prefix+code, severity, offset, offset+len(site))] if hits else []))
            check_matrix(self, cases, strict=strict)
