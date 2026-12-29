#include "measurement_fields.h"

enum { NOHIER=1, ALL, UNIQUE, KEEPPROPS, FLOATVAL, DUPCOUNT, PROP, ABSOLUTE, RELATIVE };
static const char *const keys[]={
    "NOHIER","ALL","UNIQUE","KEEPPROPS","FLOATVAL","DUPCOUNT","PROPERTY","ABSOLUTE","RELATIVE",NULL
};
static const char op_name[]="DFM CLASSIFY";

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}

static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i);
    p->i=i+1;
}

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,keys);
}

static void reject_bracket(Parser *p,const Parser *view,size_t i,const char *owner) {
    if (at(view,i,"[")) {
        claim_token(p,view,i); p->i=i;
        reject_bracket_field(p,lit(owner));
    }
}

static V *argument(Parser *p,const char *owner,Context ctx) {
    const char *what=ctx==LAYER ? "an input layer" : "a numeric tolerance";
    measure_next_infix(p,owner,what);
    Parser view; size_t i=peek(p,&view);
    reject_bracket(p,&view,i,owner);
    if (can_expr(&view,i) && !field_definition(&view,i) &&
        (reserved(&view,i) || (ctx==LAYER && at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) ||
         (ctx==SCALAR && (view.t[i].tag==T_STR || measure_scalar_end(&view,i,reserved)==SIZE_MAX)))) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,join(p->d,join(p->d,lit(owner),lit(" requires ")),lit(what)),i);
    }
    if (i==p->i && part(&view,i) && !field_definition(&view,i)) claim_token(p,&view,i);
    return measure_arg(p,keys,ctx,ctx==LAYER ? 50 : 35,ctx==LAYER ? 0 : MEASURE_NUMERIC,owner,what);
}

static void properties(Parser *p,V *args) {
    Doc *d=p->d; Parser view; size_t i;
    for (;;) {
        i=peek(p,&view);
        if (measure_next_infix(p,"PROPERTY",svrf_count(args) ? NULL : "a property name")) break;
        if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) ||
            reserved(&view,i) || field_definition(&view,i)) break;
        /* A bare name such as AREA may also start the next operation. */
        if (view.t[i].tag==T_ID && (has(&view,i,F_INFIX_BP) ||
            ((svrf_count(args) || i!=p->i) && field_starts_statement(&view,i) &&
             reserved(&view,nonl(&view,i+1))<ABSOLUTE))) break;
        claim_token(p,&view,name_end(&view,i)-1);
        p->i=i;
        Str id=name(p,1);
        if (!id.size) measure_issue(p,lit("Expected a nonempty property name"),i);
        add(d,args,measure_item(p,N_DfmPropertyLabel,"name",strv(d,id),i));

        size_t j=peek(p,&view);
        int key=reserved(&view,j);
        if (key>=ABSOLUTE && !measure_next_infix(p,"PROPERTY",NULL)) {
            consume(p,&view,j);
            V *values=list(d);
            add(d,values,argument(p,keys[key-1],SCALAR));
            add(d,args,measure_option(p,keys[key-1],values,j));
        }
    }
    if (!svrf_count(args)) {
        reject_bracket(p,&view,i,"PROPERTY");
        if (reserved(&view,i) || (i<view.limit && view.t[i].tag==T_NUM && !field_definition(&view,i)))
            p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("PROPERTY requires a property name"),i);
    }
}

void dfm_classify(Parser *p,V *op) {
    Doc *d=p->d; Parser view; size_t i;
    measure_resume_before_field(p,1,keys);
    add(d,get(op,"operands"),argument(p,op_name,LAYER));
    V *mods=get(op,"modifiers");
    int seen[RELATIVE+1]={0};
    for (;;) {
        i=peek(p,&view);
        int key=reserved(&view,i);
        if (!key || measure_next_infix(p,op_name,NULL)) break;
        consume(p,&view,i);
        if (seen[key] || ((key==ALL || key==UNIQUE) && (seen[ALL] || seen[UNIQUE])) ||
            key>=ABSOLUTE || key==KEEPPROPS) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("Unexpected or repeated DFM CLASSIFY option"),i);
        }
        seen[key]=1;
        V *args=list(d);
        if (key==PROP) properties(p,args);
        else if (key==UNIQUE) {
            size_t j=peek(p,&view);
            if (reserved(&view,j)==KEEPPROPS && !measure_next_infix(p,op_name,NULL)) {
                consume(p,&view,j);
                add(d,args,measure_option(p,"KEEPPROPS",list(d),j));
            }
        }
        add(d,mods,measure_option(p,keys[key-1],args,i));
    }
    if (!seen[PROP]) measure_issue(p,lit("DFM CLASSIFY requires PROPERTY"),SIZE_MAX);
    if (has(&view,i,F_COMPARISON_SYMBOLS)) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Unexpected constraint after DFM CLASSIFY"),i);
    }
    reject_bracket(p,&view,p->i,op_name);
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
