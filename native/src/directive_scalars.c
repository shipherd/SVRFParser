#include "directive_scalars.h"

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

int scalar_boundary(const Parser *p,size_t i,int in_field) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    static const char *const property[]={"PROPERTY",NULL};
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !qualifier(p,i+1) && field_starts_statement(p,i))) return 1;
    if (at(p,i,"[")) return measure_key(p,nonl(p,i+1),property);
    if (!part(p,i) && !at(p,i,"(")) return 0;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || qualifier(p,op+1) || field_definition(p,op)) return 0;
    if (measure_key(p,op,measures) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    if (at(p,op,"WITH")) {
        size_t key=nonl(p,op+1);
        if (at(p,key,"WIDTH") && has(p,nonl(p,key+1),F_COMPARISON_SYMBOLS)) return 1;
    }
    if (at(p,op,"NET")) {
        size_t name=nonl(p,op+1);
        if (name<p->limit && p->t[name].tag==T_STR) {
            size_t end=nonl(p,name+1);
            if (end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
                at(p,end,"}") || field_definition(p,end) || field_starts_statement(p,end)) return 1;
        }
    }
    if (at(p,op,"COPY")) {
        size_t j=nonl(p,op+1);
        return !can_expr(p,j) || field_definition(p,j);
    }
    if (at(p,i,"(")) {
        /* Symbols following a group continue its arithmetic expression. */
        if (p->t[op].tag!=T_ID || at(p,op,"BY") || !has(p,op,F_INFIX_BP)) return 0;
    } else {
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
    }
    /* A prefix operation with both inputs does not consume the preceding factor. */
    if (in_field && field_starts_statement(p,op)) {
        size_t right=measure_atom_end(p,nonl(p,op+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
            !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    if (part(p,i))
        while (qualifier(p,end) && part(p,end+1)) end+=2;
    return end;
}

void scalar_issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (end<p->limit) {
        size_t tail=local_name_end(p,end);
        /* Never complete a broken qualifier from the next row's definition. */
        if (part(p,end) && qualifier(p,tail)) tail++;
        else if (scalar_boundary(p,end,0)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) tail=close+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) tail=after;
        }
        end=nonl(p,tail);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

size_t scalar_peek(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        size_t end=local_name_end(p,i);
        if (qualifier(p,end)) scalar_issue(p,end,lit("Expected a qualified name"));
    }
    return i;
}

int scalar_reserved(const Parser *p,size_t i) {
    if (at(p,i,"$")) return scalar_boundary(p,i+1,0);
    return i>=p->limit || p->t[i].tag==T_STR || scalar_boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Doc *d=ctx;
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name")),spelling=svrf_source(d,span);
        if (!equal(name,spelling)) field((V *)n,"name",spelled_str(d,name,spelling,span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

V *directive_scalar(Parser *p,size_t i,const char *command,const char *label,
                    int (*reserved)(const Parser *,size_t)) {
    static const char *const none[]={NULL};
    /* A function name used as a namespace need not introduce a call. */
    size_t name=local_name_end(p,i);
    size_t end=name>i+1 && at(p,name,"(") && p->t[name-1].b.byte!=p->t[name].a.byte
        ? name : measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) scalar_issue(p,i,join(p->d,lit(command),join(p->d,lit(" requires "),lit(label))));
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !qualifier(p,j-1) && reserved(p,j))
            scalar_issue(p,i,join(p->d,lit(command),join(p->d,lit(" requires "),lit(label))));
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,none,SCALAR,35,MEASURE_NUMERIC,command,label);
    p->recovery_stop=previous;
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}
