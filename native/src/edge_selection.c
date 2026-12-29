#include "measurement_fields.h"

typedef struct { const char *name; EdgePair mode; } EdgeHead;
static const EdgeHead *edge_head(Str op) {
    static const EdgeHead modes[]={
#include "edge_pairs.inc"
    };
    if (op.size<7 || memcmp(op.data+op.size-5," EDGE",5)) return NULL;
    for (size_t i=0;i<sizeof(modes)/sizeof(*modes);i++)
        if (equals(op,modes[i].name)) return &modes[i];
    return NULL;
}

EdgePair edge_pair_mode(Str op) {
    const EdgeHead *head=edge_head(op);
    return head ? head->mode : EDGE_PAIR_NONE;
}

void with_edge(Parser *p,V *op) {
    static const char *const fields[]={NULL};
    V *bounds=get(op,"constraints"),*args=get(op,"operands");
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    for (int i=0;i<2;i++) {
        measure_bounds(p,bounds,fields,"WITH EDGE",MEASURE_NUMERIC);
        V *layer=measure_arg(p,fields,LAYER,50,MEASURE_KEEP_NEXT,"WITH EDGE",i ? "an edge layer" : "a polygon layer");
        add(p->d,args,layer);
    }
    measure_bounds(p,bounds,fields,"WITH EDGE",MEASURE_NUMERIC);
    measure_resume(p);
}

void check_edge_tail(Parser *p,V *v) {
    static const char *const endpoint[]={"ENDPOINT",NULL};
    if (is_node(v,N_ConstrainedExpr)) v=get(v,"expr");
    if (!is_node(v,N_BinaryOp) && !is_node(v,N_DRCOp)) return;
    Str op=svrf_text(get(v,"op"));
    const EdgeHead *head=edge_head(op);
    if (!head) return;
    Parser view;
    size_t i=field_peek(p,&view);
    view.i=i;
    if (measure_key(&view,i,endpoint) && !next_layer_infix(&view))
        measure_issue(p,join(p->d,lit("Unexpected ENDPOINT after "),op),i);
    /* A quoted, numeric or grouped layer can open the next infix touch check. */
    operation_lookahead(p,&view);
    size_t end=measure_atom_end(&view,p->i),head_end;
    const ExprHead *next=end==SIZE_MAX ? NULL : expression_head(&view,end,&head_end);
    if (!next || edge_pair_mode(lit(next->name))!=EDGE_PAIR_TOUCH) measure_no_extra_field(p,head->name);
    measure_resume(p);
}

void validate_edge_pair(Doc *d,V *v,EdgePair mode,GridLookup layer,void *ctx) {
    for (size_t i=0;i<2;i++) {
        V *arg=is_node(v,N_DRCOp) ? (V *)svrf_at(get(v,"operands"),i) : get(v,i ? "right" : "left");
        if (!arg) continue;
        GridKind kind=layer(ctx,arg);
        if (kind==GRID_UNKNOWN) continue;
        if (mode==EDGE_PAIR_UNION && kind!=GRID_EDGE) {
            diagnostic(d,"semantic.or_edge.layer_kind",lit("OR EDGE requires derived edges"),SVRF_ERROR,svrf_value_span(arg));
        } else if (mode==EDGE_PAIR_COUNT && i) {
            if (kind!=GRID_EDGE)
                diagnostic(d,"semantic.with_edge.layer_kind",lit("Expected a derived edge layer"),SVRF_ERROR,svrf_value_span(arg));
        } else if (mode==EDGE_PAIR_COUNT || (mode==EDGE_PAIR_POSITION && i)) {
            if (kind==GRID_EDGE || kind==GRID_ERROR)
                diagnostic(d,"semantic.edge_selection.polygon",lit("Expected an original or polygon layer"),SVRF_ERROR,svrf_value_span(arg));
        } else if (kind==GRID_ERROR)
            diagnostic(d,"semantic.edge_selection.layer_kind",lit("Expected an original, polygon or edge layer"),SVRF_ERROR,svrf_value_span(arg));
    }
}

void validate_edge_count(Doc *d,V *bounds,ScalarLookup number,void *ctx) {
    measure_nonnegative_bounds(d,bounds,number,ctx,"semantic.with_edge.count","Expected a nonnegative integer edge count",
                               "semantic.with_edge.interval",BOUNDS_COUNT);
}
