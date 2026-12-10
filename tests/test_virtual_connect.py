"""Source spelling, option ownership and guarded virtual connection settings."""
from itertools import product

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks, check_matrix

VC = "semantic.virtual_connect."
HEAD = "VIRTUAL CONNECT "
USE = HEAD + "NAME Rail CELL LIST Cells"
DEPTH = HEAD + "DEPTH ALL"
LIST = "LVS CELL LIST Cells Leaf"
GUARDS = (("", {0, 1, 2, 3}), ("#IFDEF A", {1, 3}), ("#IFNDEF A", {0, 2}),
          ("#IFDEF B", {2, 3}), ("#IFNDEF B", {0, 1}))


def cases(strict):
    for g, d, l, reverse in product(GUARDS, GUARDS, GUARDS, (False, True)):
        def wrap(guard, row):
            return (guard[0] + "\n" + row + "\n#ENDIF\n") if guard[0] else row + "\n"
        donors = wrap(d, DEPTH) + wrap(l, LIST)
        use = wrap(g, USE)
        text = donors + use if reverse else use + donors
        start = text.index(USE)
        want = []
        for provider, code, needle in ((d, "depth", "CELL LIST Cells"), (l, "cell_list", "Cells")):
            if g[1] - provider[1]:
                position = text.index(needle, start)
                severity = "error" if strict or g[1].isdisjoint(provider[1]) else "warning"
                want.append((VC + code, severity, position, position + len(needle)))
        yield text, sorted(want)


class VirtualConnect(CrossParserChecks):
    def test_names_versus_options(self):
        names = ['MiXeD?', '0V:Rail.2', '?', 'CELL:X', 'OPEN?', '$Bus', '${Supply}', '"OPEN"', '"Two Names"']
        src = HEAD + "NAME " + " ".join(names) + '\r\nCELL "Core*" MiXeD\r\nCELL\r\nLIST\r\nGroupId OPEN\r\n'
        src += 'LVS CELL LIST LAYOUT SOURCE GroupId "Core*" MiXeD\r\n' + DEPTH
        tree, _ = self.trees(src)
        self.check(src)
        row, decl, _ = tree.statements
        at = len(HEAD + "NAME ")
        for f, raw in zip(row.arguments[:len(names)], names, strict=True):
            self.assertIsInstance(f, ast.StringLiteral if raw.startswith('"') else ast.TraceName)
            self.assertEqual((f.value if raw.startswith('"') else f.name, f.source_text),
                             (raw.strip('"'), raw))
            self.assertEqual((f.start_offset, f.end_offset), (at, at + len(raw)))
            at += len(raw) + 1
        cell, group, opened = row.arguments[len(names):]
        self.assertEqual((cell.kind, [f.source_text for f in cell.arguments]), ("CELL", ['"Core*"', "MiXeD"]))
        self.assertEqual((group.kind, group.source_text, group.arguments[0].name),
                         ("CELL LIST", "CELL\r\nLIST\r\nGroupId", "GroupId"))
        self.assertEqual((opened.kind, opened.arguments), ("OPEN", []))
        self.assertEqual([f.source_text for f in decl.arguments], ["LAYOUT", "SOURCE", "GroupId", '"Core*"', "MiXeD"])

    def test_box_names_and_following_statements(self):
        s = HEAD + 'BOX NAME OPEN CELL PORTS ONLY Net:2\nCELL = COPY 1\nPORTS { COPY CELL }\n'
        s += HEAD + 'NAME A LAYER Wire 2\n' + HEAD + 'NAME B\nCOPY Wire\n' + HEAD + 'NAME C\nPORTS\nONLY'
        tree, _ = self.trees(s)
        self.check(s)
        box, assignment, rule, first, layer, second, copy, third = tree.statements
        self.assertEqual([n.name for n in box.arguments], ["OPEN", "CELL", "PORTS", "ONLY", "Net:2"])
        self.assertEqual((assignment.name, rule.name, layer.name), ("CELL", "PORTS", "WIRE"))
        self.assertEqual([n.arguments[0].name for n in (first, second, third)], ["A", "B", "C"])
        self.assertEqual(third.arguments[1].source_text, "PORTS\nONLY")
        self.assertEqual(copy.op, "COPY")

    def test_invalid_selectors(self):
        for tail, code, site in [
            ("NAME", "missing_net", HEAD + "NAME"), ("BOX NAME", "missing_net", HEAD + "BOX NAME"),
            ('NAME ""', "empty_name", '""'), ("NAME n CELL", "missing_selector", "CELL"),
            ("NAME n CELL LIST", "missing_selector", "CELL LIST"), ("NAME n PORTS", "ports_only", "PORTS"),
            ("NAME n OPEN PORTS ONLY", "ports_only", "PORTS ONLY"), ("NAME n CELL a PORTS ONLY", "ports_only", "PORTS ONLY"),
            ("NAME n CELL LIST C PORTS ONLY", "ports_only", "PORTS ONLY"), ("NAME n PORTS ONLY OPEN", "ports_only", "PORTS ONLY"),
            ("NAME n PORTS ONLY other", "ports_only", "PORTS ONLY"), ("NAME n OPEN other", "extra_name", "other"),
            ("NAME n OPEN OPEN", "duplicate_option", "OPEN"), ("NAME n CELL Part*", "cell_wildcard", "Part*"),
        ]:
            with self.subTest(tail=tail):
                self.check(DEPTH + "\n" + HEAD + tail, VC + code, site)
        self.check("LVS CELL LIST LAYOUT G", VC + "list_fields", "LVS CELL LIST LAYOUT G")
        self.check("LVS CELL LIST G C*", VC + "cell_wildcard", "C*")
        self.check("LVS CELL LIST SOURCE LAYOUT G C", VC + "list_side", "LAYOUT")

    def test_report_modes_and_positive_counts(self):
        for switch in ("YES", "NO", "yes\nunsatisfied"):
            with self.subTest(switch=switch):
                s = HEAD + "REPORT " + switch
                tree, _ = self.trees(s)
                self.check(s)
                self.assertEqual([f.kind for f in tree.statements[0].arguments], switch.upper().split())
        for field, site in [("", HEAD + "REPORT"), ("MAYBE", "MAYBE"), ('"YES"', '"YES"'),
                            ("NO UNSATISFIED", "UNSATISFIED"), ("YES UNSATISFIED EXTRA", "EXTRA")]:
            self.check((HEAD + "REPORT " + field).rstrip(), VC + "report", site)
        maximum = HEAD + "REPORT MAXIMUM "
        for value in ("ALL", "1", "(1 + 3)", "Limit"):
            self.check("VARIABLE Limit 7\n" + maximum + value)
        for val in ("0", "-1", "1.5", "(2 - 3)"):
            self.check(maximum + val, "semantic.directive.invalid_value", val)
        self.check(maximum + "1\n" + maximum + "ALL")

    def test_configuration_dependencies(self):
        self.check(USE + "\n" + DEPTH + "\n" + LIST)
        self.check('LAYOUT CELL LIST Cells Foo\n' + DEPTH + "\n" + USE, VC + "cell_list", "Cells")
        self.check(HEAD + "DEPTH PRIMARY\n" + HEAD + "NAME n CELL Foo", VC + "depth", "CELL Foo")
        self.check(DEPTH + "\n" + HEAD + "DEPTH PRIMARY", VC + "duplicate", HEAD + "DEPTH PRIMARY")
        self.check("#IFDEF A\n" + DEPTH + "\n#ELSE\n" + DEPTH + "\n#ENDIF\n" + HEAD + "NAME n CELL C")
        self.check("DMACRO One {\n" + DEPTH + "\n}\n" + HEAD + "NAME n CELL C", VC + "depth", "CELL C")
        box = HEAD + "BOX COLON "
        self.check(box + "YES\n" + box + "NO", VC + "duplicate", box + "NO")
        self.check("#IFDEF A\n" + box + "YES\n#ELSE\n" + box + "NO\n#ENDIF")
        self.check(HEAD + "NAME first\n" + HEAD + "NAME second\n" + HEAD + "BOX NAME third\n" + HEAD + "BOX NAME fourth")

    def test_string_variable_sites_and_shadowing(self):
        for family in ("NAME", "BOX NAME"):
            use = HEAD + family + " Unbound Rail"
            self.check(use)
            self.check('VARIABLE Rail "Bus with spaces"\n' + use)
            self.check("VARIABLE Rail ENVIRONMENT\n" + use)
            self.check("VARIABLE Rail 3\n" + use, VC + "net_variable", "Rail")
            self.check('VARIABLE Rail ""\n' + use, VC + "net_variable", "Rail")
            self.check('VARIABLE Rail "a" "b"\n' + use, VC + "net_variable", "Rail")
            self.check("VARIABLE N 3\nVARIABLE Rail N\n" + use, VC + "net_variable", "Rail")
            self.check("VARIABLE Rail 3\n" + use.replace(" Rail", ' "Rail"'))
            self.check("VARIABLE Rail 3\nDMACRO Wrap Rail {\n" + use + "\n}")
            self.check(use + "\nVARIABLE Rail 3")
            both = '#IFDEF P\nVARIABLE Rail 1\n#ELSE\nVARIABLE Rail "Net"\n#ENDIF\n' + use
            self.check(both, VC + "net_variable", "Rail", strict=False, severity="warning")
            self.check(both, VC + "net_variable", "Rail")
        self.check("VARIABLE Leaf 3\n" + DEPTH + "\n" + HEAD + "NAME Rail CELL Leaf")

    def test_non_ascii_list_names_are_not_ascii_aliases(self):
        list_name = '"Stra\u00dfe"'
        use = HEAD + "NAME rail CELL LIST " + list_name
        self.check(DEPTH + "\nLVS CELL LIST " + list_name + " One\n" + use)
        self.check(DEPTH + "\nLVS CELL LIST STRASSE One\n" + use, VC + "cell_list", list_name)

    def test_guard_matrix(self):
        for strict in (False, True):
            check_matrix(self, list(cases(strict)), strict=strict)

    def test_rule_body_uses_the_same_field_parser(self):
        for inner in (HEAD + 'NAME n:2 OPEN PORTS ONLY', HEAD + 'BOX NAME "OPEN" Net?',
                      HEAD + "REPORT YES UNSATISFIED", HEAD + "REPORT MAXIMUM 4", LIST):
            src = "R {\n" + inner + "\nCOPY 1\n}"
            top, _ = self.trees(inner)
            nested, _ = self.trees(src)
            self.assertTrue(top.statements[0].structurally_equal(nested.statements[0].body[0]))
            if "PORTS ONLY" in inner:
                self.check(src, VC + "ports_only", "PORTS ONLY")
            else:
                self.check(src)
        self.check("R {\n" + LIST + "\nCOPY 1\n}\n" + DEPTH + "\n" + USE, VC + "cell_list", "Cells")

    def test_duplicate_cell_membership(self):
        for strict in (False, True):
            cases = []
            for (left, a), (right, b) in product(GUARDS, repeat=2):
                def row(guard, name):
                    text = "LVS CELL LIST " + name + ' "Core"\n'
                    return guard + "\n" + text + "#ENDIF\n" if guard else text
                src = row(left, "One") + row(right, "Two")
                at = src.rindex('"Core"')
                severity = "error" if strict or b <= a else "warning"
                want = [(VC + "duplicate_cell", severity, at, at + 6)] if a & b else []
                cases.append((src, want))
            check_matrix(self, cases, strict=strict)
        self.check('LVS CELL LIST A Core Core\nLVS CELL LIST B "C*"\nLVS CELL LIST C "*e"')
