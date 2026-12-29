#include "ast_fields.h"

typedef struct {
    Doc *scratch;
    Temp *hits;
    size_t count,capacity;
} KeywordAudit;

/* Prefix and infix forms occupy different gaps. Never scan an operand for
   the parent's operator, even for nested occurrences of the same phrase. */
static int split_in_gap(KeywordAudit *audit,Str op,Pos begin,Pos end) {
    Doc *d=audit->scratch;
    if (begin.line>=end.line || begin.byte>=end.byte || end.byte>d->size) return 0;
    /* Catch lexer/allocation failures inside the visitor so svrf_walk can
       release its own stack. The original document is never a jump target. */
    if (setjmp(d->failure)) return -1;
    Parser p={.d=d};
    size_t bad,last;
    Temp *tokens=lex(d,begin,end.byte,1,&p.t,&p.n,&bad);
    if (bad) return -1;
    p.limit=p.n-1;
    size_t first=nonl(&p,0);
    while (at(&p,first,"(")) first=nonl(&p,first+1);
    const ExprHead *head=expression_head(&p,first,&last);
    int split=head && head->kind==H_NEGATIVE && equals(op,head->name) &&
              nonl(&p,last)==p.limit && p.t[first].a.line!=p.t[last-1].a.line;
    if (split) {
        if (audit->count==audit->capacity) {
            if (!audit->hits) audit->hits=temp_new(d);
            audit->capacity=doubled(d,audit->capacity,sizeof(Span));
            temp_resize(d,audit->hits,audit->capacity*sizeof(Span));
        }
        Span *items=audit->hits->data;
        items[audit->count++]=(Span){p.t[first].a,p.t[last-1].b};
    }
    temp_drop(d,tokens);
    return split;
}

static svrf_visit audit_binary(void *ctx,const V *node) {
    if (!is_node(node,N_BinaryOp)) return SVRF_VISIT_CHILDREN;
    Str op=svrf_text(BinaryOp_op(node));
    if (op.size<=4 || memcmp(op.data,"NOT ",4) || equals(op,"NOT ANGLE")) return SVRF_VISIT_CHILDREN;
    KeywordAudit *audit=ctx;
    Span left=svrf_node_span(BinaryOp_left(node)),right=svrf_node_span(BinaryOp_right(node));
    int status=split_in_gap(audit,op,svrf_node_span(node).begin,left.begin);
    if (!status) status=split_in_gap(audit,op,left.end,right.begin);
    if (status<0) {
        audit->count=SIZE_MAX;
        return SVRF_STOP;
    }
    return SVRF_VISIT_CHILDREN;
}

static int source_order(const void *x,const void *y) {
    const Span *a=x,*b=y;
    return (a->begin.byte>b->begin.byte)-(a->begin.byte<b->begin.byte);
}

size_t svrf_split_keywords(const svrf_result *result,svrf_span *out,size_t capacity) {
    if (!result || !result->root) return 0;
    Doc *scratch=calloc(1,sizeof(*scratch));
    if (!scratch) return SIZE_MAX;
    scratch->src=result->src;
    scratch->size=result->size;
    scratch->literal_joins=result->literal_joins;
    scratch->njoin=result->njoin;
    KeywordAudit audit={.scratch=scratch};
    size_t total=0;
    if (svrf_walk(result->root,audit_binary,&audit)!=SVRF_OK || audit.count==SIZE_MAX) total=SIZE_MAX;
    else if (audit.count) {
        /* Preorder is not source order for a left-associated chain. */
        Span *items=audit.hits->data;
        qsort(items,audit.count,sizeof(*items),source_order);
        for (size_t i=0;i<audit.count;i++) {
            if (i && items[i].begin.byte==items[i-1].begin.byte) continue;
            if (out && total<capacity) out[total]=items[i];
            total++;
        }
    }
    scratch->src=NULL; /* Borrowed from result. */
    svrf_free(scratch);
    return total;
}
