#include "measurement_fields.h"

static const char *const keys[]={"JOGX","JOGY","ADJACENT",NULL};

static V *argument(Parser *p,const char *owner,Context ctx) {
    const char *label=ctx==LAYER ? "a polygon layer" : "a numeric value";
    measure_next_infix(p,owner,label);
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Expected ) after DFM JOGCLEAN argument"),i);
    }
    if (i<view.limit && (measure_key(&view,i,keys) ||
         (ctx==SCALAR && view.t[i].tag==T_STR && !field_definition(&view,i))))
        p->window.claimed=line_end(&view,i);
    else if (i==p->i && part(&view,i) && !field_definition(&view,i))
        claim_token(p,&view,i);
    measure_resume_before_field(p,1,keys);
    return measure_arg(p,keys,ctx,ctx==LAYER ? 50 : 35,ctx==LAYER ? 0 : MEASURE_NUMERIC,owner,label);
}

void dfm_jogclean(Parser *p,V *op) {
    static const char name[]="DFM JOGCLEAN";
    Doc *d=p->d;
    V *mods=get(op,"modifiers");
    Parser view;
    add(d,get(op,"operands"),argument(p,name,LAYER));
    for (int slot=0;;slot++) {
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        const char *required=slot<2 ? keys[slot] : NULL;
        if (measure_next_infix(p,name,required)) break;
        int key=measure_key(&view,i,keys);
        if (!key) {
            if (required) measure_issue(p,join(d,lit("DFM JOGCLEAN requires "),lit(required)),i);
            break;
        }
        if (key!=slot+1) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("Unexpected or repeated DFM JOGCLEAN option"),i);
        }
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d);
        if (required) add(d,args,argument(p,required,SCALAR));
        add(d,mods,measure_option(p,keys[slot],args,i));
    }
    if (has(&view,p->i,F_COMPARISON_SYMBOLS) || (svrf_count(mods)==3 && has(&view,p->i,F_ARITHMETIC_BP)))
        measure_issue(p,lit("Unexpected operator after DFM JOGCLEAN"),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(name));
    measure_no_extra_field(p,name);
    measure_resume(p);
}
