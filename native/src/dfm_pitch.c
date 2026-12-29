#include "measurement_fields.h"
#include <string.h>

static const char *const fields[]={"MINWIDTH","MINSPACE","HORIZONTAL","VERTICAL",NULL};

typedef struct {
    Doc *doc;
    int numeric,invalid;
} PitchArgument;

static svrf_visit check_argument(void *ctx,const V *v) {
    PitchArgument *arg=ctx;
    if (arg->numeric && (is_node(v,N_ConstrainedExpr) || is_node(v,N_StringLiteral) || dimensional_implicit(v))) {
        arg->invalid=1;
        return SVRF_STOP;
    }
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(arg->doc,id,svrf_source(arg->doc,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *argument(Parser *p,const char *owner,const char *label,int layers_left) {
    Parser view;
    operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i),j=i;
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(owner));
    }
    /* A dangling qualifier must not turn the next assignment into a longer name. */
    while (part(&view,j) && (at(&view,j+1,":") || at(&view,j+1,"::"))) {
        size_t suffix=nonl(&view,j+2);
        if (suffix!=j+2 && field_definition(&view,suffix)) {
            p->window.claimed=p->recovery_stop=suffix;
            syntax_at(p,j+1,lit("Incomplete qualified name"));
        }
        j=suffix;
    }
    if (at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,join(p->d,join(p->d,lit("Expected ) after "),lit(owner)),lit(" argument")),i);
    }
    measure_resume_before_field(p,layers_left ? layers_left : 1,fields);
    V *value=measure_arg(p,fields,layers_left ? LAYER : SCALAR,layers_left ? 50 : 35,
                         MEASURE_KEEP_NEXT | (layers_left ? 0 : MEASURE_NUMERIC),owner,label);
    PitchArgument arg={p->d,!layers_left,0};
    /* A bracketed property may already have become a reference in the tree. */
    if (arg.numeric) {
        for (size_t k=i;k<p->i;k++) if (at(p,k,"[")) arg.invalid=1;
    }
    svrf_status status=svrf_walk(value,check_argument,&arg);
    if (status!=SVRF_OK) longjmp(p->d->failure,status);
    if (arg.invalid) measure_issue(p,join(p->d,lit("Expected a numeric value in "),lit(owner)),i);
    return value;
}

void dfm_pitch(Parser *p,V *op) {
    V *layers=get(op,"operands"),*options=get(op,"modifiers");
    for (int n=0;n<2;n++) {
        add(p->d,layers,argument(p,"DFM PITCH",n ? "a region layer" : "a design layer",2-n));
    }
    unsigned seen=0;
    Parser view;
    for (;;) {
        size_t i=field_peek(p,&view);
        const char *missing=!(seen&1) ? fields[0] : !(seen&2) ? fields[1] :
                            !(seen&4) ? "HORIZONTAL or VERTICAL" : NULL;
        int key=measure_key(&view,i,fields);
        int required_direction=!(seen&4) && key>=3;
        if (!required_direction && measure_next_infix(p,"DFM PITCH",missing)) break;
        if (at(&view,i,"[")) {
            claim_token(p,&view,i); p->i=i;
            reject_bracket_field(p,lit("DFM PITCH"));
        }
        if (!key) {
            if (missing) measure_issue(p,join(p->d,lit("DFM PITCH requires "),lit(missing)),i);
            break;
        }
        unsigned slot=key==1 ? 1u : key==2 ? 2u : 4u;
        const char *word=fields[key-1];
        if (seen&slot) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,join(p->d,lit("DFM PITCH repeats "),lit(key<=2 ? word : "direction")),i);
        }
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(p->d);
        if (key<=2) add(p->d,args,argument(p,word,"a numeric value",0));
        add(p->d,options,measure_option(p,word,args,i));
        seen|=slot;
    }
    if (has(&view,p->i,F_COMPARISON_SYMBOLS) || has(&view,p->i,F_ARITHMETIC_BP))
        measure_issue(p,lit("Unexpected operator after DFM PITCH"),p->i);
    measure_no_extra_field(p,"DFM PITCH");
    measure_resume(p);
}
