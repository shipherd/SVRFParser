"""Field signatures for the legacy and named-via transition grammars."""

OP = "DFM TRANSITION"

# n: scalar, l: layer, o: optional scalar. None selects a contextual reader.
FORMATS = {}
ROOTS = set()


def _group(words, signature, *, root=False):
    fields = words.split()
    FORMATS.update(dict.fromkeys(fields, signature))
    if root:
        ROOTS.update(fields)


_group("NODAL FOLLOW1 FOLLOW2 COVERVIAS OUTPUT1 OUTPUT2 OUTPUT3 USESHAPES", "", root=True)
_group("SIZE3 MINEDGE1 MINEDGE2 SHORTEDGE1 SHORTEDGE2", "n", root=True)
_group("ENC1 ENC2", "no", root=True)
_group("DPNOTCH1 DPNOTCH2 CORNER1 CORNER2 CORNERKEEPOUT1 CORNERKEEPOUT2", "nn", root=True)
_group("DPEND1 DPEND2 EDGEWITHADJACENT1 EDGEWITHADJACENT2", "nnn", root=True)
_group("CORNERENC2 OUTERVERTEX1 OUTERVERTEX2 WITHMETAL1 WITHMETAL2", "nnnn", root=True)
_group("CORNERENCBELOW", "lnnnn", root=True)
_group("VIAMSPACE", "lllnnn", root=True)
_group("USEVIAS SPACE1 SPACE2 SPACE3 VIAENC1 VIAENC2 WIDTHENC1 WIDTHENC2 "
       "FORBIDDENPITCH1 FORBIDDENPITCH2 SPECWIDTH1 SPECWIDTH2 MINENCAREA1 MINENCAREA2 "
       "ADJACENTEDGE1 ADJACENTEDGE2 ADJACENTEND1 ADJACENTEND2 "
       "INNERVERTEX1 INNERVERTEX2 INNERVERTEXBELOW DOUBLEVIAS START RDB", None, root=True)
_group("ONLY ALL NOEMPTY NOPSEUDO SINGLE DOUBLE MOVE FILL LESSENC1 LESSENC2 NODUPLICATE", "")
_group("FSPACE", "nn")
_group("DBLSPACE PROJECT IVCORNER IVENCL", "n")
_group("GOOD", "nnnn")
_group("DENSELINEEND", "nnnnnn")
_group("RECT SQUARE STEP", "no")
_group("EUCLIDIAN METALSPACE HORIZ VERT ENDTOEND ENDTOLINE VIASPACE RANGE "
       "MAXIMUM WINDOW INSIDE BY", None)

LEGACY = {"ENC1","ENC2","SIZE3"}
COMMON = {"SPACE1","SPACE2","SPACE3","NODAL","START","OUTPUT1","OUTPUT2","OUTPUT3","RDB"}


def role(kind, index, node):
    from . import ast
    if kind=="USEVIAS" or isinstance(node,ast.StringLiteral) and kind=="RDB":
        return "literal"
    if (kind in {"VIAENC1","VIAENC2","INNERVERTEXBELOW","CORNERENCBELOW","INSIDE OF LAYER"} and index==0
            or kind=="VIAMSPACE" and index<3):
        return "layer"
    return "scalar"


def arguments(clause):
    for i, value in enumerate(clause.arguments):
        yield role(clause.kind, i, value), value


def fact_fields(op):
    from .ast import Constraint, TransitionClause
    for layer in op.operands:
        yield "layer", layer
    for field in op.modifiers:
        for clause in field.walk():
            if isinstance(clause, TransitionClause):
                for context, value in arguments(clause):
                    if context != "literal" and not isinstance(value, TransitionClause):
                        yield context, value.value if isinstance(value, Constraint) else value
