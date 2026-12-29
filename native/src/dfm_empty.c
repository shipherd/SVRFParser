#include "measurement_fields.h"

void dfm_empty(Parser *p,V *op) {
    static const char *const flags[]={"UNIQUE",NULL};
    Parser view;
    Doc *d=p->d;
    V *ms=get(op,"modifiers");
    measure_next_infix(p,"DFM EMPTY","selector 1, 2 or 3");
    size_t i=field_peek(p,&view);
    Str selector=i<view.limit && view.t[i].tag==T_NUM ? raw(&view,i) : lit("");
    if ((!equals(selector,"1") && !equals(selector,"2") && !equals(selector,"3")) || field_definition(&view,i)) {
        if (i<view.limit && i!=p->i) p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("DFM EMPTY requires selector 1, 2 or 3"),i);
    }
    claim_token(p,&view,i); p->i=i+1;
    add(d,get(op,"operands"),measure_item(p,N_NumberLiteral,"value",numv(d,selector),i));

    for (;;) {
        operation_lookahead(p,&view);
        i=nonl(&view,p->i);
        if (!measure_key(&view,i,flags) || measure_next_infix(p,"DFM EMPTY",NULL)) break;
        if (svrf_count(ms)) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("Repeated DFM EMPTY UNIQUE"),i);
        }
        claim_token(p,&view,i); p->i=i+1;
        add(d,ms,measure_option(p,"UNIQUE",list(d),i));
    }
    if (has(&view,i,F_ARITHMETIC_BP)) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("DFM EMPTY requires a literal selector"),i);
    }
    measure_no_extra_field(p,"DFM EMPTY");
    measure_resume(p);
}
