# SVRF Parser for C

[Project overview](../README.md) | [Python reference](../REFERENCE.md)

A standalone C17 library and command-line tool for parsing Calibre Standard Verification Rule Format (SVRF). Use it to extract rule names, export syntax trees, format decks, or check references and supported operation contracts. Only the C standard library is required at runtime. It does not execute layout checks, evaluate Tcl, provide a general macro processor, or decrypt data.

## Build and test

Run these commands from the **repository root**, not `native/`. The [Release presets](../CMakePresets.json) require CMake 3.21+ and a C17 compiler. The default test configuration also requires Python 3.10+ for comparisons with the [in-tree reference parser](../svrf_parser/). To configure without requiring Python, append `-DSVRF_REFERENCE_TESTS=OFF` to the configure command. Use `-DBUILD_TESTING=OFF` to omit tests altogether.

**MSVC:** use an x64 Native Tools Command Prompt or Developer PowerShell configured for x64, with `cl` and Ninja on `PATH`.

```bat
cmake --preset msvc
cmake --build --preset msvc
ctest --preset msvc --parallel 3
cmake --install build/msvc
```

Keep the same console encoding during configuration and builds. If `ninja -C build/msvc -t deps` reports zero headers for `dictionary.c.obj`, set `chcp 65001` before configuring in a fresh build directory and use that encoding for subsequent builds. Check for `command_guards.inc` and `operation_heads.inc` in the dependencies so changes to generated tables trigger a rebuild.

**GCC:** on Windows, use the MSYS2 **MSYS shell** with its own `cmake`, `gcc`, and GNU `make` on `PATH`. The preset uses Unix Makefiles and also works with that toolchain on Unix-like systems.

```sh
cmake --preset gcc
cmake --build --preset gcc --parallel
ctest --preset gcc --parallel 3
cmake --install build/gcc
```

Build products are in `build/<preset>/native/`. The CLI (`svrfparse`) links the static library (`svrfparser.lib` or `libsvrfparser.a`). The same C sources also build the shared `svrf_runtime` target by default. Set `-DSVRF_SHARED=OFF` at configure time to omit the shared runtime and its Python frontend test.

The optional install step stages the CLI, libraries and [public header](include/svrf.h) under `build/<preset>/package/`. On Windows the MSYS GCC executable requires `msys-2.0.dll`; use MSVC for native Windows hosts, including Windows Python. Do not distribute CMake caches or debug symbols.

For example, from PowerShell this prints `METAL.W.1` using the MSVC build:

```powershell
@'
LAYER METAL 10
METAL.W.1 { INTERNAL METAL < 0.1 }
'@ | .\build\msvc\native\svrfparse.exe --rules -
```

## Command line

Pass one or more files, regardless of extension. Use `-` for a deck on standard input or `--files-from LIST` for one filename per line (`--files-from -` reads the list from standard input). A list cannot contain `-` as a filename. Use `--` before filenames that start with a dash. Options apply to subsequent inputs; the last output mode selected before an input wins.

| Output | What it writes |
| --- | --- |
| `--ast` (default) | One JSON syntax tree per successfully parsed input. |
| `--statements` | One JSON object per top-level statement. With this or `--ast`, `--spans` includes node positions and a `field_spans` object for the ordered layer inputs and optional via of each `Connect`. |
| `--rules` | Rule check names in tree order, including nested checks. |
| `--summary` | One JSON object per input: status, diagnostic, rule, and protected-block counts. With validation, also includes `valid` and unresolved-symbol counts. |
| `--diagnostics` | A JSON array of diagnostics per input. Add `--origins` for source filenames and include stacks. |
| `--format` | Canonical SVRF, not a byte-for-byte rewrite of whitespace and comments. |
| `--profile` | Validates the input and prints its dialect and feature counts. |

Parsing alone never opens includes. It recovers where possible; `--strict` stops at syntax errors. Neither `--strict` nor `--diagnostics` turns on validation. Use `--validate` for include and semantic checks. `--profile`, `--practical`, `--manifest` and `--companion` also enable validation. For isolated file checks use `--validate --no-includes`; otherwise even `--format` can write the expanded deck when validation is enabled.

A successful parse status does not mean the deck passed validation: check `valid` in the validation summary. The process exits nonzero on failed input or validation, or invalid usage. Add `--fail-on-warnings` to fail on any diagnostic, even after tolerant recovery. Batch outputs are consecutive records, not one enclosing JSON array.

The executable accepts file paths, not directories. To try **every file recursively**, including hidden files and names such as `a.15a`, `b.13a`, or `deck`, enumerate the directory in the calling shell:

```powershell
Get-ChildItem -LiteralPath .\decks -File -Force -Recurse |
    ForEach-Object { $_.FullName } |
    .\build\msvc\native\svrfparse.exe --summary --files-from -
```

Use `--output NEWFILE` before inputs to create a binary output file; it will not overwrite an existing file. A deck on stdin uses the bytes supplied by the caller, and `--format` writes the same bytes to stdout as to an output file. On Microsoft CRT targets the CLI uses the [runtime's binary stream mode](https://learn.microsoft.com/en-us/cpp/c-runtime-library/reference/setmode?view=msvc-170) so CRLF and control bytes are not translated. A shell that decodes or re-encodes a file before piping it can still change those bytes. Trees, rules, diagnostics, and formatted decks can reveal input data even without `--origins`. Use `--summary` for counts without source text or filenames.

## Validation

Strict parsing rejects unknown preprocessor directives, unmatched `#ELSE`, `#ENDIF` or `#ENDCRYPT`, and a second `#ELSE` in one conditional. Tolerant parsing keeps an unknown extension as a `Directive` with a `parser.preprocessor.unknown` warning. An unexpected terminator produces a `parser.preprocessor.unexpected_terminator` warning and an `ErrorNode`; validation also reports `semantic.error_node`.

```text
svrfparse --validate --strict --run-directory decks --diagnostics decks/top.15a
svrfparse --validate --no-includes --summary deck
svrfparse --practical --manifest symbols.json --companion definitions.13a --summary top.15a
```

- Standalone `INCLUDE` and `#INCLUDE` expand **before parsing**. An include may supply just part of an expression or rule body. Relative paths resolve against `--run-directory` or the process working directory, not the including file's directory. For a deck on stdin, pass `--run-directory` to enable expansion.
- The standard C reader compares normalized paths, not filesystem identities. With an absolute entry filename, use an absolute `--run-directory` for relative includes. For hard links or symlink aliases, a custom `svrf_include_reader` can return the same identity for each path, including the normalized entry filename for a reference back to the root. Nonrecursive repeats are allowed.
- Both conditional branches are checked, not executed. Standalone includes inside ordinary block comments can expand; disable this with `--ignore-commented-includes`. Embedded filename-list arguments, Tcl code, and opaque or partially parsed protected payloads never trigger reads. Only statically extracted SVRF in a TVF wrapper can supply includes. Use `--no-includes` to skip expansion entirely.
- Validation checks scopes, conditional availability, declaration order, macro arity and recursion, and supported directive and operation contracts. For example, `RESOLUTION` needs positive integers, `CONNECT` accepts at most 32 layers, and `DFM DV ANALYZE` requires an input layer and an `RDB` filename. `--strict` also promotes selected semantic warnings.
- The validator uses the last reachable `#DEFINE` or `#UNDEFINE` for each control. Redefinition is allowed. When all paths agree on a presence or literal test, validation skips the unreachable arm; the AST and formatter retain both arms. If paths disagree or an external value is unknown, both arms remain possible.
- Standalone and expression macro calls are checked for writes, including nested calls resolved at the call site. A known write invalidates only the affected control; it does not assign a guessed value. Unknown includes, opaque bodies, unresolved calls, recursion and ambiguous parameter substitutions can invalidate earlier assumptions.
- `--validate` checks named hard and soft connection priorities separately from parsing. Hard connections establish priority zero; every soft lower must be one level below its upper. Equal-depth paths may converge. Cycles, unequal path depths, a lower used as a hard layer or soft contact, and reuse of a contact at different priorities are errors at the offending operand. For example, after `CONNECT TOP` and `SCONNECT TOP MID BY CUT`, `SCONNECT MID BASE BY CUT` fails at the second `CUT`, not at `MID`.
- In a closed set of statements, a declared layer still needs a hard or incoming soft connection to serve as an upper. A donor in both conditional arms suffices; a donor on only some branches warns (`--strict` treats it as an error). Exclusive arms are kept separate. Incompatible known priorities or roles under independently active switches also warn. Validation does not enumerate every preprocessor configuration, execute macros, infer absent connections through unknown input, or perform layout extraction.
- Symbol lookup and connectivity use the same conditional checks. A declaration under `#IFDEF FEATURE` is available inside a later test of that unchanged predicate, but not in its opposite branch. Local forward layers stay within their rule or macro; directly used variables still require an earlier declaration. Only reachable macro signatures are compared. Complete branch pairs can prove availability at any supported nesting depth. For differently nested alternatives, the extra coverage check handles up to six undecided predicates. More complex configurations can remain unproven.
- With `DRC INCREMENTAL CONNECT YES` and a known physical layout, `SCONNECT` and `LABEL ORDER` fail validation at the operation, regardless of statement order. Exclusive branches and explicit netlist or FullScale-only inputs do not conflict. Partial enablement, a fragment without a layout format, or competing `YES`/`NO` settings can produce a warning instead. `DRC INCREMENTAL CONNECT WARNING ENABLE` does not enable the mode. A closed deck warns when `DISCONNECT` has no effect, or when incremental connectivity is not established on every branch. An unresolved input is not proof that the setting is absent. `--strict` promotes these warnings. Validation does not simulate connectivity across zones.
- `LABEL ORDER` accepts multiline lists of numbers and quoted or qualified names. In a closed deck each operand must be an input or via of a `CONNECT` or `SCONNECT`. A declaration, an `ATTACH`, or a `LINK` net name is not enough. Only one order may apply in an extraction mode. A missing input is diagnosed at the operand and a guaranteed duplicate at the later statement. Mutually exclusive orders are valid; partial participation and possible duplicates are warnings.
- After `LAYER TOP 7`, `CONNECT 007` satisfies a label-order operand or soft upper named `TOP`. Decimal originals range from 0 to 1048575; the name `"007"` stays distinct, including after formatting. A one-input declaration can alias a name or a whole layer set, but the set is not interchangeable with one of its members.
- Priority checks follow forward and chained single-input aliases. A conflict is an error when the aliases are certain at the use, a warning when they conflict on only some branches, and absent when their branches are exclusive. Only conditions needed to resolve a contradiction are refined (at most 128 splits and depth 32 per connected group and use condition). The limit may leave conflicts undetected; it does not justify a definite error.
- After `First = COPY M` and `Second = M COPY`, the two names identify the same copied layer for connectivity. Replacing the latter with `Second = COPY First` keeps their connection sets separate. The checker follows simple named, quoted or numeric inputs and guarded definitions, not arbitrary geometric equivalences. Both syntaxes yield a `UnaryOp` with a located `operand`. A prefix operand can start on a later line; a missing operand does not consume the next definition.
- Extraction may not use both an original layer set and a simple member, or two unequal sets with a common member. For example, after `LAYER LEFT 1 2` and `LAYER RIGHT 2 3`, `CONNECT LEFT RIGHT` fails at `RIGHT`. Equal sets, disjoint sets and mutually exclusive uses are allowed. The check follows nested and forward declarations across `CONNECT`, `SCONNECT` (including vias), `ATTACH` and `LABEL ORDER`. A conflict on only some branches is a warning; unknown members are not assumed to overlap.
- For conditional set membership, validation considers up to 128 splits and a depth of 32 per operand and enclosing branch. Known members still count at the limit. An unresolved tail is not proof of equality or conflict.
- Without incremental DRC, an input or via of `CONNECT` or `SCONNECT` may not itself depend on connectivity (SVRF EXT4). After `X = NET M vdd` and `Y = COPY X`, `CONNECT A B BY Y` fails at `Y`; an applicable `DRC INCREMENTAL CONNECT YES` waives the restriction. The validator follows global geometry operands, not text, net names or scalar limits. Constrained topology with `BY NET`, nodal dimensional checks and neighbor connectivity filters are distinguished from ordinary geometry. A violation on only some reachable branches warns; unresolved input and bounded branch analysis can leave cases unproven.
- `ATTACH text_layer target_layer` accepts two layer operands across line breaks. The source must be original, not a derived layer or even a `COPY` of an original. The target may be derived. Its historical AST field `net` is the target **layer**, not a net name. In a closed deck that layer must be an input or via of `CONNECT` or `SCONNECT`; attachment alone does not establish participation.
- `LAYOUT SYSTEM` accepts a next-line format and an optional next-line quoted OpenAccess version.
- `#DEFINE $mixFlag ready` and `#UNDEFINE $mixFlag` use a case-sensitive environment name distinct from `$MIXFLAG` and the rule-file name `mixFlag`. In a value, `$` is literal, not a lookup. Simple literal comparisons ignore ASCII case, including quoted values with spaces. The validator does not read the host environment, run `#IFDEF_EXP` patterns or infer `CALIBRE_VERSION`.
- `--practical` groups repeated unresolved references and can use a JSON manifest to acknowledge known external names. Strict validation does not suppress them. A manifest can contain global names or per-file rules; its globs select **policies**, not input files. For example: `{"external_symbols":["TECH_NET"],"rules":[{"file_globs":["*.15a"],"scalar_parameters":["GRID_STEP"]}]}`.
- To classify unresolved references using sibling definitions, pass candidates explicitly with repeatable `--companion FILE`. Unlike the `svrf_parser` reference, the C library does not enumerate siblings. For an isolated comparison, pass `--validate --no-classify-external --no-includes`; the matching reference settings are `classify_external=False, follow_includes=False`. The native-backed `svrf.validate_file` already defaults to isolated validation, but also defaults to strict mode. Use `--strict` on the CLI to match it. Diagnostics and include stacks identify each physical file separately.

## Library API

Include [svrf.h](include/svrf.h) and link either `svrfparser` (static) or `svrf_runtime` (shared). Foreign bindings must check `svrf_abi_compatible` before passing structures. Supply `SVRF_ABI_VERSION` (2), then the binding's sizes for `svrf_options`, `svrf_validation_options`, `svrf_diagnostic` and `svrf_location`, in that order. Stop on a zero return. The [Python binding](../svrf/_ffi.py) does this at load time.

`svrf_parse` / `svrf_validate` take bytes and a length; `svrf_parse_file` / `svrf_validate_file` take a filename. Null options select defaults. Test the API status **and**, for validation, `svrf_valid`. A result can contain diagnostics after a failed call; always free it.

`svrf_options.max_nesting` bounds parser nesting; zero selects the default budget of 256. Exceeding it reports `parser.nesting_limit`. This counts parser nesting, not just the number of `#IFDEF` lines. The MSVC and GCC builds both match the expected validation diagnostics on the 200-level statement-conditional test.

```c
#include "svrf.h"

int main(int argc, char **argv) {
    svrf_validation_options options = {0};
    svrf_result *result = NULL;
    if (argc != 2) return 2;

    options.parser.strict = 1;
    options.skip_includes = 1;  /* Check this file without expanding includes. */
    svrf_status status = svrf_validate_file(argv[1], &options, &result);
    int ok = status == SVRF_OK && svrf_valid(result);
    if (!ok && result) svrf_write_diagnostics(stderr, result);
    svrf_free(result);
    return ok ? 0 : 1;
}
```

Inspect the tree with `svrf_root`, `svrf_field`, `svrf_count` and `svrf_at`. `svrf_text` returns a length-delimited string or number spelling. Treat all returned nodes, strings and diagnostics as read-only views borrowed from the result. `svrf_walk` visits nodes in preorder and can skip children or stop early.

For repeated lookups, call `svrf_index_create(result, &index)` once. On success, `svrf_index_get(index, "RuleCheckBlock", &nodes)` fills an `svrf_nodes` slice in preorder. A known kind with no matches returns true with `nodes.size == 0`; an unknown kind returns false. The index owns the `nodes.items` array, not the nodes. Call `svrf_index_free(index)` before `svrf_free(result)`.

Spans have zero-based byte and decoded-character offsets, an exclusive end, and one-based lines and columns. `svrf_source` returns the bytes of an aggregate span, `svrf_locate` maps it to its original file and include stack, and `svrf_input` returns the original, unexpanded input.

Use `svrf_value_span` on a node, a `Connect.layers` item, its `via_layer`, either `Attach` operand, or a `LABEL ORDER` argument (string or number). Values without a location return a zero span. This lets an editor point at the actual operand, even when an `INCLUDE` supplied it. If a range ends in a different inclusion than it starts in, its physical location covers only the first contributing fragment. File-wide validation diagnostics identify the root input; use `diagnostic.origin` for physical positions, not its aggregate `span`.

For in-memory validation, set a real `filename`, a `run_directory`, or a custom include `reader` to enable expansion. Applications can supply companion paths and a manifest via `svrf_validation_options`. Manifests loaded with `svrf_manifest_read` or `svrf_manifest_parse` remain caller-owned; release them with `svrf_manifest_free`.

Read individual diagnostics with `svrf_diagnostic_count` and `svrf_diagnostic_at`. Validation also exposes policy counts and resolved symbols through `svrf_policy` and `svrf_resolved_symbols`. Use `svrf_profile_size` for the number of distinct matched features, `svrf_feature_count` for one named feature, or `svrf_write_profile` for JSON.

### Binding index

Use `svrf_analyze` instead of `svrf_validate` when a caller needs symbol
navigation. Both use the same validator and options. Analysis is optional
and does not require a second parse.

```c
const char text[] = "LAYER M 1\nGap { EXT M < 0.20 }\n";
svrf_result *doc = NULL;
if (svrf_analyze(text, sizeof text - 1, NULL, &doc) == SVRF_OK) {
    const svrf_analysis *a = svrf_semantics(doc);
    if (a) printf("%zu symbols, %zu uses\n", a->symbol_count, a->reference_count);
}
svrf_free(doc);
```

`svrf_semantics` returns a borrowed view, or `NULL` if no index was built.
The result owns both arrays, all strings, and all target lists. Each target
is a zero-based index into this result's `symbols` array. Multiple targets
can represent guarded alternatives. An unresolved use may have no targets.
Use `svrf_value_span(ref->site)` even for a located scalar field, then
`svrf_locate` to obtain the physical source. The owner can be null for a
top-level use. The index records semantic lookups before external policy
filtering; it does not classify every token. Use diagnostics for validity.

### Split keywords

`svrf_split_keywords(result, out, capacity)` audits negated spatial `BinaryOp` heads in prefix or infix position. For example, `"X = A NOT\nOUTSIDE B"` yields one span covering `NOT\nOUTSIDE`, including the line break. A break before or after the phrase does not count. This is not a general multiline check: it excludes other node kinds such as `DRCOp`. It does not change diagnostics or validity, and there is no CLI switch. The native-backed Python equivalent is `Document.split_keywords()`.

Pass `NULL, 0` for the last two arguments to count. A non-null output buffer receives the first `capacity` matches (or fewer) in aggregate source order. The return value is the **total** count even if the buffer is short. A null result or missing root gives zero. Check for `SIZE_MAX` (from `<stdint.h>`) on failure before using the count. See [the interface test](tests/interface.c) for UTF-8 and CRLF examples.

### Incremental validation

`svrf_validate_incremental` validates an isolated buffer without include
expansion. Pass `NULL` for the previous result on the first call. Unlike
`svrf_validate`, this entry point takes parser options, not validation options.
Check the returned status and `svrf_valid` as usual.

```c
svrf_result *first = NULL, *second = NULL;
size_t reused = 0;
const char before[] = "LAYER M 1\nGap { EXT M < 0.20 }\nKeep { COPY M }\n";
const char after[]  = "LAYER M 1\nGap { EXT M < 0.25 }\nKeep { COPY M }\n";
if (svrf_validate_incremental(NULL, before, sizeof before - 1, NULL, &first, NULL) == SVRF_OK
        && svrf_valid(first)) {
    svrf_status status = svrf_validate_incremental(first, after, sizeof after - 1,
                                                   NULL, &second, &reused);
    if (status == SVRF_OK && svrf_valid(second)) printf("%zu\n", reused); /* 1 */
}
svrf_free(first);
svrf_free(second);
```

Pass the complete new buffer, not a patch. The previous result is borrowed
only during the call. Each result is an immutable snapshot: unchanged nodes
can share reference-counted storage, but edits never modify an older tree.
You can branch from a live snapshot and free results in any order. Keep the
result that supplied a view alive while using that view. **On builds with
`__STDC_NO_ATOMICS__`, serialize edits and releases across the entire family
of related results**, including sibling snapshots.

Reuse requires an incremental result with no diagnostics, unchanged parser
options, one or more leading `LAYER name integer` declarations and at least
two independent named rules. Each rule must contain just `COPY layer` or a
single-layer `EXT` or `INT` comparison with one numeric token. Several rules
may change in one call if only their thresholds change, each retains its byte
width, and at least one rule is unchanged. Unchanged blank lines, `//` and
block comments are allowed. The parser compares buffers, re-lexes and reparses
only the edited rules, then validates the batch against the declarations.
Other cases, including macros, conditionals, `@` annotations and edits that
produce diagnostics, fall back to full isolated validation. The optional
`reused_rules` output counts unchanged rules reused, zero on a full pass.
Identical eligible input retains the existing tree and reports all rules
reused. A distinct edit still copies the current input and statement vector
and visits the active edited-rule arenas. It does not retain previous versions
of the entire document.

Rules have their own layer scope. A `VARIABLE` inside a rule belongs to the
enclosing deck or macro and retains its conditional guards. A `DMACRO`
definition can shadow deck variables without exporting those local bindings.

## Syntax and limits

| Construct | What to expect in the tree |
| --- | --- |
| Rules and layers | Full rule names retain compact colon and numeric components. `LayerMap` stores exact `gds_num`/`type_num` selectors as integers and ranges as arrays of `Constraint` nodes. `internal_num` is the target layer; `target_texttype` is nullable. |
| Geometry and connectivity | `INTERNAL`, `EXTERNAL`, and `ENCLOSURE` normalize to `INT`, `EXT`, and `ENC`. `GROW`, `SHRINK`, and `EXPAND EDGE` can take their layer on the line after a directional distance. `WITH EDGE` supports a count before the second layer. `CONNECT` and `SCONNECT` preserve multiline lists of quoted and qualified layer names. Hard `CONNECT` accepts further inputs after the via; a duplicate `BY` is rejected. The external `SCONNECT LINK` name retains its case. |
| Devices and macros | `Device` distinguishes pins and swap lists from net, shape, text, signature, and template clauses. `#UNDEFINE` retires a definition on its branch. Macro calls remain in the AST; standalone calls also participate in trace and virtual-connection validation. `FMACRO` needs `#USING KEYWORD FMACRO`. |
| DFM and local SVRF | `DFM SPEC VIA` keeps one or two dimensions per clause and recovers from a missing dimension without consuming the next declaration. `DFM TRANSITION` supports the named-via and legacy enclosure/size forms. `LocalSvrf` keeps input names and `NODAL` flags, outputs, variable defaults, plain or comment-wrapped parsed bodies, and `CENTER`. Visible outer variables are available inside; unrelated outer layers and local results do not cross that boundary. |
| TVF, PERC, and protected text | `TVF FUNCTION` keeps its bracketed Tcl script. PERC procedure names retain case. `#ENCRYPT` and `#DECRYPT` preserve raw text and original positions. Operations inside a rule or macro use the enclosing grammar; `parse_status` distinguishes `plaintext`, `partial` and `opaque`. Ciphertext is not decrypted. |

If a protected macro conditional contains `INCLUDE` or `#INCLUDE`, context is checked for that occurrence, not cached as a property of the filename. This also applies when an earlier include opens the macro. The proof parser never calls the file reader; opaque or partial text cannot authorize a read.

`DFM COPY` input lists can span lines. Layers stay in `operands`; a conversion mode in `modifiers` owns its child `GeometryOption` nodes, including `REGION`'s numeric `SNAP BY`. `CELL LIST` retains the case of its literal name. Validation checks conflicting modes, arity, positive curve approximation values and known layer types. `EDGE`, `CENTERLINE` and `TIE` require derived error layers; a nested `CLUSTER` changes the latter two modes' output to a derived error layer instead of edges. Top-level `CLUSTER` converts edges to errors. Known mixed input types produce `semantic.dfm_copy.layer_kind` at the mismatched operand. A rejected conversion supplies no output type to downstream consumers.

`LAYOUT PATH LAYER` and `LAYOUT MULTIGON LAYER` store their three keywords, located names and quoted patterns in a `Directive`. `SKEW PATH ONLY` is a leading `GeometryOption`. A known designation survives aliases, simple copies and matching `SELECT` operations. For example, `Flat = DFM COPY Track REGION` produces ordinary polygons usable by `SIZE`; applying `SIZE` to the preserving source is diagnosed. Validation also checks `UID`, incompatible selectors, multiple preserving inputs without `REGION`, unmerged polygon inputs without `UNMERGED`, and multi-input copies of known singleton or net-indexed layers.

Both declarations conflict with cell flattening or pushing, cell or layer windows/exclusions, `LAYOUT MERGE ON INPUT YES`, and `SNAP OFFGRID YES`. Only path preservation conflicts with `LAYOUT WINDOW CLIP YES`. Validation marks the later statement and respects mutually exclusive preprocessor branches. The library does not read layout geometry, evaluate runtime conditions, or enforce every run-mode, input-exception and results-database restriction.

Input exception controls have a four-word head. `SEVERITY` binds the exception name, numeric level and optional `RDB` label separately. Validation checks the 84 documented exception names, their level ranges, which levels can report to an RDB, and whether a reachable global database exists. A name may be configured only once on the same preprocessor path. Output filenames and labels retain their case.

`DRC MAGNIFY RESULTS` and `DRC CHECK MAP` retain named options and numeric expressions. With path preservation, even equal directional factors (`X 2 Y 2` or `MAGX 2 MAGY 2`) conflict; a scalar factor does not. A rule name, filename, tag or AREF cell named `MAGX` is not a directional option. Maps writing to the same literal filename must agree on explicit precision and magnification; neither may override the global results file. Filenames are case-sensitive. Equivalent constant expressions agree, mutually exclusive preprocessor branches are not conflicts, and pipes or environment paths are not resolved. Global results destinations, library names and text options retain their original spelling.

An omitted `DRC CHECK MAP` filename selects the global destination. An omitted map format is OASIS only when the active global format is OASIS; otherwise it is GDSII. A global declaration with no format is ASCII. Each destination must have one format, and the same rule or group cannot be mapped there twice. Direct selector names are case-insensitive, but filenames are not. Validation distinguishes definite from conditional conflicts without expanding group patterns, environment paths or pipe commands. The effective format controls layer/datatype ranges and options such as `TEXTTAG`, `AUTOREF` and `PSEUDO SNAPREDUCE`.

Maps for one direct selector must agree on `MAXIMUM RESULTS` and `MAXIMUM VERTICES`, even across different files. Omitted counts inherit `DRC MAXIMUM RESULTS` (default 1000) and `DRC MAXIMUM VERTEX` (default 4096). Both global directives keep the count or `ALL` as a located argument; `ESTIMATE` is a separate flag on the results limit. Maps sharing a filename must agree on `PREFIX` and `APPEND`; omitted labels on any binary destination inherit the global defaults. A different file may override those defaults consistently. The validator compares case-sensitive literals and previously declared single-valued strings, without reading environment values.

Rule-check selections (`DRC`, `DFM` and `ERC` `SELECT CHECK` / `UNSELECT CHECK`) keep each rule or group name in a separate `StringLiteral`, including numeric, wildcard and colon-qualified names. DFM's `NODAL` and ERC's `ABORT LVS` / `SVDB [ONLY]` are option nodes rather than names. ERC options must precede the names on the primary statement line. The longer DRC `BY LAYER` and `IF EMPTY` heads take original layer names; only the former permits quoted layer wildcards. The parser records the selection; it does not run the checks or inspect layout data.

A `GROUP` names rule checks, not a layer. A group alone cannot supply an operand of `COPY`, `AND`, `CONNECT` or `SCONNECT`, including a `BY` contact. A real layer may share the name; only its declarations count when checking which conditional branches define it. Quoted layer names containing `*` or `?` match exact declarations in layer sets. A `LAYOUT RENAME TEXT` destination must resolve to a single original layer, not a set.

For these operations and `LAYOUT WINDOW LAYER`, an unquoted qualified name such as `Tech::Wire` with no known declaration is treated as potentially external, even in strict mode. A declaration confined to another rule or macro instead produces `semantic.reference.local_scope_only`. A visible layer declaration, including a forward declaration, takes precedence.

Derived layers may refer to later declarations. A reference that closes a direct or indirect cycle in a reachable configuration produces `semantic.assignment.cycle`, even without an extraction statement. Diagnostics point to the participating operands, not to unrelated users of those layers. Rule-local definitions stay in their own scope. The check follows typed layer operands, not scalar bounds or literal net names.

For standalone `CMACRO` and enabled `FMACRO` calls, assigning a formal parameter in the macro body defines the corresponding output layer in the caller's scope. Other derived layers are private to each invocation. The validator follows nested calls, checks actual layer inputs used by those assignments and reports cycles at the input arguments. A rule can shadow a global layer but cannot define the same derived layer twice on an active path.

```svrf
LAYER MetalA 1
DMACRO Relay SourcePin TargetPin {
  TmpWire = COPY SourcePin
  TargetPin = COPY TmpWire
}
CMACRO Relay MetalA WireA
CMACRO Relay WireA WireB
```

Here `WireA` and `WireB` are visible after the calls, but `TmpWire` is not. The source tree keeps both calls. For a standalone macro fragment with no top-level layer, variable or rule declarations, the validator leaves unresolved actual inputs open for the including deck. This does not suppress cycle checks. This is not general text expansion: dynamic names and opaque bodies are not evaluated. The validator reports `semantic.macro.layer_limit` when it stops expanding a large call graph.

For top-level calls, the connectivity checks follow these assignments through private intermediates and nested calls. A layer derived from `NET` cannot bypass extraction restrictions by passing through a macro. A macro output is not an original `ATTACH` source. Copies of the same input at the same depth can represent the same contact for `SCONNECT`; a copy is not equated with its input. Numbered input `4` and the name `"004"` are distinct. Unresolved calls and bodies containing other kinds of statements can leave connectivity uncertain.

At a line break, `INSIDE EDGE` and `OUTSIDE EDGE` with two layer inputs can start a separate operation. With just one input they can continue the preceding expression. For example, in a rule body the last line below is an output operation, not part of the definition of `Kept`:

```text
LAYER Metal 1
LAYER Mask 2
Check {
    Kept = Metal NOT Mask
    OUTSIDE EDGE Kept Mask
}
```

Within a map, AREF cell names and rectangle sizes must be unique, even when the two dimensions are swapped. Reusing a cell across maps requires the same output layer, datatype, ordered dimensions and substitute point lists. AUTOREF prefixes must agree for a shared output filename, including whether a prefix was explicit. Unknown environment values are not compared as if they were literals.

A two-point `SUBSTITUTE` rectangle must give its lower-left corner first. With three or more points, validation checks for a simple polygon: concave outlines and an explicit closing point are legal; proven crossings, backtracking and zero-area outlines are not. Unresolved coordinates or inconclusive numeric comparisons are not reported as errors.

`POLYGON` and `LAYOUT POLYGON` check coordinate pairs, rectangle order and provable outline errors using the same geometry checks. `LAYOUT POLYGON` also checks the vertex count and separates the layer, optional datatype and cell name. `TEXT x y` removes database text at a location; `TEXT name x y layer` adds or renames a label. `LAYOUT TEXT` keeps the label, coordinates, original layer, optional text type and cell name distinct. Labels and cell names preserve case. `TEXT PRINT MAXIMUM` checks the count and up to four `OVERFLOW` destinations. These checks do not open or modify the layout database.

Six output controls can be declared only once on an active preprocessor path: `ERC RESULTS DATABASE`, `ERC MAXIMUM RESULTS`, `ERC MAXIMUM VERTEX`, `LVS EXECUTE ERC`, and the DRC and ERC forms of `CELL NAME`. A duplicate is located at the later statement, even across expanded includes. Mutually exclusive declarations are allowed; partial overlap is a warning, promoted to an error in strict mode. Selection statements are repeatable.

DRC and ERC result counts allow zero; vertex limits start at four. Each accepts `ALL` instead of a count. The operation-specific `DRC MAXIMUM RESULTS NAR` also allows zero, but `LVS PATHCHK MAXIMUM RESULTS` requires a positive integer or `ALL`. Neither sets a global DRC check-map limit, and ERC settings do not change DRC limits. Both operation-specific directives store the full four-word head in `keywords`; the first argument is a numeric expression or a `GeometryOption` whose `kind` is `ALL`.

ERC database and DRC/ERC/DFM summary filenames retain case, spelling and source location. In a DFM summary, choose at most one of `REPLACE` or `APPEND`, followed optionally by `HIER`; `EXECUTED` is DRC-only. Read `CELL SPACE`, `XFORM` and `ALL` as separate options of `CELL NAME YES`. `NO` takes none. These checks do not execute circuit extraction.

`LVS REPORT MAXIMUM`, `PERC REPORT MAXIMUM` and `PERC REPORT PLACEMENT LIST MAXIMUM` each accept a positive integer expression or `ALL`, once per active preprocessor path. They can coexist: a PERC report maximum overrides the LVS setting in a PERC run, and its placement-list limit is separate. None restricts a DRC check map. The AST records only explicit settings. `LVS REPORT MAXIMUM/Keep` is a filename; `LVS REPORT MAXIMUM 5` is a count.

Validation follows the textual order of expanded `INCLUDE` statements. A conflicting setting is reported at the later occurrence, with its original file, range and include stack. A `PREFIX`, `APPEND`, `AREF` or `AUTOREF` name can use a variable declared earlier in the expansion, not one declared later in a different file.

The Python registry reads its directive option contracts from the packaged specification. Count minima, scope and `ESTIMATE` support are defined together for nine directives, then exported as a C table. The C source includes that table: Python is needed to regenerate or cross-check it, not to build the parser.

`LAYER` accepts original layer IDs from 0 through 1,048,575 and original layer names, including forward references and sets. Validation checks missing members, out-of-range or fractional IDs, undefined members, active duplicates and circular aliases. `LAYER MAP` accepts exact source IDs or Table 4 bounds on the source layer and datatype or texttype. Fields may wrap across lines. Mapped layers must be in 0..1048575; only `TEXTTYPE` accepts an optional output texttype (0..65535). Overlapping mappings are allowed.

`LVS REPORT WARNINGS` preserves the scope, warning types, counts, optional label limits and `CELL LIST` selector. Each `ReportWarningLimit` in `Directive.arguments` has `warning_type`, `maximum` and `max_labels`; an omitted type or label limit is null. Only `GLOBAL NAMES`, `OPENS`, `SHORTS` and an untyped group accept a label limit. Independent `HCELL ONLY` and `TOP ONLY` switches can coexist. A conditional conflict is distinguished from a definite duplicate. Quote `"WARNINGS"` to use the keyword itself as a plain `LVS REPORT` filename.

`LAYOUT PATH` exposes one `LayoutInputFile` per database. Its `path` preserves case and distinguishes a bare `TraceName` from a quoted `StringLiteral`; its `options` belong only to that file. Bare `STDIN` is an exclusive `GeometryOption`; quoted `"STDIN"` is a filename. `LAYOUT PRIMARY` likewise preserves case and requires quotes around an asterisk. `LAYOUT MAGNIFY` now always has two keywords: read `AUTO`, `PLACE`, `X` and `Y` from its arguments, not from a third keyword. Validation checks positive factors, per-file precision ratios, reachable `PLACE`/`MAG` and LEFDEF conflicts, and the quoted OpenAccess versions `22.43`, `22.50` and `22.60`. It does not open a layout database or determine the actual top cell.

`LAYOUT RENAME TEXT` stores each substitution as a `LayoutTextEdit` with `delimiter`, `search`, `replacement`, `flags` and a source range. The search must be nonempty; an empty replacement is allowed. A layer-only move uses `BY LAYER` followed by `TO`. `LAYOUT IGNORE TEXT` requires `CELL LIST`. Options such as `CELL LIST`, `BY LAYER`, `TO`, `DATABASE` and `RULES` are `GeometryOption` nodes with their own operands. Validation checks flag conflicts, repeated options, case-insensitive list references and whether `TO` names a single original layer. It does not compile regular expressions or modify a layout database.

`LAYOUT IGNORE LAYER` accepts names and wildcard patterns, with an optional leading `INVERSE`. `LAYOUT RENAME CELL` preserves both cell names and the optional input filename. Validation checks for mixed ignore modes, duplicate source cells, a wildcard primary with `LAYOUT RENAME ALL YES`, and a primary still using the old name after an unqualified cell rename. These checks account for conditional branches.

`LAYOUT PATH2`, `LAYOUT PRIMARY2` and `LAYOUT SYSTEM2` describe a second input database. When one is present, the other two are required on the same active preprocessor paths; the order does not matter. The optional `LAYOUT BUMP2` also requires all three. Each `PATH2` entry owns its filename and options just as in `PATH`, but bare `STDIN` here is a filename. `PRIMARY2` preserves the top cell's spelling. `SYSTEM2` keeps the format and optional quoted OpenAccess version in `arguments`. It accepts GDS variants, OASIS, AUTO, LEFDEF, OA/OPENACCESS and MFG, not primary-only netlist formats. Each database uses its own format: LEFDEF needs at least two filenames, which may come from separate declarations. No filename extension is used to infer an input's role.

`LAYOUT PLACEMENT MULTIPLE` may occur once per active configuration. It cannot coexist with global `LAYOUT MAGNIFY` or with per-file `MAG` (including `MAG AUTO`) in either database. Per-file `MAGX` or `MAGY` alone does not conflict. Placement, global `BUMP2`, `LAYOUT PATH WIDTH MULTIPLE` and `LAYOUT PATH EXTENSION MULTIPLE` take one positive integer constant. Arithmetic on constants is accepted, but an SVRF `VARIABLE` is not a constant here. In contrast, per-file `BUMP` can be negative.

`LAYOUT PATH WIDTH MULTIPLE` and `LAYOUT PATH EXTENSION MULTIPLE` have four keywords and a single located expression (`NumberLiteral` for a literal). Each may occur once per active configuration. Explicit `PATH_WIDTH_MULTIPLE` and `PATH_EXTENSION_MULTIPLE` severities require their respective declarations; `PLACEMENT_MULTIPLE` severity alone does not require a declaration. These checks do not inspect records in a layout database.

`SOURCE PRIMARY` takes zero or one top-cell name. An omitted name leaves `arguments` empty. Otherwise all three top-cell directives retain the original spelling and range: an unquoted name is a `TraceName`, a quoted name a `StringLiteral`. For example, after `VARIABLE Pick "Two Words"`, `SOURCE PRIMARY Pick` accepts the single string, but `LAYOUT PRIMARY Pick` and `LAYOUT PRIMARY2 Pick` reject its whitespace. `LAYOUT PRIMARY "Pick"` names the literal cell; it does not substitute the variable. A prior numeric or multi-value variable is invalid for all three. Unbound bare names remain cell names, and the validator does not read the shell to guess an `ENVIRONMENT` value. Findings point to the use, respect include order and macro scope, and distinguish a possible conflict from a definite one.

A declared `SOURCE SYSTEM` requires a `SOURCE PATH` and may appear only once in a given preprocessor configuration. SPICE accepts multiple filenames on one or more statements; CNET accepts one database directory. Quoted and unquoted source filenames retain their original case and source ranges. Validation does not open the netlist or expand environment variables in its name.

`VIRTUAL CONNECT NAME` and `VIRTUAL CONNECT BOX NAME` preserve unquoted net spelling in `TraceName` and quoted names in `StringLiteral`. A name such as `Rail:2` is one field. Selectors are ordered `GeometryOption` nodes with source spans. `PORTS ONLY` must be last and cannot accompany `CELL`, `CELL LIST` or `OPEN`. Validation checks cell selectors against active `DEPTH ALL` and `LVS CELL LIST` settings, even if the providers come later. It also checks known string-variable types, the `YES [UNSATISFIED]` versus `NO` report modes, and positive report limits. These checks do not simulate connectivity or inspect physical hcells.

`VIRTUAL CONNECT REPORT` exposes `YES`, `NO` and `UNSATISFIED` as ordered option arguments rather than extra directive keywords. `LVS CELL LIST` exposes side qualifiers first, then the list name and members. The validator reports the same concrete cell spelling in two active lists, including lists introduced by standalone macro calls. It does not match wildcard patterns against a layout.

`LVS REPORT PINSWAPPED` keeps each device element and optional model together in a `DeviceSelector` (`component_type`, `component_subtype`). Unquoted names are `TraceName` nodes; quoted names are `StringLiteral` nodes. `ORIGINAL SUBTYPE` requires an explicit `CCI`, `QUERY` or `XDB` option on an active `MASK SVDB DIRECTORY`. Match the full `MASK SVDB DIRECTORY` keyword sequence, not a generic `MASK` directive: the first argument is a case-preserving `StringLiteral` path, followed by `GeometryOption` flags or preprocessor branches. A directory named `QUERY` alone does not qualify. Conditional database options retain their branches; mutually exclusive options on separate branches do not conflict. The parsers do not run LVS or create a database.

In a partial deck, an explicit declaration is checked as written; a known incompatible `LAYOUT SYSTEM` suppresses preservation-dependent type findings. Write `LAYOUT PATH "LAYER"` when the input filename is literally `LAYER`.

A `NET AREA RATIO` operation can own conditional `ACCUMULATE` and `RDB` fragments, represented by `IfDef` and `OperationClause`. Grouped `DFM DP` arguments retain their source order without specialized option validation. Device macros can contain `DeviceAuxLayers`, property programs, and conditional `PropertyDeclaration` nodes. `PATHCHK` accepts an optional layer and selection options such as `PORTS ALSO`.

In device macros, consecutive or nested conditional `[PROPERTY` headers can share one program and closing `]`. Only open headers receive the shared statements. An already closed empty program stays empty. Each header retains its own source range; the shared assignments retain their original locations.

In `DFM FILL WRAP A B OUTPUT "First" "Second"`, the inputs stay in `operands`; `OUTPUT` and its quoted names stay in `modifiers` in source order. A standalone `OUTPUT` directive on the next line remains independent.

`DRC TOLERANCE FACTOR`, `FACTOR NOT` and `FACTOR NAR` store one located numeric expression. The first two require positive values; NAR accepts zero but excludes one. Each factor setting may occur once per active configuration. Mutually exclusive alternatives are allowed. A list-valued variable cannot stand for a scalar tolerance; unknown values are not assumed to be zero.

`DFM ASSERT` checks statically known numbers, layer types and scope. For a direct `CMACRO` call with a single unconditional, assertion-only definition and matching arity, `DFM ASSERT LAYERS` checks named layer arguments in the calling scope, including `NODAL` connectivity. `DFM ASSERT NUMBER` checks numeric arguments using the caller's scalar values, including integer and grid restrictions. A compact expression such as `Width-5` is one argument; `Width -5` is two. This does not expand arbitrary macro bodies.

Numeric assertions also bind parameters inside expressions. For example, `DMACRO CheckQ N { DFM ASSERT NUMBER [POSITIVE] (N - 4) }` followed by `CMACRO CheckQ 2` reports `semantic.dfm_assert.number` at `2`. A quoted string is not a numeric actual, and a signed number is not a layer name. Evaluation uses known values only.

`DFM PUZZLE ANALYZE` accepts a `TOLERANCE` list with either three rows of three distances in `WINDOWS` or the count form, such as `WINDOWS(4::0.1 DEFAULT::0.2)`. In the count form, `CENTER` reserves one position and `CORNERS` reserves four. The count must be a positive integer no larger than the number of remaining positions out of nine.

`PEX EXCEPTION SEVERITY` can downgrade or suppress a required-layer mapping diagnostic when its level is known in that branch.

Integer-only fields check the original decimal spelling, including its exponent. For example, `10e-1` is exactly one, but `1.00000000000000001` is not a valid layer number or severity and cannot downgrade a missing PEX mapping. This distinction applies to literal warning limits, mask IDs, grid offsets, line-wrap counts and selected DFM, LVS, PEX and PERC settings. Real-valued fields and arithmetic expressions retain their normal numeric evaluation.

VIA, VERTEX, WITH NEIGHBOR and WITH EDGE compare literal count bounds exactly when floating-point rounding would make them equal. For example, `> 9007199254740992 <= 9007199254740993` is not an empty interval.

For `PEX NETLIST`, `3DIC`, file selectors and report commands, an operation following a completed field keeps its layer inputs. For example, `PEX NETLIST Out DSPF LAYOUTNAMES 7 AREA < 2` ends the output request before `7`. Quoted keywords and compact path components are not treated as independent options.

`DFM SPEC FILL` resolves named stack outputs separately from shape names. Statically known stacks are checked for numbering, group limits, quoted shape names and bounded outputs. A known pattern without named outputs rejects an explicit output selector; dynamic declarations remain unresolved. The observed `DFM SPEC FILL GUIDE "name"` extension requires a quoted name to distinguish it from a specification named `GUIDE`. This is sample-based compatibility, not a claim of documented syntax.

A `#!tvf` file produces a `TvfScript` node containing the original `content` and a `body` of SVRF statements from consecutive, literal, top-level `tvf::VERBATIM { ... }` commands. Parsing stops at the first command that requires Tcl evaluation, even if later text resembles SVRF. The wrapper's `parse_status` is `literal`, `partial`, or `opaque`; a partial result carries a diagnostic, is rejected by `--strict`, and does not pass validation. The formatter preserves the wrapper source. No Tcl or macros are executed.

The compiled dictionary covers 760 distinct primary commands from 771 of 829 reference topics. It distinguishes operations from similarly named specifications, such as `DFM PATTERN MATCH` versus `DFM PATTERN MATCH REPORT`. Validation checks 335 literal forms across 162 closed-choice commands and uses documented minimum positional counts for 224 more. Other operations and directives can have specialized validators. A dictionary entry alone is not full grammar support; the 58 topics without a local usage line do not supply detailed option grammars.

Cell hierarchy specifications (`PUSH CELL`, `EXPAND CELL [TEXT]`, and `FLATTEN [INSIDE] CELL`) preserve literal name and variable spelling. Validation checks wildcard quoting and the position of `LVS_SUPPLY`. These specifications do not replace the geometric operations used in layer expressions. `SVRF PROPERTY` also retains both case-sensitive names instead of expanding an identifier as a keyword abbreviation.

With the in-tree Python suite, a local reference and `SVRF_NATIVE_EXE`, the inventory selects **1,621 of 2,112 whole examples (76.8%) from 668 of 714 example-bearing topics (93.6%)**. It includes 1,522 curated blocks from 595 topics, 107 closed-choice blocks and 20 positional blocks, with 28 overlaps counted only once. Of the curated blocks, 886 must also validate as written. The intentional case-sensitivity conflict is checked for its exact error. The remaining 46 topics (3 operations and 43 specifications) have no selected whole example. Another 115 topics have no marked example: 57 have a local usage line and 58 do not. These are evidence counts, not counts of unsupported commands.

For the other 46 topics with marked examples, tests supply one standalone case per topic based on the documented syntax. Of the 79 original blocks in these topics, 52 are reports, netlists or scripts that must not validate as standalone SVRF. Neither the constructed cases nor the negative tests increase whole-example coverage.

`RESOLUTION` accepts one or two positive integer grid steps. A fractional literal that rounds to an integer in floating point still fails validation. `LAYER RESOLUTION` requires original layer names before the steps. Validation reports overlapping grid settings, including repeated names within a list, without treating mutually exclusive branches as duplicates. `EXCLUDE` distinguishes cell names from original layer references. `FLAG` keeps warning limits and list options separate from the mode.

`UNIT CAP` and `UNIT RES` expand only in unit declarations. Named scales are `GeometryOption` nodes and numeric scales are `NumberLiteral` nodes. `DRC MAGNIFY DENSITY` and `DRC MAGNIFY NAR` accept scalar expressions. `DRC NAR RDB` keeps the file prefix and report options separate. `ERC TVF` checks the function reference and the CCI prerequisite without executing Tcl.

`ERC TVF` and `DFM YS AUTOSTART` check procedure names case-sensitively when a `TVF FUNCTION` contains only literal, zero-argument `proc` declarations with empty bodies or simple literal returns. A leading `::` denotes the global namespace. Conditional declarations are checked in their active branches. Dynamic Tcl, substitutions, and other unsupported bodies keep the limited-support warning; the parser does not infer missing procedures from them.

Numeric `UNIT INDUCTANCE` scales must equal one of `1e-18`, `1e-15`, `1e-12`, `1e-9`, `1e-6`, `1e-3` or `1` as written. For example, `10e-4` is valid, but a decimal that merely rounds to a permitted scale is not. Simple variable aliases preserve fractional grid steps and the side of the boundary at one for `PEX DENSITY` and `DFM ANALYZE`. General arithmetic still uses floating point.

In `DFM SPEC FILL`, a top-level `WINDOW` or `GWINDOW` and its immediately following `STEP` take one or two dimensions each. Known dimensions must be positive. A step cannot exceed the corresponding dimension, and a regular window must span a whole number of steps on both axes. For example, `WINDOW 6 8 STEP 2 4` passes, while `WINDOW 6 7 STEP 2` fails on the second axis. These checks do not apply to a fill primitive's own `STEP`.

`DRC PRIORITIZE CHECK` and `DRC TERMINATE EXECUTIVE CHECK` preserve check name spelling. `ERC PATH ALSO` and `ERC PATHCHK` keep the conditions and flags separate. `LAYOUT MERGE ON INPUT` distinguishes a switch from a layer list. `LAYOUT TOP LAYER` checks each layer reference. `DRC HYPER CONNECT` and `PERC NETLIST` detect repeated settings in overlapping branches. An annotated layout netlist also requires device annotation and property declarations.

`PEX CAPACITANCE PARAMETERS` checks positive limits on calibrated layers. `PEX GATE FRINGE SINGLE` checks polygon layers against device seeds, physical mappings and connectivity. External calibration tables are not read. `PEX REDUCE PARALLEL MOS` preserves the original property program and its structured `property_block`. `PEX REPORT COUPLING CAPACITANCE` separates the filename, count, split flag, threshold and naming mode. The count must be an integer from 0 to 2,000,000,000 when known.

`LVS DEVICE TYPE`, `LVS MAP DEVICE`, `LVS FILTER` and `LVS FILTER UNUSED OPTION` retain device selectors, pin mappings, filter conditions and options as located fields. `LVS PROPERTY INITIALIZE` keeps both the original bracketed program and a structured `property_block`. `HCELL` checks conflicting mappings across branches. `LVS DB CONNECTIVITY LAYER` rejects known non-polygon layers.

`LVS CONFIGURE UNUSED FILTER` retains device selectors and subtypes. `LVS APPLY UNUSED FILTER` checks the filter and cell list across conditional branches, including forward references. `LVS EXCLUDE HCELL` respects quoted wildcard patterns when testing conflicting mappings. `LVS FLATTEN INSIDE CELL` accepts a side selection before `YES` or after it, as shown in the manual examples. `LVS HCELL REPORT` separates the filename, grouping and expansion threshold.

An incomplete `DRC`, `ERC`, `LAYOUT`, `SOURCE`, `PERC` or `UNIT` command does not take the first word of a following definition or operation. For example, `DRC RECON ADD CHECK::P = COPY 37` reports the missing keyword on `DRC RECON ADD` and keeps `CHECK::P` as an assignment. A complete command still takes priority. Dedicated readers such as DRC count limits and PERC LDL pad mappings can report syntax errors at the conflicting word instead. Qualified layer operands may wrap on either side of `:` or `::`. `LVS NETLIST` requires a recognized subcommand, not free-form report text. A closed option or filename does not consume the layer of a following postfix measurement such as `M1 AREA > 1`.

`DRC RECON ADD CHECK` and `DRC RECON REMOVE CHECK` distinguish the seven predefined check sets from ordinary check names. The formatter preserves this distinction: `RECON_MP` selects a set, while `"RECON_MP"` names a check.

A complete `LVS SPICE` command takes precedence over a shorter prefix. For example, `LVS SPICE STRICT WL YES` is valid. In `LVS SPICE STRICT YES LAYER M 7`, validation flags the incomplete command and the parser retains `LAYER M 7` as a separate declaration. An assignment or rule name can also reuse a final keyword, including a qualified name split over lines. Unknown extensions are not added to the command dictionary.

`PERC PATTERN PATH` preserves filename case and does not open the file. Only one global path can be active at a time. When `LVS COMPARE CASE` enables name or type sensitivity, pattern matching requires both `LAYOUT CASE YES` and `SOURCE CASE YES` in that configuration. A per-load `PATTERN` override is separate. Settings inside a local `DFM SPEC SVRF` body are validated independently.

`PERC LOAD` distinguishes qualified names such as `INIT::Pins` from clause keywords. Explicit selectors are case-sensitive and must not repeat in the same active selection. Distinct `PERC GROUP` entries can share procedures. Validation uses the expanded members when checking `SELECTTYPE INFO`, including forward group declarations and conditional selections. It does not verify that the Tcl procedures exist or execute them.

`LVS POWER NAME`, `LVS GROUND NAME` and `LVS SPICE MULTIPLIER NAME` store names as located `TraceName` or `StringLiteral` nodes rather than plain strings. Supply checks account for name comparison settings and statically known string variables. `LVS SOFTCHK` accepts an optional side and an independent `ALL` flag. The validator checks lower-layer participation in `SCONNECT` and distinguishes polygon inputs from known edge or error layers. `LVS SOFTCHK MAXIMUM RESULTS` accepts `ALL` or a positive integer limit.

`DEVICE` checks pin layer references separately from pin labels. Diagnostics for unresolved seed, pin, auxiliary, text and signature layers point to the individual operand. The serialized device fields are unchanged.

`LVS BLACK BOX PORT` distinguishes a qualified layer such as `DEPTH::Via` from the longer `DEPTH` command. Device seed layers, short controls and SPICE cell and parameter selections retain their operands. `PERC GROUP`, report options and waivers check combinations across conditional branches.

`CAPACITANCE ORDER` retains the conductor sequence as located layer names. In the documented `CAPACITANCE INTRINSIC` and `CAPACITANCE CROSSOVER` forms, the trailing `INSIDE OF` option owns the shielding layers. Checks cover named references, known non-polygon inputs, repeated conductors, explicit `CONNECT BY` vias, overlapping order declarations and shield positions when all required ranks are known. A guarded `DISCONNECT` separates stacks only where incremental connectivity and the disconnect both apply. These are static checks; they do not infer physical stack membership, simulate connectivity or compute capacitance.

`LAYOUT PLACE CELL` requires an integer reflection flag of 0 or 1. `PERC LDL LAYOUT REDUCE TOP LAYERS` distinguishes numeric original-layer IDs from quoted names. `LVS BLACK BOX PORT` checks for both datatype and texttype mappings when text and geometry share the same mapped target.

`LVS RECOGNIZE GATES` retains the mode, ordered flags and optional cell list. Its longer `TOLERANCE` form separates device subtypes from numeric tolerances. `LVS ISOLATE SHORTS` checks grouping and text filters. `LVS SHORT EQUIVALENT NODES` checks scoped settings and prerequisites for `MATRIX`.

`PEX EXTRACT INCLUDE` and `EXCLUDE` preserve selection options and net names. Splitting `PEX EXTRACT` and `INCLUDE` over lines does not trigger a file read. For literal inductance requests, `?` in an inclusion pattern matches zero or more characters of the final net name, never a hierarchy separator. A recursive selector can match that name at any depth. The validator does not infer a mapping between layout and source names.

`PEX XACT LEFDEF` keeps net selectors as names, not layer references. `PEX REPORT` distinguishes paths and report options from the legacy `DISTRIBUTED NONE` and `LUMPED NONE` switches. `PEX NETLIST POSTPROCESS` preserves a bracketed command as text. The parser neither executes it nor follows `INCLUDE` tokens inside it.

`DFM SPEC CONTOUR` accepts polygon or property inputs and named outputs. `DFM CONTOUR "Plan" Band` refers to output `Band` of specification `Plan`, not to two layers. Validation distinguishes missing specifications from missing outputs and checks conditional availability. Fill optimizer and space-group clauses retain separate layer, numeric and option fields.

`LAYOUT CONVERT CIRCLE` and `LAYOUT CONVERT MULTIGON SAMPLE` check numeric limits. Grating and photonics layer lists distinguish original layers from quoted patterns. PEX directives keep netlist options, fieldsolver settings, corner variations, via mappings, scaling and reduction thresholds as separate fields. Validation distinguishes layer references and numeric variables from filenames and literal labels.

`PEX DENSITY`, `PEX FRACTURE` and `PEX INDUCTANCE` accept selectors after layer or net names. For example, `PEX DENSITY OUTSIDE::Metal ACTUAL YES` refers to a qualified layer, not the `PEX DENSITY OUTSIDE` command. Resistance parameters support continued `RSH` and `TRIM_VIAS` clauses.

PERC current-density constraints preserve bracketed programs both inline and in a `DMACRO` referenced by `CMACRO`. The parser does not execute Tcl. In `DFM SPEC FILL`, quoted `STEP`, `DISPLACE` and `OFFSET` values after `INSIDE OF PROPLAYER` name polygon properties. The property layer itself must resolve; window steps still use scalar inputs.

`SVRF MESSAGE`, `SVRF ERROR`, `SVRF VERSION`, `SVRF DBDIFF OPTIONS`, `SVRF FDI OPTIONS`, `PEX REPORT FS3` and the `LVS WRITE [INJECTED] SOURCE NETLIST` and `LVS WRITE [INJECTED] LAYOUT NETLIST` forms require one quoted argument. Validation checks version syntax, not the installed Calibre version. The parser preserves alternate spellings such as `LVS ERC SELECT DEVICE`, `LVS SI SELECT CONNECTS`, `LAYOUT DUMMY LAYER` and `LAYOUT ALLOW DUPLICATE CELLS`.

`DFM OR`, `DFM EMPTY`, `DFM EXPAND ENCLOSURE`, `DFM EXTEND`, `DFM RECTANGLES`, `DFM STAMP`, `DFM REMOVE EDGE`, `DFM FILTER` and `DFM CELLBOUNDARY` have operation-specific parsing. `DFM PATTERN` handles `MEASURE`, `ANALYZE`, `CAPTURE`, `CLASSIFY`, `CLUSTER`, `EXPORT`, `FILTER` and `SMOOTH`. Tests distinguish layer inputs, property names, file names and constraints by their source ranges. The parser does not compute geometry or perform pattern classification.

For DFM operations, the parser distinguishes a wrapped qualified name from the start of the next statement. Validation checks original layer numbers for `DFM OR EDGE`, polygon inputs and numeric bounds for `DFM RECTANGLES`, and the polygon layer supplied to `DFM TRANSFORM CLUSTER`. Formatting preserves required parentheses around option-like scalar names in `DFM SEGMENT`.

`DFM OR EDGE` is distinct from `DFM OR EDGE::layer`. Both parsers keep layer references, numeric operands and options separate for `DFM SEGMENT`, `STRIPE`, `JOGCLEAN`, `TRANSFORM`, `DENSITY`, `GCA` and `CLASSIFY`. Shape operations include `DFM CIRCLE GENERATE`, circle, stadium and teardrop analysis, and `DFM CREATE LAYER POLYGONS`. Static checks cover known layer kinds, vertex counts, segment lengths, distribution modes, classification tolerances and density window dimensions.

`DFM SPEC EXTEND` supports single-layer, two-color and gap forms with named references. `LAYOUT NET LIST` retains the order and spelling of patterns. Validation checks for duplicate definitions, unresolved references and cycles on reachable conditional branches.

`PEX NETLIST` output requests and `PEX NETLIST 3DIC` keep filenames and options in order, including the original case of unquoted paths. The base output form also accepts the `LUMPED` and `DISTRIBUTED` prefixes found in older decks. Validation checks pin separators against the output format and rejects incompatible location and naming options. It warns about ignored or conflicting options such as `TOTEM` with `LAYERMAP`. `PEX BA MAPFILE`, `PEX CMP MODE` and `LAYOUT PLACE CELL` use the full directive head and located arguments.

The full directive name is part of the AST for these output controls. Code that inspected the first positional argument of `PEX NETLIST` or `PEX REPORT` should match the full keyword instead. Names, quoted strings, options and scalar expressions retain their source positions.

- `PEX NETLIST`: `CAPACITANCE UNIT`, `LINEWRAP`, `NODE PREFIX`, `CONNECTION SECTION`, `UPPERCASE`, `GLOBAL NETS`, `GROUNDLAYER`, `MOSFET PROPERTY` and `VIA DEVICE`. `LINEWRAP` accepts `NO` or a finite integer of at least 80. Global nets must be selected by `PEX EXTRACT EXCLUDE`.
- `PEX REPORT`: `SHORTS`, `OPENS`, `NETSUMMARY` and `POINT2POINT`. Quoted report filenames are distinct from option keywords.

Validation checks 61 additional settings, including 43 LVS settings, for repeated declarations. Only well-formed declarations count. Mutually exclusive preprocessor branches may set the same option. A possible duplicate is a warning in tolerant mode and an error in strict mode. A definite duplicate is always an error.

Formatting preserves grouped `PREC` expressions in `LAYOUT PATH` and `LAYOUT PATH2`. Numeric fields in DFM polygon operations reject nested layer operations even inside arithmetic expressions.

The three precision directives accept a positive number or two positive integers. In the two-argument form the **second** number is divided by the **first**. Each setting may appear once per active configuration. `PRECISION` sets the measurement grid, `LAYOUT PRECISION` checks the expected input precision, and `DRC RESULTS DATABASE PRECISION` applies to results. Known numeric variables are checked, including the second operand on a new line. A named environment input to `PRECISION` can set the grid. Unresolved values and disagreeing branches do not establish a scale for grid checks.

`LAYOUT WINDOW` and `LAYOUT WINDEL` accept signed coordinate pairs across lines. Each operand has its own source range. Two pairs specify an ordered rectangle; longer lists must form a simple polygon when their coordinates are known. The separate `CELL`, `LAYER` and `CLIP` forms are unchanged.

`LVS COMPARE CASE STRICT YES` with `LVS COMPARE CASE YES` requires both `SOURCE CASE YES` and `LAYOUT CASE YES`. Enforcement by itself does not enable case-sensitive comparison. For incremental connectivity, the next `CONNECT` block after `DISCONNECT` resets the prior connections. Validation checks for a `NET AREA` input that loses connectivity without a reconnection.

The parser joins consecutive static `tvf::VERBATIM` bodies with a newline before tokenizing them. Block comments, protected regions, TVF functions and bracketed LITHO or PEX payloads can span these boundaries. Diagnostics still point into the original script. Text inside a comment or an opaque function cannot introduce an active include. Parsing and include discovery stop at dynamic Tcl without executing it.

Standalone include operands preserve quoted whitespace and braced variable names. An embedded include used as a statement argument stays embedded even across a line break. A closing `#ENDCRYPT` preserves a following declaration or delimiter on the same line.

`PRECISION 0.125` is a valid single scale, but `PRECISION 1.00000000000000001 3` is not a valid integer ratio. This distinction survives formatting and simple variable references:

```svrf
VARIABLE Scale 1.00000000000000001
VARIABLE Alias Scale
PRECISION Alias 3
```

The ratio is invalid even though the floating-point value of `Alias` is `1`. Precision ratios and integer count checks retain this information through aliases and unary signs. A reference is not rejected for rounding if reachable definitions disagree or its value is unknown. Arithmetic expressions still use floating-point evaluation. A standalone arithmetic expression can continue after a line break without consuming the next assignment, directive or rule.

For `HOLES`, `DONUT`, `NOT DONUT`, `AREA` and `NOT AREA` layer selections, inspect a single `DRCOp`: `operands[0]` is the polygon layer and `constraints` contains the area or integer hole-count comparisons. Code that previously inspected a unary or outer comparison node should read those fields instead. `HOLES` puts `INNER`, `EMPTY` and `SINGULAR ALSO` in `modifiers`; `PRECISE` is a child of `SINGULAR ALSO`. Use `svrf_value_span` on individual options and bounds. The validator checks known input and value types, precise-mode conflicts, and merge state; it does not compute geometry. Scalar `AREA()` in a formula remains distinct.

`STAMP A BY B` is a `BinaryOp`: read the input and connectivity-supplying layer from `left` and `right`. Only an explicit `ABUT ALSO` adds a `ConstrainedExpr`; its `expr` retains that binary operation and its `modifiers` contains the option. Both inputs must be original layers or layer sets, or derived polygons. Known edge and error inputs are rejected; physical connectivity is not inferred.

`TEXT LAYER`, `PORT LAYER TEXT`, `PORT LAYER POLYGON`, `PORT LAYER MERGED POLYGON` and `DRC MAP TEXT LAYER` use the full command as `Directive.keywords`. The layer list in `arguments` now consists of located names, quoted strings or layer numbers rather than untyped words. A list can continue across lines. In `DRC MAP TEXT LAYER Labels IGNORE 7 8`, the last argument is a `GeometryOption` named `IGNORE` with its own layer list. `IGNORE` can also appear without a preceding list. A known derived layer is invalid in either list.

`TEXT DEPTH`, `PORT DEPTH`, `DRC MAP TEXT DEPTH` and `LVS BLACK BOX PORT DEPTH` keep `PRIMARY` or `ALL` in `keywords`. A numeric depth is a single expression in `arguments`. Validation checks known depths for non-negative integer values, without assuming a value for an environment variable or an unbound macro parameter. These settings describe selection; the parser does not extract layout text or construct ports.

`DFM SPACE [Via] Metal < 2 BY EXT COUNT == 0 BY LAYER Metal` selects edges from `Via`. The brackets survive formatting as an `EdgeDirectedLayer`. `DRCOp.constraints` holds only the distance bounds. `COUNT` has its own bounds and `BY LAYER` selects one of the two inputs. Both constraints must have an upper bound. Without brackets, output is an error layer by default or polygons with `REGION`. `RECTANGLE_FILTER` requires a single input, `BY INT`, one axis and `REGION`.

`DFM FILL Plan First COLOR Red COMPRESS "Cell_"` stores the specification and output names in `operands`, using `TraceName` for bare names and `StringLiteral` for quoted names. Read `COLOR`, compression options, `ENVELOPE` and `BLOCKOUT` from ordered `GeometryOption` modifiers. Only `BLOCKOUT` takes a polygon input. Validation checks static specification visibility, explicit output names in a single unambiguous definition, option combinations and positive integral versions. Dynamic macro names and conditional output lists are not guessed. The parser does not generate fill or verify that a database writer includes every hierarchy layer.

`RECTANGLES` has three or four numeric operands: two positive lengths and one or two positive spacings. Its `GeometryOption` modifiers own the offset values, four window coordinates or single polygon restriction, and the optional `MAINTAIN SPACING` flag. A negative coordinate needs parentheses. The parser does not perform filling.

`DFM PROPERTY SINGLETON` takes one or more secondary layers; repeated `INSIDE OF` windows are allowed, while `CORNER` requires one input. Property names, formulas, bounds and tolerance retain their own spans. A known singleton or net-indexed output has no physical geometry to measure when used as a secondary; `COUNT` and property access remain available. Unresolved conditional provenance is not presumed to be virtual.

`DFM PROPERTY NET` has no primary layer or clustering options. Its operands are input layers; its modifiers are zero or more `DfmPropertyDefinition` nodes. Their case-sensitive labels, formulas, comparison bounds and absolute tolerances retain separate source spans. `DfmFormulaChoice` keeps both arms of a conditional supplying a complete formula value, including nested choices. It does not expand arbitrary token fragments or run connectivity. A known net-indexed input has no measurable geometry, even in first position; `NIPROPERTY` requires net-indexed input when its origin is known.

`LAYOUT WINDOW LAYER` and `LAYOUT WINDEL LAYER` expose ordered original-layer or layer-set arguments on a three-keyword directive. Raw numeric IDs and quoted names are distinct. Strict validation reports out-of-range original IDs and derived layers, without simulating the window.

`DRAWN ACUTE`, `DRAWN ANGLED`, `DRAWN OFFGRID` and `DRAWN SKEW` each produce a `DRCOp` with empty `operands`, `constraints` and `modifiers`, including when written as a standalone statement. A protected block of these complete checks is plaintext; a known check beside an unrelated, unrecognized line does not certify the block. These operations return a derived error layer. Ordinary `COPY` cannot copy that layer; `DFM COPY (DRAWN SKEW) EDGE` can convert it. The library validates syntax and known layer kinds, not layout geometry.

`DFM DIRECTION` takes one polygon or edge in `operands[0]` and yields derived edges. Read the direction, optional `EXTEND BY` and compatibility flag `INPLACE` from `modifiers`, each with its own `svrf_value_span`. Only the seven axis-aligned directions accept an extension. A quoted extension argument is a case-sensitive `DfmPropertyLabel`, not a scalar or layer reference; a numeric extension may be negative.

`VERTEX` and `PERIMETER` (including `PERIM`) use the same single-input `DRCOp` layout. Vertex-count constraints require nonnegative integers; a perimeter is a nonnegative real in user units. Each requires at least one comparison and preserves the input's merge state. For `VERTEX <= 8 Wire`, the comparison precedes the input in the file, but is still in `constraints` with its own `svrf_value_span`. `PERIMETER(Wire)` in a property or ratio formula remains a scalar call.

`PATH LENGTH` and `NOT PATH LENGTH` return a `DRCOp` with one derived input, length comparisons in `constraints`, and any angle comparisons in the `arguments` of the `ANGULAR TOLERANCE` modifier. Each comparison span includes its value. The positive operation requires derived edges without the angle option; the negative form also admits derived polygons. Both permit derived polygons when the angle option is present. The parser validates fields and known types; it does not measure paths.

`LENGTH` and `NOT LENGTH` return a `DRCOp` with a single input and at least one length comparison. Unlike path selection they accept original layers or layer sets. Clients that previously inspected a constrained unary operation should read `operands[0]` and `constraints`; `svrf_value_span` on a comparison covers its operator and value. Formula calls to `LENGTH()` do not become layer operations. The `DRC TOLERANCE LENGTH`, `DRC TOLERANCE COINCIDENT EDGE` and `DRC TOLERANCE WITH EDGE` directives have their entire primary in `keywords` and a single numeric expression in `arguments`. A known length tolerance angle is limited to 0 through 180 degrees; the other two tolerances are nonnegative distances.

The validator folds finite, known numeric expressions without changing their ASTs: `DRC TOLERANCE LENGTH ABS(-181)` reports the offending expression rather than passing as an unknown value. All 12 ordinary math functions are recognized; `MIN` and `MAX` require two comma-separated arguments. The numeric unary `op` is `!` rather than the layer operator `NOT`: `!` tests for zero, `~` for a nonpositive value, and `^ % * /` group left to right at the same precedence. Variable facts follow source order, conditional branches and macro scope. Unknown external values and other formula languages are not treated as ordinary constants. Only standard C math facilities are required. A finite nonzero magnitude that overflows or underflows to zero is not used to prove a bound.

`Wire NOT WITH NEIGHBOR Gate == 1 SPACE <= Gap` is one `DRCOp`, not a unary negation. Read the one or two ordered polygon inputs from `operands` and the count comparisons from `constraints`. The required `SPACE` geometry option owns a separate list of distance comparisons. A `CENTERS` option owns its output and alignment; only the positive form accepts `TIE` (error output) or `REGION` (polygon output). Each comparison and option has a `svrf_value_span`. Known types and numeric limits are checked, but actual neighbors and net membership are not computed.

`WITH WIDTH` and `NOT WITH WIDTH` are distinct `DRCOp` constructors. Both store a single polygon input in `operands` and ordered numeric bounds in `constraints`, regardless of keyword position. For `Wire NOT WITH WIDTH <= Hi > Lo`, the first bound is `<=`, the second is `>`; `svrf_value_span` locates each bound as well as its value. A missing input or constraint is a parse error. Validation checks known input types and numeric limits, not layout geometry.

`EXTENTS` has one input in `operands` and at most one `GeometryOption` in `modifiers`. Read the optional marker size from the `CENTERS` arguments, or the restriction layer from the sole argument of `INSIDE OF LAYER`. `SQUARES` takes no argument. `svrf_value_span` locates both the complete option and an individual argument. Validation distinguishes scalar and layer references, rejects known edge or error layers in either layer position, and treats the output as merged in subsequent property merges. No layout geometry is evaluated.

`GROW` and `SHRINK` have one input and at least one directional `BY` clause. For `X = (GROW A TOP BY 2) SHRINK LEFT BY 1`, the outer operation owns the inner operation as its input. Direction names and distances remain ordered in `modifiers`; `svrf_value_span` also locates the original direction and `SEQUENTIAL` flag. Known negative distances are valid only for sequential growth, which requires a polygon rather than a derived edge. Unknown values are not guessed.

For single-path specifications such as `PERC SUMMARY REPORT`, `LVS REPORT`, and `LAYOUT TEXT FILE`, the directive's `keywords` array contains the entire command. The first item in `arguments` is the case-preserving filename; use `svrf_value_span()` on that item to locate the original spelling. Neither parsing nor validation expands pathname variables or opens the named file. `INCLUDE` retains its separate resolution rules.

Ordinary `OFFGRID` keeps the input layer and one or two numeric expressions in `operands`. Read the restriction layer and its optional coordinate mode from the `INSIDE OF LAYER` modifier; each `OFFSET` owns its coordinate pair, its directional displacement, or both. Formatting keeps `3 (-1)` distinct from the single subtraction `3 -1`. Validation reports the negative resolution at its own span, checks referenced layers and diagnoses incompatible options for known input types; no layout geometry is executed.

`OFFGRID DIRECTIONAL` stores the input and enclosing layers in `operands`. Each direction row owns its initial distance, step and optional `FACE` or `NOFACE`. A single header followed by a conditional of complete rows keeps the `IfDef` or `IfDefExp` in its ordered `modifiers`, including nested alternatives and any rows after `#ENDIF`. A block that also contains independent statements stays in the enclosing statement list.

When two alternative operation headers share following rows, `GridDirectionChoice` retains each header in its own branch and stores the shared fields once in `rows`. Validation checks repeated directions only when the fields can occur together. A direction on only some paths is a warning (an error in strict mode); none on any reachable path is an error. Distance, precision and output-layer checks use the conditions of the field or reference when known. Neither parser evaluates geometry.

`DFM DATABASE` keeps the literal output directory and all bracketed metadata in one `Directive`. A `DatabaseSelection` retains its selectors and any `LAD` qualifier. Repeated `DatabaseAnnotation` nodes preserve order, case, and empty quoted values across line breaks. Validation checks selector conflicts without opening or writing the database directory.

`DFM ANALYZE` keeps only the input layers in `DRCOp.operands`. The bracketed statistic is an `AnalyzeFormula` in the ordered modifiers; its expression and trailing constraints stay together after formatting. Window, boundary, cell and report options remain separate, and omitted defaults are not inserted. Validation checks known measurement layer types, capture dimensions, incompatible partitions and named result cell lists. It does not compute geometry or read or write report files.

`DFM PITCH` stores the design and region layers in `DRCOp.operands`. `MINWIDTH` and `MINSPACE` each own a scalar expression; `HORIZONTAL` or `VERTICAL` is a flag, not a layer. All three fields are required and can span lines. Use the `GeometryOption` nodes in `modifiers` for their source ranges. Validation rejects inputs already known to be edge or error layers. It does not inspect region merging or compute pitch properties.

`DFM WRAP` keeps the anchor layer and wrap count in `operands`. Mode, dimensions, optional keep-out layer, and corner and conflict settings are ordered `GeometryOption` nodes. `1D` and `2D` hold the direction; `ANCHOR_EDGES` holds both edge layers and any 45-degree option. Validation checks known input kinds, spacing, and distribution values. It does not generate fill.

`DFM READ` keeps one original input layer and a `PROPERTY` option per mapping. Each option holds a type selection, an optional GDS attribute, and a case-sensitive property name. The formatter quotes the name without changing its value. Static checks distinguish visible derived inputs from original layers and require a numeric layer ID to be an integer from 0 to 1048575. The parser does not open a layout or convert property data.

`DFM TEXT` has exactly one original input layer. Optional `PRIMARY ONLY` and required `PROPERTY` are separate `GeometryOption` entries; `PROPERTY` owns the type (`STRING`, `NUMBER` or `INVALID NUMBER`) and the case-sensitive `StringLiteral` name. In `DFM PROPERTY MERGE`, `operands[0]` is the primary layer and the remaining operands are secondary layers. `ABUT ALSO`, `MULTI` or `NOMULTI`, `EXACT`, and each bracketed `DfmPropertyDefinition` stay in `modifiers`. Validation rejects a merge when all inputs are known to be merged, not when an input's state is unknown. Neither operation reads a layout or computes property values.

`PUSH` without options remains a `UnaryOp`. With options, its single source layer is in `DRCOp.operands`; the `LOCATE` geometry option owns the target layer. `LIGHT` and `MEDIUM` are mutually exclusive, and `NOHCELLS` is a flag. Both parsers retain option order and distinguish these operations from `PUSH CELL`. Static checks can reject a known non-polygon source; they do not evaluate geometry or hierarchy.

`Group.members` contains one string per member, including compact `?` patterns and quoted regular expressions. `--ast --spans` reports the group name and each member in `field_spans`; the C API provides their individual value spans. Formatting preserves the case of rule names and the spelling of patterns. `#USING REGEXP GROUP` may appear before or after a group. Validation checks name collisions and documented regex delimiters, quoting and negation; it does not execute patterns or expand groups.

`DFM SPEC FILL` and `DFM SPEC FILL SHAPE` preserve separate signed coordinates, including parentheses needed to distinguish `3 (-1)` from the subtraction `3 - 1`. This also applies to signed `OUTPUT` offsets. The parser does not generate polygons.

`PEX XACT CONTROL` takes an inline bracketed `OperationClause` or `FILE` plus a case-preserving `StringLiteral` filename. Inline `text` preserves brackets, comments, quoted names and spacing. The parser checks section and field order, model and format names, net options, resistance via clauses, and whole-line comments. The worked form with per-net settings and no explicit netlist target is accepted. No file is opened, no extraction is performed and cross-deck prerequisites are not checked. Generic directive bracket arguments remain strings. Across literal TVF commands, argument text joins the SVRF payloads with a newline; `svrf_source()` still returns the physical source span.

`PATHCHK` represents its condition and optional input layer in `operands`. Each name list, selection option and report is a `GeometryOption`; `PRINT POLYGONS` owns its filename and output qualifiers. In `BREAKNAME Top Core(A B)`, `Top` is a top-level net, while the `PathBreakCell` for `Core` contains just its two nets. Formatting retains this distinction. Validation checks option compatibility; no reports are written and no electrical paths are traced.

`DFM ARRAY REGION` takes one layer. Read the direction and the separate `SIZEX`, `SIZEY`, `STEPX` and `STEPY` bounds from its ordered geometry options, including wrapped clauses. Static checks cover comparisons, known bounds and incompatible spacing axes, not physical array recognition.

`DFM [NON] REDUNDANT VIAS` has separate operands for the input layer and named specification; `QUANTIFY` owns its property flags. `DFM REDUNDANT VIAS COUNT` uses a preceding count specification, one constraint or a bounded interval, and an optional `RDB` destination that may wrap to another line. Specification names are case-preserving strings, matched case-insensitively in a namespace separate from layers. Validation checks reachable definitions, statically known bounds and option conflicts. It does not execute connectivity or write reports.

`WITH TEXT` and `NOT WITH TEXT` keep their input layer, case-preserving text name and optional text layer in `operands`. Read ordered `GeometryOption` modifiers instead of loose words. `DEPTH` owns its constraints; `INSIDE OF CELL` owns its cell name, even after a newline. Ordinary `INSIDE` remains an outer operation. Validation checks option order and combinations, proven derived text layers and `DEPTH` with a global `LAYOUT PLACE CELL` setting on reachable branches. It does not execute cell regexes or inspect the layout.

`DFM CRITICAL AREA` keeps its primary input in `operands`. Each `DefectRadius` modifier owns its scalar `value` and optional, source-located `output`. No explicit marker means the largest radius is selected by default; no marker is synthesized. The `OPENVIA` enclosure and `EXCLUDE EDGE` input are layers. Static validation covers radius order and ranges, depth, duplicate selections, mode-specific options and connectivity dependence for non-polygonal `SHORT`. No defect shapes or critical areas are computed.

`DEVICE` and `DEV` own their bracketed fields even across line breaks. `Device.aux_layers` contains only the recognition layers before the property specification. Code reading bracketed strings from that list or looking for a following standalone `PropertyBlock` should use these fields instead:

- `property_specification` is absent, a `DeviceParameters` list of located values, or a `PropertyBlock`. For example, `[6.760E-2 0]` has two values, not one exponent.
- `annotation_layers` contains located `LayerRef` nodes after the specification. `annotation_program` holds the optional second `PropertyBlock`. No program and an explicit empty `[]` are distinct.
- `PropertyBlock.controls` preserves preceding `DeviceDebug` instance ranges and annotation `DeviceSelect` layer lists in order. A device's annotation program can use properties declared by its computation program, including `HIDDEN PROPERTY`, subject to preprocessor guards. Temporary assignments do not cross that boundary. Conditional branches accept a single assignment, a nested `IF` or a braced body.
- `DFM_NUM_VAL`, `DFM_STR_VAL` and `DFM_VEC_VAL` (including long forms) keep their second argument as a `DfmPropertyLabel` with its source span, even for bare keys such as `AREA` and `PERIM`. The layer and optional pin are still checked.

Validation checks the numeric device type and parameter count for capacitors, resistors and MOS devices, duplicate names within the initial property list and unresolved annotation or selection layers. Parsing does not compute device properties, execute Tcl or inspect opaque payloads.

`DEVICE LAYER` keeps its selector in `DRCOp.modifiers`, for example `MN(Core)` or `TEMPLATE` followed by a name. After `ANNOTATE`, input layers are located nodes and an optional `PropertyBlock` belongs to the operation, including when it starts on another line. Multiple inputs require a nonempty program. The optional `EXCLUDE UNUSED` and `PROPERTY` flags follow the annotation.

`LVS ANNOTATE DEVICES` takes one named `DEVICE LAYER ... ANNOTATE` result. The validator checks its source and repeated uses on overlapping branches. It also follows derived layers into `CONNECT`, `SCONNECT` and device recognition inputs. A device's separate annotation inputs are not recognition inputs. `LVS LARGE DEVICE LAYER` takes original layer names, not numbers. These checks do not resolve template uniqueness, establish primary derivation membership or test physical contact.

`LVS PUSH DEVICES` accepts `YES`, `YES LDE`, `LDE` or `NO`, plus a separate `SEPARATE PROPERTIES YES` or `NO` declaration. Each form can appear once per active configuration. Separation requires device pushdown. The trailing `AGF` in `SEPARATE PROPERTIES YES AGF` is a compatibility extension observed in rule decks, not a documented choice in the reference used by the tests.

`LVS REDUCE M(core) SERIES S D YES [ TOLERANCE W 0 EFFECTIVE W W = SUM(W) ]` has a `DeviceSelector` followed by located `GeometryOption` arguments for the mode, pins and switch. Built-in forms such as `LVS REDUCE PARALLEL MOS` keep the full command in `Directive.keywords`. `LVS REDUCE SEMI SERIES MOS` remains a simple switch.

For bracketed reductions, `Directive.arguments` retains the original program as its last string. The formatter uses that string, not a second copy generated from `Directive.property_block`. Read the structured block for `ReductionCheck` fields within `TOLERANCE` and `VALUE` controls, declared `EFFECTIVE` properties and computation statements. Zero tolerance is accepted for compatibility with existing rule decks. Negative tolerances, repeated tests, invalid built-in pin pairs and missing output assignments are diagnosed locally. This does not resolve duplicate rules across the deck, prove assignment on every branch or execute device reductions.

`TraceProperty.device` remains a string. Its additional `selector` field is a located `DeviceSelector` with separate component type and optional subtype; it is null for `TRACE PROPERTY NO`. Read source and layout properties and tolerances from the ordered `TraceField` values and parameters. A balanced computation keeps its original bracketed text even if it contains statement-looking lines.

Validation compares built-in rules by numeric or string mode, cell-list scope, device type, subtype, source property and optional source SPICE parameter. Changing the destination or tolerance does not make a second comparison distinct. A program and a built-in for the same type conflict unless both specify different cell lists. Programs may specify a subtype. Later list declarations and input case settings participate; primitive device names and property names compare without case. A reachable `TRACE PROPERTY NO` cuts off later comparisons on its branch.

For these checks, a standalone `CMACRO` or enabled `FMACRO` contributes whole `TRACE PROPERTY`, `LVS CELL LIST`, `VIRTUAL CONNECT` and related case settings at its call site. Nested calls preserve the case and quoting of arguments. An unused declaration contributes no global rule. Diagnostics for a substituted field point to the caller's argument; the public AST and formatter preserve the original declarations and calls. This does not expand arbitrary syntax fragments or rule-local calls, execute bracketed programs or simulate physical cell membership.

Quote a name argument if it would otherwise start another statement. For example, `CMACRO AddTrace "Dev" Width` passes a device named `Dev`; bare `Dev` can be read as the start of a `DEVICE` declaration.

Outside the direct `DFM ASSERT NUMBER` case, pass a variable name directly: `CMACRO Take Width` is a name argument, but `CMACRO Take (Width * 2)` is invalid even with `VARIABLE Width 4`. A parenthesized numeric argument such as `(MAX(2, 3))` appears in JSON as one `MacroNumericArgument`; its span includes the parentheses and its `expression` has its own span. In `FMACRO Take((MAX(2, 3)))` the outer pair delimits the argument list. Formatting retains argument grouping and original name spelling.

Nested calls substitute macro formals before checking numeric arguments, including in inline and device calls. Passing `0` to a formal used as the divisor in `(12 / P)` reports `semantic.numeric.domain` at the caller; passing a variable name is not a numeric substitution. In ordinary numeric fields, the same domain diagnostic covers provable division or modulo by zero, an invalid real power, a negative square root, or a nonpositive logarithm. It does not evaluate property programs or infer an unknown operand.

Newlines can separate a call keyword from its macro name. A `CMACRO` takes continued actuals only while a previously read signature has slots left, including in a device. An assignment, rule, operation or preprocessor boundary still ends the call. Use the explicit `FMACRO` list to continue calls whose signature is not yet known or is ambiguous. A missing closing parenthesis is diagnosed without consuming the next assignment or rule. Verified plaintext protection blocks share these syntax facts with the surrounding input.

Zero is a valid tolerance. `STRING` excludes numeric tolerances and parenthesized SPICE parameters; `NO CELL LIST` excludes tolerances and computations. A scale requires both a positive factor and a quoted `UNITS` label. Only literal numeric values are range-checked.

`RECTANGLE ENCLOSURE` takes two polygon inputs. Its ordered `GeometryOption` modifiers include one or more `GOOD` or `BAD` rules. Each rule has four `EnclosureSide` arguments. Read `spacing` and the optional `metric` for each side; `OPPOSITE EXTENDED` owns its distance rather than consuming another side. Spacings must be nonnegative and strictly positive with an explicit metric. Known extension distances must be positive. `ABUT` owns the angle bounds, not the side spacings. The result is a polygon layer.

`RECTANGLE` and `NOT RECTANGLE` are distinct single-input `DRCOp` selections. Their first side is in `constraints`; the `BY`, `ASPECT` and `ABUT` geometry options own their own bounds. `MEASURE EXTENTS` and `ORTHOGONAL ONLY` are complete options. `ENCLOSE RECTANGLE` and its negative keep the input layer and two scalar dimensions in `operands`, including when the layer appears before the operation. All 15 marked examples from these four topics have independent source and range checks. No layout geometry is evaluated.

`NET AREA RATIO` keeps the comparison in `constraints` and the bracketed formula in a `BracketExpr` modifier, regardless of their input order. `RatioInput` stores explicit denominator and measurement qualifiers. `RatioReport` owns its case-sensitive destination, options, and per-layer limits. Base, accumulated and coupled formulas have distinct function signatures. The parser does not calculate layout geometry, create output databases, or resolve clauses split across conditional branches.

`DFM TRANSITION` keeps three layers in `operands`. Its `TransitionClause` modifiers own their arguments: table rows have a null `kind`, `RANGE` holds its `GOOD` quartets, and `RDB` holds its report options. Via names retain order and case. Validation checks visible via specifications, option conflicts, known dimensions and width ranges; no geometry is executed.

Ordinary `DFM PROPERTY` stores only input layers in `operands`. Its `modifiers` contain ordered `GeometryOption` and `DfmPropertyDefinition` nodes. Read `name.value`, `expression`, `negated`, `constraints`, `absolute` and `tolerance` from the definition rather than from an assignment operator or enclosing constraint. Property names and named temporaries preserve case. Static diagnostics distinguish a missing operation input, a forward or discarded property reference, conflicting clustering options, and incompatible known input types. No geometry or property formulas are executed.

`DFM PROPERTY SELECT SECONDARY` stores input layers in `operands`. Cluster property definitions precede the `DfmSelectClause` in `modifiers`; its `properties` belong to the selected geometry. The target can be a `DfmLayerDerivation`; the selection's `nomulti` is distinct from clustering options. Property labels preserve case. With assumed layers declared, eight complete manual examples validate; the documented invalid macro reports all three direct derivations at their source locations.

`DFM ALIGN` stores exactly two layers in `operands`. Read the ordered `GeometryOption` modifiers for the orientation, flags and named scalar distances. When `MAXLENGTH` is present, validation reports a statically zero `OUTSIDE BY` or `FILL_OUT` on its scalar source range, including when the value came from an expanded include. No layout geometry is executed.

`DFM GROW` keeps one input layer and five ordered fields. Quoted property names retain their case; `SPACE` is numeric, and a statically known `ITERATIONS` count must be a positive integer. `DFM MEASURE` and `TDDRC` keep each width or spacing row, its bounds, metric and projection together. Only `DFM MEASURE` accepts a trailing measurement `RDB`; its case-sensitive filename, result limit and partition options belong to the operation. The parser does not open that file or compute geometry.

`SHIFT layer BY x y` stores one input layer and a `GeometryOption("BY", [x, y])`. Both offsets are scalar expressions with source positions. Negative offsets must be parenthesized; `BY 4 (-2)` has two axes, whereas `BY 4 -2` is one subtraction and lacks a second offset. Formatting retains this distinction.

`ROTATE layer BY angle` requires a numeric angle in degrees and preserves polygon or edge input type. `SNAP layer r` and `SNAP layer x y` take positive integer grids, independent of `RESOLUTION`. `SNAP Wire 5 -2` has one grid of 3; `SNAP Wire 5 (-2)` has two grids and the negative second grid is diagnosed. Neither operation computes geometry.

`DEANGLE` requires a positive deviation representable in whole database units under the applicable `PRECISION`. Positive `MAGNIFY` factors and `EXPAND TEXT` marker sizes are not subject to that grid constraint. A marker's literal pattern, optional original layer and numeric size expression have separate roles.

`DFM SHIFT` takes one input layer and a `BY` option with two scalar expressions or property labels. A qualified input such as `EDGE::wire` is a layer, not the longer `DFM SHIFT EDGE` head. `DFM DEANGLE`, `DFM MERGE` and `DFM PARTITION` produce polygon layers. `DFM MERGE` also records the merged state for later operations.

`DFM SHIFT EDGE` takes a derived edge or error layer. Brackets select edge output; plain input produces error clusters. Direction, extension, offset and end selection are ordered `GeometryOption` nodes. An explicitly quoted property is a `DfmPropertyLabel` (case preserved), not a numeric variable. Validation checks incompatible output modes and known input kinds. Negative distances that suppress runtime output are not syntax errors.

`WITH EDGE` accepts count comparisons on either side of the edge operand. They form a single interval, checked for nonnegative integer counts and contradictory bounds. `OR EDGE` requires derived edges. Among edge predicates, only touch variants accept `ENDPOINT ALSO` or `ENDPOINT ONLY`. An extra operand is reported at its own position, not parsed as another statement.

`PEX XCELL PRECEDENCE` retains `STATEMENT` or `FILE` and optional `BEST` as located options. Validation checks for multiple settings on the same preprocessing path. `PEX MAP REQUIRED` checks physical layers, not selectors or calibrated model names. `PEX FIELDSOLVER CELL_ARRAY` and `BOUNDARY` are checked for axis conflicts. `DRC SELECT RDB` and `DRC UNSELECT RDB` distinguish operation selectors from rule and group names.

Quote wildcard cell names, as required by the `PEX XCELL` syntax. For compatibility with the precedence example, the parsers also accept an attached trailing `*` on a simple unquoted name before `IDEAL`, `PRIMITIVE IDEAL` or `PCDEF [INTRINSIC]`. This exception does not extend to lists, embedded wildcards or layer names.

`PEX CORNER` preserves calibrated names and checks that the first is `typical`. When declarations cover every path to a use, validation checks `PEX CORNER CUSTOM` references and `PEX XACT CORNER` requests against those declarations. XACT retains all DP names, warns at the fourth, and checks temperature expressions. `PEX MARKER` distinguishes default and named settings. `PEX REPLACE` checks connectivity and keeps `INSIDE` separate from layer operands. `PEX IDEAL` accepts an optional resistance; `PEX IDEAL XCELL` remains a separate command. `PEX PROBE FILE`, `PEX XACT NOXREF` and `PEX GENERATE DRIVER FILE TAG` preserve filenames, replacement text and tag options as typed fields.

`PEX FIN`, `PEX ELAYER`, `PEX DEF PORT MAP`, `PEX RESISTANCE BAR VIA` and `PEX RESISTANCE OPEN LAYER` distinguish layer references from tags and DEF names. `PEX GROUND` and `PEX POWER` accept layout or source net names, including `?` patterns. Source names require `SOURCE PATH` and `SOURCE PRIMARY`. `PEX GROUND LAYER` resolves polygon layers instead of nets. `PEX BIAS PREFERRED DIRECTION` uses calibrated identifiers, while `PEX NETLIST EMIR_RES` distinguishes `ALL`, patterns and explicit layers.

`DFM EXPAND EDGE` accepts distances or quoted property names and returns a merged polygon layer unless `UNMERGED` is present. Inward and outward expansion distances cannot be negative. `OFFSET` requires a single expansion direction; a negative offset suppresses runtime output without a syntax error. `CORNER FILL` cannot be combined with `EXTEND BY` or `OFFSET`.

`TDDRC` is a `DRCOp`, not a `Directive`. Each `SPACE` or `WIDTH` row owns its bounds and qualifiers. A preprocessor conditional containing only whole rows or reports stays in `DRCOp.modifiers`; a conditional containing only row qualifiers or report options stays on that row or report. The condition and both branches remain available in the AST. A branch containing an independent statement is not claimed as part of the operation.

Validation checks each reachable configuration: it needs a row, permits at most one trailing report, and requires `WINDOW` wherever `STEP` is active. A row or a required window present on only some paths gives a warning, promoted to an error in strict validation. Splitting a single required field across a directive boundary, for example placing the filename after `RDB` in a conditional, is not supported.

All eight marked `DENSITY` examples are included. `DensityDimensions.values` distinguishes one arithmetic step from a separately parenthesized negative second axis. Validation checks positive dimensions, the required window, and even division on each statically known axis. `DensityReport.destination` preserves case and quoting through formatting; pipe output remains literal data. The parser does not evaluate layout geometry.

A density calculation is a `BracketExpr` in `DRCOp.modifiers`, separate from the input layers and the comparison in `constraints`. Both a leading calculation and one after grid or report options keep their brackets. `AREA()` means window area. `AREA(layer)` must use a density input, not the `INSIDE OF LAYER` boundary. The validator checks known layer identities, empty or repeated formulas, function names and argument counts. It does not evaluate window data.

For `DENSITY CONVOLVE`, the first operand is the input. An optional marker is not an input to `AREA`. The operation requires a comparison and a `FILE`; `WINDOW` takes one dimension. `DensityFile.parameter_block` keeps a named parameter block, while `DensityFile.inline_text` retains the bracketed inline text. Inline parameters must be on lines between the brackets.

`LITHO FILE` declarations are `Directive` nodes with two keywords and two located arguments: the case-preserving `StringLiteral` name and the bracketed `OperationClause` text. Brackets inside quoted strings or comments do not close the body. Text inside it is not expanded as SVRF `INCLUDE` statements. Duplicate names are compared without ASCII case distinctions and only on overlapping preprocessor branches. A conflict on some but not all branches is a warning unless strict mode is enabled.

A convolution can refer to a later declaration. For a matching local name or inline block, static checks cover required kernel fields, mixing Gaussian and fractal kernels, nonpositive numeric fractal exponents, missing `RMAX`, `PARTIAL AUTO` without `CONVOLUTION_GRID AUTO`, and the marker/`fill_layer` pairing. Delimiter lines, comments and embedded SVRF are not kernel options. Unmatched names can denote external files: the validator does not open them, execute embedded code or validate the complete technology-file language.

A `DMACRO` can supply density options rather than a complete operation. The JSON tree represents the recognized template with `DensityOptions.modifiers` and puts the corresponding `MacroCall` in the operation's ordered modifiers. A later `RDB` is still a density report, not a new statement. A macro known to produce a complete operation remains a separate call.

Validation combines the direct and supplied options using known numeric actuals and reachable preprocessor branches. This includes dimensions, required companion options such as `GRADIENT` for `CORNER`, and conflicting report modes. An unresolved fragment does not prove that a companion option is missing. Formatting preserves the original declarations and calls; it does not expand arbitrary macro text.

In an earlier screen of the 1,266 blocks then unselected, 778 had the same tree and stable format/reparse across Python, MSVC and GCC; all rejected 474, and 14 differed across 12 topics. Those discrepancies involved outputs, scripts or illustrations rather than rule-file examples. Agreement alone is not evidence of correct field interpretation.

A source-based replay of 1,242 real `POLYFILL` lists preserved all 117,590 numeric coordinates, including 888 negative values, through both native formatters and Python. No physical `PEX XACT CONTROL` declaration was found in that corpus; its positive evidence is from the reference and synthetic cases.

For `INTERNAL`, `EXTERNAL` and `ENCLOSURE` (also `INT`, `EXT`, `ENC`), `[A]` and `(A)` are positive and negative `EdgeDirectedLayer` operands, with separate selector and layer spans. Parentheses around a layer operation have a different meaning: in `EXT (ANGLE A == 45) < 1` the operand is the implicit layer expression, not a negative-edge selector. Its span includes the parentheses. A comparison can precede or separate the operands: `EXT < 1 [A] B` and `EXT [A] < 1 B` keep the same selection and layer order. Only one input may select edges, and mixing an edge selection with an implicit layer definition is diagnosed at that input. Recognized ordinary, edge-directed and `REGION` forms yield error, edge and polygon types respectively; unmodeled modifiers remain unknown.

`SIZE` accepts prefix and postfix forms and keeps the distance in the `("BY", value)` modifier. `INSIDE OF` and `OUTSIDE OF` are `SizeRestriction` nodes with a polygon layer and optional positive `step`. Known distances and steps must be integral in database units. The validator uses `PRECISION` (default 1000 units per user unit), not the original-layout grid `RESOLUTION`. If the scale depends on an unresolved branch or external input, alignment is left unknown.

`DFM SIZE` has one polygon operand and ordered `GeometryOption` modifiers. A standalone `BY` or `STEP` name is a `DfmSizeName` with a case-preserving `name` and its own `svrf_value_span`. It can denote an attached polygon property or a numeric variable. Expressions retain their numeric node types. A known numeric `BY` with no property-valued step is diagnosed; an unresolved name is not presumed to be an undefined scalar. A zero step is valid. The parser neither evaluates geometry nor reads layout properties.

`DFM HISTOGRAM` keeps the case-preserving filename in operand zero and the input layers in the remaining operands. The required `PROPERTY`, optional limits and binning, `BY CELL` flags, and repeated `COMMENT` values belong to the same operation across line breaks. The bin count must be an integer when statically known. Validation does not compute the distribution, prove property availability on every layer, or open a report file.

On `ANGLE` and `NOT ANGLE`, `ConstrainedExpr.modifiers` contains the angle's `GeometryOption` nodes. In `DFM COG`, the input is the only layer in `operands`. A density criterion (`RECTDEN` or `ELLIPSEDEN`) owns its bounds in `constraints`; distance bounds are plain `Constraint` nodes. Window and step use `DensityDimensions`, as in `DENSITY`. Read `GeometryOption.kind` and `arguments` for extent, edge count, center and output options, including a case-preserving `RDB` filename. Static checks cover angle ranges, elliptical edge counts and known grid sizes. No layout is measured and no report file is opened.

`PexThickness` stores the original layer and either a `NOMINAL` scalar or an `EQN` body. The latter preserves local name spelling, math calls, intermediate assignments, and `IfExpr` branches. The source spans for `RONLY` and equation fields are available through `svrf_value_span`. Validation checks the original layer, zero-argument `width()` and `density()`, and whether a companion non-`RONLY` equation exists for the same layer. These are static checks; the library does not evaluate math functions or compute thickness.

The four `DFM DV` operations distinguish geometric inputs, per-layer voltage sources, priority layers, literal filenames, and `VoltageParameters` with their own bounds. A preprocessor choice containing only voltage options belongs in the operation's `modifiers`, not in the enclosing rule body. Required parameter or report clauses on only some paths give a warning (a strict-validation error); complementary branches can satisfy the requirement. Validation does not compute voltages, generate reports or evaluate geometry.

Plain `A AND B` is a `BinaryOp`; a count or selection mode makes it a `DRCOp`. For `First NOT CONNECTED AND Second`, read `operands` in source order and `modifiers[0]` as one string. Use `svrf_value_span` on the modifier and `svrf_locate` on the result to retrieve its original location, including across an include. Single-layer counts are separate `constraints`; invalid literal counts and conflicting modes are diagnosed at the offending value or phrase. Layer `NOT A B` is ordered difference, not scalar negation. These are syntax and static checks, not layout calculations.

`INSIDE CELL` and `NOT INSIDE CELL` store name- and value-bearing clauses as `CellFilter` nodes in `modifiers`. Read `kind` for the full keyword phrase, including negation, and `arguments` for the ordered names or values and their spans. Repeated geometry and placement filters remain separate. Validation checks incompatible modes and misplaced or repeated filters. It does not yet resolve filter names against `SVRF PROPERTY` declarations or evaluate layout geometry.

`DRC EXECUTE LUP_GROW` distinguishes the two input layers from ordered numeric clauses, including the optional second grow. The final grid may come from an explicit `DRCGRID` clause or a variable of the same name. Positive literal distances are checked; physical grid alignment and layout geometry are not simulated. `PRECISION` accepts one positive number or two positive integers. `LAYER DIRECTORY` takes one filename and keeps the original path case without opening the directory.

`NET M Rail?Tap "Ground Pin"` and `M NET Rail?Tap "Ground Pin"` produce the same operation, as do the two placements of `NOT NET`. The first operand is a layer; all remaining operands are case-preserving `StringLiteral` net names, including wildcards and LVS power or ground name placeholders. Validation requires at least one name; it does not resolve net names as layers or evaluate connectivity. The formatter quotes net names.

`DFM PATTERN IMPORT` keeps the PMDB filename or embedded specification name literal and preserves its case. `DFM PATTERN MATCH UNMERGED` separates the library layer or macro call from its output marker (`MARKER`, `BBOX_MARKER`, `MATCHED_MARKER`, `DRAWN_MARKER`, or `DONT_CARE_MARKER`). Map selection, exclusions, properties, traits, keys, and magnification are ordered clauses. In `DFM SPEC PATTERN MATCH LAYER_MAP`, each explicit or implicit mapping has a `PatternMapEntry`; map names are not layout layers.

`DFM PATTERN MATCH REPORT` is a rule-check directive. Validation checks the count layer, not the filename, and preserves the optional `FIXED_PROP_VALUES` flag. The parser does not open a pattern library, execute a macro, or generate a report.

Ordinary `DFM RDB` and its `CSG` form separate input layers from the `RdbDestination` in the first modifier. Validation resolves the layers, not the filename, and distinguishes unquoted `NULL` from the filename `"NULL"`. An omitted ordinary filename needs a preceding `DFM DEFAULTS RDB FILE`; `NOFILE` cancels the default. A conditional diagnostic marks a default that exists on only some branches, or a file-only option such as `NOEMPTY` when a branch supplies `NULL`. The validator does not assume definition-time defaults apply when a macro is called.

`DFM RDB GDS` and `DFM RDB OASIS` take the destination first. `DEFAULT` needs a matching format-specific file default. Each `RdbLayerMapping` retains its input layer and optional output layer number and datatype. A conditional choice of format headers can share a single table with conditional rows. Filenames and quoted `PIPE` destinations are never opened or executed.

For a shared literal output file, validation compares hierarchy options, numeric maxima, cell prefixes and suffixes, and the prefixes of operations using `AUTOREF`. Either all writers use `METACELL` or none do. Different layers may target different subcells, but one input layer cannot span subcells or repeat a layer number and datatype in the same subcell. Default options accumulate in source order; an explicit setting overrides its own field. Mutually exclusive writers do not conflict. A conflict on only some reachable branches is a warning unless strict mode promotes it. Dynamic filenames and pipe commands are not treated as known file identities.

`DFM RDB ASCII` parses the semicolon-terminated entries between `FORMAT SPECS` and `END FORMAT SPECS`. Each `RdbAsciiSpec` holds the priority order, `DBU` flag, a template, and its layers. An inline template preserves the original bracketed text, including whitespace, comments, and line endings; directive-looking lines inside it are not expanded. A `FORMAT FILE` template is a quoted path, never an instruction to open a file. At least one entry must name an input layer. Validation detects repeated literal output filenames on compatible branches; it does not evaluate environment-dependent names or render placeholders.

`DFM RDB DEF` keeps the literal destination separate from SVRF inputs. Each `RdbDefLayerMap` contains an external layer name, object type, optional mask digits, and an input layer. The parser retains leading zeroes in masks, wildcard `DIEAREA` coordinates, component options, and ordered via stacks. Validation checks input membership, mask shifts, prefix conflicts and output settings; two operations may share a literal DEF file if their inputs are disjoint or their branches are mutually exclusive. The example-only spelling `NETMODE` is preserved but diagnosed; use the documented `NEWNETMODE` for strict validation.

DEF validation does not open layout files or check physical geometry. It cannot prove that a compressed layer and its hierarchy layer originated in the same fill specification. The in-tree Python suite can compare both parsers against the three DEF reference fragments, including every mapping row, without distributing the manual.

`A CONVEX EDGE == 1` stores the endpoint count in `constraints`. Detailed `ANGLE1`, `LENGTH1`, `ANGLE2`, `LENGTH2` and `WITH LENGTH` clauses are ordered `GeometryOption` nodes with their own bounds, including across lines. Validation rejects a mixture of basic and detailed checks, missing endpoint angles and duplicate clauses.

`NOT INTERACT` selection flags and `NOT ENCLOSE RECTANGLE` orientation flags are `modifiers`, not input layers. Compound operators such as `OR EDGE`, `NOT INSIDE`, and `NOT TOUCH OUTSIDE EDGE` can span lines and ordinary comments without crossing a preprocessor directive, assignment, or rule header. Both `NOT INSIDE A B` and `A NOT INSIDE B` produce a single binary operation. A complete `REGION EXTENTS` or `BY NET` does not consume the next rule statement's first layer.

`NET INTERACT` accepts either prefix or infix placement and requires two layers and a constraint. `EXPAND TEXT` preserves the wildcard pattern, optional layer, `BY` distance expression, and text selection flags. `DFM DEFAULTS` validates options against the selected operation. The two `DFM SPEC VIA REDUNDANCY` variants preserve connectivity definitions in ordered `DfmClause` nodes, check their delimiters and target markers, and do not compute physical connectivity. No external manual, table file, or Python installation is needed at runtime.

## Tests

The root [CMake project](../CMakeLists.txt) enables `SVRF_REFERENCE_TESTS` by default. It uses this repository's [Python parser](../svrf_parser/) and [public tests and fixtures](../tests/). No second checkout or manual is required for synthetic tests. The compiled C library does not load Python.

Configuration checks reuse ordered runs within one guard index. Other scopes and oversized inputs stream without reusing an unrelated index. Dependency cycles are checked separately for each scope after connectivity validation.

Both presets register four [C tests](tests/): `native` for parser and validator behavior, `incremental` for reuse, fallback and snapshot lifetimes, `interface` for ABI compatibility, indexing and split keywords, and `lexer` for token boundaries and positions. With Python available, `cli` also checks the [command line](cli/main.c) and, for MSVC and GCC Release or MinSizeRel, checks the executable and static archive for embedded source or build paths.

With reference tests enabled, `reference.tables` verifies AST fields, numeric accessors, statement kinds, preprocessor tags and generated grammar tables. `reference.parser-contracts` covers recovery, expression depth, macro bindings, decimal precision, literal TVF regions, split keywords and incremental parsing. The separate `frontend` test exercises the [native-backed Python package](../svrf/) and edits against the shared runtime. It is registered only with shared builds outside MSYS and Cygwin.

From the repository root after building, select a group with CTest (substitute `gcc` for `msvc` as needed):

```powershell
ctest --preset msvc -R "^(native|incremental|interface|lexer|cli|frontend)$"
ctest --preset msvc -R "^reference[.](tables|parser-contracts)$"
ctest --preset msvc -L reference --parallel 3
```

CTest selects the matching build automatically. For direct Python tests in PowerShell, point `SVRF_LIBRARY` at the shared library (absolute path) and `SVRF_NATIVE_EXE` at the CLI:

```powershell
$env:SVRF_LIBRARY = (Resolve-Path .\build\msvc\native\svrf_runtime.dll).Path
$env:SVRF_NATIVE_EXE = (Resolve-Path .\build\msvc\native\svrfparse.exe).Path
python -B -m unittest tests.test_frontend tests.test_frontend_edits tests.test_conformance
```

Omit filters to run all registered tests. The `reference` label alone does not select the C, CLI or frontend tests. Set `SVRF_MANUAL_ROOT` to include the optional worked examples.

Run related topics concurrently with CTest. Each group uses the selected native build and the Python reference independently:

| CTest group | Examples of what it checks |
| --- | --- |
| `reference.selection` | Rule names, check selection, original-layer IDs and conditional alias cycles |
| `reference.results` | Result files, map formats, extraction-warning types and label counts, report scopes and output limits |
| `reference.measurements` | Primary and secondary layout inputs, text, cell and layer edits, placement, four-side enclosure rules, numeric expressions, geometry operations, layout windows and preserving layers |
| `reference.virtual` | Virtual net names, cell selectors, report options and limits |
| `reference.trace` | Device parameters and programs, property identity, list-specific overrides, mutually exclusive branches and tracing cutoffs |
| `reference.integer-fields` | Exact numeric layer IDs, counts, signed operands, overflow, underflow and recovery at the next statement |
| `reference.integer-controls` | Precision ratios, layout inputs, text types, DRC limits, sizing, PEX controls and warning counts |
| `reference.variable-precision` | Rounded fractions in integer fields, aliases, unary signs, conditional definitions, quoted names and real-valued controls |
| `reference.output-integers` | Result limits, map counts and layers, layout severity, histogram bins, space-group bevels and DEF/LEF precision |
| `reference.source-boundaries` | Include operands, split TVF literals, protected regions, filenames and property block recovery |
| `reference.macro-numbers` | Numeric macro arguments, continued calls, nested forwarding, guard combinations and recovery |
| `reference.device-layers` | Device seed selection, annotation programs, extraction dependencies and push settings |
| `reference.reduction` | Device reduction selectors, property controls, computations, diagnostics and recovery |
| `reference.text` | Text and port layer lists, mapping exclusions, depth expressions and recovery |
| `reference.dfm` | DFM spacing, edge output, shielding, fill specifications, compression and recovery |
| `reference.density` | Density calculations, guarded macro options, grids, reports and convolution parameter blocks |
| `reference.extraction-controls` | PEX net selectors, slots, fill models, reports and device pin controls |
| `reference.dfm-specifications` | Contour specifications and output references, fill options and layout property audits |
| `reference.comparison-controls` | LVS gate recognition, short controls and netlist options, PERC reduction and voltage limits |
| `reference.geometry-contracts` | DFM polygon edits, partitioning, shifts, startup and limit settings, parasitic variation and XCELL |
| `reference.extraction-contracts` | PEX mapping, gate extraction, coupling reduction, fieldsolver settings, sensitivity, netlist escaping and DRC RDB selection |
| `reference.check-settings` | DRC tolerance factors, RECON, density and check text, ERC check text, DFM assertions and PERC properties |
| `reference.extraction-models` | PEX gate resistance, ignored capacitance and resistance, temperature and exception severity |
| `reference.netlist-reduction` | PEX netlist filters, pin order, analog/digital reduction, via reduction, MINCAP and RONLY |
| `reference.layout-checks` | DRC print layers and limits, layout base cells and layers, clone polygons and text properties |
| `reference.comparison-settings` | LVS case, SPICE options and numeric limits, split gate ratios, PERC probe and pad layers |
| `reference.command-prefixes` | 121 incomplete command prefixes across DRC, ERC, LAYOUT, SOURCE, PERC and UNIT; overlapping names and operations |
| `reference.include` | Run-directory resolution, repeated inputs, cycles, invalid paths and source locations |
| `reference.source-policy` | Per-file diagnostics, companion evidence, ASCII symbol matching, manifest rules and postfix operations |
| `reference.layer-roles` | Layer sets, conditional derivations, resolution steps, device layers and contacts |
| `reference.group-selectors` | Rule groups, check selectors, PERC groups and device seed names |
| `reference.net-selectors` | Layout and PEX net selectors, PEX resistance layers, LVS supplies and short controls |
| `reference.lvs-option-edges` | Case choices, box ports, SPICE exclusions, HCELL pins, report options and preferred nets |
| `reference.geometry-edges` | Database precision, placement, polygon fields, port layers and edge selection |
| `reference.ratio-edges` | DISCONNECT boundaries, wrapped ACCUMULATE inputs and conditional formulas |
| `reference.pex-output-edges` | Netlist delimiters, position files, selectors, exact scale and count validation |
| `reference.topic-contracts` | 46 constructed syntax cases and 52 non-deck blocks from the local reference |
| `reference.operand-edges` | Numeric-looking identifiers, Boolean operands, DFM edge selectors and statement recovery |
| `reference.layer-fields` | Layer maps, window coordinates, curve conversion and polygon layer roles |
| `reference.connection-fields` | CONNECT, SCONNECT, virtual connections, ERC paths, LVS selections and property tracing |
| `reference.pex-mode-edges` | Pin order, netlist modes, marker, sensitivity and control programs |
| `reference.pex-layer-edges` | Capacitance parameters, layer and port mappings, and XCELL selectors |
| `reference.text-mask-edges` | Text options, text selections, database flags and statement-leading MASK operands |
| `reference.drc-selector-edges` | RECON sets, check ordering, print layers and DRC counts |
| `reference.drc-output-edges` | Text checks, NAR database paths and RDB selection |
| `reference.input-edges` | Layout base, input layer and property controls |
| `reference.spice-boundaries` | All 16 closed SPICE heads, malformed prefixes, name collisions, adjacent directives and operations |
| `reference.pattern-paths` | PERC pattern case prerequisites, duplicate paths and LDL layer selection |
| `reference.lefdef-heads` | Malformed DFM LEFDEF limits and error recovery |
| `reference.tolerance-edges` | Numeric tolerance expressions, configuration-specific duplicates and local scopes |
| `reference.parasitic-settings` | PEX floating nets, TICER reduction, unmapped layers, inductance exclusions and via capacitance |
| `reference.worked.inventory` | All selected whole examples: strict ASTs, node offsets, diagnostics and native format round trips |

```sh
ctest --preset msvc -R "reference[.](selection|results|measurements|virtual|trace|macro-numbers|density|dfm|text|reduction|device-layers)$" --parallel 11 --output-on-failure
```

Run `ctest --preset msvc -L worked-controls --parallel 4 --output-on-failure` (or use `gcc`) for the 42 manual-dependent groups. List the current groups with `ctest --preset msvc -L worked-controls -N`. For synthetic and manual checks of individual families, use a filter such as `-R "reference[.](worked[.])?(lvs-controls|pattern-controls|dfm-operations|dfm-geometry|pex|directive-fields|pex-fields|selectors|pex-parameters|extraction-controls|dfm-specifications|comparison-controls|geometry-contracts|extraction-contracts|check-settings|extraction-models|netlist-reduction|layout-checks|comparison-settings|parasitic-settings)$"`.

Run only the full example comparison with `ctest --preset msvc -R "reference[.]worked[.]inventory$" --output-on-failure`. It uses the Python inventory to deduplicate examples, compares the severity and location of each diagnostic, and parses the native formatter output in Python. It skips when `SVRF_MANUAL_ROOT` is unset. Examples that depend on external declarations need matching diagnostics, not zero diagnostics.

The `reference.parity` test sets `SVRF_NATIVE_EXE` to its own build target while collecting inputs. This includes native-only cases and prevents an inherited environment variable from selecting a different compiler's binary. It compares ASTs, strict parse status, validation diagnostics and dialect profiles, then checks the native formatter on inputs that parsed without recovery.

The device-layer group checks eight marked blocks from `DEVICE LAYER`, `LVS ANNOTATE DEVICES` and `LVS PUSH DEVICES`, including companion device declarations. Four unmarked listings and a template example with adapted comments are separate checks. Run both groups with `ctest --preset msvc -R "reference[.](worked[.])?device-layers$" --output-on-failure`.

The reduction group checks 13 marked blocks from ten `LVS REDUCE` topics. One also has a positional test. Five further programs and one fragment with an added selector come from the computation chapter and do not increase dictionary coverage. To run both reduction groups, use `ctest --preset msvc -R "reference[.](worked[.])?reduction$" --output-on-failure`.

The text group checks 16 marked blocks across nine topics, including `ATTACH`, `DRC MAP TEXT` and the port depth settings. It also checks the SVRF portions of three examples containing ellipses, without counting those as whole blocks. To run just the text suites, use `ctest --preset msvc -R "reference[.](worked[.])?text$" --output-on-failure`.

The DFM group checks two marked `DFM SPACE` examples and ten `DFM FILL` blocks, including the paired database writers. The unmarked `RECTANGLE_FILTER` example is a separate check.

The enclosure group checks two marked blocks and four unmarked listings. The trace group checks six marked `DEVICE` examples, the two device computation samples and both `HIDDEN PROPERTY` examples. The four chapter examples do not count toward the dictionary inventory. The layout group checks 25 marked blocks from six layout-edit topics. It also enables the commented `LAYOUT RENAME TEXT ORDER` switch in memory to test `DICTIONARY` without counting a second example. The density group checks 20 marked blocks: eight for `DENSITY` and twelve for `DENSITY CONVOLVE`. It also checks the unmarked `LITHO FILE` example. The macro and density groups also check five numeric examples and two density option templates from the Macros chapter, including a commented-out numeric negative case. These prose examples do not increase marked dictionary coverage. Without `SVRF_MANUAL_ROOT` manual-only groups are reported as skipped. Their synthetic counterparts do not require the manual.

Use the `gcc` preset for GCC. To run only the original-layer and reporting groups, use `-R "reference[.](selection|results)$" --parallel 2`. Test matrices include 180 warning/label limits, 144 guarded declaration pairs per validation mode and 125 conditional original-layer alias rings.

The selection group also combines a selector, an output map and a `SNAP` assignment in 96 decks. It checks statement boundaries, error locations and plaintext protected blocks, so a change that only breaks a neighboring statement is covered too.

The measurements group also checks interacting topics in one deck: a secondary-file `MAG` violates both LEFDEF and a conditional placement setting while a path-width declaration is missing. Permissive mode downgrades only the conditional conflict; strict mode reports all three errors.

The general comparison reports exact normalized trees, strict parse outcomes, validation diagnostic codes and severities (including their counts, with include expansion off), and dialect profiles. The [parity test](tests/reference.py) sends up to 128 independent inputs per CLI process, without joining their source text. Raw output bytes are retained, including TVF line endings. If a file contains the test separator, the batch is formatted one file at a time. Each formatted file is then reparsed and its tree compared with its own original; an incomplete reparse batch fails. Fatal lexical errors are compared by status and location. Run `ctest --preset msvc -V -R "^reference[.]parity$"` from the repository root to see the number of cases exercised. These are regression checks against the Python parser, not Calibre certification.

To compare one deck or every regular file in a directory recursively, run
this from the repository root in PowerShell. The first argument (`.`) is
the Python reference root. No filename extension filter is applied:

```powershell
$decks = Read-Host 'Deck file or directory'
python -B native/tests/corpus.py . build/msvc/native/svrfparse.exe "$decks" --jobs 2
```

For a targeted comparison, append `--require-check dfm_copies` for complete
single-input copy assignments, `--require-check text_filters` for text
selections, `--require-check traces` for device comparisons, or
`--require-check property_headers` for ordinary property assignments with
simple input layers, options and a complete first formula. Repeat the
option to require several checks. Without it, a
directory containing only other statement types remains a valid input. A
missing required check is named in the aggregate JSON, not reported as a
successful match.

For example, `--require-check rotations --require-check text_markers`
checks two operation families in the same corpus pass. The marker check
reads complete `EXPAND TEXT ? layer BY number*variable` rows, compares
both numeric operands and the wildcard and layer ranges, and includes
lexable plaintext in protected blocks. It does not infer coverage for
opaque data or other marker-size forms.

Use the independent checks `stamp_by`, `stamp_abut` and `dfm_direction`
for complete, simple one-line assignments. They check the original operand
order, options, literal property spelling and offsets, including inside
lexable protected text and literal TVF. Require only forms expected in the
input: not finding an optional form is not evidence that it works.

Use `--require-check rectangles_fill --require-check property_singleton_headers`
to require both topics in the same pass. The first checks recognizable
whole fill assignments, including dimensions, spacing, options and their
source ranges. The second checks ordered inputs, flags, the first property
label and its formula boundaries. These checks also inspect lexable protected
plaintext and literal TVF, not opaque or dynamically generated content. The
recorded 205-file run matched 404 fill assignments and 138 singleton headers.

The same pass can check `property_net_headers` (ordered inputs and first
definition), `property_net_empty` (inputs without a definition),
`window_layer` and `windel_layer` (ordered original layers and ranges).
For example, combine `--require-check property_net_headers` with
`--require-check window_layer` when the corpus should contain both.
Use `--expect-check windel_layer 0` only when an independent check says
the deletion-window directive is absent; a zero count is not a syntax test.

Use `drawn_acute`, `drawn_angled`, `drawn_offgrid` and `drawn_skew` for
source checks on recognizable rule bodies, simple assignments and a grouped
input to `DFM COPY ... EDGE`. Each checks the operation name, complete span
and absence of fields. These counts are per occurrence, not per distinct
file or manual example. In the 205-file benchmark, only `drawn_skew`
had physical witnesses (three). All four have separate manual and synthetic
tests; a zero-count corpus check is not a substitute for those tests.

For a corpus with an independently known count, pass
`--expect-check directional_chains 2` to require exactly two complete
growth/shrink chains. These may occur in ordinary SVRF or in lexable
plaintext inside a protected block. The independent reader checks the
assignment, nested input, direction order, values and original offsets.
`--expect-check` accepts zero for an absence check and can be repeated.
A mismatch reports both the expected and observed counts and exits nonzero;
no private filenames are needed for the baseline.

For extent assignments the independent checks are `extents_plain`,
`extents_squares`, `extents_centers`, `extents_restricted` and
`extents_expanded_squares` (parenthesized edge expansion). They compare
the sole input, mode, arguments and original offsets on recognizable
complete assignments, including lexable plaintext in protected blocks.

For **singular** `EXTENT`, the corresponding checks are `extent_default`,
`extent_single`, `extent_boolean` and `extent_nested_drawn`. Each verifies
the zero or one input and its source boundaries. `extent_drawn` separately
checks explicit original layers, `ORIGINAL`, and the layers owned by
`IGNORE`, including their order and locations. Read these options from the
operation's `modifiers`, not from a flat sequence of anonymous words.
Together these five checks matched 4,399 operations in the benchmark's
complete files. For `out = (EXTENT CELL Leaf) OR Wire`, the separate
`extent_cell_union` check compares the whole assignment, including the
literal spelling of the cell, the outer union and both operands' ranges.
It found another 186 assignments in 24 files. A keyword match inside
a comment is not evidence for any of these checks.
`EXTENT CELL` preserves literal cell names and cell-list names rather
than treating them as layers. It validates positive distances and incompatible
options without inspecting any physical hierarchy.

For `LAYOUT CELL LIST` and the LAYOUT and PEX preservation statements,
`Directive.keywords` contains the whole command and the first argument
is the case-preserving list name. Following patterns are literal names or
quoted strings, not layer references. A `BY LAYER` option owns its layer
arguments; filters are separate options. Forward references are checked
after collecting definitions, with preprocessor branches and macro-local
`"LOCAL(Name)"` identifiers kept separate. `EXTENT CELL LIST` is a
case-sensitive use of the declared spelling. None of these checks
performs macro expansion, regex matching or hierarchy traversal.

Use the independent corpus checks `cell_list_patterns`, `cell_list_layers`,
`layout_preserve_list` and `pex_preserve_list` for complete recognizable
rows. They compare field kinds, order, spelling and source offsets.
A corpus without a `BY LAYER` declaration cannot establish coverage of
that form; the manual and synthetic checks exercise it separately.

For `LAYOUT WINDOW CELL` and `LAYOUT WINDEL CELL`, the public directive
contains case-preserving cell names or a `LIST` option with the exact
declared spelling. `BY LAYER` owns the layer and optional `PRIMARY`;
it excludes `ORIGINAL` and requires `HIER` for exclusion windows.
Only inclusion windows accept `HALO OVER`; known halo distances must be
positive. For exclusion windows, original layer names and quoted
wildcards belong to `HIER`'s `PRESERVE` child. The `window_cell`
and `windel_cell` corpus checks compare recognizable rows and source
locations; neither command occurred in the recorded external corpus.

`--require-check width_positive` and `--require-check width_negative`
grade complete postfix width assignments against the input layer, positive
or negated operation name, scalar bounds in source order, and original
offsets. On the benchmark corpus those checks matched 28,713 positive
and 344 negative assignments in both parsers.

Use `--require-check` with `polygon_area`, `polygon_not_area`,
`polygon_donut`, `polygon_not_donut`, `polygon_holes`, `polygon_vertex` or `polygon_perimeter` to require
independent evidence from recognizable complete source rows. These
checks compare the single input, polarity, comparisons and nested
options, including their source offsets. Scalar `AREA()` and compound
primaries such as `NET AREA RATIO` do not count as polygon selections.
At the area/hole checkpoint on the 205-file external corpus, these checks matched all 14,096
independently recognizable rows, including all 95 area selections
following a counted interaction that an intermediate build misgrouped.
The vertex check matched 111 complete rows. A separate replay that did
not require a surrounding statement boundary verified 2,329 single-line
`VERTEX` selections in 67 files. Neither scan found a real `PERIMETER`
layer selection; its checks use documented syntax and synthetic inputs.

`--require-check path_length` and `--require-check not_path_length` grade
the input layer, ordered length bounds, optional angular bounds and their
source offsets. The external corpus supplied 15 positive selections in
two files, 14 with an `OR EDGE` input. It supplied no negative or angular
examples. Protected plaintext and literal TVF are checked independently
of whether the same operation also occurs outside the wrapper.

The property-header check matched 159,517 recognizable assignments from
122 external files in Python, MSVC and GCC. It verifies input and option
ownership, original layer spelling, the first property's case-sensitive
name and formula extent, and an outer ternary when the source has one.
It does not validate every expression in the deck.

The copy check matched 3,835 independently identifiable, single-input
assignments in the external regression set. It checks the layer, mode,
simple flags and source positions; it is not a count of every copy
operation in the files.

The real-deck text audit checks 48,239 selections across 65 files, including
32 in literal TVF regions. It compares text and layer roles, spelling, simple
options and source ranges. Rule comments do not count.

Both C builds and Python matched all 8,173 simple trace comparisons in 19
real files, including 7,154 inside literal TVF regions. These checks verify
field ownership, spelling and source positions without executing Tcl.

The corpus check tries every file recursively. It fails on tree, rule-body, statement start-offset, diagnostic, or independent source-check differences. Checks include layer declarations, simple `OR EDGE A B` pairs, ordinary `DFM RDB` fields, `SHIFT` axes, and single-line `SIZE` operations with identifiable layers and scalar arithmetic. Source-field checks matched all 45,972 recognized sizing operations and all 37,552 simple rectangle selections and enclosures. For named top-level connectivity statements it compares input order, via, net name, flags, statement end, each input and via range, and the enclosing conditional arm. It does not reconstruct a connection split across preprocessor branches. When both lexers reject an input, the first reported line and column must agree. Output is aggregate; it does not print deck paths or source. [BENCHMARK.md](../BENCHMARK.md) records the full-tree audit.

In the **pre-fix** 2026-11-25 warm-cache benchmark (189 files, 769.31 MiB), the Release CLI took 23.233 s with MSVC and 23.217 s with GCC, versus 1,051.567 s for Python. That benchmark predates static TVF extraction and is not a timing of the current parser. [BENCHMARK.md](../BENCHMARK.md) separates those timings from the post-fix accuracy checks.
