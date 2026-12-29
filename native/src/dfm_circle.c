#include "measurement_fields.h"

enum { CENTER=1, RING, BY, STADIUM, OVAL, UNMERGED, ALIGNED, VERTEX, PROP };
static const char *const words[]={
    "CENTER","RING","BY","STADIUM","OVAL","UNMERGED","ALIGNED","VERTEX","PROPERTY",NULL
};

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}

static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i);
    p->i=i+1;
}

static int by_phrase(const Parser *view,size_t i,int k) {
    return k==BY && measure_key(view,i+1,words)>=VERTEX;
}

static void invalid(Parser *p,const Parser *view,size_t i,const char *message) {
    if (at(view,i,"[")) {
        claim_token(p,view,i); p->i=i;
        reject_bracket_field(p,lit("A circle option"));
    }
    if (i<view->limit && !field_starts_statement(view,i) && !infix_line(view,i))
        p->window.claimed=line_end(view,i);
    measure_issue(p,lit(message),i);
}

static V *argument(Parser *p,const char *op,int layer) {
    Parser view; size_t i=peek(p,&view);
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(op));
    }
    size_t end=measure_atom_end(&view,i);
    if (at(&view,i,"(") && end==SIZE_MAX) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Expected ) after circle argument"),i);
    }
    int k=measure_key(&view,i,words);
    /* A wrapped operand followed by BY looks like a new infix operation. */
    if (i!=p->i && i<view.limit && !field_definition(&view,i) &&
        ((end!=SIZE_MAX && measure_key(&view,end,words)==BY) || by_phrase(&view,i,k) ||
         (((k && k<=ALIGNED) || (!layer && view.t[i].tag==T_STR)) && !infix_line(&view,i)))) {
        if (k || (!layer && view.t[i].tag==T_STR)) p->window.claimed=line_end(&view,i);
        claim_token(p,&view,i); p->i=i;
    }
    if (i==p->i && part(&view,i) && !k && !field_definition(&view,i)) claim_token(p,&view,i);
    return measure_arg(p,words,layer ? LAYER : SCALAR,layer ? 50 : 35,
                       MEASURE_KEEP_NEXT | (layer ? 0 : MEASURE_NUMERIC),op,
                       layer ? "an input layer" : "a vertex count");
}

static V *property_label(Parser *p) {
    Parser view; size_t i=peek(p,&view);
    measure_next_infix(p,"BY PROPERTY","a property name");
    int k=measure_key(&view,i,words);
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) || (k && k<=ALIGNED) ||
        field_definition(&view,i) || (i!=p->i && field_starts_statement(&view,i)))
        invalid(p,&view,i,"BY PROPERTY requires a property name");
    claim_token(p,&view,name_end(&view,i)-1); p->i=i;
    Str id=name(p,1);
    if (!id.size) measure_issue(p,lit("BY PROPERTY requires a property name"),i);
    return measure_item(p,N_DfmPropertyLabel,"name",strv(p->d,id),i);
}

void dfm_circle(Parser *p,V *op) {
    Doc *d=p->d;
    int generate=equals(svrf_text(get(op,"op")),"DFM CIRCLE GENERATE");
    const char *op_name=generate ? "DFM CIRCLE GENERATE" : "DFM CIRCLE ANALYZE";
    V *args=get(op,"operands"),*mods=get(op,"modifiers");
    measure_resume_before_field(p,generate ? 2 : 1,words);
    add(d,args,argument(p,op_name,1));
    if (generate) add(d,args,argument(p,op_name,0));

    Parser view;
    int seen[VERTEX+1]={0};
    for (;;) {
        size_t i=peek(p,&view);
        int k=measure_key(&view,i,words);
        if (!k || k>ALIGNED) break;
        if (measure_key(&view,i+1,words)!=BY && !by_phrase(&view,i,k) &&
            measure_next_infix(p,op_name,NULL)) break;
        consume(p,&view,i);
        int slot=k<=RING ? RING : k<=OVAL ? BY : k;
        if (seen[slot] || (generate ? k<=RING : k>BY))
            measure_issue(p,lit("Unexpected or conflicting circle option"),i);
        seen[slot]=1;
        V *values=list(d);
        const char *kind=words[k-1];
        if (k==BY) {
            size_t j=peek(p,&view);
            int mode=measure_key(&view,j,words);
            if (mode!=VERTEX && !(generate && mode==PROP))
                invalid(p,&view,j,generate ? "Expected BY VERTEX or BY PROPERTY" : "Expected BY VERTEX");
            consume(p,&view,j);
            if (mode==PROP) {
                kind="BY PROPERTY";
                add(d,values,property_label(p));
            } else {
                kind="BY VERTEX";
                seen[VERTEX]=1;
            }
        }
        if (seen[VERTEX] && seen[ALIGNED]) measure_issue(p,lit("ALIGNED conflicts with BY VERTEX"),i);
        add(d,mods,measure_option(p,kind,values,i));
    }
    if (has(&view,p->i,F_COMPARISON_SYMBOLS))
        measure_issue(p,join(d,lit("Unexpected constraint after "),lit(op_name)),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(op_name));
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
