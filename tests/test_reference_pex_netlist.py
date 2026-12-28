"""Distinguish SVRF netlist requests from the files they describe or produce."""
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


NETLIST = "PEX NETLIST"
STACK = "PEX NETLIST 3DIC"
FULL = {
    NETLIST: (1, 2, 3, 5, 6, 8, 10, 12, 14, 16, 18, 20, 23, 25, 28, 30, 32, 34, 36, 38, 40,
              48, 51, 52, 54, 55, 57, 59, 62, 64, 67, 69, 72, 74),
    STACK: (2, 4, 7, 9, 11, 13, 15, 18, 20),
}
# The sheet and replacement commands need layer context. The other three
# disagree with the required naming choice or the documented RAREA formats.
LAYER_CONTEXT = {3, 54}
CONFLICTS = {28: "naming", 62: "RAREA", 64: "RAREA"}
INDEPENDENT = {
    NETLIST: tuple(i for i in FULL[NETLIST] if i not in LAYER_CONTEXT and i not in CONFLICTS),
    STACK: FULL[STACK],
}
_WORD = re.compile(r'"([^"\r\n]*)"|//[^\r\n]*|\S+')
_MODE = {"LAYOUTNAMES", "SOURCENAMES", "SCHEMATICONLY", "SOURCEBASED"}
_SUFFIX = {"NOINSTANCEX": "LEADINGX", "MULTITXTPORT": "VIRTUALCONNECT"}
_FLAGS = {
    "CLAYER", "CLOCATION", "ICELLMAP", "LAYERMAP", "LOCATION", "MLAYER", "MULTITXTPORT",
    "NETNAME", "NODELOCATION", "NOINSTANCEX", "PRIMETIME", "RAREA", "RLAYER", "RLENGTH",
    "RLOCATION", "RSHEET", "RSHEETSI", "RVIACOUNT", "RWIDTH", "SINGLEFILE", "TCOEFF",
}


def rows(src):
    """Keep punctuation inside paths and quoted delimiters; ignore commented requests."""
    for line in re.finditer(r"[^\r\n]+", src):
        words = []
        for word in _WORD.finditer(src, *line.span()):
            if word[0].startswith("//"):
                break
            words.append(word)
        if words:
            yield words


class PexNetlistFields(CrossParserChecks):
    def test_pin_separators_by_format(self):
        for fmt, key, good, bad in (
            ("SPEF", "PINDELIM", (":", "."), ("_", "/", "..")),
            ("CALIBREVIEW", "PINDELIM", ("_", ":", "."), ("-", "..")),
            ("HSPICE", "PINNAMESEP", ("+", "\u00b7"), ("ab", "::")),
        ):
            for value in (*good, *bad, ""):
                with self.subTest(fmt=fmt, value=value):
                    field = f'"{value}"'
                    src = f"{NETLIST} Out {fmt} LAYOUTNAMES {key}\n{field} LAYER Track 7"
                    self.check(src, None if value in good else "semantic.directive.invalid_value", field)

    def test_option_combinations(self):
        for tail, site, severity in (
            ("DSPF SOURCEBASED LOCATION DBU", "LOCATION DBU", "error"),
            ("HSPICE SCHEMATICONLY Map.File LOCATION", "LOCATION", "error"),
            ("DSPF MPOWER LAYOUTNAMES", "LAYOUTNAMES", "warning"),
            ("CALIBREVIEW SOURCEBASED MPOWER", "MPOWER", "warning"),
            ("DSPF TOTEM CALIBRATED SOURCENAMES LAYERMAP", "LAYERMAP", "warning"),
            ("DSPF LAYOUTNAMES LAYERMAP CALIBRATED TOTEM", "TOTEM", "warning"),
            ("ELDO LAYOUTNAMES RACTUAL RWIDTH MINIMUM", "RWIDTH MINIMUM", "warning"),
            ("DSPF SOURCENAMES RWIDTH RMINWIDTH RACTUAL", "RACTUAL", "warning"),
        ):
            with self.subTest(tail=tail):
                src = f"{NETLIST} Out {tail}"
                self.check(src, "semantic.directive.argument_shape", site, strict=False, severity=severity)
                self.check(src, "semantic.directive.argument_shape", site)
        for tail in ("DSPF MPOWER SOURCENAMES LOCATION DBU", "SPEF SOURCEBASED RLOCATION",
                     "HSPICE SCHEMATICONLY RACTUAL RWIDTH", "DSPF LAYOUTNAMES RWIDTH MINIMUM"):
            self.check(f"{NETLIST} Out {tail}")

    def test_scale_overflow(self):
        for tail in ("1e999 LAYOUTNAMES", "LAYOUTNAMES RSCALE 1e999", "SOURCENAMES COORDSCALE 1e999"):
            with self.subTest(tail=tail):
                self.check(f"{NETLIST} Out DSPF {tail}", "semantic.directive.invalid_value", "1e999")
        self.check(f"{NETLIST} Out DSPF 1e-12 SOURCENAMES RSCALE Factor COORDSCALE 1e12")

    def test_following_infix_owns_its_left_operand(self):
        for request, left in (
            (NETLIST + " Out DSPF SOURCENAMES", '"Wire"'),
            (NETLIST + " Out DSPF SCHEMATICONLY", "7"),
            (NETLIST + " Out DSPF LAYOUTNAMES", "LOCATION"),
            (NETLIST + " Out DSPF SOURCENAMES", "GROUND"),
            (NETLIST + " Out DSPF LAYOUTNAMES LOCATION", "DBU"),
            (STACK + " Pair FILE Model.Net", "FLIP"),
        ):
            for space in (" ", "\n"):
                with self.subTest(left=left, wrapped=space == "\n"):
                    tree, _ = self.trees(request + space + left + " AND Other")
                    first, second = tree.statements
                    self.assertIsInstance(second, ast.BinaryOp)
                    self.assertEqual((first.end_offset, second.start_offset), (len(request), len(request) + 1))

    def test_legacy_models_keep_ground_and_mask(self):
        for model in ("LUMPED", "DISTRIBUTED"):
            for suffix in ("", " MetalSet"):
                with self.subTest(model=model, valued_mask=bool(suffix)):
                    request = f'{NETLIST} {model} "Out.Mixed" HSPICE\nLAYOUT GROUND RailA MASK{suffix}'
                    src = request + "\nLAYER Track 7"
                    tree, _ = self.trees(src)
                    self.check(src)
                    n, following = tree.statements
                    self.assertIsInstance(following, ast.LayerDef)
                    self.assertEqual((n.keywords, n.start_offset, n.end_offset), (NETLIST.split(), 0, len(request)))
                    prefix, path, fmt, side, ground, mask = n.arguments
                    self.assertIsInstance(path, ast.StringLiteral)
                    self.assertEqual(path.value, "Out.Mixed")
                    for field, key in zip((prefix, fmt, side, ground, mask),
                                          (model, "HSPICE", "LAYOUT", "GROUND", "MASK"), strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.start_offset), (key, src.index(key)))
                    self.assertEqual((prefix.arguments, fmt.arguments, side.arguments), ([], [], []))
                    rail, = ground.arguments
                    self.assertIsInstance(rail, ast.TraceName)
                    self.assertEqual((rail.name, ground.end_offset), ("RailA", src.index(" MASK")))
                    self.assertEqual(mask.end_offset, len(request))
                    self.assertEqual([x.name for x in mask.arguments], suffix.split())

    def test_same_line_command_boundaries(self):
        for model in ("LUMPED", "DISTRIBUTED"):
            for following in ('LAYOUT PATH "Input"', 'MASK SVDB DIRECTORY "Results"', "LAYER Track 7"):
                with self.subTest(model=model, command=following.split()[0]):
                    request = f"{NETLIST} {model} Test.Net HSPICE SOURCE MASK"
                    src = request + " " + following
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertEqual((first.end_offset, second.start_offset), (len(request), len(request) + 1))
                    self.assertEqual(first.arguments[-1].arguments, [])

    def test_wrapped_model_and_keyword_shaped_paths(self):
        src = (f'{STACK} CALIBRATED\nViaPair FILE\nFile.Index/Case.Model CORNER\n"Fast Case" '
               f'SUBNODE RefN FLIP\n{NETLIST} Dspf.Output DSPF\n2.5 SOURCENAMES Source.Map '
               'LAYERMAP CALIBRATED RWIDTH MINIMUM STRINGQUOTES NO')
        tree, _ = self.trees(src)
        self.check(src)
        stack, output = tree.statements
        self.assertEqual(stack.keywords, STACK.split())
        self.assertEqual([x.kind for x in stack.arguments], ["CALIBRATED", "FILE", "CORNER", "SUBNODE", "FLIP"])
        self.assertEqual(stack.arguments[1].arguments[0].name, "File.Index/Case.Model")
        self.assertEqual(stack.arguments[2].arguments[0].value, "Fast Case")
        path, fmt, mode, *flags = output.arguments
        self.assertEqual((path.name, fmt.arguments[0].value, mode.arguments[0].name),
                         ("Dspf.Output", 2.5, "Source.Map"))
        self.assertEqual([x.kind for x in flags], ["LAYERMAP CALIBRATED", "RWIDTH MINIMUM", "STRINGQUOTES NO"])

    def test_diagnostics(self):
        shape = "semantic.directive.argument_shape"
        invalid = "semantic.directive.invalid_value"
        for src, code, site in (
            (NETLIST, "semantic.directive.missing_argument", NETLIST),
            (NETLIST + " Out DSPF -2 LAYOUTNAMES", invalid, "-2"),
            (NETLIST + " Out DSPF LAYOUTNAMES SOURCENAMES", shape, "SOURCENAMES"),
            (NETLIST + " Out DSPF LAYOUTNAMES COORDSCALE 3 LOCATION DBU", shape, "LOCATION DBU"),
            (NETLIST + " Out SPEF 2 LAYOUTNAMES", shape, "2"),
            (NETLIST + " Out SPICE LAYOUTNAMES RWIDTH", invalid, "RWIDTH"),
            (NETLIST + " Out DSPF LAYOUTNAMES BUSDELIM missing", "validation.parse_error", "missing"),
            (STACK + ' CELL Ref FILE ""', invalid, '""'),
            (STACK + " Ref FILE FLIP", "validation.parse_error", "FLIP"),
            (STACK + " Ref FILE Test.Net FLIP CORNER nom", "validation.parse_error", "CORNER"),
        ):
            with self.subTest(code=code, site=site):
                self.check(src, code, site)

    def test_recovery_keeps_following_statement(self):
        for request in (STACK + " Pair FILE", NETLIST + " Out DSPF LAYOUTNAMES GROUND"):
            for space in (" ", "\n"):
                with self.subTest(command=request.split()[-1], wrapped=space == "\n"):
                    src = request + space + "LAYER Track 7"
                    self.check(src, "validation.parse_error", "LAYER")
                    roots = [parse(src, strict=False).to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(src, "--ast", "--spans")))
                    for root in roots:
                        error, layer = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(request))))
                        self.assertEqual((layer["type"], offsets(layer)), ("LayerDef", (src.index("LAYER"), len(src))))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexNetlist(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=FULL))

    def decks(self):
        for title, indices in FULL.items():
            for index in indices:
                yield title, index, self.pages[title][index - 1]

    def test_inventory(self):
        self.assertEqual({k: len(v) for k, v in self.pages.items()}, {NETLIST: 74, STACK: 20})
        for title, blocks in self.pages.items():
            # Includes the standalone replacement command, not just NETLIST rows.
            found = {i for i, src in enumerate(blocks, 1)
                     if re.search(r"(?im)^[ \t]*(?:PEX\b|RESISTANCE[ \t]+SHEET\b)", src)}
            fragments = {42, 45} if title == NETLIST else set()
            self.assertEqual(found, set(FULL[title]) | fragments)
            self.assertEqual({i for i in found if "..." in blocks[i - 1]}, fragments)

    def netlist_roles(self, words):
        """Read the worked forms independently of either parser's token boundaries."""
        keys = [w[0].upper() for w in words]
        roles = {}
        if keys[2] == "3DIC":
            i = 4 if keys[3] == "CELL" else 3
            self.assertLess(i + 2, len(keys))
            roles[i] = "name"
            self.assertTrue(keys[i + 1] == "FILE")
            roles[i + 2] = "file"
            i += 3
            for key in ("CORNER", "SUBNODE"):
                if i < len(keys) and keys[i] == key:
                    self.assertLess(i + 1, len(keys))
                    roles[i + 1] = "name"
                    i += 2
            self.assertTrue(keys[i:] in ([], ["FLIP"]))
            return roles, None

        roles[2] = "file"
        self.assertTrue(keys[3] in {"HSPICE", "DSPF", "SPEF", "CALIBREVIEW"})
        i = 4
        if re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)(?:E[+-]?\d+)?", keys[i]):
            roles[i] = "number"
            i += 1
        if keys[i] in {"TOTEM", "MPOWER", "PRIMETIME"}:
            i += 1
        conflict = None
        if keys[i] in _MODE:
            mode = keys[i]
            i += 1
            if i < len(keys) and words[i][1] is not None:
                self.assertIn(mode, {"SOURCENAMES", "SCHEMATICONLY"})
                roles[i] = "file"
                i += 1
        else:
            conflict = "naming"
        while i < len(keys):
            key = keys[i]
            i += 1
            if key in {"GROUND", "BUSDELIM", "PINDELIM", "SEPARATOR", "RSCALE"}:
                self.assertLess(i, len(keys))
                roles[i] = "number" if key == "RSCALE" else "name"
                i += 1
            else:
                self.assertTrue(key in _FLAGS, "unclassified netlist option")
                if key == "RAREA" and keys[3] not in {"DSPF", "HSPICE", "SPEF"}:
                    conflict = key
                if i < len(keys) and keys[i] == _SUFFIX.get(key):
                    i += 1
        return roles, conflict

    def check_netlist(self, words, roots, row_index, conflict):
        roles, issue = self.netlist_roles(words)
        self.assertEqual(issue, conflict)
        keys = [w[0].upper() for w in words]
        command = STACK if keys[2] == "3DIC" else NETLIST
        # Build a field tree from the source grammar, not the parser's grouping.
        def leaf(i):
            word = words[i]
            if roles[i] == "number":
                value = int(word[0]) if word[0].isdigit() else float(word[0])
                return "NumberLiteral", word.span(), value
            if word[1] is not None:
                return "StringLiteral", word.span(), word[1]
            return "TraceName", word.span(), word[0]

        expected = []
        i = len(command.split())
        while i < len(words):
            if i in roles:
                expected.append(leaf(i))
                i += 1
                continue
            start = i
            key = keys[i]
            i += 1
            if i < len(keys) and keys[i] == _SUFFIX.get(key):
                key += " " + keys[i]
                i += 1
            children = []
            if i in roles:
                children.append(leaf(i))
                i += 1
            expected.append(("GeometryOption", (words[start].start(), words[i - 1].end()), key, children))

        def observed(n):
            if n["type"] == "GeometryOption":
                return n["type"], offsets(n), n["kind"], [observed(x) for x in n["arguments"]]
            return n["type"], offsets(n), n.get("value", n.get("name"))

        for root in roots:
            node = root["statements"][row_index]
            self.assertEqual(node["keywords"], command.split())
            self.assertTrue(all(isinstance(x, dict) for x in node["arguments"]), "unlocated scalar argument")
            self.assertTrue([observed(x) for x in node["arguments"]] == expected,
                            "netlist option, value, ownership or span differs from source")

    def check_fields(self, src, tree, roots, conflict=None):
        lines = list(rows(src))
        self.assertEqual(len(tree.statements), len(lines))
        for j, (node, words) in enumerate(zip(tree.statements, lines, strict=True)):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
            self.assertIsNone(node.property_block)
            keys = [w[0].upper() for w in words]
            if keys[:2] == ["RESISTANCE", "SHEET"]:
                self.assertEqual(node.keywords, keys[:2])
                layer, group = node.arguments
                self.assertTrue(layer == keys[2])
                self.assertIsInstance(group, ast.OperationClause)
                self.assertEqual((group.start_offset, group.end_offset), (words[3].start(), words[-1].end()))
                self.assertTrue(group.text == src[words[3].start():words[-1].end()])
                continue
            if keys[:5] == ["PEX", "NETLIST", "SHORT", "TOPLEVEL", "PORTS"]:
                self.assertEqual(node.keywords, keys[:5])
                self.assertEqual(len(node.arguments), 1)
            elif keys[:2] == ["PEX", "NETLIST"]:
                self.check_netlist(words, roots, j, conflict)
                continue
            elif keys[:2] == ["PEX", "REPLACE"]:
                self.assertEqual(node.keywords, keys[:2])
                self.assertEqual(len(words), 4)
                for layer, word in zip(node.arguments, words[2:], strict=True):
                    self.assertIsInstance(layer, ast.LayerRef)
                    self.assertEqual(layer.name, word[0].upper())
                    self.assertEqual((layer.start_offset, layer.end_offset), word.span())
                continue
            else:
                self.assertTrue(keys[:3] == ["PEX", "REDUCE", "ANALOG"])
                self.assertEqual(node.keywords, keys[:3])
                self.assertEqual(len(words), 4)
                mode, = node.arguments
                self.assertIsInstance(mode, ast.GeometryOption)
                self.assertEqual(mode.kind, keys[3])
                self.assertEqual(mode.arguments, [])
                self.assertEqual((mode.start_offset, mode.end_offset), words[3].span())
                continue
            self.assertTrue(node.keywords + node.arguments == keys, "companion statement changed")

    def test_full_decks(self):
        for title, index, src in self.decks():
            with self.subTest(topic=title, block=index):
                tree, roots = self.trees(src)
                conflict = CONFLICTS.get(index) if title == NETLIST else None
                if index in INDEPENDENT[title]:
                    self.check(src)
                self.check_fields(src, tree, roots, conflict)

    def test_extracted_commands(self):
        # 42 interleaves a request and output; 45 elides the tail of a request.
        for index in (42, 45):
            with self.subTest(block=index):
                src = self.pages[NETLIST][index - 1]
                words, = (w for w in rows(src) if w[0][0].upper() == "PEX")
                if index == 45:
                    self.assertTrue(words.pop()[0] == "...")
                command = src[words[0].start():words[-1].end()]
                tree, roots = self.trees(command)
                self.check(command)
                self.check_fields(command, tree, roots)

    def test_filename_sites_and_formatting(self):
        # Structural equality alone cannot catch a path split identically on both parses.
        missing_sites = set()
        changed_paths = []
        for title, index, src in self.decks():
            tree = parse(src, strict=True)
            formatted = {"Python": list(rows(SvrfPrinter().emit(tree)))}
            if os.getenv("SVRF_NATIVE_EXE"):
                formatted["C"] = list(rows(self.native(src, "--strict", "--format").decode()))
            for j, (words, node) in enumerate(zip(rows(src), tree.statements, strict=True)):
                if [w[0].upper() for w in words[:2]] != ["PEX", "NETLIST"] or words[2][0].upper() == "SHORT":
                    continue
                roles, _ = self.netlist_roles(words)
                for i, role in roles.items():
                    if role != "file":
                        continue
                    if not any(n["type"] in {"TraceName", "StringLiteral"} and offsets(n) == words[i].span()
                               for n in descendants(node.to_dict())):
                        missing_sites.add((title, index))
                    for impl, printed in formatted.items():
                        if printed[j][i][0] != words[i][0]:
                            changed_paths.append((impl, title, index, words[i].start()))
        with self.subTest(contract="pathname spans"):
            self.assertEqual(sorted(missing_sites), [])
        with self.subTest(contract="formatted pathnames"):
            self.assertEqual(sorted(changed_paths), [])

    def test_documented_conflicts(self):
        for index, issue in CONFLICTS.items():
            with self.subTest(block=index, issue=issue):
                src = self.pages[NETLIST][index - 1]
                words, = rows(src)
                # The first option after the format occupies the missing naming slot.
                site = words[4] if issue == "naming" else next(w for w in words if w[0].upper() == issue)
                code = "semantic.directive.argument_shape" if issue == "naming" else "semantic.directive.invalid_value"
                self.check_diagnostics(src, [(code, "error", *site.span())])

    def test_mapfile_6_omits_required_calibreview_naming_choice(self):
        # NETLIST syntax 6 requires a naming choice even when MAPFILE also
        # specifies CALIBREVIEW. Only the NETLIST format owns the diagnostic.
        title = "PEX BA MAPFILE"
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={title}))
        src = pages[title][5]
        tree, roots = self.trees(src)
        self.assertCountEqual([" ".join(n.keywords) for n in tree.statements], [NETLIST, title])
        j, words = next((j, w) for j, w in enumerate(rows(src))
                        if [x[0].upper() for x in w[:2]] == NETLIST.split())
        self.assertEqual(len(words), 4)
        self.assertTrue(words[3][0].upper() == "CALIBREVIEW")
        for root in roots:
            request = root["statements"][j]
            self.assertEqual(request["keywords"], NETLIST.split())
            self.assertEqual(offsets(request), (words[0].start(), words[3].end()))
            target, fmt = request["arguments"]
            self.assertEqual((target["type"], offsets(target)), ("TraceName", words[2].span()))
            self.assertEqual((fmt["type"], fmt["kind"], fmt["arguments"], offsets(fmt)),
                             ("GeometryOption", "CALIBREVIEW", [], words[3].span()))
        self.check_diagnostics(src, [("semantic.directive.argument_shape", "error", *words[3].span())])

    def test_truncated_3dic_file(self):
        src = self.pages[STACK][FULL[STACK][0] - 1]
        keyword = next(w for w in next(rows(src)) if w[0].upper() == "FILE")
        self.check_diagnostics(src[:keyword.end()], [("validation.parse_error", "error", keyword.end(), keyword.end())])
