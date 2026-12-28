"""Validation of per-operation DFM results-database contracts."""

from . import ast
from .dfm_defaults import RDB_NO_FILE, RDB_NULL
from .numeric_expression import constant_number, integral_literal, integral_operand
from .rdb import RDB_OPTIONS
from .scalar_values import scoped_lookup
from .semantic_rdb_def import validate_def
from .symbol_availability import Availability, guarded_availability


def validate_rdb_default(validator, where, output_format, scope):
    if scope.macro_owner is not None:
        return 0  # The applicable default is determined at expansion, not at definition.
    state = validator.layout_outputs.file_state(validator, scope, output_format)
    if state == RDB_NO_FILE:
        validator.error("semantic.rdb.missing_destination", "No preceding default supplies the RDB filename", where)
    elif state & RDB_NO_FILE:
        validator.warning("semantic.rdb.conditional_destination", "The RDB filename is defined only on some branches", where)
    return state


def validate_rdb(validator, node, scope):
    if not scope.in_rule and scope.macro_owner is None:
        validator.error("semantic.rdb.scope", "DFM RDB must appear in a rule check", node)
    if node.op == "DFM RDB DEF":
        validate_def(validator, node, scope)
        return
    if node.op == "DFM RDB ASCII":
        dest = node.modifiers[0]
        if scope.in_rule and scope.macro_owner is None and "$" not in dest.value:
            paths = validator.ascii_outputs.setdefault(dest.value, set())
            status = guarded_availability(paths, scope.branch_path)
            if status == Availability.DEFINITE:
                validator.error("semantic.rdb.duplicate_output", "An earlier ASCII operation uses this output file", dest)
            else:
                if status == Availability.CONDITIONAL:
                    validator.warning("semantic.rdb.conditional_output", "An earlier branch may use this ASCII output file", dest)
                paths.add(scope.branch_path)
        if not any(s.layers for s in node.operands):
            validator.error("semantic.rdb.ascii_layers", "At least one ASCII output specification must name a layer", node)
        for spec in node.operands:
            for layer in spec.layers:
                validator._validate_value(layer, scope, context="layer")
        return
    count = len(node.operands)
    if node.op == "DFM RDB CSG" and count != 1:
        validator.error("semantic.rdb.layer_count", "CSG output requires exactly one input layer", node)
    clauses = node.modifiers[1:]
    dest = node.modifiers[0]
    inherited = 0
    if isinstance(dest, ast.RdbLayoutChoice) or node.op in {"DFM RDB GDS", "DFM RDB OASIS"}:
        validator.layout_outputs.check(validator, scope, node)
    if isinstance(dest, ast.RdbLayoutChoice):
        validator._validate_value(dest.selector, scope)
    elif dest.kind == "INHERITED":
        inherited = validate_rdb_default(validator, node, "RDB", scope)
    elif dest.kind == "DEFAULT":
        validate_rdb_default(validator, dest, node.op.split()[-1], scope)
    transition = any(c.keywords == ["TRANSITION"] for c in clauses)
    for arg in node.operands:
        validator._validate_value(arg, scope, context="layer")
    for clause in clauses:
        words = clause.keywords
        if inherited & RDB_NULL and "N" not in RDB_OPTIONS[words[0]][0]:
            if inherited == RDB_NULL:
                validator.error("semantic.rdb.default_option", "This option is unavailable with an inherited NULL destination", clause)
            else:
                validator.warning("semantic.rdb.conditional_option", "This option is unavailable on branches that inherit NULL", clause)
        if words == ["TRANSITION"] and count != 3:
            validator.error("semantic.rdb.layer_count", "TRANSITION requires exactly three input layers", clause)
        elif words in (["NODAL", "ALL"], ["NODAL", "OTHER"]):
            if transition:
                validator.error("semantic.rdb.option_conflict", "NODAL ALL and OTHER are not allowed with TRANSITION", clause)
            elif count < 2:
                validator.error("semantic.rdb.layer_count", "NODAL ALL and OTHER require multiple input layers", clause)
        elif (words in (["SAME", "CELL"], ["ABUT", "ALSO"]) and count < 2) or (
                words == ["CELL", "SPACE"] and (count != 1 or transition)):
            validator.error("semantic.rdb.layer_count", "This DFM RDB option is incompatible with the input layers", clause)
        elif words == ["MAXIMUM"] and clause.arguments:
            value, = clause.arguments
            lookup = scoped_lookup(validator.scalar_values, scope, validator.symbol_table.guards)
            limit = constant_number(value, lookup=lookup)
            if not integral_operand(value, lookup) or (limit is not None and not _whole_number(limit, 1)):
                validator.error("semantic.rdb.maximum", "MAXIMUM requires a positive integer", value)
            validator._validate_value(value, scope, context="scalar")


def validate_rdb_mapping(validator, row, scope):
    for number in (row.number, row.datatype):
        if number is not None and (not _whole_number(number.value, 0) or not integral_literal(number)):
            validator.error("semantic.rdb.layer_mapping", "Expected a nonnegative integer layer number or datatype", number)
    validator._validate_value(row.layer, scope, context="layer")


def _whole_number(value, minimum):
    return value >= minimum and (isinstance(value, int) or value.is_integer())
