# Python and C corpus benchmark

## Operand Contracts: 2026-12-28

The manual inventory still selects 1,619 of 2,112 whole examples from
668 of 714 topics with marked examples. Python, MSVC and GCC agreed on
all 1,619 trees, node spans, diagnostic codes, severities and locations.
Both native formatters produced equivalent trees on reparse. Of these
examples, 981 validated without diagnostics; the others produced 2,051
diagnostics in total. Many examples depend on surrounding declarations.

The required clean subset increased from 860 to 861. In DFM PROPERTY
example 11, a metric precedes a distance comparison. Both parsers now
attach the comparison to the dimensional operation, not its modifiers.
The test also distinguishes angle filters from distance constraints.

With the companion Python suite configured, run the 24 targeted tests
from the C checkout:

```sh
ctest --preset msvc -R "reference[.]operand-contracts"
ctest --preset gcc -R "reference[.]operand-contracts"
```

These checks cover metric ordering, integer intervals, statement
boundaries, quoted names, numeric ranges, and incompatible options.
All 12 selected CTest groups passed on each compiler. Separately, the
68 local inputs up to 64 KiB produced identical ordered diagnostics
across all three implementations (5,404 total, 28 clean inputs) under
strict validation without include expansion or external classification.
This is a parity check, not an independent correctness score.

## Integer Variables: 2026-12-28

**Regression suites.** Run these from the C checkout with the Python
reference configured:

```sh
ctest --preset msvc -R "reference[.](variable-precision|output-integers)"
ctest --preset gcc -R "reference[.](variable-precision|output-integers)"
```

Python and both native builds passed 37 tests across 26 modules.
The batch cases compare each implementation with expected diagnostic
codes, severities and source ranges, not just with the other parser.

| Group | Tests | Inputs | Clean | With diagnostics |
| --- | ---: | ---: | ---: | ---: |
| `reference.variable-precision` | 23 | 369 | 174 | 195 |
| `reference.output-integers` | 14 | 237 | 86 | 151 |

The suites cover numeric aliases, unary signs, conditional definitions,
quoted names, real-valued fields and recovery after an invalid setting.
They also check that a rejected result count or layer does not create a
second, misleading conflict between output maps.

**Independent decimal checks.** All three implementations matched the
expected outcomes of the 98 direct and indirect inputs described below,
including the 28 previously missed fractions. An expanded local check
used 16 decimal spellings, 15 integer fields and five input forms: a
literal, a variable, an alias, a double negation through variables and
matching declarations on both arms of a conditional. Python's `Decimal`
provided the expected integer classification before parsing. All 1,200
cases matched, including the codes, severities and source ranges for 600
invalid cases. Repeating the five input forms with eight spellings in
20 output and control fields matched all 800 expectations (400 invalid).
A separate check used four pairs of conditional definitions, three
contexts (outside the condition and inside either branch), and both
direct and aliased references across the first 15 fields. All 360 cases
matched, including 150 with expected errors. Formatting and reparsing in
Python preserved the codes. These checks do not establish exact evaluation
of arithmetic expressions.

**Manual examples.** Python and both native builds still agreed on trees,
source spans, diagnostics and native format/reparse checks for all 1,619
selected examples. Of these, 980 validated cleanly, including the 860
required cases. The 668/714 topic inventory is unchanged.

**External files.** Both native builds agreed on ordered diagnostics
for strict parsing and standalone validation across all 205 inputs. As
before, 187 parsed without diagnostics and 51 validated without findings.
For all 153 files up to 2 MiB, Python and both native builds also agreed
on all 7,199 validation diagnostics in order, including code, severity and
source offsets. The remaining 52 files were not part of the three-way
semantic comparison. These checks disabled include expansion and external
classification; they are not a Calibre execution test.

## Integer Controls and Split TVF: 2026-12-28

**Regression suite.** Run `ctest --preset msvc -R "reference[.](integer-controls|source-boundaries)"`
or use the `gcc` preset with the Python reference configured. Both builds
passed both groups. The 67 integer-control tests include 1,990 batch
checks: 570 clean and 1,420 with 2,304 expected diagnostics. These cover
precision ratios, layout settings, text types, DRC limits, sizing, PEX and
warning counts. They also check that malformed groups and trailing signs
do not hide the next directive.

**Split TVF experiment.** In 576 local trials, adjacent literal bodies
were separated by Tcl whitespace, comments or command separators. The
cases included block comments, protected regions, bracketed payloads and
numeric fields. Each Python body matched a direct parse of the same SVRF
joined with newlines. Both native builds matched Python on trees, offsets
and validation diagnostics. This does not test Tcl execution.

Two larger synthetic scripts checked source locations separately:

- 6,000 fragments alternating block comments, empty bodies and layer
  declarations produced the expected 1,200 declarations, with identical
  offsets in Python, MSVC and GCC. Python reproduced the wrapper verbatim.
- 840 fragments interleaved 120 readable protected regions with 120 opaque
  ones. All three runs located each of the 120 deliberate undefined
  references in the original script and reported one additional diagnostic
  about possible definitions hidden in opaque content.

**Before the integer-variable fix.** A separate decimal check compared seven spellings
in four DRC limits and three precision ratios, directly and through a
single `VARIABLE`. All 49 direct inputs met the expected integer check.
In 28 of 49 indirect inputs all three runs accepted a fraction rounded to
an integer during variable evaluation. For example, compare
`PRECISION 1.00000000000000001 2` with `VARIABLE Quota 1.00000000000000001`
followed by `PRECISION Quota 2`. Cross-parser agreement alone does not
detect this loss of precision.

**Reference and external inputs.** All 1,619 selected manual examples
matched across the two native builds and Python on trees, spans, diagnostics
and format/reparse checks. Of these, 980 validated cleanly, including all
860 required cases. The synthetic checks do not change the 668/714 topic
inventory.

On all 205 external files, Python and both native builds agreed on strict
parse outcomes. Strict parsing was clean for 187; 16 stopped at dynamic Tcl
and two reported unterminated property blocks. For all 18 exceptions,
Python's first strict error position matched the native start offset.
Python recovery diagnostics also matched the native codes and ranges.
Both native builds agreed on ordered diagnostic codes, severities and
offsets for parsing and standalone validation across the corpus.
Standalone semantic validation without includes or external classification
was clean for 51. A separate Python integration probe passed all three
assertions on seven of eight small files. A comment-only file parsed without
warnings but could not satisfy the nonempty-tree or statement-ratio checks.

## Integer Fields and Intervals: 2026-12-27

**Regression suite.** Run `ctest --preset msvc -R reference.integer-fields`
or the equivalent `gcc` preset in the C checkout with the Python reference
configured. Both builds passed all 53 tests. Their batch checks compare
1,075 inputs with expected results: 361 clean and 714 with a total of
978 diagnostics. Cases cover numeric layer IDs, counts, grid resolution,
signed line continuations, malformed groups and recovery at the next
directive. The tests use synthetic data and need no external rule files.

**Independent boundary checks.** These additional local experiments
used expected values computed before parsing, not one parser as the
reference for the other. Python, MSVC and GCC agreed on every outcome,
including diagnostic severity and source offsets.

| Experiment | Inputs | Clean | With findings |
| --- | ---: | ---: | ---: |
| 90 decimal spellings across 19 integer fields | 1,710 | 750 | 960 |
| Large count intervals for VERTEX, WITH NEIGHBOR and WITH EDGE | 900 | 420 | 480 |

The decimal check used exact decimal arithmetic and each field's legal
range. The interval check used integer comparisons around `2^53`, `10^17`,
`2^64`, `10^55` and `10^308`. For each magnitude it tested equal endpoints
and adjacent pairs in both directions, three combinations of open and
closed bounds, two numeric spellings and both input orders.

**Manual examples.** All 1,619 selected examples matched on AST, source
ranges, diagnostics and native formatting followed by reparsing. Of the
980 that validated cleanly, 860 were required to do so. Synthetic tests
do not increase the manual inventory of 668 out of 714 example-bearing
topics.

**External files.** Both native builds produced the same ordered diagnostic
codes, severities and offsets for all 205 files. Strict parsing was clean
for 187 files. The other 18 reported opaque Tcl (16) or unterminated
property blocks (2). Separately, strict validation with include expansion
and external classification disabled was clean for 51 files. This is a
standalone semantic check, not a measure of parsing accuracy.

## Macro Connectivity and PEX Fields: 2026-12-27

**Extraction.** Python, MSVC and GCC previously missed connectivity
dependencies when a macro exported a derived layer. A direct assignment
and a macro output now agree for net-dependent extraction, device seed
outputs and derived ATTACH sources. The check follows private assignments
without exposing their names to other calls.

For 512 generated contact-priority checks, two SCONNECT contacts used
independently chosen COPY depths and original layers. The two definitions
were guarded by either the same flag or independent flags. Enumerating
the four flag combinations predicted 20 definite conflicts, 264 possible
conflicts and 228 clean cases. All three implementations matched the
expected codes, severities and operand ranges.

**Literal fields.** A separate matrix applied 90 decimal spellings to
six integer fields: PEX exception severity, line-wrap count, LEF/DEF
warning limit, two netlist layer mappings and DFM SHIFT input. Exact
decimal arithmetic and field bounds predicted 200 valid and 340 invalid
cases. Both native builds and Python matched all 540 outcomes, including
the error ranges. An invalid severity cannot suppress or downgrade a
required-model-layer diagnostic.

**Coverage.** Sixteen PEX modules now have additional cross-parser
tests for field ownership, option keywords, compact paths, malformed
input and recovery. These are synthetic tests, not additional standalone
examples from the [manual inventory](#validation-and-topic-contracts-2026-12-27).

## Macro Output Layers and DFM: 2026-12-27

**Macro bindings.** A survey of 205 inputs identified 3,307 visible
output-producing calls in 48 files. In two of those files, the Python
symbol table recorded 57 and 63 output assignments across 10 and 28
caller scopes, respectively. For those two files Python, MSVC and GCC
agreed on all 2,080 and 10,259 strict diagnostics by code, severity and
source offsets. Includes and companion-file classification were off.
The counts include unresolved inputs; this was not a clean-validation
test or a comparison with Calibre.

In a separate full-corpus run the two C builds agreed on ordered
diagnostics for all 205 files. Strict parsing was clean for 187;
16 had opaque Tcl and two had an unterminated property block.
Strict validation in isolation was clean for 51 files. Neither build
reported a derived-layer cycle. The full-corpus run preceded the
standalone macro-fragment and cell-name formatting corrections.

**Independent expectations.** In 192 three-layer decks, each edge
was selected by a preprocessor condition. Calls used a direct output,
a private intermediate or a forwarding macro. Enumerating the four
possible flag configurations for each deck predicted 84 decks with
a reachable cycle and 108 without one. All three implementations
matched the expected diagnostics and operand offsets.

**Reference checks.** Both native builds matched Python on the trees,
node ranges, formatting round trips and 2,052 diagnostic locations
for all 1,619 selected examples. Of those, 980 validated cleanly,
including all 860 required clean examples. The changes improve checks
within the existing [manual inventory](#validation-and-topic-contracts-2026-12-27);
they do not add new covered topics. Both builds passed 15 selected
CTest suites. The new regression cases cover 12 DFM operations,
including malformed fields, qualified operands and statement recovery.

## Derived Layers and PERC Selections: 2026-12-27

**Real inputs.** The first cycle check found apparent self-references
in two decks. Both came from a following `OUTSIDE EDGE` operation
parsed as part of an assignment. After correcting the statement
boundary, both decks had 1,074 rule checks each and no cycle
diagnostics. Python, MSVC and GCC agreed on their full trees,
node ranges and remaining strict diagnostics (18 and 28 respectively).

The two native builds agreed on the ordered diagnostic codes,
severities and offsets for all 205 files. Strict parsing was clean
on 187 files. Sixteen had opaque Tcl and two had an unterminated
property block. With include expansion and external classification
disabled, 51 files validated cleanly and no assignment cycles were
reported. This is not a comparison against Calibre execution.

**Independent expectations.** A generated set of 512 decks used
four assignments, each with two alternatives controlled by one of
three flags. Enumerating all eight configurations per deck identified
which reference sites could participate in a cycle. All three
implementations matched the expected codes and offsets, including
the 11 decks with no possible cycle. The committed tests also check
a 1,501-assignment loop, rule-local definitions and shared tails.

For 324 additional `INSIDE EDGE` and `OUTSIDE EDGE` cases, the
expected assignment and operation spans stayed separate. The matrix
varied the preceding expression, line endings, comments, wrapped
keywords, numeric, qualified and quoted layer names, a keyword-like
layer name and a parenthesized operand. Both C trees matched Python
in every case, with no validation diagnostics.

**Regression.** Of 4,234 discovered tests, 4,228 passed in the full
Python run and one additional keyword-operand regression passed in
the focused rerun. The two native-only tests passed on both builds.
The three sample-only checks passed on seven of the eight smallest
files. The remaining file was comment-only and failed the two
nonempty-deck expectations described below. The focused native
checks also cover PERC selection and group membership, BOX and
SPICE boundaries, and PEX cell selectors.

The [manual inventory](#validation-and-topic-contracts-2026-12-27)
still covers 1,619 whole examples from 668 topics. The builds agreed
with Python on all selected trees, ranges, round trips and 2,052
diagnostic locations. Of these examples, 980 validated cleanly
without surrounding context, including all 860 required clean cases.

## Layer References and Includes: 2026-12-27

**Scope checks.** Python and both C builds (MSVC and GCC) matched
expected strict diagnostic codes and offsets on 1,890 cases combining
rule groups, forward declarations, conditional branches and layer
uses. These covered `COPY`, `AND`, both connectivity statements with
and without `BY`, and `LAYOUT WINDOW LAYER`. The 42 cases with an
undeclared, unquoted qualified operand check compatibility with
external names, not evidence that the layer exists.

In a separate 100 cases a layer was local to a different rule or
macro. Python missed 24 local-scope diagnostics for qualified names
before the fix. All three runs now report the expected diagnostic
at the use site in all 100 cases.

**Includes.** Regression cases cover repeated includes after returning
to the parent, cycles through aliases, invalid filenames and source
ranges. Python can detect hard links when the filesystem supplies a
stable file identity. The portable C reader uses normalized paths;
identifying hard links requires a custom reader that returns the
same identity for aliases.

**Real inputs.** Of 205 files, 182 contained lines starting with
the selected connectivity, rule group, check selection, resolution,
supply, short-equivalence or extraction controls. All 5,140 distinct
matched lines (60,608 occurrences) parsed in isolation. Of these,
4,829 distinct lines started with `CONNECT`. Python, MSVC and GCC
agreed on tree structure, source offsets, strict diagnostics and
format round trips. Only 251 distinct lines (1,634 occurrences)
validated without diagnostics outside their decks. These are physical
lines, not necessarily complete statements or standalone inputs.

The three integration checks passed on seven of the eight smallest
files. The eighth contained only line comments and whitespace. It
parsed without warnings but failed the nonempty-tree and minimum
SVRF-node-ratio assertions. Strict validation in all three builds
reported `validation.no_statements` at offset zero. No files were
excluded by extension.

**Regression.** The Python suite discovered 4,151 tests. Of these,
4,146 passed directly. The other five require external inputs: the
three sample checks above and two native diagnostic checks, which
passed with both compilers. Both C builds passed the 15 focused
CTest groups. The differential tests matched Python on 13,722
trees, strict parse outcomes, validation code and severity counts,
and dialect profiles. All 12,852 clean inputs passed native format
and reparse. The 6,624 selected diagnostic ranges and five fatal
lexical cases also matched.

The [manual example inventory](#validation-and-topic-contracts-2026-12-27)
is unchanged: 1,619 of 2,112 whole examples (76.7%) covering 668
of 714 example-bearing topics (93.6%). Additional generated cases
and isolated lines do not increase these counts.

## Validation and Topic Contracts: 2026-12-27

**Manual evidence.** The selection includes one additional standalone
setup block from `DFM SPEC PATTERN MATCH LAYER_MAP`. It does not exercise
the map itself. This brings the total to 1,619 of 2,112 marked blocks
(76.7%) in 668 of 714 topics with examples (93.6%). Of the 1,520
curated blocks, 860 must validate without diagnostics. Python, MSVC
and GCC agreed on the 1,619 trees, node ranges, format round trips
and 2,052 diagnostic locations. Of the entire selection, 980 blocks
validated cleanly in isolation.

For the other 46 topics with marked examples, the tests supply one
constructed case per topic. Their 79 original blocks include 29 reports
or outputs and 23 netlists or scripts. Those 52 must not validate as
standalone decks. Another 18 have explicit omissions, four conflict
with the usage syntax, three use non-SVRF comment notation and two
use typographic quotes. None of these 79 blocks or the 46 constructed
cases count toward the whole-example total.

**Real inputs.** The first check extracted 285 lines from 143 files:
140 DISCONNECT, 68 POLYGON, 58 DRC RESULTS DATABASE PRECISION and
19 LVS REPORT OPTION. All seven distinct lines parsed, and 77 of
the 285 occurrences validated cleanly without surrounding context.

A second check selected all distinct TRACE PROPERTY (1,225),
ERC PATHCHK (6), VIRTUAL CONNECT (6), UNIT (4) and PERC REPORT (4)
lines. For LAYER MAP, 256 evenly spaced indices were taken from
40,584 sorted distinct lines, including the first and last.
All 1,501 selected lines, representing 11,622 occurrences, parsed
and validated cleanly in isolation. For both checks Python, MSVC and
GCC agreed on trees, node offsets, validation diagnostics and format
round trips. Isolated lines do not establish full-deck correctness.

On 205 complete files, MSVC and GCC reported identical ordered
diagnostic codes, severities and offsets. Strict parsing was clean on
187 files; 16 contained opaque Tcl and two had an unterminated property
block. With includes and external classification disabled, 51 files
validated without diagnostics. This is not a comparison with Calibre.

**Regression.** The five Python shards discovered 4,086 tests.
4,081 passed directly and the other five passed separately with a
real sample or a native executable. Both compilers passed the two
native-only cases. Each final C build passed 21 selected CTest groups.
The separate public-input comparison collected cases without enabling
native-only Python tests. Both builds matched Python on 13,607 trees,
strict parse outcomes, validation code and severity counts, and dialect
profiles. All 12,741 clean inputs passed native format/reparse, 6,604
selected diagnostic ranges matched and five fatal lexical cases agreed
on status and location.

**Validation cost.** A synthetic root included 60 files from one
directory. Each had 16 rule checks alternating between a symbol in
a sibling file and an absent symbol. With classification on, 480
references had companion evidence and 480 were external candidates.
With it off, Python reported 960 undefined references. The counts
were unchanged. Instrumenting Python showed 60 reads of the sibling
before and one after, and 64 versus two walks of the program tree.

| Strict validation, median elapsed time | Before | After |
| --- | ---: | ---: |
| Python API, classification on | 4,363.0 ms | 384.6 ms |
| Python API, classification off | 987.9 ms | 356.2 ms |
| MSVC CLI, one explicit companion | 176.3 ms | 36.3 ms |
| GCC CLI, one explicit companion | 261.9 ms | 90.5 ms |

Python timings use three runs after warm-up with 2,000 comment lines
in the sibling. Native timings include process startup and use five
runs after warm-up with 20,000 comment lines to make repeated reads
measurable. These are development snapshots of a repeated-reference
workload, not comparable Python versus C throughput measurements or
predictions for arbitrary decks.

## Property Programs and PEX: 2026-12-27

**Property programs.** A 648-input matrix combined adjacent and nested
conditional headers, empty programs, assignments, comments, LF and CRLF,
and present or missing closers. Python, MSVC and GCC agreed on trees,
node ranges and diagnostics. The 324 closed programs also passed Python
format/reparse. Each missing closer produced one diagnostic at the
macro boundary. An already closed empty program kept its empty body.

**Command boundaries.** Both native builds matched Python in strict
and tolerant modes on 1,662 prefix checks and 1,056 additional cases
with parenthesized or qualified operations. Of the additional cases,
1,016 reported only a missing argument on the candidate prefix.
In 40 cases a word in that prefix could itself start an operation,
so the comparison checks consistency, not an independent grammar oracle.

**Manual evidence.** Eleven more complete blocks bring the selection
to 1,618 of 2,112 (76.6%) in 668 of 714 topics with examples (93.6%).
Ten are setup blocks, including a precedence example with four wildcard
XCELL selectors. The other is a process corner example. All three
implementations matched on trees, node ranges, format/reparse and
2,052 diagnostic locations. All 859 required clean examples passed;
979 of the full selection validated cleanly in isolation.

**Real inputs.** Six command families accounted for 2,641 lines in
25 files. All 1,239 distinct lines parsed in isolation and matched on
trees, node ranges, format/reparse and validation diagnostics. Of
the 2,641 occurrences, 143 validated cleanly, 2,458 lacked connection
context for ATTACH targets, and 39 had undefined references. One
TEXT PRINT MAXIMUM value also failed validation in the original file.

MSVC and GCC agreed on ordered diagnostics across all 205 complete
files. Strict parsing was clean for 187 files. Sixteen contain dynamic
Tcl, and the other two are identical inputs with two visible property
openers and only one closer. With include expansion and external
classification disabled, 51 files validated cleanly. These comparisons
do not establish equivalence to Calibre.

**Regression.** The Python shards passed 3,969 tests; all five gated
tests passed separately with real inputs or native executables.
Both native builds passed all 16 selected CTest groups on the final run.
Each matched Python on 13,722 trees, strict parse outcomes, validation
code and severity multisets, and dialect profiles. All 12,852 clean
inputs round-tripped; all 6,624 checked diagnostic ranges matched.

## Command Prefixes and Inputs: 2026-12-27

**Command boundaries.** Recovery covers 88 incomplete prefixes under
DRC, ERC, LAYOUT and SOURCE. These are not additional legal commands.
Both native builds matched Python on 1,662 unambiguous cases in each
of strict and tolerant modes. In 18 other combinations the next word
completed a legal command, so the missing-command assertion did not
apply. All 3,668 strict probes of 262 typed commands also matched.

**Manual evidence.** Five more complete setup examples bring the
selection to 1,607 of 2,112 blocks (76.1%). The topic count remains
668 of 714 topics with examples (93.6%). Python, MSVC and GCC agreed
on trees, node ranges, format/reparse and 2,047 diagnostic locations.
All 851 required clean examples passed; 971 of the full selection
validated cleanly in isolation. These figures measure example coverage,
not the fraction of the grammar implemented.

**Real inputs.** Six command families accounted for 547 lines across
153 files. All 54 distinct lines parsed and round-tripped in isolation,
with matching trees and validation diagnostics across implementations.
Of the 547 occurrences, 377 validated cleanly. The remaining 151 LAYOUT
BASE LAYER and 19 SOURCE SYSTEM occurrences lacked layer declarations
or a source path when extracted from their original context.

Across 205 complete files, MSVC and GCC agreed on ordered strict
diagnostics. Parsing was clean for 187 files. Sixteen reported opaque
Tcl and two reported unterminated property blocks. With includes and
external classification disabled, 51 files validated cleanly. These
checks do not establish equivalence to Calibre.

**Regression.** Of 3,918 Python tests, 3,913 passed in the main run
and five passed separately with real inputs or native executables.
Both C builds passed 16 of 17 selected CTest groups on the first run.
The 13,720-input comparison matched on trees, strict parse outcomes,
validation codes and severities, and dialect profiles. All 12,850
clean inputs round-tripped and all 6,624 checked diagnostic ranges
matched. After a fix for line-wrapped qualified names, the failing
command-prefix group and five control groups passed on both builds.

## SPICE and Configuration Checks: 2026-12-27

**Command boundaries.** The reference describes 22 LVS SPICE topics.
The dictionary recognizes 23 heads, including the plural EXCLUDE CELLS
form. The closed-choice suite checks 16 heads and 36 legal combinations.
Negative tests cover 29 incomplete prefixes and 23 spellings missing
SPICE. None of these recovery spellings count as commands. A separate
276-case matrix checks each final word as an assignment or rule name
with plain, qualified and line-wrapped spellings. Both native builds
matched Python on the matrix and on the 3,668 typed-command probes.

**Real inputs.** Of 205 files, 21 contained 60 lines beginning with
LVS SPICE. The 12 distinct lines covered five commands. Each distinct
line passed strict validation, AST comparison and format/reparse in
isolation. On the 21 complete files, both native builds agreed with
Python on diagnostic codes, severities and offsets in strict and
tolerant modes. No diagnostic began on one of the 60 lines. Four of
the 21 files validated cleanly as standalone inputs in both modes.

Across all 205 files, MSVC and GCC agreed on ordered strict diagnostics.
Parsing was clean for 187 files; 16 reported opaque Tcl and two
reported unterminated property blocks. Validation without includes
or external classification was clean for 51. These checks do not
execute Tcl or establish equivalence to Calibre.

**Manual evidence.** The selection remains 1,602 of 2,112 complete
example blocks (75.9%) in 668 of 714 topics with examples (93.6%).
All three implementations agreed on ASTs, node ranges, format/reparse
and 2,030 diagnostic locations. All 849 required clean examples passed;
969 of the full selection validated cleanly in isolation. Reviewing
51 unselected blocks from 27 LVS and PERC topics found no additional
complete standalone SVRF examples. This is example coverage, not a
percentage of grammar or semantic rules implemented.

**Regression.** The Python run passed 3,831 tests. The other five
passed separately with native executables or a real input. Both C
builds passed 19 selected CTest groups, including the 13,720-input
comparison. After the final wrapped-name fix, both builds passed all
six rerun groups, including the updated matrix and manual selection.

## Precision and Statement Boundaries: 2026-12-27

**Reference evidence.** The selection remains **1,602 of 2,112 whole
examples (75.9%) in 668 of 714 topics with examples (93.6%)**.
The second LVS COMPARE CASE STRICT listing deliberately combines
strict case-sensitive comparison with two incompatible input settings.
It remains in the parsing and round-trip suite. A dedicated negative
test requires the exact diagnostic and source range in both modes.
This leaves 849 required clean examples, all passing. Of the whole
selection, 969 validated cleanly in isolation. Python, MSVC and GCC
agreed on all 1,602 ASTs, node ranges, native format/reparse results
and 2,030 diagnostic locations.

**Targeted checks.** Both native implementations matched Python on
3,668 boundary cases (262 typed command heads and 14 endings). Window
coordinates are tested with synthetic rectangles, polygons, signed
variables and adjacent statements; no complete coordinate listing
was available for those forms. The TVF tests exercise split function
bodies, reader calls, source positions and the cutoff before dynamic
Tcl. The tests do not execute Tcl or perform geometry extraction.

**Real inputs.** Of 205 files, 149 contained a line beginning with
a precision declaration: 149 PRECISION, 145 LAYOUT PRECISION and
58 DRC RESULTS DATABASE PRECISION lines. Each of the 13 distinct
lines passed strict parsing, validation and format/reparse checks
on all three implementations in isolation. Eight full files, selected
by taking the smallest file for each distinct line and deduplicating,
covered all 13 forms. Both C builds matched Python in strict and
tolerant validation on those files, including severity and offsets.
No diagnostic started on any of their 16 precision declarations.

MSVC and GCC agreed on the ordered strict diagnostics for all
205 files. Neither build reported a diagnostic starting on any of
the 352 precision declaration lines. Strict parsing was clean for 187 files. Sixteen reported
opaque Tcl and two reported unterminated property blocks. With
includes and external classification disabled, 51 files validated
without diagnostics. Agreement between implementations does not
prove equivalence to Calibre.

**Regression.** The Python suite covered 3,752 tests, including
five environment-dependent tests rerun separately. Both C builds
passed the 15 selected CTest groups across the initial and follow-up
runs. The native assertions caught an ordering regression: variable
precollection now computes values silently and reports errors at
the original validation point. The extended comparison matched
13,720 trees, strict parse outcomes, diagnostic codes and severities,
and dialect profiles. All 12,850 clean inputs survived formatting
and reparsing. All 6,624 checked diagnostic ranges agreed.

## Netlist Outputs and Single Settings: 2026-12-27

Nine PEX NETLIST and four PEX REPORT subcommands now have their
own directive heads and typed arguments. The selection grew by 18
complete setup examples, not 18 new topics. Sixteen netlist examples
previously checked as positional fields now have dedicated checks.

**Manual coverage.** The suite selects **1,602/2,112 whole examples
(75.9%) from 668/714 topics with examples (93.6%)**. Of the 510
unselected blocks, 79 belong to 46 topics without a selected block.
There are 1,503 curated blocks from 590 topics, 107 closed-choice
blocks from 90 topics and 20 positional blocks from 19 topics.
Nine closed-choice and 19 positional blocks overlap the curated set.
Counts measure test evidence, not grammar completeness.

All 850 required standalone examples passed strict validation.
Across the entire selection, 970 validated cleanly in isolation.
Python, MSVC and GCC agreed on all 1,602 trees, node offsets,
format/reparse checks and 2,029 diagnostics, including their ranges.
The other examples may depend on declarations outside the block.

**Boundary and duplicate checks.** Strict diagnostics matched for
260 typed directive heads with 14 endings and a following assignment
(3,640 cases). An additional 630 cases covered 61 settings restricted
to one declaration per active configuration. These included identical
and conflicting values, exclusive branches, complete branch coverage
and possible duplicates. Both native builds matched Python on codes,
severity and offsets in both tolerant and strict validation. Strict
validation now promotes possible duplicates to errors in C, as it
does in Python.

**Real inputs.** A scan of 205 files found 54 PEX NETLIST and 38
PEX REPORT line starts in 19 files. None used the 13 new subcommands,
so this checks the parent commands and their statement boundaries,
not real-world use of the new forms. All three implementations agreed
on strict and tolerant diagnostic codes, severities and offsets for
these 19 files. No diagnostics started on the 92 matched lines.

The two native builds agreed on strict parse and validation diagnostics
for all 205 files. Strict parsing was clean for 187 files; 16 reported
opaque Tcl and two reported unterminated property blocks. With include
expansion and external classification disabled, 51 files passed strict
validation without diagnostics. This is a compiler comparison, not a
comparison with Calibre.

**Regression.** The Python suite covered 3,620 tests, including five
environment-dependent cases rerun separately. Both C builds passed
the 12 selected CTest groups after rerunning the affected checks.
Each matched Python on 13,720 trees, strict parse outcomes, validation
codes and severities, and dialect profiles. Native formatting and
reparsing preserved all 12,850 clean inputs. All 6,624 checked
diagnostic ranges matched.

## Extraction and Rule Controls: 2026-12-27

Twelve more directive heads have typed operands. The inventory
selects **1,584/2,112 whole examples (75.0%) in 668/714 topics with
examples (93.6%)**. Of 528 unselected blocks, 79 belong to the
46 topics with no selected example. These counts measure test
evidence, not the percentage of syntax implemented.

There are 1,469 curated examples from 579 topics, 107 closed choices
from 90 topics and 36 positional examples from 28 topics. Nine
closed choices and 19 positional checks overlap the curated set.
Thirteen positional examples moved to dedicated tests, three of
which were already curated. The two new whole examples are device
declarations supporting PEX REDUCE PARALLEL MOS, not two additional
commands.

**Manual and synthetic checks.** All 827 required standalone examples
validated cleanly. Of the full selection, 963 were clean in isolation.
Python, MSVC and GCC agreed on all 1,584 trees, node offsets,
format/reparse checks and 1,993 diagnostic locations. The tests
check missing layer references at the individual operands rather
than accepting undeclared names. Strict diagnostic comparisons
matched for 247 typed directive heads with 14 different endings
and a following assignment (3,458 cases). Grouped arithmetic now
continues past the closing parenthesis in C, including magnification
and coupling report fields.

**Real inputs.** A scan of 205 files found 72 ERC PATHCHK and two
PERC NETLIST line starts in 21 files. The seven distinct lines
parsed and validated cleanly in isolation on all three implementations.
Testing full files exposed a boundary error missed by isolated lines:
LAYOUT at the end of PERC NETLIST was joined to the following TEXT
DEPTH command. The corrected parsers agree on the diagnostic codes,
severities and offsets for the 21 files in strict and tolerant validation.
No diagnostics start on the 74 matched lines.

MSVC and GCC agreed on the ordered strict diagnostics for all 205
files, with 187 clean parses, 16 opaque Tcl inputs and two unterminated
property blocks. With includes and external classification disabled,
51 files passed strict validation without diagnostics. The full corpus
comparison was between the two native builds, not a full Python run.

**Regression.** The Python suite covered 3,518 tests, including five
environment-dependent cases rerun separately. MSVC and GCC each passed
all ten selected CTest groups. Both matched Python on 13,720 trees,
strict parse outcomes, diagnostic codes and severities, and dialect
profiles. All 12,850 clean inputs survived native formatting and
reparsing. The 6,624 checked diagnostic ranges matched after excluding
surrounding newlines from the spans of opaque operation clauses.

## Input and Grid Settings: 2026-12-27

Twenty directive heads now use typed fields instead of generic
positional arguments. These cover grid settings, input flags and
exclusions, unit scales, DRC measurement magnification, DRC NAR RDB
and ERC TVF. The longer FLAG NONSIMPLE PATH remains a closed choice.
The inventory still selects **1,582/2,112 whole examples (74.9%) in
668/714 example-bearing topics (93.6%)**. Seventeen formerly
positional examples and one closed-choice example gained dedicated
fixtures. A further positional example already had a fixture.
The 1,457 curated examples from 575 topics overlap nine of the 107
closed choices and 22 of the 49 positional examples.

**Manual and synthetic checks.** All 818 required standalone examples
validated cleanly. In total 965 examples were clean in isolation.
The four layer exclusion examples now report eight missing layer
references at their individual operands. Supplying the declarations
clears these diagnostics. The ERC TVF listing still warns about an
opaque script. Python, MSVC and GCC agreed on trees, node offsets,
format/reparse and 1,956 diagnostic locations across all 1,582 examples.
Strict validation also matched on 235 typed directive heads with 14
endings and a following assignment (3,290 cases).

**Real inputs.** A scan of 205 files found 537 matching line starts in
150 files, including the longer FLAG NONSIMPLE PATH form. Python and
both C builds agreed on trees, positions, diagnostics and format/reparse
for all 19 distinct lines in isolation. Sixteen were clean without
surrounding declarations. In tolerant validation of the 150 complete
files, MSVC reported no diagnostics starting on those lines. The total
diagnostic count before and after the change was the same.

MSVC and GCC also agreed on the ordered strict diagnostic lists for
all 205 files. Of these, 187 had no parse diagnostics, 16 contained
opaque Tcl and two had unterminated property blocks. With includes and
external classification disabled, 51 passed strict validation without
diagnostics. This full-file comparison was between the two native
builds, not a full Python corpus run. Parallel tests are not timings.

## LVS Controls and Device Layers: 2026-12-27

The inventory selects **1,582/2,112 whole examples (74.9%) in 668/714
example-bearing topics (93.6%)**. There are 530 unselected examples,
including 79 across the 46 topics with no selected whole example.
The inventory combines 1,439 curated examples from 562 topics, 107
closed-choice checks from 90 topics and 67 positional checks from
47 topics. Eight closed and 23 positional checks overlap the curated
suite. Seven positional checks moved to typed fixtures, two of which
were already curated.

The two newly selected blocks are device declarations from
`LVS SHOW SEED PROMOTIONS` and `LVS NETLIST COMMENT CODED PROPERTIES`.
The tests check the device and its surrounding statements, not an
execution of the two switches. Both blocks lack layer declarations.
Their expected diagnostics are checked on the original input, then
validation is repeated with the missing declarations supplied.

**Manual and synthetic checks.** All 803 required standalone examples
validated cleanly. Of the full selection, 969 were clean in isolation.
Python, MSVC and GCC agreed on 1,582 trees, node offsets, validation
results including 1,948 diagnostic locations, and format/reparse
checks. A separate differential test combined 215 typed directive
heads with 14 endings and a subsequent assignment. All 3,010 strict
diagnostic comparisons matched. Focused tests independently verify
operand sites, conditional references and malformed-input recovery.

**Real inputs.** A line-start scan found 159 occurrences in 19 files:
118 soft checks, 38 supply name declarations and three multiplier
declarations. On these 19 complete files both native builds matched
Python's diagnostic codes, severities and offsets in strict and
tolerant validation. No diagnostics started on the matched lines.
Strict validation stops at opaque Tcl in 16 of these files, so the
tolerant pass is important. These checks do not cover the other six
LVS forms on real files.

Across all 205 files both native builds agreed on ordered diagnostics
in strict parsing and validation. Parsing was clean on 187 files;
16 reported opaque Tcl and two reported unterminated property blocks.
With includes and external classification disabled, 51 passed strict
validation without diagnostics. Neither count changed. The 205-file
comparison did not run Python on the entire corpus.

**Regression.** The five Python test groups covered 3,391 tests,
including five environment-dependent cases that passed separately.
Both C builds passed all 11 selected CTest groups after the affected
test fixtures were updated and rerun. All 13,720 inputs matched on
trees, strict parse outcomes, validation code and severity counts,
and dialect profiles. All 12,850 clean inputs passed native format
and reparse checks. The builds matched Python on 6,618 selected
diagnostic ranges and all five fatal lexical error locations and
statuses. Parallel runs were not used to estimate throughput.

## Layout Shapes and Supplies: 2026-12-27

The inventory selects **1,580/2,112 whole examples (74.8%) in 666/714
example-bearing topics (93.3%)**. Of the 532 unselected blocks, 83
belong to the 48 topics with no selected example. The 1,432 curated
blocks from 557 topics overlap eight of 107 closed-choice checks and
25 of 74 positional checks. The net gain is eight whole examples, not
the 24 added to the curated suite. The other 16 already had positional
checks. The previously curated layout polygon no longer needs a
positional check.

All 799 required standalone examples validated without diagnostics.
Two former standalone cases now check missing context instead: an
undeclared original layer in a layout polygon and a source supply
without a source path and primary cell. Both tests verify clean
validation when supplied with that context. Across the entire
selection, 970 examples were clean in isolation. Both C builds
matched Python on all 1,580 syntax trees, node offsets, diagnostic
codes, severities, locations and formatting round trips, including
1,789 diagnostic locations.

**Geometry.** A separate matrix checks each of the 24 permutations
of a square's vertices for both polygon commands. Eight orders follow
the perimeter; the other 16 must report an intersection. Further
checks cover concavity, explicit closure, collinearity, rectangle
order, variable coordinates, layer origin and text placement. These
are static checks, not an evaluation of the layout database. Unknown
values and inconclusive geometric predicates are not proof of a
malformed polygon.

**Focused real inputs.** A line-start scan found 68 variable-based
polygon statements and 16 fin-layer statements in 84 files. On those
statement ranges the older native build produced 68 generic limited
support notices. Both updated builds produced no diagnostics there
when validating the containing files. All 84 isolated statements
matched Python on trees, offsets, diagnostics and formatting. They
depend on declarations elsewhere in the files. This is not a full
Python corpus run. The scan found no standalone coordinate-bearing
`TEXT` statements; longer text commands are not evidence for that form.

**Statement boundaries.** Each of 205 typed directive heads was
combined with 14 endings and a following assignment. Python, MSVC
and GCC agreed on strict diagnostic codes, severities and offsets
for all 2,870 inputs. This is a differential check, not an independent
syntax oracle. Separate tests check the recovered assignments and
rule blocks after incomplete DFM controls, as well as compact names
and detached qualifiers following `DRC RECON`.

**Full native corpus.** Strict parsing gave the same ordered diagnostic
codes, severities and offsets in both C builds for all 205 files.
Of these, 187 were clean, 16 reported opaque Tcl and two reported
unterminated property blocks. With include expansion and external
classification off, the builds again agreed on all 205 files in
strict validation. The number of files with no diagnostics rose
from 49 to 51. Conditional and unresolved references accounted for
most of the diagnostics. These counts do not measure accuracy
against a resolved design.

**Cross-parser regression.** Python discovery ran 3,321 tests in
five groups without failures. The five environment-dependent skips
passed separately with native executables or real input configured.
Both MSVC and GCC passed all 11 selected CTest groups. Each build
matched Python on 13,719 trees, strict parse outcomes, diagnostic
code and severity counts, and dialect profiles. All 12,856 clean
inputs survived native formatting and reparsing. All 6,611 selected
diagnostic ranges matched, as did the status and location of all
five fatal lexical errors. No throughput comparison was made under
concurrent load.

## PEX Process Corners: 2026-12-27

The inventory selects **1,572/2,112 whole examples (74.4%) in 666/714
example-bearing topics (93.3%)**. Eight PEX topics now have typed
field checks for 25 examples: 16 previously checked only by position
and nine newly selected. The 1,408 curated blocks from 545 topics
overlap eight of 107 closed-choice blocks and 26 of 91 positional
blocks. Of the 540 unselected blocks, 83 belong to the 48 topics
without a selected whole example. These counts measure test evidence,
not the fraction of SVRF syntax implemented.

All 788 required standalone examples validated without diagnostics.
Of the entire selection, 973 were clean in isolation and the rest
produced 1,764 diagnostic locations. Both C builds matched Python on
all 1,572 trees, node offsets, diagnostic codes, severities, locations
and formatting round trips. An independent truth table checked 125
combinations of foundry declarations, custom names and XACT references
over the four assignments of two preprocessing flags. All three runs
agreed with the expected conflicts, missing references and warnings.

**Real inputs.** Both C builds returned identical ordered diagnostic
codes, severities and offsets on all 205 files in strict parsing and
strict validation. Parsing was clean on 187 files; 16 reported opaque
Tcl and two reported unterminated property blocks. With include
following and external classification disabled, 49 files were clean
under strict validation. A line-start scan for the eight PEX heads
matched 16 files, all on the longer `PEX IDEAL XCELL` command. Python
matched both C builds on strict validation of those 16 files. This
checks dispatch compatibility, not real-world coverage of the new
operands. The remaining files were not compared with Python in this run.

**Cross-parser regression.** Python discovery ran 3,246 tests in five
groups without failures. The five environment-dependent skips passed
separately. Each compiler passed nine selected CTest groups. All
13,719 inputs matched on ASTs, strict parse disposition,
diagnostic codes and severities, and dialect profiles. All 12,861 clean
inputs survived native formatting and reparsing; the range comparison
checked 6,606 diagnostics with no differing inputs. No throughput
comparison was made under concurrent load.

## Capacitance Order and Numeric Fields: 2026-12-27

The inventory selects **1,563/2,112 whole examples (74.0%) in 666/714
example-bearing topics (93.3%)**. Two conductor order examples are
checked against their source fields. One replaces a former positional
check; the other now parses as three statements instead of one long
connection. Allowing decimal and scientific notation in the numeric
field check added 12 matches, seven already curated. The net increase
is six whole examples. Of the 549 unselected blocks, 83 are in the
48 topics without a selected whole example.

The 1,383 curated examples from 537 topics overlap eight of the 107
closed-choice checks and 26 of the 107 positional checks. All 769
required standalone examples validated cleanly. Over the full selection,
971 were clean in isolation and there were 1,738 diagnostic locations.
MSVC and GCC matched Python on all 1,563 ASTs, node offsets, diagnostic
codes, severities, locations and formatting round trips.

**Order checks.** An independent matrix checked four shielding forms
against all 24 permutations of four layers. A second matrix evaluated
125 combinations of guards on two conductor orders and an intervening
disconnect over the four possible assignments of two flags. All three
implementations matched both matrices, including diagnostic locations.

**Real inputs.** Strict parsing agreed on all 205 files in both C builds:
187 were clean, 16 reported opaque Tcl and two reported unterminated
property blocks. With include following and external classification
disabled, 49 were clean under strict validation. The two compilers
agreed on every ordered diagnostic code, severity and offset. Python
matched both builds on 40 inputs selected by layout or source input
commands and size, including secondary layout settings. This was not
a full Python corpus run. A line-start scan found no instances of the
three capacitance commands in this corpus.

**Regression checks.** Python discovery ran 3,201 tests without failure;
the five environment-dependent skips passed separately. The additional
guard matrix was then run separately with both builds. Each compiler
passed nine selected CTest groups. Parity matched on 13,719 inputs for
ASTs, strict disposition, diagnostic codes and severities, and dialect
profiles. All 12,861 clean inputs survived native formatting and
reparsing. The range comparison checked 6,606 diagnostics with no
differing inputs. No throughput comparison was made under load.

## Known Preprocessor Controls: 2026-12-27

**Manual evidence.** The inventory is unchanged at **1,557/2,112 marked
examples (73.7%) in 666/714 topics with examples (93.3%)**. Python,
MSVC and GCC matched on the selected ASTs, node offsets, diagnostic
codes, severities, locations and formatting round trips. In isolation,
967 examples were clean and the others produced 1,728 diagnostic
locations. This measures coverage of examples, not language completeness.

**Control semantics.** An independent truth table checked 1,875 inputs:
two successive two-arm conditionals with five possible actions per arm
(no change, undefine, define without a value or assign one of two
literals), followed by a presence test or one of two value comparisons.
Each input started with an explicit undefinition. The expected set of
reachable references was computed over the four possible combinations
of the two external flags. Python and both C builds matched the expected
diagnostics and offsets. Nine additional nested macro cases distinguished
writes to the tested control from unrelated writes and read-only calls.

The Python symbol table now stores ordered writes instead of subtracting
each new assignment from every earlier branch. A regression with 100
pairs of nested conditions, an initial definition and a conditional
undefinition checks 102 stored writes and all three availability outcomes.

**Real inputs.** In isolated strict parsing, both C builds agreed on
all 205 inputs. Of these, 187 were clean, 16 reported opaque Tcl and
two reported unterminated property blocks. With validation enabled and
include following and external classification disabled, the builds
again matched on ordered diagnostic codes, severities and offsets.
The number of clean inputs increased from 47 to 49.

Against the prior MSVC build, 72 files changed. The net decrease of
27,810 diagnostics includes 2,605 removed redefinition errors. All 479
added diagnostics replaced conditional diagnostics at the same source
ranges: 478 undefined references and one missing destination. Diagnostic
counts are not an accuracy score. Python independently matched the 32,277
diagnostics on the most affected file, including multiplicities. This
was not a full Python validation run over the corpus.

**Regression checks.** Python discovery ran 3,185 tests without failure.
The five environment-dependent skips passed separately. Both compilers
passed 105 targeted tests and five CTest groups after the final change.
Earlier in the round, each passed 14 selected groups after a CLI test
expectation was corrected. No throughput comparison was made under load.

## Shared Layout Outputs: 2026-12-27

The inventory selects **1,557/2,112 examples (73.7%) in 666/714 topics
(93.3%)**. The two additional examples exercise bare operations without
adding a surrounding rule or assignment. Tests check the expected
diagnostics on the original inputs as well as valid contextual forms.
Neither is counted as a standalone clean example.

The 1,381 curated blocks from 536 topics overlap eight of the 107
closed-choice blocks and 19 of the 96 positional blocks. Of 555
unselected blocks, 83 belong to the 48 topics with no selected example.
Both MSVC and GCC matched Python on all 1,557 selected ASTs, node
offsets, diagnostic codes, severities, locations and format round trips.
All 769 required standalone examples validated cleanly. Across the
selection, 967 were clean in isolation and the rest produced 1,728
diagnostic locations.

**Conditional output checks.** A truth table enumerated 729 combinations
of two independent flags guarding a file selection, an override and a
writer. Python and both C builds matched the expected absence, warning
or error and source span for every combination. Other tests cover
conditional headers and mapping rows, shared file options, subcell
ownership, repeated mappings and cancellation of ordinary RDB defaults.

**Real inputs.** In isolated strict validation of 205 files, the two C
builds agreed on every ordered diagnostic code, severity and offset.
Compared with the prior MSVC build, 203 files were unchanged. All 3,305
removed conditional references were at binary RDB input layer mappings.
The other two removed diagnostics were at default file destinations.
No diagnostics were added. Python independently matched both changed
files on diagnostic codes, severities, locations and multiplicities.
This was not a full Python corpus run. Strict parsing remained clean on
187 files (16 with opaque Tcl, two with unterminated property blocks);
47 passed strict validation without includes or external classification.

**Regression checks.** Python discovery ran 3,155 tests without failure.
The five environment-dependent skips passed separately. A subsequent
test for matching and opposite layer guards on mapping rows passed with
both builds. Each compiler passed 11 selected CTest groups and the
expanded DFM geometry group, 12 of 84 registered groups in total. Parity
matched on 12,979 inputs for ASTs, strict parse status, diagnostic codes
and severities, and dialect profiles. All 12,124 clean inputs survived
native formatting and reparsing. The range comparison checked 6,602
diagnostics with no differing inputs. The truth table ran separately
from this parity count. No throughput comparison was made under load.

## Conditional Macros and Net Selection: 2026-12-27

The inventory selects **1,555/2,112 marked examples (73.6%) in 666/714
topics (93.3%)**. The increase is ten distinct examples, not ten new
topics. Forty more examples now have dedicated parse and round-trip
checks. Many of these already had positional checks.

| Selection | Blocks | Topics |
| --- | ---: | ---: |
| Curated strict parse and formatter round trip | 1,379 | 536 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 96 | 68 |

Eight closed-choice and 19 positional blocks also appear in the curated
suite. Counting each block once leaves 557 unselected: 474 in partially
covered topics and 83 in the 48 topics without any selected examples.
Selection measures test coverage, not the percentage of SVRF implemented.

**Manual comparisons.** Both MSVC and GCC matched Python on all 1,555
examples for ASTs, node offsets, diagnostic codes, severities, locations
and formatter round trips. All 769 curated standalone examples validated
without diagnostics. Across the full selection, 967 examples were clean
in isolation and the rest produced 1,717 diagnostic locations. Examples
can depend on missing context or intentionally demonstrate errors.

**Conditional references.** A controlled comparison of two C builds
differing only in macro effect tracking used 205 files with include
expansion and external classification disabled. Preserving predicates
across calls to known, non-mutating macros reduced
`semantic.reference.conditional` from 620,296 to 610,097. The 10,199
removed findings came from two files. No diagnostics were added, no
other categories changed and 203 files were unchanged. Unknown calls,
ambiguous argument counts and opaque macro bodies remain conservative.

**Regression checks.** Both compilers passed the parity comparison on
12,866 inputs for ASTs, strict parse status, diagnostic codes and
severities, and dialect profiles. All 12,011 clean inputs survived
native formatting and reparsing. The range comparison checked 6,602
diagnostics with no differing inputs. Of 21 selected CTest groups,
20 passed initially on each compiler. The comparison settings group
exposed a signed tolerance parsed as a layer operator. After the fix,
all six targeted groups including comparison settings passed on each
compiler. These were subsets of 84 registered groups, not full runs.

Python discovery ran 3,135 tests with no failures. The five skipped
environment-dependent tests passed separately: three integration checks
on one real input and two native checks on each compiler. The latter
were part of 33 targeted tests that passed on each final build.

**Real inputs.** The final MSVC and GCC builds produced identical ordered
diagnostic codes, severities and offsets for all 205 files in strict
parsing and again in isolated validation. Strict parsing was clean on
187 files; 16 contained opaque Tcl and two had unterminated property
blocks. Validation without includes or external classification was
clean on 47 files. These are C corpus checks, not a full Python corpus
run or an estimate of design correctness. No throughput comparison was
made under concurrent load.

## Check Settings and Fill Stacks: 2026-12-27

The inventory selects **1,545/2,112 marked examples (73.2%) in 666/714
topics (93.3%)**. The net gain is 50 whole examples, not 50 new topics.
The 24 newly typed directive heads account for 118 curated examples,
including 73 previously tested only as positional statements. Five more
complete examples exercise fill specifications.

| Selection | Blocks | Topics |
| --- | ---: | ---: |
| Curated strict parse and formatter round trip | 1,339 | 513 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 127 | 92 |

Eight closed-choice and 20 positional examples are also curated and
are counted only once. The two C builds (MSVC and GCC) matched Python
on all 1,545 examples for ASTs, node offsets, diagnostic codes, severities,
locations and formatter round trips. All 739 curated standalone cases
validated without diagnostics. Across the entire selection, 967 examples
were clean in isolation and the rest produced 1,696 diagnostic locations.
Examples that omit declarations or demonstrate conflicts are not required
to validate cleanly.

Of the 567 unselected marked examples, 484 belong to partially covered
topics and 83 to the remaining 48 topics. A review of those 48 topics
found 23 without an example of the documented head, 16 with omissions or
placeholders and nine with malformed, annotated or embedded input. The
separate tests for DRC tolerance factors include an omission-adjusted NAR
example. Neither it nor the sample-derived GUIDE variant contributes to
the direct evidence count.

**Regression checks.** Python discovery ran 2,996 tests with no failures.
Five skipped environment-dependent tests passed separately (three sample
checks and two native checks). Both compilers passed 15 selected CTest
groups, followed by seven targeted groups per compiler after the tolerance
changes. These were subsets, not full runs of all 78 registered groups.
The final parity suite matched Python on 12,856 inputs for ASTs, strict
parse status, diagnostic codes and severities, and dialect profiles.
All 12,004 clean inputs survived native formatting and reparsing. The
range comparison checked 6,599 diagnostics with no differing inputs.

**Real inputs.** The two C builds produced identical diagnostic sequences
on 205 files in strict mode and again with semantic validation and external
file lookup disabled. Strict parsing was clean on 187 files; 16 contained
opaque Tcl and two had unterminated property blocks. Semantic validation
was clean on 47 files in isolation. These counts are not a design
correctness assessment. Separately, Python and both C builds agreed on
126 extracted DRC check-text statements and 110 fill GUIDE headers
(39 distinct inputs in total). These are targeted checks, not a full
Python corpus run. No throughput comparison was made under parallel load.

## Edge Operations and Extraction: 2026-12-27

The inventory selects **1,495/2,112 marked blocks (70.8%) in 666/714
topics (93.3%)**. That is 58 more distinct blocks and two more topics
than the previous measurement. The selected topics comprise 140/143
operations and 526/571 specifications with examples. These figures
measure test evidence, not the fraction of the language implemented.

| Selection | Blocks | Topics |
| --- | ---: | ---: |
| Curated strict parse and formatter round trip | 1,216 | 489 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 200 | 116 |

Eight closed-choice and 20 positional blocks are also curated. Each
counts only once. Of the 617 unselected blocks, 83 are in the 48
topics without a selected example and 534 are in partially covered
topics. Another 115 topics have no marked example. Unmarked XCELL
listings, output reports and adapted examples do not increase the count.

**Manual comparison.** All 1,495 selected inputs matched between Python
and both C builds (MSVC and GCC) for strict ASTs, node offsets,
diagnostic codes, severities and ranges, and native formatter round
trips. All 654 curated standalone cases validated without diagnostics.
Across all groups 955 inputs had no diagnostics in isolation; the
others yielded 1,595 diagnostic locations. Some examples depend on
missing declarations or illustrate conflicts.

Tests now distinguish conflicting gate-extraction settings, calibrated
layer mappings, and repeated coupling-reduction settings from clean
examples. New field checks include fieldsolver paths, XCELL precedence,
DRC results selection, parasitic variation tables and fill variants.
For edge predicates, a malformed `NOT TOUCH EDGE` example now fails at
the extra numeric operand instead of becoming two statements. It is
still excluded from the positive inventory.

**Real inputs.** Strict parsing in both native builds produced the same
diagnostics for all 205 inputs: 187 clean, 16 with dynamic Tcl outside
the static parser, and two with an unterminated property block. The
last two inputs have identical bytes. Supplying a missing closing
bracket in memory cleared the strict error in both parsers. No sample
was changed and no Tcl was executed. With include expansion and external
classification disabled, 47 inputs also passed semantic validation
without diagnostics. Both native builds agreed on codes, severities and
offsets for all 205 inputs in that mode.

A separate extraction check compared 117 occurrences of `DFM PARTITION`
and 16 of `PEX XCELL PRECEDENCE` (three distinct partition statements
and one distinct precedence statement). Python and both native builds
agreed on their ASTs, source offsets, diagnostics and round trips.
These were isolated statements, not a full Python corpus run.
Concurrent tests make elapsed times unsuitable for speed comparisons.

**Regression checks.** Python discovered 2,845 tests. The five
environment-dependent skips passed separately: two native checks and
three integration checks on one selected real input. Each compiler
passed 15 targeted CTest groups, including the 12,856-input comparison.
This was not a complete run of the 72 registered groups.

A subsequent 104-case command-boundary probe uncovered a legacy fallback
that reclaimed a qualified `OPTION` name as an unused-device filter keyword.
The fix preserves following assignments and rule blocks and rejects stray
names without raising an internal exception. The probe then produced 76
matching round trips and 28 strict rejections on both builds. The focused
tests and whole-example comparison were rerun after this change.

## Contours, Gates and Extraction Controls: 2026-12-27

The test inventory selects **1,437/2,112 whole examples (68.0%) in
664/714 topics (93.0%)**. This adds 43 distinct blocks and 24 topics
to the preceding inventory. The 664 topics comprise 140/143 operations
and 524/571 specifications with marked examples. This is test evidence,
not a percentage of the grammar implemented.

| Selection | Blocks | Topics |
| --- | ---: | ---: |
| Curated strict parse and formatter round trip | 1,132 | 476 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 226 | 127 |

Eight closed-choice and 20 positional blocks are also curated. The
inventory counts each block once. All 1,132 curated blocks passed
strict parsing and round trips in Python. The 591 selected for
standalone validation passed without diagnostics. The other curated
blocks can depend on surrounding declarations or contain a deliberate
diagnostic. Of the 675 unselected blocks, 85 belong to the 50 topics
without a selected example and 590 to partially covered topics. A
further 115 topics have no marked example at all.

The three operation topics without whole-block evidence are
`DFM CREATE LAYER POLYGONS` (embedded in a host script),
`NET AREA RATIO ACCUMULATE` (an ellipsis in the listing), and
`NOT TOUCH EDGE` (the final numeric token becomes a separate statement).
Accepting an input without a syntax exception is not sufficient evidence
that the intended operands were recovered.

**Whole-inventory comparison.** The new `reference.worked.inventory`
CTest group matched all 1,437 trees, node offsets, diagnostic codes,
severities and ranges, and formatter round trips on MSVC and GCC.
917 blocks had no diagnostics in isolation; the rest produced 1,529
diagnostics. This observed total includes all three selection groups,
not just the curated examples required to validate. The comparison
exposed 11 blocks with mismatched source spans and three blocks with
spurious duplicate-layer diagnostics. The fixes exclude trailing
newlines, locate the full constrained binary expression, and allow a
derived layer to share the name of a fill specification.

**Reference checks.** Three complete contour specifications use 12
`DFM CONTOUR` operations. Resolving the specification and output
as a pair removed 24 false layer-reference diagnostics. The seven
remaining unresolved inputs are independent of those output labels.
The gate tolerance checks distinguish a parenthesized device subtype
from a scalar variable. The postprocess command is preserved as text,
never executed; the incomplete companion netlist in that example is
still diagnosed.

The 52 focused listings across 30 topics matched on both C builds,
including 54 diagnostic locations. Of these, 37 validate without
surrounding declarations. These are a subset of the inventory above.

**Extracted statements.** A scan of 205 files found 181 fill optimizer
statements and 38 legacy report switches. The 185 distinct excerpts
matched across Python, MSVC and GCC for trees, source ranges, formatter
round trips and diagnostic locations. Verbatim TVF sections were read
as data. These are checks on extracted statements, not 219 separate
files or a throughput measurement.

**Full files.** MSVC and GCC produced identical ordered diagnostic
codes, severities and offsets on all 205 files in both modes. Strict
parsing was clean on 187 files. The other 18 reported opaque Tcl (16)
or unterminated property blocks (2). Strict validation with includes
and external classification disabled was clean on 47 files. This is
a comparison of the two native builds, not a three-way file benchmark.

**Regression results.** Python discovered 2,713 tests. The standalone
run passed 2,708. The three input-dependent tests passed separately on
one real deck and the two native-only cases passed with each compiler.
After the final expression-span change, 180 targeted Python tests
passed. Each C build initially passed 64 of 67 CTest groups. All three
failures involved short isolation with `BY` grouping. After the fixes,
both builds passed the ten-group rerun including those three and the
new inventory test. This gives 68 groups with passing results per
compiler across runs, including 34 manual-dependent groups.

The separate differential suite matched all 12,856 ASTs, strict parse
outcomes, validation code and severity multisets, and dialect profiles
on each compiler. All 12,008 clean inputs survived native formatting
and re-parsing. Five fatal lexical locations and 6,595 selected
diagnostic locations matched.

## Device Comparison, Patterns and Extraction: 2026-12-26

This earlier inventory selected **1,394/2,112 whole examples (66.0%) in
640/714 topics (89.6%)**. That is a net gain of 40 blocks and 16 topics
over the previous 1,354 blocks and 624 topics. This measures direct test
evidence, not complete syntax or semantic coverage.

| Selection | Blocks | Topics |
| --- | ---: | ---: |
| Curated strict parse and formatter round trip | 1,080 | 447 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 235 | 131 |

Eight closed and 20 positional blocks are also curated. The totals count
each block once. Of the curated blocks, 554 must pass strict validation
without adding context. Of the 718 remaining blocks, 121 belong to the
74 topics without a selected example (3 operations, 71 specifications).
The other 597 are in partially covered topics.

**Directive checks.** The latest checks cover 74 listings across 35
topics, including layout controls, LVS connection selectors, PERC
constraints and PEX density, resistance and inductance settings. Both
C builds matched Python on all 74 trees, source spans, formatter round
trips and 61 diagnostic ranges. Of the 74 listings, 34 validate as
written. These checks add 73 curated listings and recheck one existing
layout listing. As more directives acquired structured operands, 36
blocks left the simple positional suite; three were already curated.

The preceding selection contained 51 listings for 35
topics with structured operands and 29 listings for 24 topics with
closed keyword choices in context. Three topics already had other
selected blocks. Of the 80 additions, 61 validate as written. The
other 19 are tested for strict parsing and round trips, not zero
diagnostics. Both C builds matched Python on all 80 trees, source
spans, formatter round trips and 54 diagnostic locations. These counts
exclude corrected and extracted fragments.
The exception severity tests also check the levels numbered with periods
in the reference, excluding values reserved for internal use.

**DFM and layout checks.** The previous 45 whole blocks across 17 topics
matched in Python and both C builds for ASTs, source spans, formatting
round trips and diagnostic locations. This includes complete operations
that need surrounding context: for example, the three RDB DEF operations
are parsed as written but are not standalone validation successes. The
host script containing CREATE LAYER POLYGONS is not counted; only its
embedded operation is tested separately. No direct examples of the 13
new DFM operations, DFM SPEC EXTEND or LAYOUT NET LIST were found in the
inspected sample text. The file-level comparison is a regression check,
not positive evidence for those commands.

**Independent checks.** New cases check command boundaries, operand roles,
field order and source spans, including conditional PERC loads, device
filtering, pin mapping, pattern analysis and extraction output options.
The malformed pattern map in the second SMOOTH listing is a rejection
test. Its corrected version is tested separately and does not increase
the whole-block count. The sixth BA MAPFILE listing parses, but its
companion NETLIST request lacks a naming choice and must be diagnosed.

**Real inputs.** A line-start scan of 205 files found 36 quoted directives
in three files: 33 `SVRF ERROR`, two `SVRF MESSAGE` and one `SVRF VERSION`.
All 35 distinct statements matched across Python, MSVC and GCC for
syntax trees, quoted argument positions, round trips and validation.
The scan checks literal statements, not their runtime execution.

The 205 files also contained 16 uncommented `PEX NETLIST SIMPLE`
statements and two `PERC REPORT OPTION` statements. The two distinct
source strings matched across Python, MSVC and GCC for ASTs, source
positions, formatter round trips and strict validation. The netlist
statements were extracted from verbatim sections, not executed as Tcl.

Across the same files, 936 statements exercised four device
commands: 785 filters, 36 unused-filter options, 106 device types and
nine device mappings. The 212 distinct statements matched across Python,
MSVC and GCC, including field positions and formatter round trips. The
same checks passed for 92 DFM OR occurrences (two distinct statements).
These are extracted statements, not evidence of Tcl execution. The
sample set contained no DFM PATTERN MEASURE statements.

**Native corpus comparison.** The MSVC and GCC builds produced identical
ordered diagnostic codes, severities and byte offsets on all 205 files
in both modes. With `--strict --diagnostics`, 187 files parsed without
diagnostics, 16 reported opaque Tcl and two reported unterminated
property blocks. With `--validate --no-includes --no-classify-external`
added, 47 files had no diagnostics. Most reports concerned conditional
or unresolved names. An isolated file need not declare every symbol in
the surrounding project; this is not a syntax pass rate.

**Regression results.** Python discovered 2,527 tests. The standalone
run passed 2,525; both native-only tests passed separately with MSVC
and GCC. Each compiler passed 58 of 61 CTest groups on the initial run.
After fixing LVS `BY` selectors and PEX inductance statement boundaries,
all eight affected groups passed on both rebuilt executables, including
the three initial failures. The 61 groups include 30 manual-dependent
groups. The four new selector and PEX parameter groups ran 139 synthetic
and 19 manual tests per compiler.

In the full comparison with native input collection enabled,
each build matched Python on all 12,850 ASTs, strict parse
outcomes, validation code/severity multisets and dialect profiles.
The comparison also matched five fatal lexical locations and 6,593
diagnostic ranges. All 12,004 clean inputs survived native format and
reparse. The manual inventory above is separate from this parity set.

The timing tables below are historical runs. No throughput comparison
is inferred from concurrent regression tests.

## Device Layers and Annotation: 2026-12-26

The manual inventory selects **955/2,112 whole blocks (45.2%) in 464/714
example-bearing topics (65.0%)**. The 591 curated blocks in 237 topics
include 256 checked for clean strict validation without adding context.
The closed-choice suite selects 107 blocks and the positional suite
selects 274, with five and twelve overlaps against the curated suite.
Of 1,157 unselected blocks, 719 are in 250 other topics (41 operations
and 209 specifications) and 438 are in partially covered topics. This
measures example selection, not grammar completeness.

**Manual evidence.** Eight newly selected blocks cover `DEVICE LAYER`,
`LVS ANNOTATE DEVICES` and `LVS PUSH DEVICES`. They include the companion
device declarations. The suite also checks four unmarked listings and
a template listing after converting two prose comments to SVRF comment
syntax. Neither these five checks nor Query Server Tcl count as whole
marked examples. The original-layer name tests for `LVS LARGE DEVICE LAYER`
come from its usage syntax, not marked examples.

**Real statements.** Of 205 files scanned, 17 contained 866 named
`DEVICE LAYER` assignments and 866 `LVS ANNOTATE DEVICES` directives.
All 866 annotation programs start on a continuation line. An independent
scan matched bracket pairs instead of stopping at the first line. The
195 distinct complete inputs agreed across Python, MSVC and GCC on
syntax trees, offsets and format/reparse. The programs contain 1,714
declared properties and 1,714 assignments. The scan checks source
structure, not property values or physical contact.

An initial parser enforcing only the documented push switches rejected
one more file. The deployed form `LVS PUSH DEVICES SEPARATE PROPERTIES
YES AGF` is now accepted as a specific extension, with tests rejecting
an arbitrary suffix and `NO AGF`. It does not count as manual evidence.

**Full files.** With includes and external classification disabled, Python
and both C builds agreed on diagnostic codes, severities, offsets and
multiplicities for all 17 files: 10,296 findings in strict validation
and 13,500 in recovery. Only one produced a strict tree; the other 16
contained opaque Tcl. Recovery produced 17 trees and matched all 866
assignment operations and 866 directives to the independent scan,
including their source text and locations. No device-layer diagnostic
was reported.

Across all 205 files, MSVC and GCC agreed on ordered diagnostics.
Strict parsing succeeded on 187 files (91.2%); 16 contained opaque Tcl
and two had unterminated property blocks. Strict validation produced
813,075 findings: 47 files were clean, three had only non-errors and
155 had errors. This run did not follow includes, so unresolved names
do not necessarily indicate an invalid deck.

**Regression checks.** The initial full run passed 1,685 Python tests
and all 28 CTest groups on each compiler. Both builds matched Python
on 12,807 trees, strict parse outcomes, diagnostic code and severity
multisets, and dialect profiles. All 6,571 selected diagnostic ranges
matched. Native format/reparse passed for 11,999 clean inputs.

Follow-up checks distinguish the declaration `DEVICE "LAYER" G P` from
the operation `DEVICE LAYER M`. Both printers preserve the distinguishing
quotes. Tests compare the Python clause normalizer with the main parser
for declarations, standalone operations, assignments and multiline
programs. On the 195 distinct real inputs (1,732 occurrences), adding
a following statement preserved the expected boundary, source text and
tree in both paths. After the fix, all 1,687 Python tests passed with
the manual and MSVC build. Both builds passed the 62 focused tests
and the four CTest groups for the native API, CLI and device layers.

## LVS Device Reduction: 2026-12-26

The manual inventory selects **947/2,112 whole blocks (44.8%) in 461/714
example-bearing topics (64.6%)**. The curated suite selects 583 blocks in
234 topics, including 255 checked for clean strict validation. Five of
107 closed-choice and twelve of 274 positional blocks also appear in
the curated set. There are 1,165 unselected blocks and 253 unselected
topics (42 operations and 211 specifications). Those topics contain
730 of the unselected blocks. The other 435 are in topics with at
least one selected example. Unselected blocks include fragments and
report output, not just untested SVRF commands.

**Manual evidence.** The new tests cover 13 whole examples in ten
`LVS REDUCE` topics. One `LVS REDUCE SERIES MOS` example already had a
positional check. The separate `SEMI SERIES MOS` switch remains covered
by the closed-choice suite. The property computation chapter adds five
complete programs and one fragment tested with a supplied device selector.
These six checks do not contribute to dictionary coverage.

**Real statements.** A scan of 205 files found 1,090 reduction directives
in 19 files, including 903 programs. The 146 distinct source strings
passed strict parsing, validation, tree and span comparison, formatting
and reparsing with Python, MSVC and GCC. The programs contained 2,390
property tests and 3,313 assignments. All 870 programs with numeric
tolerance controls used zero, which is accepted for compatibility.
These checks do not run the computations or simulate device reduction.

**Full files.** For the 19 files with reductions, Python and both native
builds agreed on the codes, severities, locations and multiplicities of
10,395 strict and 12,804 recovery-mode validation findings with includes
and external classification disabled. Only three produced strict trees;
the other 16 contained opaque Tcl. In recovery mode all 1,090 statement
locations and texts from the scan matched the Python trees. No reduction
diagnostic was reported.

Across all 205 files the C builds agreed on ordered diagnostics. Strict
parsing succeeded for 187 files, with 16 opaque Tcl and two unterminated
property block diagnostics elsewhere. Strict validation produced 813,075
findings under the same settings: 47 files had no findings, three had
only non-errors and 155 had errors. Parse success does not imply semantic
validity.

**Regression checks.** All 1,673 Python tests passed with the manual,
as did all 26 CTest groups on each compiler.
Each build agreed with Python on 12,807 public trees, strict
parse outcomes, validation code and severity multisets, and dialect
profiles. All 6,569 selected diagnostic ranges matched. Native
format/reparse passed for all 12,001 clean inputs.

## Text and port controls: 2026-12-26

The manual inventory selects **935/2,112 whole blocks (44.3%) in 452/714
example-bearing topics (63.3%)**. Of 570 curated examples in 224 topics,
242 are checked for clean strict validation as printed. The 107 closed
choices and 274 positional examples overlap the curated suite by five
and eleven blocks respectively. This leaves 1,177 unselected blocks
and 262 unselected topics (42 operations and 220 specifications).

**Manual evidence.** The text group checks 16 marked blocks across nine
topics, including the existing `TEXT DEPTH` example. Five partial decks
are also validated with the original layers and connectivity they require.
The `DRC MAP TEXT LAYER` examples include two companion `LAYER MAP`
statements. Three further examples with ellipses are checked only as
fragments. Neither these fragments nor netlist and report output count
as whole examples. Separately, the filename suite checks that the
`LAYOUT TEXT FILE` example reports its undeclared text layer at the
name itself, then validates cleanly when the declaration is supplied.
The parser does not perform physical port extraction.

**Real statement batches.** A scan of 205 files found 2,497 `TEXT LAYER`,
404 `PORT LAYER TEXT`, 20 `TEXT DEPTH`, 17 `PORT DEPTH` and 3,191 `ATTACH`
statements in 24 files. Of the attachments, 2,458 followed a text layer
on the same line. After separating those statements, normalizing the
command heads and grouping duplicates, 1,904 distinct inputs remained.
Python and both native builds agreed on public trees, node offsets,
format/reparse and diagnostic multisets in isolated batches. Those
batches lack the surrounding layer and connectivity declarations.

The batches exposed a native validation failure when looking up layer
names before any symbols were defined. A read-only probe could install
a symbol table in temporary storage that was then released. A regression
test now checks that 200 unresolved names produce 200 diagnostics.

**Full files.** Both C builds agreed on the ordered codes, severities
and ranges for all 205 files. Strict parsing still produced 187 clean
results, 16 opaque Tcl diagnostics and two unterminated property blocks.
Strict validation without includes or external classification still
produced 813,075 findings. There were 47 files with no diagnostics,
three with only non-errors and 155 with at least one error.

On the 24 files containing the selected statements, Python and both
native builds agreed on 13,548 strict validation findings and 15,957
in recovery mode, comparing codes, severities, ranges and multiplicities.
Only eight files yielded a strict tree. The other 16 contained opaque
Tcl. In recovery mode all 6,129 statement locations and spellings from
the scan matched the Python trees, including all 3,585 layer fields
(2,823 numbers and 762 names) and both operands of each attachment.
This tests the surrounding SVRF, not execution of the Tcl.

**Regression checks.** All 1,663 Python tests passed with the local
reference, and all 24 CTest groups passed on each compiler.
Each build agreed with Python on 12,803 public trees, strict parse
outcomes, validation code and severity multisets, and dialect profiles.
All 6,568 selected diagnostic ranges matched. Native format/reparse
passed on all 11,998 clean inputs. The four empty layer-list directives
in the required-argument tests are now rejected at parse time rather
than by later validation.

## DFM Space and Fill: 2026-12-26

The manual inventory selects **921/2,112 marked blocks (43.6%) in 445/714
example-bearing topics (62.3%)**. Of 555 curated blocks in 216 topics,
231 are checked for clean strict validation without extra declarations.
The closed-choice and positional suites select 107 and 274 blocks, with
15 overlaps against the curated set. There are 1,191 unselected blocks
and 269 unselected topics (42 operations and 227 specifications).

**Manual evidence.** The two marked `DFM SPACE` blocks check a variable
bound and edge-directed output. A separate unmarked filter rule checks
the measurement axis and region options; the following transcript is
not parsed as SVRF. Of ten marked `DFM FILL` blocks, six contain fill
operations and four are companion database writers. Two blocks validate
as printed. The tests also combine the writer examples with their
producers and supply missing declarations for the partial examples.

**Real operation batches.** A line-start scan with optional assignment
and continuation lines identified 7,951 spacing operations in 67 files
and 3,588 ordinary fill operations in 48 files. The 192 occurrences of
`DFM FILL WRAP` and `DFM FILL REGION` are separate operations and are
not counted. After grouping duplicate text, Python and both native builds
agreed on all 993 spacing and 1,462 fill inputs: public trees, node
offsets, format/reparse results and diagnostic multisets. These isolated
batches lack the surrounding declarations, so unbound names are expected.

Before the change, all 1,941 bracketed spacing inputs lost their output
selection even though the old trees round-tripped. A separate source
scan now verifies the bracket spans, measurement methods, 1,306 `COUNT`
clauses, 642 `BY LAYER` selectors, 440 `MEASURE ALL` flags and 93
`CONNECTED` filters, weighted by occurrence. The fill checks compare
output name spans and option starts with the original tokens. These
checks do not compute geometry or simulate the fill engine.

**Full files.** On 205 unmodified files, strict parsing in both C builds
produced 187 clean results, 16 opaque Tcl diagnostics and two unterminated
property blocks. Strict validation without includes or external
classification produced 813,075 findings: 47 files had none, three
had only non-errors and 155 had at least one error. MSVC and GCC agreed
on the ordered codes, severities and ranges for both runs.

The total fell by 6,936 from 820,011. Undefined references fell by the
same amount, from 186,448 to 179,512. An independent token count found
2,466 output names, 808 mask names and 3,662 option keywords in ordinary
fill operations. These counts agree in aggregate, not by individual
diagnostic. Neither new operation validator reported an error on the
corpus.

On three complete files, the Python tree contained all 4,358 operations
identified by the line-start scan and 25 outside that selection. Python
and both C builds agreed on all 70,488 validation findings, comparing
codes, severities, ranges and multiplicities without requiring order.

**Regression checks.** All 1,652 Python tests passed, as did all 22
CTest groups on each compiler. Each native build matched Python on
12,803 public trees, strict parse outcomes, validation code and severity
multisets, and dialect profiles. All 12,002 clean inputs passed native
format/reparse, and 6,564 selected diagnostic ranges matched.

## Rectangle enclosure: 2026-12-26

The manual inventory selects **909/2,112 marked blocks (43.0%) in 443/714
example-bearing topics (62.0%)**. Of 543 curated blocks in 214 topics,
229 are checked for clean strict validation as printed. The closed-choice
and positional suites select 107 and 274 blocks, with 15 overlaps against
the curated set. There are 1,203 unselected blocks and 271 unselected
topics (44 operations and 227 specifications).

**Reference checks.** The two marked blocks under `RECTANGLE ENCLOSURE`
are a complete rule and a separate edge-directed `ENC` comparison.
The tests check the four side ranges against the original text, compare
the separate operation with the one in the rule and supply missing layer
definitions for strict validation. Four additional listings check ordered
sequences of 4, 2, 4 and 8 rules. One listing uses typographic spaces,
normalized by the test. These listings do not add to the marked count.
The synthetic suite covers all 256 ways to place the default metric,
`SQUARE`, `OPPOSITE` and `OPPOSITE EXTENDED` on four sides.

**Real inputs.** A line-start scan, allowing a leading assignment and
continuation rows, found 21,551 candidate operations in 51 of 205 files.
Removing trailing line comments and grouping identical operation text
left 1,423 distinct inputs. The previous Python formatter changed the
tree for four occurrences containing grouped arithmetic. With each
spacing and metric stored together, all 1,423 inputs round-tripped.
Python, MSVC and GCC agreed on the trees, node offsets and diagnostic
multisets in isolated rule batches. Undefined names in these batches
are expected because the surrounding declarations are absent.

A separate scan of the rule rows checked their field boundaries and
metric ownership. Weighted by occurrence count, there were 22,007 rules,
88,028 sides and 16,432 extension distances. Of the operations, 402 had
multiple rules and 164 placed `OUTSIDE ALSO` after a rule. The latter
order is accepted for compatibility. These are counts of text occurrences,
not independent designs, executed rules or computed geometric results.

**Full files.** Strict parsing of 205 unmodified files in both C builds
still produced 187 clean results, 16 opaque Tcl diagnostics and two
unterminated property blocks. Strict validation without includes or
external classification produced 820,011 findings, up 28 from 819,983.
MSVC and GCC agreed on the ordered codes, severities and ranges. There
were still 47 files without diagnostics, three with only non-errors and
155 with at least one error.

The 28 additional findings were `semantic.variable.before_definition`
on ten distinct variables in eleven operations in one file. Each use
preceded the first matching declaration in the original text. This
violates the declaration order specified in the Variable reference.
Python and both C builds agreed on all 3,095 findings in that file,
including the range of each newly checked reference.

**Regression checks.** All 1,641 Python tests passed with the local
manual, the MSVC parser and one integration input. Both native builds
passed 20/20 CTest groups. All 12,803 public trees, strict outcomes,
dialect profiles and validation code/severity multisets matched.
All 12,002 clean native inputs round-tripped and 6,564 diagnostic ranges
matched. Without the manual, all eight manual-dependent groups were
skipped. A native API check also verifies that a bad extension distance
is reported at the expression in its included source.

## Device property programs: 2026-12-26

The manual inventory selects **907/2,112 marked blocks (42.9%) in 442/714
example-bearing topics (61.9%)**. Of the 541 curated blocks in 213 topics,
229 are also checked for clean strict validation without extra definitions.
The closed-choice and positional groups still select 107 and 274 blocks
respectively, with 15 overlaps against the curated group. Another 1,205
blocks and 272 example-bearing topics are not selected.

**Reference checks.** The six complete `DEVICE` examples (1 through 5
and 8) cover both element forms, text model layers, property calculations
and an annotation program. Their original ranges, program counts and
assignment targets are checked independently of the other implementation.
The other three blocks contain an unmatched brace, an ellipsis or output
netlist text. The separate device property computation chapter supplies
a numeric example and a numbered program. The tests verify the listing's
line numbers before removing them.

The tests also parse both `HIDDEN PROPERTY` examples as printed and
supply the missing layer definitions for validation. The first then
validates cleanly. The second assigns two temporaries with names different
from the declared properties. Its annotation program refers to those
temporaries four times. All four references must report
`semantic.reference.local_scope_only` at the original tokens. None of
the four chapter samples adds to the marked dictionary count.

**Real inputs.** A line-start scan found 18,515 candidate declarations
in 19 of 205 files. All 18,420 candidates in the statically readable
prefixes matched Python device nodes by source offset. The other 95
occur after a Tcl package command in the 16 partially readable scripts.
The parser does not evaluate Tcl or assume those lines execute.

Of the 18,420 declarations, 6,966 had property specifications (1,985
distinct declaration texts). They contained 7,141 programs, including
176 annotation programs, and one numeric specification with two values.
A separate bracket walk checked program boundaries against the original
source. The declarations were then parsed in batches, checking that their
trees matched the full-file context. Python and both C builds agreed on
all 6,966 trees and node offsets and round-tripped the statements through
their formatters. These checks do not measure the values of computed
properties or count repeated input text as independent language examples.

**Tolerant validation.** Across the 16 partially readable scripts, Python
and both native builds agreed on all 2,425 findings by code, severity,
start and end offset, including multiplicity. Output order differed.
With includes and external classification off, these findings included
880 unknown annotation layers and 672 undefined macro references. None
was located inside a device property or annotation program.

On one script, correcting scope and property keys in the typed parser
reduced the finding count from 1,033 to 155. Of the 878 removed findings,
264 referred to declared properties, 429 repeated checks of annotation
inputs already checked at their declaration, and 185 treated bare DFM
property keys as layer references (132 in device programs, 53 elsewhere).
The validator still reported 53 conditional references in standalone
property programs. These counts compare two development revisions,
not the last release.

**Unclosed blocks.** The two input files reporting an unterminated property
program are byte-identical. In each, the visible source has two property
openers but only one closer. The second opaque block ends immediately
before the enclosing macro ends. There is no visible closing bracket,
so strict parsing still reports `parser.property.unterminated`; recovery
does not consume the macro's closing brace.

**Full corpus.** Both native builds parsed 187 of 205 files cleanly in
strict mode. The other 18 reported the 16 opaque Tcl sections and the
two unterminated blocks described above. Strict validation with include
expansion and external classification disabled produced 819,983 findings:
47 files had none, three had only non-errors and 155 had at least one
error. MSVC and GCC agreed on the diagnostics for every file in both runs.
These counts are not a measure of correctness against an external tool.

**Regression checks.** All 1,634 Python tests passed with the manual and
the MSVC build available. MSVC and GCC each passed 19/19 CTest groups.
Both matched Python on 12,803 public trees, strict parse outcomes,
dialect profiles and validation code/severity multisets. All 12,002 clean
inputs passed native format/reparse. All 6,564 diagnostic range checks
matched. Without the manual, the seven manual-only groups were skipped.

## Layout input edits: 2026-12-26

The manual tests select **901/2,112 marked blocks (42.7%) in 441/714
example-bearing topics (61.8%)**. This leaves 1,211 blocks and 273 topics
unselected. The 535 curated blocks in 212 topics include 229 clean strict
validation cases. Another 107 closed-choice and 274 positional selections
overlap the curated suite by four and eleven blocks respectively. These
are counts of direct example coverage, not a parser accuracy score.

The six layout-edit topics contribute 25 curated blocks: 14 for
`LAYOUT RENAME TEXT`, five for `LAYOUT IGNORE TEXT`, three for
`LAYOUT RENAME CELL`, and one each for `LAYOUT IGNORE LAYER`,
`LAYOUT RENAME ALL` and `LAYOUT RENAME TEXT ORDER`. The first cell
rename was previously a positional selection, so the net gain is 24
blocks and five topics. The 14 text rename blocks contain 23 substitutions.
The separate order example is checked as written and with its commented
switch enabled in memory, but counts only once.

**Parser checks.** Python and both C builds agreed on 70 adjacent
statement pairs separated by a space or newline. Synthetic tests cover
72 conditional combinations across four settings and two validation modes,
as well as a 1,100-step alias chain ending in a set of original layers.
These tests check syntax, locations and static constraints, not the
execution of substitution expressions on a database.

**Real inputs.** A line-start scan of 205 files found no direct use of
the six edit heads. It found 17 single-line `LAYOUT CELL LIST`
declarations in 17 files. Each declaration was tested in memory between
synthetic rename and ignore commands referencing the list with different
capitalization. Python, MSVC and GCC agreed on all 17 trees and ranges,
and strict validation returned no diagnostics. The injected commands are
not counted as real uses or manual examples.

Across the 205 unmodified files, strict parsing in both native builds
returned 187 clean files, 16 opaque Tcl diagnostics and two unterminated
property blocks. Separate strict validation without include expansion or
external classification returned 819,983 diagnostics: 47 files had none,
three had only non-errors and 155 had at least one error. MSVC and GCC
agreed on every ordered diagnostic code, severity and range in both runs.

**Regression checks.** Both builds passed 19/19 CTest groups. Python
and C agreed on all 12,802 public ASTs, strict parse outcomes and
validation code/severity multisets. All 12,001 clean inputs passed native
format/reparse. The bare `LAYOUT RENAME CELL` negative case is now a
parse error rather than a validation-only failure. Of 1,619 Python tests,
the only initial failure was the old positional inventory count. After
updating it, all 20 reference-example and layout-edit tests passed with
each native build. Without the manual, all seven manual-only CTest groups
were reported as skipped.

## Litho files and convolution: 2026-12-26

The external reference inventory selects **877/2,112 marked blocks
(41.5%) in 436/714 example-bearing topics (61.1%)**. This leaves 1,235
blocks and 278 topics unselected. The suite includes 510 curated blocks
in 206 topics (204 also checked for clean strict validation), 107 closed
keyword blocks and 275 positional blocks. Fifteen selections overlap.
These counts measure test selection, not grammar completeness.

Of the 13 marked blocks under `DENSITY CONVOLVE`, 12 now have parser
checks. The remaining block is timing output. Six blocks contain 17
convolution operations; the newly selected six cover setup, layers,
the parameter declaration and result mapping. Two setup headers are
identical in the reference and counted at both original indices. The
separate `LITHO FILE` prose example is tested but is not a marked block.

The last four blocks together validate without diagnostics. Adding the
documented layout-placement header also validates. Adding the ASCII
results-database header instead produces `semantic.check_map.format_conflict`
at the OASIS mapping: without a new filename, the Check Map restrictions
require the global format. Both parsers assert this diagnostic rather
than treating the assembled example as a clean validation case.

**Real inputs.** An independent text scan found 207 declarations in 49
of 205 files. Grouped by source file, all 207 retained their original
names and bracketed text. Python and both native Release builds agreed
on the trees and offsets, round-tripped the declarations and returned
no strict validation diagnostics on the isolated declarations. None of
the source files was modified.

The two complete files with declarations and at most 6,000,000 bytes
totaled 9,661,276 bytes. Their 13 declaration names and bodies matched
source slices and offsets in the full Python trees. Python, MSVC and
GCC agreed on all 5,157 ordered diagnostic codes, severities and ranges
with strict validation, includes off and external classification off.
Agreement does not mean the inputs were diagnostic-free.

Strict parsing across all 205 files was unchanged in MSVC and GCC:
187 clean files, 16 opaque Tcl cases and two unterminated property
blocks. Separate strict validation with includes and external
classification disabled produced 819,983 diagnostics: 47 files had
none, three had only non-errors and 155 had at least one error.
Both builds agreed on every ordered diagnostic code, severity and range.

**Regression tests.** Python passed 1,609 tests without skips, with
the external reference, native executable and one real integration
input configured. MSVC and GCC Release builds each passed 19/19 CTest
groups. The public parity checks matched all 12,802 trees, strict
parse outcomes and validation code/severity multisets. All 12,002
clean inputs round-tripped. This includes an error-recovery fix for
the directive classification of an incomplete LITHO FILE header.
Without the reference, both builds correctly skipped the seven
manual-dependent groups.

**Conditional checks.** An in-memory truth-table audit used two independent
switches. Each switch could be required on, required off or unconstrained
at each of two sites. The 81 pairs were checked for duplicate names and
forward references to a mixed-kernel definition, in ordinary and strict
mode (324 cases). Python and both native builds matched the expected
severity and source range, including disjoint and partially overlapping
conditions.

**Unselected blocks.** A separate read-only screen of the other 1,235
marked blocks compared Python and MSVC in strict parse mode, without
including these inputs in coverage. Both accepted 755 blocks (750
matching trees and five differences), both rejected 472, and eight
differed on acceptance. The 13 differences were reports or other
output (seven), netlist fragments (three), connectivity scripts (two)
and a worked calculation (one). A separate Python round-trip mismatch
was warning text. Neither agreement nor acceptance by itself proves that
a block is a valid standalone rule file.

## Density and convolution: 2026-12-13

The suite selects **871/2,112 whole blocks (41.2%) in 436/714 topics
with examples (61.1%)**. That leaves 1,241 blocks unselected and 278
topics without a selected block (45 operations, 233 specifications).
These are test selections, not percentages of SVRF syntax implemented.

| Evidence | Blocks | Topics |
| --- | ---: | ---: |
| Curated whole decks | 504 | 206 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 275 | 153 |
| Distinct union | 871 | 436 |

Fifteen blocks overlap. Of the curated blocks, 199 must also pass strict
validation without diagnostics as written. The new topic is
`DENSITY CONVOLVE`: six complete blocks contain 17 such operations.
Tests check the input, window dimension and named parameter block
against the original source and check that the formula is not an input
layer. Only one of these six blocks is a standalone positive validation
case. The others refer to external layers or use a feature flagged as
limited. The inline `FILE` tests use synthetic data. They check bracket
boundaries and preservation, not the entire kernel language.

For the eight previously selected `DENSITY` blocks, the formula checks
now compare three calculations and nine `AREA` calls with their original
source fields and offsets. A separate matrix covers 42 cases in each
diagnostic mode, including all eight ordinary density math functions at
four arities. Two complete option templates in the Macros chapter also
round-trip in both parsers. They are not marked dictionary examples.

**Real inputs.** Of 205 files, 130 contained the word `DENSITY`. None
matched a whitespace-separated `DENSITY CONVOLVE` pair in a case-insensitive
text scan. On all 38 density candidates of at most 1,000,000 bytes
(6,239,160 bytes total), Python and the MSVC and GCC builds matched on
276 density operations, their fields and offsets, and all 72 ordered
strict diagnostic codes, severities and ranges. This includes 284 grids,
278 other geometry options, 436 reports, 58 calculations and 108 `AREA`
calls. None of the 72 findings was a density diagnostic.

No original operation in that subset had an attached option macro.
In two files, replacing a literal `WINDOW` with a newly defined option
macro in memory preserved the number of density operations and ordered
diagnostic codes and severities. Each modified input produced the same
density fields, offsets and diagnostic ranges in all three implementations.
No sample files were changed.

**All 205 files, native builds.** MSVC and GCC agreed on the status,
diagnostic codes, severities and offsets of the strict parse-only run:
187 clean files, 16 with `parser.tvf.opaque_tcl` and two with
`parser.property.unterminated`. This matches the earlier breakdown;
neither parser evaluates arbitrary Tcl. The separate strict validation
run disabled includes and external classification. It found 819,983
ordered diagnostics across the corpus, all matching between builds;
155 files had at least one error. The validator reported the 18 fatal
parse findings as `validation.parse_error`; it reported no lexer error.

Against C `d888ff2`, 49 files changed. Comparing diagnostic code,
severity and offsets with multiplicity, 1,490 references were added
and none removed. Of these, 1,444 were conditional and 46 undefined.
An independent source-prefix check located 942 after `INSIDE OF LAYER`
and 506 inside `AREA(`, including all 46 undefined references. Another
30 had a nearby density keyword; the other 12 were not classified.
These counts locate references, not distinct missing definitions or
confirmed defects. The comparison did not resolve external symbols or
prove which conditional configurations are active.

For the 38-file subset, strict validation took 25.891 CPU seconds in
Python and 0.547 / 0.578 seconds in MSVC / GCC. The two native builds took
63.656 / 70.156 CPU seconds for all 205 files. These are single runs
during concurrent testing. Python timed only in-memory validation,
whereas the native processes included file I/O and diagnostic JSON
serialization. Do not use the timings as an isolated speed ratio.

**Regression tests.** Python passed 1,600 tests without skips with the
reference, native executable and a representative integration input
configured. Both Release builds passed 19/19 CTest groups. Without the
reference, each build reported the seven worked-control groups as skipped.

**Cost of validation.** Median process CPU milliseconds per generated
deck before / after these changes:

| 96 checks per deck | Python | MSVC Release | GCC Release |
| --- | ---: | ---: | ---: |
| COPY | 23.438 / 23.438 | 0.488 / 0.326 | 0.814 / 0.814 |
| Explicit density grid, boundary and gradient | 54.688 / 65.104 | 1.139 / 1.465 | 1.302 / 1.790 |
| Same options supplied by a macro | 39.062 / 44.271 | 0.814 / 0.977 | 1.139 / 1.465 |
| Density calculation after grid options | 44.271 / 62.500 | 0.977 / 1.302 | 1.628 / 1.790 |
| Convolution with a named parameter block | 57.292 / 62.500 | 1.139 / 1.302 | 1.628 / 1.628 |

Baselines were Python `a6e7f41` and C `d888ff2`. Revision order alternated
over five measured batches after warm-up. Python performed six in-memory
strict validations per batch. Each native process read and validated the
deck 96 times. All timed decks had zero diagnostics on both revisions,
but the earlier parsers did not retain or validate the same fields.
The added checks cost CPU on the density workloads; concurrent tests
and the coarse process timer limit comparisons of small differences.

## Macro call continuations: 2026-12-11

A matrix checks 54 ways to split a known `CMACRO` call across whitespace
and comments, with either a valid actual or a provable division by zero.
The tests also check the retained assignment, rule, device option or
preprocessor arm after a call. The four positive numeric-argument examples
from the Macros chapter are reflowed without changing their tokens; both
parsers must preserve their trees and diagnostic outcomes. These are not
additional marked dictionary examples.

A raw scan of 205 real files found macro keywords in 70 but no candidates
for the specific line splits being tested. On the three files of at most
350,000 bytes that contain the keywords, the two Release builds and Python
agreed on all 123 strict diagnostic ranges with include and external
discovery disabled. Two of the 72 parsed calls met the reflow criteria:
a single-line `CMACRO` with a unique preceding definition, a complete
argument list and unprotected source text. Moving their last actual to the
next line in memory preserved each implementation's canonical output or
normalized AST and the diagnostic codes and severities. All three agreed
on the reflowed diagnostic ranges. The original files were not modified.

Median process CPU milliseconds per generated deck:

| Input and comparison | Python | MSVC Release | GCC Release |
| --- | ---: | ---: | ---: |
| 96 layers and single-copy checks, before / after | 59.375 / 54.688 | 1.074 / 1.074 | 1.562 / 1.562 |
| 96 single-line `FMACRO` calls, before / after | 45.312 / 42.188 | 0.977 / 0.977 | 1.562 / 1.562 |
| Same calls, single-line / multiline on the new parsers | 39.062 / 37.500 | 0.781 / 0.977 | 1.172 / 1.270 |

Baselines were Python `a6e7f41` and C `d888ff2`. Five measured batches
alternated the order after warm-up. Each Python batch performed ten
in-memory strict validations; each native process read and validated the
deck 160 times. All timed inputs were valid. The test suites ran
concurrently, and the same single-line input varied between phases; these
measurements do not establish a general speed change.

## Numeric macro arguments: 2026-12-10

Five examples from the Macros chapter distinguish numbers, bare names,
parenthesized constant expressions and a deliberately invalid use of a
variable inside an expression. The test reads these examples from the
optional reference at runtime; it uncomments the indicated negative call.
They supplement, but do not increase, the marked dictionary counts.

A four-world truth table checks which of two guarded definitions a call
can reach in 100 cases across both validation modes. Other regressions
cover expression grouping after formatting, caller locations across an
include, and a 64-level chain that forwards every argument twice at each
level. The latter expects one finding without enumerating all call paths.

A same-line text scan across 205 real files found no candidate for a
parenthesized numeric macro argument. All three files of at most 350,000
bytes with a textual macro call were also parsed: they contained 72
`MacroCall` nodes but no `MacroNumericArgument` nodes. Python and both
native builds agreed on the codes, severities and offsets of their 123
strict diagnostics with include expansion and external classification
off. This subset checks compatibility, not real-file coverage of numeric
macro arguments; a text scan alone cannot rule out multiline cases.

Median process CPU milliseconds per generated deck, before / after:

| Input | Python | MSVC Release | GCC Release |
| --- | ---: | ---: | ---: |
| 96 layers and 96 single-copy checks | 36.458 / 36.458 | 0.814 / 0.814 | 1.302 / 1.302 |
| 96 calls forwarding a grouped constant into a division | 23.438 / 31.250 | 0.488 / 0.814 | 0.814 / 1.139 |

Baselines were Python `2b4b9ee` and C `f84ae26`. Five measured batches
after warm-up alternated revision order. Each Python batch ran six
in-memory strict validations; each native process read and validated the
input 96 times. Neither version reported diagnostics on these inputs.
Regression tests ran concurrently. The additional checks cost CPU on the
macro-heavy deck; the unchanged control and the coarse process timer do
not establish a general speed change.

## Trace comparison validation: 2026-12-10

The two implementations now reject the duplicate override in the LVS Cell
List discussion, at the second source-property field. They also reject
the two Trace Property examples that mix programmed and built-in rules for
one device, at the later selector. A fourth prose block puts a typed
program inside a macro; it parses without treating its parameters as
layer references. These are additional checks on prose examples, not
additional *marked* examples in the coverage inventory below. Separate
tests retain the 19 selected comparison blocks (35 statements) and the
numbered program from the trace-language chapter.

An independent four-world matrix varies the preceding rule, a tracing
cutoff and a case-sensitive comparison setting. The expected conflict is
computed by set subtraction, not from either parser. Each implementation
is checked on 125 configurations in permissive and strict modes. Separate
cases cover scoped versus basic rules, source SPICE parameters, subtype
and primitive case, list declarations, mixed programs, includes and
recovery without interpreting balanced program text as SVRF.

Across 205 real inputs, 19 contained a textual trace-statement candidate.
On these files, Python and both Release C builds agreed on the fields
and positions of all 8,173 parsed trace statements. An independent
source-slice check covered 13,344 device-type and subtype fields. The
10,395 strict diagnostics also matched by code, severity and range with
includes and sibling classification disabled; none were trace findings.
The remaining 186 files produced 1,555,082 top-level statements in an
MSVC recovery parse, with no trace node at any depth. The corpus shows no
new trace findings; it cannot stand in for the negative manual examples.

The full Python suite passed 1,561 tests, with no skips when the external
reference, native executable and representative integration input were
configured. CTest passed 15/15 groups on each of MSVC and GCC. Without
the reference, both builds marked the five worked-control groups skipped.

Median process CPU milliseconds per file, before / after this change:

| Input | Python | MSVC Release | GCC Release |
| --- | ---: | ---: | ---: |
| 96 layers and 96 single-copy checks | 29.948 / 29.948 | 0.610 / 0.610 | 0.854 / 0.854 |
| 128 basic comparisons and 128 list-specific overrides | 84.635 / 100.260 | 1.099 / 1.343 | 1.343 / 1.465 |
| Smallest real file with a textual trace candidate | 210.938 / 210.938 | 4.883 / 4.557 | 4.557 / 4.883 |

Baselines were Python `338b55f` and C `1033367`, built from clean source
archives. Five measured batches after warm-up alternated revision order;
the regression suites were not running. Each Python batch performed 12
in-memory strict validations per synthetic input, or four for the real
file. Each native CLI process validated the synthetic file 128 times or
the real file 48 times, including startup and file I/O. Both revisions
produced no diagnostics on the synthetic decks and the same two on the
real timing input. The trace-heavy case cost about 18% more CPU in
Python. The native differences are one or two timer increments per batch;
the real-file measurement is not a corpus-wide performance estimate.

The measurements above predate invocation-aware validation. At that
checkpoint both implementations missed a duplicate introduced by a macro.
The regression now compares an unused definition, a call before an
explicit comparison and a forwarded call after it. Repeating the first
call in the reference's complete macro example must report a duplicate at
the new call's device argument. A separate four-world oracle checks guarded
calls and tracing cutoffs in 25 combinations in each of two strictness
modes. The source AST is not expanded. None of these probes changes the
marked-example coverage counts below.

With the call checks enabled, the Python suite passed 1,566 tests without
skips. A follow-up smoke test selected all three real files under 350,000
bytes containing both a textual macro call and a trace, virtual-connect or
LVS cell-list candidate. Python, MSVC and GCC agreed on the order, code,
severity and offsets of all 123 strict diagnostics with includes and
external classification disabled. This subset is not a new timing result
or proof that each file invokes a configuration-producing macro.

## Direct manual evidence: 2026-12-10

The suite now selects **865/2,112 whole example blocks (41.0%) in
435/714 example-bearing topics (60.9%)**. This is direct example coverage,
not a language-conformance percentage. The 279 topics with no selected
example comprise 233 specification statements and 46 operations.
Another 115 dictionary topics have no marked examples.

| Evidence | Blocks | Topics |
| --- | ---: | ---: |
| Curated whole decks, including specified negative cases | 498 | 205 |
| Closed keyword choices | 107 | 90 |
| Simple positional statements | 275 | 153 |
| Union | 865 | 435 |

Of the curated blocks, 198 are standalone positive validation cases.
Eleven positional and four closed-choice blocks also belong to the curated
set. Relative to the December 8 inventory this adds **19 distinct blocks
and eight topics**. Nine virtual connection settings and LVS cell lists
contribute 23 curated blocks. The source-driven tests check net spellings,
quoted names, selectors, flags, count values and source ranges. Twenty-two
blocks validate as written. The other block deliberately mixes `PORTS ONLY`
with incompatible options in two statements; both diagnostics must point
at the prohibited option. The incomplete incremental example with an
ellipsis is excluded. A duplicate concrete cell name in the description
of LVS cell lists is a separate negative test, not a 24th marked block.

**Independent configuration checks.** For both diagnostic modes a
four-world oracle grades two independently guarded providers (depth and
list declaration), a guarded use and both declaration orders: 500
mode/deck pairs. Another 50 check duplicate literal membership in
overlapping and disjoint branches. The reference grammar does not supply
physical hierarchy or wildcard expansion results; these checks make no
claim about connectivity in an actual layout.

At the virtual-connection checkpoint both implementations still accepted
the separate prose example that disallows two `TRACE PROPERTY` overrides
of the same source property in one LVS cell list. That separate check is
now covered in the [trace comparison results](#trace-comparison-validation-2026-12-10).

**Isolated validation.** Python now has an explicit `classify_external=False`
option in addition to `follow_includes=False`. The matching C CLI options
are `--no-classify-external --no-includes`. The distinction matters: on a
named file, disabling only includes in Python can still turn an undefined
reference into a companion or external candidate without moving the error.
The isolated mode preserves the real input filename and source coordinates
without scanning siblings.

In 24 real files a source scan found 22 candidate `VIRTUAL CONNECT COLON`
and five candidate `VIRTUAL CONNECT NAME` lines. The positioned MSVC and
GCC trees both contained 20 active colon settings and three active name
statements with six net-name fields. Their values and ranges matched the
source rows; four textual hits were not active directives. These inputs
do not exercise all selectors or options.

The two Release C builds emitted identical positioned trees for all
1,559,148 top-level statements in all 205 files. Compared with the
previous native release, exactly three files changed. Removing only the
`VIRTUAL CONNECT NAME` argument representation from the three changed
statements made their old and new positioned trees identical.

Python's recovery parse also matched GCC's normalized statement trees
for every file. In a separate strict pass with include following and
sibling classification both disabled, Python, MSVC and GCC agreed on
all 818,493 diagnostics, in order, by code, severity and source range
(lines, columns and offsets). This is cross-implementation agreement,
not a claim that the real inputs validate cleanly in isolation.

The Python suite passed 1,549 tests with the manual, native executable
and representative integration input enabled; none were skipped. MSVC
and GCC each passed 13/13 CTest groups. Without the manual, CTest marked
all four manual-dependent control groups skipped in both builds.

**Cost of the extra checks.** Median process CPU milliseconds per synthetic
deck, comparing the published parser to this revision:

| Input | Python before / after | MSVC before / after | GCC before / after |
| --- | ---: | ---: | ---: |
| 128 layer declarations and 128 single-copy rules | 93.75 / 89.84 | 1.95 / 1.95 | 3.42 / 3.42 |
| 128 LVS lists, 128 scoped net selections and three controls | 101.56 / 117.19 | 2.44 / 1.95 | 3.91 / 3.42 |

Both inputs validated cleanly. Five measured batches alternated revision
order after warm-up. Each Python batch timed four in-memory strict
validations; native Release CLIs processed the same file 32 times per
batch with includes and classification off. Native timings include startup
and I/O. Other verification ran concurrently. The virtual-heavy Python
case took about 15% more CPU with located fields and guarded validation;
the native differences are within one timer increment per batch. These
figures do not establish a general speedup.

Two real files under 64 KiB containing active `VIRTUAL CONNECT NAME`
statements also validated without diagnostics on both revisions. Median
CPU milliseconds per file (before / after) were 4.883 / 4.883 for Python,
0.229 / 0.244 for MSVC and 0.488 / 0.488 for GCC. Five batches after
warm-up alternated revision order, with 32 in-memory validations per
Python batch and 1,024 file validations per native CLI batch. These two
small files are not a timing sample for the full corpus.

## Direct manual evidence: 2026-12-08

This audit uses two separate denominators. The dictionary indexes 760 distinct
primary commands from local usage lines (771 of 829 dictionary topics). Of
those commands, 162 have closed keyword contracts, 224 have minimum positional
counts, and 374 have neither in the generic dictionary. Dedicated parsers and
validators can provide additional coverage beyond those contracts.

In the same reference, 714 topics contain 2,112 marked example blocks. Some
blocks are output, other languages, or fragments rather than complete SVRF.
The conformance suite now checks **846 whole example blocks across 427
topics**. The following counts refer to the topics that have marked examples:

| Topic kind | With examples | At least one selected | No whole example selected |
| --- | ---: | ---: | ---: |
| Specification statements | 571 | 330 | 241 |
| Layer operations | 143 | 97 | 46 |
| Total | 714 | 427 | 287 |

That leaves 287/714 topics (40.2%) without a selected whole example.
At block level, 846/2,112 (40.1%) are selected and 1,266 are not. The unit
is a marked block on a topic page, not a unique text or grammar production.

The curated group contains 475 examples across 195 topics, including
176 self-contained positive validation cases.
Two independent selectors add 107 closed-choice blocks from 90 topics and
275 single-line positional blocks from 153 topics. Eleven positional blocks
overlap the curated set. Selection uses local usage forms and source fields,
never the tested parser's output. All selected blocks parse in Python and
both C builds; open argument checks do not assert semantic validity.
Keyword-only blocks also pass strict validation. The resulting 59.8% is
topic-level evidence, **not the fraction of the SVRF language implemented**.
Of the 46 operation topics without a selected whole example, 38 have a
`DFM` primary prefix. Of the 241 specifications, 92 have an `LVS` prefix
and 55 a `PEX` prefix. All builds reject the first `INTERNAL` example, whose printed comparison
has whitespace between `<` and `=`. The prose discusses a dimensional
check, not a report. Whether this is a typesetting issue or intended
syntax needs independent confirmation; the audit does not silently join
the tokens. A scan of all marked blocks, excluding line comments and
double-quoted strings, found no second occurrence of a spaced `< =` or
`> =`. Another 115 dictionary topics have no marked example at all.
Of those 115, 57 have a local usage line and 58 do not. Among the 287
example-bearing topics without a selected block, the primary command has
a generic closed-choice contract in 58, a minimum positional count in
103, and neither in 126. These are topic counts, not another 287 distinct
commands; dedicated parsers are not graded by that classification.

**Source, layout and LVS controls.** Six previously unselected topics each
contributed one full block. The `SOURCE PATH` and `SOURCE SYSTEM` tests
distinguish a format, a quoted filename and a quoted primary cell. The
`LAYOUT RENAME CLONE` and `LAYOUT RENAME ICV` tests check both input-file
spans and the rename setting. The `LVS ABORT ON SUPPLY ERROR` and
`LVS ABORT ON SUPPLY SHORT` tests check the declared supply names and
each switch in source order. All six pass strict validation, tree and
format/reparse checks in Python and both native builds. These are example
checks, not six new syntax implementations. The `LAYOUT PATH2` and
`LAYOUT PRIMARY2` blocks contain omission markers and were not counted.
The three CTest jobs labelled `worked-controls` run independently. With
the reference unset all three were reported as skipped, on both compilers.
At that checkpoint, both parsers accepted a `SOURCE SYSTEM` without its
required path and a repeated system declaration. The source-input
regression suite now checks both constraints and CNET's single-directory
limit against an independent four-configuration truth table. It also
checks filename spelling and diagnostic ranges across includes.

**Statement conditional depth.** Python previously parsed the 104-level
case but failed at 112. The statement parser now uses an explicit stack,
including when computing whether a conditional can continue a DFM fill
specification. At the default interpreter recursion limit the parser
round-trips 1,200 nested choices alternating then/else arms and preserves
all header and closing offsets. The shared-rule and shared-property cases
own independent 200-deep bodies. A bad inner statement recovers without
losing its alternative or the next declaration; a missing final
`#ENDIF` is reported at EOF. The general expression grammar is not part
of this depth claim.

An independently graded test placed good, bad or mixed top-cell values
under 11 nesting depths through 200 and ran both validation modes. Python,
MSVC and GCC matched all 66 expected results, including severity and
use-site range. At depth 256 the C builds reported the configured nesting
limit, not a name error. On 512 separately generated shallow decks, both
parse modes matched the pre-change Python snapshot in all 1,024 runs:
639 returned identical positioned trees and ordered diagnostics; 385
raised the same syntax error and location.

Additional checks nested RDB mapping rows, net-area-ratio report clauses,
DFM fill clauses and plaintext protected rule bodies at depths 1, 32 and
200. All 12 trees, format/reparse results and ordered strict diagnostics
matched Python and both C builds. The fill input deliberately had no
shape primitive and reported `semantic.dfm.shape_primitive`; the other
three inputs were clean at every depth.

Median process CPU milliseconds per synthetic deck for Python strict
parsing, alternating old and new processes. Six timed batches per input
and revision followed warm-up; other verification jobs ran concurrently.

| Input | Previous | Current |
| --- | ---: | ---: |
| 512 flat layer declarations and copies | 99.61 | 93.75 |
| 64 independent statement conditionals | 30.27 | 30.27 |
| 96 nested guards around one declaration | 18.07 | 11.96 |

The observed difference is clearest on the nested input. These are not
end-to-end timings on production rule decks. Deep trees still retain
overlapping source text: the 1,200-guard single-arm input was 19,213
characters, while its guard nodes stored 11,544,000 characters in total.
This is a character count, not a process-memory measurement.

The full Python suite passed 1,529 tests with no skips with a local
reference, native executable and representative integration input.
MSVC and GCC each passed all 11 CTest groups. The 205-file corpus
comparison against GCC matched all 1,559,148 normalized top-level
statement trees and 818,493 ordered strict diagnostic tuples. The same
comparison also passed with Python's default recursion limit throughout.
No file was skipped; include expansion and external-name classification were off.
All 604 independently graded layout fields and ranges still matched
the source. Source fingerprints: Python `f1ddd1812df3fb5a` (182 files),
C `c422de7ec9bc994e` (135 files, including build configuration). This
checkpoint changed CTest registration, not the native grammar.

**Top-cell names.** The worked `SOURCE PRIMARY` block now has a strict
validation, round-trip and source-derived name/span check. Its optional
argument is not the same as a missing mandatory layout top cell. The
previous implementation rejected an omitted source name, accepted two
source names, and represented the name as a scalar token rather than
preserving the bare/quoted distinction in the tree.

The `VARIABLE`, `LAYOUT PRIMARY`, `LAYOUT PRIMARY2` and `SOURCE PRIMARY`
entries distinguish a single string from a layout name without whitespace.
The two matrices below use independent truth tables. A match means exactly
the expected code, severity and use-site offsets, including when no finding
should be emitted. Previous means the placement/dual-layout checkpoint.

| Matrix (permissive and strict combined) | Cases | Clean | Previous MSVC / GCC matches | Current Python / MSVC / GCC matches |
| --- | ---: | ---: | ---: | ---: |
| Preprocessor branches and prior values across three primary directives | 864 | 376 | 376 / 376 | 864 / 864 / 864 |
| Macro-local runtime choices, inherited values and parameter shadowing | 272 | 98 | 98 / 98 | 272 / 272 / 272 |

Across the matrices there were 504 errors and 158 warnings. A bad value
on all reachable paths is an error; if only some paths are bad it is a
warning in permissive mode. A quoted use, a literal bare name and an
unknown environment value are not rejected because a different variable
or an inactive branch happens to be invalid. Additional cases check
declaration order across includes, a plaintext protected use with CRLF
source offsets, a known numeric alias chain, and an `ELSE IF` with three
distinct outcomes. No netlist, top-cell lookup or Tcl execution is involved.

A separate cross-check generated 512 nested four-switch configurations
and ran each in both modes. A truth table selected the visible local or
global value in each of 16 possible worlds. Python, MSVC and GCC matched
all 1,024 expected outcomes: 120 clean, 407 warnings and 497 errors.

Median process CPU seconds per generated deck of 256 macros, with one
warm-up, three measured passes and 16 inputs per native process. The
compiler order alternated and other verification jobs ran concurrently.

| Input | Work | MSVC previous / current | GCC previous / current | Current Python |
| --- | --- | ---: | ---: | ---: |
| Valid source variable and quoted layout name | Parse | 0.0039 / 0.0039 | 0.0088 / 0.0078 | 0.1406 |
| Same valid input | Validate | 0.0059 / 0.0049 | 0.0078 / 0.0078 | 0.3281 |
| Invalid conditional layout name | Parse | 0.0029 / 0.0049 | 0.0078 / 0.0078 | 0.1875 |
| Same invalid input | Validate | 0.0039 / 0.0059 | 0.0088 / 0.0088 | 0.2812 |

The previous builds missed all 256 invalid names. Both current builds and
Python reported all 256 in strict mode. These timings do not establish a
general performance improvement.

At the preceding top-cell checkpoint the full Python suite passed 1,522 tests with no skips (local reference,
MSVC executable and one representative integration input configured). Both
MSVC and GCC passed all eight CTest groups. Production source fingerprints:
Python `bfa3f672a1250c9f` (182 files), C `839ee7c3a2bfee73` (135 files).

Across all 205 external files, MSVC and GCC produced identical spanned
statement streams and ordered strict diagnostic streams (CRLF/LF transport
normalized, include expansion and external-name classification disabled).
Compared with the preceding native build, 186 files had unchanged trees;
the other 19 each had one changed `SOURCE PRIMARY` statement. In all
three implementations, its quoted name, case and source offsets matched
the original text. No unrelated tree change or strict diagnostic change
was found. Sixteen of those 19 files stopped in strict mode at a TVF
command that requires Tcl evaluation, in both versions; the field check
used recovery-mode trees and does not count them as strict parse successes.

Direct Python-to-GCC comparison matched all 1,559,148 normalized top-level
statements and 818,493 ordered strict diagnostic tuples. None of the 205
files was skipped. The sample top-cell names were quoted; the negative
variable-substitution evidence comes from the separate tests above.

At the top-cell checkpoint, all three implementations accepted a declared
`SOURCE SYSTEM` without its required path, a duplicate system, and two
paths for CNET. They correctly accepted multiple SPICE inputs and rejected
an unsupported format. An unquoted mixed-case `SOURCE PATH` filename was
folded to uppercase. These probes motivated the subsequent source-input fixes.

At the earlier top-cell checkpoint, a conditional-depth probe found a parser limitation, not a
variable-value discrepancy. With the interpreter's default recursion
limit, a nested conditional deck parsed at depth 104 but raised
`RecursionError` at 112 in the Python statement parser; at depth 128,
validation reported `validation.unexpected_parse_error`. Both C builds
produced the expected top-cell finding through depth 200. Isolating stages
showed that Python semantic validation, formatting and AST serialization
still worked at the default recursion limit when given the 200-deep tree.
The test does not justify changing the process-wide recursion limit.

**Earlier checkpoint: placement and the second layout database.** Three more marked examples
have source-derived field and span checks. The placement example and the
two-database example validate as written. The standalone `LAYOUT BUMP2`
example parses and round-trips, but omits its three required companions:
the test checks the three diagnostics instead of counting it as a valid deck.
Omission markers and translator command lines are not counted as SVRF.

The diagnostic expectations below come from enumerating active branches,
not from treating either parser as the reference. A match includes the
diagnostic code, severity and source range for the entire input. Previous
means the preceding path-width/extension checkpoint. Each native compiler
was checked separately; current Python matched every expectation as well.

| Independent matrix | Cases | Expected clean | Previous C matches | Current C matches |
| --- | ---: | ---: | ---: | ---: |
| Placement vs. global, primary-file and secondary-file magnification | 896 | 448 | 448 | 896 |
| Secondary path, primary cell, format and optional bump across guards | 1,000 | 24 | 24 | 1,000 |
| Two LEFDEF filenames, per database and active branch | 200 | 64 | 64 | 200 |
| Constant-only width and extension arithmetic | 1,504 | 324 | 1,180 | 1,504 |

The first three rows cover both permissive and strict validation. Standalone
axis factors do not conflict with placement; uniform `MAG` and `MAG AUTO`
do. A primary path cannot satisfy a secondary LEFDEF input requirement.
The last row corrects an earlier oracle: an SVRF variable is not permitted
in these positive integer constant positions, even if its current value is
known. The previous build incorrectly accepted 324 variable expressions.
The same distinction is tested for placement and global `BUMP2`; signed
per-file `BUMP` and ordinary magnification are separate controls.

Median process CPU seconds per synthetic deck (one warm-up, three measured
runs, 16 inputs per native process, alternating compiler build order; other
verification jobs ran concurrently):

| Input | Work | MSVC previous / current | GCC previous / current | Current Python |
| --- | --- | ---: | ---: | ---: |
| Two databases, 256 pairs of path declarations | Parse | 0.0039 / 0.0049 | 0.0068 / 0.0059 | 0.2344 |
| Same valid input | Validate | 0.0059 / 0.0068 | 0.0078 / 0.0088 | 0.4844 |
| Placement with 256 secondary uniform factors | Parse | 0.0020 / 0.0029 | 0.0039 / 0.0049 | 0.0781 |
| Same invalid input | Validate | 0.0020 / 0.0029 | 0.0059 / 0.0049 | 0.1719 |

Both previous native builds missed all 256 conflicts; current Python and
both native compilers reported all 256. The timings do not establish a
general speedup and do not include reading a physical layout database.

The MSVC and GCC statement streams (including spans) agreed on all 205
external files after normalizing CRLF/LF transport. Against the preceding
native build, 204 files had identical trees. The remaining file contained
one each of `LAYOUT PATH2`, `PRIMARY2`, `SYSTEM2` and `BUMP2`: four
changed statements, all independently graded against the source in Python
and both native builds. No other tree change remained after accounting for
those fields. All 205 ordered native strict diagnostic streams were
unchanged with include expansion and external-name classification disabled.
The corpus contained no placement-multiple declaration; evidence for that
feature comes from the manual and targeted tests, not these 205 files.

Direct Python-to-GCC comparison matched 1,559,148 normalized top-level
statement trees and 818,493 ordered strict diagnostic tuples across those
same 205 files. The 604 primary-database control fields were also checked
against the source (153 each of path, cell and format; 145 magnification
controls). Agreement on diagnostics includes existing findings; it does
not mean all sample inputs were semantically clean.

The full Python suite passed 1,516 distinct tests in four disjoint groups
with no skips (local manual, MSVC reference executable and a representative
integration file configured). Both compilers passed all eight CTest groups.
An additional direct run on each build checked the combined case where
LEFDEF and placement both report on one option while a path-width severity
lacks its declaration. Release source fingerprints: Python
`4284479554a6c8af` (181 files), C `0cd59dc78d1f0493` (134 files).

At the placement checkpoint, a prior variable bound to a string containing
a space still passed strict validation as a layout top-cell name. The
top-cell checkpoint above corrects this without splitting or substituting
quoted literals.

**Earlier checkpoint: path width and extension multiples.** Both complete worked examples
now have source-derived field, span, strict validation and round-trip
checks. The two four-word directive heads take one scalar expression in
database units; a known value must be a positive integer. An explicit
severity requires a matching declaration in the same configuration,
independent of source order. A severity at its default level is still
explicit. The exception name and the invalid numeric argument have
independent diagnostic sites. Optional RDB output retains its own
severity and database checks.

A matrix enumerates six sets of active preprocessor branches over two
switches, absent, partial and complete declarations, declaration order
and duplicate settings. The opposite path setting never substitutes
for the requested one. Across permissive and strict mode there are 576
cases: 232 clean and 344 with one expected finding (232 missing
declarations, 112 duplicates; 254 errors, 90 warnings). Both previous C
builds matched only the 232 clean cases. Python and both current C
builds match all 576, including source ranges.

A separate exact-rational oracle checks 1,504 expressions using binary
arithmetic, `MIN`, and `MAX`, with direct constants and prior variables.
It uses exactly representable values, excludes division by zero and does
not assume a rounding convention. There are 648 positive integer results
and 856 invalid results under that checkpoint's expectation. Both preceding
C builds accepted all of them. The implementations at this checkpoint matched
that oracle; its treatment of variables was corrected above.

Median process CPU seconds per synthetic input, using one warm-up and
three measured passes with 16 inputs per native invocation and alternating
build order. Other regression jobs ran concurrently. These measure parser
and validator cost, not database conversion speed.

| Input (128 mutually exclusive choices) | Work | MSVC previous / current | GCC previous / current | Current Python |
| --- | --- | ---: | ---: | ---: |
| Both declarations and severities | Parse | 0.0039 / 0.0039 | 0.0059 / 0.0059 | 0.1406 |
| Same valid input | Validate | 0.0059 / 0.0068 | 0.0088 / 0.0107 | 0.4531 |
| Zero width and missing extension declaration | Parse | 0.0020 / 0.0020 | 0.0039 / 0.0049 | 0.0938 |
| Same invalid input | Validate | 0.0029 / 0.0039 | 0.0068 / 0.0059 | 0.1719 |

Both previous native builds missed all 256 findings in the invalid input.

Across all 205 external inputs, the full spanned statement streams and
ordered strict diagnostic streams agreed between the current MSVC and GCC
builds and the previous GCC build, after CRLF/LF transport normalization.
Direct comparison between Python and the current GCC build matched all
1,559,148 normalized top-level statement trees and 818,493 ordered strict
diagnostic tuples, without expanding includes or classifying external names.
None of the 205 files was skipped. Neither the source scan nor the complete
trees contained either new multiple declaration or its exception name.
Those files supply regression evidence; the manual examples and synthetic
cases establish the new behavior.

The complete Python suite passed 1,508 tests with no skips (local manual,
native executable and a representative sample configured). MSVC and GCC each
passed all eight CTest groups. The measurements group also passed on both
after adding the exact-rational oracle. Production source fingerprints:
Python `56f10714b78582bd` (180 files), C `82ec23a93ac02fb5` (133 files).

At that checkpoint, zero, a fraction, a duplicate placement setting, and
conflicts with global magnification or per-file `MAG` on either input still
passed. The placement checkpoint above addresses those failures.

**Layout input controls.** Four complete `LAYOUT MAGNIFY` examples, four
`LAYOUT PATH` examples, one `LAYOUT PRIMARY` example and four `LAYOUT SYSTEM`
examples now have independent field checks, strict validation and formatter
round trips. A scalar equation, a deck with explicit omissions, translator
inputs and shell commands are not counted. In particular, the manual uses
`PREC` before `MAG AUTO` on one file; a parser that enforces the order of
the options in the usage line would incorrectly reject that example.

The tests distinguish literal filenames from standard input, scalar from
axis magnification, and positive scalar precision from a pair of positive
integers. They check that following assignments, rule names, arithmetic and
embedded includes keep their own source ranges. A separate matrix crosses
the guards of a file, the global magnification and the layout format, along
with option type and statement order. It exercises 512 configurations in
each of strict and permissive validation. Without a layout engine, these
checks do not establish database contents, licensing, grid conversion or
which cell would actually be selected.

The matrix expects 1,344 diagnostics at exact option ranges (1,008 errors
and 336 warnings), and 80 configurations with no diagnostic. Each previous
C build matched only those 80. Python and both current C builds matched
all 1,024 configurations, including diagnostics for late declarations and
no false positives on disjoint branches.

A second matrix crosses eight option spellings in both positions, on one
file or two files and with a space or line break. It checks file ownership
in all 256 trees and the exact ranges of 40 conflicts. This test caught a
shared mistake: a wrapped `BUMP -2` was becoming a separate subtraction.
The attached sign now stays with the option; an independent `BUMP - 2`
row is still available as an expression.

Median process CPU seconds per input, after one warm-up and three measured
passes. Each native invocation processed 16 identical inputs; build order
alternated. Python reused one imported process. Regression jobs were also
running, so small timing differences should not be treated as speedups.

| Synthetic input | Work | MSVC previous / current | GCC previous / current | Current Python |
| --- | --- | ---: | ---: | ---: |
| 512 two-file statements with five options each | Parse | 0.0049 / 0.0078 | 0.0088 / 0.0088 | 0.3281 |
| Same input | Validate | 0.0059 / 0.0088 | 0.0078 / 0.0078 | 0.6250 |
| 256 files with a possible global `PLACE` conflict | Parse | 0.0020 / 0.0020 | 0.0039 / 0.0059 | 0.0938 |
| Same input | Strict validation | 0.0020 / 0.0039 | 0.0059 / 0.0049 | 0.1562 |

The multiple-file input is valid. The previous native builds missed all
256 conflicts in the second input. These are parser measurements, not
layout-tool runtimes.

At the layout-input checkpoint, the Python suite passed 1,502 tests with no skips. Both Release
compilers passed all eight CTest groups. The standalone C API test checks
file ownership, the precision ratio and the location of a conditional
conflict; the isolated Python package also parses, validates and formats
without importing tests. Production fingerprints (normalized line endings):
Python `288a70d93c735f3f` (180 files), C `efce08eec754434b` (133 files).

An independent line reader found 604 simple declarations in 153 of the
205 external inputs: 153 declarations with one double-quoted filename each,
153 quoted primary names, 145 `MAGNIFY AUTO` settings, and 153 layout systems
(152 GDSII, one OASIS). All matched the expected fields and statement ranges
in the complete Python and native trees and in a strict Python replay of
the source rows. The 16 distinct
source spellings were also replayed on the previous builds. The normalized
representation changed for 451 occurrences (all paths, primary names and
magnifications); the system choices did not change.

The two final native builds produced identical full spanned statement
streams and ordered strict diagnostic streams on 205/205 inputs, after
normalizing CRLF/LF transport only. A direct Python/GCC comparison matched
all 1,559,148 normalized top-level statement trees and all 818,493 ordered
strict diagnostic tuples on the same 205 inputs, with no files skipped.
These standalone checks did not expand includes or classify external names.
The actual samples contain no per-file magnification, precision pair,
wildcard error or OpenAccess version in these rows. The manual and
synthetic tests, not the corpus count, support those cases.

That checkpoint distinguished the longer multiple commands from filenames
but accepted invalid bounds and severity settings without the corresponding
declaration. The path-multiple checkpoint above addresses those gaps.

**Layer maps, pin-swap reports and SVDB options.** Eight complete manual
examples have independent field checks, strict validation and formatter
round trips: two for `LAYER MAP`, one for `LVS REPORT PINSWAPPED` and five
for `MASK SVDB DIRECTORY`. Three of the database examples were previously
covered only as positional tokens. The other two marked map blocks contain
explicit omissions and are not counted. The fifth database example puts an
option inside a preprocessor condition; the option belongs to the database,
not to a standalone layer expression.

| Targeted diagnostic matrix | Cases | Previous C, either compiler | Current Python, MSVC and GCC, each |
| --- | ---: | ---: | ---: |
| Layer and type selectors, ranges and output limits | 54 | 16 | 54 |
| Literal device/model and database-mode combinations | 96 | 0 | 96 |
| Options active on all, some or no relevant branches, permissive and strict | 24 | 0 | 24 |
| Total | 174 | 16 | 174 |

The matrix grades codes, severities and exact source offsets, including
cases that should produce no finding. A separate test switches seven
whitespace boundaries independently (128 layouts) and checks every field
and statement extent. Both preceding C builds produced the intended
map on just one layout; Python and both updated builds produce it on all
128. Other tests cover literal names that look like
flags, incompatible options on overlapping versus disjoint branches,
following numeric rule names, and original locations in protected includes.
An additional 1,152-case interval matrix crosses both comparison operators,
four values per endpoint and both source selector positions. All three
implementations matched its 1,712 expected diagnostic codes and ranges.
These are parser and validator checks, not LVS comparison or geometry runs.

Seconds of process CPU per input (median of three measured passes after
a warm-up). Native builds alternated order; each invocation processed 24
copies for the plain map and pin-report sets, four for the wrapped and real
inputs. Python used one already-imported process. Concurrent regressions and
timer granularity limit the significance of small differences.

| Input | Work | MSVC previous / current | GCC previous / current | Current Python |
| --- | --- | ---: | ---: | ---: |
| 4,096 single-line literal maps | Parse | 0.0156 / 0.0150 | 0.0182 / 0.0182 | 0.6875 |
| 4,096 single-line literal maps | Validate | 0.0150 / 0.0163 | 0.0182 / 0.0182 | 0.9688 |
| 512 pin reports, one database | Parse | 0.0052 / 0.0039 | 0.0072 / 0.0059 | 0.1562 |
| 512 pin reports, one database | Validate | 0.0078 / 0.0052 | 0.0091 / 0.0059 | 0.3594 |
| 512 wrapped constraint maps | Parse | 0.0117 / 0.0078 | 0.0234 / 0.0156 | 0.1562 |
| 512 wrapped constraint maps | Validate | 0.0156 / 0.0078 | 0.0195 / 0.0156 | 0.2812 |
| Median-size real input containing maps | Parse | 0.1094 / 0.1094 | 0.1016 / 0.0977 | 3.8750 |
| Median-size real input containing maps | Validate | 0.1250 / 0.1172 | 0.1211 / 0.1211 | 7.4531 |

The previous native builds emitted 1,536 spurious validation findings
on the pin reports and 4,608 on the wrapped maps. The new builds and
Python emitted none. The real input retained 694 rule checks, no parse
diagnostics and three validation findings. No standalone `PINSWAPPED` token
was found anywhere in the 205 inputs, including across command line breaks;
the pin-report evidence is from the manual
and synthetic controls, not from those inputs.

On 205 external inputs, an independent source reader found 534,360 map
rows in 187 files and 53 database directories in 19 files. Every map
matched its statement extent, source layer/type, target fields and all
638 comparison/value ranges. All 53 paths, their 72 options and the
directory statement extents matched as well. MSVC and GCC agreed on the
complete statement streams with spans and on strict diagnostic payloads
for all 205 inputs, normalizing transport line endings only. The preceding
native build had different statement trees on 19 files; strict diagnostic
payloads did not change on any file. Includes and signature-based external
file classification were disabled for the diagnostic comparison.
Comparing the different trees recursively found exactly 53 formerly
generic `MASK` directives at the same ranges, inside four preprocessor
blocks and sixteen TVF script nodes. No field outside those directives
changed.

On those same 205 complete inputs, Python and C matched all fields of
1,559,148 normalized statements and all 818,493 ordered strict diagnostic
tuples (code, severity, start/end line and column, and character offsets).
There were no skipped inputs or mismatched statements. Diagnostics on a
sample are not by themselves proof of a parser error or a valid deck.

The Python suite passed 1,493 tests with the local manual, a real input and
the native executable configured; none were skipped. Both Release compilers
passed all eight CTest groups, including the independent C API checks.

An isolated installation-style check used only the package and the Python
standard library. The standalone C API test also reads the literal model,
conditional database option and precise diagnostic location without a
Python reference checkout. Production fingerprints: Python
`a6a75f047fc34429` (179 files); C `41d17f4a72a9b286` (132 files).

At the preceding map/pin checkpoint, all three implementations missed
invalid layout factors, incompatible or repeated axes, bare wildcard
cell names, mixed standard input and filenames, and global `PLACE` with a
per-file `MAG`. The layout-input checkpoint above addresses those cases.

**Original layers and extraction warnings.** Three complete `LAYER`
examples and five `LVS REPORT WARNINGS` examples now have strict validation,
source-field checks and formatter round trips in Python, MSVC and GCC.
Two warning examples previously had only generic positional checks; the
net increase is six blocks and one previously unselected topic.
All 11,243 distinct real declaration rows from 187 files matched a separate
source reader on layer name, ordered members and full statement range.
The 118,888 occurrences contained 143,425 numeric and 34 named members.
The samples provide evidence for valid declarations, not for rejection.
Negative tests exercise fractional and out-of-range IDs, missing or cyclic
aliases, and duplicates under overlapping versus exclusive conditions.

The warning tests distinguish eight warning types, both placements of
`CELL LIST`, two independent scope toggles and the restricted secondary
label count. They grade 180 type/count combinations and 144 declaration
pairs per validation mode against expected results. These checks describe
rule-file syntax and diagnostics; neither parser runs LVS extraction.

| Targeted diagnostic matrix | Cases | Previous C, exact matches | Current Python, MSVC and GCC, each |
| --- | ---: | ---: | ---: |
| Literal layer IDs, inline or wrapped | 22 | 10 | 22 |
| Original-layer alias rings under two conditional symbols | 125 | 48 | 125 |
| Warning types, maximum counts and label counts | 180 | 0 | 180 |
| Pairs of warning declarations, permissive and strict | 288 | 0 | 288 |
| Total | 615 | 58 | 615 |

Each case checks the full expected multiset of diagnostic codes, severities
and source ranges, including the empty set. Both previous C builds had the
same scores. Separately, the five valid warning-report examples previously
produced seven spurious diagnostics; both current C builds and Python
validate all five without findings. The three original-layer examples were
valid before and remain valid.

No line-start warning-report command candidate was found in the 205 real
inputs, allowing whitespace and newlines between the three keywords.
Report output must not be graded as SVRF: the marked
`LVS REPORT TRIVIAL PORTS` block is a printed warning, whereas the `LVS REPORT PINSWAPPED`
block contains an actual command. Before the pin-report change above,
the latter was treated as a plain report instead of a device-selector directive.
Two of the four marked `LAYER MAP` examples contain explicit omissions.
On a complete synthetic map, moving any one of the five token boundaries
to a new line did not preserve the map at this earlier checkpoint: all three builds returned a
`LayerDef` for a break after `LAYER` and rejected the other four splits.
This is separate from the wrapped original-layer declarations tested above.

**Timing this change.** Seconds of process CPU per input, median of three
measured passes after a warm-up. Native Release binaries alternated order;
each process handled 24 copies of a synthetic input or four of the real
input. Python read one input per pass in an already imported process.
The synthetic rows use strict mode. The real input is the median by size
of the 187 files with a physical original-layer declaration (about 1 MB);
it uses permissive mode. Validation did not expand includes. Other
conformance jobs were running, so differences of a few milliseconds should
not be taken as a general speed change.

| Input | Work | MSVC previous / current | GCC previous / current | Current Python |
| --- | --- | ---: | ---: | ---: |
| 2,048 mixed layer IDs | Parse | 0.0059 / 0.0059 | 0.0078 / 0.0085 | 0.2344 |
| 2,048 mixed layer IDs | Validate | 0.0065 / 0.0059 | 0.0072 / 0.0085 | 0.3594 |
| 1,024 forward aliases and a terminal ID | Parse | 0.0033 / 0.0039 | 0.0052 / 0.0072 | 0.1562 |
| 1,024 forward aliases and a terminal ID | Validate | 0.0039 / 0.0046 | 0.0052 / 0.0072 | 0.2344 |
| 512 warning reports | Parse | 0.0026 / 0.0026 | 0.0046 / 0.0046 | 0.1250 |
| 512 warning reports | Validate | 0.0039 / 0.0046 | 0.0052 / 0.0052 | 0.2500 |
| Median real input | Parse | 0.0977 / 0.0938 | 0.1055 / 0.0938 | 2.9375 |
| Median real input | Validate | 0.1094 / 0.1172 | 0.1289 / 0.1250 | 5.0312 |

The old ID validator missed all 1,023 invalid IDs, and the old report
validator reported 512 argument-shape errors instead of 256 invalid label
limits and 511 repeated declarations. The forward alias chain remained
clean. On the real input all versions returned the same rule count, zero
parse diagnostics and three validation findings.

With the local manual, a real input and the native reference enabled, all
1,480 Python tests passed without skips. Each C compiler passed eight
CTest groups, including 63 output tests, 21 selection tests and 112
measurement tests. Each compared 12,560 public trees, 11,777 clean native
format/reparse cases and 6,481 diagnostic ranges with no differences.
The package also parsed, validated and formatted these two features with
only the Python standard library and parser sources on its import path.
Production fingerprints: Python `14c1fdf688b28e8a` (177 files);
C `0ca14e4f3482b10d` (129 files).

On all 205 real inputs, Python and C agreed on every field of 1,559,148
normalized statements and all 818,493 ordered strict diagnostic tuples
(code, severity, line/column and offset ranges). Includes and external
classification were disabled. MSVC and GCC also produced identical
statement streams with spans and identical diagnostic payloads after
normalizing only transport line endings. Agreement does not mean every
input is valid.

Relative to the preceding native build, all strict diagnostics stayed
unchanged. Exactly 62 conditional blocks had different tree output: only
the spans of 1,622 ternaries and 1,622 branch nodes changed, not their
structure or operands. Each updated span was checked against its physical
question mark and branch bounds. Reparsing changed blocks taken from eight
of the inputs (four distinct source statements) in Python independently
matched the current C ranges at all 232 changed sites in that subset.

**Per-polygon EXTENTS.** All three marked blocks now have independent
checks of the input, output mode, argument and original ranges. They
strictly parse and round-trip; each validates after declaring its external
input layers. They exercise implicit and explicit marker sizes and a
polygon restriction. None exercises `SQUARES`; that mode is checked
separately rather than inferred from the three examples.

The preceding builds treated `SQUARES` as a second input layer, flattened
the restriction to four strings, and exposed marker sizes without source
ranges. A separate raw source reader selected 48 distinct complete
assignments: 192 square modes, 15 restrictions, 80 numeric marker sizes
and 234 variable sizes by occurrence. The corrected trees matched the
source mode, input, value and offsets in Python, MSVC and GCC.
Seven formerly undiagnosed controls now reject malformed syntax or locate
an undefined restriction. No minimum-size error is invented from the
manual's recommendation; geometry and database-unit adjustments are not
executed by either parser.

All modes produce merged polygons, even with an unmerged source. The
property-merge validator now uses this fact for a direct expression, a
named result or a copy. Across 14 targeted inputs the three implementations
agreed on all nine expected findings per validation mode. A mixed input
list containing an unmerged layer and a symbol that is merged on only
one reachable branch do not produce an unconditional finding.

On the 66 external files containing explicit property-merge and extent
operations (547,173,535 bytes), both C compilers matched on all 696,642
strict validation diagnostics with includes and companion classification
disabled. Their codes, severities and ranges were unchanged from the
build without the merged-output fact. None was an unmerged-input finding.
Python independently matched all 28,640 diagnostic tuples on the smallest,
middle and largest file by byte size. The synthetic controls, not this
unchanged corpus, establish that the new validation actually fires.

The whitespace check grades 340 layouts. Four have a complete alias and a
second independently complete physical row; their two statements remain
separate. The others have one operation. Another 676 comparisons check
that adjacent complete operations retain the same trees and spans as
when parsed on their own. Bare `INSIDE` remains distinct from the indivisible
`INSIDE OF LAYER` option. The native API checks original mixed-case mode
spelling, a grouped size, a restriction across CRLF and its diagnostic.

On all 205 external files, MSVC and GCC produced identical statement
streams with source spans. Compared with the preceding native parser,
103 top-level trees changed across 54 files. At the first changed
`EXTENTS` in each comparison there were 2,956 square modes, 697 center
modes and 16 restrictions. The ranges of those operations did not
change; no other structural differences were found outside them.
In particular, an independent scan found 2,764 square modes in 47
files whose input was a parenthesized `EXPAND EDGE` rather than a simple
layer. A replay of all 56 distinct expressions matched each edge, `BY`
distance, grouped input and square mode against the source in all builds.
The 192 simple square modes and these 2,764 account for all 2,956.

A separate check against the original text matched the input, option,
argument (when present) and ranges of all 3,669 observed option-bearing
nodes. These include one center operation on a parenthesized polygon
difference; the difference, its two inputs and the size also matched in
three independent strict replays. This count grades observed nodes, not
every occurrence of a keyword in comments or opaque text.

In the final 205-file comparison, Python and C agreed on every full tree,
all 898,198 rule bodies, 1,559,148 source-aligned top-level statements,
rule order and parse diagnostic codes and ranges. There were 187 files
without parse diagnostics; the other 18 retained their existing diagnostics.
The repeatable source checks matched 1,098 plain operations, 280 centers,
192 simple squares, 15 restrictions and 2,764 squares on expanded edges,
with no unmatched selected occurrences. The Python suite ran 1,274 tests
with three skips and no failures. Both MSVC and GCC passed all five CTest
groups: each matched 11,524 public trees and strict parse outcomes, 10,873
clean format/reparse cases and 5,745 diagnostic ranges. Production source
fingerprints: Python `1ffda5cf63bad5b2`, C `d56b4dffa75f274a`.

A separate strict-parse benchmark cycles equally through the plain,
square, variable-size center and named restriction forms. Timings are
median process CPU milliseconds per generated deck, after one warm-up
and over three measured batches. The Release CLIs processed 32,768
assignments per batch; Python parsed one in-memory deck per measurement.
The benchmark excludes geometry, validation and file generation; other
regressions were running.

| Assignments | Bytes | Python | Prior MSVC | MSVC | Prior GCC | GCC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 16,957 | 140.6 | 3.91 | 4.40 | 4.64 | 4.64 |
| 2,048 | 69,077 | 578.1 | 15.63 | 16.60 | 17.58 | 15.63 |

These small native timing differences do not establish a whole-corpus
speed change.

**WITH WIDTH and NOT WITH WIDTH.** Both constructors take one polygon
layer and one width constraint. Previously, postfix positives produced
a binary node with no right side and postfix negatives became binary
`NOT` with an inputless `WITH WIDTH`. A source reader selected 28,681
positive occurrences in 70 files (2,795 distinct right-hand sides) and
344 negatives in one file (344 distinct right-hand sides). Every distinct
expression now strictly parses in Python, MSVC and GCC with the operation
name, input, ordered numeric or symbolic bounds and ranges from the source.
Across all 205 files both C builds retained the previous parse diagnostics.

The three complete marked blocks contain four width operations. Each
matches the original layer, comparisons, values, grouping and ranges and
round-trips. With their external inputs declared, the positive examples
validate cleanly. The negative repeats a definition when illustrating
two uses; its sole finding points to the original duplicate assignment. Separate
controls cover known edge/error layers, layer sets, scoped scalar values,
both interval orders, impossible bounds and missing fields. The syntax
suite grades 1,152 permutations and word breaks of an interval operation
and 576 pairs of adjacent complete rows.

The whole-file source checker (which uses token boundaries, not the
single-line replay selector) matched all 28,713 selected positive and 344
negative assignments. Across 205 files Python and C agreed on all 898,198
rule bodies, 1,559,148 top-level statements, rule order, parse diagnostics
and protected-block counts. The two C builds also produced identical
statement streams with spans, apart from the platform line terminators.
There were 187 files without parse diagnostics; the other 18 were unchanged.

Compared to the previous native build, 2,739 top-level trees changed in
101 files. The differences were confined to 83,996 width subtrees, with
no change in their overall ranges. A separate source check visited every
observed width node, including nested expressions: 81,288 positive and
5,471 negative operations. It checked the original primary, single input
range, comparisons, and bound/value ranges, as well as the values of
76,376 simple input layers and 95,145 simple bound values. Complex layer
and scalar expressions were checked for ownership and range; those counts
are not a claim that every subexpression was independently evaluated.

With includes and external classification disabled, strict validation on
all 101 files containing an explicit width head (591,338,478 bytes) yielded
the same 700,321 diagnostic tuples in both native builds and the preceding
parser. Python matched all 15,625 tuples on three selected files. None of
the whole-file checks substitutes for the positive and negative validation
controls above. The Python suite ran 1,280 tests with three skips and no
failures. MSVC and GCC each passed five CTest groups, matching all 11,616
public ASTs and strict outcomes, 10,954 clean format/reparse cases and
5,757 diagnostic ranges. Production source fingerprints: Python
`370477c233f75234`, C `0fbcd60a01d13edb`.

Strict parsing on a generated mix of positive/negative and one-/two-bound
postfix assignments gave the following median process CPU milliseconds
per deck. There were three measured batches after one warm-up, 32,768
native assignments per batch, and no validation or geometry. Other
regressions were running; these numbers do not predict whole-corpus speed.

| Assignments | Bytes | Python | Prior MSVC | MSVC | Prior GCC | GCC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 18,480 | 125.0 | 4.40 | 3.66 | 4.40 | 4.15 |
| 2,048 | 75,208 | 515.6 | 15.63 | 14.65 | 15.63 | 15.63 |

As a control, 2,048 assignments mixing interaction, angle, dimensional
checks and extents (no width selections) took 343.8 ms in Python,
8.79/9.77 ms in prior/current MSVC and 10.74/10.74 ms in prior/current
GCC. The width-specific improvement does not establish a general speedup.

**WITH NEIGHBOR and NOT WITH NEIGHBOR.** The operation now owns one or two
ordered polygon inputs, a rectangle count, and a distinct bounded `SPACE`
distance. The negated form is not unary `NOT` applied to the positive
operation. A missing count or distance is a syntax error; a one-sided
lower distance bound fails static validation. `INSIDE OF LAYER` owns a
layer, and `CENTERS` owns its output and orientation flags. No layout
or physical connectivity is evaluated.

One complete negative worked block passes strict parsing, source-field and
range checks, and format/reparse; it also validates when the two external
inputs are declared. The positive topic has no marked code block to count.
Synthetic controls check 96 assignment layouts and 288 bare layouts
across top-level, rule and macro scopes, as well as adjacent operations,
connectivity filters, result kinds, recovery, and invalid
bounds. Corpus checks read the count and distance from independent token
positions; swapping them is tested as a failure even when both parses succeed.

Correction to the earlier narrow raw-source estimate: 157 of the 162 rows
reported as positive postfix examples had actually started with `NOT WITH
NEIGHBOR`. The selector had treated `NOT` as a layer. The corrected
selection has five positive postfix rows, all distinct, in one file. The
157 simple negative prefix rows represent 22 distinct expressions in 47
files. These selectors do not enumerate all uses of the operation.

A broader source-only reader extracted 933 complete positive and 733
negative physical rows, including bare operations and some grouped second
layers. Their 95 positive and 59 negative distinct right-hand sides
matched the expected fields and ranges when replayed in all three builds.
In the full files, the more conservative token checker, which also needs
an independent following boundary, matched 645 positive and 452 negative
operations in context with no misses.

Across 205 full files Python and the native parser agreed on all 898,198
rule bodies, 1,559,148 top-level statements, ordered rule names, wrapper
counts and parse diagnostic ranges. Of these files, 187 had no parse
diagnostic; the other 18 retained their earlier warning (16 opaque Tcl
scripts and two unterminated property blocks). Both native
builds produced identical statement streams with ranges after normalizing
line terminators. Compared to the preceding width build, 79 top-level
trees in 50 files changed, entirely within 1,724 neighbor subtrees,
without changing their outer ranges. A separate source check graded
every observed neighbor operation (986 positive, 738 negative), including
the fields and their ranges inside nested expressions. It verified simple
layer and bound values; the 85 compound operand occurrences were checked
for ownership and range, not evaluated as geometry.

After extending top-level recognition for multiline bare operations, we
checked all 88 files containing the byte spelling `NEIGHBOR`, including
longer identifiers and comments. Their 891,507 top-level statements,
with source ranges, were byte-identical in both final native builds and
the preceding neighbor implementation apart from CLI line terminators.
The final Python/C rerun on those 88 files matched all 772,037 rule
bodies and all statements, parse diagnostics, and independent neighbor
field checks. None of the 88 files had a parse diagnostic.

The Python suite ran 1,286 tests with three optional skips. MSVC and GCC
each passed all five CTest groups: 11,666 public ASTs and strict outcomes,
10,994 clean format/reparse cases, and 5,772 diagnostic ranges with no
differences. All 709 selected whole reference blocks also produced the
same strict AST in Python and both native builds. Production source
fingerprints: Python `1cdaf5a851fa5f43`, C `ee5ae6e4c064dddd`.

Across the 50 files with an explicit neighbor primary (523,542,474 bytes),
strict validation with includes and external classification disabled
reported the same 697,091 diagnostic tuples in the preceding and updated
native parsers. Both C builds agreed. Python matched all 30,237 tuples
in three selected files. This is a regression comparison, not a claim that
these standalone files validate or that their geometry was checked.

On a synthetic mix of positive and negative neighbor assignments, the
following are median process CPU milliseconds per deck. Native batches
parsed 32,768 assignments each, using strict summary output. Python used
strict in-process parsing. Each median uses three batches after warm-up;
other regressions were running. The prior parser did not produce the
same field structure; the timings do not establish a general speedup.

| Assignments | Bytes | Python | Prior MSVC | MSVC | Prior GCC | GCC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 24,880 | 187.5 | 6.10 | 5.37 | 6.10 | 5.86 |
| 2,048 | 100,808 | 796.9 | 20.51 | 21.48 | 22.46 | 20.51 |

**Area and hole selections.** The four `HOLES` blocks, two `DONUT` blocks
and single `NOT AREA` block are now included. Independent expectations
check operation polarity, polygon input, constraint ownership and source
ranges. One `HOLES` example uses a nested `AREA` alternative; it is not
counted twice. `AREA` and `NOT DONUT` have no marked block of their own.
All seven validate after declaring the external inputs they reference.

Both parsers now reject a known edge as the input of `HOLES` or `DONUT`,
a fractional `DONUT` count, and a missing `NOT AREA` bound. They
distinguish scalar measurements from polygon operations and preserve
the position of paired comparisons in either order. Regression tests
also cover `SINGULAR ALSO PRECISE`, grouped invalid options, and
the ownership of a preceding interaction count when a fresh `AREA`
operation starts on the following row.

Independent replay of 95 adjacent operation pairs in 47 external files
(five distinct texts) checked both the preceding interaction count and
the following area selection. An intermediate build gave the count
to the wrong operation in all 95; both final native builds and Python
placed both constraints on the source operation. Each distinct text
also round-tripped in Python. In 18 malformed grouped selections all
three builds rejected the extra keyword and recovered the next assignment.
An independent 720-case matrix combines the six comparisons, four
numeric boundaries, all six field orders and all five operations.
Exactly 282 cases require diagnostics; all codes and source columns
matched the expected area or hole-count constraint in each build.

All 716 selected whole examples produced the same strict ASTs in Python,
MSVC and GCC. Parse diagnostics on the 205-file external corpus are
unchanged file by file relative to the preceding neighbor build.
On 149 files containing the target words (831,315,999 bytes), the
strict, no-include validator returned the same 806,231 diagnostic
code, severity and position tuples as before on each file; both C
builds agreed. Python also matched all 111,128 tuples on four files
selected by size and the presence of `DONUT`. These are pre-existing
diagnostics on individual inputs, not 806,231 new parser errors.
Production fingerprints: Python `d4bbacdf75846152` (156 files),
C `9ea7133fe4df5a56` (106 files).

MSVC and GCC emitted identical statement trees, including source
positions, for all 1,559,148 top-level statements in the 205 files.
Relative to the preceding native build, 2,081 top-level statements in
119 files changed. All differences were inside 30,011 selection
subtrees, with no change to their outer ranges. A source replay of
every resulting selection checked the operation name and the division
into input, bounds and options: 18,680 `AREA`, 760 `NOT AREA`,
9,922 `HOLES`, 96 `DONUT` and 837 `NOT DONUT` (30,295 total).
For compound input expressions this replay checks the containing
range, not the meaning of each nested geometry operation.

The full Python/native audit agreed on every file tree, all 898,198
rule bodies, all top-level statements, rule-name order and parse
diagnostic codes/ranges; 187 files had no parse diagnostics. The other
18 retained the previous diagnostics (16 opaque Tcl scripts and two
unterminated property blocks). The independent row reader matched
14,096 complete selections: 11,049 `AREA`, 46 `NOT AREA`, 2,978
`HOLES`, four `DONUT` and 19 `NOT DONUT`. All 16,431 existing
measurement-base checks still matched, including 675 checks migrated
from the former unary area representation. The two check sets overlap;
do not add their counts. Neither audit runs layout verification.

Python ran 1,294 tests with no failures and three optional skips.
Both Release builds passed all five CTest targets. Across 11,746 public
inputs they matched Python on AST, strict acceptance, diagnostic
codes/severity and dialect profile. All 11,060 clean native format
outputs reparsed, and 5,791 diagnostic ranges were checked without
differences.

The synthetic workload below alternates five area/hole selections per
cycle. Values are median process CPU milliseconds per deck, excluding
input generation and geometry. Native batches parsed 32,768 assignments
per measurement, alternating build order and discarding the warm-up;
Python parsed one deck per measurement. The old native parsers accepted
these inputs with less precise field ownership. The new native parsers
were slower on this workload; this is not a corpus throughput estimate.

| Assignments | Bytes | Python | Prior MSVC | MSVC | Prior GCC | GCC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 13,641 | 125.0 | 2.93 | 3.17 | 2.93 | 3.42 |
| 2,048 | 55,858 | 406.3 | 9.77 | 12.70 | 11.72 | 13.67 |

**Vertex counts and perimeters.** The marked `VERTEX` example now
checks the input after the count, the comparison and its scalar value
against their source ranges. It validates with its external layer
declared. `PERIMETER` has no marked whole block. Four scalar calls from
a documented property and a ratio formula have separate source checks;
the latter was isolated after an ellipsis. Neither adds to the manual
coverage count. All 717 selected whole examples produced matching
strict ASTs in Python and both C builds.

The preceding parsers accepted `VERTEX Wire`, `VERTEX Wire == .5` and
`VERTEX E < 4` for a known edge `E`. The new parsers require a
polygon input and bound; vertex counts must be integral, perimeters
need not be. Both preserve the input's merge state. Keyword-like quoted
and qualified layer names and compound layers are distinguished from the
primary. The numeric matrix now checks 1,008 cases over all seven
polygon selections, including 402 expected diagnostic codes and ranges.

A source reader replayed all 2,329 recognizable single-line vertex
selections (54 distinct texts in 67 external files). In all three
builds the canonical operation, input, numeric or named bounds and
offsets matched the source. Each distinct assignment survived both
native formatters and the Python formatter. This is not a geometry
benchmark; the parsers never count layout vertices.

The corpus checker uses a narrower rule: it also needs a recognizable
statement boundary. It independently verified 111 complete `VERTEX`
rows. Neither source scan found a comparable `PERIMETER` selection in
the external decks. The perimeter cases above therefore rely on the
reference and synthetic tests, not on real-deck selection coverage.

All 205 files matched across Python, MSVC and GCC: 1,559,148 top-level
statements with source ranges and 898,198 rules, including their order.
Parse diagnostic codes and positions matched as well: 187 files had
none, and 18 had one or more. Compared with the previous native parser,
131 statements in 67 files changed, solely inside 2,483 selection
nodes. None of those selections changed its outer range. An audit of
all 2,486 emitted `VERTEX` nodes checked their immediate fields against
the original source, including the outer ranges of 119 compound inputs.

With include resolution disabled, the previous native build and both
current compilers produced the same ordered strict semantic diagnostics
on all 205 files (811,637 code, severity and range tuples). Python was
checked independently on four whole files and matched all 111,007 tuples
there. Separately, 148 focused inputs matched across the three parsers
at 7,750 syntax-node ranges and 5,406 diagnostic tuples in normal and
strict modes; 126 clean inputs also survived both native formatters.

The Python suite ran 1,298 tests with three skips and no failures. Both
release builds passed all five CTest groups: per compiler, 11,814 syntax
trees and dialect profiles matched Python, 11,119 clean inputs survived
native format/reparse, and 5,816 checked diagnostic ranges agreed.
Production fingerprints: Python `0ca9fa639144cd3a` (156 files),
C `007eaab8f97eda67` (107 files).

The four-form synthetic strict-parse workload alternates prefix and
postfix vertex and perimeter selections, including the `PERIM` alias.
Median process CPU milliseconds per deck are measured by the same
32,768-assignment batch method as the preceding table. Python is a
current measurement only. The stricter parsers are not a general speedup.

| Assignments | Bytes | Python | Prior MSVC | MSVC | Prior GCC | GCC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 15,664 | 140.6 | 2.93 | 3.42 | 3.42 | 4.15 |
| 2,048 | 63,944 | 515.6 | 12.70 | 12.70 | 12.70 | 14.65 |

A separate real-deck measurement selected the files at the first,
second and third size quartiles of the 67 files with recognizable
vertex rows. Together they contained 23,333,762 bytes and 55,933
top-level statements. All parsers returned zero parse diagnostics.
After one warm-up, the median process CPU time over three measured
passes was 61.28 seconds for Python and 1.50 seconds for each current
C build, versus 1.53 seconds for prior MSVC and 1.52 for prior GCC.
A pass reads and parses all three files: Python uses its tolerant file
API, and each native parser uses a single batch invocation of `--summary`.
This excludes semantic validation and is not a whole-corpus speed estimate.

**Path lengths.** Both positive worked examples now have independent
checks of each input, length bound, optional angle and source range.
Previously, the postfix example lost its input; the other example had
three inputs and two length bounds instead of a separate angular option.
Both now validate with only the external layers declared. All 719
selected examples matched and survived format/reparse in Python, MSVC
and GCC. The negative operation has no marked example of its own.

The polarity matters: `PATH LENGTH` requires derived edges unless the
angular option is present, while the negative entry permits derived
polygons even without that option. An original layer remains ineligible,
including with angular tolerance. Tests cover copied layers, branch-local
types and unknown inputs. A known numeric variable or a parenthesized
arithmetic expression is not a derived layer. An explicit copy of a
valid physical layer number is a derived polygon. The parser does not
build or measure paths.
Across 203 focused inputs, all three implementations agreed on 3,455
node ranges and 758 diagnostic tuples in normal and strict modes.
Both native formatters round-tripped all 185 clean inputs. A separate
1,152-case numeric matrix checked 336 expected diagnostics at the
offending length or angle comparisons.

The native parser had also dropped semantic checks when a protected
plaintext parse succeeded speculatively. Its arena checkpoints now retain
the required facts when the tree survives, and discard them when it does
not. Public regressions exercise copied-layer types and polygon merge
states in ordinary source, protected plaintext, literal TVF and includes.
They check the included filename and original diagnostic range. This
does not interpret opaque payloads.

Compared with the preceding native release, both native builds changed
only 15 of 1,559,148 top-level statements across 205 external files,
all in the two files containing path selections. The selections' outer
ranges stayed fixed; the comparison spans now include their values.
All 15 inputs and bounds matched the source, including 14 parenthesized
edge unions. The real files did not exercise the angular or negated forms.
Python and both C builds agreed on all 205 syntax trees, the order of
898,198 rules, and parse diagnostic locations. There were 187 files
without parse diagnostics and 18 with unchanged diagnostics.
All 811,637 strict semantic diagnostic tuples matched the preceding
release on the 205 files with include resolution disabled. Python
separately matched all 5,012 tuples in order on both path-bearing files.

The Python suite ran 1,305 tests: three optional sample-directory tests
were skipped and none failed. The 205-file differential run above was
separate. MSVC and GCC each passed all five CTest groups. Per compiler,
12,017 syntax trees and dialect profiles matched Python, 11,304 clean
inputs survived native format/reparse, and 5,869 diagnostic ranges
agreed. Production fingerprints: Python `b055546eab499fb7` (156 files), C
`63cbd46127778e79` (107 files).

The two path-bearing decks total 9,661,276 bytes and 28,798 top-level
statements, with no parse diagnostics. After one warm-up, the median
process CPU time over three two-file parse-only passes was 22.56 seconds
in Python, 0.73 in MSVC and 0.72 in GCC. Both preceding native binaries
measured 0.70 seconds in the same run. Other runs on the same inputs
during regression testing gave 23.73 to 39.95 seconds in Python;
these measurements do not establish a speedup or whole-corpus throughput.

**Individual edges and geometry tolerances.** The operations and
specifications below were tested together, with separate expectations
from each reference entry. They do not share the same input domains.

| Topic | Independent evidence |
| --- | --- |
| `LENGTH` | 35,962 single-line occurrences; four selections inside two marked `DFM WRAP` examples; the positive figure description |
| `NOT LENGTH` | Six single-line occurrences and the negative figure description; separate prefix and postfix controls |
| `PATH LENGTH` / `NOT PATH LENGTH` | Two marked positive examples and 15 source-anchored positive operations in real files; the negative cases are grammar controls, not real-file evidence |
| `DRC TOLERANCE LENGTH` | One whole example, a required numeric expression, tests at 0 and 180 degrees and outside the interval |
| `DRC TOLERANCE COINCIDENT EDGE` / `DRC TOLERANCE WITH EDGE` | One whole example each; negative distances are invalid and distances above 180 are valid |
| Scalar `LENGTH()` | A property formula with its own comparison keeps a scalar function call; it is not a geometric selection |

On the same 2,043 distinct single-line expressions (35,968 occurrences),
every comparison in the preceding build stopped at its operator. Python,
MSVC and GCC now match the literal source for polarity, input, operator,
value, and both complete comparison and value spans on every occurrence.
This replay is independent of agreement on full-file trees. Neither
individual-edge entry has a marked example block of its own, so its
figure is not counted as one. The three tolerance blocks have independently
graded numeric fields; two had already been counted as positional examples.
Only one new whole block and one new topic enter the coverage total.

Both current C compilers emitted identical spanned statement streams
across all 205 external files. Compared with the preceding native build,
5,828 of 1,559,148 top-level statements changed in 89 files. The changes
were confined to 80,730 positive and eight negative edge-length nodes;
none changed its outer range. Both native builds retained the preceding
811,637 strict diagnostic records in the same order with include resolution
disabled. On the two complete files containing negated edge-length
candidates, Python independently matched all 13,602 ordered strict
code, severity and location tuples from both native builds with external
symbol classification disabled. No spelling of the three tolerance directives was found in
these files; their evidence is the manual and the focused tests.
Python also matched the full AST, all 898,198 ordered rules and the
parse diagnostic ranges on every file (187 without parse diagnostics).
Inside whole decks the source checker matched 17,091 ordinary positive
and four negative selections at independently recognized boundaries.
Its anchors are not added to the separate single-line replay counts.

On 350 focused inputs, both native builds matched Python on 5,755 node
ranges and 974 normal/strict diagnostic tuples. All 310 parse-clean inputs
survived both native formatters. The Python suite ran 1,312 tests, with
three optional sample-directory tests skipped and no failures. Cross-file
tests check the exact file and range of a length bound and an angle value
when a definition or a use comes from an include, protected plaintext,
or literal TVF. MSVC and GCC each passed all five CTest groups. Per
compiler there were 12,164 matching syntax trees and dialect profiles,
11,426 clean native formatter round-trips and 5,907 matching diagnostic
ranges. The native API tests also exercise these fields without Python.
Production fingerprints: Python `8c20dd5e1efff337` (156 files);
C `9460d7f321865a15` (107 files).

The two external files with lexical `NOT LENGTH` candidates total
12,400,082 bytes and 35,345 top-level statements; neither produced a
parse diagnostic. One warm-up preceded three timed two-file parse-only
passes. Median process CPU seconds: Python 61.25, MSVC 1.69, GCC 1.75;
the preceding MSVC and GCC builds both measured 1.72 in the same run.
These measurements overlapped regression jobs and do not establish
a speed change.

**Ordinary numeric expressions and variable scope.** Before this change all
three builds missed all 60 out-of-range cases in a 130-case matrix (five
fields, all 12 functions, both sides of each limit and literal controls).
All 130 now give the expected result in Python, MSVC and GCC. A separate
253-case test includes 25 independently specified numerical results, bounded
on both sides, all six binary operators, logical unaries, malformed shapes
and calls, divergent or incomplete conditional definitions, and macro
shadowing. A 150-link chain with two uses of each predecessor and 130
successive subtractions exercise caching and iterative evaluation. Four include
arrangements also check the originating file and range of a nested bad call.

The local Numeric Expressions tables independently verify operator grouping
and function signatures. The Variable topic contributes one whole environment
declaration; the arithmetic prefix of its first block is graded separately,
not counted as a complete example. Syntax trees retain operators, calls and
variable references. A nonfinite result, a math domain error or a nonzero
remainder with a negative operand does not prove a bound violation. The
reference does not settle the signed-remainder convention. Ordinary numeric
function and arity diagnostics apply to length bounds, geometric tolerances
and recognized math calls in single-value variable declarations, not to
arbitrary property or ratio formulas.

Five extreme source literals cover both signs, exponent notation and a
long fractional mantissa. The Python formatter used to throw on overflow
and print an underflowed nonzero literal as zero; it now preserves the
number's spelling. For ordinary bounds neither implementation equates a
nonzero magnitude lost to binary64 underflow with an exact zero. Additional
controls check underflow in multiplication, division, power and exponentiation
against true zeros. Python AST dictionaries still expose numeric float
values: default JSON float serialization is not a lossless way to transport
an extreme real. Use the source spelling or the SVRF formatter for that.
Seven mixed-context controls also compared parse trees,
formatter round-trips and ordered diagnostics across the three builds,
including property and net-ratio formulas and an unknown operand alongside
a malformed numeric call.

In 205 external files a line-oriented scan found 677,479 lines matching a
variable declaration but no same-line call to one of the 12 functions in
their values. It neither determines active branches nor counts multiline or
generated expressions. The real decks
are a regression check, not the evidence for those functions' meanings.

A separate source reader selected simple arithmetic or bare aliases from
contiguous physical declarations. Its operands were literals or earlier
literal declarations in the same run; comments and blank lines do not
introduce a definition. It found 4,786 arithmetic expressions using prior
variables, 4,448 aliases and 4,277 closed arithmetic expressions (13,511
occurrences, 1,167 distinct isolated groups). Computing the expected value
directly from the printed operands and operator allowed two probes per group:
a valid distance just above zero and an invalid one just below. Python,
MSVC and GCC matched the expected result and range in all 2,334 probes.
The previous native validator silently accepted 862 invalid probes. These
are injected boundary checks, **not** 862 errors in the original rule decks.
On the unchanged 205 complete files all 811,637 ordered native strict
diagnostics remained byte-identical to the preceding build (line endings
normalized, no includes or companion-file classification).

On the same two complete files used in the earlier length benchmark,
Python and both C builds agreed on 13,602 ordered strict diagnostic codes,
severities and source ranges. Unlike the earlier parse-only timing, this
measures reading and strict validation, without includes or companion-file
classification. One warm-up and three timed two-file passes covered
12,400,082 input bytes per pass. Median process CPU seconds: Python 79.64,
MSVC 2.34 (previously 2.44), GCC 2.77 (previously 2.48). Native implementation
order alternated between passes. Other regression tests ran concurrently, and
these timings do not establish a general speedup.

The Python unit run executed 1,319 tests with no failures and three optional
sample-directory tests skipped; the mixed private corpus was checked separately.
MSVC and GCC each passed all five CTest groups, including 12,164 reference
trees and dialect profiles, 11,426 clean formatter round-trips and 5,907
diagnostic range comparisons. Independently streaming the two native
builds' trees with positions produced identical output for all 1,559,148
top-level statements in the 205 complete files. Python matched the native
AST on every file and all 898,198 ordered rules. Parser diagnostic codes and
positions matched everywhere: 187 files had none; 16 retained an opaque Tcl
diagnostic and two an unterminated property block.
Production fingerprints: Python `e8cb566e1e4b8913` (157 files);
C `1958691d3c33f46d` (108 files).

**Measurement fields, database units and property sizing.** At the preceding
checkpoint, the ordinary numeric fields of `AREA`, `WITH WIDTH`,
`NOT WITH NEIGHBOR`, `OFFGRID` and `SIZE` accepted all 15 wrong-arity,
unknown-function and comparison probes. Both implementations now diagnose
the offending expression and still accept the five legal controls.
The shared regression set exercises 211 inputs across measurement bounds,
off-grid displacements, directional sizing, conditional precision and DFM
property fields. Numeric checks do not reinterpret property formulas as
ordinary arithmetic.

The newly selected `RESOLUTION` example verifies both grid statements
as written. Independent cases distinguish the database scale set by
`PRECISION` from the original-layout grid set by `RESOLUTION`. The
`DFM SIZE` example verifies the property definition, original spelling,
input layer, use and source ranges. It validates after adding only the
external input-layer declaration. At least one of `BY` and `STEP` must
be a property, but the parser does not guess whether an unresolved bare
name denotes a runtime property or an SVRF numeric variable.

All 38 `DFM SIZE` statements in the 205-file corpus use a quoted property
defined by the preceding `DFM PROPERTY` on their input layer. The source
fields and character offsets matched Python, MSVC and GCC for all 38.
Compared with the previous native build, exactly those 38
`semantic.reference.scalar_undefined` diagnostics disappeared: 811,637
became 811,599, with no additions. The other 204 files retained byte-identical
diagnostic streams after line-ending normalization. Both compilers agreed
on every file with include and companion-file resolution disabled.

Python independently returned the same 66,446 strict diagnostic tuples
(including duplicates, severity and source ranges) on the changed file.
Their sequence was not identical to C's: differences in the ordering of
conditional references and conditional RDB destinations account for all
3,315 differing positions. This is not a difference of 3,315 findings.
On 238 focused inputs, each native build matched Python on 3,893 node
ranges, 455 normal/strict diagnostic tuples, and 225 clean format/reparse
cases. These checks do not require or substitute for a Calibre run.

A separate exact-arithmetic replay selected 14,029 complete, single-line
literal `SIZE` assignments from 142 files that also contained one distinct
literal `PRECISION` declaration. The 241 distinct distance/precision
spellings all landed on integer database units. Python and both C builds
accepted all 241, then flagged the exact distance in all 241 half-unit
perturbations. Each replay used an isolated layer declaration; it does not
infer which configuration was active in a source deck or count injected
errors as real ones.

The Python suite ran 1,322 tests without failures; three optional external
sample tests were skipped. The MSVC and GCC Release builds each passed
six CTest groups. The new `reference.measurements` group ran 21 tests
with the manual enabled. The general comparison matched 12,164 public
trees, strict parse outcomes and profiles, 11,426 clean formatter
round-trips, and 5,907 diagnostic range checks per compiler.
Production fingerprints: Python `2e1dfe49a4df0fad` (159 files);
C `9e09faa2d2cad8cf` (110 files).

On all 205 complete inputs, Python matched the native trees, 898,198
ordered rule names, and parse diagnostic codes and positions. Of these
files, 187 had no parse diagnostic; matching a recovery tree is not clean
acceptance. Independently streaming both C builds with positions gave
identical output for all 1,559,148 top-level statements.

Reading and strictly validating the changed 9,935,004-byte file took
122.28 process CPU seconds in Python, 1.97 in MSVC and 1.84 in GCC.
The preceding native builds took 1.81 and 1.80 seconds respectively.
These are medians of three full-file passes after one warm-up, not
parse-only timings. Native implementation order alternated, other
regression jobs ran concurrently, and this file does not demonstrate a
speedup. No includes or external symbol classification were used.

A follow-up probe at that checkpoint found the same numeric-shape gap at four other
positions: `SHIFT BY`'s first axis, `EXTENTS CENTERS` size,
`DFM GROW SPACE` and `DFM WRAP ANCHORSPACE`. All three backends
accepted the four legal controls but also the 12 injected wrong-arity,
unknown-function and comparison cases. The next checkpoint closes these
gaps; they were injected cases, not errors found in the unchanged decks.

**Transforms and property-valued shifts.** Python, MSVC and GCC now reject
all 12 of those bad expressions at the expected range and accept the four
legal controls. The shared measurement suite now has 387 inputs. It checks
both shift axes, optional center size, all five DFM growth fields, wrap
count and dimensions, including the distinction between numbers, layer
names, property names and option keywords. A known growth iteration count
must be a positive integer; the reference's suggested upper limit and
recommended center marker size are not validation errors.

Six complete examples on three previously unselected topics now have
independent assertions for their source fields and ranges. `ROTATE`
preserves polygon or edge input type. `SNAP` distinguishes one subtraction
from two grids with a negative second argument; the latter must parse,
round-trip and then report the negative grid. Both `DFM SHIFT EDGE`
examples retain explicit property names, output mode and clause order.
One validates as written; the other needs only its external input layer.
None of these tests executes layout geometry.

Across 511 focused inputs each native compiler matched Python's trees,
9,295 node ranges, 485 clean format/reparse cases, and 737 diagnostic
tuples across normal and strict validation. A separate source check found
25 literal-angle rotations in one real input, including nested rotations.
The full input layer range, signed angle and angle range matched on all
25 in Python and both C builds. A scan at the start of physical lines and
assignment right-hand sides did not find a `SNAP` layer operation,
`DFM GROW`, `DFM WRAP` or `DFM SHIFT EDGE`. That search does not exclude
nested uses; positive evidence here comes from synthetic and manual checks.

Across all 205 original files, the two new C builds and the prior C build
returned identical ordered strict diagnostics (811,599, with includes and
external classification disabled). Both native builds streamed identical
trees and positions for 1,559,148 statements. Python matched the native
trees, 898,198 ordered rule names, and parse diagnostic codes and positions
on every file. Only 187 files parsed without a diagnostic. The other 18
matched in recovery; they are not counted as clean inputs.

On the single input with the 25 rotations, strict parsing and counting
5,875 rules took 12.88 process CPU seconds in Python, 0.33 in MSVC and
0.41 in GCC. The prior C builds took 0.34 and 0.41 respectively. These
are medians of three warm-cache runs after a warm-up, alternating native
version order, with other regression jobs active. The timings exclude
semantic validation and do not establish a general speed improvement.

The Python suite ran 1,326 tests with no failures and three optional
external tests skipped. MSVC and GCC Release each passed all six CTest
groups. With the manual enabled the focused measurement group ran 25
tests per compiler. Each general comparison matched 12,164 trees and
profiles, 11,426 clean formatter round-trips and 5,907 diagnostic ranges.
Production fingerprints: Python `780d03e1fe5143a3` (160 files);
C `b86a403a74730aed` (111 files).

**Scale, deviation and text markers.** The preceding builds accepted nine
invalid numeric expressions across `DEANGLE`, `MAGNIFY` and `EXPAND TEXT`.
The corrected parsers diagnose all nine (wrong arity, unknown function
and a comparison in each field) and accept the three legal controls.
`DEANGLE` alone requires an integral deviation in database units.
An arithmetic expression on a continuation line stays inside the scalar
field; an independent layer operation on the next line is not consumed.

Three more marked examples now have independent expected fields and ranges:
one `DEANGLE` and two `DFM EXPAND EDGE`. All three validate after declaring
only the external input layers. The edge expansion examples distinguish
quoted, case-preserved properties from scalar variable references and
exercise unmerged polygon output. The previously selected `EXPAND TEXT`
example now checks the text, original layer and marker-size sites.
`MAGNIFY` has a usage line but no marked rule example; its tests do not
increase the whole-example count.

Across 692 focused inputs, each Release compiler matched Python on the
full public trees, 12,020 node ranges, 642 clean formatter round-trips,
and 991 normal/strict diagnostic tuples (including severity and location).
An optional text layer known to be derived is an error. If one visible
conditional definition is original and another derived, the use after
the conditional is a warning in normal mode and an error in strict mode;
the same use inside the original-only branch is valid.

A separate physical-line search found 1,548 wildcard text-marker rows in
46 inputs, representing 40 distinct verbatim lines. In the original files
all 1,548 matched the independently read pattern, optional layer, product,
both factors and their source ranges in Python and both C builds.
Each of the 40
validated in isolation with its original layer and size variable declared.
Replacing only the size with zero, a wrong-arity call or an unknown call
gave 120 negative controls. All three implementations reported the expected
code at exactly the replacement span in all 120. The same search found no
operation at line start or assignment start for `MAGNIFY`, `DEANGLE` or
`DFM EXPAND EDGE`; it is not a search for every possible nested use.

All 46 marker-bearing files were clean under strict parsing. On the
median-by-size input (10,915,911 bytes, 32 marker rows and 16,277 rules),
strict parsing and counting rules took 49.39 process CPU seconds in
Python, 1.05 in MSVC and 1.25 in GCC. The preceding C builds took 1.06
and 1.20 respectively. These are medians of three timed passes following
a warm-up, with alternating native order and other verification jobs
active. This one input does not establish a general speedup.

On all 205 original files, trees with positions for 1,559,148 statements
matched between the final native builds. Their ordered strict validation
output also matched the preceding native build (811,599 diagnostics;
includes and external classification disabled). Tolerant parse diagnostics
were identical: 187 clean files, 16 opaque Tcl inputs, and two unterminated
property blocks. The latter 18 are recovery cases, not successful clean
parses. The Python suite ran 1,330 tests, with no failures and three
optional skips. All 898,198 ordered rule names matched Python. MSVC and
GCC each passed all six CTest groups, including 12,164 exact public trees,
11,426 clean formatter round-trips and 5,907 diagnostic range checks.
The targeted group with the manual enabled ran 29 tests per compiler.
Production fingerprints: Python `2842d2c7f7c8f6e9` (161 files);
C `3f40d8482dc9f967` (112 files).

**Layout and cell extents.** These are different operations from per-polygon
`EXTENTS`. All ten whole worked blocks (two `EXTENT`, six `EXTENT DRAWN`,
two `EXTENT CELL`) were checked against the original operands, roles, case
and source locations. All strictly parse and round-trip. Six strictly
validate as written; the remaining four validate after declaring only the
external layers they reference.

`EXTENT` owns zero or one input: a parenthesized boolean expression can
be that input, but a following infix operation belongs to the caller.
`EXTENT DRAWN` distinguishes included original layers from the arguments
of `IGNORE`, even across lines. Both formatters retain parentheses around
a derived input so reparsing still reports the original-layer error.
`EXTENT CELL` preserves the case of cell names, treats list names as
names rather than layers, and checks selection modes, scalar distances and
incompatible options. These are parser and validator results, not a
comparison of generated geometry with Calibre.

| Source check in complete files | Matched by both parsers |
| --- | ---: |
| `EXTENT`, no input | 73 |
| `EXTENT`, one named input | 377 |
| `EXTENT`, parenthesized union | 3,880 |
| `EXTENT`, nested `EXTENT DRAWN` | 2 |
| `EXTENT DRAWN`, including lists and flags | 67 |
| Parenthesized `EXTENT CELL` on the left of a union | 186 |
| Total with independently identified boundaries | 4,585 |

Separately, replaying 160 distinct physical forms in isolation covered 4,423
occurrences. The preceding version disagreed with the source on six drawn
extent option lists; Python and both current C builds matched all 4,423.
The physical-line scan can also select comment text or rows whose full
context is not established: its 24 extra hits are not in the table.
Appending a second layer to each of 109 distinct nonempty `EXTENT` inputs
was accepted by the preceding version and rejected by all three current
backends. The line-initial scan alone found no `EXTENT CELL`: it missed
uses on the left of a union. A separate scan found 437 occurrences of the
two words. Of those, 251 were comments and 186 were assignments in 24
files. All 186 were checked in their original enclosing assignments:
the preceding native parser uppercased every literal cell name; both
current C builds match the names, operand roles and source locations.
Replaying their eight distinct physical forms also preserved the case and
round-tripped the enclosing union in Python, MSVC and GCC. The 186 are
not part of the 4,423 line-initial occurrences.

The synthetic suite includes 480 combinations of cell names or lists,
selection modes, sizing or matching, window preservation and line breaks.
An expanded comparison of 1,117 distinct inputs checked 21,892 node sites,
1,099 clean format/reparse results and 926 diagnostic tuples across
normal and strict validation per C compiler, with no differences from Python.
With the manual enabled, the focused multi-topic suite passed all 36 tests
per compiler, including mixed extent commands in the same rule file.

Across 205 external files, all 1,559,148 statement trees, 898,198 ordered
rule names and parse diagnostics matched. Of those files, 187 parsed
without diagnostics; 16 contained opaque Tcl and two had unterminated
property blocks. All 811,599 strict standalone validation diagnostics
were byte-identical to the preceding version, including messages and ranges
(include resolution and external classification disabled).
The Python suite ran 1,337 tests (three optional skips, no failures).
MSVC and GCC each passed all six CTest groups, including 12,164 matching
public trees, 11,426 clean format/reparse cases and 5,907 diagnostic
range checks.

For timing, the median-size strictly parseable file with a drawn extent
was 10,216,261 bytes and had 15,399 rules. Median process CPU seconds
for reading, strict parsing and counting rules over three timed runs
after one warm-up: MSVC 1.1094 before and after; GCC 1.1719 before
and 1.1406 after; current Python 49.5156. This is one file, not evidence
of a general speedup. Production fingerprints: Python `7cee087bcc58d91a`
(162 files); C `3315700250c1ccbf` (113 files).

**Layout cell lists and preservation.** All six marked `LAYOUT CELL LIST`
blocks and the single block for each of `LAYOUT PRESERVE CELL LIST` and
`PEX PRESERVE CELL LIST` have independent expectations for command heads,
literal spelling, filters, layer arguments, order and source locations.
All eight parse and survive format/reparse on Python, MSVC and GCC. Five
validate as printed. Two need external lists and one needs a declared
layer; each validates after supplying exactly those dependencies.
One declaration was already selected by the positional suite, making this
a net gain of seven whole examples and two topics, not eight new examples.

The preceding formatter changed unquoted cell pattern case and the
validators accepted cycles and incompatible regex flags. The new checks
preserve literal names, permit forward references and distinguish the
case-insensitive list registry from the case-sensitive `EXTENT CELL LIST`
reference. `BY LAYER` operands are checked as layer names even when
quoted or namespace-qualified. `LAYOUT PRESERVE CELL LIST` is limited to
one use on a reachable path; the PEX statement has no such imposed limit.
Glob and regex checks do not execute patterns or inspect a layout.

The cycle test enumerates all eight settings of three preprocessor flags
for each of 24 independent list graphs. It checks both the presence and
absence of diagnostics at individual references, in normal and strict
validation. The separate macro chapter example containing a quoted
`"LOCAL(Name)"` declaration and two macro calls also passes. It is outside
the dictionary example count. Local list identity is checked within a
macro definition; this is not validation of every expanded call.

A separate differential run covered 416 distinct inputs, including 180
positive combinations of selectors, filters, line breaks and declaration
order, and 156 regex flag combinations. Each C compiler matched Python on
4,256 node ranges, 405 clean format/reparse results and 412 diagnostic
tuples over the two validation modes. A 1,400-list chain produced no cycle
finding. Closing the chain produced exactly one finding per reference, at
all 1,400 source sites, in all three builds.

The two dependency graphs were also tested together using identical macro
and list names: a cycle in one never produced a finding in the other.
A separate truth-table check placed a reference before or after conditional
declarations in each of five consumers: nested lists, both preservation
statements, `EXTENT CELL LIST` and `DFM ANALYZE RESULT CELLS`. Of 720
inputs, 336 had a definition on every applicable path, 144 on some paths,
and 240 on none. Both C builds and Python matched the independently
expected codes, severity and source offsets in normal and strict mode.

An independent raw scan of the 205 external files found 17 declarations
in 17 files and 17 corresponding preservation statements (one LAYOUT and
16 PEX). All 207 cell patterns were quoted and all preservation references
followed their declaration. On replay of the four distinct physical rows,
all 34 occurrences matched the source fields and ranges in Python, MSVC
and GCC. The preceding native tree matched none of those full expectations.
There were no physical `BY LAYER` declarations in this set. Full-file
standalone strict validation of all 205 files produced the same 811,599
diagnostics as the preceding version in both native builds, including
messages and spans. On the 17 files with declarations, Python matched
both native builds on all 10,296 strict diagnostic tuples; none was a
list-resolution finding.

Across all 205 files, the complete statement trees (1,559,148), rule
trees and ordered rule names (898,198), and parse diagnostic codes and
ranges matched. There were 187 parse-clean files, 16 with opaque Tcl,
and two with an unterminated property block. In the public differential
suite, the only three changes in strict acceptance were the three bare
command heads without the required arguments. All now reject. The Python
suite ran 1,347 tests (three optional skips, no failures). The focused
eight-module suite passed all 46 tests with each native compiler and the
local manual enabled. MSVC and GCC each passed six CTest groups: 12,164
matching public ASTs and strict dispositions, 11,423 clean format/reparse
cases, and 5,910 matching diagnostic ranges.

Only one of the 17 files strictly parsed without parse diagnostics: 5,669,505
bytes and 16 rules. Median process CPU seconds over three timed passes
after a warm-up for reading, strict parsing and counting rules were 0.7500
before and 0.7344 after for MSVC, 0.8281 and 0.8438 for GCC, and 29.5625
for current Python. This one-file sample does not establish a general
speed change. Production fingerprints: Python `6f2894a461bb1864`
(163 files); C `8bf40de54dd39bb1` (114 files).

**Cell inclusion and exclusion windows.** The two marked examples for
`LAYOUT WINDOW CELL` and `LAYOUT WINDEL CELL` now parse, strictly validate
as printed and round-trip. Independent checks compare the complete head,
quoted pattern, case-preserved cell name, `ORIGINAL` option and their
source offsets. Both were previously outside the selected set. The
preceding builds changed cell spelling and accepted unresolved cell lists.

Synthetic cases cover 246 combinations of selector, hierarchy, extent
mode, halo and whitespace. The exclusion form requires `HIER` when using
`BY LAYER`; its `PRESERVE` list owns the original layer names and quoted
patterns. Only inclusion allows `HALO OVER`. An adjacency check compared
800 pairs against the separate statements and their shifted source ranges.
It exposed a shared error on one line: an optional cell name could take the
left operand of a following Boolean operation. The corrected implementations
retain both statements. Across 931 focused inputs, each C compiler agreed
with Python on 10,802 node locations, 916 clean format/reparse results and
1,902 diagnostic tuples across normal and strict validation. Separate
stress inputs contained up to 8,192 literal cell names or quoted preserve
patterns before an independent operation; all builds retained every
field's source range.

Two independent truth tables each checked 288 inputs in both validation
modes. For exact-case lists, 32 references were definitely available, 32
conditional and 224 absent. For halo arithmetic, 96 prior definitions
proved the result nonpositive, 96 proved it positive and 96 did not
establish a single value. Python and both C compilers agreed with the
expected diagnostic code, severity and range in every case.
Another 192 guarded inputs checked named layers in `BY LAYER` versus
`HIER PRESERVE`. A derived layer is not by itself invalid for `BY LAYER`.
For preservation, all builds distinguished definitely derived from
possibly derived inputs, including quoted and qualified names.

A separate scan of all 205 external files, allowing comments and line
breaks inside the command head, found neither cell-window statement.
The source checker is tested on synthetic plain SVRF, plaintext protected
blocks and literal TVF, including deliberately damaged trees. Passing
the corpus is a regression check, not field evidence for these commands.
The complete 205-file audit matched all 1,559,148 statements, all
898,198 rule trees and the ordered rule names, parse diagnostic codes
and spans. Of the 205 files, 187 had no parse diagnostics; 16 had opaque
Tcl and two had an unterminated property block. Both current native builds
also reproduced all 811,599 standalone strict diagnostics from the
preceding build, including messages and ranges.

MSVC and GCC each passed six CTest groups. Each matched all 12,164
public ASTs and strict parse dispositions, 11,423 clean native formatting
round-trips and 5,910 diagnostic range checks. With the local manual and
the branch-sensitive window regression, the nine focused modules ran
53 tests against each compiler. Independent source checks also passed
for CRLF plaintext inside a `#DECRYPT` block. Full Python discovery ran
1,354 tests with no failures; the three optional tests for a separately
configured clean sample set were skipped. The 205-file audit above
includes inputs with known diagnostics and was run separately.

On a 325,517-byte synthetic input with 4,096 cell windows and 2,048
rules, strict parsing and counting rules took a median of 0.0625 CPU
seconds for MSVC and 0.1094 for GCC, both before and after the change;
current Python took 2.7188. Each result uses one warm-up and three timed
runs. This measures parsing, not geometry or runtime window filtering,
and establishes no general speedup. Production fingerprints:
Python `d2c98bbb4a025fd3` (164 files); C `3eb3938487e3eb89` (115 files).

A related confirmed gap is `LAYOUT WINDOW LAYER` and `LAYOUT WINDEL LAYER`.
Their usage requires original layers or layer sets. On a synthetic derived
layer and on an undeclared name, all builds currently return loose string
arguments and no validation finding. The five marked blocks for these
two topics include two already selected single-line cases; checking the
rest would add at most three whole blocks, not two new topics.

**Layer stamping and edge direction.** In all five marked `DFM DIRECTION`
blocks the previous parsers treated the direction as another input layer.
They also accepted `STAMP` without `BY` and rejected its trailing
`ABUT ALSO`. A standalone stamp in a rule could be misclassified as a
directive in C. The corrected parsers check all five direction blocks and
the one marked block that actually uses `STAMP`. Two further complete
rules in the description pass the same field and range checks but do not
count toward the marked-example totals. The other three marked blocks on
the stamp page illustrate alternatives; they are not evidence for stamping.
All six selected blocks validate when their external inputs are supplied.

The regression tests cover all 13 direction names, signed and quoted
extensions, the compatibility flag, statement boundaries and the two
stamp inputs. A 144-use conditional matrix varies the declarations on
both branches and checks the diagnostic range in each operand position.
Known types are checked; physical connectivity and edge geometry are not
computed. A separate 177-input comparison included 660 independently
checked operation rows. Each C compiler matched Python on all 8,661
node ranges, 624 diagnostic tuples across both validation modes and
163 clean format/reparse cases.

The comparison against the preceding native build found no tree or range
changes in the 1,559,148 statements in 205 files. Both native compilers
also reproduced its 811,599 standalone strict diagnostics byte for byte.
These comparisons detect regressions, not physical correctness. A separate
Python-versus-native validation spot check (smallest, median and largest
of 20 stamp candidates under 2 MB) matched all three diagnostics,
including severity and range.

The full Python/native audit also matched all 898,198 rule trees, their
ordered names, all statement trees and the parse diagnostic ranges.
187 files had no parse diagnostics; 16 required Tcl evaluation and two
had an unterminated property block. Independently of either tree, the
source reader selected 1,482 complete simple stamp assignments. Both
implementations matched all 1,482. That reader selected no `ABUT ALSO`
or direction assignments in these files; public synthetic cases exercise
both, including protected plaintext and literal TVF.

Starting from the 2,154 stamp nodes in 69 files, a separate raw-text
check verified both input ranges and the connectivity-supplying name in
every case. In 1,856 cases both operands were simple names and their
spellings were checked. The other 298 had a compound first input (110
`INTERACT`, 186 `NOT INSIDE`, two `EXPAND EDGE`); the check verified
its full source boundary, not the semantics of every child. No parsed
`DFM DIRECTION` was found in the real files. Its evidence comes from
the manual and synthetic tests.

Full Python discovery ran 1,361 tests without failures; three optional
clean-sample tests were skipped. MSVC and GCC each passed all six CTest
groups, including 12,164 exact public trees and strict parse outcomes,
11,423 clean format/reparse cases and 5,910 diagnostic range checks.
The ten-module focused suite, including the conditional kind regression,
ran 59 tests against each compiler. Production fingerprints:
Python `3dcbd9c9fa202330` (164 files); C `153f6123004a71c7` (115 files).

Strict parsing and rule-count CPU time in seconds (one warm-up, median of
three measured runs; prior/current native builds alternate run order):

| Input | Rules | MSVC prior / current | GCC prior / current | Python current |
| --- | ---: | ---: | ---: | ---: |
| 188,030 synthetic bytes; 2,048 stamps and 2,048 direction selections | 2,048 | 0.0625 / 0.0625 | 0.1094 / 0.0938 | 2.2969 |
| 10.2 MiB of real input; median size of 53 parse-clean stamp candidates | 16,113 | 1.1406 / 1.1562 | 1.2812 / 1.2812 | 56.9688 |

These are parsing measurements, not timings of physical operations.
The short native workload varies by about a timer tick; neither workload
demonstrates a general speed improvement.

**Rectangle fill and singleton clusters.** The previous implementations
flattened rectangle restrictions and accepted three-coordinate singleton
windows. All five marked `RECTANGLES` blocks and the one marked
`DFM PROPERTY SINGLETON` block now have independent operand, modifier
and source-range checks in both languages. Three fill blocks validate as
written; the other two and the singleton block validate with their external
layer or variable declarations supplied.

The generated cases separate scalar dimensions from polygon restrictions,
allow zero or large offsets, distinguish repeated singleton windows from
invalid repeated fill restrictions, and preserve the next statement on
recovery. Property tests cover ordinary and net-indexed virtual outputs,
plain aliases, conditional declarations, macro shadowing, ordinals and
the permitted vector wrappers. They do not execute layout geometry.
A combined conditional test varies known virtual vs. physical input and
negative, zero or positive spacing on both branches. All 96 consumer
operations are checked at the original source ranges. A separate
103-input comparison, including 192 additional fill rows, matched Python
on 6,413 node ranges, 332 validation diagnostic tuples and 90 clean
format/reparse cases with each C compiler.

The full Python/native audit agreed on 1,559,148 source-aligned statements,
898,198 rule trees, ordered rule names and parse diagnostics across all 205
files. No new parse diagnostics appeared: 187 files were clean, 16 had
opaque Tcl and two had an unterminated property block. Independently of
tree agreement, source tokens identified 404 complete simple fill
assignments and 138 singleton headers with a complete first definition.
Both parsers matched every one. The fill reader checks operands, options
and their ranges. The property reader checks the input order, simple
flags, case-preserving label, formula boundaries and unparenthesized
top-level conditional; it does not grade the full meaning of every formula.
Synthetic controls deliberately damage both the structure and the ranges
to verify that the readers detect differences.

The MSVC and GCC statement streams matched including all source spans.
Compared with the preceding native build, 129 top-level statements in 67
files changed. Replacing just the 404 fill and 138 singleton subtrees with
their operation names and full spans made those statements identical
again. No change was found elsewhere in the trees.

Python discovery ran 1,369 tests with three optional skips. The MSVC and
GCC Release builds each passed all six CTest groups. The public parity
suite matched 12,164 trees and strict dispositions, 11,423 clean native
format/reparse cases and 5,910 diagnostic range checks. Production source
fingerprints: Python `c5a73c585912d271` (164 files); C `dc8804682c629270`
(115 files).

A standalone, no-includes comparison found 828 additional undefined-layer
findings in 46 files: 276 singleton input positions, 276 first arguments to
`COUNT`, and 276 first arguments to `PROPERTY`. The latter are layer
arguments, not property labels. The generic parser used to treat these
names as local placeholders. Missing definitions in an isolated file
do not establish that the full design has an error.
MSVC and GCC agreed on all 812,427 standalone strict findings, with no
findings removed from the previous build. For an independent Python
check, the smallest and median files among 46 physical singleton candidates
gave 9,724 and 13,239 findings. Both native builds matched their complete
ordered codes, severities and source ranges.
A synthetic include check illustrates the distinction: one restriction
and three singleton layer uses were reported when the definition file
was excluded. All four resolved when the same entry was validated with
include expansion and the appropriate run directory. The identically
spelled property label was never reported as a layer.

Strict parsing and rule-count CPU time in seconds (one warm-up, median
of three timed runs with alternating prior/current native order):

| Input | Rules | MSVC prior / current | GCC prior / current | Python current |
| --- | ---: | ---: | ---: | ---: |
| 368,326 synthetic bytes; 2,048 fills and 2,048 singleton clusters | 2,048 | 0.0781 / 0.0938 | 0.1406 / 0.1562 | 3.6562 |
| 10,915,911 real bytes; one fill and three singleton clusters | 16,277 | 1.2031 / 1.0625 | 1.1250 / 1.2031 | 51.3594 |

The real input was the median of 46 parse-clean candidates containing
both source heads. Actual operation counts come from the parsed tree.
The synthetic native differences are about one timer tick, and the two
compilers moved in opposite directions on the real file. This is not
evidence of a general speedup.

At the end of the singleton audit, the six `DFM PROPERTY NET` operations
in its four marked examples still used nine generic binary expressions
and one constrained expression. The subsequent NET and layer-window audit
replaces those generic property fields and includes all four blocks.

**Net properties and original-layer windows.** The four NET blocks have
six operations and ten named property definitions. Independent expectations
cover every input and formula, including nested calls, the fallback arms
and the comparison attached to one property. Example 2 validates as
written; the remaining three reference layers supplied outside the block.
Both inclusion-window examples and all three deletion-window examples
preserve each original-layer reference and its location, including the
example that uses both directives. All five need an external layer
declaration for standalone strict validation. Two of the five were already
in the positional inventory. The nine curated additions therefore add
seven distinct blocks and one previously unselected topic.

A separate source check found 113 NET operations across 66 external files,
112 with property definitions and one with only input layers:
51,611 input positions, 334 property definitions, 85,022 function calls and
220 preprocessor choices within formulas. The longest input list had 595
layers. Counting physical occurrences includes repeats; there were 25
distinct complete operation texts. For each distinct text, an independent
source scan checked ordered input names and positions, property labels
and full expression ranges, function-name counts and the locations of
both arms of every conditional. Python and both native compilers matched
node ranges and produced text that reparsed to the same tree. This does
not establish the numerical value of a formula on an actual layout.

These inputs exposed a regression that a manual-only check missed. A
strictly typed reader initially stopped at a nested preprocessor in 64
previously parseable files. Treating a complete guarded value as two
expressions, not opaque text or an eagerly selected branch, retained
the original parse dispositions. Undefined-layer and physical-geometry
checks now distinguish reachable alternatives. Tests also cover a long
Boolean chain and chained ternaries: formatting cannot add enough
parentheses to make such inputs fail on reparse.

In a standalone, no-includes comparison, MSVC and GCC agreed on
834,213 strict findings. Compared with the preceding native build,
21,896 conditional-reference findings were added and 110 undefined
references were removed; there was no new parse error. On the smallest
and median-size NET candidates, Python matched both native builds on
all 633 and 12,954 respective diagnostic codes, severities and source
ranges. The median case also matched in order. The smaller file did not:
some result-database and conditional-reference diagnostics occur in a
different order, and its native output is unchanged from the prior build.

Of 1,559,148 top-level statements across 205 files, only 66 statements
in 66 files changed from the preceding native build. Replacing just the
113 NET operations with their names and complete spans made all 66
statements identical again. The comparison included spans throughout.
Neither layer-window directive occurred in the external corpus; their
evidence comes from the five reference blocks and regression tests,
not from these 205 files.

On the corpus pass the independently recognized headers matched in both
implementations: 112/112 with a first definition and 1/1 with inputs only.
All 205 files produced matching trees, ordered rule names, protected-block
counts and parse diagnostic codes and ranges. There were 898,198 rule
bodies; 187 files had no parse diagnostic. The other 18 retain their
previous dispositions, not new failures caused by the NET grammar.

Python discovery ran 1,378 tests, with three optional skips and no
failures. MSVC and GCC Release each passed all six CTest groups. Both
matched Python on 12,163 public trees, strict parse outcomes, diagnostic
code/severity multisets and dialect profiles, and on 5,914 diagnostic
ranges. All 11,420 clean inputs round-tripped. Production source
fingerprints: Python `2af74552c25131b3` (164 files) and C
`9dfcabba31e01a31` (115 files).

Strict parsing and rule-count CPU seconds, after one warm-up, median of
three timed runs with alternating prior/current native order:

| Input | Rules | MSVC prior / current | GCC prior / current | Python current |
| --- | ---: | ---: | ---: | ---: |
| 189,293 synthetic bytes; 1,024 NET operations and 1,024 of each window | 1,024 | 0.0625 / 0.0625 | 0.0938 / 0.1094 | 2.1875 |
| 10,555,763 real bytes; two NET operations, no layer windows | 15,831 | 1.2656 / 1.2656 | 1.3438 / 1.3594 | 57.0469 |

The real file was the median by size among 66 parse-clean NET candidates.
Operation counts are from the parsed trees. MSVC was unchanged; the GCC
differences are about one timer tick. This is an accuracy change, not a
demonstrated speedup.

Separately, the public test runner now formats independent files in
batches before reparsing each output. On 128 generated files (32 each
with NET properties, inclusion windows, deletion windows or raw TVF),
batched and single-process-per-file outputs were byte-identical in four
passes. Median wall seconds after one warm-up, with the order alternated:
MSVC 2.1904 to 0.1300; GCC 7.9785 to 0.2221. This measures file-to-file
formatting in the test runner, including process startup and output writes,
not parser throughput or the whole test suite. The regression test also
forces a separator collision and mismatches on both sides of a batch boundary.

**Original-layout checks.** At the preceding checkpoint all three builds
accepted an extra layer after `DRAWN ACUTE`, `DRAWN ANGLED`, `DRAWN OFFGRID`
and `DRAWN SKEW`. The four signatures take no arguments. Each topic's
complete marked rule now passes strict parsing, validation as written and
format/reparse. Independent checks compare the rule name, operation, source
boundaries and its empty operand, constraint and modifier lists.

A standalone check now has the same operation node at the top level, in a
rule, or on an assignment's right side. An independent mixed-deck test ran
all 24 orderings of the four checks at the top level, in a rule and in a
protected block. The three implementations matched all 360 expectations:
72 clean inputs; 192 inputs with exactly one parse error at the unwanted
field and three intact sibling checks; and 96 malformed protected blocks
correctly retained as opaque. Standalone plaintext after either `#ENCRYPT`
or `#DECRYPT` is covered by regression tests. Parsing an expression
fragment at the top level is distinct from classifying it as a whole
rule file: the file validator still reports `validation.no_svrf_constructs`
for an input consisting solely of an unassigned operation.

These operations produce derived error layers. Ordinary `COPY` does not
accept that input; `DFM COPY (DRAWN SKEW) EDGE` does. Negative tests require
the diagnostic on the input of the invalid copy, not on a later use of its
result. Other cases distinguish a layer actually named `DRAWN` from a
two-word operation, preserve qualified names and subsequent rules, and check
that an unwanted bracket field does not turn its label into a new assignment.
The parsers do not inspect original layout shapes, angles or grid positions.

The previous native build accepted all 36 malformed rule bodies (nine
tails on each of the four heads); both new builds rejected all 36 and
accepted all four valid controls. An independent 108-case matrix paired
four error-layer producers, an original layer and a derived edge layer
across two branches. It checked an alias after the conditional and local
aliases established inside each narrowed branch. Python and both compilers
matched all expected codes and ranges: 64 errors and 44 cases without
one. This does not prove that every path-dependent alias can be resolved.

Three physical occurrences of `DRAWN SKEW` were found in three real files:
two direct rule-body checks and one grouped input to `DFM COPY ... EDGE`.
Original-source positions and field ownership matched. The three files had
35, 45 and 3,118 standalone strict diagnostics respectively; both native
builds matched the complete, ordered Python codes, severities and ranges.
None of the other three heads occurred in these files or elsewhere in this
corpus. Across all 205 files, the 834,213 standalone diagnostic tuples
were unchanged in content and order from the previous native build.
Both compilers also produced the same 1,559,148 statement trees with
source spans as the previous native build. A separate Python/native
comparison matched every file tree, all 898,198 rule trees, all 1,559,148
source-aligned top-level statements, ordered rule names, and parser
diagnostic locations. Of the 205 files, 187 had no parser diagnostic;
agreement on the remaining 18 does not mean they parsed without recovery.

Python discovery ran 1,384 tests with three optional skips and no failures.
Both Release compilers passed six CTest groups, including the public C API
and source-anchor corruption controls. They matched Python on 12,349
trees, strict parse outcomes, diagnostic code/severity multisets and
dialect profiles, with 5,951 diagnostic ranges checked. All 11,570 clean
inputs round-tripped. Production source fingerprints: Python
`d8697976646d1c7b` (164 files); C `fab1270081256277` (116 files).

CPU seconds, one warm-up and median of three timed runs, alternating
previous/current native order. Validation used strict standalone mode
without includes or external classification. The synthetic input had
2,048 original-layout checks, 1,024 ordinary copies and 1,024 DFM copies;
the real input was the median by size of the three physical candidates.

| Input | Mode | MSVC prior / current | GCC prior / current | Python current |
| --- | --- | ---: | ---: | ---: |
| 79,455 synthetic bytes, 1,024 rules | Parse and count rules | 0.0312 / 0.0312 | 0.0781 / 0.0781 | 1.1094 |
| Same input | Validate | 0.0312 / 0.0469 | 0.0938 / 0.0781 | 1.7500 |
| 352,818 real bytes, 1,074 rules | Parse and count rules | 0.0469 / 0.0469 | 0.0781 / 0.0781 | 1.8438 |
| Same input | Validate | 0.0781 / 0.0625 | 0.0938 / 0.1094 | 3.0469 |

The native parse medians were unchanged on both inputs. Validation
differences went in opposite directions and were about one timer tick;
these results do not show a general speedup. Two related limitations
were recorded at that checkpoint. In a six-case test of `DFM COPY ... EDGE` and
`DFM COPY ... CLUSTER`, both validators accepted all combinations of
original polygon, derived edge and derived error inputs. Only error to
edge and edge to cluster are allowed. Separately, an alias bound while
two branches have different result kinds can lose that distinction when
later used under a narrower guard.

**Copy conversions and implicit dimensional inputs.** The copy input check
and the type seen by its consumers now use the same conversion rules.
The six previous controls reject all four wrong inputs and still accept
both valid conversions. The 12 already-selected manual examples now also
check the final copy against both a valid consumer and a deliberately
invalid one. External layers are supplied for the ten fragments; examples
11 and 12 already contain their declarations. These are stronger checks
on the same 12 blocks, not additional topic coverage.

An independent 336-case matrix exercised mixed and homogeneous layer
lists, unknown guarded inputs, invalid numbers and downstream consumers.
Python and both C builds matched the expected 400 copy diagnostics and 14
consumer diagnostics, including their complete input ranges. Forty-nine
cases had none. The rule-file format section of the reference distinguishes
an implicit layer definition from a dimensional edge selector: `(A)`
selects negative edges, whereas `(ANGLE A == 45)` supplies a derived layer.
Treating both as negative edges initially introduced 112 spurious copy
diagnostics in 16 real inputs; the intermediate build was not used as the
release baseline. The parsers do not determine the geometry in a cluster,
model every preserving-layer declaration, or resolve every path-dependent
alias.

The rule-file format chapter also contains a bound-first dimensional check,
outside the dictionary example count. Both parsers preserve its layer order,
bound and implicit-expression span. Selecting edges on its other operand
produces the expected diagnostic. A 72-case matrix varies the bound position,
selected layer, delimiters, operation and line breaks. A separate regression
ensures that a following infix check stays independent rather than becoming
an extra input on the preceding line.

On 205 private files, MSVC and GCC produced identical JSON records for
statements with spans and strict standalone diagnostics (ignoring record line
endings). Of 1,559,148 top-level
statements, an intermediate comparison found 137,567 implicit operands that
previously had a spurious negative-edge wrapper, across 5,838 statements in
107 files. A second comparison found 384 previously lost post-bound edge
selectors across 16 files (352 positive, 32 negative). Removing the spurious
wrappers or restoring the post-bound selectors, including their source spans,
explained every native AST change in the respective comparisons.

Relative to the preceding parser checkpoint, strict diagnostics went from
834,213 to 818,493: 16,946 fewer multiple-edge reports and 1,226 new
implicit-input/edge-selection reports. No other diagnostic family changed.
No new copy-type diagnostic was issued on this corpus. These are source-level
checks, not Calibre execution or a count of invalid production decks.
On the final builds, all 1,559,148 statement trees matched Python. All
818,493 diagnostic tuples (code, severity, line/column ranges and offsets)
matched as multisets on all 205 files. The order matched on 203 files; the
copy, layer-kind and dimensional diagnostics also matched in order on the
other two. With includes disabled, the two largest groups were conditional
references (618,292) and undefined references (186,402). Tolerant parsing,
separate from validation, retained the same 187 diagnostic-free files and
the same 16 opaque Tcl and two unterminated property-block diagnostics.

An independent check of the source at all 1,226 reported ranges, in 68 files,
found both the operation and its edge selector. In a separate source search,
29,687 simple bound-angle inputs matched the operation, layer name, numeric
bound and exact character ranges in the native tree. The two other textual
matches fell inside a block comment, not in the tree.

Warm process CPU seconds, median of three measured runs after a warm-up,
with alternating native run order:

| Input and work | MSVC before / after | GCC before / after | Python after |
| --- | ---: | ---: | ---: |
| Synthetic, parse | 0.0312 / 0.0312 | 0.0938 / 0.0938 | 1.1719 |
| Synthetic, validate | 0.0469 / 0.0469 | 0.0938 / 0.0781 | 2.0625 |
| Real, parse | 0.2500 / 0.2500 | 0.2500 / 0.2812 | 9.7188 |
| Real, validate | 0.2812 / 0.2656 | 0.3594 / 0.3750 | 14.9688 |

The synthetic input has 76,889 bytes and 1,024 rules; validation now rejects
all 256 intentionally wrong conversions. The real input is the median by
size of 107 files containing a lexical copy command: 1,771,386 bytes and
196 rules, with 130 diagnostics before and 103 after. These two inputs do
not establish a general speedup. Tested source fingerprints: Python
`fc8cda568f89ed28` (164 files), C `ff6ef796b146475a` (116 files).

At that checkpoint, eight negative probes still passed in both implementations: they
cover mixed virtual/physical inputs, unmerged polygon provenance and
restrictions on declared path- or multigon-preserving layers. A positive
control copying two path-preserving layers with `REGION` remains accepted.
The reference contains one complete deck for each of `LAYOUT PATH LAYER`
and `LAYOUT MULTIGON LAYER`. Both parse, but the declarations are generic
directive arguments rather than typed layer declarations. Neither was added
to the independent topic count on the strength of parsing alone.

At that checkpoint the Python suite ran 1,394 tests with three optional corpus tests skipped.
Both C compilers passed all six CTest groups, including 12,561 public AST
and validation comparisons, 11,782 clean format round-trips and 6,067
diagnostic-range checks. All 774 previously selected dictionary examples
still matched; the independent whole-example count was 389 of the
714 topics with examples.

**Preserving layers, copy and sizing.** The two complete declaration
examples now have expectations derived from the source: original numeric
layer mappings, declaration names and ranges, four rule-body copies,
and a path-to-region conversion followed by sizing its output. Both
unmodified decks validate. Appending a direct `UID` copy or a direct
`SIZE` of the preserving layer gives a diagnostic; converting first is
accepted. These two blocks bring the direct inventory to 391 topics.

The eight previously missed copy diagnostics now identify the offending
operands. The two-preserving-input `REGION` control remains valid.
An independent matrix enumerates all 81 mappings from two preprocessor
switches to path, multigon or no declaration. Across nine use contexts and
six operations, 4,374 checks have 1,332 expected findings: 376 sizing
inputs, 666 copy inputs and 290 inapplicable region options. An unknown
precise kind does not make a layer safe to size if both possible kinds
prohibit sizing. A choice legal on at least one possible branch is not
treated as an unconditional type error.

The reference also lists nine layout settings that cannot accompany either
declaration, plus one path-only setting. All 19 prohibited combinations
previously validated. The three implementations now flag the later statement;
the seven permitted same-branch combinations and 26 opposite-branch controls
stay clean. The regression also swaps the declaration and setting, checks
a conditional warning in tolerant mode, and distinguishes conflicts that
are certain across complementary branches from merely possible conflicts.

Both final native builds produced exactly the same source-spanned JSON
statements on all 205 external files as the previous native checkpoint
(1,559,148 top-level statements). No preserving-layer declaration occurs
in these trees. The unchanged corpus tests for regressions; it cannot
stand in for either of the two independent reference decks.

Python matched all 1,559,148 full statement trees. Strict standalone
validation matched all 818,493 diagnostic tuples as multisets on all
205 files (code, severity, line/column ranges and offsets). Full order
matched on 203 files; dimensional, copy and layer-kind findings matched
in order on all 205. The last configuration check only runs for a
preserving-layer declaration. After adding it, both final C builds
repeated the entire corpus without changes, and final Python validation
repeated nine size quantiles including both extremes: all 110,763 tuples
also matched in order there. Includes were not expanded.

Both final C builds returned trees on all 205 files in tolerant mode:
187 clean, 16 with opaque Tcl and two with unterminated property blocks.
The native public comparison matched 12,561 normalized ASTs, strict
dispositions and validation code/severity multisets. All 11,781 clean
inputs round-tripped; 6,068 diagnostic-range checks had no differences.
The Python suite ran 1,403 tests with three opt-in corpus tests skipped;
all three also passed when separately enabled on a real deck. Both C
compilers passed all six CTest groups.

Warm process CPU seconds, median of three runs following a warm-up,
with alternating native run order on a shared host:

| Input and work | MSVC before / after | GCC before / after | Python after |
| --- | ---: | ---: | ---: |
| Synthetic, parse | 0.0469 / 0.0469 | 0.0938 / 0.1094 | 1.9062 |
| Synthetic, validate | 0.1094 / 0.0938 | 0.1406 / 0.1250 | 3.9062 |
| Real, parse | 0.2656 / 0.2812 | 0.2969 / 0.2500 | 10.7500 |
| Real, validate | 0.4219 / 0.4531 | 0.4375 / 0.4531 | 19.4219 |

The synthetic input has 136,920 bytes and 1,024 rule blocks; it includes
256 intentionally invalid preserving-layer copies, all missed before and
all reported now. The real input is the median by size of 107 lexical
copy candidates: 1,771,386 bytes, 196 rules, and 103 standalone validation
diagnostics before and after. The timings do not show a general speedup.
Production fingerprints: Python `3ae5b8a1e9ac270d` (165 files) and C
`538b63fb12a29c9b` (117 files).

The input decks, reference examples and layout databases are not
redistributed. The checks do not execute Calibre. At that checkpoint five
disallowed severity values and one asymmetric magnification still passed.
Seven comparison cases also passed; subsequent checks of the command-specific
reference showed that equal directional factors were not a permitted control.
Numeric aliases and preservation through all Boolean operations were not established.

**Input exceptions and results magnification.** Three severity examples, one
exception-database example, two global magnification examples and two check-map
examples have source-derived field and span checks. One severity example
was already counted as positional. An additional complete array-mapping
line from an incomplete illustration is tested but not counted as a whole
example. The six standalone decks validate unchanged; the two whole check-map
decks validate after declaring their external layer inputs.

An independent reader of the exception tables drives 1,848 validations: 84
names, levels -1 through 9, with and without RDB output. The tests compare
diagnostic codes and exact ranges. Separate cases cover duplicates and RDB
dependencies before or after use, complementary branches, plaintext protected
blocks and uncalled macros. All seven forbidden path-preservation levels
across four exception types are rejected in either declaration order.
Directional output keywords are disallowed with path preservation even if
the two factors are equal or the only explicit factor is 1. The corresponding
scalar forms and keyword-looking rule names, filenames, labels and array
cell names are controls, not failures.

The two native builds agreed on all 205 external files, including all
1,559,148 top-level statement trees with spans and all 818,493 ordered
strict standalone diagnostic tuples. Compared with the preceding native
checkpoint, 63 files changed tree shape and no file changed its statement
count or diagnostic sequence. Five files contained 37 severity directives;
58 contained a global magnification directive. Python separately matched
all 186,435 statement trees and all 5,273 ordered diagnostics in those
63 files. Independently, the spelling and original ranges of all 95 of
these source statements and their 132 fields matched the native trees;
Python also matched those expectations when parsing the extracted rows.
There were no anchored check-map or path-preservation directives
in this corpus; their positive and negative evidence comes from the local
reference and the public synthetic tests. No layout analysis was performed.

At that checkpoint three negative probes still passed in Python, MSVC and GCC: different
scalar magnifications on two maps with the same literal filename, a precision
override on only one of two such maps, and an override whose explicit filename
matches the global results database. These cross-declaration rules are not
included in the claims above.

Warm process CPU seconds on a shared host (one warm-up, median of three
measured runs, alternating native run order):

| Input and work | MSVC before / after | GCC before / after | Python after |
| --- | ---: | ---: | ---: |
| 1,024 synthetic check maps, parse | 0.0156 / 0.0156 | 0.0625 / 0.0781 | 0.4844 |
| Same, validate | 0.0156 / 0.0156 | 0.0625 / 0.0625 | 0.9531 |
| Real severity input, parse | 0.0469 / 0.0625 | 0.1094 / 0.1094 | 1.9219 |
| Same, validate | 0.0625 / 0.0625 | 0.1250 / 0.1250 | 3.2656 |

The synthetic input was 63,645 bytes; all 256 deliberately incompatible
maps now receive diagnostics, versus zero before. The real input was
the median of five severity-containing files by size (342,364 bytes,
1,074 rules, 24 standalone validation diagnostics before and after).
The small native differences are one timer tick, not evidence of a
general speed change. Production fingerprints: Python `03ee0062128a9299`
(168 files), C `0247d6dc1dca737f` (120 files).

All 1,413 Python tests passed with the local reference, the native executable
and a real input enabled. MSVC and GCC each passed all six CTest groups,
including 12,561 public AST, strict disposition and validation comparisons,
11,778 clean format/reparse checks, and 6,071 matching diagnostic ranges.

**Global results files, precision and magnification.** All five marked
global destination examples and the marked library-name example now have
independent checks of field values and source ranges. Five validate as
written. One parses and round-trips but refers to external layers. The
precision illustration contains a placeholder and is not counted as a whole
example. This adds two topics and six distinct blocks to the inventory.

The three negative probes above now have the expected diagnostics in Python
and both C builds. Matching filenames are case-sensitive literals, not
filesystem lookups. A missing override differs from an explicit one;
known equivalent expressions agree. Opposite preprocessor branches do not
conflict. Unknown numeric values are not evidence of inequality.

The two native builds matched the preceding build on all 818,493 ordered
strict standalone diagnostics in the 205 external inputs. Independently
checking original source ranges and values found 148 results destinations
and 58 precision statements in 148 files, with 226 fields in total.
The full MSVC trees and the same extracted declarations in Python, MSVC
and GCC matched that independent projection. There were no anchored check
maps in these inputs. The public and reference tests supply their evidence.

The Python suite passed all 1,417 tests, and both native builds passed
all six CTest groups. The public cross-parser comparison covered 12,560
trees and strict parse outcomes, 11,777 clean formatting round-trips
and 6,071 diagnostic ranges. At that checkpoint two further probes remained open: conflicting
formats for the same destination and mapping the same rule to that
destination twice were still accepted. No Calibre execution is implied.

**Result map destinations and formats.** Both of those probes now fail
with the appropriate diagnostic. Destination spelling remains literal and
case-sensitive; direct rule and group names compare without ASCII case.
Two implicit outputs share the active global destination even when its
filename cannot be resolved. Explicit environment paths and pipes are
not assumed to alias an ordinary filename. Format defaults are evaluated
within the same branch as the global filename. A map can therefore use
different destinations or formats on disjoint preprocessor paths.

Eight contrasting cases from the check-map usage discussion exercise
errors and permitted alternatives. They are additional evidence, not
new marked worked examples. An independent matrix enumerates concrete
values of two switches and checks all diagnostic codes, severities and
source ranges for 1,652 decks in Python, MSVC and GCC. Of these decks
560 are clean. The other decks produce 1,109 definite errors and 780
conditional warnings. Cases cover format
aliases, explicit or implicit destinations, missing global declarations
and overlapping or complementary mapping statements. Separate tests cover
the inherited GDS layer/datatype limit, OASIS versus GDS map options,
ASCII pipes and text prefixes/suffixes, and PROPERTIES with array output.

At that checkpoint, mapping different maxima for the same rule to different files and mixing
explicit and omitted label suffixes for one file still passed in all three
builds. Output labels, group membership and run-time layout contents are
not resolved by the destination checks.

Warm process CPU seconds for standalone strict validation (one warm-up;
median of three measured runs, alternating native build order):

| Input | MSVC before / after | GCC before / after | Python after |
| --- | ---: | ---: | ---: |
| 2,048 maps, 512 files, two deliberate conflicts per four maps | 0.0156 / 0.0312 | 0.0625 / 0.0625 | 0.6719 |
| 2,048 distinct selectors sharing a file with a conditional default format | 0.0312 / 0.0312 | 0.0469 / 0.0625 | 0.5781 |
| Representative real file with a global output declaration | 0.2656 / 0.2031 | 0.2969 / 0.2812 | 9.0938 |

The first case now produces all 1,024 expected diagnostics (zero before);
the second remains clean. The real file was the median of 148 candidates
by size (1,577,480 bytes, 163 rules, 93 standalone diagnostics). A few
native timer ticks on a shared host do not establish a general speedup.

With the local manual and a real input enabled, all 1,424 Python tests
passed. MSVC and GCC each passed seven CTest groups. The separately
runnable output group passed all 21 tests on each compiler. Across all
205 real inputs both native builds reproduced the previous 1,559,148
source-spanned statement trees and all 818,493 ordered strict standalone
diagnostics. A search of the complete native trees, including nested
statements, found 148 global output declarations, 58 precision statements
and no check maps. Thus the corpus establishes stability, not positive
evidence for these new mapping rules. Production fingerprints:
Python `48253688f8f4d28e` (170 files), C `1bc6a5528ee87f56` (121 files).

**Result limits and label inheritance.** Ordinary `DRC MAXIMUM RESULTS`
and `DRC MAXIMUM VERTEX` now expose the count or `ALL` as a located
argument. Three previously positional examples now also check the typed
fields, original ranges, round-trip and standalone validation. The number
of distinct selected examples is unchanged. Five further contrasts from
the check-map usage discussion test required failures and permitted
inheritance; these are not marked examples and do not increase that total.

Maps for the same direct rule or group must agree on their maximum counts
even on different files. Labels instead belong to the destination: omitted
labels inherit the active global defaults, including on a different binary
output. A different file may consistently override the defaults. Tests
distinguish literal spellings, earlier string declarations and unknown
environment values. No environment lookup or layout execution is involved.
Checks include exact integer counts across the floating-point precision
boundary and the different GDS and OASIS expansions of a vertex limit of
`ALL`. The reference does not assign a separate numeric expansion to
`ALL` for ASCII; validation does not invent one.

An independent matrix evaluated four assignments of two switches for
each of 2,592 decks. All three implementations matched the expected
diagnostic codes, severities and source ranges: 1,304 clean decks, 574
definite errors and 714 conditional warnings. This is separate from the
1,652 destination/format decks. Cross-topic regressions also cover a
qualified rule name and a global limit in a plaintext protected block,
referenced from outside the block.

In 205 real inputs, 129 global result limits were independently identified
from the source (128 `ALL`, one number). Their typed values and exact ranges
matched in Python and both C builds. There were no ordinary global vertex
limits or check maps. On ten inputs selected at evenly spaced size ranks
among those 129, Python and native matched on all 87,031 statement trees
and all 39,123 ordered strict standalone diagnostics. A separate check
of four source-confirmed qualified rule names found all four intact and
no rule named after the numeric suffix alone. Production fingerprints:
Python `579bb512400552d1` (172 files), C `baf4133307bc8cc8` (123 files).

Both native builds matched across all 1,559,148 source-spanned statements.
Compared with the previous build, exactly the 129 predicted input trees
changed; all 818,493 strict standalone diagnostics retained their order,
codes, severities and locations. All 1,432 Python tests and all seven CTest
groups passed on MSVC and GCC. Per compiler, the output group ran 29 tests
and the measurement group 112. The general comparison checked 12,560 ASTs,
11,777 clean format/reparse cases and 6,071 diagnostic ranges.

Strict standalone validation, warm process CPU seconds (one warm-up and the
median of three runs, alternating native build order). The timed runs below
were taken after the concurrent test suites finished.

| Input | MSVC before / after | GCC before / after | Python after |
| --- | ---: | ---: | ---: |
| 2,048 maps; 1,024 mismatched per-rule counts | 0.0156 / 0.0156 | 0.0469 / 0.0312 | 0.5625 |
| 2,048 maps; 512 conditional inherited-label conflicts | 0.0156 / 0.0156 | 0.0312 / 0.0469 | 0.5469 |
| Median real candidate for a global count | 0.1562 / 0.1562 | 0.1719 / 0.1875 | 6.5938 |

Both synthetic decks previously had zero diagnostics; strict mode now
reports the expected 1,024 and 512. The real deck (1,654,423 bytes, 177
rules) retained its 97 standalone diagnostics. On this input, parse-only
CPU was 0.0938 s MSVC, 0.1406 s GCC and 3.6875 s Python. A difference of
one native timer tick does not establish a speedup or regression.

At that checkpoint, two manual constraints had reproducible counterexamples: different
`AUTOREF` prefixes on one destination, and reusing an `AREF` cell on the
same layer/datatype with incompatible dimensions. Both were accepted.
The controls using separate files or identical dimensions remain valid.
Separately, `DRC SELECT CHECK` and `DRC UNSELECT CHECK` split an
unquoted colon-qualified numeric rule name. The same spelling stayed intact
in a rule definition and in `DRC CHECK MAP`.

**Rule selection and map arrays.** Nine reference topics cover DRC, DFM and
ERC rule selection, including the DRC original-layer variants. Eighteen
complete worked blocks are now checked for the command, flags, names or
layer arguments, and their locations; seventeen also validate as written.
The remaining example needs its external original-layer declaration.
Fifteen blocks and six topics are newly covered; three blocks previously
checked only as positional arguments now have field-specific expectations.
Quoted keywords, colon-qualified numeric names, lists split across lines
and the line restriction on ERC flags have separate positive and negative
tests. The independent selection, output and measurement groups can run
concurrently on each compiler.

A mixed-deck test also checks what independent runs cannot: an ERC rule
selector, a DRC output map and a `SNAP` assignment in all six orders.
Each statement can be valid or invalid, in plain text or inside a
plaintext `#DECRYPT` block. The 96 combinations include 12 clean decks
with exact statement boundaries and format/reparse checks. The other 84
produce exactly the expected 144 diagnostics at their original source
ranges in Python, MSVC and GCC.

The previous array and prefix counterexamples are now diagnosed.
An independent matrix checks 1,440 configurations of names, ordered
dimensions, output layers and datatypes, substitute lists, destinations
and conditional definitions: 908 clean, 196 definite errors and 336
conditional warnings. Two reference directives embedded in abbreviated
examples are checked separately and do not count as whole examples.
A second matrix uses exact rational segment intersections to classify
1,200 ordered three-, four- and five-point outlines independently of the
production algorithm: 394 simple and 806 invalid. Additional cases cover
the order of rectangle corners, explicit closure, concavity, backtracking
and unknown coordinates. These are static checks, not Calibre executions.

Across 205 real inputs, 791 original selection statements contained 843
fields. The command, types, values and exact source ranges matched both C
builds and Python when checked directly against those original rows.
There were 206 DRC selects, 346 DRC unselects, 238 ERC selects and one
DRC select by layer. Only those four of the nine syntax variants appeared
in the corpus. No check maps occurred; the array evidence comes from the
manual and constructed tests, not from production input.

The final C builds had identical streams across all 1,559,148
source-spanned statements. Exactly 120 file trees changed from the
preceding builds. Replacing the selection subtrees with their start
offsets made all 205 trees identical to their predecessors; no selection
statement was added or lost. The selector and array changes alone left
all 818,493 strict standalone diagnostics in their previous order. The
independent regression comparison on each compiler also matched 12,560 ASTs, 11,777
clean format/reparse cases and 6,071 diagnostic ranges.

On all 120 inputs with selection statements, Python and C matched on
1,175,186 full statement trees and 655,356 ordered strict diagnostics.
On the other 85 files they matched on all 383,962 statement trees and
on the content and multiplicity of all 163,137 diagnostics. Initially,
two of those files exposed a traversal-order difference: C reported
conditionally defined mapping layers before the conditional RDB header
that precedes them. Queuing the format selector last on the C work
stack visits the header first, without sorting unrelated diagnostics.
An independent set of 128 combinations of conditional settings, default
or explicit files, mapping order and plaintext protection matched the
expected 192 diagnostic codes and source ranges in order on both final
C builds and Python. Before the change, C misordered 56 configurations.
On the two affected real inputs, both C builds now match Python on all
633 and 66,446 ordered findings respectively. Two header warnings per
file moved; removing them leaves identical sequences. No diagnostic
was added, removed or assigned a different source range. A full rerun
of both final native validators confirmed that the other 203 files
kept their exact original order. This closes the cross-language
comparison at 205/205 files for both statement structure and the order
of all 818,493 standalone strict diagnostic tuples.

The three concurrent CTest groups ran 14 selection, 38 output and 112
measurement tests on each compiler. The mixed configurations are cases
within one selection test, not an additional 96 unittest methods.
Python passed all 1,447 tests and each compiler passed all eight CTest
groups. Production fingerprints: Python `9d750b1672392b46` (175 files);
C `79f41b0d80ca7a2e` (126 files).

Warm process CPU seconds after all correctness jobs finished. One warm-up
was discarded; each cell is the median of three more runs, alternating
the order of the native builds. The real input is the middle size rank
among the 120 files containing selection statements (1,703,124 bytes,
182 rules). Strict validation disables includes and external classification.

| Input | Mode | MSVC before / after | GCC before / after | Python after |
| --- | --- | ---: | ---: | ---: |
| 2,048 qualified selections | Parse | 0.0156 / 0.0156 | 0.0469 / 0.0312 | 0.2500 |
| 2,048 qualified selections | Validate | 0.0312 / 0.0156 | 0.0469 / 0.0312 | 0.3750 |
| 2,048 array and prefix maps | Parse | 0.0156 / 0.0156 | 0.0469 / 0.0469 | 0.3125 |
| 2,048 array and prefix maps | Validate | 0.0156 / 0.0156 | 0.0312 / 0.0469 | 0.6250 |
| 1,024 substitute polygons | Parse | 0.0156 / 0.0156 | 0.0312 / 0.0312 | 0.3125 |
| 1,024 substitute polygons | Validate | 0.0156 / 0.0156 | 0.0469 / 0.0469 | 0.6875 |
| Median real input | Parse | 0.1094 / 0.1094 | 0.1406 / 0.1562 | 3.8906 |
| Median real input | Validate | 0.1719 / 0.1875 | 0.2344 / 0.2031 | 7.0156 |

The 512 false findings on the valid selection deck disappeared. The
invalid array and polygon decks had produced no findings; they now
produce the expected 1,024 and 512. The real input kept its 99 standalone
findings. The small native timings are close to the timer resolution;
these measurements do not establish a general speed change.

At that checkpoint, separate probes for ERC output found that all three builds accepted two
declarations of `ERC RESULTS DATABASE`, `ERC MAXIMUM RESULTS` or
`ERC MAXIMUM VERTEX` in unconditional sequence despite the once-per-deck
restriction on each. Single declarations remain valid, and the existing validators already reject
mutually exclusive database modes and a fractional maximum.
In the real corpus, a physical-line scan found 19 database declarations
in 19 files, three maximum-results declarations in three files and no
maximum-vertex declarations. No file had two such rows of the same kind.
That does not rule out duplication
when includes are expanded.

**ERC output, reporting and operation limits.** Fourteen complete examples from ten topics
are checked against fields in the original statements and all validate
as printed. Ten blocks previously had only positional checks; four
blocks and four topics are newly covered. The execution example also
combines an ERC database, a cell signature, a summary, a selector, a
group and three rule checks. None of these tests runs circuit extraction.

The limits keep their complete three- or four-word heads. `ALL` is an
option, not part of the head; numeric expressions retain their trees and
ranges. `DRC MAXIMUM RESULTS NAR` accepts zero, while
`LVS PATHCHK MAXIMUM RESULTS` starts at one. Global DRC and ERC counts
start at zero and their vertex limits at four. Only the global DRC limits
set maxima for a DRC check map. Database
and summary filenames are single case-preserving fields; `APPEND` in a
summary has no argument, unlike `APPEND` in a DRC result database.
The DRC and ERC cell-signature statements both group `CELL SPACE` and
distinguish the three optional modifiers of `YES` from a bare `NO`.

Six independently scoped settings have a once-per-deck contract. A
truth-table oracle enumerates four possible worlds for 4,374 sequences
of three declarations. Of these sequences, 288 are clean. The others
produce 3,780 definite errors and 2,424 conditional warnings, all on
the later declaration. The independent option-language test covers 773
sequences: 40 valid and 733 rejected at the first forbidden field.
A third matrix uses exact fractions, independently of either evaluation
engine, to grade 936 literals, divisions, variable references and
absolute values against all six count limits: 330 valid, 606 invalid.
A nested include check also verifies that the duplicate in a plaintext
protected block points to the leaf file, with its original range and
include stack.

A separate cross-topic replay combined three guard arrangements, both
summary heads, four flag sequences, both operation limits and four count
values, with two repeated ERC selections in every input. Across 192
decks per mode, 15 were clean, 64 had one finding, 83 had two and 30 had
three. All 320 findings per mode matched independently expected codes,
severities and source ranges; Python and both native builds also agreed
on their order. The 64 partial-overlap warnings became errors in strict
mode, without adding another finding.

Six of the ten topics appeared in the real corpus: 148 DRC summaries,
66 NAR limits, 19 ERC summaries, 19 ERC databases, three ERC maximum
results and two execution switches across 153 files. Independent source
checks matched all 257 rows in Python and both C builds: 186 filename
fields, 84 options and five numbers with exact ranges, plus two switch
values. No physical file repeated one of the six single-declaration
settings. No standalone input provided an ERC vertex limit, a DRC or
ERC cell signature or an LVS PATHCHK maximum.
The boundary and error cases come from the manual rules and constructed
inputs, not from agreement between implementations.

Both native compilers emitted identical spanned statement streams across
all 205 standalone files: 1,559,148 statements before and after. The
streams changed in 151 files. Replacing only source-identified target
declarations with location markers made the old and new streams match in
every file; no declaration was lost or added. The complete strict
diagnostic streams also matched between both native builds and the
previous build: all 818,493 code, severity and location tuples stayed in
the same order, with includes and external classification disabled.

The final Python-to-native comparison also matched all 1,559,148
statement trees and the order of all 818,493 diagnostic tuples on the
205 files. The full Python suite passed all 1,455 tests with none skipped.

Each compiler passed all eight CTest groups, including 46 output, 14
selection and 112 measurement tests. The general comparison matched
12,560 trees, 11,777 clean format/reparse cases and 6,071 diagnostic
ranges. Production fingerprints: Python `4fa332a0981a050d` (175 files);
C `ef05235f67556dbe` (126 files).

Warm process CPU seconds, measured after all correctness jobs finished.
Each cell is the median of three runs after one warm-up, alternating
the order of the old and new Release binaries built with the same compiler
flags. The real input was the middle size rank among the 153 files that
contain one of the ten declarations: 1,511,439 bytes and 1,021 rules.
Validation is strict and standalone; no includes or external classification.

| Input | Mode | MSVC before / after | GCC before / after | Python after |
| --- | --- | ---: | ---: | ---: |
| 2,048 summary paths | Parse | 0.0156 / 0.0156 | 0.0312 / 0.0312 | 0.2188 |
| 2,048 summary paths | Validate | 0.0156 / 0.0000 | 0.0312 / 0.0312 | 0.3594 |
| 1,024 guarded database pairs | Parse | 0.0156 / 0.0000 | 0.0312 / 0.0312 | 0.2656 |
| 1,024 guarded database pairs | Validate | 0.0156 / 0.0156 | 0.0312 / 0.0312 | 0.4219 |
| 2,048 operation limits | Parse | 0.0156 / 0.0000 | 0.0312 / 0.0312 | 0.1875 |
| 2,048 operation limits | Validate | 0.0156 / 0.0000 | 0.0312 / 0.0312 | 0.3125 |
| Median real input | Parse | 0.0938 / 0.0781 | 0.0938 / 0.1094 | 2.8906 |
| Median real input | Validate | 0.1250 / 0.1250 | 0.1406 / 0.1719 | 5.1406 |

Both previous native builds reported 2,048 false findings on the valid
summary paths and missed all 2,046 repeated databases and 512 zero
PATHCHK limits. Both new builds and Python gave the expected counts. The
real file retained three findings. A recorded zero means no process CPU
tick was charged, not zero elapsed time. On the real file, MSVC validation
was unchanged and GCC validation was slower in this run; these timings
do not establish a general speedup.

At that checkpoint, two related controls remained outside the change. All three builds split
an unquoted mixed-case path in `DFM SUMMARY REPORT` and accept conflicting
write modes or the DRC-only `EXECUTED` option there. `LVS REPORT MAXIMUM`
is documented as a positive integer or `ALL`, at most once per deck; all
three accepted zero, a fraction and two unconditional declarations. A scan
found sixteen physical uses of the latter, one per file, and no physical
DFM summary. The next comparison addresses both gaps.

**DFM summaries and LVS/PERC report counts.** Four whole examples from
four topics now have independent field, source-range, round-trip and
strict-validation checks. The DFM summary and LVS count had previously
only been checked for positional spelling. The PERC report and placement
list maxima contribute two new whole blocks and two new topics. Their
examples include separate report settings and rule-check selections.

Nine count directives now use a common specification for their complete
head, minimum, scope and permission to use `ESTIMATE`. The native table
is checked in and verified against that specification; a C-only build does
not require Python. A full-suite check initially caught a missing DFM
entry in the packaged directive contracts. The runtime registry now reads
those contracts directly from the packaged data rather than maintaining
a second table. All 26 projected contract records had identical keyword
heads, alternatives, order and clauses before and after the registry
switch. The registry rejects duplicate heads.

A PERC run can override the LVS report limit without
repeating the same declaration. The placement-list limit is independent;
none of these three limits constrains a DRC check map. A DFM summary
keeps a literal filename and ordered options; `EXECUTED` remains DRC-only.

Each of 270 mixed decks was tested in permissive and strict mode. Per
mode, 18 were clean, 81 produced one finding, 117 produced two and 54
produced three. Of the 477 expected findings per mode, 90 changed from
warnings to errors in strict mode. A separate exact-fraction check
graded 216 divisions, absolute values and variable references: 51 were
valid and 165 invalid. A filename-boundary replay exercised all nine
possible first words of longer commands below `LVS REPORT` and
`PERC REPORT`. Of 108 case, punctuation and line-break combinations, the
previous native build misread 42. Both final native builds and Python
kept all 108 filenames; the Python fields also matched the original
spellings and survived format/reparse.

There were 20 physical declarations in 18 external files: sixteen LVS
report limits, two PERC report limits and two placement-list limits.
All 16 numeric values and four `ALL` options matched independently read
source fields and ranges in each implementation. No file contained a
DFM summary or repeated a report limit of the same kind. After normalizing
only the CLI record terminator (CRLF versus LF), both compilers emitted
identical spanned statement and strict diagnostic streams. The only AST
changes from the preceding feature checkpoint were the identified
declarations in those 18 files.
On all 205 files the final Python and C parsers matched field by field on
1,559,148 statements (using recovery if strict parsing stopped). Strict
standalone validation was checked separately: all 818,493 tuples matched
on code, severity, line, column, offsets and order.

Cross-file regression tests exposed a separate problem: sorting original
character offsets does not order statements from different files. In six
of 18 guard, limit and strictness combinations the previous Python build
blamed the earlier parent declaration. In permissive mode it also raised an
error instead of a warning. Both previous C builds correctly located these
findings. The two parsers now visit configuration statements in expansion
order without sorting locations. The 18 cases and 14 related cases agree
on code, severity, physical offsets, line, column and include stack. They
cover nested plaintext protection, repeated inclusion of the same file,
preservation settings and map variables declared before or after use.
Another 432 cases combine four map-name roles, declaration and usage
guards, and three placements across files. Per mode, 132 cases were clean;
60 errors and 24 warnings in permissive mode became 84 errors in strict
mode. All three implementations matched the independent expectation.

A staged real parent and its three available child files produced nine
source segments; six other include targets were missing. Both C builds
and Python returned the same seven ordered strict findings. The 214
permissive findings agreed on code, severity, original ranges and include
stack but not presentation order: for example, native diagnostics can
interleave a parser warning with errors. This check does not assume the
missing dependencies are valid or silently substitute empty files.

A separate audit graded all 534,360 single-line `LAYER MAP` statements in
187 real files against the source, including 332 constrained rows. All
1,603,386 numeric fields and 638 comparisons matched the native statement
trees; 26 equality rows had no space between `TEXTTYPE` and `==`.
An independent selection of 100 distinct rows also matched in Python and
both C builds, including constraint and value ranges.

The same 187 files contain 118,888 physical `LAYER` declarations with
143,425 numeric and 34 named members. All 11,243 distinct rows produced
the original name (case-normalized), ordered members and full statement
range when replayed in Python and both C builds. That includes two distinct
rows with digit-initial names. This is positive parsing evidence, not validation
of the full grammar: at that checkpoint fractional and excessive IDs passed,
and a negative ID could detach as a separate statement. These cases now have
independent negative tests in the original-layer suite above.

Another gap at that checkpoint was `LVS REPORT WARNINGS`.
All five worked examples were dispatched as plain `LVS REPORT`, producing
seven spurious argument-shape diagnostics in Python and both C builds.
The five examples now have typed-field checks; two previously had generic
positional checks without validating the warning semantics.

With the local manual, a real input and the companion native executable
enabled, all 1,466 Python tests passed without skips. Each compiler
passed eight CTest groups, including 56 output tests, 14 selection tests
and 112 measurement tests. Each general comparison matched 12,560 trees,
11,777 clean format/reparse cases and 6,071 diagnostic ranges. A separate
MSVC release configured without Python or a companion checkout built
successfully and passed its native API tests. Conversely, an isolated
Python process with only the parser package and standard library loaded
all 26 contracts and reproduced the valid-report and duplicate-limit cases.

Production fingerprints: Python `c70892c259d50597` (176 files);
C `2ba6a9563b5f11b1` (127 files).

After the conformance runs finished, timing used one warm-up and the
median of three process-CPU measurements with warm filesystem caches.
The two Release builds for each compiler were run in alternating order.
For native results each child handled 32 copies of a synthetic deck or
four copies of the real input; times below are seconds per deck. Python
read and parsed one deck per measurement in an already imported process.
All three synthetic cases used strict mode. All validation runs disabled
include expansion and the native CLI disabled external classification.

| Input | Work | MSVC previous / current | GCC previous / current | Python current |
| --- | --- | ---: | ---: | ---: |
| 2,048 DFM summaries | Parse | 0.0063 / 0.0049 | 0.0073 / 0.0044 | 0.2344 |
| 2,048 DFM summaries | Validate | 0.0098 / 0.0063 | 0.0093 / 0.0063 | 0.4219 |
| 512 guarded report sets | Parse | 0.0044 / 0.0034 | 0.0049 / 0.0034 | 0.1719 |
| 512 guarded report sets | Validate | 0.0073 / 0.0054 | 0.0063 / 0.0049 | 0.3281 |
| 2,048 keyword-led paths | Parse | 0.0049 / 0.0029 | 0.0049 / 0.0034 | 0.1562 |
| 2,048 keyword-led paths | Validate | 0.0073 / 0.0054 | 0.0078 / 0.0059 | 0.2344 |
| Median real input (recovery) | Parse | 0.0469 / 0.0430 | 0.0469 / 0.0469 | 1.5625 |
| Median real input (recovery) | Validate | 0.0547 / 0.0586 | 0.0625 / 0.0625 | 2.5156 |

The previous native builds missed all 1,536 invalid DFM option sequences
and 2,045 findings in the guarded counters; they also flagged 341 of the
valid keyword-led paths. Current Python, MSVC and GCC returned the expected
counts. The real input was the upper median by size among the 18 physical
report candidates: 897,982 bytes. Sixteen of the 18 stop early in strict
parsing. The median was therefore timed in recovery mode, where it has
44 rules, one parse warning and 208 validation findings in both native
checkpoints and current Python. The timings include the different amounts
of validation work. On the real sample MSVC validation increased by 0.0039
seconds per file and GCC validation was unchanged. These results do not
establish a general speedup.

**Directional GROW and SHRINK.** The two marked worked blocks contain
two assignments and four directional distances. Each parses and formats
unchanged in structure; the expected input, distances, direction order
and source ranges come from the printed statements. Each strictly
validates after declaring the input layer referenced by the example.
Both implementations preserve the order of sequential growth, reject missing
directions or inputs, and check signed distances and input types only
when the facts are known. Both C compilers matched Python on 552 focused
inputs: 27,164 node ranges, 11,674 diagnostic tuples across both validation
modes, and 542 clean format/reparse cases. These include all 2,304 pairs of
complete physical rows formed by permuting a primary, a source layer and
two distinct directional clauses for each operation. Each row keeps the
same tree it has on its own. The native API also checks the original
spelling and span of direction and sequential flags.

On the preceding checkpoint, 32 SHRINK operations lacked their input in
otherwise parse-clean contexts. A separate raw source scan found the 32
parenthesized growth-to-shrink chains across 16 files, with two directions
on each side and two distinct assignment texts. Replaying the complete
assignments against independently read fields and source ranges matched
0/32 in the preceding C build and 32/32 in Python, MSVC and GCC after
the fix. Synthetic tests distinguish this continuation from a new
complete prefix operation and from a field-first operation in a rule body.

An independent replay recognized 21,972 single-line prefix assignments
in 120 files (476 distinct right-hand sides). None triggered a negative
distance diagnostic. Of those, 1,494 occurrences contained a literal
negative distance, all with sequential growth. Removing the flag in the
26 distinct negative controls produced exactly 74 diagnostics at the
expected distance ranges in all three runs. This checks distance rules,
not the availability or type of external layers in isolated snippets.

On all 205 external files, Python and MSVC matched on the full trees,
898,198 ordered rule bodies, 1,559,148 source-aligned statements and
the codes and ranges of parse diagnostics. Independently of this agreement,
both matched the source fields and spans of 17,806 simple directional
assignments and all 32 chains, including plaintext inside protected blocks.
MSVC and GCC produced identical statement streams with source spans.
Compared with the preceding native build, only 16 top-level trees changed:
reattaching the 32 sibling operations and extending the corresponding spans
exactly reconstructed all 16 new trees. The same 187 files remained free
of parse diagnostics. Of the other 18, 16 reported opaque Tcl and two
reported an unterminated property block. No diagnostic changed location.

Python ran 1,266 tests, with three optional skips. MSVC and GCC each passed
all five CTest targets. Each C build matched Python on 11,043 public trees
and strict parse outcomes, 10,401 clean
format/reparse cases and 5,736 checked diagnostic ranges. Native formatting
still runs per input; the test harness now reparses its results in batches
of up to 128 and compares each tree separately. For these 10,401 inputs
that replaces 10,401 reparse processes with 82, without skipping any
formatted file. Production fingerprints:
Python `7a9a8fed392c3457` (151 files), C `a75c90e8954ac17f` (101 files).

A separate CPU-time check used alternating prefix growth and shrinkage
assignments; all four directions occur once, with one declared distance
variable, and growth is sequential. Input generation and temporary
file creation were outside the timed section. Native Release CLIs read and strictly parsed the same
file repeatedly in a batch of 32,768 assignments. Values below are median
user-plus-kernel process milliseconds per deck over three measured batches
after a warm-up, alternating backend order. Python times use process CPU
for one strict in-memory parse. No validation, layout evaluation or
whole-corpus throughput is measured. Other regression jobs were running.

| Assignments | Bytes | Python | Prior MSVC | MSVC | Prior GCC | GCC |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | 36,784 | 343.8 | 7.6 | 9.3 | 8.1 | 9.5 |
| 2,048 | 148,424 | 1,281.3 | 30.3 | 38.1 | 31.3 | 36.1 |

This focused workload costs more CPU than the preceding C parser, which
did not enforce the same grammar or reliably attach a reordered operation.

**Single-filename specifications.** Eleven specifications take just a
filename. The local usage-line test checks the complete set; `INCLUDE`
is the twelfth matching syntax and retains its dedicated file reader.
All eleven now preserve the spelling, value and source position of the
path. Previously, ten uppercased a bare mixed-case filename. The suite
compares thirteen pathname fields against the sources of ten worked
blocks, one already selected for `LAYER DIRECTORY`. The probe-path
example parses but receives the existing limited-feature validation
diagnostic. The summary-report output, SPICE pattern files, and a deck
fragment ending in an ellipsis are not counted as whole rule-file inputs.
Both C builds matched Python on 235 focused inputs: 1,358 node ranges,
264 diagnostic tuples across both validation modes and 235 format/reparse
checks each. The native API also checks individual pathname spans.

On all 205 external files, Python and MSVC matched on the full trees,
898,198 ordered rules, 1,559,148 source-aligned statements and parse
diagnostic codes and ranges. Both parsers matched all 21 independently
identified filenames, 12,244 text mappings, 6,122 property merge headers
and 159,517 ordinary property headers. Both C compilers produced identical
statement trees with spans, unchanged from the preceding checkpoint on
these files; 187 files had no parse diagnostics. Python ran 1,257 tests
with three optional skips. MSVC and GCC each passed all five CTest
targets, matching 10,491 public trees, 9,861 clean format/reparse cases
and 5,723 diagnostic ranges. Production fingerprints: Python
`6c1ae7f182041da7` (150 files), C `1d8fc33b1b1620e0` (100 files).
No new throughput measurement was taken.

**DFM TEXT and DFM PROPERTY MERGE.** All six complete worked blocks
strictly parse and round-trip in Python, MSVC and GCC. A source reader
checks five text conversions, eight merge operations and twelve bracketed
property definitions, including input order, case-sensitive names,
nested function arguments and source ranges. Two blocks strictly validate
unchanged. The other four report undefined inputs as printed and validate
once their external layers are supplied. The merge fixture that needs an
unmerged primary declares it as such rather than weakening the check.
On 186 focused inputs both C builds matched Python's full trees, 1,918 node
positions and 364 strict or permissive diagnostic tuples. Both native
formatters round-tripped all 168 parse-clean inputs.

All 205 external files matched between Python and MSVC on the AST,
898,198 ordered rules, 1,559,148 source-aligned statements and parse
diagnostic codes and ranges; 187 files had no parse diagnostic. All
12,244 text mappings, 6,122 merge assignment headers and 159,517 ordinary
property headers matched their independently identified source fields.
Both C builds produced identical statement trees and spans. Compared
with the transition checkpoint, 513 top-level statements in 66 files
changed, with no changes outside the two targeted operations or to parse
diagnostics. Python ran 1,251 tests with three optional skips. Each native
build passed all five CTest targets, with 10,256 matching public ASTs,
9,626 clean format/reparse cases and 5,723 diagnostic ranges. Production
fingerprints: Python `b4ad33918a0f311a` (150 files), C `e7e27af39cd8bd36`
(100 files). No new throughput measurement was taken.

**DFM TRANSITION.** Replaying the four marked blocks on the previous
MSVC and GCC binaries produced 25, 6, 9 and 6 parse diagnostics on
each build. All four now strictly parse and round-trip in Python, MSVC
and GCC. An independent reader checks all
15 operations (three named-via, 12 legacy), their operands, table rows,
enclosures, bounds, following assignments and source positions. One
printed quartet contains two adjacent equal decimals; both parsers
retain the individual spans and yield the values of the separately
spaced quartets in the same block. This is not a claim about how a
vendor compiler handles that spelling. The blocks validate once their
external layers are declared; none was added to the unchanged validation
count. A case-insensitive raw scan allowing whitespace across lines
found neither `DFM TRANSITION` nor `DFM SPEC VIA` in the 205 external
files. On 70 focused inputs each native build matched Python's trees,
2,001 node positions, and 252 diagnostic
tuples over strict and permissive validation. All 44 parse-clean inputs
also round-tripped with both native formatters.
Production fingerprints: Python `3823ef92515b6b6b` (149 files),
C `869564ef13211b9d` (100 files). Python ran 1,245 tests, with three
optional skips and no failures. Both C builds passed all five CTest
targets, including 10,070 matching public ASTs, strict dispositions,
validation code/severity multisets and dialect profiles; 9,458 native
format/reparse checks; and 5,687 diagnostic ranges. No throughput
measurement was taken.

The whole-file comparison matched Python and MSVC on all 205 trees,
898,198 ordered rules, 1,559,148 source-aligned statements, and the
codes and source ranges of all parse diagnostics. All independent source
anchors still matched, including 159,517 ordinary property headers.
Both native compilers produced identical statement streams and retained
the preceding native trees and parse diagnostics on every file;
187 had no parse diagnostic. This corpus result is a regression check,
not positive coverage of either via command.

**Ordinary DFM PROPERTY.** All 19 marked blocks strictly parse and
round-trip in Python, MSVC and GCC. Against the original source, the suite
checks all 26 operations and 32 definitions: input versus option ownership,
case-sensitive names, formula extents, negation, bounds and absolute tolerance.
Three blocks validate unchanged. The deliberately invalid macro reports a
direct layer derivation, not a parse error. Other examples may require
external symbols; block 11 also exposes a separate dimensional-check
diagnostic. This gate does not execute the expressions or infer connectivity.

Of the 205 external files, 124 contain ordinary property operations. The
previous native tree contained 176,675 such operations. In 27,412 matched
input lists, a terminal `GLOBALXY` (24,315), `UNMERGED` (1,548), `PRESERVE`
(1,548) or `DBU` (1) was misclassified as an input layer. Three standalone
`NOHIER` options in one file are preserved for semantic diagnosis instead
of making that file unparseable. Both native builds preserve the preceding
parse diagnostics on all 205 files, including 187 without diagnostics.
Exactly 4,883 top-level statements changed in the native stream; after
excluding the property subtrees, none had any other structural difference.
Python and MSVC matched on all 1,559,148 source-aligned statements, all
898,198 ordered rule names and all parse diagnostic codes and ranges.
This is a parse comparison, not full semantic validation of the decks.

A narrower source-based check identified 159,517 assignment headers in
122 of the files. Python, MSVC and GCC matched all of them on input
layers, options, the first property's name and formula boundaries. In
30,622 headers, an outer ternary in the source also had to be the root
of that formula. An initial audit incorrectly expanded layer names as
keyword aliases in 280 headers. After comparing identifiers with their
original spelling instead, all 280 matched without excluding any input.
This selector does not grade every formula or every property operation.

On 198 focused inputs, each C build matched Python on the full trees,
5,675 node positions and 302 strict or permissive diagnostic tuples.
Both native formatters round-tripped all 188 parse-clean inputs. The
source checks include simple macro-call arguments, whose positions were
previously missing in Python. Production fingerprints: Python
`7d2dc3f0eb241c76` (146 files), C `a4757d3aeb39bc64` (96 files).
The Python suite ran 1,236 tests with three optional skips and no failures.
All five CTest targets passed on each compiler, including 10,000 matching
public ASTs, strict dispositions, validation results and dialect profiles;
9,414 native format/reparse cases; and 5,651 diagnostic range checks.
No new speed measurement was taken at this checkpoint.

**Wrap and property mappings checkpoint (2026-12-03).** All five `DFM WRAP` and both `DFM READ`
worked blocks strictly parse and round-trip on Python, MSVC and GCC.
Independent checks compare the source tokens to the anchor, wrap count,
dimensions, edge lists, direction and per-field ranges; the property checks
compare the input, type, optional attribute, case-sensitive output name
and ownership of successive mappings. Three wrap and both read blocks
also strictly validate unchanged. The other two wrap blocks need an
external layer declaration: with that declaration supplied both validate.

None of the 205 external files contains a direct spelling of either
command; they are not counted as positive coverage from the corpus.
Synthetic tests include 720 field, wrap-mode and whitespace permutations,
ambiguous numeric spacing, quoted names, optional attributes, original
layer checks under conditional definitions, and recovery before a new rule
or assignment. Accepted syntax does not imply layout fill or property
conversion has been executed.

An independent whole-file source check identified 16,431 complete simple
constrained measurement expressions. Python and MSVC matched all 16,431
on the inner measurement range, input and bounds. A separate physical-line
replay isolated 16,605 assignment or inline-rule fragments from 88 files
(850 distinct inputs). Replacing only the enclosing name with a synthetic
assignment made the inner range comparable across revisions: the previous
committed Python parser returned the full expected range in 0 of 16,605
occurrences; the current parser returned it and round-tripped in all
16,605. The preceding C build already had the correct range for those
fragments, as do both current C builds. The two tests use different source
selectors and their counts must not be added. Separate generated tests
check four zero-argument measurement functions before a comparison:
the preceding C build stopped their ranges at the name, while both
current builds include the closing parenthesis.

The three consecutive `DFM SPEC VIA` declarations at the start of the
modern `DFM TRANSITION` example now parse, strictly validate and
round-trip in isolation. Both parsers previously attached the third
declaration's first keyword to the second declaration as an extra
`ENC2` dimension. The regression checks each clause, dimension and range
against the reference text. At that checkpoint this was not a selected
whole block. The transition checkpoint above also covers the operations
and tests recovery after a missing required dimension before a new
declaration, assignment, or standalone operation.
Production fingerprints: Python `a34affc8444dafa9` (144 files),
C `332839dbe230146f` (93 files). No new speed measurement was taken.

On 1,397 distinct focused inputs, each C build matched Python on the
full trees, 25,473 node ranges, and 3,948 normal/strict validation
diagnostic tuples. Both native formatters round-tripped all 1,381
parse-clean inputs. Across the 205 external files, both C builds preserved
the preceding native statement streams and parse diagnostics. Of these
files, 187 had no parse diagnostics, 16 had unevaluated Tcl, and two
reported an unterminated property block.

Python and MSVC also matched on all 205 complete trees, all 1,559,148
source-aligned statements, all 898,198 ordered rule names and all parse
diagnostic codes and ranges. The Python suite ran 1,229 tests with three
optional skips and no failures. MSVC and GCC each passed all five CTest
targets: identical ASTs, strict acceptance, validation diagnostics and
dialect profiles on 9,819 inputs; native format/reparse on all 9,243
clean inputs; and 5,580 matching validation diagnostic ranges.

**Hierarchy PUSH checkpoint.** The previously rejected marked example strictly parses
and round-trips. Independent checks compare the source layer and the
distinct `LOCATE` target, their exact character ranges, and the option's
attachment. The full example validates with the two external layer names
declared in a test preamble. Another occurrence outside the marked example
is checked as an isolated statement, not counted as another complete block.
Unqualified inputs retain their unary tree. Qualified operations keep one
input and ordered modifiers, including `LIGHT` or `MEDIUM` and `NOHCELLS`.
This is syntax and static layer checking, not evaluation of cell hierarchy.

Across 630 distinct focused inputs, each C build matched Python on complete
trees, 5,583 node ranges and 2,590 normal/strict validation diagnostic
tuples. Both formatters round-tripped the 619 parse-clean cases. This
includes 480 permutations of fields, modes and whitespace; adjacent rules,
quoted targets, nested operations and malformed cases are checked separately.
Production fingerprints: Python `a5db5f3cfefebb8b` (142 files), C
`28828c1aab646752` (91 files). No new timing measurement was taken.

An independent replay of all 149 source occurrences in 68 external files
checked the input and operation ranges, simple layer values, options and
format/reparse on all three builds. There were 82 distinct excerpts:
148 occurrences used the unqualified operation, one used `MEDIUM`, and
none used `LOCATE`. For that clause the positive evidence comes from the
reference, not the corpus. Across all 205 files both native builds matched
each other and the preceding checkpoint on full ASTs and parse diagnostics.
The Python/MSVC corpus audit matched 1,559,148 source-aligned statements,
898,198 ordered rule names, wrapper counts and diagnostic codes and ranges.
Both parsers had 187 files without parse diagnostics, and all 149 PUSH
source anchors matched in both full-file trees.

The Python suite ran 1,220 tests (three optional skips). Each compiler
passed all five CTest targets. The full parity run covered 8,408 public
trees, strict dispositions and validation profiles, 7,848 clean native
format/reparse cases and 5,529 diagnostic ranges. The 14 additional
line-boundary inputs passed the same comparisons separately on both builds.

**DFM PITCH checkpoint.** The complete reference example strictly parses and
validates with no diagnostics. The source check compares the two layer
names and ranges, width and spacing values and ranges, direction, and
the ownership of the following check and its database output. Both
formatters preserve this structure on reparse. Negative tests cover
missing, duplicate or conflicting fields and recovery before another
rule, assignment or infix operation. Known edge and error layers are
rejected as inputs; region merging and pitch geometry are not evaluated.

One external file contained 108 recognizable operations (36 distinct
snippets, 54 horizontal and 54 vertical). Both previous native builds
accepted all 108 but classified field keywords and dimensions as input
operands. Replaying each source occurrence now gives the documented two
layers, two numeric fields and direction on Python, MSVC and GCC before
and after formatting. This tests the field interpretation, not merely
cross-parser agreement.

Across all 205 external files, the two native builds produced identical
trees. Only the file containing the pitch operations changed relative
to the preceding checkpoint. Removing just the 108 pitch subtrees made
the old and new trees identical; no file changed its parse diagnostics.
Validating the affected file without following includes removed exactly
216 spurious undefined-reference diagnostics: 108 on each numeric field
keyword. In both normal and strict mode, there were no new diagnostics;
the remaining 66,484 code/severity/offset tuples matched across Python,
MSVC and GCC. This is not a claim that the whole file validates cleanly.

On 115 distinct focused public inputs, each native build matched Python
on full ASTs, 1,861 node ranges, 110 validation diagnostic tuples in
normal and strict mode, and format/reparse on all 96 parse-clean inputs.
Production fingerprints: Python `98459ebbde624764` (141 files), C
`0f58b1bbbae013eb` (90 files). No speed measurement was taken.

The full Python suite ran 1,212 tests (three optional skips). MSVC and
GCC Release each passed all five CTest targets: 7,792 matching public
trees, strict dispositions, validation code/severity multisets and
dialect profiles; 7,243 clean native format/reparse cases; and 5,515
matching diagnostic ranges. In the complete external files, Python and
MSVC matched on 1,559,148 source-aligned statements, 898,198 ordered
rule names, wrapper counts, and parse diagnostic codes and ranges.
There were 187 files without parse diagnostics. All 108 independently
selected pitch operations matched the original fields and character
ranges in both trees; the corpus check also detects deliberate changes
to layer order, numeric values, option ranges or direction.

**Fill coordinates and extraction controls.** Twelve additional curated
blocks cover `DFM SPEC FILL` (2, 3, 8), `DFM SPEC FILL SHAPE` (1, 3-5),
`PEX XACT CONTROL` (1, 2, 4, 6) and `PEX REDUCE PARALLEL MOS` (9).
One was already selected by the positional suite. The source oracle checks
numeric coordinates in order, primitive ranges, the exact inline bracket
text and the external filename. The external-control illustration is tested
in a wrapper, but is not counted as a complete rule-file example.

An independent replay extracted 1,242 numeric `POLYFILL` lists (533 distinct)
from two external files: 117,590 coordinate fields, including 888 negative
values. Relative to the preceding checkpoint, both native formatters
used to merge 884 fields in 136 occurrences of 11 distinct lists. All
fields now survive formatting and reparsing in Python, MSVC and GCC. This
does not grade the resulting geometry. A physical source scan found no
`PEX XACT CONTROL` declaration in the 205 files; the reference and public
fixtures, not the corpus, provide positive evidence for that command.

The focused public differential checked 253 distinct inputs, 2,246
node ranges and 530 diagnostic tuples across normal and strict validation.
Both C builds matched Python on these checks, the full trees and the native
format/reparse of all 214 inputs without parse diagnostics. Tests distinguish
physical TVF spans from the logical control text across multiple braced
literals: intervening Tcl and comments outside the literals are never
part of the control program. No Tcl or extraction was executed. Production
fingerprints: Python `db89f87f0fda2cf7` (140 files), C `70ce3570316648d3`
(89 files). This checkpoint measures accuracy, not speed.

Compared with the previous checkpoint, 68 of 205 complete native trees
changed. Removing just bracket string values on generic directives made
all 205 equal; the two builds agreed before excluding any fields, all
parse diagnostic lists stayed the same, and the number of bracket strings
stayed at 1,240. Separately, a scanner extracted balanced brackets from
903 physical `LVS REDUCE` or `PEX REDUCE` declarations across 18 files
(119 distinct snippets). On all 903, both previous native parsers changed
the original bracket text. The current Python, MSVC and GCC trees and
their formatted reparses retained the exact text on every occurrence.
No embedded program was evaluated.

The full Python run exercised 1,206 tests (three optional skips). MSVC
and GCC Release each passed all five CTest targets, including parity on
7,677 public ASTs, strict parse dispositions, validation code/severity
multisets and dialect profiles, 7,147 clean native format/reparse cases,
and 5,508 diagnostic ranges. The C API also returned the original physical
source span for an inline control split across three TVF literals while
its AST text contained only their SVRF payloads.

On the 205 external files, all three complete trees agreed. Python and
MSVC matched on 1,559,148 source-aligned statements, 898,198 ordered
rule names, wrapper counts and parse diagnostic codes and ranges. There
were 187 files without parse diagnostics. Both matched all 1,242 numeric
polygon-list anchors and all 602 group-field anchors against their
independently read source fields and ranges.

**Earlier GROUP checkpoint.**

The two complete positive `GROUP` examples (blocks 2 and 5) now have
independent checks of each group name, member value and source range in
Python and C. Quoted regexes remain quoted after formatting, and case in
rule names is retained. Block 1 has an editorial ellipsis; block 4 is a
compiler diagnostic. Block 3 illustrates an invalid use of a regex and
also has an unterminated quoted member as printed. Its source range and
recovery to the next declaration are tested separately, not counted as a
successful deck. No Calibre regex engine is run by these checks.

Across 414 distinct synthetic inputs, each C build matched Python on the
complete tree, 1,533 group node and field ranges, and validation diagnostic
codes, severities and offsets in normal and strict mode. Both formatters
preserved the trees of all 411 parse-clean inputs; the C formatter also kept
the source spelling of every checked group field. The suite distinguishes a
real following `GROUP` declaration from a keyword at the end of a qualified
operand of the preceding operation. The latter must not terminate the operation
before its comparisons. The same regression was reproduced and fixed for the
qualified suffixes `ATTACH`, `CONNECT` and `SCONNECT` in C.

The full Python suite ran 1,194 tests (three optional skips). MSVC and GCC
Release each passed all five CTest targets: 7,424 matching public ASTs,
strict parse dispositions, validation code/severity multisets and dialect
profiles; 6,933 clean native format/reparse cases; and 5,508 matching
diagnostic ranges. Production fingerprints: Python `a11923b1d5bb6bc7`
(139 files), C `d70a4bff1a9c5c78` (88 files). No new speed measurement was
taken.

Relative to the preceding checkpoint, normalized trees changed in 65 of the
205 external files. All 205 trees agreed after removing only `Group.members`;
the number of group declarations (714) and all parse diagnostic lists stayed
the same. MSVC and GCC agreed before excluding any fields. A separate
formatter replay sampled 136 distinct dotted or qualified rule names
containing lowercase letters from physical rule-header candidates. The Python,
MSVC and GCC formatters preserved all 136 spellings.

On the final corpus run, Python and MSVC matched on all 205 complete trees,
1,559,148 source-aligned statements, 898,198 ordered rule names, wrapper
counts, and parse diagnostic codes and ranges. There were 187 files with no
parse diagnostics, not 205. Independently of tree parity, 602 simple physical
`GROUP` rows, including rows in literal TVF, matched both parsers on the
source-derived name, member values and character ranges. The check compares a
prefix where the next line could continue the declaration; it does not claim
coverage of every member of every multiline group.

Four of the five marked `DFM ANALYZE` blocks (1, 3, 4 and 5) are complete
decks; block 2 illustrates an expression in isolation. All four complete
decks have independent source checks for the input layers, measurement
calls and arguments, formula, comparison operators and limits, and the
capture options used in each deck. After formatting, each comparison still
belongs to its bracketed statistic, never to the input or boundary layer.
With their assumed inputs declared, the four also pass strict validation.

Synthetic tests exercise all 128 subsets of seven partition options in
forward and reverse order, and 28 measurement functions in six argument
configurations each. They check option dependencies and conflicts, function
arity and layer kinds, including functions reserved for DFM Property.
Further tests distinguish omitted values from statements on the next line,
check result-cell lists against guarded and forward declarations, and check
physical source offsets through includes. These are parser and static
validation tests, not geometry execution. A scan outside strings and
comments found no `DFM ANALYZE` operation in the 205 external files; those
files provide regression evidence, not positive examples of this operation.

Across 510 distinct synthetic analysis inputs, both C builds matched Python
on complete ASTs, 3,665 analysis-related node ranges and diagnostic codes,
severities and offsets in normal and strict validation. Both formatters
round-tripped all 490 syntax-clean inputs. The full Python suite ran 1,184
tests (three optional skips). MSVC and GCC Release each passed five CTest
targets, with 7,015 matching public trees, strict parse dispositions,
validation code/severity multisets and dialect profiles, 6,527 clean
native format/reparse cases, and 5,409 matching diagnostic ranges.
Production fingerprints: Python `d36cb50f3cf5511e` (138 files), C
`40c45e01cd559448` (87 files). No new speed measurement was taken.

On the final builds, all 205 external files had matching whole-file trees,
ordered rule names and parse diagnostic codes and ranges. The comparison
covered 1,559,148 statements and 898,198 rule names; 187 files had no parse
diagnostics. MSVC and GCC also produced matching trees and diagnostic
lists for every file. At that checkpoint, a separate source check found
the shared `GROUP` member-boundary error later fixed (see below).

All three `OFFGRID DIRECTIONAL` examples now have independent source checks:
the input and enclosure, both values of each of the four direction rows,
any facing qualifier, and their ranges match the original source. Both
formatters' output reparses to the same structure.
With their assumed input layers declared, all pass strict validation.
Synthetic inputs also check source locations across includes, ambiguous
direction repetitions, and database units at default and explicit precision.
Unknown or conflicting precision settings are not guessed.

A separate 580-case matrix tested each direction with one through four rows
and every sequence of unqualified, `FACE` and `NOFACE` rows. Other cases
varied the initial distance and step at four precision settings. In each
validation mode Python and both C builds matched 1,007 expected diagnostic
codes, severities and ranges across 514 invalid cases. This matrix does not
add to the manual numerator.

Across 205 external files, the two parsers matched all 4,235 source-derived
checks for eligible grid headers and consecutive direction rows. These
checks cover input layer locations, shared field ownership, values and
facing qualifiers. In particular, 60 distinct excerpts representing 2,444
occurrences now retain the shared direction fields after a conditional
choice of headers. These source counts are not evidence for the inverse
layout, in which a single header precedes a conditional choice of rows.

The inverse layout now has an independent synthetic test: 250 combinations
of three guarded or unconditional rows, with four explicit truth assignments
per combination. Expected missing directions and duplicates come from the
enabled rows in each assignment, not from the parsers' symbolic guard logic.
Tests also cover nested controls, conditional scalar values and layer kinds,
mixed statement blocks, and error recovery. Both normal and strict diagnostics
were compared across 320 distinct directional-grid inputs. Python and both C
builds agreed on the complete trees, 4,901 grid-related node ranges, and all
308 syntax-clean format/reparse cases. An included row with a negative step
also retained its physical source location after CRLFs and a UTF-8 comment.
These checks add no whole manual example to the numerator.

A separate 192-case matrix combined alternative headers, conditional shared
rows and downstream layer references. Explicit truth assignments predicted
348 diagnostic codes, severities and ranges in each validation mode, all
matched by Python, MSVC and GCC. The 205-file regression again matched
all 1,559,148 statements, all 898,198 rule names in order, and all 4,235
eligible source-derived directional checks. No parsed directional header or
shared row list in that corpus contained a conditional choice of rows. This
is regression evidence, not a real-file positive case for the inverse layout.

At the conditional-row checkpoint Python ran 1,173 tests (three optional
skips); MSVC and GCC Release each passed all five CTest targets. Both
matched Python on 6,504 public trees, strict parse dispositions, validation
code/severity multisets and dialect profiles. All 6,036 clean inputs passed
native format/reparse and all 4,791 checked diagnostic ranges matched.
The GCC CLI suite also passed without a configured build type. Production
fingerprints: Python `0f8acb2488f0484b` (137 files), C `34687cbdb48d3fbd`
(85 files). No new speed measurement was taken.

All 205 files had identical complete trees in Python, MSVC and GCC. The
Python/C comparison also matched all 1,559,148 statements, 898,198 rule
names in order, and every parse diagnostic code and range. Both C builds
retained the previous checkpoint's parse diagnostic lists; 187 files had
none. These are correctness checks, not new timings.

At the directional grid checkpoint Python ran 1,166 tests (three optional
skips), and both C builds passed all five CTest targets. Each matched Python
on 6,224 public trees, strict parse results, validation code/severity
multisets and dialect profiles. All 5,760 clean inputs passed native
format/reparse, and all 4,465 checked diagnostic ranges matched. Production
fingerprints: Python `24f1aea07c08fa0d` (137 files), C `c4c91e31555d6d5e`
(85 files).

Seven of the eight marked `OFFGRID` blocks contain ordinary grid checks
and exercise nine operations. Block 5 contains only variable setup and
is not counted. All seven have independent source-field and location checks.
With their assumed inputs declared, six pass strict validation. The
documented negative case reports the second resolution at its own range
and retains both axes after formatting. A separate matrix tested 288
combinations of polygon/edge input, centers, output type, restriction,
displacement and grid axes. In each validation mode, Python, MSVC and
GCC matched all 324 expected diagnostic ranges across 218 invalid cases.

Across 205 external files, 44,529 ordinary single-line checks had matching
source-derived fields and spans in both parsers. The source check covers
layer extents, resolution trees and ordered options, including the
restriction layer; it is not a geometry check or an oracle for all syntax.
The full differential matched on all 1,559,148 statements and 898,198 rule
names. Compared with the database checkpoint, 65 files changed their trees;
removing only ordinary `OFFGRID` modifiers from each version made all trees
identical. The full parse diagnostic lists were unchanged, with 187 files
diagnostic-free. This is an accuracy check, not a new timing measurement.

At the ordinary grid checkpoint Python ran 1,157 tests (three optional
skips). MSVC and GCC each passed all five CTest targets. For each compiler
6,182 public trees, strict parse results, validation code/severity multisets
and dialect profiles matched Python. All 5,726 clean inputs survived native
format/reparse and all 4,450 diagnostic ranges matched. Production
fingerprints: Python `0a10c103dfe2b8d5` (136 files), C
`0a523511b50ee29e` (84 files).

All three `DFM DATABASE` examples now produce one declaration, pass strict
validation without added inputs, and retain their trees after formatting.
Tests extract the directory, optional flags, bracketed selection and repeated
metadata from the source and check their ownership and character offsets.
A separate 144-case matrix of ordered selector pairs produced the 24 expected
conflicts in each validation mode on Python, MSVC and GCC. The parsers do
not access the destination directory.

A scan of all 205 external files found two matching database declarations.
Their complete trees agreed across the three builds; the literal directory,
selector, overwrite flags and corresponding field ranges were independently
checked against the two source statements. This was a targeted corpus run,
not a new timing measurement for the full corpus.

At this database checkpoint Python ran 1,147 tests (three optional skips).
MSVC and GCC each passed all five CTest targets. Both matched Python on
6,125 public trees, strict dispositions, validation code/severity multisets
and dialect profiles. All 5,681 clean inputs survived native format/reparse;
4,427 diagnostic ranges matched. Production fingerprints: Python
`3bf7e532cdfc699e` (135 files), C `4298340ea0307069` (83 files).

All five `PATHCHK` examples and all three `DFM ARRAY REGION` examples
are checked against source fields and character offsets in Python and C.
They contain five path checks and five array operations. The tests verify
the flag tree, optional layer, literal names, nested cell scope, reporting
and size and orientation fields, then reparse both formatters' output.
Two path examples validate without any added declarations. Other examples
are also validated with their assumed inputs declared explicitly.
These tests do not evaluate layout geometry, infer all transitive restrictions
on using a path-derived layer, run ERC, or create reports.

A separate matrix varied primitive conditions, polarity, connective, name
override and supply exclusion in 468 path decks. Another 216 varied array
direction, constrained axis, comparison operator and value. Independently
enumerating those rules predicts 540 diagnostics across 438 of the 684
decks in each validation mode. The three builds matched the codes, severities
and character ranges; all 684 Python format results reparsed to the same tree.
Another 242 report cases exercised every sequence of zero through four
polygon output qualifiers on each of `PRINT NETS` and `PRINT POLYGONS`.
All builds matched 646 expected diagnostic locations per mode. An
unrelated qualifier after a conflict is not reported as a second conflict.

At the path and array checkpoint Python ran 1,142 tests (three optional
skips). Both C compilers passed all five CTest targets. The public
differential compared 6,083 trees, strict dispositions, validation
code/severity multisets and dialect profiles with no differences.
All 5,654 clean inputs survived native format/reparse, and 4,423
diagnostic ranges matched. Production fingerprints: Python
`ef23c6167cf06caa` (134 files), C `cc0d6909f9400be7` (82 files).

In the 205 external files, the only tree changes from the via checkpoint
were the new option nodes for 32 `PORTS ALSO` and seven `NOFLOAT` selections
in 19 files. Projecting just those nodes back to their former string lists
made every old and new tree identical. Both new C builds emitted identical
complete trees, and all 205 native parse diagnostic lists were unchanged
(187 clean files). Python and native also matched on all 205 complete
trees, ordered rule names, and diagnostic codes and spans: 898,198 rule
bodies and 1,559,148 source-aligned statements, with no unmatched source
checks.

The regression suite independently identifies 35 complete path-check rows
using source tokens and conservative statement boundaries. A second source
scan included three assignments followed by independent infix expressions
and one nested operation with a parenthesized source range. It confirmed
the conditions, optional input layers, option ownership and offsets of all
39 operations on all three builds: 38 assignments and one nested operation,
including 32 operations inside literal TVF regions. This is evidence for the
forms present in the corpus; cell-qualified break nets and array operations
are covered by the reference examples and public tests instead.

All three marked redundant-via examples are now checked against source fields:
two `DFM [NON] REDUNDANT VIAS` selections and six `DFM REDUNDANT VIAS COUNT`
operations, with nine count comparisons and two report filenames. The blocks
have five, seven and eleven top-level statements respectively. In count
example 1 the native parser previously detached the second operation's wrapped
`RDB`, producing an eighth statement. The new expectations check its owner
and exact source range before testing formatted output. For strict validation
the tests explicitly declare input layers assumed by the examples. They do
not add to the self-contained cases. There is no matching operation or
redundancy specification in the 205 external files; that corpus is regression
evidence here, not evidence that the command is correct on real layouts.

An independent declaration-order check used 180 synthetic decks. For each
deck four concrete preprocessor configurations determined whether a matching
specification was available. In each validation mode, 90 decks needed no
diagnostic, 18 had no matching definition, 67 had a conditional definition
and five used a count specification too early. Python and both C builds
agreed with all expected codes, severities and character ranges. Ordinary
selections do not impose the count form's declaration-order requirement.
The parsers neither prove electrical connectivity nor compute via counts.

At the via checkpoint Python ran 1,135 tests with three optional skips and no
failures. All five CTest targets passed on MSVC and GCC. Both builds matched
Python on 6,019 public trees, strict parse dispositions, validation diagnostic
codes and severities, and dialect profiles; 5,602 clean inputs round-tripped
and 4,402 diagnostic ranges matched. Across all 205 external files, the Python and native trees, ordered
rule names, and parse diagnostic codes and ranges matched. Both C builds
also emitted identical full trees. Of 205 files, 187 had no parse diagnostic;
all 205 native diagnostic lists were unchanged from the previous checkpoint.
The comparison covered 898,198 rule bodies and 1,559,148 source-aligned
statements, with no unmatched independent source checks. Production
fingerprints: Python `dd1fcbd4d5d41961` (132 files),
C `2d02447a919b0455` (80 files).

The 12 marked `DFM COPY` examples contain 15 copy operations. For every
one, tests check the enclosing assignment, layer names, nested modes,
literal cell-list names, numeric values and character ranges directly
against the source. Both implementations retain `SNAP BY` under `REGION`:
example 11 has five top-level statements, with both copies intact. All 12
format and reparse; the two examples declaring their inputs also validate
without diagnostics. Separate public cases cover modes outside the examples,
conflicts, missing values, recovery, and an independent `SNAP` operation.
The checks do not execute layout geometry or infer product-specific layer kinds.
An additional matrix varied five mode selections, one or two input layers
and all eight combinations of `CELL LIST`, `PREMERGE` and `UID`. For
those 80 combinations all three builds matched the 64 independently
expected static diagnostics, including their offsets, and preserved the
tree after formatting. These are not additional manual examples.

At the copy checkpoint Python ran 1,126 tests (three optional skips).
MSVC and GCC each passed all five CTest targets. The public differential
suite matched 5,933 trees, strict dispositions, validation diagnostic
code/severity multisets and dialect profiles; 5,524 clean inputs survived
native format/reparse and 4,353 diagnostic ranges matched. Both C builds
also emitted identical complete trees for all 205 external files. All
205 native parse diagnostic lists were unchanged, with 187 clean files.
Python and native trees matched across all 205 files, including 898,198
rule bodies and 1,559,148 source-aligned statements. Independently of
that agreement, 3,835 complete single-input copy assignments matched
their source layer, mode, simple flags and character offsets in both
parsers. No source check was unmatched. This narrow source check does
not count every nested or multiline copy as a tested assignment.
Production fingerprints: Python `ec04d305628bbdcb` (131 files),
C `a26e25141fa0201f` (79 files).

Four complete `WITH TEXT` examples and the `NOT WITH TEXT` example
contain six selections. Both names, optional text layers, option ownership
and source ranges are checked against the original text, then the examples
are formatted, reparsed and validated with the assumed input layers
declared. The incomplete macro listing and two report or transcript blocks
are not counted. In positive example 4, the native parser previously
turned a multiline `INSIDE OF CELL` filter into an outer `INSIDE`
operation. Ordinary infix `INSIDE` remains distinct from this filter.

A separate source scan found 48,287 occurrences on 47,513 physical lines.
Forty-eight were in rule comments. The 65 files with code contain 46,366
positive and 1,873 negative selections; 45,190 have `PRIMARY ONLY`.
Of the 48,239 executable SVRF selections, 48,207 are in ordinary decks
and 32 are in literal TVF regions. The source oracle checks the primary
input (including a nested selection), the case and range of the text name,
the optional text layer, and the order and ranges of simple options. It
does not count a matching phrase inside a bracketed program, after dynamic
Tcl, or on a row known to have an unexamined continuation.
The 47,465 physical code rows reduce to 1,749 distinct complete expressions
with 1,769 text selections. Each formatter's output reparsed to the same
tree. The input text, names and paths are not distributed.

Another 320 synthetic decks varied the text layer's definition, global
placement and the selection's preprocessor guard. Four concrete configurations
per deck gave independent expectations for 443 diagnostic codes, severities
and ranges. Python, MSVC and GCC each matched all 443. These are static
checks: flat execution mode, actual text objects and cell preservation are
not inferred from source. At the text-selection checkpoint the production fingerprints were Python `bbfdfc87d26053c7`
(130 files), C `1ade9bdd158706e2` (78 files).

At that checkpoint Python ran 1,120 tests with three optional skips and no failures. Both C
compilers passed all five CTest targets: 5,873 public trees, strict parse
outcomes, validation code/severity multisets and dialect profiles matched.
All 5,472 clean public inputs round-tripped in C and 4,341 diagnostic
ranges matched. The two final native binaries also produced identical
complete AST JSON (apart from line endings) for all 205 external files.
Their parse diagnostic lists were unchanged on all 205, with 187 clean.
Full Python/native comparisons matched 898,198 rule bodies and 1,559,148
source-aligned statements. Both the Python and native field checkers matched
all 48,239 text selections, with no unmatched independent source checks.

All nine marked examples that use `DFM CRITICAL AREA` have independent
source checks. The remaining marked block (example 2) illustrates only `EXTERNAL`
and is not credited to this command. The nine contain 24 defect models,
60 radii and 19 explicit output selections. Tests check the primary layer,
mode, optional enclosure, radius and depth values, exclusions and output
ownership, including exact character offsets. All nine validate with their
external input layers declared. The checks cover all four modes, both
documented positions of `SHORT`, wrapped `OPENVIA` radii and a region
option before the radii. No geometry or defect probability is computed.
Four additional listings in the explanatory text exercise 10 models, 22
radii and 10 explicit selections. A commented-out model must not appear in
the tree. These listings pass the same checks but are not marked examples.
None of the 205 external regression files contains this command; they
are not evidence of its correctness.

At the critical-area checkpoint Python ran 1,112 tests with three optional skips and
no failures. MSVC and GCC each passed all five CTest targets. For both
compilers 5,767 public trees, strict parse outcomes and validation
code/severity multisets matched Python. All 5,371 clean inputs survived
native formatting and reparsing, and 4,302 diagnostic ranges matched.
The full Python/MSVC corpus audit matched 205 trees, 898,198 rule bodies
and 1,559,148 source-aligned statements with no unmatched source anchors.
An independent comparison of the final MSVC and GCC binaries also matched
the entire JSON tree on every input. Both builds retained their previous
diagnostic lists on all 205 files, with 187 diagnostic-free. Production fingerprints: Python
`0409ce9a5b0f2a14` (128 files), C `4f347d376df062f8` (77 files).

All 19 complete `TRACE PROPERTY` comparison examples now have independent
checks for device spelling, all 35 comparisons, and the source positions of
the properties, tolerances, parenthesized parameters and options. Four
examples previously changed when formatted: Python emitted the internal name
of a layer node and C dropped the parentheses. Both now preserve the
parameter's owner. The four SPICE netlist blocks and a standalone cell-list
declaration on the same page are not counted as trace comparisons.
Separate synthetic cases exercise `TRACE PROPERTY NO`, exclusion lists,
scaling and bracketed computations. Preserving embedded program text is not
validation of its language or a comparison of electrical properties.

A separate chapter contains a 28-line numbered trace program. After removing
only the printed line numbers and retaining a wrapped function call, its
whole bracketed body, including whitespace and comments, survives formatting.
It is not another marked dictionary example. A generated 160-statement deck
combined subtype, quoting, SPICE parameter, tolerance, cell selection and
scaling forms with same-line and CRLF continuations. Python, MSVC and GCC
matched 736 independently expected field values, owners and ranges, validated
the deck without diagnostics, and preserved its tree after formatting.

The real inputs contain 8,173 simple comparison statements in 19 files.
Python, MSVC and GCC each matched the fields and offsets of all 8,173:
1,019 in three ordinary decks and 7,154 inside literal SVRF regions of 16
TVF scripts. Those scripts also contain Tcl that cannot be evaluated
statically; none of that Tcl was counted as a comparison. Both native
builds matched the full trees of all 19 files. The per-file audit required
at least one matched example rather than allowing zero checks to pass.
Separate full-corpus comparisons against MSVC and GCC matched all 205
files, 898,198 rule bodies, 1,559,148 source-aligned statements, ordered
rule names and parse-diagnostic locations. Of the 205 files, 187 had no
parse diagnostics; the native diagnostic lists did not change from the
preceding baseline.

An earlier source checker found none: unmatched brackets from conditional
branches suppressed later SVRF rows and a whole TVF script was treated as
one token. Trace checks now exclude rows inside *paired* groups and read
only literal TVF ranges up to the first dynamic command. A regression
fixture ensures that trace-shaped text in a bracketed program or after
dynamic Tcl remains excluded.

At the preceding trace-property checkpoint the Python suite ran 1,104 tests
with three optional skips and no failures.
MSVC and GCC each passed five CTest targets: 5,673 public syntax trees and
strict parse outcomes matched, 5,283 clean inputs retained their trees after
formatting, and 4,276 diagnostic ranges matched. Invalid trace statements
also agree on the failed field, the statement kind and the next recovery
boundary. Production fingerprints: Python `91cdbbf72d569a55` (127 files),
C `d05cf0d7b05a18fe` (76 files).

All seven `RECTANGLE` and six `NOT RECTANGLE` blocks now have independent
source expectations for their input, side bounds, aspect, output options
and locations. The same checks cover the two already-selected examples of
`ENCLOSE RECTANGLE` and its negative, including both positional dimensions.
All 15 format and reparse, and validate with the input layer declared.
Previously, `MEASURE EXTENTS` could become a separate statement or an operand
of Boolean `NOT`. An early fix then mistook a postfix `ENCLOSE RECTANGLE` in
actual decks for two commands. The full compound head now owns the dimensions.

On 205 real files, Python and MSVC matched on all complete trees, ordered
rule names, protected-block counts and parse-diagnostic ranges. This included
898,198 rule bodies and 1,559,148 source-aligned statements. An independent
check found 37,552 complete single-line rectangle selections or enclosures
with simple source operands. Both parsers matched the inputs, options,
bounds and source positions on every one. Both native builds also returned
the same per-file parse diagnostics as the preceding build: 187 files clean,
18 with existing diagnostics. This does not check geometric results.

The preceding rectangle baseline ran 1,096 Python tests with three optional skips and no failures.
MSVC and GCC each passed all five CTest targets: 5,647 matching public
trees and strict parse outcomes, 5,262 clean format/reparse cases and 4,259
diagnostic ranges. Production fingerprints: Python `8c6ae6407f7bd8b7`
(126 files), C `f6ca507f9b9683e2` (75 files).

Nine complete blocks from `NET AREA RATIO`, `NET AREA RATIO COUPLED` and
`DRC MAGNIFY NAR` contain 11 ratio operations. In Python, MSVC and GCC,
source checks cover the input layers, comparison and threshold, bracket
ranges, measurement function names, and case-sensitive report destinations.
All nine round-trip without changing the tree. A printed assignment to a
braced rule and examples with literal omissions are not counted. In the
omitted-text `NET AREA RATIO ACCUMULATE` example, a separate test checks the
one complete accumulation statement and both `VALUE` arguments as a fragment.

A separate scan of private inputs selected simple, single-line operations
with a bracketed measurement following the comparison. Of 23,712 candidate
rows in 76 files, the first, middle and last distinct row positions per file
gave 227 checks. All 227 matched the source fields in Python, MSVC and GCC.
This sample checks isolated rows, not physical results or every ratio form.
The native parse-diagnostic lists also matched the preceding build on all 205
whole files, with 187 diagnostic-free. This caught a real boundary regression
during development: a following infix statement could be taken as a report
layer. The corrected behavior has a standalone regression test.

The preceding net-ratio baseline ran 1,089 Python tests with three optional skips. MSVC and
GCC each passed all five CTest targets, comparing 5,553 public trees and
strict parse outcomes, 5,175 clean format/reparse cases and 4,214 diagnostic
ranges. On all 205 private files Python and MSVC matched on the complete
AST, ordered rule names, protected-block counts and parse-diagnostic spans.

Both executable `SHIFT` examples have independent assertions for the input
layer, the `BY` field, and each axis value and source range. Each validates
with its assumed layer declared. The third marked block consists entirely of
comments: its extracted line is a documented negative, not a third executable
example. With a bare minus between the two numbers only one difference remains
and the required second axis is missing. A parenthesized negative coordinate
remains separate when formatted in Python, MSVC and GCC. Names on either
axis are scalar references; an included coordinate retains its original
source and diagnostic range.

A 256-operation synthetic deck used eight independently evaluated coordinate
forms on each axis in four contexts: assignment, rule, prefix Boolean operand
and grouped infix operand. Across comments, line breaks and signed expressions,
all three builds matched all 512 expected values and source ranges. Each deck
validated with the declared symbols and retained its tree after formatting.

The whole-file corpus check found 2,960 simple translations in source tokens.
Both Python and GCC matched the input layer, the exact `BY` range, both
ordered axes, their signs or variable names, and their individual spans
on all 2,960. It also matched all 205 file trees, 898,198 rule bodies,
1,559,148 aligned statements and all parse-diagnostic locations; 187 files
had no parse diagnostics. This is a syntax and source-location check, not
a calculation of translated geometry.

The preceding `SHIFT` baseline executed 1,056 Python tests (three optional skips). MSVC and
GCC each passed all five CTest targets: 5,197 matching public trees and
strict parse outcomes, 4,872 clean format/reparse cases and 4,125 diagnostic
ranges. The first native run had 11 recovery-tree differences even though
strict acceptance agreed: a malformed rule-body operation had been labeled
as a generic expression. The final builds use the rule-body starter table for
that diagnostic. Source fingerprints: Python `68edc80d3bf5480e` (121 files)
and C `8b398a098aea7dc7` (70 files). For all 205 private files the final
MSVC and GCC statement streams, including node spans, matched each other
and the GCC build used for the Python corpus comparison after normalizing
line endings. All 205 summaries and diagnostic lists also matched.

Both implementations used to discard edge selection even when their formatted
trees agreed. The second `INTERNAL` example, the `EXTERNAL` example and both
`ENCLOSURE` examples now have independent checks for all six dimensional
operations. Four have an `EdgeDirectedLayer` in the slot indicated by the
source: brackets select matching edges, parentheses select nonmatching edges.
Checks cover the layer and selector ranges, constraint, options, formatted
tree and strict validation with the external layers declared. A second
selected input is diagnosed without discarding either operand.

A separate scan selected simple `INT`, `EXT` and `ENC` fragments with one
explicitly delimited name and a literal or named bound. It found 162,408
occurrences in 136 private files (8,299 distinct fragments; 126,756 bracketed,
35,652 parenthesized). All 8,299 distinct fragments matched source-derived
expectations for selection mode, operand order, layer names, comparison,
bound and source ranges in Python, MSVC and GCC. All retained that meaning
after formatting and reparsing. This does not determine which checks are
active or calculate layout geometry.

The whole-file audit independently selected 161,096 uncomplicated
edge-directed checks from source tokens; Python and GCC matched every
operand, selection mode, first bound and its source ranges. This count
requires a recognizable operation in context and is separate from the
162,408 text-fragment occurrences above. All 205 file trees, 898,198 rule
bodies, 1,559,148 aligned statements and the locations of parse diagnostics
matched; 187 files had no parse diagnostics. The final MSVC and GCC
summaries and parse-diagnostic lists also matched on all 205 files.

For this edge-selection revision, Python ran 1,064 tests with three optional
skips. MSVC and GCC each passed all five CTest targets: 5,303 matching
public trees and strict parse outcomes, 4,972 clean format/reparse inputs
and 4,135 diagnostic ranges. Production fingerprints: Python
`94a107136492d6ec` (122 files), C `510f2db1dd44ac6f` (70 files).

All five marked `SIZE` blocks now have independent source assertions. Seven
sizing operations, including three restrictions with a layer and step,
parse and round-trip in Python, MSVC and GCC. With the assumed inputs
declared, these decks validate cleanly. The former six synthetic cases for
unknown region layers, unknown step names and nonpositive steps now produce
diagnostics at the offending source. The tests distinguish a negative
unrestricted distance from a distance that must be positive for a mode.

The complete `DFM HISTOGRAM` example previously split one operation into
six statements in Python and eight in C without a strict parsing error.
Source-based assertions now verify the filename, both input layers,
property, cell accumulation flag and bin count, including their ranges.
Two additional command lines in the argument descriptions verify `STEP`
and `AVERAGE` against their printed values and ranges; they do not
increase the count of marked blocks. The output listing on the same
manual page is not a second SVRF program.
No private sample contains the histogram keyword; those decks are a
regression check, not direct evidence for that operation.

In a nested distance such as `SIZE BY 2 * a + b Shapes OVERUNDER`, the
product's range now covers both operands, not just the operator. Long
Python snippets refer to the input until read rather than copying the
full text of every reduction. For chains of 1,000 / 2,000 / 4,000 terms,
median peak Python allocations were 1.02 / 2.04 / 4.08 MiB. Forcing eager
copies in the same parser gave 4.35 / 15.37 / 57.45 MiB (three strict
parses of `W = SIZE L BY ` followed by that many `term` names joined
with ` + `, using `tracemalloc`). This compares
snippet storage, not whole-deck timing or process memory.

A targeted source check in 17 private files found 32 complete reordered
prefix lines with a multiply-add distance before the layer and one with
the mode before `BY`. On all 33 isolated lines, Python, MSVC and GCC
matched the expected layers, distances, scalar leaves and intermediate
ranges, and preserved the tree after formatting.

The full private audit matched all **45,972** recognized single-line
`SIZE` operations against source tokens, including arithmetic in scalar
fields. The earlier atomic-value selector covered 27,922. The Python and
GCC trees matched on all 205 files, 898,198 rule bodies and 1,559,148
source-aligned statements. Parse diagnostic codes and ranges agreed in
every file; 187 had no parse diagnostics. MSVC and GCC produced identical
summaries and diagnostic lists on all 205 files.

Python ran 1,081 tests with three optional skips. Each C Release build
passed all five CTest targets: 5,488 matching public trees and strict
outcomes, 5,120 clean format/reparse cases and 4,179 checked diagnostic
ranges. Production fingerprints: Python `f9c444b63f0cc2aa` (124 files),
C `74f120af6efabbab` (72 files).

All nine `DFM PROPERTY SELECT SECONDARY` examples round-trip. Independent
checks cover the input layers and options, the selection target, the
two property scopes, function and property names, bounds and derivation
ranges. With the assumed external layers declared, eight validate cleanly.
The ninth is a documented invalid macro, not a syntax failure: all builds
report exactly its three direct derivations. The valid macro passes a
derived layer as an argument. The tests do not infer geometric types,
evaluate formulas or execute macro calls.

A separate 240-input matrix varied layer count, clustering flags, target,
property constraints, tolerances and line layout. Python and both C builds
matched the independently expected field roles and spans. In both ordinary
and strict validation each produced the predicted 356 findings, with 30
clean inputs. The focused public comparison matched 32 trees, 26 clean
format/reparse cases and 25 diagnostic ranges on each native compiler.
No private sample contains the four-word operation head, even allowing
whitespace and comments between the words; the private comparison is a
regression check, not direct evidence for this operation.

The selection run executed 1,037 Python tests (three optional skips). Both
C builds passed all five CTest targets, including 4,975 matching public
trees and strict outcomes, 4,668 clean format/reparse cases and 4,044
diagnostic ranges. The focused comparison also includes the two public
macro cases added after the broad comparison started. In the private
comparison Python and GCC matched on all 205 file trees, 898,198 rule
bodies, 1,559,148 source-aligned statements and parse diagnostic spans.
The native summaries matched on all 205 files across the two compilers;
187 files had no parse diagnostics in either parser. Production
fingerprints: Python `a5c33c7229d1037c` (120 files),
C `f60344175cee8129` (67 files).

The complete `DFM ALIGN` example now parses and round-trips in Python,
MSVC and GCC. Independent checks read both input layers, the direction,
distance values, option order and spans from its source. With the example's
assumed layers declared, all three also pass strict validation. In 240
synthetic layouts, independently predicted roles and source ranges matched
for all 2,760 options. Each validation mode produced exactly the expected
120 zero-distance findings, including folded constants; symbolic scalars
were not treated as zero. The private corpus has no matching operation
head even when whitespace and comments are allowed between the keywords.
An instrumented final parse of the 35 files containing the bare word
`ALIGN` confirmed that none entered this operation's parser.

All three builds strictly rejected 129 malformed inputs with missing,
repeated or nonnumeric fields. In recovery mode each produced exactly
one error node covering the bad operation and preserved the following
rule at its original offset, including when every token was on a new
line. A native callback test verifies that an invalid distance supplied
by an include points to the scalar in the included file.

The alignment run executed 1,030 Python tests (three optional skips).
Both C builds passed all five CTest targets: 4,945 public ASTs and strict
outcomes, 4,644 clean format/reparse cases and 4,021 diagnostic ranges.
After a separate CLI-only stream fix, byte-oriented tests compared file
and pipe input on both compilers. They cover CR, LF, CRLF, UTF-8, a
control-Z inside a comment, original diagnostic positions and formatted
protected content. File and pipe results matched for all 301 public inputs
containing CR, control-Z or non-ASCII text and six extra buffer-boundary
cases. Formatted bytes matched on all 286 clean inputs on both compilers.
Final production fingerprints: Python `8f9adb2d60702250` (119 files),
C `20b35f0feba7614f` (66 files).
All 205 private ASTs, 898,198 rule bodies, 1,559,148 source-aligned
statements and parse diagnostic locations matched; 187 files were
free of parse diagnostics. Both native builds agreed on every summary.

The source range of a prefix operation is retained when it becomes the
left operand of another expression. This is distinct from a remaining
Python range issue: in a three-term `OR` chain, an intermediate binary
node can still point at just the operator instead of both of its inputs.
Read as isolated expressions, 6,130 source rows from 77 private files
(372 distinct rows) matched the ranges of a parenthesized left operand
and all three layer names in Python and both C builds.

Both `DFM GROW` decks, six whole `DFM MEASURE` decks and both `TDDRC`
decks parse and round-trip in Python, MSVC and GCC. The independent tests
compare input layers, quoted growth properties, row-specific constraints,
report filenames, window sizes and source offsets to the printed fields.
They also check strict validation with the examples' assumed layers
declared. Two isolated `SPACE` rows under `DFM MEASURE` illustrate clauses,
not standalone operations, and are not counted.

An independent field-order check runs 128 layouts. The width qualifiers
can follow the metric/projecting options as well as precede them; a
second measurement row must not inherit the first row's options. Larger
synthetic decks with 128, 512, 2,048 and 4,096 rows checked every threshold,
metric and row owner, the single report destination and the following
`COPY` statement. An include test checks the original file and line of a
report option; the native reader opens only the include, not the RDB.

For 176 more cases, independently predicted numeric and partition rules
gave 131 diagnostics in each validation mode. Python, MSVC and GCC
matched their codes, severities and operand ranges. These include invalid
iteration counts, shielding levels, report limits and incompatible
partition options; symbolic counts are not assumed to be invalid.

Previously a whole `RDB` inside `#IFDEF` became a separate statement.
Both parsers now retain whole guarded rows and reports on the measurement,
and guarded qualifiers or report options on the row or report they modify.
Four derived cases wrap the original report range from four different manual blocks;
they check the same filename, row and option fields and adjusted offsets.
These are transformed inputs: they did not increase the then-current count
of 536 whole examples or 311 topics. An include test locates a bad report
limit in its source fragment and checks that the output file is not read.

Twenty-four table cases and 21 row/report option cases independently enumerate
two Boolean controls. The checks distinguish missing rows or windows on all
paths from partial availability, detect coexisting duplicate options and
reject a row after a reachable report. Complementary options do not conflict.
Scopes, literal filename case, diagnostic ranges and recovery at the next rule
are checked separately. A conditional selecting only the mandatory filename,
not a whole `RDB` field, remains unsupported in both parsers; the two possible
unconditional expansions themselves are valid.

The focused public comparison matched 147 trees and strict parse outcomes,
140 clean format/reparse cases, and 78 diagnostic ranges on each C build.
A 1,200-level synthetic conditional on a report also validates and
round-trips in Python, MSVC and GCC. Python's structural comparison and
ordinary or redacted dictionary export retain the deep tree without
raising the interpreter's recursion limit. A scan across the 205 private
inputs found no measurement table head, even allowing comments between
the words in `DFM MEASURE`: the manual and synthetic tests above provide
the positive evidence for these clauses.

The conditional-measurement run executed 1,049 Python tests (three optional
skips). MSVC and GCC each passed all five CTest targets: 5,125 matching
public trees and strict outcomes, 4,811 clean format/reparse cases and
4,125 diagnostic ranges. Production fingerprints: Python
`ce18c07bc058f8a9` (121 files), C `e7ea1eef7060dee6` (70 files).
The separate Python/GCC private comparison matched 205 full trees,
898,198 rule bodies, 1,559,148 source-aligned statements, ordered rule
names and all parse-diagnostic locations. Both native builds agreed on
the summaries and diagnostics for all 205 files; 187 had no parse
diagnostics. These checks do not certify Calibre execution.

A separate context check originally exposed another limit of cross-parser agreement.
With either `#ENCRYPT` or `#DECRYPT`, a whole rule around a cleartext
geometry operation was recognized as plaintext (eight controls). Putting
only the same operation inside the protected block of a rule or macro
instead produced an opaque node with no parsed body in all 16 cases.
The four operations were `COPY`, `ANGLE`, `TDDRC` and `DFM MEASURE`.
These synthetic reproductions now parse in their parent context. Rule
and macro bodies retain adjacent operations and preprocessor branches;
macro conditionals preserve each branch. A separate include test checks
that the actual macro context authorizes a single reader callback and
that unrelated text beside an include does not authorize a read. Another
test includes the same protected fragment both inside a macro and at top
level, in both orders, with the macro header in a third source. Only the
macro occurrence substitutes the leaf; its original filename, line and
two-level include stack remain available. Both include spellings are
checked. A misplaced top-level macro conditional is one recoverable error,
not an independent include or a rule named `ELSE`.

All five marked `CONVEX EDGE` blocks now have independent assertions for
the input layer, endpoint count, named angle and length clauses, bound
values, and operand offsets. These five examples were already in the 526
selected blocks: the assertions improve coverage within a topic, not the
topic count. Prefix and infix forms were compared in 72 combinations of
field order, comments, line breaks and following statements. An independent
128-case endpoint matrix predicted 172 diagnostics per validation mode:
48 incomplete endpoint forms, 64 duplicate clauses and 60 mixed basic
and detailed forms. Python, MSVC and GCC matched all codes, severities
and operand ranges.

A private source check selected simple detailed forms inside 34 protected
blocks (four distinct payloads) in 18 files. Using the printed layer,
field names, comparison operators, scalar values and source offsets,
Python, MSVC and GCC each matched all 590 operations and 1,706 fields.
Comment text and operations outside the selected forms were not counted.
Across 205 files, per-file protection classifications remained unchanged:
194 plaintext, 100,836 opaque and no partial blocks. In 16 files, correct
ownership of multiline endpoint options was necessary to keep a real
declaration block recognizable without accepting unrelated text.

The protected-context and endpoint run executed 1,026 Python tests (three
optional skips). Both C builds passed all five CTest targets. MSVC matched
4,840 public ASTs and strict outcomes, 4,581 clean format/reparse cases
and 4,015 diagnostic ranges. GCC's full run preceded the last Python-only
`INCLUDE` cases: 4,832 ASTs and strict outcomes, 4,574 clean format/reparse
cases and 4,014 ranges. A final GCC rerun on all 122 public inputs containing
bare `INCLUDE` matched their ASTs, strict outcomes and validation results,
all 118 clean format/reparse cases and all 40 checked ranges. Production
fingerprints: Python `b6e62311853503b3` (119 files), C `33c95be3d6b57fed`
(66 files).

On the 205 private inputs, Python and C still matched all whole-file ASTs,
898,198 rule bodies, 1,559,148 source-aligned statements and the locations
of parse diagnostics. Both native builds agreed on summaries and diagnostics;
187 files had no parse diagnostics. These regression checks do not add to
the number of independently verified manual examples.

The measurement-table run executed 1,016 Python tests (three optional
skips). MSVC and GCC each passed all five CTest targets: 4,679 matching
public trees and strict parse outcomes, 4,424 clean format/reparse cases
and 4,003 matching diagnostic ranges. Production fingerprints: Python
`c79b6b946eaa5c44` (118 files), C `298bcbfe2a0e663a` (64 files).

The separate private regression matched all 205 Python and GCC trees,
898,198 rule bodies, 1,559,148 aligned statements, ordered rule names
and parse-diagnostic locations. The final MSVC and GCC builds also
matched on all 205 summaries and diagnostic lists; 187 files had no
parse diagnostics. A source scan found no whitespace-separated
`DFM GROW`, `DFM MEASURE` or `TDDRC` head, so this corpus is a
regression check, not positive evidence for the new syntax.

All five `ANGLE`, both `NOT ANGLE` and both `DFM COG` examples parse and
round-trip in Python, MSVC and GCC. The tests check negation, layer names,
bounds, option ownership, extent arguments, window axes, center sizes and
case-sensitive RDB destinations against the printed source and offsets.
Both COG examples also pass strict validation with their assumed layers
declared. These checks do not compute geometry or certify Calibre output.

An independent check predicted 98 diagnostics for 192 angle cases and
189 for 90 COG grid and edge-count cases. Both validation modes matched the
expected codes, severities and operand offsets in Python, MSVC and GCC.
All 40 line-break and comment layouts also produced the same trees as their
single-line forms, including a split compound head. A separate assignment
or rule named `COG` on the next line is not consumed as part of `DFM`.

The preceding angle/COG run executed 1,008 Python tests, with three optional
corpus tests skipped; the full 205-file audit runs separately. MSVC and
GCC each passed all five CTest targets: 4,506 matching public ASTs and
strict parse outcomes, 4,277 clean formatter round-trips, and 3,968
matching diagnostic ranges. Production fingerprints: Python
`dfcd339463cbab10` (116 files), C `3f60be299971058b` (61 files).

On the 205 private files, Python and GCC matched on all full trees,
ordered rule names and parse-diagnostic locations (898,198 rule bodies,
1,559,148 aligned statements). Both independently matched all 209,833
single-line angle checks selected from source tokens, including the input
layer, bounds and source positions. MSVC and GCC matched on all summaries
and diagnostic lists; 187 files had no parse diagnostics. A source scan
found no whitespace-separated `DFM COG` head, so the COG evidence comes
from the manual and synthetic cases, not these private decks.

Both marked `PEX THICKNESS` blocks parse and round-trip in Python,
MSVC and GCC. The tests independently check the original layer, nominal
value, numeric operands, function spellings, assignment targets, source
offsets and conditional branches. With the example's assumed original layer
declared, both pass strict validation without diagnostics. This replaces a
generic Python directive and a native rejection of the documented equation;
no thickness or layout geometry is evaluated.

The 324 ordered pairs of equation binary operators were checked for grouping
and left associativity. A separate two-switch truth table checked 414
decks: 215 guaranteed the required companion equation, 106 supplied it on
only some paths, and 93 had no reachable companion. All three builds matched
the expected diagnostic code, severity and exact location in both validation
modes. Include tests check actual file reads and original locations when a
nested fragment closes the equation in its parent.

On the 205 private files, Python and GCC matched on all full trees, ordered
rule names and parse-diagnostic locations (898,198 rule bodies and 1,559,148
aligned statements). The final MSVC and GCC builds matched on every summary
and diagnostic list; 187 files had no parse diagnostics. No matching
`PEX THICKNESS ... EQN` or `NOMINAL` header was found in a source scan of
these files. They are a regression check, not evidence for the new syntax.

In the preceding thickness run the Python suite ran 998 tests with three optional corpus tests skipped;
the independent 205-file check above ran separately. MSVC and GCC each
passed all five CTest targets: 4,381 matching public ASTs and strict parse
outcomes, 4,162 clean formatter round-trips, and 3,939 matching diagnostic
ranges. Production fingerprints: Python `690ded93ad0c5c93` (115 files),
C `2936b9c700a123a3` (60 files).

Nine blocks from the four `DFM DV` topics were exercised in
Python, MSVC and GCC. The tests compare the parameter owner, layer, literal
property names, scalar defaults and source positions to the original example.
A standalone macro fragment is not counted as a clause in another operation.
A report listing under `DFM DV ANALYZE` is output, not an input deck.

Across 128 synthetic decks, an independent truth table for two switches
predicted 66 fully supplied voltage checks or reports, 60 partially
supplied and two absent. Python, MSVC and GCC matched the expected codes,
severity and source ranges in both normal and strict validation. Regression
cases also place the operation under `COPY` and `OR` and reference a layer
declared under the same switch. A mixed block containing another statement
must not be claimed as a voltage option.

The independent source check matched all 17,422 guarded operations in
the private corpus, including both arms (34,844 parameter sets), their
option order and original offsets. It also matched 16,318 unguarded
parameter sets and 32,250 analysis reports. These counts include only the
source forms recognized by the test, not every possible spelling. All
205 normalized Python/GCC trees, 898,198 rule bodies, 1,559,148 aligned
top-level statements, ordered rule names and parse-diagnostic ranges
matched. MSVC and GCC also agreed on all 205 summaries and diagnostic
lists. Of those files, 187 had no parse diagnostics, 16 had opaque Tcl
and two reported an unterminated property block. This is not a claim of
zero semantic diagnostics or signoff-equivalent results.

In the preceding voltage run the Python suite ran 989 tests with three optional corpus tests skipped;
the separate full-tree audit above used all 205 files. Each native build
passed five CTest targets, including 4,310 matching public ASTs and
strict parse outcomes, 4,120 clean format/reparse checks and 3,918
diagnostic range checks. Production fingerprints: Python
`df773e6e74cb6eba` (112 files), C `2b82a4779ef31d6d` (58 files).

All eight marked `DENSITY` examples parse and round-trip in Python,
MSVC and GCC. The tests check the grid expressions and output destinations
against the source, not just against the other parser. One example
deliberately supplies a negative second step; its first step also does not
divide the window evenly. Strict validation identifies the two original
argument ranges. The corresponding unparenthesized subtraction is one
valid step, and produces neither diagnostic. Formulas are not evaluated.

In the earlier density run, all 205 private inputs produced the same normalized Python and native
trees and parse-diagnostic ranges; 187 had no parse diagnostics. On simple
source rows, both parsers independently matched all 32,832 grid clauses
(axis count, values and source offsets) and all 31,873 output clauses
(destination, case, ONLY and offsets). These counts exclude ambiguous
rows, not just differences. The final MSVC and GCC builds also agreed on
all 205 summaries and diagnostic lists; none had a missing density-field
diagnostic. A separate integer-arithmetic oracle checked 364 grids and
346 expected diagnostic ranges in each validation mode on all three builds.

In that run the Python suite ran 978 tests, with three optional skips. MSVC and GCC
each passed five CTest targets: 4,228 matching public ASTs and strict
parse dispositions, 4,046 clean format/reparse checks and 3,891 diagnostic
range checks. Production fingerprints: Python `cce2b6c56079ba70`
(110 files), C `78cb0d95de67da96` (56 files).

### Screening the remaining topics

The 287 topics with no selected whole example contain 834 marked blocks.
Each block was read as a standalone input without validation or includes.
We compared strict acceptance, then the full unformatted ASTs, then each
formatter's text reparsed by its own parser against the common tree.
The columns are mutually exclusive; the first difference determines
the classification. No block from this screen was added to the coverage
numerator without an independent expectation from the source.

| Unselected topics | Blocks | Same tree and round-trip | All reject | Acceptance differs | AST differs | Format/reparse differs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Layer operations (46) | 143 | 110 | 33 | 0 | 0 | 0 |
| Specifications (241) | 691 | 415 | 272 | 3 | 1 | 0 |
| Total | 834 | 525 | 305 | 3 | 1 | 0 |

Of these topics, 239 have at least one mechanically matching block and 48
have none. Agreement is not
proof of a correct interpretation. Conversely, blocks rejected by all
three can be fragments, output, or other languages. Of the 239, every
block matched in 165 topics and only part of the set matched in 74.
In the other 48 topics, all blocks were rejected. The four acceptance
and tree discrepancies span three topics, not four confirmed bugs.

On the previously discrepant `DRC MAGNIFY NAR` example, both formatters
used to move the comparison from the ratio operation to an operand.
The original source range and its attachment now pass independent checks.

The same screen was also run on the 432 unselected blocks in 146 topics
that already have at least one selected example. Nine of these topics
have a discrepancy on an additional example. Across all 1,266 unselected
blocks, the 14 discrepancies span 12 distinct topics; none of the 778
mechanical matches is counted as new independent coverage.

| Unselected blocks by topic status | Blocks | Same tree and round-trip | All reject | Acceptance differs | AST differs | Format/reparse differs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No selected example in topic | 834 | 525 | 305 | 3 | 1 | 0 |
| Another example already selected | 432 | 253 | 169 | 5 | 4 | 1 |
| Total | 1,266 | 778 | 474 | 8 | 5 | 1 |

The three previously discrepant `DENSITY CONVOLVE` examples (2, 5, 11)
now match: generic directive bracket arguments retain decimal spellings
rather than being reconstructed from normalized tokens. This is a mechanical
match, not a check of convolution semantics.

For **all eight strict-acceptance differences**, the surrounding manual text
identifies something other than a standalone rule-file input:

| Topic | Blocks | What the example illustrates |
| --- | ---: | --- |
| `DFM DV ANALYZE` | 1 | Results written to the report database |
| `LVS ANNOTATE DEVICES` | 2 | CCI script commands |
| `LVS SPICE ALLOW DUPLICATE SUBCIRCUIT NAMES` | 1 | A compiler run transcript |
| `PEX EXCEPTION SEVERITY` | 1 | A formatter warning |
| `PEX NETLIST MOSFET PROPERTY` | 2 | Netlist continuation lines before and after formatting |
| `PEX REDUCE CC` | 1 | Calculated capacitance values after reduction |

These remain in the raw counts for reproducibility; they are not eight
unsupported SVRF forms. All five tree differences are also on blocks that
are not rule inputs: a cell hierarchy (`DFM RDB GDS/OASIS`), two transcript
warnings (`DRC SELECT RDB` and `DRC UNSELECT RDB`), an error message
(`LVS ABORT ON ERC ERROR`) and a SPICE netlist (`PEX NETLIST LINEWRAP`).
The sole format difference is a warning (`PEX XCELL PRECEDENCE`).

No remaining *discrepancy* in this screen is a standalone rule-file example.
The three prior rule-file differences are in the source-checked suite.
The two affected `POLYFILL` lists keep all 12 and 10 coordinates instead of
shrinking to 9 and 6. The MOS reduction example retains the original decimal
spelling; the XACT example retains the compact net pattern unchanged.
Within `DFM SPEC FILL` itself, 29 of 31 blocks agreed and round-tripped,
and two were rejected by all builds.
Block 20 lists layers in an output file. Block 1 has a literal backslash
at the end of a line, although the reference's general SVRF syntax section
says that SVRF statements span lines without continuation characters. It is
not silently rewritten into a passing example.
The former `DFM ANALYZE` example 4 discrepancy is now in the independent
suite: its comparison stays attached to the statistic through either
formatter. `GROUP` block 2 now keeps each quoted member in both parsers;
block 3 reports its unclosed quote rather than accepting inconsistent trees.

The former shared defect on unquoted wildcard members was invisible to
tree parity. A source scan found 710 physical lines starting with `GROUP` in 82 external files.
Of those, 525 matched a narrow single-line grammar: an unquoted group
name, plain whitespace-separated member patterns, and at least one wildcard
attached to a name. Replaying the 144 distinct rows and comparing their
member counts against the source found 320 occurrences of 11 distinct rows
in 64 files wrong in all three earlier builds. Each of the 320 contained
the documented `?` wildcard. Replaying all 525 occurrences now gives
the source-derived member count on Python, MSVC and GCC. This single-line
screen does not grade arbitrary group syntax.

The former `SHIFT` discrepancy and the genuine `PEX THICKNESS EQN`
input identified in an earlier screen are now in the independent source-field
tests and no longer appear in the discrepancy counts.

The formerly discrepant `DFM DATABASE` example 2 now attaches both wrapped
`ANNOTATE` pairs to the database declaration. The formerly rejected example 3
retains the bracketed selection. Both are in the source-checked suite.
Ordinary `OFFGRID` now diagnoses an unresolved restriction layer, preserves
the parenthesized negative second axis, and accepts the final marked block's
wrapped edge displacements. A separate source scan found 2,444 six-line
excerpts from 82 files in which two `OFFGRID DIRECTIONAL` headers share
their first direction row after a conditional. This includes 19 occurrences
with branch-local assignments. All 60 distinct excerpts formerly detached
that row. Replaying them in Python and both C builds now produces one
conditional grid with the row owned once, after both alternative headers.
The inverse arrangement now keeps conditional direction rows on their
single header. Its synthetic reproduction and truth-table tests are
separate from the 2,444 recorded occurrences above.
The former `PATHCHK` example 5 now retains the cell-qualified break nets;
`DFM ARRAY REGION` example 3 retains the two complete assignments and
their wrapped orientation and size constraints. A raw scan found neither
`BREAKNAME` nor the array operation in the 205 external files.

Agreement is not an upper bound on parser defects. Previously, three valid
`DFM CRITICAL AREA` examples (3, 4 and 6) were rejected by all builds
because the `OPENVIA` radii started on the next line. Examples 1 and 5
had different trees because the native parser detached `OUTPUT`. All five
now pass independent field checks and are outside this screen.

The formerly rejected `DFM PITCH` and hierarchy `PUSH` examples now
pass independent field checks and are excluded from this screen.
All five `DFM WRAP` and both `DFM READ` worked blocks are now outside
this screen. All four `DFM TRANSITION` blocks have also moved to the
source-checked suite: the three legacy blocks contain 12 operations,
three with a starting constraint; the modern block contains three
operations using named vias and nested tables. The sole
`NET AREA RATIO ACCUMULATE` block, by contrast, ends in
a printed ellipsis; its rejection at that token is not evidence of an
unsupported ratio expression.

An earlier prioritization screen looked for documented operation heads
at the start of assignment right-hand sides or inline rule bodies. With
longer dictionary heads matched first, it found physical-line candidates
for 32 of the then 79 operation topics without a selected whole example.
`DFM PROPERTY` alone had 160,907 candidate lines in 124 files. These
are not counts of defective or even independently verified operations.
Both parsers previously rejected marked example 6 at the comparison
following a negated property bound and misclassified `SPLIT ALL` as
two input layers. Both cases now have source-field tests, and all 19
property examples are outside this screen. No literal same-line `SPLIT ALL`
or `SPLIT PRIMARY` spelling was found in the external corpus.

At the transition checkpoint, the physical-line scan found candidates for
31 of the remaining 77 operation topics. A narrower check matched 12,244
complete single-line `DFM TEXT` operations in 66 files, using the documented
one-layer, optional primary selector, property type and name. Replaying
the 268 distinct expressions as isolated assignments showed that Python
and both native builds included non-layer tokens in the input lists and
changed case-sensitive property names on output, in all 12,244 occurrences
when weighted by frequency. A separate pass over the complete native
statement trees matched all 12,244 original source locations and found
the same two defects at every location. Both are fixed at the text/merge
checkpoint above. These checks do not grade the unexamined operations or
execute a layout.

Two former tree differences were rectangle selections that lost their input
or attached `MEASURE EXTENTS` to the wrong node. Both are now checked against
the original field ranges and excluded from this screen.

The previous screen identified an independent `OBTUSE` layer in Python
and detached `RDB` directives in the two native COG examples. The three
blocks are now in the source-verified suite and no longer appear in this
table. Strict acceptance alone had missed both errors.

The four `DFM MEASURE` examples that previously produced a detached native
report clause now retain it on the measurement operation. Seven of the
nine `DFM PROPERTY SELECT SECONDARY` examples formerly contained a
spurious layer named `SELECT`; in five, the keyword also fell outside
the Python operation. All nine now have independent source checks and
are excluded from this mechanical screen.

The previously rejected `DFM ALIGN` example is now in the verified
suite. On the former single-line reproducer, the orientation is a flag
with its own source range, not a spurious third layer.

For at least 15 of the 48 all-rejected topics, every marked example is
SPICE, report text or a warning (22 blocks). These include `LAYOUT CASE`,
`SOURCE CASE` and `PERC SUMMARY REPORT`. A separate check read the usage
lines instead: for the 14 closed-choice commands, all 32 documented keyword
forms and all 28 missing/invalid alternatives produced the expected fields
and diagnostics in both modes and all builds. For the filename command
`PERC SUMMARY REPORT`, a quoted mixed-case destination and a missing
filename behaved as expected; an unquoted mixed-case filename was
incorrectly uppercased by both parsers at the time of that audit. The
single-filename tests above now check the corrected spelling. None of these usage-derived tests
is counted as a worked example.

For a complete audit, executable SVRF needs source-checked expectations,
including expected rejections where appropriate. Label report output,
other languages, and fragments separately rather than requiring all 2,112
blocks to parse as standalone SVRF. Topics with no examples need tests
derived from their usage grammar.

## Copy and connectivity baseline: 2026-12-02

Four marked `COPY` examples independently verify six source operands. Two
additional examples in the descriptive text distinguish equal direct copies
from an independent copy of a copy. The original statements were validated
with declarations for their inputs and a probe of each connection set. One
printed example puts a closing brace inside a line comment: both strict
parsers reject it, and it is not counted as a successful whole example.

For the 19 private files with standalone soft connections (389 rows), the
copy-identity check alone did not change the diagnostics. The 49 distinct
simple operand patterns supplied 294 controlled inputs; Python, MSVC and
GCC agreed with the expected codes and ranges for all 196 findings per
mode. A separate oracle resolved 84 generated networks under all eight
switch configurations. Reversed 1,600-step named chains checked that equal
depths meet and different depths remain independent without recursion.

On all 205 private files, Python and GCC produced identical trees and
parse-diagnostic locations (187 files without parse diagnostics). In
56,329 complete single-layer `COPY` assignments from 167 files, both also
matched the layer name and offsets obtained from the source tokens. These
were prefix forms; the public tests supply postfix and quoted controls.
MSVC and GCC agreed on summaries and parse diagnostics for all 205 files.
The 19 soft-connection files agreed on all 13,652 normal and 10,395 strict
diagnostics, including locations. The dedicated 598-input suite matched on
3,148 normal and 3,138 strict diagnostic codes, severities and ranges per
native build, including quoted inputs and scalar versus layer ternary arms.

The Python suite ran 974 tests with three optional skips. MSVC and GCC each
passed five CTest targets: 4,183 exact public ASTs and strict dispositions,
4,009 clean native format/reparse cases, and 3,876 diagnostic range checks.
Production source fingerprints: Python `ac75427e47a018bc` (109 files),
C `af0975d984c119a2` (55 files).

Strict validation of a synthetic forward-referenced copy chain, in
milliseconds (median of seven runs after one warm-up, includes disabled):

| Named copies | Input bytes | Python | C (MSVC) | C (GCC) |
| ---: | ---: | ---: | ---: | ---: |
| 256 | 4,267 | 35.6 | 11.4 | 30.9 |
| 1,024 | 17,372 | 135.4 | 11.9 | 32.6 |
| 4,096 | 75,740 | 558.7 | 20.3 | 41.7 |

Each input declares four original layers and defines the copies in reverse
order. Two equal-depth derivations use the same contact at different soft
priorities; every run had to report that single conflict at the final
operand. Python ran in-process; C times include CLI startup and JSON I/O.
These are workload measurements, not speedups over a previous release.

At this baseline a then-unselected `DENSITY` example changed shape after
formatting; the subsequent grid-clause tests above cover this regression.

Seven whole `AND` blocks and one `OR` block verify the original layer names,
their order and positions, and the presence or absence of a selection mode.
Public tests also exercise all 72 permutations of two names, the `AND`
keyword and one selection mode, and all 30 permutations of a single layer,
the keyword, and one or two polygon-count bounds. For 244 focused inputs
both native builds matched Python on ASTs and diagnostic codes, severities
and ranges (1,390 normal and 1,388 strict diagnostics).

Across all 205 private inputs, Python and GCC matched on all 1,559,148
top-level statements, 898,198 rule bodies, and parse-diagnostic codes and
locations; 187 files had no parse diagnostics. For 100,810 simple two-layer
`AND` assignments with unambiguous statement boundaries, both reproduced
the source layer names, order, and offsets. This check uses source tokens,
not agreement between two syntax trees, to determine the expected values.
The final MSVC and GCC executables also agreed on corpus summaries and
parse diagnostics for all 205 files.

Python ran 966 tests with three optional skips. Both C builds passed all
five CTest targets, including 4,019 matching public ASTs, 3,850 clean native
format/reparse cases, and 3,813 diagnostic range checks. Production source
fingerprints: Python `5784dd1c078a1387` (108 files), C `bfa16bd5e7249dcd`
(55 files).

Five of the 406 automatically selected blocks initially failed: `PUSH CELL`
was rejected, both `EXPAND CELL` statements were routed as operations, and
two `SVRF PROPERTY` declarations expanded a property identifier as a keyword.
All five now produce the expected directives and arguments. A separate
line-anchored scan of the 205 private inputs found none of these hierarchy
and property specifications. It cannot substitute for the manual examples.

The preceding full Python/GCC corpus comparison matched on 205/205 ASTs and
parse diagnostic locations: 1,559,148 top-level statements and 898,198
rule bodies. MSVC and GCC emitted identical spanned statement streams.
187 files had no parse diagnostics; 16 reported opaque Tcl and two an
unterminated property block. Python completed 951 tests with three optional
skips. Each C build passed all five CTest targets, including 3,941 matching
public ASTs and 3,777 format/reparse checks. Production source fingerprints:
Python `c70cde6f28586f09` (106 files), C `6a14a72f475295bc` (53 files).

Eight reference blocks with geometry or placement properties now independently
check the grouping, exact name spelling and source span of the filters in both
parsers. This includes examples in the descriptive text, not just the marked
Examples sections. One printed example uses typographic quotes instead of
SVRF string delimiters and was not counted. A scan found 8,748 physical
occurrences of `INSIDE CELL` across 51 of 205 private inputs; no matching
line contained a property clause. This scan does not detect multiline
property clauses and is not a count of parsed operations.

For 8,740 simple complete assignment rows (464 distinct rows from 49 files),
the source independently determines the operator, input layer and cell name.
Python, MSVC and GCC all reproduced the original operand offsets and fields,
including 4,369 negative selections and one `UNDER` argument. On a separate
63-input filter suite, both C builds matched the Python ASTs and all 99
normal and 91 strict diagnostic codes, severities and ranges. The final
Python run completed 958 tests with three optional skips. MSVC and GCC
each passed all five CTest targets: 3,973 public ASTs matched and 3,805
clean inputs survived native format/reparse. The two final binaries
agreed on summaries and parse diagnostics for all 205 private inputs
(187 diagnostic-free). Production fingerprints: Python `40988cf3fad0a0d7`
(107 files), C `a98318d2c371ac4a` (55 files).

The duplicate-`COPY` priority gap observed in this earlier run is covered
above. Case preservation at property use sites does not prove that their
declarations exist on every branch.

## Conditional aliases and connection priority: 2026-12-02

The validators follow single-input `LAYER` aliases through conditional,
forward and transitive definitions for soft lower, chain and contact
priority checks. They distinguish an unconditional failure at the use
from a branch-dependent conflict and from mutually exclusive uses. A
bounded proof search is local to the affected connections; uncertainty
at the search limit is not reported as a definite error.

- An independent graph walker resolved 96 generated networks in all
  eight concrete switch configurations. Expected and observed operand
  ranges agreed for 504 definite findings and 506 conditional findings.
  Separate controls exercised a shared 55-switch guard and 136 independent
  guarded contacts. Two illegal contact-sharing examples from the reference
  were also adapted into six definite, conditional and exclusive controls.
- Of 205 real input files, 19 contained standalone `SCONNECT` rows
  (20,318,548 bytes; 389 rows). With includes and external classification
  off, Python, MSVC and GCC agreed on codes, severities and physical ranges
  for all 13,652 normal and 10,395 strict diagnostics. None were priority
  findings. This comparison exposed a separate C defect: a DFM output
  property could be mistaken for a local layer or variable declaration.
- The 59 distinct simple source rows yielded 354 controlled inputs:
  two types of alias conflict per row, each tested under a matching
  condition, the opposite condition, and with the switch undecided.
  All three engines produced the expected results and operand ranges in
  both modes. The real inputs were neither modified nor distributed.
- On 1,162 focused inputs, both native builds matched Python on the full
  AST and all diagnostic codes, severities and ranges: 4,331 normal and
  4,296 strict diagnostics. All three located an aliased contact supplied
  by a CRLF include fragment at its physical token.

The final Python run completed 947 tests with three optional skips.
Both C builds passed five CTest targets: 3,913 public ASTs and validation
code/severity multisets matched, and 3,749 clean inputs survived native
format/reparse. Source fingerprints: Python `c8d3b10fdb858628` (106 files),
C `41a2a024aeb99e27` (53 files).

Timing baseline: independent pairs of contacts share a hard upper. Each
pair has a separate switch controlling its alias; only the last pair uses
conflicting depths. Strict validation reported exactly one conditional
contact-priority diagnostic at the expected operand in every run.
Times are median milliseconds over three runs after one warm-up. Native
times include CLI startup; Python ran in-process. This is not a speedup
comparison with a previous version.

| Independent switches | Input bytes | Python | C (MSVC) | C (GCC) |
| ---: | ---: | ---: | ---: | ---: |
| 64 | 10,046 | 65.4 | 10.8 | 31.2 |
| 256 | 42,829 | 266.7 | 15.0 | 36.0 |
| 1,024 | 179,078 | 1,086.1 | 30.6 | 52.3 |

This run also exposed a documented case: two independently named
`COPY` operations on the same input can denote the same geometry for
connectivity. At this point neither validator found a contact-priority conflict
through those two names. A copy of the first copy is a distinct control;
neither treating every copy as its source nor comparing names is sufficient.
The comparisons above are parser and static-validation checks, not layout
extraction or a Calibre conformance rate.

## Connectivity-dependent derivations: 2026-12-02

The validators now follow the geometry used to derive each `CONNECT` and
`SCONNECT` layer or via (SVRF EXT4). An applicable incremental-DRC
setting exempts that use, but never makes a derived `ATTACH` source original.
The check compiles only reachable derivations. It follows cycles without
recursive layer expansion and merges alternatives with the same relevant
dependencies before considering preprocessor choices. Guard refinements are
bounded at 128 splits and depth 32 per operand and enclosing branch.

An independent checker evaluated all eight flag configurations on each of
96 generated decks: 7 definite violations, 52 conditional violations and
37 clean decks. On 1,027 focused inputs, Python and both C builds matched
on complete ASTs and all diagnostic codes, severities and ranges (2,392
diagnostics in normal validation and 2,357 in strict validation).
The reference's worked net-selection example failed at the specified
connection by default and with `NO`, and passed the check with `YES`.

Real inputs were checked in three ways, without modifying or distributing them:

- Across all 205 files, Python and GCC matched on all 1,559,148 top-level
  statements, 898,198 rule bodies, and parse-diagnostic locations. Both
  native compilers produced identical spanned statement streams. 187 files
  had no parse diagnostics. On 27 selected files (26,736,634 bytes), all
  three validators matched on 11,006 strict diagnostics with includes and
  companion classification off. None were dependency or attachment findings.
- A line scan found 28 files with a candidate direct net-derived name used
  in extraction; all 28 contained a literal incremental `YES`. The three
  smallest such decks with a standalone setting (1,829,081 bytes) produced
  no dependency findings unchanged. Replacing just that setting with `NO`
  in memory produced 52 definite errors and 117 conditional warnings. All
  three engines agreed on every diagnostic and range in both modes.
- A separate scan found 104 simple dimensional checks ending in or
  qualified by `NOT CONNECTED` in three files. Their 23 distinct source
  expressions were used unchanged, without the filter, and with incremental
  DRC enabled. All 69 test decks had the expected dependency result in
  all three engines. These are source-based controls, not Calibre runs.

Timing baseline: one forward chain with each assignment using its next
layer twice, ending in a net selection. Strict validation reported exactly
one error at the initial `CONNECT` in every run. Times are median
milliseconds of three runs after one warm-up; native times include CLI
startup, Python ran in-process. This is not a before/after speedup.

| Derivation links | Input bytes | Python | C (MSVC) | C (GCC) |
| ---: | ---: | ---: | ---: | ---: |
| 256 | 4,832 | 43.0 | 10.5 | 32.4 |
| 1,024 | 20,267 | 167.0 | 14.7 | 33.4 |
| 4,096 | 90,923 | 684.5 | 21.5 | 42.3 |

The Python suite ran 939 tests with three optional skips. Both native
compilers passed five CTest targets, including 3,778 matching public trees
and 3,614 successful format/reparse checks. Source fingerprints: Python
`9fca91ab9a0c16d9` (105 files), C `1895c79ada43a088` (52 files).
At the time of this measurement, a conditional contact alias could hide
a soft-connection priority conflict. The newer audit above covers that case.

## Extraction sets and attachments: 2026-12-02

The validators compare the original numbers in sets used for extraction.
Equal and disjoint sets are allowed; a simple member used with its set, or
two unequal sets with a common member, produce findings at the later operand.
Forward references, nested sets and reachable preprocessor branches are
considered. This is not a geometric overlap test. `ATTACH` now locates both
operands and validates the target as a connectivity input, not a net name.

On 120 generated decks an independent checker expanded each configuration
and compared ordinary sets of numbers and their actual uses. A further
128 decks included literal-value tests, negations, and an independent
switch. Across eight configurations per deck, the expected results were
28 definite member conflicts, 72 conditional conflicts and 28 clean cases
in that second group. Both C builds matched Python on all 843 focused
trees and all diagnostic codes, severities and ranges: 1,451 diagnostics
in normal validation and 1,416 in strict mode. Stress cases included a
1,200-link forward alias chain, a set with 34 independent switches and
2,500 nested declarations each using the next set twice. All three engines
reported only the expected operand in that shared dependency graph.

A line-start scan of the 205 private inputs selected 21 files
(26,412,386 bytes) with candidate set declarations and extraction uses,
or an attachment. Both native builds matched all 11,006 strict diagnostics
on these unchanged files with includes and companion classification off.
None were set or attachment findings. Three source-based controls tested
the new behavior separately:

- Across 20 files, 1,885 direct numeric set declarations described 695
  distinct memberships. For each membership, all three engines accepted
  equal and disjoint sets and rejected a member and an intersecting unequal
  set: 2,780 cases and 1,390 expected conflict locations.
- All three parsers matched both operands and the statement start of every
  one of the 733 recognizable attachment rows in two files. Python's 1,466
  operand offsets also matched the original text. Each unchanged row was
  tested in two isolated decks: all connected targets passed and all 733
  missing targets were diagnosed at the exact target span by all engines.
- Two worked attachment rows from the reference were each checked with and
  without a target connection. Private files and manual text are not
  distributed with the tests.

The Python/GCC comparison matched all 205 complete trees, 898,198 rule
bodies, ordered rule names and parse diagnostic locations. Both native builds
also produced identical statement streams with spans and parse diagnostics
(1,559,148 statements). Of the 205 files, 187 had no parse diagnostics.
These checks do not establish that Calibre would execute each deck.

The Python suite ran 930 tests with three optional skips. MSVC and GCC each
passed all five CTest targets. Tested source fingerprints: Python
`3c6259ccb4a215c8` (104 files), C `dc11db9f6cf8d7ac` (50 files).

A separate timing baseline used independent groups of three statements:
two declarations of the same two original numbers in opposite orders, then
a `CONNECT` on the two sets. Every run used strict validation without
includes and produced no diagnostics. Times are median milliseconds from
three runs after one warm-up. Python ran in-process; native times include
starting the CLI and reading stdin. This is not a before/after speedup.

| Statements | Input bytes | Python | C (MSVC) | C (GCC) |
| ---: | ---: | ---: | ---: | ---: |
| 768 | 17,260 | 86.8 | 31.3 | 32.5 |
| 3,072 | 73,212 | 368.0 | 33.1 | 42.5 |
| 12,288 | 312,828 | 1,477.5 | 38.3 | 73.0 |

At this baseline a conditional alias could hide a contact used at unequal
priorities, `ATTACH` accepted a derived source, and non-incremental `CONNECT`
accepted a layer derived using `NET`. The derivation results above cover
the fixes for the latter two cases.

## Label orders and original layer identity: 2026-12-02

Both validators now check label-order participation and duplicates. A name,
its single-input aliases and its original decimal number identify the same
layer; a quoted numeric name remains distinct. Soft upper-layer validation
uses the same index. It does not equate a set with an individual member.

On 96 generated decks, expected participation was calculated independently
by selecting the actual aliases and connections in each of eight switch
configurations. This distinguishes always, sometimes and never connected,
including cases where a possible alias and a possible connection are
mutually exclusive. On 672 focused inputs both native builds matched Python's
complete trees and diagnostic codes, severity and ranges: 834 diagnostics in
normal mode and 802 in strict mode.

Across 205 private inputs the Python/GCC parse comparison matched all trees,
ordered rule names and parse diagnostic locations (898,198 rule bodies and
1,559,148 source-aligned statements). The MSVC/GCC statement streams with
spans and parse diagnostics also matched on all 205. Of these, 187 had no
parse diagnostics, 16 reported unevaluated Tcl and two reported an
unterminated property. A line-start scan found 21 files with
`SCONNECT` or `LABEL ORDER` (21,013,730 bytes). With includes and companion
classification disabled, both native builds matched all 10,423 strict
diagnostics on those unchanged files. None were connectivity findings.

Independent source checks found the same 12 label orders and 174 ordered
operands in all three parsers and checked Python's individual operand
offsets against the source. Next, each original label-order line was tested
in isolation. All 12 controls with complete connections were clean. Omitting
one connected layer at a time produced exactly the expected 174 operand
diagnostics, at the right offsets in all three engines. The private inputs
were not modified. These are static accuracy checks, not Calibre execution
or a speed comparison.

The Python suite ran 922 tests with three optional skips. MSVC and GCC
each passed all five CTest targets. Source fingerprints: Python
`1db4478866a0cc78` (103 files), C `eb7ada8cd409ea83` (49 files).
At that snapshot, two connected sets sharing an original layer and a set
used with its member were not diagnosed. The extraction-set audit above
covers those subsequent fixes. Conditional contact aliases remained a
separate limitation.

## Incremental connectivity and multiline inputs: 2026-12-02

Both validators now distinguish a definite mask-mode conflict from a
conditionally enabled one. They also warn about an inactive `DISCONNECT`
without assuming that unresolved input is empty. These checks do not run a
layout extractor. Multiline `LABEL ORDER` and primary `LAYOUT SYSTEM`
directives retain their operands and do not consume the next statement.

An independent enumeration of eight configurations per deck checked 80
generated combinations of layout formats, incremental settings and operations.
Another 160 decks used presence tests, literal-value comparisons and two
independent switches. Across 16 configurations per deck, all three validators
matched the expected 12 definite conflicts, 73 conditional conflicts and 75
cases without a conflict.
Across 537 distinct focused inputs, both native builds matched Python's trees
and all diagnostic codes, severities and ranges: 716 diagnostics in normal
mode and 684 in strict mode. The worked `LABEL ORDER` and `DISCONNECT` rows
from the local reference were also checked with the mode both on and off.
The file-level exclusion for `SCONNECT` follows the two command descriptions;
the narrower wording of the error catalog is not a prediction of a particular
compiler's diagnostic number.

A direct-line scan of 205 private files found 58 with the affirmative setting,
19 with `SCONNECT`, two with `LABEL ORDER`, and 28 with `DISCONNECT`. None
had both the affirmative setting and either forbidden operation on matching
lines. The scan did not resolve includes or count inline fragments. In the two
label-order files, all three parsers matched the physical source for every one
of the 12 statements and all 174 ordered layer operands.

The full Python/GCC parse comparison matched all 205 trees, ordered rule
names and parse diagnostic locations, including 898,198 complete rule bodies
and 1,559,148 source-aligned top-level statements. A separate MSVC/GCC
comparison matched all 205 statement streams with spans and all parse
diagnostics. There were 187 files without parse diagnostics; 16 reported
unevaluated Tcl and two reported an unterminated property. Matching parsers
is not evidence that Calibre would execute every deck successfully.

Strict semantic validation of 11 unchanged files (12,057,251 bytes), with
includes and companion classification disabled, produced 10,321 diagnostics.
Both C builds matched Python on every code, severity and location; none were
new mode findings. In a separate positive control, two forbidden operations
were appended to each of three temporary copies of real decks. All three
validators reported all six injected operation spans. No original inputs
were changed. These are accuracy checks, not speed measurements.

The Python suite ran 913 tests with three optional skips. MSVC and GCC each
passed all five CTest targets. Source fingerprints: Python
`a66791a46e072127` (102 files), C `14174e4501735861` (47 files).
At that snapshot, label-order membership and duplicate orders in the same
extraction mode were not diagnosed. The label-order results above cover
both subsequent fixes.

## Guarded declarations and control names: 2026-12-02

The false conditional-layer diagnostic reported in the earlier connectivity
audit is fixed. The two implementations now share the same rules within
each parser for deciding which declarations and connections are available.
This includes forward local layers, earlier variables, reachable macro
signatures, and mutations confined to one branch. Strict validation still
rejects an unavailable layer, or a variable used before its declaration.

An independent enumeration of 32 configurations per deck checked 80
generated sets of guarded layer declarations. On 606 distinct focused
inputs, MSVC and GCC matched Python's trees and every diagnostic code,
severity, and source range: 808 diagnostics in normal validation and 771
in strict validation. A stress deck with 2,500 declarations under separate
switches and 2,500 matching nested uses produced exactly one finding at
an additional, deliberately unguarded use, in all three implementations.
These are correctness and scale checks, not a production speed benchmark.

All eight `#UNDEFINE` rows extracted from the compilation-control worked
fragments retained the expected target; one uses an implicit shell variable.
A separate line scan found 2,914 candidate rows across 64 of the 205
private files and checked 20 distinct simple targets. None of those
candidate rows used the shell form. No shell variables were read, and
these tests do not certify Calibre execution.

The full Python/MSVC parse comparison matched 205/205 trees, ordered
rule names, and parse diagnostic locations, including 898,198 complete
rule bodies and 1,559,148 source-aligned top-level statements. There
were 187 diagnostic-free files. Semantic validation was measured
separately: 179 files contained repeated preprocessor test names and a
candidate layer declaration. Twelve files spread across that size
distribution (42,582,441 bytes) were validated in strict mode without
includes or companion classification. Both native builds matched all
37,975 Python diagnostics by code, severity, line, column, and character
offsets; 30,212 belonged to the selected reference, order, macro, and
preprocessor checks. This is not a whole-corpus semantic comparison.

Python ran 903 tests with three optional corpus skips. Each native compiler
passed all five CTest targets, matching 3,103 public trees and strict
outcomes and round-tripping all 2,942 clean inputs. The CLI tests also
checked included-file locations on both builds. At the time of this run,
explicit GDSII examples combining mask-mode `SCONNECT` or `LABEL ORDER` with
`DRC INCREMENTAL CONNECT YES` still validated without a finding. The
incremental connectivity results above cover the subsequent fix. Tested source fingerprints:
Python `c56bdb0ee96e1d0e` (102 files), C
`0379859481b11a3d` (47 files); the calculation is described below.

## Connectivity and diagnostic locations: 2026-12-02

The Python/GCC full-tree audit matched **205/205 private inputs**: parse
diagnostic codes and positions, ordered rules, 898,198 complete rule bodies,
and 1,559,148 top-level statements aligned to the source. Independent
source checks covered 37,184 named connectivity statements, 8,879 inside
conditional branches. All 89,908 individual input and via locations matched
in both parsers. No recognized corpus row spanned lines; public multiline
and include tests cover that separate case. The audit also matched 615,404
layer declarations, 7,418 simple `OR EDGE` input pairs, and 62,305 ordinary
RDB input/destination pairs.

The final MSVC and GCC builds also emitted identical per-file statement
trees with spans, parse diagnostics, and exit statuses on all 205 inputs.
Of these, 187 parsed without diagnostics; 16 reported unevaluated Tcl and
two reported unterminated property blocks. Matching output on a diagnosed
input does not make that input valid.

Of the 205 files, 20 contained a candidate `SCONNECT` and yielded 389
parsed soft connections. Checking for the eight new topology diagnostic
codes yielded **no findings** in Python, MSVC, or GCC (include expansion
off). That is not a claim that the files pass
all semantic checks. Separately, all three implementations accepted 11
and rejected five of 16 connectivity example groups from the reference,
identifying the offending operands. Two illustrations needed the upstream
connections assumed by the text. The wider reference suite checks 68
standalone worked examples across 36 topics, including 19 required to
validate without diagnostics.

An independent depth-propagation check covered 64 generated networks.
Another check enumerated 32 configurations per deck for 96 generated
sets of conditional donors. On 351 distinct focused inputs both C builds
matched Python's trees and full diagnostic locations: 605 diagnostics
under normal validation and 573 under strict validation (strict parsing
can stop at an earlier syntax error). A 4,000-step chain and 512 pairs
of guarded connections validated cleanly in all three; adding one
inconsistent depth to the chain produced one error at the expected operand.
These are accuracy and scale checks, not comparative speed measurements
or a Calibre signoff run.

Python ran 893 tests with three optional corpus skips. Those three tests
also passed separately against one externally supplied, diagnostic-free
file with 959 top-level statements. Both native compilers passed all five
CTest targets, matched 2,968 public trees and strict outcomes, and
round-tripped all 2,807 clean inputs. The targeted comparison matched 687
document/connectivity diagnostic ranges. Tested source fingerprints: Python
`73dc4f2bf259ccbc` (101 files), C `34dfc82660837aaa` (45 files);
the calculation is described below.

Two accuracy issues were reproduced separately at the time of this run:
ordinary layer lookup could warn on a guaranteed declaration under a
repeated conditional test, and a mask-mode `SCONNECT` with
`DRC INCREMENTAL CONNECT YES` was not rejected. Neither was counted as
a passing conformance case. A case-insensitive multiline source scan
found the literal incremental setting in 121 corpus files and no file
containing both that setting and the word `SCONNECT`. This check did not
follow includes or evaluate macros.

## DEF backannotation: 2026-12-01

All three previously failing `DFM RDB DEF` worked fragments now parse
strictly. The four operations retain 7, 9, 9, and 9 mapping rows. The
reference test independently reads the row fields from the original
text and checks the output name, object type, and input name in order.
After supplying the rule and layer declarations assumed by the examples,
the first two fragments validate cleanly. The third uses `NETMODE`
where the syntax specifies `NEWNETMODE`; normal validation warns and
strict validation reports an error at that option. These fragments are
not included in the 64 standalone worked examples.

A generated deck with 512 input layers and 4,096 mapping rows preserved
every row and mask, validated cleanly, and formatted back to the same
tree in Python, MSVC, and GCC. A separate native stress case repeated the
same explicit via-stack prefix. Remembering each setting only once per
branch removed quadratic rescanning of identical entries. With 8,000
repetitions, median MSVC CLI wall time fell from 0.944 s to 0.067 s
(three runs per build, strict validation on stdin). This measures that
synthetic case only, not a production-deck speedup.

Separate Python/MSVC and Python/GCC audits each matched 205/205 private
input trees and parse diagnostic locations: 898,198 rule bodies and
1,559,148 source-aligned top-level statements. Both final native builds
also emitted identical per-file diagnostics: 187 clean files, 16 with
unevaluated Tcl, and two with an unterminated property block.
A case-insensitive multiline search found no direct `DFM RDB DEF` heads
in this corpus. It is a regression test, not independent evidence for
DEF syntax or Calibre execution.

Both native builds matched Python's exact parse trees and the diagnostic
codes, severities, and source ranges on 100 focused DEF inputs in normal
and strict validation. The Python suite ran 864 tests with three optional
skips. Both C compilers passed all five CTest targets. Each matched
2,611 public trees, strict parse outcomes, validation code/severity
multisets, and dialect profiles; all 2,466 clean inputs survived native
formatting and reparsing. Tested source fingerprints: Python
`bc99a49a4a736866` (100 files) and C `d2264ab307baab37` (44 files).

A separate connectivity probe found 25,435 one-line rows of the simple
unquoted form `[S]CONNECT layer1 layer2 BY via`. After deduplication,
all three parsers retained the expected soft/hard flag, two layers, and
via for all 1,941 distinct cases. This probe isolated the rows. It did
not check their original statement boundaries or multi-line connectivity.

## ASCII output templates: 2026-11-30

The previously failing `DFM RDB ASCII` worked example now parses, validates
without diagnostics, and round-trips in Python, MSVC, and GCC. Its three
specifications have one, one, and zero input layers; all three inline
templates retain their original bracketed text. Two additional reference
fragments exercise an external template's syntax and its referencing
clause. Neither parser reads the named format file or writes layout data.
The reference gate now covers 64 standalone examples in 34 topics, with
19 self-contained examples required to validate without diagnostics.

On 76 distinct focused inputs, both native builds matched Python's
normalized trees, strict outcomes, and diagnostic codes, severities, and
ranges in normal and strict validation. A separate check grew a template
from two lines to 20,000 (520,005 UTF-8 bytes). Both sizes produced 27 SVRF
tokens, eight AST nodes, and one template token. All three formatters
preserved and reparsed the larger template, including CRLF and Unicode.

The 205-file Python/MSVC comparison still matched every tree and parse
diagnostic location, including 898,198 rule bodies and 1,559,148 statements
aligned by source offset; 187 files parsed without diagnostics. A
case-insensitive multiline scan found no candidate ASCII RDB commands in
these files: the manual and synthetic cases, not the corpus totals, verify
the new grammar. MSVC and GCC also emitted identical per-file summaries on
all 205 files. At the time of this run, the three DEF output examples still failed strict parsing.

The Python suite ran 853 tests with three optional skips. Both C compilers
passed all five CTest targets, including 2,511 public tree, strict outcome,
and validation comparisons and 2,396 clean native format/reparse cases.
Tested source fingerprints: Python `42d6a210e3bdd947` (98 files) and C
`953572f0cde68d93` (40 files). No Calibre run or new speed measurement
is represented by these results.

## Results database accuracy: 2026-11-30

Python and C distinguish input layers from output destinations in ordinary,
CSG, GDS, and OASIS RDB operations. The pattern-match example that exposed
the earlier blind spot now reports the undeclared input at its own source
span, not at the filename. Five worked `DFM DEFAULTS` examples were checked
again with explicit declarations for the input layers they assume. Two
illustrate a single-layer `NODAL ALL` despite the multilayer restriction,
and two deliberately leave a rule with no default or explicit filename.
These are not counted as five clean standalone validations.

The full-tree audit matched **205/205 files**, covering 898,198 rule bodies
and 1,559,148 top-level statements aligned by source offset. Parse diagnostic
codes and locations matched for every file; 187 files were diagnostic-free.
Sixteen reported unevaluated Tcl and two an unterminated property block.
MSVC and GCC emitted identical statement spans and parse diagnostics on all 205.
Both parsers also matched the source on **62,305 ordinary RDB input and
destination pairs**, 615,404 layer declarations, and 7,418 simple `OR EDGE`
operand pairs. These source checks count only unambiguous token patterns.
Two tables select GDS or OASIS conditionally and then share their mappings.
Across them all **3,459 rows** matched the source layer, output number,
datatype, and source range in Python, MSVC, and GCC. Each formatter's output
reparsed to the same tree for both tables.

Strict validation was checked separately on five files chosen by size from
78 containing candidate RDB text. With includes and external classification
disabled, Python and both native builds matched all 39,573 diagnostics by
code, severity, range, and character offsets. This is not a claim that
the other files pass semantic validation.

The reference suite now covers 63 worked examples across 33 topics, with
18 self-contained examples required to validate cleanly. In a separate
coverage probe, both parsers rejected the reference's one `DFM RDB ASCII`
format-specification example and three `DFM RDB DEF` examples in strict
mode. These four are not included in the passing total.

The Python suite ran 845 tests with three optional skips. MSVC and GCC
each passed all five CTest targets. Both builds matched Python on 2,435
public syntax trees, strict outcomes, and diagnostic code/severity counts;
2,330 clean inputs survived formatting and reparsing. On 131 focused RDB
inputs they additionally matched diagnostic ranges in both normal and
strict validation. Tested source fingerprints: Python `a37c3b91ef8a3c94`
(97 files) and C `afdec23667826746` (40 files). No Calibre runs or new
timing measurements were made for this accuracy audit.

## Pattern matching accuracy: 2026-11-25

The full pattern-match example in the supplied reference now parses as five
match operations, each with one library macro call and its own output marker.
The two report examples produce one and two report directives, respectively,
inside rule checks. Both parsers preserve literal import filenames and
distinguish explicit layer mappings from implicit mappings. They neither
load pattern libraries nor execute the matching operation.

The Python suite ran 838 tests with three optional skips. Both parsers
matched on 60 worked examples from 30 reference topics; 23 self-contained
examples also validated without diagnostics. Three additional layer-map
fragments were checked inside declarations. The permanent marker matrix
covers 144 combinations of marker, option order, direct or macro library,
whitespace/comments, and grouping. Across 268 distinct pattern-family test
inputs, both native builds matched Python's recovery trees, strict outcomes,
and validation diagnostic codes, severities, and locations. MSVC and GCC
each passed all five CTest targets, including the public comparison on
2,302 inputs and native format/reparse on 2,210 clean inputs.

The real-deck regression run matched 205/205 normalized trees and parse
diagnostic locations, covering 898,198 rule bodies and 1,559,148 top-level
statements aligned by source offset. The independent checks matched 615,404
layer declarations and 7,418 simple `OR EDGE` operand pairs. MSVC and GCC
emitted identical statement spans and parse diagnostics on all 205 files;
187 parsed without diagnostics. A case-insensitive multiline text
scan found no candidate pattern-match, pattern-import, or pattern-map
commands in these samples; the new syntax is exercised by the reference
examples and generated cases, not demonstrated by the real-deck totals.

One separate gap is reproducible in both validators: an ordinary `DFM RDB`
can use an undeclared input layer without a warning. That command spelling
occurs in 78 sample files; these are candidates for future checks, not 78
confirmed errors. No Calibre execution or new timing measurement was made.
Tested source fingerprints: Python `7fd8515fb11a36ed` (94 files) and C
`212b00126e438eab` (37 files).

## Net selection accuracy: 2026-11-25

Both parsers now represent prefix and infix `NET` and `NOT NET` as one
operation with one layer followed by literal net names. A generated matrix
of 192 layouts checked bare, qualified, and grouped layers, case, wildcards,
quoted names, comments, and multiline inputs against the expected operands
and source slices. All 192 Python and native trees matched, and all 192
Python format/reparse checks passed. Both formatters also round-tripped a
10,000-name selection without losing name order or the next statement.

All 205 files produced identical normalized trees in Python and MSVC:
898,198 rule bodies and 1,559,148 top-level statements aligned by source
offset. The independent checks still matched 615,404 layer declarations
and 7,418 simple `OR EDGE` operand pairs. MSVC and GCC emitted identical
statement spans and parse diagnostics on all 205 files; 187 parsed without
diagnostics. Agreement is not proof that the source is a valid Calibre deck.

Among 205 real sample files, 19 contained candidate `NOT NET` text. Strict
validation of those 19 in isolation (no includes or external-name
classification) produced the same 17,260 diagnostics in Python and MSVC,
compared as multisets of code, severity, start/end line and column, and
character offsets. The previous two false layer references disappeared.
For 22 unambiguous selections with a simple layer and first net name,
both roles and spellings matched the source tokens; raw occurrences in
comments or opaque content are not counted as parsed operations. The
six-file size-stratified check from the previous run also matched in all
six files, including a comments-only input.

The Python suite ran 827 tests (three optional skips). The local reference
contributed 56 worked examples from 27 topics; 21 self-contained examples
also validated without diagnostics. MSVC and GCC each passed five CTest
targets, including 2,034 public AST, strict disposition, validation, and
profile comparisons and 1,972 clean format/reparse checks.

Tested source fingerprints: Python `6c496d663c77b8c1` (93 files) and C
`e3f31f3ad7ff6b0c` (35 files). These are parser and validator checks,
not a Calibre execution or a new timing benchmark.

## Compound operator accuracy: 2026-11-25

The Python and C parsers use the same multiword operator vocabulary. In
144 layout variants covering 20 expressions, splitting a keyword at a
word boundary (with blank lines and a comment) preserved its operands,
precedence, and the following statement, both inside and outside parentheses.
Separate tests check incomplete operations, assignments and rules named
`EDGE`, and cases such as `A NOT CUT EDGE` where `EDGE` is a layer.

Python and MSVC agreed on **205/205 complete normalized trees**,
**898,198/898,198 rule bodies**, and **1,559,148/1,559,148 top-level
statements** aligned by source offset. Both matched all 615,404 independently
identified layer declarations. Parse diagnostic codes and spans matched
on every file; 187 files were diagnostic-free. MSVC and GCC emitted
identical statement JSON including spans, and identical diagnostics, on all
205 files. The 18 files with diagnostics have the same limitations described below.

The public corpus command checked **7,418/7,418** simple `OR EDGE`
operand pairs in both parsers against their source positions and operand
order. A raw text search found one additional apparent operation inside
a block comment; correctly, neither parser nor the token-based check
counted it as an operation.

The Python suite ran 819 tests with three optional skips. Both MSVC and
GCC passed all five CTest targets: 1,999 public normalized trees, strict
outcomes, validation diagnostic multisets and dialect profiles matched;
1,939 clean inputs survived formatting and reparsing. The external reference
provided 53 worked examples in 25 topics, of which 21 also passed strict
semantic validation without diagnostics.

In a separate strict validation spot check on six real files, with includes
disabled, diagnostic codes and severities matched on five. The sixth
produced two extra undefined-reference errors in C on infix `NOT NET`.
Both parsers misclassified this compound in that revision; even when they agree,
that is not evidence of correct net-name handling. One file with no
statements also had different diagnostic locations. This check did not
run Calibre or exercise the whole corpus's semantic validation.

Tested source fingerprints using the method below: Python `fc4e3d06e5956f32`
(93 files); C `271909f533aeb56a` (35 files). No runtime speedup is claimed.

## Expression and directive accuracy: 2026-11-25

This accuracy run uses all 205 regular files in the sample root, including
16 outside the 189-file workload used below. Both C release builds parsed
all 205 and agreed on every summary field. There were 898,198 rule checks,
100,836 opaque protected blocks and 194 plaintext protected blocks; 187
files had no parse diagnostics. MSVC and GCC also emitted identical
per-statement JSON including spans, and identical parse diagnostics, on
every file. Only the record line endings were normalized for that comparison.

Python and MSVC matched on **205/205 complete trees** (excluding node
positions), **898,198/898,198 rule bodies**, and **1,559,148/1,559,148
top-level statements** aligned by start offset. Ordered rule names, wrapper
counts, and parse diagnostic codes and spans matched on every file. Both
parsers matched **615,404/615,404** independently recognized source layer
declarations. The 18 files with diagnostics comprised 16 with unevaluated
Tcl and two with unterminated property programs; a matching tree is not a
claim that these inputs are fully understood.

An independent source check found 184 inline `DFM FILL WRAP` statements
with quoted inputs and output names. Python and MSVC each retained the exact
input and output lists, including their order and spelling, on all 184.

The public Python suite ran 815 tests with three optional skips. All five
CTest targets passed under both MSVC and GCC. Each build matched Python on
1,798 public trees, strict outcomes, validation diagnostic multisets and
dialect profiles; all 1,745 clean inputs survived a native format/reparse.
The separately installed reference supplied 44 runnable examples from 21
topics. Both builds and Python agreed on their trees; 21 self-contained
examples also passed strict validation without diagnostics. The local manual,
sample files and identifying data are not included in this report.

Tested source fingerprints using the method below: Python `2422f881bf8945c3`
(92 files); C `addfe723c4f455b6` (34 files). No new timings were taken.

## Reference-dictionary accuracy: 2026-11-25

The recovery parser returned a tree for all 189 inputs. Python, MSVC and GCC
agreed on all six per-file summary fields: 171 files were diagnostic-free,
16 reported unevaluated TVF, and two reported an unterminated property program.
The total was 867,395 rule checks. No source files were excluded by extension.

On the same 15-file detailed sample used below, Python and native C agreed on
**15/15 complete ASTs** (excluding positions), **126,748/126,748 rule bodies**,
**245,989/245,989 source-aligned top-level statements**, ordered rule names,
and all parse diagnostic codes and spans. Both matched all 22,000 independently
identified layer declarations. The previous run matched 11/15 complete ASTs
and had 42 differing rule bodies. The detailed check is a sample, not a
claim that every AST in the 189-file workload was compared. MSVC and GCC
also emitted identical per-statement JSON with spans and identical diagnostics
on each of the 15 files, after normalizing the output record line endings.

The external-reference run exercised 23 SVRF inputs from worked examples in
ten dictionary topics; Python and C parsed all 23 strictly and returned
identical ASTs. Report output and SPICE netlists were not used as decks.
Only HTML nonbreaking spaces were converted to ordinary spaces. To reproduce,
set `SVRF_MANUAL_ROOT` to the extracted reference, `SVRF_NATIVE_EXE` to the
built executable, and run `python -B -m unittest tests.test_reference_examples`.
The inputs themselves are not distributed.

The Python suite ran 804 tests with three optional corpus skips. All four
CTest targets passed under both MSVC and GCC. Each native reference suite
matched 1,731 ASTs, strict outcomes, diagnostic code/severity sets and
dialect profiles, and round-tripped 1,682 clean inputs. Source fingerprints using the method below: Python
`9b1d75c6ce5d2542` (92 files); C `9558a3976a717487` (33 files).
These results do not measure runtime or prove full SVRF grammar or signoff
conformance.

## Earlier post-fix accuracy: 2026-11-25

Python, MSVC Release, and GCC Release returned a tree for all **189** inputs
and agreed per file on status, diagnostics, rule count, and all three
protected-block counts. **171** inputs had no parse diagnostics. The other
18 diagnostics are accounted for:

- **16** mixed TVF files each have one `parser.tvf.opaque_tcl` diagnostic.
  Their literal `tvf::VERBATIM` prefixes contribute **713** rule blocks.
  Tcl-dependent rules are not counted; strict parsing rejects the incomplete
  result. The wrapper source is preserved, not executed.
- **2** macros have a property program without a final `]`. Both parsers
  retain the macro and protected payloads and report
  `parser.property.unterminated`. The other two files whose diagnostic counts
  originally differed now parse without warnings. All four original mismatch
  files now have matching full ASTs and diagnostic spans.

The totals are **867,395** rule blocks, **100,359** opaque protected blocks,
**192** plaintext protected blocks, and no partial protected blocks. TVF
wrappers are not included in the protected-block totals. The full Python
file-to-summary check used the interpreter's default recursion limit.

On the same 15-file detailed sample as the baseline, all 15 now produce trees
and match on ordered rule names and diagnostic codes and spans. Full ASTs
(excluding spans) match on **11/15** files. Of the **245,989** source-aligned
top-level statements, **245,983** match exactly; the remaining six are five
conditional blocks and one TVF wrapper with differences in their bodies.
**126,706/126,748** rule blocks match exactly, and both implementations
matched all **22,000** declarations recognized by the independent source
check. MSVC and GCC emitted identical statement and diagnostic JSON on all
15 files, including spans, after normalizing output record line endings.
The 42 differing Python/C rule bodies are not counted as fixed. This
selected sample is not a conformance score or a population estimate.

With the external manual enabled, the Python suite ran **786** tests with
three external-corpus skips and no failures. Both C Release presets passed
all four CTest targets. On public inputs, each C build matched Python on
**939/939** ASTs and strict parse outcomes and round-tripped **908/908**
diagnostic-free cases. Using the fingerprint method below, the post-fix
sources were Python `d35972d20e442f90` (88 package files) and C
`8ac37c1b50d8ae02` (30 files).

The fixes were checked against the SVRF User's Reference topics on command
parsing, DFM Copy, Net Area Ratio, Pathchk, Touch Inside Edge, device
annotation and macros, and `tvf::VERBATIM`. The DFM DP entry delegates its
detailed syntax to a separate manual: grouped arguments are preserved in
source order, not semantically validated. TVF extraction also respects the
difference between a [Tcl braced word and a substituted argument](https://www.tcl-lang.org/man/tcl8.6/TclCmd/Tcl.htm);
the parser does not interpret substitutions. These checks did not execute
Calibre or remeasure runtime.

## Pre-fix timings: 2026-11-25

The full workload comprised **189 files, 806,676,738 bytes (769.31 MiB)**.
All three parsers returned a tree for the same 173 files, including 169 with
no parse diagnostics, and rejected the same 16. Times include the rejected
inputs; throughput counts supplied bytes even if a lexer stops early. The
repeat workload was nine files, 26,233,601 bytes (25.02 MiB).

| Implementation | Full corpus (s) | Full MiB/s | Speed vs. Python | Repeat median (s) | Repeat runs (s) |
| --- | ---: | ---: | ---: | ---: | --- |
| CPython 3.14.3 | 1,051.567 | 0.732 | 1.0x | 46.237 | 45.388, 46.237, 46.576 |
| C, MSVC Release | 23.233 | 33.113 | 45.3x | 0.940 | 0.943, 0.940, 0.939 |
| C, GCC Release | 23.217 | 33.135 | 45.3x | 1.003 | 1.003, 1.178, 0.999 |

These are end-to-end batch times, not individual-file latency. The native
builds differed by only 0.016 s on a single full pass; that is not evidence
that either compiler produces a faster parser.

## Pre-fix accuracy

The MSVC and GCC summaries matched on **189/189** files. Python and C agreed
on parse status and rule count on **189/189**, and on all six summary fields
on **185/189**. Each counted 866,682 rule blocks across the successful files.
Diagnostic counts differed on four files. Opaque protected-block counts
differed on two (Python: 100,351; C: 100,353). Both counted 192 plaintext
protected blocks and no partial blocks. Equal counts do not prove equal trees.

- All 16 rejected inputs were `#!tvf` wrappers. Python raised a lexer error
  for an unexpected character; C reported `lexer.unexpected_character`.
  These wrappers were not excluded from the benchmark. The failure does not
  establish that the SVRF embedded in them is invalid.
- Among the 173 successful inputs, Python emitted six diagnostics and C
  emitted 14. Both emitted two `parser.parse_error` diagnostics; the other
  difference was four versus 12 `parser.unrecognized_statement` diagnostics.
  Ordered rule names matched on all four affected inputs.

### Detailed comparison

An untimed check covered 15 real files: nine size quantiles including both
extremes, plus a comment-only template, an include-only fragment, a TVF wrapper,
and all four files with differing summaries (overlaps counted once). Both
parsers rejected the same wrapper; the other 14 produced trees.

| Python vs. C (MSVC), on the detailed sample | Exact matches |
| --- | ---: |
| Files with identical ordered rule names | 14 / 14 |
| Files with identical complete ASTs, excluding spans | 8 / 14 |
| Files with identical diagnostic codes and spans | 10 / 14 |
| Source-aligned top-level statements with identical ASTs | 245,951 / 245,988 |
| Rule blocks with identical ASTs | 126,627 / 126,703 |
| Recognizable source `LAYER` / `LAYER MAP` declarations matched by each parser | 22,000 / 22,000 |

The 37 differing top-level statements were 25 rule blocks, 10 conditional
blocks (`IfDef`), and two macro definitions (`DMacro`). Independently, MSVC
and GCC emitted identical statement JSON including spans for all 14 parsed
files, and identical diagnostic JSON on all 15 inputs after normalizing
record line endings. The sample was selected for coverage and includes known
disagreements: **8/14 is not an estimate of the full corpus's AST match rate**.
These comparisons establish where implementations agree, not Calibre conformance.

## Method

This is a warm-cache, single-worker file-to-summary benchmark on Windows x64.
It measures reading a file, parsing with recovery, walking the resulting tree,
and emitting counts. It does not measure semantic validation, include expansion,
formatting, Calibre execution, or a cold filesystem.

- Use all regular files in the selected directory, recursively, without filtering
  extensions or deduplicating files. Sort by relative path with `/` separators.
  Give all implementations the same ordered manifest.
- Use the standard Python file API, `parse_file_with_diagnostics`, then walk
  `Program.walk()`. Count rule blocks, diagnostics, and protected blocks by
  parse status. The equivalent C command is `svrfparse --summary --files-from -`.
- Warm the file cache by reading every input before each timed pass and check
  that its contents do not change. Measure wall time from process launch to
  exit, including startup, file I/O, tree disposal, and summary output. Exclude
  manifest creation, cache warming, result comparison, and deep accuracy checks.
- Run the full corpus once per implementation. For repeat timings, sort by byte
  size (breaking ties by manifest order) and pick the middle file from each of
  nine equal-count bands (zero-based index `floor((2j + 1) * N / 18)` for
  `j = 0..8`). Run that same batch three times per implementation,
  rotating the order: MSVC/GCC/Python, GCC/Python/MSVC, Python/MSVC/GCC.
  Throughput is input bytes divided by wall seconds and by 1,048,576.

## Build and tests

The 2026-11-25 run used CPython 3.14.3, the MSVC 14.51 x64 Release toolset
(`/O2`), and GCC 15.2.0 under MSYS (Release, `-O3`). CMake 4.3.2 built the
native executables. The Python and C working trees included parser changes on
top of commits `b4595f12b0ce` and `995303ad115c`, respectively; these are
baseline commits, not exact identifiers of the tested working trees.

Tested source fingerprints (abbreviated SHA-256): Python `6e9c27f6744cedaa`
for all 86 package `.py` and `.json` files; C `1f5df39ca04c9117` for all 30
files in `src`, `include`, `cli`, and the two top-level CMake files. To
recalculate, sort repository-relative paths by ordinal value and hash the
concatenated UTF-8 records `path + NUL + lowercase_hex_file_digest + LF`.
File digests use SHA-256 over UTF-8 text with CRLF normalized to LF.

The Python unit suite ran 767 tests with four skips and no failures. Both C
Release presets passed all four CTest targets, including the Python-reference
table and parser comparisons. The external corpus and local benchmark driver
are not distributed.
