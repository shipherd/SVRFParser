#include "measurement_fields.h"

static const char deangle[]="DFM DEANGLE", merge[]="DFM MERGE";
static const char *const modes[]={"INTERIOR","EXTERIOR","BY",NULL};
static const char *const none[]={NULL};

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,modes);
}

static V *argument(Parser *p,const char *op,Context ctx) {
    const char *label=ctx==LAYER ? "a polygon layer" : "a maximum deviation";
    const char *const *keys=op==deangle ? modes : none;
    measure_next_infix(p,op,label);
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(op));
    }
    if (can_expr(&view,i) && !field_definition(&view,i)) {
        /* Stop incomplete expressions before they absorb the next definition. */
        if (measure_key(&view,i,keys) || (ctx==LAYER && at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) ||
            (ctx==SCALAR && (view.t[i].tag==T_STR || measure_scalar_end(&view,i,reserved)==SIZE_MAX))) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,join(p->d,join(p->d,lit(op),lit(" requires ")),lit(label)),i);
        }
        size_t end=i;
        if (ctx==LAYER && i!=p->i && view.t[i].tag==T_ID && field_starts_statement(&view,i) &&
            !op_start(&view,i) && !manual_at(&view,i,&end)) p->i=i;
        if (i==p->i && part(&view,i)) claim_token(p,&view,i);
    }
    return measure_arg(p,keys,ctx,ctx==LAYER ? 50 : 35,ctx==LAYER ? 0 : MEASURE_NUMERIC,op,label);
}

void dfm_polygon_edits(Parser *p,V *op) {
    Doc *d=p->d;
    const char *name=equals(svrf_text(get(op,"op")),deangle) ? deangle : merge;
    V *inputs=get(op,"operands"),*options=get(op,"modifiers");
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    add(d,inputs,argument(p,name,LAYER));
    if (name==deangle) add(d,inputs,argument(p,name,SCALAR));
    Parser view;
    for (;;) {
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        int key=reserved(&view,i);
        if (!key || measure_next_infix(p,name,NULL)) break;
        claim_token(p,&view,i); p->i=i+1;
        if (name!=deangle || at(&view,i,"BY") || svrf_count(options))
            measure_issue(p,join(d,lit("Unexpected or conflicting option in "),lit(name)),i);
        add(d,options,measure_option(p,modes[key-1],list(d),i));
    }
    if (has(&view,p->i,F_COMPARISON_SYMBOLS))
        measure_issue(p,join(d,lit("Unexpected constraint after "),lit(name)),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(name));
    measure_no_extra_field(p,name);
    measure_resume(p);
}

void validate_dfm_polygon_edits(Doc *d,V *op,ScalarLookup lookup,GridLookup layer,void *ctx) {
    Str name=svrf_text(get(op,"op"));
    int has_deviation=equals(name,deangle);
    if (!has_deviation && !equals(name,merge)) return;
    V *inputs=get(op,"operands"),*input=(V *)svrf_at(inputs,0);
    GridKind kind=layer(ctx,input);
    if (kind==GRID_EDGE || kind==GRID_ERROR)
        diagnostic(d,"semantic.dfm_geometry.layer_kind",join(d,name,lit(" requires a polygon layer")),
                   SVRF_ERROR,svrf_value_span(input));
    if (has_deviation) {
        V *deviation=(V *)svrf_at(inputs,1);
        double value;
        if (checked_scalar(d,deviation,&value,lookup,ctx) && value<=0)
            diagnostic(d,"semantic.dfm_deangle.deviation",lit("Maximum deviation must be positive"),
                       SVRF_ERROR,svrf_value_span(deviation));
    }
}
