# SVRFParser

Parse and statically validate Calibre Standard Verification Rule Format (SVRF) decks.
The C17 engine powers both the `svrfparse` command and the `svrf` Python API.
An independent [pure Python implementation](REFERENCE.md) provides a reference
for grammar, diagnostics and interoperability tests. Both live in this repository.

Use the parser to extract rule checks, inspect expressions, trace included
sources and diagnose unsupported or invalid input. It does not execute layout
checks, decrypt protected data, run Tcl or replace signoff verification.

## Build

Use CMake 3.21 or later from the repository root. Native code requires only the
C standard library. Default tests and the Python interfaces require Python 3.10+.

**Windows:** use an x64 Visual Studio developer shell with Ninja. Keep the
same console encoding for configuration and builds.

```powershell
chcp 65001
cmake --preset msvc
cmake --build --preset msvc --parallel
ctest --preset msvc -L smoke --parallel 3
```

**GCC:** use a Unix shell with GNU Make, or the MSYS2 MSYS shell on Windows.

```sh
cmake --preset gcc
cmake --build --preset gcc --parallel
ctest --preset gcc -L smoke --parallel 3
```

For just the library and CLI, configure with `-DBUILD_TESTING=OFF`. Add
`-DSVRF_SHARED=OFF` if you only need static linking and the CLI.
The [native guide](native/README.md) covers installation, CLI output formats,
the [public header](native/include/svrf.h), reader callbacks and ownership.

## Use the CLI

Run the executable in `build/<preset>/native/`. File extensions are irrelevant.
Parsing recovers by default. Use `--strict` to stop on syntax errors and
`--validate` to enable semantic checks. CLI validation follows includes unless
`--no-includes` is specified.

```sh
svrfparse --rules deck.15a
svrfparse --strict --validate --no-includes --diagnostics deck.13a
svrfparse --ast --spans deck
```

The CLI accepts individual filenames or a list via `--files-from -`.
For recursive directory processing, use the Python API below.

## Use Python

Run Python from this checkout, or put it on `PYTHONPATH`. The `svrf` package
uses standard-library `ctypes`. It looks under `build/{msvc,gcc,release}/native/`.
For an installed runtime or another build directory, set `SVRF_LIBRARY` to the
absolute path of the shared library. Use the MSVC DLL with Windows CPython,
not an MSYS runtime. Parsing calls the library in the Python process, not a
CLI subprocess. The binding checks the runtime layout before use. A missing
or incompatible runtime is an error; it never silently switches to
`svrf_parser`.

```python
import svrf

source = "LAYER M 1\nGap { EXT M < 0.20 }\nKeep { COPY M }\n"
doc = svrf.validate(source)
assert doc.valid
print([rule["name"] for rule in doc.rules])  # ['GAP', 'KEEP']
number = doc.nodes("NumberLiteral")[0]
print(number["value"], number.span.begin.line)  # 0.20 2
```

- `parse` and `parse_file` return syntax only: `doc.valid` is `None`.
  `validate` and `validate_file` also check semantics. Check `valid`, not just
  `status`: a completed parse can still have semantic errors.
- Python defaults to `strict=True` and does not follow includes. Use
  `strict=False` for recovery. For disk-backed includes, explicitly pass
  `follow_includes=True` and supply a filename or a run directory.
- `doc.root` is a read-only mapping of fields, or `None` on failure.
  `doc.nodes(kind)` builds one preorder index on first use. Nodes and arrays
  keep the underlying result alive. Numbers are `Decimal` values where
  representable, otherwise the spelling is returned.
- `doc.raw` preserves the original bytes. `doc.text` decodes UTF-8 with
  replacement. Node spans are half-open in the parsed, possibly expanded
  source. Byte and character offsets start at zero; lines and columns start
  at one. Use `node.origin` and `diagnostic.origin` for physical file positions.
- `doc.diagnostics` lists errors before warnings. `doc.emitted` preserves
  native emission order. Diagnostic messages, source text and origins can
  contain private data. Log only codes and locations when redaction matters.

### Files and includes

```python
import svrf

for path, result in svrf.validate_files("decks", workers=4):
    print(result.status.name, result.valid, result.diagnostic_count)
```

A single path, a directory, or an iterable of files is accepted. Directories
include hidden and extensionless files. Results are ordered and unreadable
inputs raise exceptions. No file is declared SVRF merely because it parsed.

For an editor or a service, use a case-sensitive virtual workspace. Includes
are relative to the same logical run directory. No missing source falls back
to disk. Invalidation follows actual reads, including nested and missing files.

```python
from svrf import Workspace

ws = Workspace({"root": "INCLUDE defs\nR { COPY M }\n", "defs": "LAYER M 1\n"})
assert ws.validate("root").valid
assert ws.dependencies("root") == {"root", "defs"}
assert ws.update("defs", "LAYER N 1\n") == {"root"}
assert not ws.validate("root").valid
```

Use `ws.affected_roots(paths)` to preview invalidation without changing files.
`ws.apply_changes({"defs": "LAYER M 2\n", "extra": "LAYER N 3\n"})` applies a
batch atomically; `None` deletes an existing file. Deleting a missing file
raises `KeyError` without applying the batch. A change invalidates both validation and analysis
results for affected roots. Previously returned documents remain usable.

### Definitions and rule impact

```python
import svrf

source = "LAYER M 1\nWire = COPY M\nGap { EXT Wire < 0.20 }\n"
doc = svrf.validate(source, analyze=True)
model = doc.semantics
metal, = model.find("m", kind="layer")
assert model.definitions_at(source.index("COPY M") + 5) == (metal,)
assert [rule.name for rule in model.affected_rules(metal)] == ["GAP"]
print([(ref.role, ref.status) for ref in model.uses(metal)])
```

`analyze=True` requests a native binding index during validation. It is also
available on `validate_file` and `Workspace.validate`. Without it, or when
parsing stops before semantic analysis, `doc.semantics` raises `ValueError`.
Keep the model for repeated queries. Its symbols belong to one document.
`definitions_at` uses zero-based character offsets in the expanded source,
or physical offsets with `filename=...`. An argument takes precedence over
the enclosing macro call. Conditional alternatives can return several symbols.

`dependencies` and `dependents` follow direct edges. `affected_rules` follows
reverse edges transitively, including recognized layer and scalar arguments
forwarded through macros. This is conservative over indexed references, not
a complete evaluation of every configuration or every string-valued field.
Use workspace read dependencies, not this graph, for cache invalidation.
`model.expand()` traces symbolic invocations and argument origins without
executing or rewriting the deck. Check `.diagnostics` and `.truncated` for
unsupported calls, cycles and limits (default depth 64, 10,000 calls).

### Editing a document

```python
from svrf import Session

session = Session()
source = "LAYER M 1\nGap { EXT M < 0.20 }\nKeep { COPY M }\n"
before = session.snapshot(source)
start = source.index("0.20")
after = session.apply_edit(start, start + 4, "0.25")
assert before.valid and after.valid and after.reused_rules == 1
assert "0.20" in before.rules[0].source
```

`apply_edit` takes Python character offsets into the latest UTF-8 document,
not byte positions. It rejects invalid UTF-8 instead of rewriting unrelated
bytes. Previously returned documents remain readable after edits or `clear()`.

Native reuse requires a clean isolated deck with simple integer `LAYER`
declarations followed by at least two independent single-operation rules
(`COPY`, `INT` or `EXT`). Repeating the same source reuses the full tree.
Changing several independent thresholds in one `snapshot` can share
unchanged rules when each threshold keeps its original byte width. Other
edits fall back to full validation. Input comparison and the top-level
statement list still scale with the input. The independent
[reference snapshots](REFERENCE.md#incremental-validation) support additional
edit shapes and materialization into a mutable Python tree.

## Scope and verification

- Readable SVRF in protected sections is parsed where possible. Opaque payloads
  are not decrypted. TVF extraction handles literal SVRF; dynamic Tcl is not
  executed. Incomplete extraction is diagnosed separately from syntax errors.
- Exact decimal grid checks apply to supported literal distances and precision
  ratios. Bounded arithmetic and computed expressions can fall back to floating
  point. Literal strictness is a validator policy, not a claim of simulator
  equivalence for arbitrarily long numbers.
- `doc.split_keywords()` is an opt-in audit of line breaks inside supported
  negated spatial binary operation heads. It does not change normal validity.
- `svrf_parser/` contains the independent parser, not test code. See
  [REFERENCE.md](REFERENCE.md) for the formatter, schema and validation rules,
  symbol manifests and reference-only sample utilities.

```sh
python -B -m unittest discover -s tests -t .
ctest --preset msvc --parallel 3
ctest --preset gcc --parallel 3
```

The `smoke` label selects the core API, CLI, grammar and parser contracts
available in a build. Omit the label for the complete suite.
Python discovery alone does not exercise every native test. Use the matching
CTest preset to run native contracts, generated-table checks and differential
tests. Suites requiring optional external inputs can skip; they are not evidence
of coverage without those inputs. See [benchmarks](BENCHMARK.md) for measurement
conditions and the distinction between parsing and validation.
