#include "measurement_fields.h"

static const char op_name[]="DFM SEGMENT";
static const char *const keys[]={"DISTRIBUTE",NULL};

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,keys) || (i>p->i && i<p->limit && p->t[i-1].tag==T_NL &&
        (infix_line(p,i) || field_starts_statement(p,i)));
}

static void check_scalar(Parser *p,Parser *view,size_t i,const char *owner) {
    if (!can_expr(view,i) || at(view,i,"[") || field_definition(view,i) ||
        measure_key(view,i,keys) || field_starts_statement(view,i)) return;
    /* Arithmetic can wrap before or after its operator. */
    view->i=i;
    size_t end=measure_scalar_end(view,i,reserved);
    while (end!=SIZE_MAX && end<view->limit && view->t[end].tag==T_NL) {
        size_t op=nonl(view,end);
        if (!has(view,op,F_ARITHMETIC_BP)) break;
        end=measure_scalar_end(view,nonl(view,op+1),reserved);
    }
    if (end!=SIZE_MAX) return;
    Str message=join(p->d,lit("Expected a numeric value in "),lit(owner));
    /* An unfinished scalar can put the next infix operation in this unit. */
    end=line_end(view,i);
    while (end<view->limit) {
        size_t next=nonl(view,end);
        if (infix_line(view,next)) {
            p->window.claimed=end;
            p->recovery_stop=next;
            syntax_at(p,i,message);
        }
        if (field_starts_statement(view,next) ||
            !(has(view,end-1,F_ARITHMETIC_BP) || has(view,next,F_ARITHMETIC_BP))) break;
        end=line_end(view,next);
    }
    p->window.claimed=end;
    measure_issue(p,message,i);
}

static svrf_visit check_numeric(void *ctx,const V *v) {
    if (is_node(v,N_ConstrainedExpr) || is_node(v,N_StringLiteral) || dimensional_implicit(v)) {
        *(int *)ctx=1;
        return SVRF_STOP;
    }
    return SVRF_VISIT_CHILDREN;
}

static V *argument(Parser *p,Context ctx,const char *owner,const char *label) {
    if (measure_next_infix(p,owner,label)) return NULL;
    Parser view;
    operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    int grouped=at(&view,i,"(");
    if (grouped && measure_atom_end(&view,i)==SIZE_MAX) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Expected ) after DFM SEGMENT argument"),i);
    }
    if (label && ctx==SCALAR && at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(owner));
    }
    if (label && i!=p->i && i<view.limit && !field_definition(&view,i)) {
        size_t end=i;
        if (ctx==LAYER && view.t[i].tag==T_ID && field_starts_statement(&view,i) &&
            !op_start(&view,i) && !manual_at(&view,i,&end)) {
            claim_token(p,&view,i); p->i=i;
        } else if ((ctx==SCALAR && view.t[i].tag==T_STR) || measure_key(&view,i,keys))
            p->window.claimed=line_end(&view,i);
    }
    if (label && i==p->i && part(&view,i) && !measure_key(&view,i,keys) && !field_definition(&view,i))
        claim_token(p,&view,i);
    if (ctx==SCALAR) check_scalar(p,&view,i,owner);
    int flags=ctx==SCALAR ? MEASURE_NUMERIC : 0;
    V *value=measure_arg(p,keys,ctx,ctx==LAYER ? 50 : 35,flags,owner,label);
    if (ctx==LAYER && grouped) {
        /* The group selects alternate segments; its child excludes the delimiters. */
        size_t start=nonl(p,i+1),end=p->i-1;
        while (end>start && p->t[end-1].tag==T_NL) end--;
        ((Node *)value)->span=range(p,start,end);
        value=measure_item(p,N_ConstrainedExpr,"expr",value,i);
        array_field(p->d,value,"constraints");
        array_field(p->d,value,"modifiers");
    }
    if (ctx==SCALAR && value && !is_node(value,N_NumberLiteral)) {
        int invalid=0;
        svrf_status status=svrf_walk(value,check_numeric,&invalid);
        if (status!=SVRF_OK) longjmp(p->d->failure,status);
        if (invalid) measure_issue(p,join(p->d,lit("Expected a numeric value in "),lit(owner)),i);
    }
    return value;
}

void dfm_segment(Parser *p,V *op) {
    Doc *d=p->d;
    V *operands=get(op,"operands"),*modifiers=get(op,"modifiers");
    add(d,operands,argument(p,LAYER,op_name,"an edge layer"));
    add(d,operands,argument(p,SCALAR,op_name,"a count or primary length"));
    V *gap=argument(p,SCALAR,op_name,NULL);
    if (gap) add(d,operands,gap);

    Parser view;
    for (;;) {
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (!measure_key(&view,i,keys) || measure_next_infix(p,op_name,NULL)) break;
        claim_token(p,&view,i); p->i=i+1;
        V *mode=argument(p,SCALAR,"DISTRIBUTE","a numeric mode");
        if (!gap) measure_issue(p,lit("DISTRIBUTE requires two segment lengths"),i);
        if (svrf_count(modifiers)) measure_issue(p,lit("Repeated DFM SEGMENT DISTRIBUTE"),i);
        V *args=list(d);
        add(d,args,mode);
        add(d,modifiers,measure_option(p,"DISTRIBUTE",args,i));
    }
    if (has(&view,p->i,F_COMPARISON_SYMBOLS))
        measure_issue(p,lit("Unexpected constraint after DFM SEGMENT"),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(op_name));
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
