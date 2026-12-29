"""Verify AST fields and generated grammar tables against a Python reference checkout."""
import argparse
import json
import sys
from difflib import unified_diff
from pathlib import Path


SRC = Path(__file__).resolve().parents[1] / "src"


def check_ast_fields(nodes):
    # Kinds can be reordered independently, but field order is public in both APIs.
    layouts = {}
    expected = []
    for cls in nodes:
        # iter_fields reports inherited public slots even before __init__ supplies values.
        layout = tuple(key for key, _ in object.__new__(cls).iter_fields())
        if len(set(layout)) != len(layout):
            raise ValueError(f"Duplicate AST field in {cls.__name__}")
        layouts[cls] = layout
        fields = ", ".join(map(json.dumps, layout))
        expected.append(f"NODE({cls.__name__}, {fields})")
    actual = (SRC / "nodes.inc").read_text(encoding="ascii").splitlines()
    diff = list(unified_diff(sorted(actual), sorted(expected), "nodes.inc", "Python AST", lineterm=""))
    if diff:
        raise ValueError("\n".join(diff))
    return layouts


def ast_accessors(ast, layouts):
    # is_control() accepts these kinds for every inherited IfDef accessor.
    controls = {ast.IfDef, ast.IfDefExp, ast.GridDirectionChoice, ast.DfmFormulaChoice}
    if controls != {cls for cls in layouts if issubclass(cls, ast.IfDef)}:
        raise ValueError("Review is_control() for changed IfDef subclasses")
    prefix = layouts[ast.IfDef]
    for cls in controls:
        if layouts[cls][:len(prefix)] != prefix:
            raise ValueError(f"{cls.__name__} does not preserve the IfDef field layout")

    def fields(cls, *keys):
        layout = layouts[cls]
        return [f"AST_FIELD({cls.__name__}, {key}, {layout.index(key)})" for key in keys or layout]

    yield "numeric_fields.inc", [
        *fields(ast.NumberLiteral), *fields(ast.UnaryOp), *fields(ast.BinaryOp), *fields(ast.FuncCall)]
    yield "pp_fields.inc", [
        *fields(ast.IfDef),
        *fields(ast.GridDirectionChoice, "rows", "expression_test"),
        *fields(ast.DfmFormulaChoice, "expression_test"),
        *fields(ast.IfExpr, "then_body", "elseifs", "else_body"),
        *fields(ast.EncryptedBlock, "body", "parse_status"),
        *fields(ast.TvfScript, "body", "parse_status"),
        *fields(ast.Define),
        *fields(ast.Directive, "keywords", "arguments"),
        *fields(ast.DMacro, "name", "params", "body"),
        *fields(ast.LocalSvrf, "body"),
        *fields(ast.MacroCall, "name", "arguments"),
        *fields(ast.LayerAssignment, "expression"),
        *fields(ast.DRCOp, "op", "operands", "modifiers"),
        *fields(ast.GeometryOption, "arguments"),
        *fields(ast.RdbLayoutChoice, "selector")]


def trie_rows(root):
    """Lay out contiguous, sorted child ranges for native binary search."""
    pending = [("", root)]
    for word, branch in pending:
        first = len(pending)
        children = sorted(k for k in branch if k is not None)
        pending.extend((k, branch[k]) for k in children)
        yield word, first, len(children), branch.get(None)


def operation_tables(registry, handlers):
    # Keep the existing storage order. Only the trie determines match priority.
    specs = sorted(registry.schemas, key=lambda e: (-len(e.head_prefix), e.name))
    unused = set(handlers) - {s.parse_strategy for s in specs}
    if unused:
        raise ValueError(f"Unreachable operation handlers: {sorted(unused)}")
    indices = {}
    rows = []
    for schema in specs:
        if len(schema.head_prefix) >= 5:  # OperationSpec.words includes a NULL terminator.
            raise ValueError(f"Operation head exceeds native capacity: {schema.name}")
        indices[schema.name] = len(rows)
        head = ", ".join(map(json.dumps, schema.head_prefix))
        strategy = schema.parse_strategy
        handler = strategy if strategy in handlers else "NULL"
        rows.append(f'    {{{{{head}, NULL}}, "{schema.name}", "{strategy}", {handler}}},')
    yield "operations.inc", rows
    rows = []
    for word, first, count, schema in trie_rows(registry.heads):
        target = f"operation_specs+{indices[schema.name]}" if schema else "NULL"
        rows.append(f'    {{"{word}", {first}, {count}, {target}}},')
    yield "operation_heads.inc", rows


def tables(source):
    sys.path.insert(0, str(source.resolve()))
    from svrf_parser import ast
    from svrf_parser.svrf_constructs import SVRF_NODE_TYPES
    from svrf_parser.svrf_spec import PREPROCESSOR_SCHEMA_SPEC
    # Canonical classes only: ast also exports compatibility aliases and two base classes.
    nodes = {cls for cls in vars(ast).values() if isinstance(cls, type)
             and issubclass(cls, ast.AstNode) and cls not in (ast.AstNode, ast.Expression)}
    yield from ast_accessors(ast, check_ast_fields(nodes))
    yield "deck_statements.inc", [
        f"    case N_{name}:" for name in sorted(cls.__name__ for cls in nodes if issubclass(cls, SVRF_NODE_TYPES))]
    pp_heads = [(tag, entry) for entry in PREPROCESSOR_SCHEMA_SPEC.entries for tag in entry.tags]
    yield "pp_heads.inc", [
        f'PP_HEAD({entry.name.upper()}, "{tag}")' for tag, entry in sorted(pp_heads, key=lambda pair: pair[0])]
    from svrf_parser.command_dictionary import (COMMANDS, DRAWN_CHECKS, GUARDED_SUFFIXES, NAME_PREFIXES,
                                                PATH_SUFFIXES, _READER_SUFFIXES, _REQUIRED_SUFFIXES)
    from svrf_parser.result_limit_schema import LIMITS
    from svrf_parser.report_warnings import LABEL_TYPES, SCOPES, TYPES
    from svrf_parser.pin_reports import FLAGS
    yield "svdb_fields.inc", [
        f'SVDB({json.dumps(s.split()[0])}, {json.dumps(s.partition(" ")[2])}, {json.dumps(s)})'
        for s in FLAGS]
    phrases = {**{s: "W_TYPE" for s in TYPES}, **{s: "W_SCOPE" for s in SCOPES},
               "CELL LIST": "W_LIST", "YES": "W_SWITCH", "NO": "W_SWITCH", "ALL": "W_ALL"}
    yield "report_warning_fields.inc", [
        f'WARNING_FIELD({json.dumps(s.split()[0])}, {json.dumps(s.partition(" ")[2])}, {json.dumps(s)}, {role}, {int(s in LABEL_TYPES)})'
        for s, role in sorted(phrases.items())]
    yield "result_count_limits.inc", [
        f'COUNT({"_".join(head)}, {json.dumps(" ".join(head))}, {len(head)}, {spec.minimum}, '
        f'COUNT_{spec.scope.upper()}, {int(spec.estimate)}, {", ".join(map(json.dumps, head))})'
        for head, spec in sorted(LIMITS.items())]
    from svrf_parser.layout_exceptions import LEVELS, PATH_BLOCKED, RESERVED
    yield "layout_exception_levels.inc", [
        f'    {{"{name}", {high}, {mask}u, {sum(1 << n for n in PATH_BLOCKED.get(name, ()))}u'
        f', {sum(1 << n for n in RESERVED.get(name, ()))}u}},'
        for name, (high, mask) in sorted(LEVELS.items())]
    from svrf_parser.protected_payload import GEOMETRY_HEADS
    yield "protected_heads.inc", [f'    "{name}",' for name in sorted(GEOMETRY_HEADS)]
    yield "drawn_checks.inc", [f'    "{name}",' for name in sorted(DRAWN_CHECKS)]
    from svrf_parser.dfm_voltage import OPTIONS as VOLTAGE_OPTIONS
    from svrf_parser.transition_syntax import COMMON, FORMATS, LEGACY, ROOTS
    yield "transition_fields.inc", [
        f'TR({k}, {json.dumps(sig) if sig is not None else "NULL"}, {int(k in ROOTS)}, '
        f'{int(k in ROOTS-COMMON-LEGACY)})' for k,sig in sorted(FORMATS.items())]
    from svrf_parser.property_fields import LABEL_INDEX, LAYER_FUNCTIONS, MEASUREMENTS
    yield "property_functions.inc", [
        f'    {{"{name}", {int(name in LAYER_FUNCTIONS)}, {LABEL_INDEX.get(name,-1)}}},'
        for name in sorted(LAYER_FUNCTIONS | LABEL_INDEX.keys())]
    yield "dfm_measurements.inc", [
        f'    {{"{name}", {minimum}, {"|".join("(1u<<GRID_"+k.upper()+")" for k in kinds) or "0"}}},'
        for name,(minimum,kinds) in sorted(MEASUREMENTS.items())]
    from svrf_parser.pex_thickness import PRECEDENCE
    yield "equation_ops.inc", [f'    {{"{op}",{bp}}},' for op,bp in sorted(PRECEDENCE.items())]
    yield "voltage_options.inc", [
        f'    {{"{key}", {mask}, VP_{shape.upper()}, {{{", ".join(map(json.dumps, key.split()))}, NULL}}}},'
        for key, (mask, shape) in sorted(VOLTAGE_OPTIONS.items(), key=lambda v: (-len(v[0].split()), v[0]))]
    from svrf_parser.operation_schema import CONNECTIVITY_DEPENDENCY, SELECTION_CONTRACTS, SCALAR_SELECTION_MEASURES
    yield "selection_measures.inc", [
        f'    {{"{name}", PM_{c.selection_measure.upper()}, {int(bool(c.min_constraints))}, {int(name in SCALAR_SELECTION_MEASURES)}}},'
        for name,c in sorted(SELECTION_CONTRACTS.items())]
    yield "connectivity_ops.inc", [f'    {{"{op}", CD_{role.upper()}}},'
                                   for op,role in sorted(CONNECTIVITY_DEPENDENCY.items())]
    from svrf_parser.typed_directives import CONFIGURATION_CHECKS, FAMILIES, MODULES
    if len(FAMILIES) != sum(len(module.HEADS) for module in MODULES):
        raise ValueError("Multiple typed directives claim the same head")
    families = {" ".join(head): family.__name__.rsplit(".", 1)[1] for head, family in FAMILIES.items()}
    for name in families:
        if name not in COMMANDS or COMMANDS[name].route != "statement":
            raise ValueError(f"Unreachable typed directive: {name}")
    yield "typed_families.inc", [f"FAMILY({family})" for family in sorted(set(families.values()))]
    check_names = {
        "layout_curves": "layout_circles", "lvs_spice_parameters": "lvs_spice_renames",
        "pex_fieldsolver": "pex_fieldsolver_boundaries", "pex_scale": "pex_magnify",
        "lvs_spice_cells": "lvs_mos_pairs",
    }
    if not CONFIGURATION_CHECKS.keys() <= set(MODULES):
        raise ValueError("Unregistered directive owns a configuration check")
    checks = [m.__name__.rsplit(".", 1)[1] for m in CONFIGURATION_CHECKS]
    # The Python validator dispatches this check outside the typed registry.
    checks.append("lvs_spice_cells")
    yield "typed_checks.inc", [
        f"CONFIG_CHECK({k}, check_{check_names.get(k, k)})" for k in checks if k != "pex_vias"]
    typed = []
    # Include context-specific spellings without adding reference topics.
    from svrf_parser.command_dictionary import SINGLE_SETTINGS, _TRIE, _RECOVERY_TRIE
    single_settings = []
    guards = []

    def dictionary_rows(root):
        for index, (word, first, count, cmd) in enumerate(trie_rows(root)):
            name = json.dumps(cmd.name) if cmd else "NULL"
            forms = json.dumps(";".join(" ".join(f) for f in cmd.forms)) if cmd and cmd.forms is not None else "NULL"
            route = "M_" + cmd.route.upper() if cmd and cmd.route else "M_NONE"
            row = f'    {{"{word}", {first}, {count}, {name}, {forms}, {route}, {cmd.min_args if cmd else 0}}},'
            yield index, cmd, row

    rows = []
    for index, cmd, row in dictionary_rows(_TRIE):
        if cmd and cmd.name in SINGLE_SETTINGS:
            if cmd.route not in {"closed", "filename"}:
                raise ValueError(f"Not a closed choice or path: {cmd.name}")
            single_settings.append(f"    [{index}] = {len(single_settings)+1}, /* {cmd.name} */")
        if cmd:
            flags = [flag for flag, heads in (("GUARD_SUFFIX", GUARDED_SUFFIXES), ("GUARD_PATH", PATH_SUFFIXES),
                                              ("GUARD_PREFIX", NAME_PREFIXES), ("GUARD_REQUIRED", _REQUIRED_SUFFIXES),
                                              ("GUARD_READER", _READER_SUFFIXES))
                     if cmd.name in heads]
            if flags:
                guards.append(f'    [{index}] = {" | ".join(flags)}, /* {cmd.name} */')
        if cmd and cmd.name in families:
            typed.append(f"    case {index}: return &family_{families[cmd.name]}; /* {cmd.name} */")
        rows.append(row)
    yield "dictionary.inc", rows
    yield "recovery_heads.inc", [row for _, _, row in dictionary_rows(_RECOVERY_TRIE)]
    yield "command_guards.inc", guards
    if len(single_settings) != len(SINGLE_SETTINGS):
        raise ValueError("Unreachable single-occurrence command")
    yield "single_settings.inc", [
        f"enum {{ SINGLE_SETTING_COUNT={len(single_settings)} }};",
        "static const unsigned short setting_ids[sizeof(trie)/sizeof(*trie)]={",
        *single_settings, "};"]
    yield "typed_heads.inc", typed
    from svrf_parser.expression_heads import HEADS, TRIE as expr_trie
    from svrf_parser.edge_selection import MODES
    yield "edge_pairs.inc", [f'    {{"{op}", EDGE_PAIR_{mode.upper()}}},' for op, mode in sorted(MODES.items())]
    rows = []
    for word, first, count, terminal in trie_rows(expr_trie):
        kind, words = terminal or ("none", ())
        name = json.dumps(" ".join(words)) if words else "NULL"
        rows.append(f'    {{"{word}", {first}, {count}, H_{kind.upper()}, {name}}},')
    yield "expression_heads.inc", [f"const unsigned expression_head_words={max(map(len, HEADS))};",
                                   "static const ExprHead expr_trie[]={", *rows, "};"]
    from svrf_parser.dfm_defaults import PATTERNS
    from svrf_parser.cell_selection import CELL_CLAUSES
    yield "cell_filters.inc", [
        f'    {{"{head}", CF_{CELL_CLAUSES[head].upper()}, {{{", ".join(map(json.dumps, head.split()))}, NULL}}}},'
        for head in sorted(CELL_CLAUSES, key=lambda head: (-len(head.split()), head))]
    yield "defaults.inc", [
        f'    {{"{target}", {len(pattern.split())}, {{{", ".join(map(json.dumps, pattern.split()))}}}}},'
        for target, patterns in PATTERNS.items() for pattern in patterns]
    from svrf_parser.pattern_match import PATTERN_OPTIONS, PATTERN_TRAITS
    yield "pattern_options.inc", [
        "static const struct { const char *key; PatternShape shape; } options[]={",
        *(f'    {{"{k}", PM_{v.upper()}}},' for k, v in sorted(PATTERN_OPTIONS.items())),
        "};", "static const char *const traits[]={" + ", ".join(map(json.dumps, sorted(PATTERN_TRAITS))) + "};"]
    from svrf_parser.rdb import RDB_OPTIONS
    slots = sorted({row[3] for row in RDB_OPTIONS.values()} - {""})
    assert len(slots) <= 32
    yield "rdb_options.inc", [
        f'    {{"{key}", "{modes}", RB_{shape.upper()}, "{tail}", {1 << slots.index(slot) if slot else 0}u}},'
        for key, (modes, shape, tail, slot) in sorted(RDB_OPTIONS.items())]
    from svrf_parser.rdb_def import DEF_GROUPS, DEF_OPTIONS
    yield "rdb_def_options.inc", [
        "static const DefOption def_options[]={",
        *(f'    {{"{key}", D_{shape.upper()}, "{values}"}},'
          for key, (shape, values) in sorted(DEF_OPTIONS.items())), "};",
        *(f'static const char {group}[]="{values}";' for group, values in sorted(DEF_GROUPS.items()))]
    from svrf_parser.dfm_spec_parser import _CLAUSE_HEADS, _MAT_HEADS, _MIN_ARGUMENTS, _VARIANTS
    from svrf_parser.operation_expression_handlers import _CELL_MODIFIERS
    from svrf_parser.text_selection import HEADS as _TEXT_MODIFIERS
    from svrf_parser.perc_parser import _CLAUSE_WORDS
    from svrf_parser.semantic_symbols import (_SEMANTIC_REFERENCE_SKIP_NAMES, _SVRF_KEYWORDS,
                                              _DIRECTIVE_HEADS, _DRC_MODIFIERS)
    from svrf_parser.semantic_directives import _DIRECTIVE_MIN_ARGUMENTS, _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS
    grammar = source / "svrf_parser" / "svrf_spec" / "data"
    words = json.loads((grammar / "keywords.json").read_bytes())
    tables = json.loads((grammar / "parser_tables.json").read_bytes())["tables"]
    tables.update(cell_modifier=_CELL_MODIFIERS, text_modifier=_TEXT_MODIFIERS, skip_reference=_SEMANTIC_REFERENCE_SKIP_NAMES,
                  perc_clause=_CLAUSE_WORDS, fill_variant=_VARIANTS,
                  fill_clause={ws[0] for ws in _CLAUSE_HEADS},
                  mat_clause={ws[0] for ws in _MAT_HEADS})
    roles = {word: set(flags) for word, flags in words["keyword_registry"].items()}
    for key, values in tables.items():
        for word in values:
            roles.setdefault(word, set()).add(key)
    flags = sorted(set().union(*roles.values()))
    from svrf_parser.push import WORDS as PUSH_WORDS
    flags.append("push_word")  # Keep the existing keyword masks stable.
    for word in PUSH_WORDS:
        roles.setdefault(word,set()).add("push_word")
    from svrf_parser.directional_sizing import WORDS as DIRECTIONAL_SIZE_WORDS
    flags.append("directional_size_word")
    for word in DIRECTIONAL_SIZE_WORDS:
        roles.setdefault(word,set()).add("directional_size_word")
    from svrf_parser.extents import WORDS as EXTENTS_WORDS
    flags.append("extents_word")
    for word in EXTENTS_WORDS:
        roles.setdefault(word,set()).add("extents_word")
    from svrf_parser.width_selection import START as WIDTH_START
    flags.append("width_start")
    for word in WIDTH_START:
        roles.setdefault(word,set()).add("width_start")
    from svrf_parser.neighbor import START as NEIGHBOR_START
    flags.extend(("neighbor_start", "neighbor_secondary"))
    for word in NEIGHBOR_START:
        roles.setdefault(word,set()).add("neighbor_start")
    roles.setdefault("NEIGHBOR",set()).add("neighbor_secondary")
    from svrf_parser.operation_sites import SELECTION_NEGATABLE, SELECTION_WORDS
    from svrf_parser.single_layer_selection import START as SELECTION_START
    for name, items in (("selection_start",SELECTION_START), ("selection_word",SELECTION_WORDS), ("selection_negatable",SELECTION_NEGATABLE)):
        flags.append(name)
        for word in items:
            roles.setdefault(word,set()).add(name)
    assert len(flags) <= 64
    mask = {key: 1 << i for i, key in enumerate(flags)}
    yield "flags.inc", [f"#define F_{key.upper()} UINT64_C({mask[key]})" for key in flags]
    aliases = words["keyword_aliases"]
    assert expr_trie.keys() <= (roles.keys() | aliases.keys())
    lines = []
    for word in sorted(roles.keys() | aliases.keys()):
        canonical = aliases.get(word, word)
        bits = sum(mask[key] for key in roles[canonical])
        bp = tables["infix_bp"].get(canonical, 0)
        lines.append(f'    {{"{word}", {{"{canonical}", UINT64_C({bits}), {bp}}}}},')
    yield "words.inc", lines
    from svrf_parser.operation_handlers import NAMED_OPERATION_PARSERS
    from svrf_parser.operation_schema import OPERATION_SCHEMA_REGISTRY
    yield from operation_tables(OPERATION_SCHEMA_REGISTRY, NAMED_OPERATION_PARSERS)
    contracts = sorted(OPERATION_SCHEMA_REGISTRY.contracts.items())
    clauses, grammars = [], []
    for name, contract in contracts:
        groups = contract.positive_scalar_groups
        if not groups:
            continue
        start = len(clauses)
        if any(role != "layer" for role in contract.operand_roles):
            raise ValueError(f"Non-layer operand in scalar grammar: {name}")
        for group in groups:
            keys = group.keys
            if not keys:
                raise ValueError(f"Empty scalar group: {name}")
            for j, key in enumerate(keys):
                default = group.default_variable if j == 0 else None
                skip = len(keys) if j == 0 and (group.optional or default) else 0
                clauses.append(f'    {{"{key}", {skip}, {json.dumps(default) if default else "NULL"}}},')
        grammars.append(f'    {{"{name}", {len(contract.operand_roles)}, {len(clauses)-start}, scalar_clauses+{start}}},')
    yield "scalar_clauses.inc", ["static const ScalarClause scalar_clauses[]={", *clauses, "};",
                                 "static const ScalarGrammar scalar_grammars[]={", *grammars, "};"]
    lines = []
    for mode, heads in (("DFM_FILL", _CLAUSE_HEADS), ("DFM_MAT", _MAT_HEADS)):
        for head in sorted(heads, key=lambda ws: (-len(ws), ws)):
            words = ", ".join(json.dumps(w) for w in head)
            lines.append(f'    {{{mode}, {_MIN_ARGUMENTS.get(head[0], 0)}, {{{words}, NULL}}}},')
    yield "clauses.inc", lines
    roles_c = {"layer": "R_LAYER", "scalar": "R_SCALAR", "literal": "R_LITERAL",
               None: "R_GENERIC"}
    lines = []
    for name, c in contracts:
        if len(c.operand_roles) > 3:  # Contract.roles
            raise ValueError(f"Too many native operand roles: {name}")
        roles = ", ".join(roles_c[r] for r in c.operand_roles) or "R_GENERIC"
        code = f'"semantic.{name.lower().replace(" ", "_")}.arity"' if c.max_operands is not None else "NULL"
        lines.append(f'    {{"{name}", {c.min_operands or 0}, {c.min_constraints or 0}, '
                     f'{c.min_modifiers or 0}, {int(c.requires_content)}, '
                     f'{{{roles}}}, {roles_c[c.single_operand_role]}, '
                     f'{roles_c[c.variadic_operand_role]}, {c.max_operands or 0}, {code} }},')
    yield "contracts.inc", lines
    lines = []
    for keys in sorted(_DIRECTIVE_MIN_ARGUMENTS.keys() | _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS.keys()):
        mask = sum(1 << n for n in _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS.get(keys, []))
        lines.append(f'    {{"{" ".join(keys)}", {_DIRECTIVE_MIN_ARGUMENTS.get(keys, 0)}, {mask}}},')
    yield "directive_counts.inc", lines
    yield "skip_names.inc", [f'    "{word}",' for word in sorted(
        set(_SEMANTIC_REFERENCE_SKIP_NAMES) | _SVRF_KEYWORDS | _DIRECTIVE_HEADS | _DRC_MODIFIERS)]
    from svrf_parser.dialect_profile import DIALECT_PROFILE_REGISTRY as profiles
    from svrf_parser.feature_spec import SUPPORT_NOTICE_REGISTRY as notices
    entries = sorted((*profiles.ast_profiles, *profiles.directive_profiles, *profiles.operation_profiles),
                     key=lambda e: e.name)
    dialects = sorted({v for e in entries for v in e.dialects})
    families = sorted({e.family for e in entries})
    tags = sorted({v for e in entries for v in e.tags})
    yield "profile_groups.inc", [
        f'static const char *const {name}[] = {{{", ".join(map(json.dumps, items))}}};'
        for name, items in (("dialects", dialects), ("families", families), ("tags", tags))]
    lines = []
    for e in entries:
        keys = getattr(e, "keywords", getattr(e, "head_prefix", ()))
        kind = getattr(e, "node_type", "Directive" if hasattr(e, "keywords") else "DRCOp")
        notice = notices.get(e.name)
        msg = json.dumps(notice.message) if notice and notice.emit_warning else "NULL"
        dmask = sum(1 << dialects.index(v) for v in e.dialects)
        tmask = sum(1 << tags.index(v) for v in e.tags)
        assert max(dmask.bit_length(), tmask.bit_length(), len(families)) <= 64 and len(keys) < 6
        lines.append(f'    {{"{e.name}", N_{kind}, {{{", ".join([*map(json.dumps, keys), "NULL"])}}}, '
                     f'{len(keys)}, UINT64_C({dmask}), {families.index(e.family)}, UINT64_C({tmask}), '
                     f'{int(e.support_level != "full")}, {msg}}},')
    yield "profile.inc", lines


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--generate", action="store_true")
    args = parser.parse_args()
    header = b"/* Generated from specification data; see tests/check_tables.py. */\n"
    for filename, entries in tables(args.reference):
        rows = ("\n".join(entries) + "\n").encode("ascii")
        dest = SRC / filename
        actual = dest.read_bytes().replace(b"\r\n", b"\n") if dest.exists() else None
        if actual == header + rows:
            continue
        if args.generate:
            dest.write_bytes(header + rows)
        else:
            raise SystemExit(f"stale grammar table: {filename}")
