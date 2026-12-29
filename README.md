# SVRFParser

A dependency-free Python 3.10+ parser, formatter, and static validator for Calibre Standard Verification Rule Format (SVRF) decks. Use it to extract rule checks, inspect layer expressions, or audit references across includes. It does not read layout geometry, execute Tcl, provide a general macro processor, decrypt data, or replace a Calibre signoff run.

This checkout contains the Python implementation. The C17 library and `svrfparse` CLI are distributed separately. Neither parser needs the other at runtime.

## Quick start

Run Python from this checkout, or add the checkout to `PYTHONPATH`. No package installation or Calibre installation is required.

```python
from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter

source = """LAYER METAL 10
METAL.W.1 {
    INTERNAL METAL < 0.1
}
"""
tree, diagnostics = parse_with_diagnostics(source, strict=True)
rule = next(n for n in tree.walk() if isinstance(n, ast.RuleCheckBlock))
print(rule.name, rule.body[0].op)  # METAL.W.1 INT
print(SvrfPrinter().emit(tree))
```

For a file, use `parse_file(path)` or `parse_file_with_diagnostics(path)`. No filename extension is required: `deck`, `a.15a`, and `b.13a` are equally valid inputs. Parse calls never open include targets.

## Parsing and validation

| Task | API | Result |
| --- | --- | --- |
| Build an AST from text or a file | `parse`, `parse_file` | `ast.Program` |
| Inspect parser recovery | `parse_with_diagnostics`, `parse_file_with_diagnostics` | `(Program, diagnostics)`; recoverable syntax can produce `ErrorNode` nodes |
| Check syntax, includes, symbols, and supported contracts | `validate_svrf`, `validate_svrf_file` | `ValidationResult` with `valid`, `errors`, `warnings`, `program`, `profile`, and `policy_summary` |
| Get a yes/no validation result | `is_valid_svrf`, `is_valid_svrf_file` | `bool` |
| Traverse, export, or format | `tree.walk()`, `AstVisitor`, `tree.to_dict()`, `SvrfPrinter().emit(tree)` | Preorder nodes, visitor dispatch, a dictionary, or canonical SVRF |

Parsing is tolerant by default. A recoverable syntax problem is not a successful strict parse, and a lexical error can still abort tolerant parsing. On a parse call, `strict=True` raises on syntax recovery. On a validation call, inspect the returned diagnostics; `strict=True` also promotes selected semantic warnings. A file can parse cleanly but fail validation, for example if a rule references an undefined layer.

This example uses a bundled synthetic fixture. The root file contains an `INCLUDE` and a `CONNECT`; validation sees the three layer definitions supplied by the include:

```python
from pathlib import Path
from svrf_parser import validate_svrf_file

run_dir = Path("tests/fixtures/includes")
result = validate_svrf_file(run_dir / "root_with_layer_include.svrf",
                            run_directory=run_dir, strict=True)
assert result.valid, [d.code for d in result.diagnostics]
print([s.name for s in result.program.statements if hasattr(s, "name")])
# ['M1', 'M2', 'VIA1']
```

### Includes and symbol policy

- Validation expands standalone `INCLUDE` and `#INCLUDE` **before parsing**. An include can supply part of an expression or a rule body. Relative paths, including nested ones, use `run_directory` or the process working directory, not the including file's directory. For anonymous text, provide `run_directory` to enable expansion. Use `follow_includes=False` to retain include nodes instead.
- Cycle detection tracks active files by device and file ID when available, falling back to resolved paths. A hard link back to an active file is a cycle; including the same fragment again after it returns is allowed.
- Python normally looks for unresolved layer names in sibling files of any extension when validating a named file. It skips active inputs and reuses matches and misses within one validation run. The C CLI checks only explicit `--companion` files. Set `classify_external=False` to skip that search and keep the original diagnostic and source location. This is independent of include expansion. For an isolated audit, use both `--no-includes` and `--no-classify-external` with `audit_sample_corpus.py`.
- Both preprocessor branches remain in the AST. `#PRAGMA ENV` supplies a default for an unset environment variable in include paths; `#PRAGMA DEFENV` also covers empty values. Defaults follow source order without changing the process environment. Missing files and cycles carry source locations and include stacks.
- By default, standalone include lines inside ordinary block comments can expand. Set `include_in_block_comments=False` to disable this. Line comments, TVF function scripts, embedded filename-list arguments, and opaque or partially parsed protected blocks do not trigger include reads.
- Inside a protected macro conditional, both `INCLUDE` and `#INCLUDE` can expand. If the payload needs its enclosing macro to be understood, the resolver checks that occurrence against already-read text, without opening a file to decide whether the payload is plaintext. Including the same fragment at top level does not inherit the macro's decision.
- `unresolved_policy="strict"` is the default. With `strict=False` and `unresolved_policy="practical"`, repeated unresolved references can be grouped and a `symbol_manifest` can acknowledge known external, scalar, or layer-like names. The [example JSON manifest](examples/symbol_manifest.example.json) shows global entries and per-file rules; it is not a deck or a required input.
- Practical policy does not erase definite errors, variable-order violations, or conditional availability findings. `semantic.reference.conditional` means a name is defined on only some paths; `semantic.reference.unavailable_branch` means its definition is in a mutually exclusive branch. Separate conditionals are not evaluated as a simulation of one Calibre run.
- The validator uses the last reachable `#DEFINE` or `#UNDEFINE` for each control. Redefinition is allowed. When all paths agree on a presence or literal test, validation skips the unreachable arm; the AST and formatter retain both arms. If paths disagree or an external value is unknown, both arms remain possible.
- Standalone and expression macro calls are checked for writes, including nested calls resolved at the call site. A known write invalidates only the affected control; it does not assign a guessed value. Unknown includes, opaque bodies, unresolved calls, recursion and ambiguous parameter substitutions can invalidate earlier assumptions.

## What the tree preserves

| SVRF construct | Representation and checks |
| --- | --- |
| Rule and layer names | Compact colons, numeric components, and quoted names remain part of the name. Rule descriptions retain text and `^VARIABLE` references. |
| `LAYER MAP` | Exact selectors are integers; ranged `gds_num` and `type_num` selectors are lists of `Constraint` nodes. `internal_num` is the target layer; `target_texttype` is `None` unless supplied. |
| DRC and geometry | `INTERNAL`, `EXTERNAL`, and `ENCLOSURE` normalize to `INT`, `EXT`, and `ENC`. `GROW` and `SHRINK` retain the input and ordered directional distances in prefix or reordered forms, including chained operations. `EXPAND EDGE` can take its input after a distance. `WITH EDGE` can place its count before the second layer. |
| Connectivity and devices | `CONNECT` and `SCONNECT` accept multiline lists of quoted or qualified layer names. A hard `CONNECT` accepts up to 32 input layers and may list further inputs after its via. `SCONNECT` preserves case in the external `LINK` net name; `ABUT ALSO` applies to the no-via form. `Device` separates pins, swap lists, connection modes, netlist options, text layers, signatures, and templates. |
| Preprocessor and macros | `#UNDEFINE` retires definitions on the relevant branch. Standalone and inline `CMACRO`/`FMACRO` calls are checked against reachable definitions, including arity and recursion. `FMACRO` requires `#USING KEYWORD FMACRO`. Device macro calls may have trailing device arguments. Calls are not expanded. |
| DFM specifications | `DfmSpec` and `DfmClause` retain ordered fill, spacing, optimization, and VIA clauses; `DFM SPEC VIA` keeps `VIASHAPE`, `ENC1`, and `ENC2` dimensions. `DFM MAT` retains its continuation clauses. `DFM DV ANALYZE` requires an input layer and an `RDB` filename. |
| Local SVRF | `DFM SPEC SVRF` produces `LocalSvrf` with input names and `NODAL` flags, outputs, numeric variable defaults, parsed body, and `wrapped`/`center` flags. Visible outer variables are inherited, but unrelated outer layers are not; names defined inside do not leak out. |
| TVF and PERC | The final argument of a `TVF FUNCTION` directive is the original bracketed Tcl script, including line endings. `PERC LOAD` retains case-sensitive procedure names and parallel groups. Neither executes Tcl. |
| Protected blocks | `EncryptedBlock` keeps its opener, raw payload and the original positions of parsed statements. Inside a rule or macro, recognizable plaintext operations and conditional branches are parsed in that context. Complete decks and recoverable declarations still use the top-level grammar. Ambiguous text stays opaque; the parser does not decrypt ciphertext. |

`DFM COPY` accepts multiline input lists. Its `operands` are layers; each conversion mode is a `GeometryOption` in `modifiers`. For example, `REGION SNAP BY 0.5` has one mode with one numeric child. `CELL LIST` retains the case of the list name. Validation checks mode conflicts, arity, positive curve approximation values and known layer types.

`EDGE`, `CENTERLINE` and `TIE` convert derived error layers to edges; nested `CLUSTER` on `CENTERLINE` or `TIE` produces an error layer instead. Top-level `CLUSTER` does the reverse: it requires derived edges and produces an error layer. Known mixed input types are rejected at the offending operand. A rejected conversion does not supply an output type to downstream operations.

`LAYOUT PATH LAYER` and `LAYOUT MULTIGON LAYER` have three keywords and located layer arguments. A quoted `*` pattern matches original layer names; optional `SKEW PATH ONLY` is a single leading option. A known path or multigon survives an alias, a simple copy, or a matching `SELECT`. For example, `Flat = DFM COPY Track REGION` converts a preserving layer to ordinary polygons: `SIZE Flat BY 1` is valid where `SIZE Track BY 1` is not. Validation also checks incompatible selectors, `UID`, multiple preserving inputs without `REGION`, unmerged polygon inputs without `UNMERGED`, and multi-input copies of known singleton or net-indexed layers.

Both declarations conflict with cell flattening or pushing, cell or layer windows/exclusions, `LAYOUT MERGE ON INPUT YES`, and `SNAP OFFGRID YES`. Only path preservation conflicts with `LAYOUT WINDOW CLIP YES`. Validation marks the later statement and respects mutually exclusive preprocessor branches. It does not read layout geometry, evaluate runtime conditions, or enforce every run-mode, input-exception and results-database restriction.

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

`VIRTUAL CONNECT NAME` and `VIRTUAL CONNECT BOX NAME` preserve bare net names as `TraceName` and quoted names as `StringLiteral`. For example, `Rail:2` stays one name; `"OPEN"` is a name, not a flag. Cell and port selectors are ordered `GeometryOption` fields with source spans. `PORTS ONLY` must be last and cannot accompany `CELL`, `CELL LIST` or `OPEN`. A cell selector needs `DEPTH ALL` in the same configuration, and its named list must be an `LVS CELL LIST`, not a layout list. Either provider may follow the use. A known non-string variable cannot supply a net name. Report validation distinguishes `NO` from `YES [UNSATISFIED]` and checks known maximum counts against the positive-integer requirement. The parser does not simulate connectivity or resolve physical hcells.

For AST consumers, `VIRTUAL CONNECT REPORT` stores `YES`, `NO` and `UNSATISFIED` as ordered option arguments rather than extra directive keywords. `LVS CELL LIST` stores side qualifiers first, followed by the list name and its members. Two active lists cannot declare the same concrete cell spelling. These checks include whole directives introduced by standalone macro calls; they do not match wildcards against a layout.

`LVS REPORT PINSWAPPED` keeps each device element and optional model together in a `DeviceSelector` (`component_type`, `component_subtype`). Unquoted names are `TraceName` nodes; quoted names are `StringLiteral` nodes. `ORIGINAL SUBTYPE` requires an explicit `CCI`, `QUERY` or `XDB` option on an active `MASK SVDB DIRECTORY`. Match the full `MASK SVDB DIRECTORY` keyword sequence, not a generic `MASK` directive: the first argument is a case-preserving `StringLiteral` path, followed by `GeometryOption` flags or preprocessor branches. A directory named `QUERY` alone does not qualify. Conditional database options retain their branches; mutually exclusive options on separate branches do not conflict. The parsers do not run LVS or create a database.

In a partial deck, an explicit declaration is checked as written; a known incompatible `LAYOUT SYSTEM` suppresses preservation-dependent type findings. Write `LAYOUT PATH "LAYER"` when the input filename is literally `LAYER`.

In `NET AREA RATIO`, conditional `ACCUMULATE` and `RDB` fragments remain inside the operation as `IfDef` and `OperationClause` nodes, rather than becoming independent checks. Parenthesized `DFM DP` argument groups retain their position without claiming to validate multi-patterning options. Device argument macros preserve `DeviceAuxLayers`, conditional property names, and `HIDDEN PROPERTY` declarations. A missing closing property bracket is diagnosed without dropping the macro or the next statement.

In device macros, consecutive or nested conditional `[PROPERTY` headers can share one program and closing `]`. Only open headers receive the shared statements. An already closed empty program stays empty. Each header retains its own source range; the shared assignments retain their original locations.

In `A CONVEX EDGE == 1`, the endpoint count is in `DRCOp.constraints`. In the detailed form, `ANGLE1`, `ANGLE2`, their optional lengths (`LENGTH1`, `LENGTH2`), and `WITH LENGTH` each own their comparisons in a `GeometryOption`. A line break does not make an endpoint keyword a layer. Validation distinguishes a basic count from a pair of detailed angles and reports duplicate clauses.

For `A NOT INTERACT B SINGULAR ONLY` and `A NOT ENCLOSE RECTANGLE 2 3 ORTHOGONAL ONLY`, the selection options are in `DRCOp.modifiers`, not in the operand list or in separate rule statements. Compound operators such as `OR EDGE`, `NOT INSIDE`, and `NOT TOUCH OUTSIDE EDGE` can span lines, including blank lines and ordinary comments. Their keywords never continue through a preprocessor directive or a new assignment or rule header. Both `NOT INSIDE A B` and `A NOT INSIDE B` produce one binary operation with the same two layers.

In `DFM FILL WRAP A B OUTPUT "First" "Second"`, the inputs stay in `operands`; `OUTPUT` and its quoted names stay in `modifiers`, in order and with their spelling intact. A standalone `OUTPUT` directive on the following line remains a separate statement.

`DRC TOLERANCE FACTOR`, `FACTOR NOT` and `FACTOR NAR` store one located numeric expression. The first two require positive values; NAR accepts zero but excludes one. Each factor setting may occur once per active configuration. Mutually exclusive alternatives are allowed. A list-valued variable cannot stand for a scalar tolerance; unknown values are not assumed to be zero.

`DFM ASSERT` checks statically known numbers, layer types and scope. For a direct `CMACRO` call with a single unconditional, assertion-only definition and matching arity, `DFM ASSERT LAYERS` checks named layer arguments in the calling scope, including `NODAL` connectivity. `DFM ASSERT NUMBER` checks numeric arguments using the caller's scalar values, including integer and grid restrictions. A compact expression such as `Width-5` is one argument; `Width -5` is two. This does not expand arbitrary macro bodies.

`DFM PUZZLE ANALYZE` accepts a `TOLERANCE` list with either three rows of three distances in `WINDOWS` or the count form, such as `WINDOWS(4::0.1 DEFAULT::0.2)`. In the count form, `CENTER` reserves one position and `CORNERS` reserves four. The count must be a positive integer no larger than the number of remaining positions out of nine.

`PEX EXCEPTION SEVERITY` can downgrade or suppress a required-layer mapping diagnostic when its level is known in that branch.

Integer-only fields check the original decimal spelling, including its exponent. For example, `10e-1` is exactly one, but `1.00000000000000001` is not a valid layer number or severity and cannot downgrade a missing PEX mapping. This distinction applies to literal warning limits, mask IDs, grid offsets, line-wrap counts and selected DFM, LVS, PEX and PERC settings. Real-valued fields and arithmetic expressions retain their normal numeric evaluation.

VIA, VERTEX, WITH NEIGHBOR and WITH EDGE compare literal count bounds exactly when floating-point rounding would make them equal. For example, `> 9007199254740992 <= 9007199254740993` is not an empty interval.

For `PEX NETLIST`, `3DIC`, file selectors and report commands, an operation following a completed field keeps its layer inputs. For example, `PEX NETLIST Out DSPF LAYOUTNAMES 7 AREA < 2` ends the output request before `7`. Quoted keywords and compact path components are not treated as independent options.

`DFM SPEC FILL` resolves named stack outputs separately from shape names. Statically known stacks are checked for numbering, group limits, quoted shape names and bounded outputs. A known pattern without named outputs rejects an explicit output selector; dynamic declarations remain unresolved. The observed `DFM SPEC FILL GUIDE "name"` extension requires a quoted name to distinguish it from a specification named `GUIDE`. This is sample-based compatibility, not a claim of documented syntax.

In `First AND NOT CONNECTED Second`, the inputs stay in source order. The AST is a `DRCOp` with two layer operands and a single `NOT CONNECTED` modifier; `modifier_site(0)` locates that phrase in the original source, even through an include. `CONNECTED` and `LVSCAREFUL` are also modes, not layer names. Only the two connectivity modes mark the result as connectivity-dependent. A one-layer polygon count, such as `AND Base >= 2 < 5`, uses `constraints` instead. Validation checks mode arity and literal count bounds; it does not count polygons in a layout. Plain `A AND B` remains a `BinaryOp`. In a layer expression, `NOT A B` is the ordered difference of two inputs; it is distinct from scalar negation.

For a file beginning with `#!tvf`, a `TvfScript` node retains the full script in `content`. Its `body` contains the SVRF from consecutive, literal, top-level `tvf::VERBATIM { ... }` commands before the first command that needs Tcl evaluation. Only the extracted SVRF can supply includes. `parse_status` is `literal`, `partial`, or `opaque`. Recovery reports where static parsing stopped; strict parsing rejects a remaining Tcl command and validation does not certify a partial script. Printing the wrapper preserves its source text. No Tcl or macros are executed.

Other supported forms include Boolean and spatial layer expressions, measurements, variables and scalar arithmetic, and common layout, DRC, LVS, ERC, and PEX directives. `PATHCHK` can take a flag expression, an optional layer, and selection options such as `PORTS ALSO`. `RESOLUTION` requires positive integers. `DRCOp.modifiers` retains its list representation; `modifier_nodes` provides typed views. Recognizing a keyword does not imply validation of every option or its geometric effect.

### Reference dictionary

The [packaged dictionary](svrf_parser/svrf_spec/data/command_dictionary.json) indexes 829 reference topics. Local usage lines describe 760 distinct primary commands across 771 topics. The parser distinguishes longer commands from their prefixes: for example, `DFM PATTERN MATCH` is a layer operation and `DFM PATTERN MATCH REPORT` is a specification statement.

- Validation checks all 335 literal alternatives of 162 closed-choice commands. For another 224 distinct commands the dictionary identifies a mandatory positional prefix; this is a lower bound, not a complete grammar for their remaining arguments. Specialized parsers and validators handle additional rules separately.
- `PUSH CELL`, `EXPAND CELL`, `EXPAND CELL TEXT`, `FLATTEN CELL` and `FLATTEN INSIDE CELL` are specifications, not geometric layer operations. Cell names and string variable spellings are preserved. Wildcard cell names must be quoted; in `EXPAND CELL TEXT`, `LVS_SUPPLY` needs a target cell or `PRIMARY`. An `SVRF PROPERTY` declaration preserves its case-sensitive SVRF and OASIS names, including bare names that are also keyword abbreviations. It does not evaluate property values against a layout.
- `NET M Rail?Tap "Ground Pin"` and `M NET Rail?Tap "Ground Pin"` produce the same selection. Both placements also work for `NOT NET`. Operand zero is the layer; the remaining operands are ordered, case-preserving `StringLiteral` net names. Validation requires at least one name and does not look up net names, including `LVS_POWER_NAME` and `LVS_GROUND_NAME`, as layers. The formatter quotes the names; the parser does not evaluate their values or simulate connectivity.
- `NET INTERACT A B > 1` and `A NET INTERACT B > 1` have the same two layer operands and required constraint. In `EXPAND TEXT ? LABELS BY 2*STEP`, the question mark is a text pattern, not a ternary operator. The optional layer, distance expression, `PRIMARY ONLY`, and `CASE SENSITIVE` are preserved.
- `DFM DEFAULTS` retains the operation selector and options together. Validation distinguishes ordinary RDB defaults from GDS/OASIS, fill, and DV defaults. Both `DFM SPEC VIA REDUNDANCY` and `DFM SPEC VIA REDUNDANCY COUNT` return a `DfmSpec` with ordered clauses. Connectivity rows are preserved as syntax fragments; delimiters and target-marker placement are checked, not electrical connectivity.
- `DFM [NON] REDUNDANT VIAS` separates the input layer from the named redundancy specification. The optional hierarchy mode and the flags under `QUANTIFY` stay on the selection. `DFM REDUNDANT VIAS COUNT` requires a preceding count specification and a count constraint; a wrapped `RDB` filename belongs to that operation. Specification names preserve case but are matched case-insensitively, not looked up as layers. Validation checks reachable declarations, known nonnegative integer bounds and option conflicts. It does not run via analysis or write the report.
- `DFM PATTERN IMPORT` preserves the PMDB filename or embedded specification name as a literal, including its case. `DFM PATTERN MATCH UNMERGED` keeps the library layer or macro call separate from the output marker, layer-map selection, excluded layers, properties, traits, keys, and magnification. Its five marker keywords are `MARKER`, `BBOX_MARKER`, `MATCHED_MARKER`, `DRAWN_MARKER`, and `DONT_CARE_MARKER`.
- `DFM SPEC PATTERN MATCH LAYER_MAP` represents each explicit or implicit mapping as a `PatternMapEntry`. Maps have their own symbol namespace. `DFM PATTERN MATCH REPORT` is a rule-check directive: validation checks the count layer, not the output filename. The optional `FIXED_PROP_VALUES` flag is preserved. Parsing does not load a pattern library, execute a macro, or generate a report.
- `DRC EXECUTE LUP_GROW` has two layer operands and ordered numeric clauses. Both coordinates are required for the optional second grow. `DRCGRID` may be omitted when a variable of that name is in scope. Literal distances are checked for positivity; the parser does not perform the geometric derivation or check a layout's physical grid.
- `PRECISION` accepts one positive number or two positive integers. Numeric environment parameters retain their spelling. `LAYER DIRECTORY` accepts exactly one filename and preserves the case of an unquoted path; parsing it does not access the directory.
- The other 58 topics have no local usage line. Some refer to syntax covered elsewhere; a cross-reference is not treated as a grammar. In particular, detailed product-specific DFM DP option validation is not inferred from its name.

**Results databases.** For ordinary `DFM RDB` and its `CSG` form, the operands are input layers. The first modifier is an `RdbDestination`, not another layer. An unquoted `NULL` is different from the filename `"NULL"`. Validation checks layer references, option compatibility, and whether an omitted filename is supplied by a preceding `DFM DEFAULTS RDB FILE`. A later declaration cannot supply an earlier filename; `NOFILE` cancels a default. A default present on only some branches produces a conditional diagnostic. So does a file-only option such as `NOEMPTY` when one branch supplies a file and another supplies `NULL`. Defaults at a macro definition are not assumed to hold at its call site.

For `DFM RDB GDS` and `DFM RDB OASIS`, the destination comes first. Each `RdbLayerMapping` keeps its input layer and optional output layer number and datatype. `DEFAULT` uses the matching format's file default. A preprocessor choice between two format headers can share one table, including conditional rows, without duplicating the mappings. Filenames and quoted `PIPE` destinations are data: the parser does not open or execute them.

For a shared literal output file, validation compares hierarchy options, numeric maxima, cell prefixes and suffixes, and the prefixes of operations using `AUTOREF`. Either all writers use `METACELL` or none do. Different layers may target different subcells, but one input layer cannot span subcells or repeat a layer number and datatype in the same subcell. Default options accumulate in source order; an explicit setting overrides its own field. Mutually exclusive writers do not conflict. A conflict on only some reachable branches is a warning unless strict mode promotes it. Dynamic filenames and pipe commands are not treated as known file identities.

`DFM RDB ASCII` keeps each semicolon-terminated entry between `FORMAT SPECS` and `END FORMAT SPECS` as an `RdbAsciiSpec`: its priority order, `DBU` flag, template, and input layers stay together. An inline `RdbAsciiTemplate` retains the bracketed source, including leading whitespace and line endings. Words such as `INCLUDE` inside it are text. `FORMAT FILE` preserves a quoted filename without reading it. At least one entry must name a layer; other entries may print text only. Two operations that definitely name the same literal output file are diagnosed, but mutually exclusive branches can use the same name.

`DFM RDB DEF` separates the output filename and input layers from the backannotation options. Each `RdbDefLayerMap` records the LEF/DEF output name, object type, optional mask digits, and SVRF input layer. A mask such as `013` is not converted to the number 13. `DIEAREA` coordinate pairs, including `*`, and ordered `COMPONENTS`, `VIASTACK`, and `WIRINGMODE` options survive formatting and reparsing.

DEF validation checks mapping membership, component mask shifts, via prefixes, and incompatible output settings. Two operations may share a literal DEF filename when their input layers are disjoint or their preprocessor branches are mutually exclusive. The reference syntax says `NEWNETMODE`; one worked example uses `NETMODE`. Both parse, but validation flags the latter (a warning normally, an error in strict validation).

Validation does not read or write LEF/DEF layout files, expand environment-dependent filenames, trace every compressed layer back to its generating fill specification, or certify Calibre acceptance. Geometry and hierarchy-dependent output behavior require a layout engine.

To reproduce the inventory against an extracted reference without writing a report:

```sh
python -B coverage_analysis.py reference/toc.json --worked-examples --no-write
```

The reference dictionary contains 2,112 marked example blocks across 714 topics. With `SVRF_MANUAL_ROOT` set, the suite selects **1,621 whole blocks (76.8%) in 668 topics (93.6%)**. This covers 140/143 layer operation topics and 528/571 specification topics with marked examples. An unselected block can be a fragment, report output or another language; it is not a parser failure. Another 115 dictionary topics have no marked example block: 57 have a local usage line for deriving tests and 58 do not.

- 1,522 curated examples from 595 topics must parse and round-trip; 886 self-contained cases must also validate without diagnostics. One deliberate case-sensitivity conflict is checked for its exact error rather than counted as a clean case. Separate tests check fields, source positions, error recovery and expected diagnostics. See [the manual evidence inventory](BENCHMARK.md#operand-contracts-2026-12-28).
- 107 blocks from 90 topics contain only documented closed keyword forms. Each row must produce one directive with the expected fields and pass strict validation. Another 20 single-line blocks from 19 topics check the statement kind, argument spelling, numeric values and order for simple open-ended directives. Nine closed-choice and 19 positional blocks also appear in the curated suite. Each is counted only once.
- Set `SVRF_NATIVE_EXE` to compare C against the same inputs. **668/714 measures direct example evidence, not complete grammar or semantic conformance.** The optional inventory command counts test selections without running them or distributing reference text.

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

To run the layout-input, original-layer and extraction-warning suites together:

```sh
python -B -m unittest tests.test_layout_inputs tests.test_dual_layout tests.test_top_cell_names tests.test_original_layer_declarations tests.test_lvs_report_warnings
```

Set `SVRF_NATIVE_EXE` to check a native build on the same inputs. Set `SVRF_MANUAL_ROOT` to add the original worked examples; synthetic and negative cases require neither setting.

Run `python -B -m unittest tests.test_deep_conditions tests.test_reference_run_controls` for nested conditional statements and the six source, layout and LVS topics. Python parses and round-trips 1,200 nested statement choices in the depth regression without changing the interpreter recursion limit. Separate tests check recovery and independent copies of shared rule and property bodies at depth 200; this is not a depth guarantee for arbitrary expressions.

For parallel verification, configure the companion C build with `SVRF_PYTHON_REFERENCE` pointing to the Python checkout. Run CTest from the C checkout. Each group below can run independently:

| CTest group | Examples of what it checks |
| --- | --- |
| `reference.selection` | Original-layer declarations, guarded aliases and cycles, rule names and check selection |
| `reference.results` | Warning types and label counts, cell-list scopes, output files, result maps and report settings |
| `reference.measurements` | Primary and secondary layout inputs, text, cell and layer edits, placement, four-side enclosure rules, numeric expressions, transforms, layout windows and preserving layers |
| `reference.virtual` | Net-name spelling, cell selectors, guarded providers, report options and positive limits |
| `reference.trace` | Device parameters and programs, located selectors, property identity, programmed comparisons, case settings and the tracing cutoff |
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

To run the manual-dependent groups concurrently:

```sh
ctest --preset msvc -L worked-controls --parallel 12 --output-on-failure
```

Use the `gcc` preset for GCC. List the 42 manual-dependent groups with
`ctest --preset msvc -L worked-controls -N`. For the typed layout, LVS, PERC and PEX
directives, run the synthetic and manual groups together with
`ctest --preset msvc -R "reference[.](worked[.])?(directive-fields|pex-fields|selectors|pex-parameters|extraction-controls|dfm-specifications|comparison-controls|geometry-contracts|extraction-contracts|check-settings|extraction-models|netlist-reduction|layout-checks|comparison-settings|parasitic-settings)$" --output-on-failure`.

The device-layer group checks eight marked blocks from `DEVICE LAYER`, `LVS ANNOTATE DEVICES` and `LVS PUSH DEVICES`, including companion device declarations. Four unmarked listings and a template example with adapted comments are separate checks. Run both groups with `ctest --preset msvc -R "reference[.](worked[.])?device-layers$" --output-on-failure`.

The reduction group checks 13 marked blocks from ten `LVS REDUCE` topics. One also has a positional test. Five further programs and one fragment with an added selector come from the computation chapter and do not increase dictionary coverage. To run both reduction groups, use `ctest --preset msvc -R "reference[.](worked[.])?reduction$" --output-on-failure`.

The text group checks 16 marked blocks across nine topics, including `ATTACH`, `DRC MAP TEXT` and the port depth settings. It also checks the SVRF portions of three examples containing ellipses, without counting those as whole blocks. To run just the text suites, use `ctest --preset msvc -R "reference[.](worked[.])?text$" --output-on-failure`.

The DFM group checks two marked `DFM SPACE` examples and ten `DFM FILL` blocks, including the paired database writers. The unmarked `RECTANGLE_FILTER` example is a separate check.

The enclosure group checks two marked blocks and four unmarked listings. The trace group checks six marked `DEVICE` examples, the two device computation samples and both `HIDDEN PROPERTY` examples. The four chapter examples do not count toward the dictionary inventory. The layout group checks 25 marked blocks from six layout-edit topics. It also enables the commented `LAYOUT RENAME TEXT ORDER` switch in memory to test `DICTIONARY` without counting a second example. The density group checks 20 marked blocks: eight for `DENSITY` and twelve for `DENSITY CONVOLVE`. It also checks the unmarked `LITHO FILE` example. The macro and density groups also check the numeric arguments and density option fragments in the Macros chapter, including the commented-out negative numeric example. These prose examples are separate from the marked dictionary coverage above. Without `SVRF_MANUAL_ROOT` these groups are reported as skipped, not passed.

Substitute the `gcc` preset for a GCC build. The measurements group also checks
one deck where a single `MAG` has two independent findings and a path-width
declaration is missing. Permissive mode downgrades only the conditional
conflict; strict mode reports all three errors.

The selection group also combines a selector, an output map and a `SNAP` assignment in 96 decks. It checks statement boundaries, error locations and plaintext protected blocks, so a change that only breaks a neighboring statement is covered too.

`HOLES`, `DONUT`, `NOT DONUT`, `AREA` and `NOT AREA` layer operations now consistently return one `DRCOp`. Read the input from `operands[0]` and the comparisons from `constraints`, rather than looking for a unary operation inside a separate comparison. `AREA` needs a nonnegative area bound; `DONUT` takes optional integer hole-count bounds. For `HOLES`, `INNER`, `EMPTY` and `SINGULAR ALSO` are typed options in `modifiers`; `PRECISE` belongs to `SINGULAR ALSO` and excludes other options and area bounds. `HOLES` produces merged polygons; the other four preserve the input's merge state. Scalar measurements such as `AREA()` in property formulas are not polygon selections.

`VERTEX <= 8 Wire` and `Wire PERIM < Limit` also return a single `DRCOp`, named `VERTEX` and `PERIMETER` respectively. Read one polygon input from `operands[0]` and the ordered comparisons from `constraints`. Both require a bound. Vertex counts must be nonnegative integers; perimeters may be nonnegative real values. Both preserve the input's merge state. A formula such as `[Score = PERIMETER(Wire)]` still contains a scalar function call, not a layer selection. A source-based check verified 2,329 real `VERTEX` selections; no comparable `PERIMETER` selection was present in that corpus. No vertices are counted or lengths measured by the parser.

`Ed PATH LENGTH < Limit ANGULAR TOLERANCE <= 12` returns one `DRCOp`: `operands[0]` is the input, `constraints` holds only path-length comparisons, and the `ANGULAR TOLERANCE` modifier owns its angle comparisons in `arguments`. Both bounds use nonnegative numbers. Without an angle option, `PATH LENGTH` requires a derived edge layer; with it, a derived polygon is also valid. `NOT PATH LENGTH` accepts either derived kind with or without the option. Neither form accepts an original layer. Unknown external types are not assumed to be edges or polygons.

`Wire NOT LENGTH < Limit` and `LENGTH Wire >= 1` select individual edges. Read the single input from `DRCOp.operands[0]` and the required comparisons, including their complete source spans, from `constraints`. These operations admit original layers or sets as well as derived polygons or edges. They are not scalar `LENGTH(Wire)` calls in property formulas. The specifications `DRC TOLERANCE LENGTH`, `DRC TOLERANCE COINCIDENT EDGE` and `DRC TOLERANCE WITH EDGE` store their full head in `Directive.keywords` and one numeric expression in `arguments[0]`. A known angle must be from 0 to 180 degrees; a known distance must be nonnegative. No geometry is evaluated.

Ordinary numeric bounds can use the 12 standard math functions, including two-argument `MIN` and `MAX`. Thus `DRC TOLERANCE LENGTH ABS(-181)` reports the same angle error as a literal 181. The original expression stays in the AST. Numeric `!` is preserved in `UnaryOp.op` (layer negation remains `NOT`); it tests for zero and `~` tests for a nonpositive value; `^ % * /` share precedence and group left to right. When all reachable definitions agree, these checks can use earlier numeric variables, including local `DMACRO` declarations. They do not substitute quoted text, read environment variables or evaluate property formulas as ordinary math. Parsed reals too large or too small for a float retain their SVRF spelling when formatted; their rounded values are not used to prove a bound.

`STAMP A BY B` is a `BinaryOp`: `left` is the input and `right` supplies connectivity. With an explicit `ABUT ALSO`, a `ConstrainedExpr` wraps that same node and owns the located option. Both inputs must be original layers or layer sets, or derived polygons. The validator can reject known edge or error inputs; it cannot establish physical connectivity from a rule file alone.

`TEXT LAYER`, `PORT LAYER TEXT`, `PORT LAYER POLYGON`, `PORT LAYER MERGED POLYGON` and `DRC MAP TEXT LAYER` use the full command as `Directive.keywords`. The layer list in `arguments` now consists of located names, quoted strings or layer numbers rather than untyped words. A list can continue across lines. In `DRC MAP TEXT LAYER Labels IGNORE 7 8`, the last argument is a `GeometryOption` named `IGNORE` with its own layer list. `IGNORE` can also appear without a preceding list. A known derived layer is invalid in either list.

`TEXT DEPTH`, `PORT DEPTH`, `DRC MAP TEXT DEPTH` and `LVS BLACK BOX PORT DEPTH` keep `PRIMARY` or `ALL` in `keywords`. A numeric depth is a single expression in `arguments`. Validation checks known depths for non-negative integer values, without assuming a value for an environment variable or an unbound macro parameter. These settings describe selection; the parser does not extract layout text or construct ports.

`DFM SPACE [Via] Metal < 2 BY EXT COUNT == 0 BY LAYER Metal` selects edges from `Via`. The brackets survive formatting as an `EdgeDirectedLayer`. `DRCOp.constraints` holds only the distance bounds. `COUNT` has its own bounds and `BY LAYER` selects one of the two inputs. Both constraints must have an upper bound. Without brackets, output is an error layer by default or polygons with `REGION`. `RECTANGLE_FILTER` requires a single input, `BY INT`, one axis and `REGION`.

`DFM FILL Plan First COLOR Red COMPRESS "Cell_"` stores the specification and output names in `operands`, using `TraceName` for bare names and `StringLiteral` for quoted names. Read `COLOR`, compression options, `ENVELOPE` and `BLOCKOUT` from ordered `GeometryOption` modifiers. Only `BLOCKOUT` takes a polygon input. Validation checks static specification visibility, explicit output names in a single unambiguous definition, option combinations and positive integral versions. Dynamic macro names and conditional output lists are not guessed. The parser does not generate fill or verify that a database writer includes every hierarchy layer.

`RECTANGLES` puts the two lengths and one or two spacings in `DRCOp.operands`. Each must be positive. Its located options distinguish nonnegative offsets, a four-coordinate `INSIDE OF` window, an `INSIDE OF LAYER` polygon restriction, and `MAINTAIN SPACING`. A layer restriction and a window cannot both be present. Negative window coordinates need parentheses.

`DFM PROPERTY SINGLETON` keeps all inputs as secondary layers, followed by located options and property definitions. It accepts repeated four-coordinate windows; `CORNER` requires exactly one input. A property's constraint and `ABSOLUTE` tolerance belong to that property, not the enclosing operation. On a known virtual secondary produced by `SINGLETON` or `DFM PROPERTY NET`, `COUNT` and property access are permitted but physical geometry measurements are not. Validation uses source-order and conditional declarations; it does not generate geometry or evaluate net IDs.

`DFM PROPERTY NET` has one or more inputs, no primary layer, and zero or more `DfmPropertyDefinition` fields. Each field owns its case-sensitive label, formula, bounds and optional absolute tolerance. A complete value in a formula may be chosen by `#IFDEF`, `#IFNDEF` or `#IFDEF_EXP`: `DfmFormulaChoice` preserves both expressions and their source locations without expanding combinations. This does not imply support for arbitrary partial token sequences in either branch. A proven net-indexed layer permits `COUNT` and property access, but not geometry measurements; `NIPROPERTY` rejects a proven non-indexed source. Unknown connectivity is not inferred from an isolated file.

`LAYOUT WINDOW LAYER` and `LAYOUT WINDEL LAYER` keep their ordered original layers or layer sets as directive arguments. A raw layer number is a number, whereas a quoted number is a name. Validation checks the original layer range and visible derived definitions; it does not clip or delete geometry.

`DRAWN ACUTE`, `DRAWN ANGLED`, `DRAWN OFFGRID` and `DRAWN SKEW` are complete two-word operations. At the top level, in a rule or on the right of an assignment they produce the same `DRCOp` with no operands, bounds or modifiers. A protected block containing just these checks is recognized as plaintext; a check beside an unrelated, unrecognized line does not certify the block. The result is a derived error layer: `DFM COPY (DRAWN SKEW) EDGE` is valid, but ordinary `COPY (DRAWN SKEW)` is not. An unresolved input is not assumed to be an error layer. The parser does not read layout shapes or compute markers.

`DFM DIRECTION Wire RIGHT EXTEND BY "MiX"` returns a `DRCOp` with one polygon or edge input. The first modifier is the chosen direction. Only the seven axis-aligned choices allow `EXTEND BY`; its argument is a signed numeric expression or a case-preserving `DfmPropertyLabel`. The six angled choices also produce derived edges, but cannot take an extension. An explicit `INPLACE` flag is retained for compatibility and has no geometric effect.

Run the numeric, geometry and layout-field checks as one batch:

```sh
python -B -m unittest tests.test_numeric_expressions tests.test_dfm_size tests.test_directional_grid tests.test_reference_size_fields tests.test_transforms tests.test_reference_transforms tests.test_layout_extents tests.test_layout_cell_lists tests.test_layout_windows tests.test_stamp_direction tests.test_fill_singleton tests.test_net_property_windows tests.test_drawn_checks
```

The synthetic cases run without external inputs. Set `SVRF_MANUAL_ROOT` for the original worked examples and `SVRF_NATIVE_EXE` to check the configured C build against the same field expectations. To verify all four `DRAWN` checks together, run `python -B -m unittest tests.test_drawn_checks`. Add `tests.test_layout_extents` to the same command for `EXTENT`, `EXTENT DRAWN` and `EXTENT CELL`; that group includes 480 combinations of cell selectors, distances and line breaks.

For `LAYOUT CELL LIST`, `LAYOUT PRESERVE CELL LIST` and `PEX PRESERVE CELL LIST`, run `python -B -m unittest tests.test_layout_cell_lists`. The first directive argument is the literal list name. Following cell patterns retain their spelling, order and source ranges; `BY LAYER` instead owns real layer references. Filter options are separate nodes. List declarations, quoted `&Name` or `!&Name` patterns and both preservation statements match names case-insensitively, including forward references. The `LIST` argument to `EXTENT CELL` requires the declared spelling. The validator checks branch-dependent definitions, circular references and duplicate declarations. Quoted `"LOCAL(Name)"` denotes a private name inside a `DMACRO`; names from different macro definitions do not satisfy each other's references. Neither parser expands every invocation, executes cell-pattern regexes or computes cell membership.

`LAYOUT WINDOW CELL` (inclusion) and `LAYOUT WINDEL CELL` (exclusion) preserve literal cell spelling. For either, `LIST` takes the exact declared list name, not a variable. Read the layer and optional `PRIMARY` from the `BY LAYER` option; it cannot be combined with `ORIGINAL`. Only inclusion accepts `HALO OVER`. Only exclusion accepts `HIER PRESERVE`, and its `BY LAYER` requires `HIER`. Known halo distances must be positive. Run `python -B -m unittest tests.test_layout_windows` for the two manual examples and synthetic combinations. The parser does not evaluate layout geometry or licensing.

`X = Wire NOT WITH NEIGHBOR Gate == 1 SPACE <= Gap` is one `DRCOp`. Its ordered input layers are in `operands`, the rectangle count is in `constraints`, and the distance bounds belong to the `SPACE` geometry option. Both polarities require a count and a bounded distance. `CENTERS` owns its output and orientation options; only the positive form accepts `TIE` (error output) or `REGION` (polygon output). A restriction layer under `INSIDE OF LAYER` is distinct from a connectivity flag. Validation checks known layer types, scalar limits and conflicting modes; it does not count rectangles or infer physical nets.

`X = Wire NOT WITH WIDTH >= Lo < Hi` produces one `DRCOp` named `NOT WITH WIDTH`, not a binary `NOT`. The positive operation has the name `WITH WIDTH`. For prefix and postfix forms alike, read the single polygon input from `operands[0]` and the ordered comparisons from `constraints`. Each bound and its scalar value retain separate source ranges. Missing fields are syntax errors; validation checks known input types and interval limits without computing polygon widths.

For `X = EXTENTS Wire INSIDE OF LAYER Mask`, `operands` contains only `Wire`. The single `GeometryOption` in `modifiers` owns the restriction layer. The other modes are `SQUARES` (no arguments) and `CENTERS` (optional scalar expression). The option and its argument retain their own source spans; references to a center size are checked as scalars, not layers. Every mode returns a merged polygon layer, so its result alone cannot satisfy the unmerged-input requirement of `DFM PROPERTY MERGE`. The parser does not compute bounding boxes or adjust marker sizes.

The singular `EXTENT` describes the extent of the database or one input layer. In `EXTENT (A OR B) AND Mask`, the grouped union is its only input; the intersection is outside it. `EXTENT DRAWN` separates explicit original layers in `operands` from an `IGNORE` option's original layers. `ORIGINAL` selects all drawn layers instead of an explicit inclusion list.

`EXTENT CELL` treats cell names as case-sensitive layout data, not as layer references. Inspect its ordered `GeometryOption` nodes for `LIST`, the original/mapped mode, distances, `WITH MATCH`, and `WINDOW PRESERVE`. Distances must be positive. Quoted regexes are distinct from wildcard names; regex flags are not supported here, and `WITH MATCH` excludes regexes and distance options. The parser does not inspect layout hierarchy or perform cell matching.

For `X = (GROW A TOP BY 2) SHRINK LEFT BY 1`, the assignment owns one outer `SHRINK` whose input is the inner `GROW`. Each needs one layer and at least one directional `BY` clause. The order of directions is preserved, including under `SEQUENTIAL`. Only `GROW` with `SEQUENTIAL` permits a known negative distance, and that mode rejects a known derived edge layer. Validation does not evaluate layout geometry.

For single-path specifications such as `PERC SUMMARY REPORT`, `LVS REPORT`, and `LAYOUT TEXT FILE`, `Directive.keywords` contains the entire command and `arguments[0]` is a case-preserving string. For example, `$RunRoot/7.Log` stays one literal filename. Use `argument_site(0)` for its original spelling and range. These statements do not expand variables or open files. `INCLUDE` retains its separate resolution rules.

Ordinary `OFFGRID` stores its input layer and one or two scalar resolutions in `DRCOp.operands`. In `modifiers`, `INSIDE OF LAYER` owns the restriction layer and optional coordinate mode; each `OFFSET` owns its coordinates, its directional displacement, or both. `3 -1` is one subtraction; `3 (-1)` has two resolutions and validation flags the second. Formatting preserves the difference. Static validation checks known scalar values, layer references and incompatible options; it does not inspect layout geometry.

`OFFGRID DIRECTIONAL` stores the input and enclosing layers in `operands`. Each direction row owns its initial distance, step and optional `FACE` or `NOFACE`. A single header followed by a conditional of complete rows keeps the `IfDef` or `IfDefExp` in its ordered `modifiers`, including nested alternatives and any rows after `#ENDIF`. A block that also contains independent statements stays in the enclosing statement list.

When two alternative operation headers share following rows, `GridDirectionChoice` retains each header in its own branch and stores the shared fields once in `rows`. Validation checks repeated directions only when the fields can occur together. A direction on only some paths is a warning (an error in strict mode); none on any reachable path is an error. Distance, precision and output-layer checks use the conditions of the field or reference when known. Neither parser evaluates geometry.

`DFM DATABASE` is one directive even when its bracketed selection and repeated `ANNOTATE` pairs span lines. Its arguments include a case-preserving output directory (`StringLiteral`), a `DatabaseSelection` when present, and one `DatabaseAnnotation` per name/value pair. Repeated names and empty quoted values are preserved. `LAD` belongs to its `DEVICES` or `ALL` selector. No directory is opened, created or overwritten.

`DFM ANALYZE` keeps only the input layers in `DRCOp.operands`. The bracketed statistic is an `AnalyzeFormula` in the ordered modifiers; its expression and trailing constraints stay together after formatting. Window, boundary, cell and report options remain separate, and omitted defaults are not inserted. Validation checks known measurement layer types, capture dimensions, incompatible partitions and named result cell lists. It does not compute geometry or read or write report files.

`DFM PITCH` stores the design and region layers in `DRCOp.operands`. `MINWIDTH` and `MINSPACE` each own a scalar expression; `HORIZONTAL` or `VERTICAL` is a flag, not a layer. All three fields are required and can span lines. Use the `GeometryOption` nodes in `modifiers` for their source ranges. Validation rejects inputs already known to be edge or error layers. It does not inspect region merging or compute pitch properties.

`DFM WRAP` keeps the anchor layer and wrap count in `operands`. Mode, dimensions, optional keep-out layer, and corner and conflict settings are ordered `GeometryOption` nodes. `1D` and `2D` hold the direction; `ANCHOR_EDGES` holds both edge layers and any 45-degree option. Validation checks known input kinds, spacing, and distribution values. It does not generate fill.

`DFM READ` keeps one original input layer and a `PROPERTY` option per mapping. Each option holds a type selection, an optional GDS attribute, and a case-sensitive property name. The formatter quotes the name without changing its value. Static checks distinguish visible derived inputs from original layers and require a numeric layer ID to be an integer from 0 to 1048575. The parser does not open a layout or convert property data.

`DFM TEXT` has exactly one original input layer. Optional `PRIMARY ONLY` and required `PROPERTY` are separate `GeometryOption` entries; `PROPERTY` owns the type (`STRING`, `NUMBER` or `INVALID NUMBER`) and the case-sensitive `StringLiteral` name. In `DFM PROPERTY MERGE`, `operands[0]` is the primary layer and the remaining operands are secondary layers. `ABUT ALSO`, `MULTI` or `NOMULTI`, `EXACT`, and each bracketed `DfmPropertyDefinition` stay in `modifiers`. Validation rejects a merge when all inputs are known to be merged, not when an input's state is unknown. Neither operation reads a layout or computes property values.

`DFM TRANSITION` accepts the named-via (`USEVIAS`) and legacy enclosure/size forms. The three input layers are in `DRCOp.operands`. Ordered `TransitionClause` nodes in `modifiers` retain field ownership: each spacing table owns its rows, each range its `GOOD` quartets, and `RDB` its output options. A row with no keyword has `kind=None`. The formatter preserves grouping and via-name priority. Static checks distinguish a missing or conditional via specification, conflicting options, invalid dimensions and overlapping width ranges; they do not insert vias or simulate geometry.

`DFM SPEC VIA` keeps one or two dimensions for each of `VIASHAPE`, `ENC1`, and `ENC2`. No default height is synthesized. A missing required dimension is reported without consuming the next declaration.

`PUSH` without options remains a `UnaryOp`. With options, its single source layer is in `DRCOp.operands`; the `LOCATE` geometry option owns the target layer. `LIGHT` and `MEDIUM` are mutually exclusive, and `NOHCELLS` is a flag. Both parsers retain option order and distinguish these operations from `PUSH CELL`. Static checks can reject a known non-polygon source; they do not evaluate geometry or hierarchy.

`GROUP` keeps one string per member, including compact `?` patterns and quoted regular expressions. `name_site()` and `member_site(i)` give the original spelling, source file and range. Formatting preserves the case of rule names and the spelling of patterns. `#USING REGEXP GROUP` may appear before or after a group. Validation checks name collisions and documented regex delimiters, quoting and negation; it does not execute patterns or expand groups.

`DFM SPEC FILL` and `DFM SPEC FILL SHAPE` preserve separate signed fields when formatted. For example, `3 (-1)` is two coordinates; `3 - 1` is one subtraction. The printer keeps the necessary parentheses, including in `POLYFILL` and signed `OUTPUT` offsets. No polygon or layout is generated.

`PEX XACT CONTROL` accepts an inline bracketed program or `FILE` and a case-preserving `StringLiteral` filename. The inline argument is an `OperationClause`: `text` includes the brackets and preserves comments, quoted names and spacing. The parser checks section and field order, model and format names, net options, resistance via clauses, and the whole-line comment rule. It accepts the documented worked example with per-net settings but no explicit netlist target. It does not open the control file, run extraction or verify cross-deck prerequisites. Generic directive bracket arguments remain strings with their original spelling. Across literal TVF commands, argument text contains only the SVRF payloads joined by a newline; source ranges refer to the original script.

`PATHCHK !POWER && !GROUND` retains the two primitive conditions. Reporting, selection and name options are ordered `GeometryOption` nodes rather than loose words. In `BREAKNAME Top Core(A B)`, `Top` is a top-level net; a `PathBreakCell` holds the cell `Core` and its two nets. Names and report filenames retain case. Validation checks flag applicability, polygon report options, and wildcard use in cell names. It does not follow electrical paths, create output files or certify the connectivity of a named input layer.

`DFM ARRAY REGION` has one input layer. `EXACT`, `HORIZONTAL ONLY` or `VERTICAL ONLY`, and the size and step constraints stay on that operation, including across line breaks. Each axis owns its bounds. Validation rejects `!=`, known negative bounds, empty intervals, and spacing on the wrong axis. It does not find rectangles in a layout.

`WITH TEXT` and `NOT WITH TEXT` store the input layer, case-preserving text name, and optional text layer in `operands`. Their `modifiers` are now located `GeometryOption` nodes, not loose words: `DEPTH` owns its comparison(s) and `INSIDE OF CELL` owns the cell name. Plain `INSIDE` remains a separate geometric operation. Validation checks option order, conflicts, positive-only `UNIQUE`, proven derived text layers and whether `DEPTH` overlaps a global `LAYOUT PLACE CELL` setting. It does not run regexes, inspect layout text, or assume a flat execution mode.

`DFM CRITICAL AREA` keeps its primary input in `DRCOp.operands`. Each `S` clause becomes a `DefectRadius` with its own scalar `value` and optional `output` marker. Without a marker the default is the largest radius; the AST does not invent an `OUTPUT` token. The optional `OPENVIA` enclosure and `EXCLUDE EDGE` input are layers, not scalar parameters. Validation checks known radii, ordering, depth, mode-specific options and connectivity dependence for non-polygonal `SHORT`. It does not compute critical areas or inspect layout geometry.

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

`TraceProperty.device` retains its original string interface. The additional `selector` is a located `DeviceSelector` with separate component type and optional subtype; it is null for `TRACE PROPERTY NO`. Its ordered `TraceField` arguments keep each source property, layout property and tolerance with its own optional parameter. A balanced bracketed computation remains opaque, including statement-looking lines.

Whole-deck validation distinguishes numeric and string comparisons, and basic rules from list-specific overrides. A duplicate uses the device type, subtype, source property and optional source SPICE parameter, not the destination or tolerance. Programs with subtypes are supported. A program and a built-in comparison for the same device type can coexist only when both name different cell lists. List declarations and case settings may follow their use. Device type and subtype case follow the respective LVS comparison options with both inputs case-sensitive; primitive device names and property names compare without case. A reachable `TRACE PROPERTY NO` cuts off later comparisons on that branch.

For trace and virtual-connection checks, a standalone `CMACRO` or enabled `FMACRO` contributes whole `TRACE PROPERTY`, `LVS CELL LIST`, `VIRTUAL CONNECT` and related case settings at its call site. Arguments retain their case and quoting through nested calls; an unused definition contributes no global rule. For example, a macro that installs a comparison followed by the same explicit comparison is diagnosed at the later property. Macro declarations and calls remain separate in the AST and formatter. This check does not expand arbitrary syntax fragments, run macros inside rule checks, execute bracketed programs or infer physical cell membership.

Quote a name argument if it would otherwise start another statement. For example, `CMACRO AddTrace "Dev" Width` passes a device named `Dev`; bare `Dev` can be read as the start of a `DEVICE` declaration.

Outside the direct `DFM ASSERT NUMBER` case, pass a variable name directly: `CMACRO Take Width` is a name argument, whereas `CMACRO Take (Width * 2)` is invalid even if `VARIABLE Width 4` is in scope. A parenthesized numeric argument such as `(MAX(2, 3))` is one `MacroNumericArgument`. Its span includes the parentheses; its `expression` has its own span. The outer parentheses in `FMACRO Take((MAX(2, 3)))` delimit the argument list, not a second numeric argument. Formatting preserves the argument grouping and the original spelling of names.

A macro formal inside a numeric argument is checked after substitution. For example, if `Relay P` passes `(12 / P)` to another macro, calling `Relay` with `2` is valid, with a variable name is not, and with `0` reports `semantic.numeric.domain` at the caller. The same checks apply to inline calls and `DEVICE ... CMACRO`. In ordinary numeric fields, this diagnostic covers provable division or modulo by zero, an invalid real power, a negative square root, or a nonpositive logarithm. It does not evaluate property programs or guess a value for an unknown operand.

A call may put its macro name on the next line. A `CMACRO` with a known signature can also take additional actuals from the following lines, up to the declared count. A new assignment, rule, operation or preprocessor directive still starts separately. For a forward call or conflicting signatures, use the explicit `FMACRO` argument list to make a split across lines unambiguous. An unclosed list or numeric group is diagnosed without consuming the next assignment or rule. The same signature lookup works across verified plaintext protection blocks.

Zero is a valid tolerance. `STRING` excludes numeric tolerances and parenthesized SPICE parameters; `NO CELL LIST` excludes tolerances and computations. A scale requires both a positive factor and a quoted `UNITS` label. Only literal numeric values are range-checked.

`RECTANGLE ENCLOSURE` takes two polygon inputs. Its ordered `GeometryOption` modifiers include one or more `GOOD` or `BAD` rules. Each rule has four `EnclosureSide` arguments. Read `spacing` and the optional `metric` for each side; `OPPOSITE EXTENDED` owns its distance rather than consuming another side. Spacings must be nonnegative and strictly positive with an explicit metric. Known extension distances must be positive. `ABUT` owns the angle bounds, not the side spacings. The result is a polygon layer.

`RECTANGLE` and `NOT RECTANGLE` are single-layer `DRCOp` selections in either prefix or postfix form. Read the first side bounds from `constraints`, and the second side and aspect bounds from the `BY` and `ASPECT` geometry options. `MEASURE EXTENTS` is one option, not another operation. `ENCLOSE RECTANGLE` and its negative instead have three operands: the input layer, width and length. Validation checks known dimensions and option combinations; no polygons or edges are computed.

`NET AREA RATIO` keeps a bracketed calculation distinct from the comparison applied to its result. In the AST, look for a `BracketExpr` modifier and separate `constraints`. `OVER` and per-layer measurement qualifiers belong to the input; a `RatioReport` owns its case-sensitive output filename, report layers and limits. Validation distinguishes `AREA(layer)`, accumulated `VALUE(layer)`, and coupled `AREA()`. It does not measure layout geometry, write reports, or infer fields hidden in conditional fragments.

For `DENSITY`, `STEP 4 -1` is one subtraction; `STEP 4 (-1)` supplies a separate, invalid negative second axis. `DensityDimensions.values` preserves this difference through formatting. Validation checks positivity and even division on each statically known axis; it does not infer unknown variable values. `DensityReport.destination` preserves case in filenames and treats quoted pipe commands as data. These checks do not evaluate geometry or certify all density formulas and options.

A density calculation is a `BracketExpr` in `DRCOp.modifiers`, separate from the input layers and the comparison in `constraints`. Both a leading calculation and one after grid or report options keep their brackets. `AREA()` means window area. `AREA(layer)` must use a density input, not the `INSIDE OF LAYER` boundary. The validator checks known layer identities, empty or repeated formulas, function names and argument counts. It does not evaluate window data.

For `DENSITY CONVOLVE`, the first operand is the input. An optional marker is not an input to `AREA`. The operation requires a comparison and a `FILE`; `WINDOW` takes one dimension. `DensityFile.parameter_block` keeps a named parameter block, while `DensityFile.inline_text` retains the bracketed inline text. Inline parameters must be on lines between the brackets.

`LITHO FILE` declarations are `Directive` nodes with two keywords and two located arguments: the case-preserving `StringLiteral` name and the bracketed `OperationClause` text. Brackets inside quoted strings or comments do not close the body. Text inside it is not expanded as SVRF `INCLUDE` statements. Duplicate names are compared without ASCII case distinctions and only on overlapping preprocessor branches. A conflict on some but not all branches is a warning unless strict mode is enabled.

A convolution can refer to a later declaration. For a matching local name or inline block, static checks cover required kernel fields, mixing Gaussian and fractal kernels, nonpositive numeric fractal exponents, missing `RMAX`, `PARTIAL AUTO` without `CONVOLUTION_GRID AUTO`, and the marker/`fill_layer` pairing. Delimiter lines, comments and embedded SVRF are not kernel options. Unmatched names can denote external files: the validator does not open them, execute embedded code or validate the complete technology-file language.

Run `python -B -m unittest tests.test_density tests.test_density_macros tests.test_litho tests.test_reference_density` to check both forms. The reference tests require `SVRF_MANUAL_ROOT`.

A `DMACRO` can supply a sequence of density options without defining an operation. Its recognized option fragments are `DensityOptions` nodes; each keeps the same typed option fields used directly in `DENSITY`. A call that supplies those options is a `MacroCall` in the operation's `modifiers`, not a separate rule statement. A following `RDB` remains on that operation. A known macro that produces a complete operation remains a separate call in the rule body.

Validation combines the direct and supplied options in order, using known numeric actuals and reachable preprocessor branches. It checks grid sizes and dependencies such as `CORNER` requiring `GRADIENT`, as well as the `PRINT ONLY` and `RDB` conflict. An unresolved fragment is not used to prove that an option is missing. The AST and formatter preserve the template and the call instead of expanding unrelated rule text.

An [earlier screen of the 1,266 blocks then unselected](BENCHMARK.md#screening-the-remaining-topics) found 778 with matching trees and stable formatted output, 474 rejected by all builds, and 14 discrepancies across 12 topics. Each discrepancy was in output, a script or an illustration rather than a standalone rule. Agreement alone is not proof of correct interpretation.

The private-corpus check grades polygon coordinates against the source, not just against the other parser. Across 1,242 recognizable `POLYFILL` lists, formatting and reparsing preserved all 117,590 coordinate fields, including 888 negative values. The corpus contains no physical `PEX XACT CONTROL` declaration; its positive tests come from the manual and synthetic cases.

For `INTERNAL`, `EXTERNAL` and `ENCLOSURE` (also `INT`, `EXT`, `ENC`), `[A]` selects matching edges on A and `(A)` selects nonmatching edges. These are `EdgeDirectedLayer` operands. In contrast, `(ANGLE A == 45)` is an implicit layer definition, not a negative-edge selector: `EXT (ANGLE A == 45) < 1` normally returns an error layer. The nested expression retains the span of its parentheses. A comparison can precede or separate the operands: `EXT < 1 [A] B` and `EXT [A] < 1 B` keep the same selection and layer order. Only one input may select edges, and such a check cannot use an implicit layer definition as an input. Both distinctions survive formatting. Output type is inferred for recognized forms, not for arbitrary modifiers.

`SIZE` accepts prefix and postfix forms and keeps the distance in the `("BY", value)` modifier. `INSIDE OF` and `OUTSIDE OF` are `SizeRestriction` nodes with a polygon layer and optional positive `step`. Known distances and steps must be integral in database units. The validator uses `PRECISION` (default 1000 units per user unit), not the original-layout grid `RESOLUTION`. If a conditional or an unexpanded input leaves the scale uncertain, it does not diagnose misalignment. No layout geometry is evaluated.

`DFM SIZE` has a different grammar: one polygon input and ordered `GeometryOption` modifiers. In `BY` and `STEP`, a standalone name is a `DfmSizeName` with case-preserving `name` and its own span; it may denote a polygon property or a numeric variable. Expressions remain ordinary numeric AST nodes. At least one of those fields must supply a property: two known numbers, or a known numeric `BY` alone, are diagnosed. An unproven name is not an undefined scalar. A zero step is valid. The validator does not read property values from a layout.

`DFM HISTOGRAM` keeps the case-preserving filename in operand zero and the input layers in the remaining operands. The required `PROPERTY`, optional limits and binning, `BY CELL` flags, and repeated `COMMENT` values belong to the same operation across line breaks. The bin count must be an integer when statically known. Validation does not compute the distribution, prove property availability on every layer, or open a report file.

For ordinary `DFM PROPERTY`, `DRCOp.operands` contains only input layers. The ordered `modifiers` contain `GeometryOption` nodes and one `DfmPropertyDefinition` per bracketed definition. Read its case-sensitive `name.value`, `expression`, `negated`, `constraints`, `absolute` and optional `tolerance` rather than unpacking an assignment-shaped `BinaryOp` or `ConstrainedExpr`. A ternary is part of the expression, not the property name. Validation checks option compatibility, known layer kinds, function input membership and references to earlier properties; it does not evaluate layout or property values.

For `DFM PROPERTY SELECT SECONDARY`, read input layers from `DRCOp.operands`. Property definitions before the `DfmSelectClause` apply to clusters; its own `properties` apply to selected geometry. The clause records its target, optional derivation and independent `NOMULTI` flag. Property labels retain case. Validation checks known target names, conflicting clustering options and direct derivations in macro bodies. It does not infer geometric layer types or execute property formulas.

`DFM ALIGN` stores the primary and reference layers in `DRCOp.operands`. The orientation, `OFFSET_ONLY` flag and named distances are ordered `GeometryOption` modifiers; each distance owns its scalar expression and source range. With `MAXLENGTH`, validation rejects a statically zero `OUTSIDE BY` or `FILL_OUT`. The parser does not align layout geometry.

`DFM GROW` keeps one input layer and five ordered fields. Quoted property names retain their case; `SPACE` is numeric, and a statically known `ITERATIONS` count must be a positive integer. `DFM MEASURE` and `TDDRC` keep each width or spacing row, its bounds, metric and projection together. Only `DFM MEASURE` accepts a trailing measurement `RDB`; its case-sensitive filename, result limit and partition options belong to the operation. The parser does not open that file or compute geometry.

`SHIFT layer BY x y` stores one input layer and a `GeometryOption("BY", [x, y])`. Both offsets are scalar expressions with source positions. Negative offsets must be parenthesized; `BY 4 (-2)` has two axes, whereas `BY 4 -2` is one subtraction and lacks a second offset. Formatting retains this distinction.

`ROTATE layer BY angle` requires a numeric angle in degrees and preserves polygon or edge input type. `SNAP layer r` and `SNAP layer x y` take positive integer grids, independent of `RESOLUTION`. `SNAP Wire 5 -2` has one grid of 3; `SNAP Wire 5 (-2)` has two grids and the negative second grid is diagnosed. Neither operation computes geometry.

`DEANGLE` requires a positive deviation that is an integer multiple of one database unit under the applicable `PRECISION`. That grid restriction does not apply to the positive factor in `MAGNIFY` or the positive marker size in `EXPAND TEXT`. The latter keeps text patterns separate from the optional original layer, including when the size is a product or function call.

`DFM SHIFT` takes one input layer and a `BY` option with two scalar expressions or property labels. A qualified input such as `EDGE::wire` is a layer, not the longer `DFM SHIFT EDGE` head. `DFM DEANGLE`, `DFM MERGE` and `DFM PARTITION` produce polygon layers. `DFM MERGE` also records the merged state for later operations.

`DFM SHIFT EDGE` takes a derived edge or error layer. Brackets select edge output; plain input produces error clusters. Direction, extension, offset and end selection are ordered `GeometryOption` nodes. An explicitly quoted property is a `DfmPropertyLabel` (case preserved), not a numeric variable. Validation checks incompatible output modes and known input kinds. Negative distances that suppress runtime output are not syntax errors.

`WITH EDGE` accepts count comparisons on either side of the edge operand. They form a single interval, checked for nonnegative integer counts and contradictory bounds. `OR EDGE` requires derived edges. Among edge predicates, only touch variants accept `ENDPOINT ALSO` or `ENDPOINT ONLY`. An extra operand is reported at its own position, not parsed as another statement.

`PEX XCELL PRECEDENCE` retains `STATEMENT` or `FILE` and optional `BEST` as located options. Validation checks for multiple settings on the same preprocessing path. `PEX MAP REQUIRED` checks physical layers, not selectors or calibrated model names. `PEX FIELDSOLVER CELL_ARRAY` and `BOUNDARY` are checked for axis conflicts. `DRC SELECT RDB` and `DRC UNSELECT RDB` distinguish operation selectors from rule and group names.

Quote wildcard cell names, as required by the `PEX XCELL` syntax. For compatibility with the precedence example, the parsers also accept an attached trailing `*` on a simple unquoted name before `IDEAL`, `PRIMITIVE IDEAL` or `PCDEF [INTRINSIC]`. This exception does not extend to lists, embedded wildcards or layer names.

`PEX CORNER` preserves calibrated names and checks that the first is `typical`. When declarations cover every path to a use, validation checks `PEX CORNER CUSTOM` references and `PEX XACT CORNER` requests against those declarations. XACT retains all DP names, warns at the fourth, and checks temperature expressions. `PEX MARKER` distinguishes default and named settings. `PEX REPLACE` checks connectivity and keeps `INSIDE` separate from layer operands. `PEX IDEAL` accepts an optional resistance; `PEX IDEAL XCELL` remains a separate command. `PEX PROBE FILE`, `PEX XACT NOXREF` and `PEX GENERATE DRIVER FILE TAG` preserve filenames, replacement text and tag options as typed fields.

`PEX FIN`, `PEX ELAYER`, `PEX DEF PORT MAP`, `PEX RESISTANCE BAR VIA` and `PEX RESISTANCE OPEN LAYER` distinguish layer references from tags and DEF names. `PEX GROUND` and `PEX POWER` accept layout or source net names, including `?` patterns. Source names require `SOURCE PATH` and `SOURCE PRIMARY`. `PEX GROUND LAYER` resolves polygon layers instead of nets. `PEX BIAS PREFERRED DIRECTION` uses calibrated identifiers, while `PEX NETLIST EMIR_RES` distinguishes `ALL`, patterns and explicit layers.

`DFM EXPAND EDGE` also accepts property names in quotes. It requires at least one nonnegative inward or outward expansion. `OFFSET` allows one expansion direction; a negative offset suppresses runtime output rather than making the rule invalid. `CORNER FILL` excludes both `EXTEND BY` and `OFFSET`. The result is merged unless `UNMERGED` is specified.

`TDDRC` is a `DRCOp`, not a `Directive`. Each `SPACE` or `WIDTH` row owns its bounds and qualifiers. A preprocessor conditional containing only whole rows or reports stays in `DRCOp.modifiers`; a conditional containing only row qualifiers or report options stays on that row or report. The condition and both branches remain available in the AST. A branch containing an independent statement is not claimed as part of the operation.

Validation checks each reachable configuration: it needs a row, permits at most one trailing report, and requires `WINDOW` wherever `STEP` is active. A row or a required window present on only some paths gives a warning, promoted to an error in strict validation. Splitting a single required field across a directive boundary, for example placing the filename after `RDB` in a conditional, is not supported.

`ANGLE` and `NOT ANGLE` keep `OBTUSE`, `PATH_CENTERLINE ONLY` and the scalar `TOLERANCE` on the measured expression. Validation checks known bounds against the chosen angular range. `DFM COG` separates its input layer, distance or density criterion, capture extent, window and step, center size and literal `RDB` filename. For example, `ELLIPSEDEN` is a criterion containing bounds, not a layer; `EDGE COUNT` is valid only in that mode. Options carry source positions. Validation checks known grid dimensions and center sizes, but does not compute angles or centers of gravity or open report files.

`PEX THICKNESS layer NOMINAL value` stores a scalar; `PEX THICKNESS layer EQN [ ... ]` stores the equation. Local names and math calls preserve case, and assignments under `IF` and `ELSE` stay in their branch. Validation checks for an original layer, argument-free `width()` and `density()`, and a non-`RONLY` equation for the same layer when `EQN RONLY` is used. A nominal value is not a substitute. Neither math calls nor thickness values are evaluated.

`DFM DV` and `DFM DV INTERACT` keep each `DVPARAMS` clause on its operation. Its net layer, three property names, two default values and voltage bounds have distinct fields. Operation-only `#IFDEF` branches remain in `DRCOp.modifiers`; mixed blocks containing independent statements stay outside the operation. A parameter or required analysis report present on only some paths produces a warning (an error in strict validation). `DFM DV OVERRIDE` preserves layer priority, and `DFM DV ANALYZE` preserves the literal report filename without opening it. These checks do not compute voltages or evaluate layout geometry.

In `INSIDE CELL` and `NOT INSIDE CELL`, each name- or value-bearing modifier is a `CellFilter(kind, arguments)`. For example, `WITH PROPERTY Tag tag NOT WITH PROPERTY Spare` yields two filters, not one normalized name list. Every argument retains its own span. Cell, list and property names are not mistaken for layers. Validation checks placement-property scope, repeated negative property filters and incompatible selection modes. It does not yet resolve these names against `SVRF PROPERTY` declarations or predict which geometry a filter will select.

Omit `--no-write` to generate the local JSON matrix with the available count and selected block numbers per topic.

## Source locations and privacy

File APIs preserve line endings. AST spans use one-based lines/columns and zero-based character offsets with an exclusive end. Intermediate arithmetic nodes cover their subexpression, not just the operator. Long Python snippets share the input buffer until read; `source_text` still returns a string for a source-backed node. Validation maps locations back to their source file and include stack. If a statement ends in a different inclusion, its reported range stops at the end of the first contributing fragment. Whole-deck validation errors refer to the original root input. Formatting is canonical, not a byte-for-byte rewrite of the deck or its comments.

For a parsed `Connect`, `layer_site(i)` and `via_site()` locate an individual input or via. For a `LABEL ORDER` directive, `argument_site(i)` locates the individual name or number. The ordinary AST fields keep their scalar values. A layer supplied by an include is diagnosed in that include. A repeated `BY` is a syntax error, not a replacement for the first via. Conditional blocks can contain complete connectivity statements; a preprocessor branch splitting a single operand list is not evaluated into alternative connections.

Validation checks the priority of named connections without running layout extraction. `CONNECT` establishes priority zero. In `SCONNECT`, each lower layer must be one level below its upper layer. Two paths may reach the same layer at the same depth, but a cycle or unequal depths are errors. A lower layer cannot double as a hard-connect layer or a soft contact. A shared contact must serve the same lower priority each time. For example, after `CONNECT TOP` and `SCONNECT TOP MID BY CUT`, `SCONNECT MID BASE BY CUT` parses but fails validation at the second `CUT`; a different contact can serve that level.

In a closed set of statements, an upper layer with no incoming connection is an error even if its `LAYER` declaration exists. A donor in both arms of a condition is sufficient; one in only one possible arm produces a warning (an error under strict validation). Mutually exclusive arms do not conflict. The checker also reports incompatible known priorities or layer roles under independent switches that can be active together. It does not enumerate every switch combination, execute macros, or infer a missing connection through an unresolved include or opaque input.

With `DRC INCREMENTAL CONNECT YES` and a known physical layout (for example, `LAYOUT SYSTEM GDSII`), a mask-mode `SCONNECT` or `LABEL ORDER` is a validation error at the operation, even if the setting appears later. Mutually exclusive branches do not conflict. A missing layout format, partial enablement, or conflicting `YES`/`NO` settings can yield a warning instead; `SPICE` and `CNET` netlists and the FullScale-only `MFG` format are not checked as DRC mask inputs. `DRC INCREMENTAL CONNECT WARNING ENABLE` does not turn incremental connectivity on. In a closed deck, `DISCONNECT` warns when incremental connectivity is off, or not established on every branch. Unresolved input that could enable it is not treated as evidence that it is off. Strict validation promotes these warnings. These checks do not model layer connectivity across successive zones.

`LABEL ORDER` accepts multiline lists of numbers, quoted names and qualified names. In a closed deck, each operand must occur as a layer or via of a `CONNECT` or `SCONNECT`, not just in a `LAYER` declaration, an `ATTACH` or a `LINK` net name. Only one label order may apply in an extraction mode. A guaranteed duplicate is an error at the later statement; mutually exclusive orders are valid. Partial participation or a possible duplicate produces a warning, promoted by strict validation.

Layer identity matters: after `LAYER TOP 7`, `CONNECT 007` satisfies both `LABEL ORDER TOP` and an `SCONNECT` upper named `TOP`. Decimal original layer numbers range from 0 to 1048575; `"007"` is a name, not the number 7. The formatter preserves that distinction. A single-input `LAYER` can alias a name or an entire layer set, but connecting the set does not connect an individual member for label-order purposes.

Priority checks follow forward and chained single-input aliases. If two contacts are aliases only when a switch is on, conflicting uses under that same condition produce an error; a use outside the condition warns, and a use confined to the opposite branch is allowed. The checker refines only conditions involved in a contradiction, with a limit of 128 splits and depth 32 per connected group and use condition. Reaching the limit can miss a finding, not turn an unproved conflict into a definite one.

`First = COPY M` and `Second = M COPY` name the same copied layer for connectivity checks. In contrast, `Second = COPY First` creates another copy: connecting `First` does not make `Second` a connected input. The check follows global `COPY` chains and conditional single-input `LAYER` aliases. It does not equate arbitrary expressions that might produce the same geometry. Both placements of a single-layer `COPY` produce a `UnaryOp`; an unambiguous postfix `COPY` remains on the input's line. In prefix form its operand can start on the next line. A missing input is diagnosed at the keyword without consuming the next definition.

Extraction inputs cannot use both an original layer set and a simple member, or two unequal sets with a common member. For example, after `LAYER LEFT 1 2` and `LAYER RIGHT 2 3`, `CONNECT LEFT RIGHT` is an error at `RIGHT`; changing `RIGHT` to `2 1` makes the two sets identical and is allowed. The check follows nested and forward declarations across `CONNECT`, `SCONNECT` (including vias), `ATTACH`, and `LABEL ORDER`. Declarations alone do not conflict. A conflict in only some configurations produces a warning; unknown members are not assumed to overlap.

For a set whose membership depends on many switches, validation splits only on relevant definitions, at most 128 times and to a depth of 32 per operand and enclosing branch. At the limit, known members still count; an unresolved tail is not proof of either equality or conflict.

Without incremental DRC, a layer used by `CONNECT` or `SCONNECT` cannot itself depend on connectivity (SVRF EXT4). This includes vias. For example, after `X = NET M vdd` and `Y = COPY X`, `CONNECT A B BY Y` fails at `Y`. An applicable `DRC INCREMENTAL CONNECT YES` waives this restriction. Validation follows global geometry operands, including forward references. It distinguishes a constrained `TOUCH ... BY NET` from plain `TOUCH`, and a dimensional check using `NOT CONNECTED` from one measuring geometry alone. Text filters, net names and scalar limits are not layer references. A dependency that fails only on some reachable branches is a warning; unresolved input and bounded branch analysis can leave cases unproven.

`ATTACH text_layer target_layer` takes exactly two layer operands, which may be on different lines. Its source must be original: even `COPY` of an original layer produces a derived layer. The target may be derived. The historical AST field `Attach.net` holds the target **layer**, not a net name. Use `layer_site(0)` and `layer_site(1)` for their ranges. In a closed deck the target must participate as a layer or via of `CONNECT` or `SCONNECT`; the attachment is not itself a connection.

The primary `LAYOUT SYSTEM` format and an optional quoted OpenAccess version may also continue on the next line.

Symbol lookup and connectivity recognize the same unchanged preprocessor test even under different enclosing conditions. For example, a layer declared under `#IFDEF FEATURE` is available under a later `#IFDEF FEATURE`, but not under `#IFNDEF FEATURE`. Rule- and macro-local layers can be referenced before their assignment within that scope; a `VARIABLE` used directly must still have been declared by that point. Macro signatures are checked only on compatible branches. Complete branch pairs can establish availability at any supported nesting depth. For alternatives nested in different orders, the additional check considers up to six undecided predicates; more complex configurations can remain unproven.

`#DEFINE $mixFlag ready` and `#UNDEFINE $mixFlag` use a case-sensitive environment name distinct from `$MIXFLAG` and the rule-file name `mixFlag`. In a value, `$` is literal, not a lookup. Simple literal comparisons ignore ASCII case, including quoted values with spaces. The validator does not read the host environment, run `#IFDEF_EXP` patterns or infer `CALIBRE_VERSION`.

ASTs and diagnostics normally contain source data. Omitting positions with `tree.to_dict(include_position=False)` still exposes identifiers, filenames, and payloads. Use `tree.to_dict(redact_source=True)` for structure without source values, and `diagnostic.to_dict(redact_source=True)` for diagnostic codes, severity, and numeric positions without messages or provenance. Corpus commands redact paths, symbols, and exception text by default; `--show-private-details` is for local debugging. Review even aggregate reports before sharing. Private decks, manuals, and local-only utilities are not required for the public tests and should stay outside a distribution.

## Running tests

```sh
python -B -m unittest discover -s tests -t . -q
```

To check related topics together, select the test modules in one invocation:

```sh
python -B -m unittest -q tests.test_layout_preservation tests.test_dfm_copy tests.test_reference_dfm_copy
```

This checks declarations, copy conversions and sizing consumers together. Set
`SVRF_NATIVE_EXE` to include one C build in the comparisons. Separate MSVC
and GCC build directories can run their own CTest groups concurrently.

Corpus and manual-inventory tests skip without their external inputs; development-helper tests can also skip in a standalone checkout. To enable the input-based tests, point `SVRF_SAMPLES_DIR` at a deck or directory of valid decks, and `SVRF_MANUAL_ROOT` at the extracted SVRF User's Reference directory containing `topics.json` and `toc.json`. The manual and decks are not bundled. The C project provides an optional differential suite comparing ASTs, strict parse outcomes, round trips, diagnostics, and dialect profiles; it is not a Calibre execution test.

The [corpus report](BENCHMARK.md) compares complete syntax trees, rule bodies, and diagnostic locations across 205 files, separately from timings. Source-field and location checks matched all 37,552 simple rectangle selections and enclosures, and all 8,173 simple device comparisons, including those in literal TVF regions. Other independent checks cover layer declarations, `OR EDGE` operand pairs, RDB fields, connectivity operands and their enclosing branch. The report also compares real incremental decks with the waiver enabled and disabled in memory, and records a timing baseline for long shared derivations.

### Checking a deck or directory

```sh
python -B test_samples.py tests/fixtures/includes/root_with_layer_include.svrf --fail-on-warnings
python -B audit_sample_corpus.py tests/fixtures/includes/root_with_layer_include.svrf --run-directory tests/fixtures/includes --summary-only --fail-on-errors
```

Replace the file argument with a directory to try **every regular file recursively**, including extensionless and non-SVRF files. `test_samples.py` tests parsing, not include expansion; `--fail-on-warnings` makes recovery fail the gate. `audit_sample_corpus.py` runs validation; `--fail-on-errors` fails when a file is invalid or has errors. For an external-symbol manifest, add `--unresolved-policy practical --symbol-manifest examples/symbol_manifest.example.json` to the audit. A mixed directory is not expected to pass as an all-SVRF corpus.

## Project layout

| Location | Purpose |
| --- | --- |
| [svrf_parser/](svrf_parser/) | Parser and validation sources only: lexer, statement segmenter/CST, normalization, expression and domain parsers, AST, printer, includes, and semantic passes. |
| [Packaged specification tables](svrf_parser/svrf_spec/data/) | Keyword spellings, parser tables, operation contracts, and support profiles. Normal use does not read an external manual. |
| [tests/](tests/) | Unit, integration, and round-trip tests; [fixtures](tests/fixtures/) contain reduced synthetic inputs. |
| [test_samples.py](test_samples.py) and [audit_sample_corpus.py](audit_sample_corpus.py) | Parser and semantic corpus checks; both use [sample_corpus.py](sample_corpus.py) for file selection. |
| [baseline.py](baseline.py) and [coverage_analysis.py](coverage_analysis.py) | Optional corpus metrics, documented command inventory, and direct manual example coverage. |

The Pratt parser builds its prefix and infix dispatch registries from the packaged expression schemas. An operation such as `STAMP` uses the ordinary operation registry in a rule, an assignment or a nested expression; it does not need a second prefix-specific dispatch entry.

For typed directives, [the family registry](svrf_parser/typed_directives.py) shares command ownership across parsing, formatting and validation. Match the full head before interpreting its fields: for example, `PEX NETLIST LINEWRAP` is not an output request. The C port mirrors these families in `src/typed_directives.c`. Its generated command and operation tables can be checked against the Python package with `reference.tables`.

For parser changes, add a reduced regression under `tests/`. When a change affects a shared operation contract or the normalized AST, check the C port and its differential tests as well.
