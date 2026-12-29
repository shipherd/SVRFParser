#include "measurement_fields.h"

static int prefix_after_selector(const Parser *view,size_t i) {
    size_t end;
    if (at(view,i,"DFM")) return manual_at(view,i,&end)!=NULL;
    return at(view,i,"COPY") && can_expr(view,i+1) && !field_definition(view,i+1) &&
           !(view->t[i+1].tag==T_ID && has(view,i+1,F_INFIX_BP));
}

static size_t typed_name_end(Parser *p,const Parser *view,size_t start,int key) {
    size_t i=at(view,start,"$") ? start+1 : start;
    int typed=key || (start<view->limit && view->t[start].tag==T_NUM);
    while (part(view,i)) {
        if (view->t[i].tag==T_STR) {
            typed=1;
            if (!closed_quoted_field(raw(view,i))) {
                claim_token(p,view,i); p->i=i;
                measure_issue(p,lit("Unterminated quoted layer name"),i);
            }
        }
        size_t sep=nonl(view,i+1);
        if (!at(view,sep,":") && !at(view,sep,"::")) return typed ? i+1 : start;
        i=nonl(view,sep+1);
        if (!part(view,i)) {
            claim_token(p,view,sep); p->i=sep;
            measure_issue(p,lit("Incomplete qualified layer name"),sep);
        }
        /* A wrapped suffix must not take the first word of the next statement. */
        if (i!=sep+1) {
            Parser next=*view;
            size_t end;
            next.i=i;
            if (field_definition(view,i) || next_layer_infix(&next) ||
                (!at(view,i+1,":") && !at(view,i+1,"::") && manual_at(view,i,&end))) {
                p->window.claimed=p->recovery_stop=i;
                syntax_at(p,sep,lit("Incomplete qualified layer name"));
            }
        }
    }
    return start;
}

void dfm_or_edge(Parser *p,V *op) {
    static const char op_name[]="DFM OR EDGE";
    static const char *const flags[]={"CONFLICTS","BOTH",NULL};
    Doc *d=p->d;
    V *layers=get(op,"operands"),*ms=get(op,"modifiers");
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    for (;;) {
        Parser view;
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (at(&view,i,"[")) {
            claim_token(p,&view,i); p->i=i;
            reject_bracket_field(p,lit(op_name));
        }
        if (has(&view,i,F_COMPARISON_SYMBOLS)) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("Unexpected constraint after DFM OR EDGE"),i);
        }
        int key=measure_key(&view,i,flags);
        size_t next=nonl(&view,i+1);
        if (key && !at(&view,next,":") && !at(&view,next,"::") &&
            (!measure_next_infix(p,op_name,NULL) || prefix_after_selector(&view,i+1))) {
            if (!svrf_count(layers) || svrf_count(ms)) {
                Str message=lit(svrf_count(ms) ? "DFM OR EDGE accepts only one of CONFLICTS or BOTH" :
                                "DFM OR EDGE requires an input layer");
                if (field_starts_statement(&view,i+1)) {
                    p->window.claimed=p->recovery_stop=i+1;
                    syntax_at(p,i,message);
                }
                p->window.claimed=line_end(&view,i);
                measure_issue(p,message,i);
            }
            claim_token(p,&view,i); p->i=i+1;
            add(d,ms,measure_option(p,flags[key-1],list(d),i));
            continue;
        }
        if (svrf_count(ms)) break;
        const char *label=svrf_count(layers) ? NULL : "an input layer";
        size_t end=typed_name_end(p,&view,i,key);
        /* A string or number at the start of a qualified name is not a literal. */
        if (end>i+1 && part(&view,i) && !field_definition(&view,i) &&
            !(at(&view,end,"(") && view.t[end-1].b.byte==view.t[end].a.byte)) {
            if (measure_next_infix(p,op_name,label)) break;
            claim_token(p,&view,end-1); p->i=end;
            V *id=spelled_str(d,pack(p,i,end,0,1,1),pack(p,i,end,0,0,0),range(p,i,end),0);
            add(d,layers,measure_item(p,N_LayerRef,"name",id,i));
            continue;
        }
        if (at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("Expected ) after DFM OR EDGE input"),i);
        }
        if (i<view.limit && view.t[i].tag==T_ID && starts_line(&view,i) &&
            measure_key(&view,next,flags) && !op_start(&view,i) && !manual_at(&view,i,&end)) {
            claim_token(p,&view,i); p->i=i;
            label="an input layer";
        }
        V *layer=measure_arg(p,flags,LAYER,35,MEASURE_KEEP_NEXT,op_name,label);
        if (!layer) break;
        add(d,layers,layer);
    }
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}

void validate_dfm_or_edge(Doc *d,V *op,GridLookup layer_type,void *ctx) {
    V *layers=get(op,"operands");
    for (size_t i=0;i<svrf_count(layers);i++) {
        V *layer=(V *)svrf_at(layers,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size)
            diagnostic(d,"semantic.dfm_or_edge.layer_name",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_value_span(layer));
        else if (layer_type(ctx,layer)==GRID_INVALID)
            diagnostic(d,"semantic.dfm_or_edge.layer_kind",lit("Invalid original layer number"),
                       SVRF_ERROR,svrf_value_span(layer));
    }
}
