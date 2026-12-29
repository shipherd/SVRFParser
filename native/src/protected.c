#include "internal.h"

static const char *const heads[]={
#include "protected_heads.inc"
};

static int head_compare(const void *key,const void *entry) {
    Str a=*(const Str *)key;
    const char *b=*(const char *const *)entry;
    size_t n=strlen(b),common=a.size<n ? a.size : n;
    int cmp=memcmp(a.data,b,common);
    return cmp ? cmp : a.size<n ? -1 : a.size>n;
}

static int geometry(const V *v) {
    while (is_node(v,N_ConstrainedExpr)) v=svrf_field(v,"expr");
    if (!is_node(v,N_UnaryOp) && !is_node(v,N_BinaryOp) && !is_node(v,N_DRCOp)) return 0;
    Str op=svrf_text(svrf_field(v,"op"));
    if (!op.size || !bsearch(&op,heads,sizeof(heads)/sizeof(*heads),sizeof(*heads),head_compare)) return 0;
    if (is_node(v,N_UnaryOp)) return svrf_field(v,"operand")!=NULL;
    if (is_node(v,N_BinaryOp)) return svrf_field(v,"left") && svrf_field(v,"right");
    return svrf_count(svrf_field(v,"operands")) || svrf_count(svrf_field(v,"constraints")) ||
           svrf_count(svrf_field(v,"modifiers")) || equals(op,"EXTENT") || equals(op,"EXTENT DRAWN") || drawn_check(op);
}

unsigned protected_evidence(const V *body) {
    unsigned flags=0;
    for (size_t i=0;i<svrf_count(body) && !(flags&PAY_UNKNOWN);i++) {
        const V *v=svrf_at(body,i);
        if (is_control(v) || is_node(v,N_IfExpr)) {
            flags|=is_node(v,N_IfExpr) || svrf_text(svrf_field(v,"name")).size ? PAY_DECK : PAY_UNKNOWN;
            flags|=protected_evidence(svrf_field(v,"then_body"));
            flags|=protected_evidence(svrf_field(v,"else_body"));
            const V *arms=svrf_field(v,"elseifs");
            for (size_t j=0;j<svrf_count(arms);j++) flags|=protected_evidence(svrf_at(svrf_at(arms,j),1));
        } else if (geometry(v)) {
            flags|=PAY_GEOMETRY;
            if (is_node(v,N_DRCOp) && drawn_check(svrf_text(svrf_field(v,"op")))) flags|=PAY_DECK;
        } else if (is_node(v,N_Directive)) {
            Str first=svrf_text(svrf_at(svrf_field(v,"keywords"),0));
            flags|=first.size && first.data[0]=='#' && !equals(first,"#PRAGMA") &&
                   !equals(first,"#USING") && !equals(first,"#UNDEFINE") ? PAY_UNKNOWN : PAY_DECK;
        } else flags|=svrf_typeof(v)==SVRF_NODE && is_deck_statement(((const Node *)v)->kind) ? PAY_DECK : PAY_UNKNOWN;
    }
    return flags;
}
