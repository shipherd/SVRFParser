#include "measurement_fields.h"

enum { HORIZONTAL=1, VERTICAL, DISTRIBUTE, IGNORE_RESOLUTION };
static const char *const axes[]={"HORIZONTAL","VERTICAL",NULL};
static const char *const keys[]={"HORIZONTAL","VERTICAL","DISTRIBUTE","IGNORE_RESOLUTION",NULL};

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,keys);
}

static V *argument(Parser *p,const char *owner,const char *label,Context ctx) {
    measure_next_infix(p,owner,label);
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(owner));
    }
    /* Stop malformed expressions before they consume the next definition. */
    if (can_expr(&view,i) && !field_definition(&view,i) &&
        (reserved(&view,i) || (ctx==LAYER && at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) ||
         (ctx==SCALAR && (view.t[i].tag==T_STR || measure_scalar_end(&view,i,reserved)==SIZE_MAX)))) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,join(p->d,join(p->d,lit(owner),lit(" requires ")),lit(label)),i);
    }
    if (i==p->i && part(&view,i) && !field_definition(&view,i)) claim_token(p,&view,i);
    return measure_arg(p,keys,ctx,ctx==LAYER ? 50 : 35,ctx==LAYER ? 0 : MEASURE_NUMERIC,owner,label);
}

void dfm_stripe(Parser *p,V *op) {
    const char *name="DFM STRIPE";
    V *inputs=get(op,"operands"),*options=get(op,"modifiers");
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    measure_resume_before_field(p,3,axes);
    add(p->d,inputs,argument(p,name,"a polygon layer",LAYER));
    for (int count=2;count>0;count--) {
        measure_resume_before_field(p,count,axes);
        add(p->d,inputs,argument(p,name,count==2 ? "a width" : "a separation",SCALAR));
    }

    Parser view;
    size_t i=field_peek(p,&view);
    int axis=measure_key(&view,i,axes);
    if (!axis) {
        measure_next_infix(p,name,"HORIZONTAL or VERTICAL");
        if (reserved(&view,i)) p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("DFM STRIPE requires HORIZONTAL or VERTICAL"),i);
    }
    claim_token(p,&view,i); p->i=i+1;
    add(p->d,options,measure_option(p,axes[axis-1],list(p->d),i));
    int last=VERTICAL;
    for (;;) {
        i=field_peek(p,&view);
        int key=reserved(&view,i);
        if (!key || measure_next_infix(p,name,NULL)) break;
        if (key<=last) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("Repeated or misplaced DFM STRIPE option"),i);
        }
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(p->d);
        if (key==DISTRIBUTE) add(p->d,args,argument(p,"DISTRIBUTE","a mode",SCALAR));
        add(p->d,options,measure_option(p,keys[key-1],args,i));
        last=key;
    }
    operation_lookahead(p,&view);
    if (has(&view,p->i,F_COMPARISON_SYMBOLS)) measure_issue(p,lit("Unexpected constraint after DFM STRIPE"),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(name));
    measure_no_extra_field(p,name);
    measure_resume(p);
}
