"""Check the voltage examples against their source fields, including macro fragments."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse
from svrf_parser.printer import SvrfPrinter
from tests.reference_worked import DECKS, reference_pages


def signatures(tree):
    by_type = {}
    pending = [tree]
    while pending:
        n = pending.pop()
        if isinstance(n, list):
            pending.extend(reversed(n))
        elif isinstance(n, dict):
            if "type" in n:
                by_type.setdefault(n["type"], []).append(n)
            pending.extend(reversed(list(n.values())))
    return by_type


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class VoltageReferenceTests(unittest.TestCase):
    def test_voltage_argument_values_ranges_and_owners(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        native = os.environ.get("SVRF_NATIVE_EXE")
        for k, blocks in reference_pages(root):
            if k not in {"DFM DV","DFM DV ANALYZE","DFM DV INTERACT","DFM DV OVERRIDE"}:
                continue
            for ix in DECKS[k]:
                with self.subTest(topic=k, example=ix):
                    src = blocks[ix-1]
                    clean = re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), src)
                    headers = [(m.start(), " ".join(m[0].upper().split())) for m in
                               re.finditer(r"\bDFM\s+DV(?:\s+(?:OVERRIDE|INTERACT|ANALYZE))?\b", clean, re.I)]
                    params = list(re.finditer(r'\bDVPARAMS\s+(\w+)\s+("[^"]+")\s+([-+.\d]+)\s+'
                                              r'("[^"]+")\s+([-+.\d]+)\s+("[^"]+")', clean, re.I))
                    py = parse(src, strict=True)
                    trees = [py.to_dict()]
                    if native:
                        cmd = subprocess.run([native,"--strict","--ast","--spans","-"],input=src.encode(),capture_output=True)
                        self.assertEqual(cmd.returncode, 0)
                        trees.append(json.loads(cmd.stdout))
                        fmt = subprocess.run([native,"--strict","--format","-"],input=src.encode(),capture_output=True)
                        self.assertTrue(fmt.returncode == 0 and py.structurally_equal(parse(fmt.stdout.decode(),strict=True)))
                    self.assertTrue(py.structurally_equal(parse(SvrfPrinter().emit(py),strict=True)))
                    for tree in trees:
                        by_type = signatures(tree)
                        start = lambda v: v.get("span",v)["start_offset"]
                        end = lambda v: v.get("span",v)["end_offset"]
                        owners = {start(n):n for n in by_type.get("DRCOp",[]) if n["op"].startswith("DFM DV")}
                        self.assertEqual(sorted((pos,n["op"]) for pos,n in owners.items()), headers)
                        actual = {start(v):(start(n),v) for n in owners.values() for v in n["modifiers"]
                                  if isinstance(v,dict) and v.get("type")=="VoltageParameters"}
                        fragments = {start(v) for v in by_type.get("Directive",[]) if v["keywords"]==["DVPARAMS"]}
                        self.assertEqual(set(actual)|fragments, {m.start() for m in params})
                        for m in params:
                            before = [pos for pos,_ in headers if pos<m.start()]
                            if not before:
                                self.assertIn(m.start(),fragments)
                                continue
                            anchor,v = actual[m.start()]
                            self.assertEqual(anchor,before[-1])
                            fields = ("net_layer","min_property","min_default","max_property","max_default","sync_property")
                            for j,key in enumerate(fields,1):
                                value = v[key]
                                want = (m[j].upper() if j==1 else float(m[j]) if j in (3,5) else m[j][1:-1])
                                self.assertTrue((value.get("name",value.get("value")), start(value), end(value))
                                                == (want,*m.span(j)), "Incorrect voltage field or source range")
                        if not headers:
                            self.assertEqual((k,ix), ("DFM DV",4))
                            only, = by_type["Directive"]
                            *head, count = clean.upper().split()
                            self.assertEqual(only["keywords"], head)
                            field, = only["arguments"]
                            self.assertEqual((field["type"], field["value"]), ("NumberLiteral", int(count)))
                            self.assertEqual(src[start(field):end(field)], count)
