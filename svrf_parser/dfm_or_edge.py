"""DFM OR EDGE: combine layer inputs with an optional edge selection."""

from . import ast, measurement_fields as fields
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .rule_groups import closed_string
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM OR EDGE"
FIELDS = {"CONFLICTS", "BOTH"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _selector(p, i):
    if not fields.head(p, i, FIELDS) or p.tokens[p._next_non_newline_index(i+1)].raw in {":", "::"}:
        return False
    if not fields.keep_infix_line(p, i, OP):
        return True
    # COPY with its own input and a new DFM command are not infix tails.
    if p.tokens[i+1].value == "DFM":
        return match_tokens(p.tokens, i+1) is not None
    arg = p.tokens[i+2]
    return (p.tokens[i+1].value == "COPY" and p._segmenter.can_start_expression_token(arg)
            and not p._field_definition(i+2)
            and not (arg.type == T.IDENT and arg.value in p._segmenter.config.infix_words))


def _typed_name_end(p, start):
    i = start + 1 if p.tokens[start].raw == "$" else start
    typed = p.tokens[start].type == T.NUMBER or fields.head(p, start, FIELDS)
    while p.tokens[i].type in NAME_PART_TYPES:
        if p.tokens[i].type == T.STRING:
            typed = True
            if not closed_string(p.tokens[i].raw):
                p.pos = i
                p._field_error("Unterminated quoted layer name", i)
        sep = p._next_non_newline_index(i+1)
        if sep == p._ternary_separator or p.tokens[sep].raw not in {":", "::"}:
            return i+1 if typed else start
        i = p._next_non_newline_index(sep+1)
        if p.tokens[i].type not in NAME_PART_TYPES:
            p.pos = sep
            p._field_error("Incomplete qualified layer name", sep)
        # A wrapped suffix must not take the first word of the next statement.
        if i != sep+1 and (p._field_definition(i) or fields.next_field_infix(p, i) or
                           p.tokens[i+1].raw not in {":", "::"} and match_tokens(p.tokens, i)):
            t = p.tokens[sep]
            raise ParseError("Incomplete qualified layer name", t.line, t.col, t,
                             recovery_end=i, recovery_limit=i)
    return start


def parse(p, loc, op_name) -> ast.DRCOp:
    layers, modifiers = [], []
    try:
        while True:
            i = p._next_non_newline_index()
            if p.tokens[i].raw == "[":
                p.pos = i
                fields.reject_bracket_field(p, op_name)
            if p.tokens[i].raw in _CMP:
                p.pos = i
                p._field_error("Unexpected constraint after " + op_name, i)
            if _selector(p, i):
                p.pos = i
                if not layers or modifiers:
                    message = op_name + (" requires an input layer" if not layers else
                                         " accepts only one of CONFLICTS or BOTH")
                    if p._field_starts_statement(i+1):
                        t = p.tokens[i]
                        raise ParseError(message, t.line, t.col, t, recovery_end=i+1, recovery_limit=i+1)
                    p._field_error(message, i)
                p.pos = i + 1
                modifiers.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
                continue
            if modifiers:
                break
            end = _typed_name_end(p, i)
            # The expression parser reads a leading string or number as a
            # standalone literal. In a qualified name it is only one part.
            if (end > i+1 and p.tokens[i].type in NAME_PART_TYPES and not p._field_definition(i)
                    and not (p.tokens[end].raw == "(" and p.tokens[end-1].end_offset == p.tokens[end].offset)):
                if fields.keep_infix_line(p, i, op_name, None if layers else "an input layer"):
                    break
                name = name_from_span(p.tokens, i, end)
                p.pos = end
                layers.append(p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i))
                continue
            # Bound recovery before an incomplete group can take the next definition.
            if p.tokens[i].raw == "(" and fields.atom_end(p, i) is None:
                p.pos = i
                p._field_error("Expected ) after " + op_name + " input", i)
            # A directive prefix such as MASK is a layer when the flag follows it.
            optional = bool(layers)
            if (p.tokens[i].type == T.IDENT and p._starts_line_statement_at(i)
                    and fields.head(p, p._next_non_newline_index(i + 1), FIELDS)
                    and not p._segmenter.starts_operation_at(i) and not match_tokens(p.tokens, i)):
                p.pos = i
                optional = False
            layer = fields.argument(p, FIELDS, op_name, "an input layer", layer=True, bp=35,
                                    optional=optional, keep_next=True)
            if layer is None:
                break
            layers.append(layer)

        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, layers, [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise


def validate(v, op, scope):
    from .offgrid import layer_type

    for layer in op.operands:
        if isinstance(layer, ast.StringLiteral) and not layer.value:
            v.error("semantic.dfm_or_edge.layer_name", "Expected a nonempty layer name", layer)
        elif layer_type(v, scope, layer) == "invalid":
            v.error("semantic.dfm_or_edge.layer_kind", "Invalid original layer number", layer)
