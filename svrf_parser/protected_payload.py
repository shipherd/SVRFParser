"""Evidence for interpreting protected text, separate from corpus statistics."""

from . import ast
from .command_dictionary import COMMANDS, DRAWN_CHECKS
from .expression_heads import HEADS
from .operation_schema import OPERATION_SCHEMA_REGISTRY
from .svrf_constructs import is_svrf_construct
from .svrf_spec import PARSER_SPEC


GEOMETRY_HEADS = frozenset(
    {c.name for c in COMMANDS.values() if c.kind == "operation"}
    | {" ".join(words) for words in HEADS}
    | {schema.name for schema in OPERATION_SCHEMA_REGISTRY.schemas}
    | set(OPERATION_SCHEMA_REGISTRY.contracts)
    | set(PARSER_SPEC.table("unary_ops"))
    | set(PARSER_SPEC.table("measurement_ops"))
    | (set(PARSER_SPEC.table("infix_bp")) - set(PARSER_SPEC.table("arithmetic_bp")) - {"BY"})
)
HEAD_WORDS = frozenset(head.split()[0] for head in GEOMETRY_HEADS) | {"IF", "CMACRO", "FMACRO"}
DECK, GEOMETRY, UNKNOWN = 1, 2, 4


def _geometry(node):
    while isinstance(node, ast.ConstrainedExpr):
        node = node.expr
    if not isinstance(node, (ast.UnaryOp, ast.BinaryOp, ast.DRCOp)) or node.op not in GEOMETRY_HEADS:
        return False
    if isinstance(node, ast.UnaryOp):
        return node.operand is not None
    if isinstance(node, ast.BinaryOp):
        return node.left is not None and node.right is not None
    return bool(node.operands or node.constraints or node.modifiers or node.op in {"EXTENT", "EXTENT DRAWN"} or node.op in DRAWN_CHECKS)


def evidence(statements):
    """A keyword or include on one line does not certify unrelated text."""
    flags = 0
    pending = list(statements)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.IfDef):
            flags |= DECK if node.name else UNKNOWN
            pending.extend(node.then_body)
            pending.extend(node.else_body)
        elif isinstance(node, ast.IfExpr):
            flags |= DECK
            pending.extend(node.then_body)
            pending.extend(node.else_body)
            for _, body in node.elseifs:
                pending.extend(body)
        elif _geometry(node):
            flags |= GEOMETRY
            if isinstance(node, ast.DRCOp) and node.op in DRAWN_CHECKS:
                flags |= DECK  # These two words are the complete documented statement.
        elif isinstance(node, ast.Directive) and node.keywords and node.keywords[0].startswith("#"):
            flags |= DECK if node.keywords[0] in {"#PRAGMA", "#USING", "#UNDEFINE"} else UNKNOWN
        else:
            flags |= DECK if is_svrf_construct(node) else UNKNOWN
        if flags & UNKNOWN:
            break
    return flags
