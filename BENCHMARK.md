# Python and C verification and benchmarks

## Unified compiler: 2026-12-29

The current project contains a native C17 engine, a Python binding to that
engine and a separate Python reference parser. The binding is not a third
independent language implementation. Benchmarks for the previous split
repositories are preserved in the Git history.

### Reference inventory

A fresh local run of the complete manual audit compared the Python reference
with the MSVC and GCC builds. All 7,953 cases passed, without order-only
differences. The working corpus and the audit runner are not distributed.

| Evidence | Verified | Total |
| --- | ---: | ---: |
| Topics with checks beyond rejection of a bare command | 771 | 771 |
| Whole SVRF examples | 1,708 | 1,708 |
| Embedded SVRF fragments | 33 | 33 |
| All audited SVRF examples | 1,741 | 1,741 |
| Whole SVRF blocks out of **all** marked blocks | 1,708 | 2,112 |

The 1,741 primary checks comprise 995 clean examples as printed, 612 clean
examples with context, 91 exact diagnostic expectations as printed, and 43
exact diagnostic expectations with context. The 33 fragments do not turn
their enclosing scripts or reports into standalone decks. All 404 non-deck
controls were checked separately. Whole-block coverage is therefore **80.87%**.
Neither exact diagnostic matches nor inventory coverage establishes full
language support or equivalence to a signoff tool.

The public regression suite is independent of the private inventory. After
building, run `ctest --preset msvc -L smoke` or `ctest --preset gcc -L smoke`
for the core contracts and omit `-L smoke` for all registered suites.

### Real inputs

All 205 inputs were selected recursively without an extension filter. The
reference parser and the native-backed Python API produced 1,559,159
top-level statements in recovery mode, with matching per-file counts.
The two APIs and both CLIs agreed on ordered diagnostic codes and start/end
line and column positions. No process or parser exception interrupted the run.

The separate sample gate requires no diagnostics, a nonempty tree and at
least 20% recognized SVRF constructs at the top level. **185/205** met all
three conditions. The exceptions were 16 opaque Tcl inputs, two unterminated
property blocks, one unmatched preprocessor terminator and one input with
no statements. Identical recovery does not make those inputs clean.

For **strict semantic validation**, the 113 inputs of at most 1 MiB were
checked without includes or external classification. MSVC and GCC agreed on
all 5,484 diagnostics in emission order. The reference and native-backed
Python interfaces agreed on validity and on diagnostic code, severity and
half-open character offsets after stable errors-first ordering. The other
92 inputs are not counted in this strict validation comparison.

### Synthetic validation

Windows x64, CPython 3.14.3, MSVC 19.52 Release, one caller, no other test
suites running. The input is 94,900 UTF-8 bytes with LF line endings:

```python
source = "LAYER M 1\n" + "".join(
    f"R{i} {{ EXT M < 0.125 }}\n" for i in range(4000)
)
pos = source.index("0.125", source.index("R2000 ")) + 4
```

| Operation | Timed calls | Median (ms) | Min to max (ms) |
| --- | ---: | ---: | ---: |
| Python reference, full validation | 5 | 863.91 | 855.21 to 881.87 |
| Native-backed Python, full validation | 20 | 20.90 | 19.99 to 21.85 |
| Native session, one threshold edit | 20 | 0.0786 | 0.0696 to 0.1095 |
| Native session, identical input | 20 | 0.0450 | 0.0420 to 0.0838 |

The full passes alternated the digit at `pos` between `6` and `5`. The
reference call was `validate_svrf(text, strict=True, follow_includes=False,
classify_external=False)`; the native call was `svrf.validate(text)`.
After seeding `svrf.Session()` with `snapshot(source)`, the edit workload
called `apply_edit(pos, pos + 1, digit)` and reused 3,999 rules each time.
The identical-input workload called `snapshot(source)` and reused 4,000.
Each result was valid with no diagnostics.

Timing with `perf_counter_ns` includes the call and validity check, not
startup, input generation, initial seeding, AST traversal or releasing the
returned result. One reference and two native warm-up calls were excluded.
Garbage collection was forced before, not during the timing of, each
reference pass. These are warm in-memory timings for independent rules,
not CLI throughput or a prediction for arbitrary edits and decks.

In a separate retention check the input was `LAYER A 1` followed by 5,000
`R{i} { INT A > 1 }` rules, one statement per line. After seeding the
session, retaining 20 more identical snapshots increased Windows process
private bytes by 0.10 MiB. After releasing those snapshots, retaining 20
independent full validations increased private bytes by 117.57 MiB.
These are process memory deltas after collection, not peak RSS.
