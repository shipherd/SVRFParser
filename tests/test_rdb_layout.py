"""File-level DFM RDB contracts, including mutually exclusive writers."""

from itertools import product

from tests.parser_checks import CrossParserChecks, check_matrix


LAYERS = "LAYER Alpha 1\nLAYER Beta 2\n"


def write(rule, tail, fmt="GDS", dest='"Db"'):
    return f"{rule} {{ DFM RDB {fmt} {dest} {tail} }}\n"


def expected(source, code, field, severity="error"):
    offset = source.rindex(field)
    return source, [("semantic.rdb.layout_" + code, severity, offset, offset + len(field))]


class LayoutRdbTests(CrossParserChecks):
    def test_shared_options(self):
        cases = []
        for fmt in ("GDS", "OASIS"):
            for key, first, second in (
                ("hierarchy", "USER", "TOP"), ("hierarchy", "", "PSEUDO"),
                ("maximum", "MAXIMUM 5", "MAXIMUM ALL"), ("maximum", "", "MAXIMUM 3"),
                ("prefix", 'PREFIX "P"', 'PREFIX "p"'), ("append", "", "APPEND tail"),
                ("autoref", "AUTOREF", "AUTOREF Other"), ("metacell", "", "METACELL cellX"),
            ):
                left = write("First", "Alpha 1 " + first, fmt)
                right = write("Second", "Beta 2 " + second, fmt)
                cases.append(expected(LAYERS + left + right, key, second))
                cases.append(expected(LAYERS + right + left, key, first or '"Db"'))
                cases.append((LAYERS + left + right.replace('"Db"', '"db"'), []))
            for first, second in (
                ("", "AUTOREF x"), ("AUTOREF", "AUTOREF A"), ("MAXIMUM ALL", ""),
                ("MAXIMUM 3", "MAXIMUM 3.0"), ("PREFIX p FILLONLY", "PREFIX p"),
                ("KEEPEMPTY NOEMPTYDB", "PROPERTIES"), ("METACELL X", "METACELL Y"),
            ):
                cases.append((LAYERS + write("First", "Alpha 1 " + first, fmt)
                              + write("Second", "Beta 2 " + second, fmt), []))
        check_matrix(self, cases)

    def test_metacell_layer_and_map_identity(self):
        cases = []
        for fmt in ("GDS", "OASIS"):
            before = LAYERS + write("First", "Alpha METACELL X", fmt)
            for row, suffix, issue in (
                ("Alpha 1", "Y", "subcell"), ('"Alpha" 0 0', "X", "mapping"),
                ("Alpha 0 1", "X", None), ("Alpha 3", "X", None), ("Beta", "Y", None),
            ):
                source = before + write("Second", row + " METACELL " + suffix, fmt)
                cases.append(expected(source, issue, row) if issue else (source, []))
            same = LAYERS + write("First", "Alpha 1 Alpha 1 0 METACELL X", fmt)
            cases.append(expected(same, "mapping", "Alpha 1 0"))
        check_matrix(self, cases)

    def test_configuration_coverage(self):
        a = write("First", "Alpha 2 METACELL X")
        b = write("Second", "Beta 3")
        before = LAYERS + "#IFDEF FLAG\n" + a
        maybe = before + "#ENDIF\n" + b
        self.check(maybe, "semantic.rdb.layout_metacell", '"Db"', strict=False, severity="warning")
        self.check(maybe, "semantic.rdb.layout_metacell", '"Db"')
        self.check(before + "#ELSE\n" + b + "#ENDIF\n")
        self.check(before + "#ENDIF\n#IFNDEF FLAG\n" + b + "#ENDIF\n")
        self.check(before + "#ENDIF\n#IFDEF FLAG\n" + b + "#ENDIF\n",
                   "semantic.rdb.layout_metacell", '"Db"', strict=False)
        self.check(before + "#ELSE\n" + write("Third", "Beta 1 METACELL Y") + "#ENDIF\n" + b,
                   "semantic.rdb.layout_metacell", '"Db"', strict=False)

    def test_guarded_headers_and_rows(self):
        first = LAYERS + """First {
#IFDEF FLAG
DFM RDB GDS "Db"
#ELSE
DFM RDB OASIS "Else"
#ENDIF
#IFDEF FLAG
Alpha 1
#ELSE
Beta 2
#ENDIF
METACELL X
}
"""
        self.trees(first)
        self.check(first + write("Second", "Beta 3 METACELL Y"))
        source = first + write("Second", "Alpha 3 METACELL Y")
        self.check(source, "semantic.rdb.layout_subcell", "Alpha 3", strict=False, severity="warning")
        self.check(first + "#IFDEF FLAG\n" + write("Second", "Alpha 3 METACELL Y") + "#ENDIF\n",
                   "semantic.rdb.layout_subcell", "Alpha 3", strict=False)

    def test_layer_declaration_and_mapping_reuse_the_same_guard(self):
        src = ("#IFDEF Flag\nLAYER Alpha 1\nDFM DEFAULTS RDB GDS FILE FirstDb\n"
               "#ELSE\nLAYER Beta 2\nDFM DEFAULTS RDB OASIS FILE SecondDb\n#ENDIF\n"
               "Export {\n#IFDEF Flag\nDFM RDB GDS DEFAULT\n#ELSE\nDFM RDB OASIS DEFAULT\n#ENDIF\n"
               "#IFDEF Flag\nAlpha 1\n#ELSE\nBeta 2\n#ENDIF\n}\n")
        self.check(src)
        wrong = src.replace("Beta 2\n#ENDIF", "Alpha 2\n#ENDIF")
        self.check(wrong, "semantic.reference.unavailable_branch", "Alpha", strict=False, severity="warning")

    def test_defaults_are_ordered_and_format_specific(self):
        base = (LAYERS + "DFM DEFAULTS RDB GDS FILE Mixed.db PREFIX MyPrefix FILLONLY\n"
                + "DFM DEFAULTS RDB GDS APPEND End TOP\n"
                + write("First", "Alpha 1", dest="DEFAULT"))
        src = base + write("Second", "Beta 2 TOP PREFIX MyPrefix APPEND End", dest='"Mixed.db"')
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[2].arguments[3:6], ["Mixed.db", "PREFIX", "MyPrefix"])
        self.check(src)
        self.check(base + write("Second", "Beta 2 PREFIX Other", dest='"Mixed.db"'),
                   "semantic.rdb.layout_prefix", "PREFIX Other")
        self.check(base + "DFM DEFAULTS RDB GDS FILE New.db\n" + write("Second", "Beta 2 USER", dest="DEFAULT"))
        self.check(base + write("Second", "Beta 2 USER", "OASIS"))
        branch = "#IFDEF FLAG\nDFM DEFAULTS RDB GDS FILE New.db\n#ENDIF\n"
        self.check(base + branch + write("Second", "Beta 2 USER", dest="DEFAULT"),
                   "semantic.rdb.layout_hierarchy", "USER", strict=False, severity="warning")

    def test_defaults_reuse_guard_identity(self):
        for fmt in ("GDS", "OASIS", "RDB"):
            cmd = "DFM DEFAULTS RDB" + (" " + fmt if fmt != "RDB" else "")
            use = (write("Second", "Beta 2", fmt, "DEFAULT") if fmt != "RDB"
                   else "Second { DFM RDB Beta }\n")
            site = "DEFAULT" if fmt != "RDB" else "DFM RDB Beta"
            prefix = LAYERS + "#IFDEF Flag\n" + cmd + " FILE Db\n#ENDIF\n"
            self.check(prefix + "#IFDEF Flag\n" + use + "#ENDIF\n")
            self.check(prefix + "#IFNDEF Flag\n" + use + "#ENDIF\n",
                       "semantic.rdb.missing_destination", site)
            self.check(prefix + "#UNDEFINE Flag\n#IFDEF Flag\n" + use + "#ENDIF\n")
            self.check(prefix + "#UNDEFINE Flag\n#IFNDEF Flag\n" + use + "#ENDIF\n",
                       "semantic.rdb.conditional_destination", site, strict=False, severity="warning")
            self.check(LAYERS + "First { " + cmd + " FILE Db\n COPY Alpha }\n" + use,
                       "semantic.rdb.missing_destination", site)

    def test_cancellation_replaces_only_the_active_arm(self):
        before = LAYERS + "DFM DEFAULTS RDB FILE Db\n#IFDEF Flag\n"
        use = "Second { DFM RDB Beta NOEMPTY }\n#ENDIF\n"
        for action, code, site in (("NOFILE", "missing_destination", "DFM RDB Beta NOEMPTY"),
                                   ("FILE NULL", "default_option", "NOEMPTY")):
            prefix = before + "DFM DEFAULTS RDB " + action + "\n#ENDIF\n"
            self.check(prefix + "#IFNDEF Flag\n" + use)
            self.check(prefix + "#IFDEF Flag\n" + use, "semantic.rdb." + code, site)

    def test_default_overrides_by_truth_table(self):
        # Each setting or use can require, reject, or ignore either flag.
        def guarded(arms, body):
            for side, flag in zip(arms, ("A", "B")):
                if side:
                    head = "#IFDEF" if side > 0 else "#IFNDEF"
                    body = f"{head} {flag}\n{body}#ENDIF\n"
            return body

        def active(arms, bits):
            return all(not side or side == bit for side, bit in zip(arms, bits))

        cases = []
        arms = list(product((-1, 0, 1), repeat=2))
        default = "DFM DEFAULTS RDB GDS FILE "
        for select, reset, use in product(arms, repeat=3):
            source = (LAYERS + default + "Other\n" + write("First", "Alpha 1 TOP")
                      + guarded(select, default + "Db\n") + guarded(reset, default + "Other\n")
                      + guarded(use, write("Second", "Beta 2 USER", dest="DEFAULT")))
            conflicts = [active(select, bits) and not active(reset, bits)
                         for bits in product((-1, 1), repeat=2) if active(use, bits)]
            if any(conflicts):
                cases.append(expected(source, "hierarchy", "USER", "error" if all(conflicts) else "warning"))
            else:
                cases.append((source, []))
        check_matrix(self, cases)

    def test_dynamic_and_indirect_writes(self):
        for dest in ('"PIPE sink"', '"${OUT}/x"', "OutputVar"):
            src = LAYERS + 'VARIABLE OutputVar "Result"\n'
            self.check(src + write("First", "Alpha 1 TOP", dest=dest) + write("Second", "Beta 2 USER", dest=dest))
        self.check(LAYERS + "DMACRO Writer Arg { DFM RDB GDS Db Arg TOP }\n" + write("Second", "Beta USER"))
        self.check(LAYERS + 'VARIABLE Pref "MyPrefix"\n' + write("First", "Alpha PREFIX Pref")
                   + write("Second", "Beta PREFIX MyPrefix"))
