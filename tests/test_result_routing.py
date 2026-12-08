"""Map selector, destination and format contracts, including correlated defaults."""

import json
import os
from itertools import product
from pathlib import Path
import unittest

from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import ExampleBlocks

DB = "DRC RESULTS DATABASE "
MAP = "DRC CHECK MAP "
FORMAT = "semantic.check_map.format_conflict"
DUP = "semantic.check_map.duplicate_mapping"
OPTION = "semantic.check_map.option_format"


def choice(yes, no=None, switch="Flag"):
    return "#IFDEF " + switch + "\n" + yes + ("\n#ELSE\n" + no if no else "") + "\n#ENDIF"


class ResultRouting(CrossParserChecks):
    def test_explicit_and_implicit_destinations_in_either_declaration_order(self):
        db = DB + 'Dir/MiX'
        for line, site in ((MAP + "R", "R"), (MAP + "R Dir/MiX", "Dir/MiX"), (MAP + "R OASIS", "OASIS")):
            for src in (db + "\n" + line, line + "\n" + db):
                start = src.index(line) + line.rindex(site)
                self.check_diagnostics(src, [(FORMAT, "error", start, start+len(site))])
        self.check(db + "\n" + MAP + "R dir/MiX")
        self.check(db + "\n" + MAP + "R ASCII")
        self.check(DB + "Here OASIS\n" + MAP + "A File\n" + MAP + "B OASIS File")
        for fmt in ("GDS", "GDS2", "GDSII"):
            self.check(DB + "Here " + fmt + "\n" + MAP + 'A "Here"\n' + MAP + "B GDS Here")
        self.check(MAP + "A File\n" + MAP + "B OASIS File", FORMAT, "OASIS")
        self.check(MAP + "A OASIS File\n" + MAP + "B File", FORMAT, "File")

    def test_selector_identity_is_independent_of_filename_spelling(self):
        left = MAP + 'My.2:0.0V__1.1V GDSII "Out/MiX"'
        right = MAP + "my.2:0.0v__1.1v GDS Out/MiX"
        self.check(left + "\n" + right, DUP, "my.2:0.0v__1.1v")
        self.check(left + "\n" + right.replace("Out/MiX", "Out/MIX"))
        self.check(left + "\n" + right.replace("my.2", "my.3"))
        self.check(MAP + "Name\n" + MAP + '"name"', DUP, '"name"')
        self.check(DB + "Here GDS\n" + MAP + "K\n" + MAP + "k Here", DUP, "k")
        self.check(DB + "Here GDS\n" + MAP + "K Here\n" + MAP + "k", DUP, "k")
        self.check(DB + "Here GDS\n" + MAP + "R\n" + MAP + "r Other")
        self.check('GROUP Team One Two\n' + MAP + 'TEAM Out\n' + MAP + 'team "Out"', DUP, "team")

    def test_correlated_destination_and_format_defaults(self):
        db = choice(DB + "Left OASIS", DB + "Right GDS")
        self.check(db + "\n" + choice(MAP + "A Left", MAP + "A Right"))
        self.check(db + "\n" + MAP + "A\n" + choice(MAP + "a Right", MAP + "a Left"))
        self.check(db + "\n" + MAP + "A\n" + MAP + "a Left", DUP, "a", False, "warning")
        self.check(db + "\n" + choice(MAP + "A Left", MAP + "A Right") + "\n" + MAP + "a", DUP, "a")
        self.check(db + "\n" + MAP + "A Dir/File\n" + MAP + "B GDS Dir/File",
                   FORMAT, "GDS", False, "warning")
        self.check(db + "\n" + choice(MAP + "A OASIS Sink", MAP + "A GDS Sink") + "\n" + MAP + "B Sink")
        self.check(db + "\n" + choice(MAP + "A GDS Sink", MAP + "A OASIS Sink") + "\n" + MAP + "B Sink", FORMAT, "Sink")
        self.check(choice(DB + "Here OASIS") + "\n" + MAP + "A\n" + MAP + "a Here", DUP, "a", False, "warning")
        self.check(choice(DB + "Here OASIS") + "\n" + choice(MAP + "A OASIS Sink", MAP + "A GDS Sink") + "\n" + MAP + "B Sink")
        self.check(choice(DB + "Here ASCII") + "\n" + MAP + "R", FORMAT, "R", False, "warning")
        self.check(choice(MAP + "A GDS Shared", MAP + "A OASIS Shared"))

    def test_opaque_names_and_literal_islands(self):
        self.check(DB + '"$ROOT/out" OASIS\n' + MAP + "A\n" + MAP + "B GDS", FORMAT, "GDS")
        self.check(DB + '"$ROOT/out" OASIS\n' + MAP + "A\n" + MAP + "A GDS Else")
        self.check(MAP + 'A "$ROOT/out"\n' + MAP + 'A "$ALIAS/out"')
        self.check("DMACRO unused {\n" + MAP + "A OASIS Out\n}\n" + MAP + "B GDS Out")
        self.check("#ENCRYPT\n" + MAP + "A OASIS Out\n#ENDCRYPT\n" + MAP + "B GDS Out", FORMAT, "GDS")
        self.check(DB.rstrip() + '\nINCLUDE "Settings"\n' + MAP + "A Out\n" + MAP + "B OASIS Out")

    def test_format_sensitive_map_fields(self):
        self.check(MAP + "R 65536 File", "semantic.directive.invalid_value", "65536")
        self.check(MAP + "R 1 (65535 + 1) File", "semantic.directive.invalid_value", "(65535 + 1)")
        self.check(DB + "Global OASIS\n" + MAP + "R 4294967295 File")
        self.check(choice(DB + "Global OASIS") + "\n" + MAP + "R 65536 File",
                   "semantic.directive.invalid_value", "65536", False, "warning")
        self.check(DB + "Global OASIS\n" + MAP + "R File AUTOREF", OPTION, "AUTOREF")
        self.check(choice(DB + "Global OASIS") + "\n" + MAP + "R File AUTOREF", OPTION, "AUTOREF", False, "warning")
        self.check(MAP + "R File PSEUDO SNAPREDUCE", OPTION, "PSEUDO SNAPREDUCE")
        self.check(DB + "Global OASIS\n" + MAP + "R File PSEUDO SNAPREDUCE")
        self.check(MAP + 'R ASCII "PIPE ignored"', OPTION, '"PIPE ignored"')
        for field in ('PREFIX "A"', 'APPEND B', 'PROPERTIES'):
            self.check(MAP + "R ASCII File " + field, OPTION, field)
        self.check(MAP + "R GDS File PROPERTIES AUTOREF", "semantic.check_map.properties_array", "PROPERTIES")
        self.check(MAP + 'R GDS "ASCII" PREFIX PROPERTIES')


def routing_cases():
    # Enumerate actual switch values, not symbolic regions from the validators.
    worlds = tuple(product((False, True), repeat=2))
    flags = (("", lambda a,b: True), ("#IFDEF A", lambda a,b: a), ("#IFNDEF A", lambda a,b: not a),
             ("#IFDEF B", lambda a,b: b), ("#IFNDEF B", lambda a,b: not b))
    global_cases = ((), ((0, "Left", None),), ((1, "Left", "OASIS"),),
                    ((1, "Left", "OASIS"), (2, "Right", "GDSII")))
    destinations = (None, "Left", "Right")
    fields = tuple(product(destinations, (None, "GDS2", "OASIS", "ASCII")))

    def case(globals_, maps):
        src = ""
        history = {w: [] for w in worlds}
        global_in = {}
        expected = []
        def line(guard, statement):
            nonlocal src
            if guard:
                src += flags[guard][0] + "\n"
            start = len(src)
            src += statement + "\n"
            if guard:
                src += "#ENDIF\n"
            return start
        for guard, name, fmt in globals_:
            line(guard, DB + name + (" " + fmt if fmt else ""))
            for w in worlds:
                if flags[guard][1](*w):
                    global_in[w] = (name, fmt or "ASCII")
        for guard, selector, dest, fmt in maps:
            stmt = " ".join(filter(None, (MAP.rstrip(), selector, fmt, dest)))
            start = line(guard, stmt)
            decisions = []
            for w in worlds:
                if not flags[guard][1](*w):
                    continue
                global_name, global_fmt = global_in.get(w, (None, None))
                name = dest or global_name
                mode = "GDSII" if fmt == "GDS2" else fmt or ("OASIS" if global_fmt == "OASIS" else "GDSII")
                collision = w in global_in and name == global_name and mode != global_fmt
                same_file = [(s, f) for s, d, f in history[w] if d == name]
                decisions.append((collision or any(f != mode for _, f in same_file),
                                  any(s == selector.upper() for s, _ in same_file)))
                history[w].append((selector.upper(), name, mode))
            for values, code, field in zip(zip(*decisions), (FORMAT, DUP), (fmt or dest or selector, selector)):
                if any(values):
                    pos = start + stmt.index(field, len(MAP))
                    expected.append((code, "error" if all(values) else "warning", pos, pos+len(field)))
        return src, sorted(expected)

    for g, first, second, same in product(global_cases, fields, fields, (False, True)):
        yield case(g, ((0, "RuleA", *first), (0, "rulea" if same else "RuleB", *second)))
    for g, a, b, c in product(global_cases, range(len(flags)), range(len(flags)), range(len(flags))):
        yield case(g, ((a, "RuleA", "Left", None), (b, "RuleA", "Right", "GDS2"), (c, "rulea", None, None)))


class RoutingMatrix(unittest.TestCase):
    def test_conditional_diagnostics_against_concrete_configurations(self):
        cases = list(routing_cases())
        self.assertEqual(len(cases), 1652)
        check_matrix(self, cases)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceRouting(CrossParserChecks):
    def test_conflicts_and_solutions_in_the_usage_discussion(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        page = next(r for r in dictionary_leaves(toc) if r["title"].upper() == MAP.strip())
        blocks = ExampleBlocks(all_pre=True)
        blocks.feed((root / page["href"].replace(chr(92), "/")).read_text(encoding="utf-8"))
        def lines(i):
            raw = "".join(blocks.blocks[i-1]).replace("\xa0", " ")
            return [code for row in raw.splitlines() if (code := row.partition("//")[0].strip())]
        # The first block contains two independent errors. Only the middle
        # pair in the sixth block is complete without illustrative ellipses.
        pairs = lines(1)
        self.assertEqual(len(pairs), 4)
        cases = [(pairs[:2], FORMAT, 4), (pairs[2:], FORMAT, 4), (lines(2), FORMAT, 3),
                 (lines(6)[2:4], DUP, 3)] + [(lines(i), None, 0) for i in (3, 4, 5, 7)]
        for i, (rows, code, token) in enumerate(cases):
            with self.subTest(example=i):
                src = "\n".join(rows)
                self.assertNotIn("...", src)
                self.trees(src)
                self.check(src, code, rows[-1].split()[token] if code else "")
