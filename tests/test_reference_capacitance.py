"""Direct checks of the conductor stack examples with optional local documentation."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceCapacitance(CrossParserChecks):
    def test_stack_and_connection_fields(self):
        title = "CAPACITANCE ORDER"
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={title}))
        self.assertEqual(len(pages[title]), 2)
        for i, src in enumerate(pages[title]):
            tree, roots = self.trees(src)
            words = list(re.finditer(r"\S+", src))
            names = words[2:] if not i else words[-2:]
            self.assertEqual(len(tree.statements), 1 if not i else 3)
            for root in roots:
                stack = root["statements"][-1]
                self.assertEqual(stack["keywords"], title.split())
                for item, word in zip(stack["arguments"], names, strict=True):
                    self.assertEqual((item["type"], item["name"], offsets(item)),
                                     ("LayerRef", word[0].upper(), word.span()))
                if i:
                    connect, calc = root["statements"][:2]
                    self.assertEqual(connect["layers"], [w[0].upper() for w in words[1:3]])
                    self.assertEqual(connect["via_layer"], words[4][0].upper())
                    self.assertEqual(calc["keywords"], ["CAPACITANCE", "INTRINSIC"])
                    layer, shield = calc["arguments"]
                    self.assertEqual(offsets(layer), words[7].span())
                    self.assertEqual(offsets(shield), (words[8].start(), words[10].end()))
                    self.assertEqual(offsets(shield["arguments"][0]), words[10].span())
            declarations = [*names, *([words[4]] if i else [])]
            prefix = "".join(f"LAYER {w[0]} {num}\n" for num, w in enumerate(declarations, 1))
            self.check(prefix + src)
