import itertools
import random
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from svrf_parser import validate_svrf, validate_svrf_file


_CODES = ("lower_role", "chain_priority", "contact_priority")
_BASE = "LAYER U 1\nLAYER M 2\nLAYER L 3\nLAYER V 4\nLAYER W 5\nCONNECT U\n"


def priorities(result):
    return [d for d in result.diagnostics if d.code.removeprefix("semantic.connect.").removeprefix("conditional_") in _CODES]


def under(test, body):
    return test + "\n" + body + "\n#ENDIF\n"


class PriorityAliasTests(unittest.TestCase):
    def check(self, body, code=None, site=None):
        src = _BASE + body
        for strict in (False, True):
            ds = priorities(validate_svrf(src, strict=strict, follow_includes=False))
            if not code:
                self.assertEqual(ds, [])
                continue
            self.assertEqual(len(ds), 1, [d.code for d in ds])
            d, = ds
            start = src.rindex(site)
            self.assertEqual((d.code, d.severity, d.start_offset, d.end_offset, d.snippet),
                             ("semantic.connect."+code, "warning" if code.startswith("conditional_") and not strict else "error",
                              start, start+len(site), site))

    def test_forward_transitive_contact_and_scope(self):
        first = "SCONNECT U M BY V\n"
        last = 'SCONNECT M L BY "Return Cut"'
        aliases = 'LAYER "Return Cut" MidAlias\nLAYER MidAlias 0004'
        # Declare after the uses but keep the reported token unambiguous.
        self.check(first + under("#IFDEF F", last) + under("#IFDEF F", aliases.replace("Return Cut", "RETURN CUT")),
                   "contact_priority", '"Return Cut"')
        choice = under("#IFDEF F", aliases + '\n#ELSE\nLAYER "RETURN CUT" W')
        self.check(choice + first + last, "conditional_contact_priority", '"Return Cut"')
        self.check(choice + first + under("#IFNDEF F", last))
        self.check(choice + first + under("#IFDEF F", 'SCONNECT U L BY "Return Cut"'))
        self.check(first + 'DMACRO DUMMY { "Return Cut" = COPY V }\n' + last)

    def test_levels_roles_and_aliases_used_only_by_hard_connections(self):
        self.check(under("#IFDEF F", "LAYER Alt L") + "SCONNECT U M\nSCONNECT M L\n" +
                   under("#IFDEF F", "SCONNECT U Alt"), "chain_priority", "Alt")
        self.check(under("#IFDEF F", "LAYER HardAlias M\n#ELSE\nLAYER HardAlias W") +
                   "CONNECT HardAlias\nSCONNECT U M", "conditional_lower_role", "M")
        self.check(under("#IFDEF F", "LAYER Alt M\n#ELSE\nLAYER Alt 2") +
                   "CONNECT Alt\nSCONNECT U M", "lower_role", "M")
        self.check(under("#IFDEF F", "LAYER Alt M\n#ELSE\nLAYER Alt OtherName\nLAYER OtherName M") +
                   "CONNECT Alt\nSCONNECT U M", "lower_role", "M")
        self.check(under("#IFDEF F", 'LAYER Alt "004"\n#ELSE\nLAYER Alt W') +
                   "SCONNECT U M BY 004\nSCONNECT M L BY Alt")
        self.check("LAYER Bundle 4 5\nSCONNECT U M BY Bundle\nSCONNECT M L BY V")
        self.check("SCONNECT U M BY V LINK Alt\nSCONNECT M L BY Alt")

    def test_unanchored_relative_networks_and_uncertain_controls(self):
        a = "SCONNECT N0 N1 BY V\nSCONNECT N1 N2"
        b = "SCONNECT N2 N3 BY Alias"
        self.check(under("#IFDEF F", a) + under("#IFDEF G", "LAYER Alias V\n"+b),
                   "conditional_contact_priority", "Alias")
        controls = [
            ("#IFDEF MODE red", "", "#IFDEF MODE blue"),
            ('#IFDEF_EXP MODE "^red"', "", '#IFDEF_EXP MODE "blue$"'),
            ("#IFDEF MODE", "#DEFINE MODE red\n", "#IFNDEF MODE"),
        ]
        for first, middle, second in controls:
            self.check("SCONNECT U M BY V\n" + under(first, "LAYER Alias V") + middle +
                       under(second, "SCONNECT M L BY Alias"))

    def test_independent_components_and_deep_shared_guard(self):
        n = 136
        choices = "".join(under("#IFDEF F"+str(i), f"LAYER A{i} V{i}\n#ELSE\nLAYER A{i} W{i}") for i in range(n))
        rows = "".join(f"SCONNECT U M{i} BY V{i}\nSCONNECT M{i} L{i} BY A{i}\n" for i in range(n))
        ds = priorities(validate_svrf(_BASE + choices + rows, follow_includes=False))
        self.assertEqual([(d.code, d.snippet) for d in ds],
                         [("semantic.connect.conditional_contact_priority", f"A{i}") for i in range(n)])
        guards = "".join(f"#IFDEF F{i}\n" for i in range(55))
        end = "#ENDIF\n"*55
        self.check(guards+"LAYER Alt V\n"+end+"SCONNECT U M BY V\n"+guards+"SCONNECT M L BY Alt\n"+end,
                   "contact_priority", "Alt")

    def test_fragment_origin_for_aliased_contact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, child = Path(tmp)/"deck", Path(tmp)/"contact"
            child.write_bytes(b'// selected contact\r\n"Alias"')
            root.write_bytes((_BASE+under("#IFDEF F", "LAYER Alias V")+"SCONNECT U M BY V\n"+
                              under("#IFDEF F", "SCONNECT M L BY\nINCLUDE contact")).encode())
            d, = priorities(validate_svrf_file(root, run_directory=tmp))
            self.assertEqual((d.code, d.filename, d.include_stack, d.line, d.col, d.start_offset, d.end_offset, d.snippet),
                             ("semantic.connect.contact_priority", str(child), (str(root),), 2, 1, 21, 28, '"Alias"'))

    def test_against_concrete_configurations(self):
        rng = random.Random(4503)
        seen = set()
        for case in range(96):
            names = [f"M{i}" for i in range(6)]
            lines = [f"LAYER {name} {i}" for i, name in enumerate(names)]
            aliases = []
            for i in range(3):
                x, y = rng.sample(names, 2)
                name = f"A{i}"
                aliases.append((name, x, y))
                lines.extend((f"#IFDEF F{i}", f"LAYER {name} {x}", "#ELSE", f"LAYER {name} {y}", "#ENDIF"))
                names.append(name)
            owners = [None, *((i, side) for i in range(3) for side in (True, False))]
            rows = []
            offset = sum(len(line)+1 for line in lines)
            for owner in owners:
                if owner is not None:
                    i, side = owner
                    lines.append(("#IFDEF " if side else "#IFNDEF ") + f"F{i}")
                    offset += len(lines[-1])+1
                for soft in (False, True):
                    for _ in range(rng.randrange(3) if soft else 1 if owner is None else rng.randrange(2)):
                        count = rng.randint(2, 3) if soft else rng.randint(1, 3)
                        args = rng.sample(names, count)
                        via = rng.choice(names) if count >= 2 and (soft and count > 2 or rng.randrange(3)) else None
                        line = "SCONNECT" if soft else "CONNECT"
                        sites = []
                        for key in (*args, *((via,) if via else ())):
                            if len(sites) == len(args):
                                line += " BY"
                            sites.append((offset+len(line)+1, len(key)))
                            line += " "+key
                        rows.append((owner, soft, args, via, sites))
                        lines.append(line)
                        offset += len(line)+1
                if owner is not None:
                    lines.append("#ENDIF")
                    offset += 7
            obs = defaultdict(list)
            for cfg in itertools.product((False, True), repeat=3):
                physical = {key: key for key in names}
                for i, (name, x, y) in enumerate(aliases):
                    physical[name] = physical[x if cfg[i] else y]
                graph = defaultdict(list)

                def require(a, b, diff):
                    # Independent oracle: find distances by walking the graph
                    # for this concrete configuration. No guards or union-find.
                    work, visited = [(a, 0)], {a}
                    while work:
                        key, distance = work.pop()
                        if key == b:
                            return distance == diff
                        for other, step in graph[key]:
                            if other not in visited:
                                visited.add(other)
                                work.append((other, distance+step))
                    graph[a].append((b, diff))
                    graph[b].append((a, -diff))
                    return True

                for row, (owner, soft, args, via, sites) in enumerate(rows):
                    if owner is not None and cfg[owner[0]] != owner[1]:
                        continue
                    upper = (physical[args[0]], "geometry") if soft else None
                    inputs = [*args, *((via,) if via else ())]
                    for i in range(int(soft), len(inputs)):
                        k, contact = physical[inputs[i]], i == len(args)
                        role = require(None, (k, "role"), int(soft and not contact))
                        chain = not role or (soft and contact) or require(upper, (k, "geometry"), int(soft))
                        cut = not contact or (soft and not role) or require(upper, (k, "contact"), 1)
                        for code, failed in zip(_CODES, (not role, not chain, not cut)):
                            obs[row, code, sites[i]].append(failed)
            expected = {}
            for (row, code, site), outcomes in obs.items():
                if any(outcomes):
                    definite = all(outcomes)
                    if (row, code) not in expected or definite and not expected[row, code][0]:
                        expected[row, code] = definite, site
            wanted = sorted(("semantic.connect."+("" if certain else "conditional_")+code,
                             "error" if certain else "warning", pos, pos+n)
                            for (_, code), (certain, (pos, n)) in expected.items())
            seen.update((code, certain) for (_, code), (certain, _) in expected.items())
            src = "\n".join(lines)+"\n"
            with self.subTest(case=case):
                result = validate_svrf(src, follow_includes=False)
                self.assertFalse([d.code for d in result.diagnostics if d.code.startswith("parser.")])
                ds = priorities(result)
                self.assertEqual(sorted((d.code, d.severity, d.start_offset, d.end_offset) for d in ds), wanted)
        self.assertEqual(seen, set(itertools.product(_CODES, (False, True))))
