"""Check the warning-limit operand from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmLefdefLimit(CrossParserChecks):
    def test_listing_with_usage_order_restored(self):
        title = "DFM LEFDEF WARNING LIMIT"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 3)
        # Blocks 1 and 3 are output; block 2 transposes the final two keywords.
        src = blocks[1]
        first, second, third, fourth, count = re.finditer(r"\S+", src)
        words = [m.group().upper() for m in (first, second, fourth, third)]
        self.assertEqual(words, title.split())
        self.assertTrue(count.group().isdecimal())
        command, _ = match_tokens(list(Lexer(src).tokens()), 0)
        self.assertNotEqual(command.name, title)
        adapted = (src[:third.start()] + fourth.group() + src[third.end():fourth.start()]
                   + third.group() + src[fourth.end():])
        tree, _ = self.trees(adapted)
        self.check(adapted)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, words)
        self.assertEqual((node.start_offset, node.end_offset), (first.start(), count.end()))
        field, = node.arguments
        self.assertIsInstance(field, ast.NumberLiteral)
        self.assertEqual((field.start_offset, field.end_offset), count.span())
        self.assertEqual((field.source_text, field.value), (count.group(), int(count.group())))
