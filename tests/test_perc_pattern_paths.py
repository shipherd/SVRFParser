"""Global PERC pattern paths, case prerequisites and conditional coverage."""

from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "PERC PATTERN PATH"
PATH = HEAD + " MiXeD.cir"
COMPARE = "LVS COMPARE CASE"
LAYOUT = "LAYOUT CASE YES"
SOURCE = "SOURCE CASE YES"
REQUIRED = "semantic.perc.pattern_case_required"
DUPLICATE = "semantic.directive.duplicate"


def issue(src, site=PATH, code=REQUIRED, severity="error"):
    start = src.rindex(site)
    return [(code, severity, start, start + len(site))]


class PercPatternPaths(CrossParserChecks):
    def check_patterns(self, cases, *, strict=False):
        check_matrix(self, cases, strict=strict)

    def test_filename_is_literal_and_case_preserving(self):
        for name in ('"Dir A/MiXeD.cir"', "$RunSet/AbC.cir", "${RunSet}/aBc.cir", "Layout/Case-2"):
            with self.subTest(name=name):
                src = "perc pattern path\n" + name + "\n" + COMPARE + " NO"
                tree, _ = self.trees(src)
                self.check(src)
                node, _ = tree.statements
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual(node.arguments, [name.strip('"')])
                self.assertEqual(node.argument_site(0).source_text, name)

    def test_malformed_filename_does_not_supply_a_path(self):
        for bad, code, site in ((HEAD, "missing_argument", HEAD),
                                (HEAD + ' ""', "invalid_value", '""'),
                                (PATH + " Extra.cir", "argument_shape", PATH + " Extra.cir")):
            with self.subTest(bad=bad):
                for src in (f"{PATH}\n{bad}", f"{bad}\n{COMPARE} YES"):
                    self.check(src, "semantic.directive." + code, site)

    def test_load_override_is_not_a_second_global_path(self):
        load = 'PERC LOAD CheckSet XFORM ALL PATTERN "mixed.cir" SELECT Inspect'
        for src in (load, PATH, PATH + "\n" + load, load + "\n" + PATH):
            self.trees(src)
            self.check(src)
            self.check_patterns([(src, [])])

    def test_one_global_path_per_configuration(self):
        other = HEAD + " mixed.cir"
        arms = f"#IFDEF A\n{PATH}\n#ELSE\n{other}\n#ENDIF"
        cases = [(arms, [])]
        for before, after in ((PATH, PATH), (PATH, other), (arms, PATH)):
            src = before + "\n" + after
            cases.append((src, issue(src, after, DUPLICATE)))
        self.check_patterns(cases)
        src = f"#IFDEF A\n{PATH}\n#ENDIF\n{other}"
        self.check_patterns([(src, issue(src, other, DUPLICATE, "warning"))])
        self.check_patterns([(src, issue(src, other, DUPLICATE))], strict=True)

    def test_sensitive_fields_need_both_inputs(self):
        cases = []
        for mode in ("YES", "names", "TYPES", "NAMES TYPES", "TYPES VALUES", "NAMES TYPES SUBTYPES VALUES"):
            for layout, source in product((None, "YES", "NO"), repeat=2):
                rows = [PATH, COMPARE + " " + mode]
                if layout:
                    rows.insert(0, "LAYOUT CASE " + layout)
                if source:
                    rows.append("SOURCE CASE " + source)
                src = "\n".join(rows)
                cases.append((src, [] if layout == source == "YES" else issue(src)))
        for mode in ("NO", "SUBTYPES", "VALUES", "SUBTYPES VALUES", "STRICT YES"):
            cases.append((f"{COMPARE} {mode}\n{PATH}", []))
        src = f"{SOURCE}\n{COMPARE} TYPES\nLAYOUT PRESERVE CASE YES\n{PATH}"
        cases.append((src, issue(src)))
        self.check_patterns(cases)

    def test_invalid_comparison_does_not_enable_matching(self):
        for mode, code, site in (('"NAMES"', "invalid_value", '"NAMES"'),
                                 ("TYPES NAMES", "invalid_value", "NAMES"),
                                 ("YES NO", "argument_shape", "NO")):
            src = f"{PATH}\n{COMPARE} {mode}"
            self.check(src, "semantic.directive." + code, site)

    def test_comparison_and_inputs_on_shared_paths(self):
        mode = COMPARE + " NAMES"
        use = f"#IFDEF Use\n{PATH}\n#ENDIF"
        cmp = f"#IFDEF Sensitive\n{mode}\n#ENDIF"
        both = f"{LAYOUT}\n{SOURCE}"
        intersection = f"#IFDEF Sensitive\n#IFDEF Use\n{both}\n#ENDIF\n#ENDIF"
        certain = f"{use}\n#IFDEF Use\n{mode}\n#ENDIF"
        opposite = f"{PATH}\n{mode}\n#IFDEF A\n{LAYOUT}\n#ELSE\n{SOURCE}\n#ENDIF"
        self.check_patterns([
            (f"{use}\n#IFNDEF Use\n{mode}\n#ENDIF", []),
            (f"{use}\n{cmp}\n{intersection}", []),
            (f"#DEFINE Use\n#IFNDEF Use\n{mode}\n#ENDIF\n{PATH}", []),
            (certain, issue(certain)), (opposite, issue(opposite)),
        ])
        partial = [f"{use}\n{cmp}", f"{PATH}\n{mode}\n{SOURCE}\n#IFDEF A\n{LAYOUT}\n#ENDIF"]
        self.check_patterns([(src, issue(src, severity="warning")) for src in partial])
        self.check_patterns([(src, issue(src)) for src in partial], strict=True)
