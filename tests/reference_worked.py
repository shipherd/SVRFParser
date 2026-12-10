"""Source-only evidence for tests and the optional manual inventory. No manual text is shipped."""

import json
import re
from html.parser import HTMLParser

from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves


# One-based worked-example blocks. Report output and SPICE netlists are not decks.
CHECK_EXAMPLES = {"DRC SELECT CHECK": (1,2,3,4), "DRC UNSELECT CHECK": (1,2),
                  "DFM SELECT CHECK": (1,2,3,4,5), "DFM UNSELECT CHECK": (1,),
                  "ERC SELECT CHECK": (1,2), "ERC UNSELECT CHECK": (1,),
                  "DRC SELECT CHECK BY LAYER": (1,), "DRC UNSELECT CHECK BY LAYER": (1,),
                  "DRC UNSELECT CHECK IF EMPTY": (1,)}
ERC_OUTPUT_EXAMPLES = {"ERC MAXIMUM RESULTS": (1, 2, 3), "ERC MAXIMUM VERTEX": (1, 2), "ERC RESULTS DATABASE": (1,),
                       "LVS EXECUTE ERC": (1,), "DRC SUMMARY REPORT": (1,), "ERC SUMMARY REPORT": (1,),
                       "DRC CELL NAME": (1,), "ERC CELL NAME": (1,),
                       "DRC MAXIMUM RESULTS NAR": (1, 2), "LVS PATHCHK MAXIMUM RESULTS": (1,)}
REPORT_CONTROL_EXAMPLES = {h: (1,) for h in ("DFM SUMMARY REPORT", "LVS REPORT MAXIMUM", "PERC REPORT MAXIMUM",
                                             "PERC REPORT PLACEMENT LIST MAXIMUM")}
ORIGINAL_LAYER_EXAMPLES = {"LAYER": (1, 2, 3), "LAYER MAP": (1, 4)}
LAYOUT_INPUT_EXAMPLES = {"LAYOUT MAGNIFY": (1, 2, 3, 4), "LAYOUT PATH": (1, 2, 3, 4),
                         "LAYOUT PRIMARY": (1,), "LAYOUT SYSTEM": (1, 2, 6, 8)}
PATH_MULTIPLE_EXAMPLES = {"LAYOUT PATH WIDTH MULTIPLE": (1,), "LAYOUT PATH EXTENSION MULTIPLE": (1,)}
DUAL_INPUT_EXAMPLES = {"LAYOUT PLACEMENT MULTIPLE": (1,), "LAYOUT SYSTEM2": (2,), "LAYOUT BUMP2": (2,)}
TOP_CELL_EXAMPLES = {"SOURCE PRIMARY": (1,)}
RUN_CONTROL_EXAMPLES = {head: (1,) for head in (
    "SOURCE PATH", "SOURCE SYSTEM", "LAYOUT RENAME CLONE", "LAYOUT RENAME ICV",
    "LVS ABORT ON SUPPLY ERROR", "LVS ABORT ON SUPPLY SHORT",
)}
VIRTUAL_EXAMPLES = {
    "VIRTUAL CONNECT NAME": tuple(range(1, 9)), "VIRTUAL CONNECT BOX NAME": (1,),
    "VIRTUAL CONNECT REPORT": (1, 2), "VIRTUAL CONNECT REPORT MAXIMUM": (1,),
    "VIRTUAL CONNECT COLON": (1, 2, 3), "VIRTUAL CONNECT BOX COLON": (1, 2, 3),
    "VIRTUAL CONNECT DEPTH": (1,), "VIRTUAL CONNECT SEMICOLON AS COLON": (1,),
    "VIRTUAL CONNECT INCREMENTAL": (2,), "LVS CELL LIST": (1, 2),
}
REPORT_CONTROL_EXAMPLES["LVS REPORT WARNINGS"] = (1, 2, 3, 4, 5)
REPORT_CONTROL_EXAMPLES["LVS REPORT PINSWAPPED"] = (1,)
REPORT_CONTROL_EXAMPLES["MASK SVDB DIRECTORY"] = (1, 2, 3, 4, 5)
DECKS = {
    **VIRTUAL_EXAMPLES,
    **CHECK_EXAMPLES,
    **ERC_OUTPUT_EXAMPLES,
    **REPORT_CONTROL_EXAMPLES,
    **ORIGINAL_LAYER_EXAMPLES,
    **LAYOUT_INPUT_EXAMPLES,
    **PATH_MULTIPLE_EXAMPLES,
    **DUAL_INPUT_EXAMPLES,
    **TOP_CELL_EXAMPLES,
    **RUN_CONTROL_EXAMPLES,
    "AND": (1, 2, 3, 4, 5, 7, 8), "OR": (1,), "COPY": (3, 5, 6, 8),
    "ANGLE": (1, 2, 3, 4, 5), "NOT ANGLE": (1, 2), "DFM COG": (1, 2),
    "DFM ALIGN": (1,), "DFM GROW": (1, 2), "DFM MEASURE": (1, 4, 5, 6, 7, 8), "TDDRC": (1, 2),
    "DFM PROPERTY": tuple(range(1, 20)), "DFM PROPERTY SELECT SECONDARY": tuple(range(1, 10)),
    "DFM TRANSITION": (1, 2, 3, 4),
    "DFM TEXT": (1, 2, 3, 4), "DFM PROPERTY MERGE": (1, 2),
    "DRC AUTOMAP RESULTS DATABASE": (1,), "LAYOUT TEXT FILE": (1,), "LVS REPORT": (1,),
    "PERC CONSTRAINTS PATH": (1,), "PERC LDL PROBE PATH": (2,),
    "PERC PATTERN PATH": (1, 3), "PERC REPORT": (1,), "PERC UPF PATH": (1,),
    "SHIFT": (1, 2), "ROTATE": (1,), "SNAP": (1, 2, 3), "DFM SHIFT EDGE": (1, 2),
    "DEANGLE": (1,), "DFM EXPAND EDGE": (1, 2),
    "EXTENT": (1, 2), "EXTENT DRAWN": (1, 2, 3, 4, 5, 6), "EXTENT CELL": (1, 2),
    "LAYOUT CELL LIST": (1, 2, 3, 4, 5, 6), "LAYOUT PRESERVE CELL LIST": (1,), "PEX PRESERVE CELL LIST": (1,),
    "LAYOUT WINDOW CELL": (1,), "LAYOUT WINDEL CELL": (1,),
    "STAMP": (1,), "DFM DIRECTION": (1, 2, 3, 4, 5),
    "RECTANGLES": (1, 2, 3, 4, 5), "DFM PROPERTY SINGLETON": (1,),
    "DFM PROPERTY NET": (1, 2, 3, 4), "LAYOUT WINDOW LAYER": (1, 2), "LAYOUT WINDEL LAYER": (1, 2, 3),
    "DRAWN ACUTE": (1,), "DRAWN ANGLED": (1,), "DRAWN OFFGRID": (1,), "DRAWN SKEW": (1,),
    "LAYOUT PATH LAYER": (1,), "LAYOUT MULTIGON LAYER": (1,),
    "LAYOUT INPUT EXCEPTION SEVERITY": (1, 2, 3), "LAYOUT INPUT EXCEPTION RDB": (1,),
    "DRC MAGNIFY RESULTS": (4, 5), "DRC CHECK MAP": (1, 2),
    "DRC RESULTS DATABASE": (1, 2, 3, 4, 5), "DRC RESULTS DATABASE LIBNAME": (1,),
    "DRC MAXIMUM RESULTS": (1, 2), "DRC MAXIMUM VERTEX": (1,),
    "INTERNAL": (2,), "EXTERNAL": (1,), "ENCLOSURE": (1, 2),
    "SIZE": (1, 2, 3, 4, 5), "DFM SIZE": (1,), "RESOLUTION": (1,), "GROW": (1,), "SHRINK": (1,), "EXTENTS": (1, 2, 3),
    "WITH WIDTH": (1, 2), "NOT WITH WIDTH": (1,),
    "NOT WITH NEIGHBOR": (1,),
    "HOLES": (1, 2, 3, 4), "DONUT": (1, 2), "NOT AREA": (1,), "VERTEX": (1,),
    "PATH LENGTH": (1, 2),
    "VARIABLE": (3,),  # The other blocks contain an ellipsis, a shell command or incomplete TVF.
    "DRC TOLERANCE LENGTH": (1,), "DRC TOLERANCE COINCIDENT EDGE": (1,), "DRC TOLERANCE WITH EDGE": (1,),
    "RECTANGLE": tuple(range(1, 8)), "NOT RECTANGLE": tuple(range(1, 7)),
    "TRACE PROPERTY": (*range(1, 7), 9, *range(13, 25)),
    "DFM CRITICAL AREA": (1, 3, 4, 5, 6, 7, 8, 9, 10),
    "DFM HISTOGRAM": (1,),
    "DFM COPY": tuple(range(1, 13)),
    "DFM REDUNDANT VIAS": (1,), "DFM REDUNDANT VIAS COUNT": (1, 2),
    "DFM ARRAY REGION": (1, 2, 3), "PATHCHK": (1, 2, 3, 4, 5),
    "DFM DATABASE": (1, 2, 3),
    "DFM ANALYZE": (1, 3, 4, 5),  # Block 2 is a standalone expression fragment.
    "DFM PITCH": (1,),
    "PUSH": (1,),
    "DFM WRAP": (1, 2, 3, 4, 5), "DFM READ": (1, 2),
    "DFM SPEC FILL": (2, 3, 8), "DFM SPEC FILL SHAPE": (1, 3, 4, 5),
    "PEX XACT CONTROL": (1, 2, 4, 6),  # Block 3 is an external control file, not a rule deck.
    "PEX REDUCE PARALLEL MOS": (9,),
    "GROUP": (2, 5),  # Other blocks contain an ellipsis, a malformed quotation, or compiler output.
    "OFFGRID": (1, 2, 3, 4, 6, 7, 8),  # Block 5 supplies only variable declarations.
    "OFFGRID DIRECTIONAL": (1, 2, 3),
    "CONNECT": (2, 3, 4), "SCONNECT": (1,), "DENSITY": (1, 2, 3, 4, 5, 6, 7, 8),
    "DFM DV": (1, 2, 3, 4), "DFM DV ANALYZE": (1,), "DFM DV INTERACT": (1, 2), "DFM DV OVERRIDE": (1, 2),
    "CONVEX EDGE": (1, 2, 3, 4, 5), "DFM DEFAULTS": (1, 2, 3, 4, 5, 6), "DFM PATTERN MATCH REPORT": (1, 2),
    "DFM PATTERN IMPORT": (1, 2), "DFM PATTERN MATCH": (1,), "DFM SPEC PATTERN MATCH LAYER_MAP": (2,),
    "DFM RDB": (1,), "DFM RDB ASCII": (1,), "DFM RDB CSG": (1,), "DFM RDB GDS/OASIS": (1,),
    "DFM SELECT BY NET": (1, 2), "DFM SPEC VIA REDUNDANCY": (1, 2),
    "DFM SPEC VIA REDUNDANCY COUNT": (1, 2, 3, 4), "EXPAND TEXT": (1,),
    "DRC EXECUTE LUP_GROW": (1, 2, 3), "ENCLOSE RECTANGLE": (1,), "EXCLUDE SKEW": (1,), "INTERACT": (1,),
    "INSIDE CELL": (1, 2, 4), "SVRF PROPERTY": (1, 2, 3, 4),
    "LAYER DIRECTORY": (1,), "LAYOUT PRECISION": (1, 2), "LVS REPORT UNITS": (1, 5),
    "NET": (1,), "NOT NET": (1, 2), "NET AREA RATIO PRINT": (1,), "NET INTERACT": (1, 2),
    "NET AREA RATIO": (1, 2, 3, 4, 5, 6), "NET AREA RATIO COUPLED": (1, 2), "DRC MAGNIFY NAR": (1,),
    "PEX THICKNESS EQN": (1,), "PEX THICKNESS NOMINAL": (1,),
    "NOT ENCLOSE RECTANGLE": (1,), "NOT INTERACT": (1,),
    "NOT INSIDE CELL": (1,), "NOT TOUCH": (1,), "OR EDGE": (1,), "PRECISION": (1, 2, 3, 4),
    "TEXT DEPTH": (1,), "WITH EDGE": (1, 2, 3, 4), "WITH TEXT": (1, 4, 5, 6), "NOT WITH TEXT": (1,),
}

# These examples provide their own inputs. Others refer to layers or macros from surrounding prose.
VALIDATE = {
    **VIRTUAL_EXAMPLES, "VIRTUAL CONNECT NAME": tuple(range(1, 8)),  # Block 8 documents forbidden combinations.
    **ERC_OUTPUT_EXAMPLES,
    **REPORT_CONTROL_EXAMPLES,
    **ORIGINAL_LAYER_EXAMPLES,
    **LAYOUT_INPUT_EXAMPLES,
    **PATH_MULTIPLE_EXAMPLES,
    **{k: v for k, v in DUAL_INPUT_EXAMPLES.items() if k != "LAYOUT BUMP2"},
    **TOP_CELL_EXAMPLES,
    **RUN_CONTROL_EXAMPLES,
    **{head: blocks for head, blocks in CHECK_EXAMPLES.items() if not head.endswith("IF EMPTY")},
    "DRC MAXIMUM RESULTS": (1, 2), "DRC MAXIMUM VERTEX": (1,),
    "DRC RESULTS DATABASE": (1, 2, 3, 4), "DRC RESULTS DATABASE LIBNAME": (1,),
    "LAYOUT INPUT EXCEPTION SEVERITY": (1, 2, 3), "LAYOUT INPUT EXCEPTION RDB": (1,), "DRC MAGNIFY RESULTS": (4, 5),
    "DRAWN ACUTE": (1,), "DRAWN ANGLED": (1,), "DRAWN OFFGRID": (1,), "DRAWN SKEW": (1,),
    "LAYOUT PATH LAYER": (1,), "LAYOUT MULTIGON LAYER": (1,),
    "DFM PROPERTY NET": (2,),
    "RECTANGLES": (1, 2, 4),
    "EXTENT": (1, 2), "EXTENT DRAWN": (1, 3, 6), "EXTENT CELL": (1,),
    "LAYOUT CELL LIST": (1, 2, 5), "LAYOUT PRESERVE CELL LIST": (1,), "PEX PRESERVE CELL LIST": (1,),
    "LAYOUT WINDOW CELL": (1,), "LAYOUT WINDEL CELL": (1,),
    "DFM SHIFT EDGE": (2,),
    "RESOLUTION": (1,),
    "VARIABLE": (3,),
    "DRC TOLERANCE LENGTH": (1,), "DRC TOLERANCE COINCIDENT EDGE": (1,), "DRC TOLERANCE WITH EDGE": (1,),
    "DFM PROPERTY": (5, 14, 16),
    "DFM TEXT": (1,), "DFM PROPERTY MERGE": (2,),
    "DRC AUTOMAP RESULTS DATABASE": (1,), "LVS REPORT": (1,), "PERC PATTERN PATH": (1, 3),
    "DFM WRAP": (3, 4, 5), "DFM READ": (1, 2),
    "DFM PITCH": (1,),
    "DFM DATABASE": (1, 2, 3),
    "PATHCHK": (2, 5),
    "AND": (7,),
    "TRACE PROPERTY": (*range(1, 7), 9, 23),
    "DFM GROW": (1,),
    "DFM COPY": (11, 12),
    "DFM DV": (1, 2, 4), "DFM DV ANALYZE": (1,), "DFM DV OVERRIDE": (1,),
    "DFM RDB ASCII": (1,),
    "DFM SELECT BY NET": (1,),
    "DFM PATTERN IMPORT": (1, 2),
    "DFM SPEC VIA REDUNDANCY COUNT": (1, 2, 3, 4), "DRC EXECUTE LUP_GROW": (1,),
    "INTERACT": (1,), "LAYER DIRECTORY": (1,), "LAYOUT PRECISION": (1, 2), "LVS REPORT UNITS": (1, 5),
    "PRECISION": (1, 2, 3, 4), "SVRF PROPERTY": (2, 3),
}


class ExampleBlocks(HTMLParser):
    def __init__(self, *, all_pre=False):
        super().__init__()
        self.all_pre = all_pre
        self.blocks = []
        self.div_depth = 0
        self.in_code = False

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class", "").split()
        if tag == "div" and (self.div_depth or "Examples" in classes):
            self.div_depth += 1
        elif tag == "pre" and (self.all_pre or self.div_depth and "codeblock" in classes):
            self.blocks.append([])
            self.in_code = True

    def handle_endtag(self, tag):
        if tag == "div" and self.div_depth:
            self.div_depth -= 1
        elif tag == "pre":
            self.in_code = False

    def handle_data(self, data):
        if self.in_code:
            self.blocks[-1].append(data)

# These statement families have dedicated AST fields, not Directive arguments.
_TYPED = frozenset({*VIRTUAL_EXAMPLES, *CHECK_EXAMPLES, *ERC_OUTPUT_EXAMPLES, *REPORT_CONTROL_EXAMPLES, *ORIGINAL_LAYER_EXAMPLES, *PATH_MULTIPLE_EXAMPLES, *DUAL_INPUT_EXAMPLES, *TOP_CELL_EXAMPLES, "LAYOUT PATH", "LAYOUT PRIMARY", "LAYOUT MAGNIFY", "LAYOUT PATH2", "LAYOUT PRIMARY2", "CONNECT", "DEVICE", "GROUP", "LAYOUT MULTIGON LAYER", "LAYOUT PATH LAYER",
                   "LAYOUT INPUT EXCEPTION SEVERITY", "LAYOUT INPUT EXCEPTION RDB", "DRC MAGNIFY RESULTS", "DRC CHECK MAP",
                   "DRC RESULTS DATABASE", "DRC RESULTS DATABASE LIBNAME",
                   "DRC MAXIMUM RESULTS", "DRC MAXIMUM VERTEX",
                    "PEX THICKNESS", "TRACE PROPERTY", "VARIABLE"})
_SIMPLE = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+)\Z", re.ASCII)


class WorkedInventory:
    """Identify complete, checkable blocks using the reference, not parser output."""

    def __init__(self, records):
        self.kinds = {title: kind for title, kind, _, _, _ in records}
        self.primary = {title: head for title, _, head, _, _ in records}
        self.heads = {tuple(head.split()) for head in self.primary.values() if head}
        self.open = set()
        self.closed = {}
        for _, kind, head, forms, _ in records:
            if head and (kind != "statement" or forms is None):
                self.open.add(head)
        for _, kind, head, forms, _ in records:
            if head and head not in self.open:
                for form in forms:
                    self.closed[tuple((head+" "+form).split())] = head
        self.generic = {head for _, kind, head, _, _ in records
                        if kind == "statement" and head in self.open and head not in _TYPED}

    def select(self, title, src):
        head = self.primary.get(title)
        if not head:
            return None, ()
        rows = tuple(tuple(line.split()) for raw in src.splitlines()
                     if (line := raw.partition("//")[0].strip()))
        folded = tuple(tuple(w.upper() for w in row) for row in rows)
        if rows and all(row in self.closed for row in folded) and any(self.closed[row] == head for row in folded):
            return "closed", rows
        if head in self.generic and len(rows) == 1 and all(_SIMPLE.fullmatch(v) for v in rows[0]):
            words, prefix = folded[0], tuple(head.split())
            if (len(words) > len(prefix) and words[:len(prefix)] == prefix
                    and not any(words[:i] in self.heads for i in range(len(prefix)+1, len(words)+1))):
                return "positional", rows
        return None, ()


def reference_pages(root, *, titles=None, all_pre=False):
    toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
    for page in dictionary_leaves(toc):
        title = " ".join(page["title"].upper().split())
        if titles is not None and title not in titles:
            continue
        html = ExampleBlocks(all_pre=all_pre)
        html.feed((root / page["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        yield title, ["".join(block).replace("\xa0", " ") for block in html.blocks]


def evidence_counts(pages, inventory, *, by_topic=None):
    totals = dict(topics=0, topics_with_examples=0, example_blocks=0, selected_topics=0, selected_blocks=0)
    groups = {kind: {"topics": 0, "blocks": 0} for kind in ("curated", "closed", "positional")}
    by_kind = {}
    without_examples = {"with_usage": 0, "without_usage": 0, "unindexed": 0}
    usage_by_kind = {"statement": "with_usage", "operation": "with_usage", "reference": "without_usage"}
    for title, blocks in pages:
        totals["topics"] += 1
        totals["topics_with_examples"] += bool(blocks)
        totals["example_blocks"] += len(blocks)
        selected = {}
        for index, src in enumerate(blocks, 1):
            kind, _ = inventory.select(title, src)
            keep = []
            if index in DECKS.get(title, ()):
                keep.append("curated")
            if kind:
                keep.append(kind)
            for k in keep:
                groups[k]["blocks"] += 1
                selected.setdefault(k, []).append(index)
            totals["selected_blocks"] += bool(keep)
        for k in selected:
            groups[k]["topics"] += 1
        totals["selected_topics"] += bool(selected)
        topic_kind = inventory.kinds.get(title, "unindexed")
        stats = by_kind.setdefault(topic_kind, {"with_examples": 0, "selected": 0})
        stats["with_examples"] += bool(blocks)
        stats["selected"] += bool(selected)
        if not blocks:
            without_examples[usage_by_kind.get(topic_kind, "unindexed")] += 1
        if by_topic is not None:
            by_topic[title] = {"available_blocks": len(blocks), "selected_indices": selected}
    return {**totals, "groups": groups, "by_kind": by_kind, "without_examples": without_examples}
