"""Per-selector limits and per-destination labels, checked against concrete settings."""

from itertools import product
import json
import os
from pathlib import Path
import unittest

from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import ExampleBlocks
from tests.test_result_routing import DB, MAP, choice

RESULTS = "semantic.check_map.maximum_results"
VERTICES = "semantic.check_map.maximum_vertices"
LIMIT = "DRC MAXIMUM RESULTS "
VERTEX = "DRC MAXIMUM VERTEX "


class ResultPolicies(CrossParserChecks):
    def test_located_global_limits_keep_the_next_statement(self):
        src = LIMIT + "ESTIMATE\n(2 + 3)\n" + VERTEX + "ALL\nLAYER Track 1\nNext = COPY Track"
        tree, _ = self.trees(src)
        results, vertex = tree.statements[:2]
        self.assertEqual(len(tree.statements), 4)
        self.assertEqual(tuple(results.keywords), tuple(LIMIT.split()))
        self.assertEqual(tuple(vertex.keywords), tuple(VERTEX.split()))
        self.assertEqual([src[f.start_offset:f.end_offset] for f in results.arguments], ["ESTIMATE", "(2 + 3)"])
        self.assertEqual(vertex.arguments[0].kind, "ALL")
        self.check(src)
        for head, field in ((LIMIT, "-1"), (LIMIT, "3.5"), (VERTEX, "3"), (VERTEX, "4.5")):
            self.check(head + field, "semantic.directive.invalid_value", field)
        for head, field in ((LIMIT, "ESTIMATE"), (LIMIT, "ALL 9"), (VERTEX, "ESTIMATE 8")):
            self.check(head + field, "semantic.directive.argument_shape", head + field)
        self.check(VERTEX.strip() + "\nLAYER Next 2", "semantic.directive.missing_argument", VERTEX.strip())
        self.check(LIMIT + "Missing", "semantic.reference.scalar_undefined", "Missing")
        self.check(choice(LIMIT + "7", LIMIT + "5") + "\n" + VERTEX + "4")
        self.check(VERTEX + "8\n" + VERTEX + "9", "semantic.results.duplicate", VERTEX + "9")

    def test_counts_are_per_selector_not_per_destination(self):
        for field, code, default in (("MAXIMUM RESULTS", RESULTS, 1000), ("MAXIMUM VERTICES", VERTICES, 4096)):
            a = MAP + "Volt.2:0.0V__1.1V GDS One "
            b = MAP + 'volt.2:0.0v__1.1v OASIS "Two"'
            self.check(a + field + " 8\n" + b + " " + field + " 9", code, field + " 9")
            self.check(a + field + " 8\n" + b, code, "volt.2:0.0v__1.1v")
            self.check(a + field + f" {default}\n" + b)
            self.check("VARIABLE Count 7\n" + a + field + " (Count + 1)\n" + b + " " + field + " 8")
            self.check(a + field + " ALL\n" + b + " " + field + " ALL")
            self.check(a + field + " 8\n" + b.replace("volt.2", "volt.3") + " " + field + " 9")
            self.check(choice(a + field + " 8", b + " " + field + " 9"))
        a = MAP + "Sig One MAXIMUM RESULTS 0\n" + MAP + "sig Two"
        self.check(a + "\n" + LIMIT + "0")
        self.check(LIMIT + "ESTIMATE 0\n" + a)
        self.check(choice(LIMIT + "0") + "\n" + a, RESULTS, "sig", False, "warning")
        self.check(choice(LIMIT + "0") + "\n" + a, RESULTS, "sig")
        self.check('VARIABLE Limit ENVIRONMENT\n' + a.replace("RESULTS 0", "RESULTS Limit"))
        self.check(MAP + 'Sig "$ROOT/f" MAXIMUM RESULTS 1\n' + MAP + 'sig "$ALIAS/g" MAXIMUM RESULTS 2',
                   RESULTS, "MAXIMUM RESULTS 2")
        rule = "Pulse.6:0.0V__1.2V"
        for marker in ("#ENCRYPT", "#DECRYPT"):
            src = (f"LAYER Wire 1\n{marker}\n{rule} {{ COPY Wire }}\n" + LIMIT + "4\n#ENDCRYPT\n" +
                   MAP + rule.lower() + " Left\n" + MAP + rule + " Right MAXIMUM RESULTS 5")
            tree, _ = self.trees(src)
            block = tree.statements[1]
            self.assertEqual(block.parse_status, "plaintext")
            self.assertEqual(block.body[0].name, rule.upper())
            for statement, spelling in zip(tree.statements[2:], (rule.lower(), rule), strict=True):
                selector = statement.arguments[0]
                self.assertEqual((selector.value, src[selector.start_offset:selector.end_offset]), (spelling, spelling))
            self.check(src, RESULTS, "MAXIMUM RESULTS 5")

    def test_all_and_unrounded_integer_boundaries(self):
        def limits(fmt, field, a, b):
            return MAP + f"Q {fmt} Left {field} {a}\n" + MAP + f"q GDS Right {field} {b}"
        self.check(limits("GDS", "MAXIMUM VERTICES", "ALL", 8190))
        self.check(limits("OASIS", "MAXIMUM VERTICES", "ALL", 8190), VERTICES, "MAXIMUM VERTICES 8190")
        self.check(limits("OASIS", "MAXIMUM VERTICES", "ALL", 2**32))
        self.check(limits("ASCII", "MAXIMUM VERTICES", "ALL", 4096))
        self.check(limits("GDS", "MAXIMUM RESULTS", "ALL", 2**64))
        self.check(limits("GDS", "MAXIMUM RESULTS", "ALL", 2**64-1), RESULTS, f"MAXIMUM RESULTS {2**64-1}")
        self.check(limits("GDS", "MAXIMUM RESULTS", 2**53, 2**53+1), RESULTS, f"MAXIMUM RESULTS {2**53+1}")

    def test_labels_compare_the_values_for_each_destination(self):
        for field in ("PREFIX", "APPEND"):
            code = "semantic.check_map." + field.lower() + "_conflict"
            db, a, b = DB + "Main GDS", MAP + "First GDS Main", MAP + "Second GDS"
            self.check(db + f' {field} "Tag"\n' + a + "\n" + b)
            self.check(db + "\n" + a + f' {field} "Tag"', code, field + ' "Tag"')
            self.check(a + f' {field} "Tag"\n' + b + " Main", code, "Second")
            self.check(a + f' {field} "Tag"\n' + b + f' Main {field} "tag"', code, field + ' "tag"')
            self.check(a + f' {field} "Tag"\n' + b + " main")
            self.check(choice(db + ' ' + field + ' "Same"', DB + "Other GDS") + "\n" + a + ' ' + field + ' "Same"')
            self.check(choice(db, DB + "Other GDS") + "\n" + a + ' ' + field + ' "Tag"', code, field + ' "Tag"', False, "warning")
            other = MAP + "First GDS Extra"
            last = MAP + "Second GDS Extra"
            inherited = db + f' {field} "Tag"'
            self.check(inherited + "\n" + other + f' {field} "Tag"\n' + last)
            self.check(inherited + "\n" + other + "\n" + last + f' {field} "Own"', code, field + ' "Own"')
            self.check(inherited + "\n" + other + f' {field} "Own"\n' + last + f' {field} "Own"')

    def test_string_bindings_are_case_sensitive_and_source_ordered(self):
        a = MAP + 'A Out APPEND Label'
        b = MAP + 'B Out APPEND "Tail"'
        self.check('VARIABLE label "Tail"\n' + a + "\n" + b)
        self.check('VARIABLE label ENVIRONMENT\n' + a + "\n" + b)
        self.check(a + '\nVARIABLE label "Tail"\n' + b, "semantic.check_map.append_conflict", 'APPEND "Tail"')
        for bad in ("2", '"One" "Two"'):
            self.check('VARIABLE label ' + bad + '\n' + a.replace("Out", '"$ROOT/f"'),
                       "semantic.check_map.label_value", "Label")
        self.check(choice('VARIABLE label 2', 'VARIABLE label "Tail"') + "\n" + a,
                   "semantic.check_map.label_value", "Label", False, "warning")
        defs = choice('VARIABLE X "Hi"', 'VARIABLE X "Lo"') + "\n"
        maps = MAP + "A Sink PREFIX X\n" + MAP + "B Sink PREFIX Y"
        for yes, no, severity in (("Hi", "Lo", None), ("Lo", "Hi", "error"), ("Hi", "Hi", "warning")):
            src = defs + choice(f'VARIABLE Y "{yes}"', f'VARIABLE Y "{no}"') + "\n" + maps
            self.check(src, "semantic.check_map.prefix_conflict" if severity else None, "PREFIX Y", False, severity)
        self.check('DMACRO unused {\n' + a + '\n}\n' + b)

    def test_binary_only_text_and_optional_autoref_prefix(self):
        self.check(MAP + 'R ASCII Out TEXTTAG "Key"', "semantic.check_map.option_format", 'TEXTTAG "Key"')
        self.check(MAP + 'R OASIS Out TEXTTAG "Key"')
        self.check(MAP + "R GDS Out AUTOREF TOP", "semantic.check_map.autoref_position", "AUTOREF")
        self.check(MAP + "R GDS Out AUTOREF Cell TOP")
        self.check(MAP + "R GDS Out TOP AUTOREF")


def policy_cases():
    # Compute outcomes with ordinary booleans and strings, not guard regions.
    worlds = tuple(product((False, True), repeat=2))
    guards = (("", lambda a, b: True), ("#IFDEF A", lambda a, b: a),
              ("#IFNDEF A", lambda a, b: not a), ("#IFDEF B", lambda a, b: b))

    def guarded(g, row):
        return row if not g else guards[g][0] + "\n" + row + "\n#ENDIF"

    def result(src, later, token, code, failures):
        start = src.index(later) + later.rindex(token)
        want = [(code, "error" if all(failures) else "warning", start, start + len(token))] if any(failures) else []
        return src, want

    for field, head, default, code in (("MAXIMUM RESULTS", LIMIT, 1000, RESULTS), ("MAXIMUM VERTICES", VERTEX, 4096, VERTICES)):
        configs = (("", lambda a: default), (head + "7", lambda a: 7),
                   (choice(head + "7", switch="A"), lambda a: 7 if a else default),
                   (choice(head + "7", head + "8", switch="A"), lambda a: 7 if a else 8))
        for (config, cap), g, h, x, y in product(configs, range(4), range(4), (None, 7, 8), (None, 7, 8)):
            first = MAP + "R1 First" + (f" {field} {x}" if x else "")
            later = MAP + "r1 Second" + (f" {field} {y}" if y else "")
            src = "\n".join(filter(None, (config, guarded(g, first), guarded(h, later))))
            failures = [guards[g][1](a,b) and (x or cap(a)) != (y or cap(a)) for a,b in worlds if guards[h][1](a,b)]
            yield result(src, later, f"{field} {y}" if y else "r1", code, failures)
    for field in ("PREFIX", "APPEND"):
        code = "semantic.check_map." + field.lower() + "_conflict"
        defs = choice('VARIABLE Tag "Hi"', 'VARIABLE Tag "Lo"', "A")
        for g, h, x, y in product(range(4), range(4), (None, "Tag", "Hi"), (None, "Tag", "Lo")):
            first = MAP + "First Sink" + (f" {field} {x}" if x else "")
            later = MAP + "Second Sink" + (f" {field} {y}" if y else "")
            src = "\n".join((defs, guarded(g, first), guarded(h, later)))
            def value(word, a):
                return ("Hi" if a else "Lo") if word == "Tag" else word
            failures = [guards[g][1](a,b) and value(x,a) != value(y,a) for a,b in worlds if guards[h][1](a,b)]
            yield result(src, later, f"{field} {y}" if y else "Second", code, failures)
        # An unmentioned label inherits the global setting even on a different
        # binary destination. That destination is also allowed to override it.
        default = DB + f"Main GDS {field} Hi"
        globals_ = (("", lambda a: None), (default, lambda a: "Hi"),
                    (choice(default, switch="A"), lambda a: "Hi" if a else None),
                    (choice(default, DB + f"Other OASIS {field} Lo", "A"), lambda a: "Hi" if a else "Lo"))
        for (config, label), g, h, x, y in product(globals_, range(4), range(4), (None, "Hi", "Lo"), (None, "Hi", "Lo")):
            first = MAP + "First GDS Sink" + (f" {field} {x}" if x else "")
            later = MAP + "Second GDS Sink" + (f" {field} {y}" if y else "")
            src = "\n".join(filter(None, (config, guarded(g, first), guarded(h, later))))
            failures = [guards[g][1](a,b) and (x or label(a)) != (y or label(a)) for a,b in worlds if guards[h][1](a,b)]
            yield result(src, later, f"{field} {y}" if y else "Second", code, failures)


class PolicyMatrix(unittest.TestCase):
    def test_counts_and_labels_against_concrete_configurations(self):
        cases = list(policy_cases())
        self.assertEqual(len(cases), 2592)
        check_matrix(self, cases)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePolicies(CrossParserChecks):
    def test_result_limit_examples_and_output_policy_discussion(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        heads = {LIMIT.strip(), VERTEX.strip(), MAP.strip()}
        pages = {p["title"].upper(): p for p in dictionary_leaves(toc) if p["title"].upper() in heads}
        self.assertEqual(set(pages), heads)
        def examples(name, all_pre=False):
            blocks = ExampleBlocks(all_pre=all_pre)
            blocks.feed((root / pages[name]["href"].replace(chr(92), "/")).read_text(encoding="utf-8"))
            return [[code for row in "".join(block).replace("\xa0", " ").splitlines()
                     if (code := row.partition("//")[0].strip())] for block in blocks.blocks]
        for head, count in ((LIMIT, 2), (VERTEX, 1)):
            blocks = examples(head.strip())
            self.assertEqual(len(blocks), count)
            for rows in blocks:
                src = "\n".join(rows)
                tree, _ = self.trees(src)
                f, = tree.statements[0].arguments
                token = src.split()[-1]
                self.assertEqual(src[f.start_offset:f.end_offset], token)
                self.assertEqual(f.kind if token == "ALL" else f.value, "ALL" if token == "ALL" else int(token))
                self.check(src)
        pairs, inherited, explicit, omitted = examples(MAP.strip(), True)[7:11]
        self.assertEqual(len(pairs), 4)
        for rows, code, start in ((pairs[:2], RESULTS, -3), (pairs[2:], RESULTS, 3), (inherited, None, 0),
                                  (explicit, "semantic.check_map.append_conflict", -2), (omitted, "semantic.check_map.append_conflict", 3)):
            src = "\n".join(rows)
            self.trees(src)
            words = rows[-1].split()
            site = " ".join(words[start:]) if start < 0 else words[start]
            self.check(src, code, site)
