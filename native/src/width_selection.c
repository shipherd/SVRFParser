#include "measurement_fields.h"

static const char *const no_fields[]={NULL};
static const ExprHead *width_head(const Parser *p,size_t i,size_t *end) {
    if (!has(p,i,F_WIDTH_START)) return NULL;
    const ExprHead *h=expression_head(p,i,end);
    return h && h->kind==H_WIDTH && !at(p,*end,":") && !at(p,*end,"::") && !field_definition(p,i) ? h : NULL;
}
static int reserved(const Parser *p,size_t i) {
    size_t end; return width_head(p,i,&end)!=NULL;
}
static size_t layer_end(const Parser *p,size_t i) {
    return reserved(p,i) || field_definition(p,i) ? SIZE_MAX : measure_atom_end(p,i);
}
static size_t bounds_end(const Parser *p,size_t i) {
    size_t end=SIZE_MAX;
    while (has(p,i,F_COMPARISON_SYMBOLS)) {
        end=measure_scalar_end(p,nonl(p,i+1),reserved);
        if (end==SIZE_MAX) break;
        i=nonl(p,end);
    }
    return end;
}
int width_separate_row(const Parser *p,size_t i) {
    if (!i || i>=p->limit || p->t[i-1].tag!=T_NL) return 0;
    size_t tail;
    if (width_head(p,i,&tail)) {
        size_t end=layer_end(p,nonl(p,tail));
        if (end!=SIZE_MAX && has(p,nonl(p,end),F_COMPARISON_SYMBOLS)) return 1;
    }
    unsigned seen=0; size_t line=p->t[i].a.line;
    while (seen!=7 && i<p->limit && p->t[i].a.line==line) {
        size_t end; unsigned k;
        if (width_head(p,i,&end)) k=1;
        else if (has(p,i,F_COMPARISON_SYMBOLS)) { k=2; end=bounds_end(p,i); }
        else { k=4; end=layer_end(p,i); }
        if ((seen&k) || end==SIZE_MAX || p->t[end-1].a.line!=line) return 0;
        seen|=k; i=end;
    }
    return seen==7;
}
size_t width_primary(const Parser *p,size_t i,int left) {
    size_t end;
    if (width_head(p,i,&end)) return i;
    if (has(p,i,F_COMPARISON_SYMBOLS) && (end=bounds_end(p,i))!=SIZE_MAX) {
        size_t j=nonl(p,end);
        if (reserved(p,j) && !width_separate_row(p,j)) return j;
        if (!left && (end=layer_end(p,j))!=SIZE_MAX) {
            j=nonl(p,end);
            if (reserved(p,j) && !width_separate_row(p,j)) return j;
        }
    }
    return SIZE_MAX;
}
V *width_selection(Parser *p,size_t start,size_t primary,V *layer) {
    Doc *d=p->d; V *cs=list(d);
    Parser view; operation_lookahead(p,&view);
    size_t end; const char *op=width_head(&view,primary,&end)->name;
    for (;;) {
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (i==primary) { claim_token(p,&view,end-1); p->i=end; continue; }
        if (i>primary && layer && svrf_count(cs)) break;
        const char *missing=layer ? " requires a width constraint" : " requires an input layer";
        if (i>primary && width_separate_row(&view,i)) measure_issue(p,join(d,lit(op),lit(missing)),i);
        if (has(&view,i,F_COMPARISON_SYMBOLS) && !svrf_count(cs)) {
            do {
                if (svrf_count(cs) && i>primary && width_separate_row(&view,i)) break;
                add(d,cs,measure_bound(p,&view,i,no_fields,op,MEASURE_NUMERIC|(i>primary ? MEASURE_KEEP_NEXT : 0)));
                operation_lookahead(p,&view); i=nonl(&view,p->i);
            } while (has(&view,i,F_COMPARISON_SYMBOLS));
        } else if (!layer && !reserved(&view,i)) {
            size_t stop=layer_end(&view,i);
            if (stop!=SIZE_MAX && (i==p->i || i<primary || has(&view,nonl(&view,stop),F_COMPARISON_SYMBOLS))) {
                claim_token(p,&view,i); p->i=i;
            }
            layer=measure_arg(p,no_fields,LAYER,50,MEASURE_KEEP_NEXT,op,"an input layer");
        } else measure_issue(p,join(d,lit(op),lit(missing)),i);
    }
    V *n=node(d,N_DRCOp,range(p,start,p->i)),*args=list(d); add(d,args,layer);
    field(n,"op",strv(d,lit(op))); field(n,"operands",args); field(n,"constraints",cs);
    field(n,"modifiers",list(d)); measure_resume(p); return n;
}
void validate_width(Doc *d,V *n,ScalarLookup number,GridLookup kind,void *ctx) {
    V *layer=(V *)svrf_at(get(n,"operands"),0),*cs=get(n,"constraints");
    GridKind k=kind(ctx,layer);
    if (is_node(layer,N_NumberLiteral) && original_layer_number(d,layer)<0)
        diagnostic(d,"semantic.width.layer_number",lit("Original layer number must be an integer from 0 to 1048575"),SVRF_ERROR,svrf_value_span(layer));
    else if (k==GRID_EDGE || k==GRID_ERROR)
        diagnostic(d,"semantic.width.layer_kind",join(d,svrf_text(get(n,"op")),lit(" requires an original or derived polygon layer")),SVRF_ERROR,svrf_value_span(layer));
    measure_nonnegative_bounds(d,cs,number,ctx,"semantic.width.bound","Width constraints must be nonnegative and cannot be < 0",
                               "semantic.width.interval",BOUNDS_WIDTH);
}
