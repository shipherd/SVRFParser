#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { FLOATING_NETS=1, REDUCED_DEPTH };
enum { K_MAX=1, K_MIN, K_GROUNDED, K_ALL, K_REDUCED, K_REMOVE, K_SCALE, K_THRESHOLD, K_IGNORE };
static const char *const keys[]={
    "MAX","MIN","GROUNDED","ALL","REDUCED","REMOVE","SCALE","THRESHOLD","IGNORE_PORT_TEXT",NULL
};

int pex_floating_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=4 && count!=6) || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"EXTRACT") || !equals(svrf_text(svrf_at(words,2)),"FLOATING") ||
        !equals(svrf_text(svrf_at(words,3)),"NETS")) return 0;
    if (count==4) return FLOATING_NETS;
    return equals(svrf_text(svrf_at(words,4)),"REDUCED") &&
           equals(svrf_text(svrf_at(words,5)),"DEPTH") ? REDUCED_DEPTH : 0;
}

static int infix_at(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int prefix_operation(const Parser *p,size_t op) {
    /* "AND A B" can follow a required value. Keep a complete "A AND B" intact. */
    if (!field_starts_statement(p,op)) return 0;
    size_t left=nonl(p,op+1);
    size_t right=measure_atom_end(p,left);
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int value) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end) && !(value && prefix_operation(p,end));
    }
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    return infix_at(p,i) && !(value && prefix_operation(p,name_end(p,i)));
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    if (part(p,i))
        while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    /* Don't attach the next row's assignment to an incomplete qualified name. */
    size_t end=i;
    for (;;) {
        size_t stop=local_name_end(p,end);
        if (part(p,end) && (at(p,stop,":") || at(p,stop,"::"))) stop++;
        else if (boundary(p,end,0)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) stop=close+1;
        }
        end=nonl(p,stop);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Expected a qualified name"));
    }
    return i;
}

static int reserved(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_STR) return 1;
    /* MAX and MIN are also scalar functions. */
    int key=measure_key(p,i,keys);
    if (key && !((key==K_MAX || key==K_MIN) && at(p,i+1,"("))) return 1;
    return boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *scalar_field(Parser *p,const char *key) {
    size_t i=peek_field(p);
    size_t end=measure_scalar_end(p,i,reserved);
    /* Check the RHS on operator-led continuation lines before parsing the expression. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    if (p->t[i].tag==T_ID && end==local_name_end(p,i)) {
        p->i=end;
        Str id=pack(p,i,end,0,1,1);
        V *name=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
        return measure_item(p,N_LayerRef,"name",name,i);
    }
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    }
    V *value=measure_arg(p,keys+2,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value");
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *option(Parser *p,size_t i,int key) {
    p->i=i+1;
    V *values=list(p->d);
    if (key==K_SCALE || key==K_THRESHOLD) add(p->d,values,scalar_field(p,keys[key-1]));
    return measure_option(p,keys[key-1],values,i);
}

void parse_pex_floating(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    int mode=measure_key(p,i,keys);
    int depth=kind==REDUCED_DEPTH;
    int valid=depth ? (mode==K_MAX || mode==K_MIN) : (mode>=K_GROUNDED && mode<=K_REMOVE);
    if (!valid || boundary(p,i,1))
        issue(p,i,lit(depth ? "Expected MAX or MIN" : "Expected GROUNDED, ALL, REDUCED or REMOVE"));
    add(p->d,args,option(p,i,mode));
    i=peek_field(p);
    int setting=mode==K_GROUNDED ? K_SCALE : mode==K_MAX ? K_THRESHOLD : 0;
    if (setting && measure_key(p,i,keys)==setting && !boundary(p,i,0)) {
        add(p->d,args,option(p,i,setting));
        i=peek_field(p);
    }
    if (!depth && measure_key(p,i,keys)==K_IGNORE && !boundary(p,i,1)) {
        add(p->d,args,option(p,i,K_IGNORE));
        i=peek_field(p);
    }
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_setting(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *option=svrf_at(get(n,"arguments"),1);
    V *value=(V *)svrf_at(svrf_field(option,"arguments"),0);
    if (!value) return;
    if (visit) visit(ctx,value);
    if (is_node(value,N_NumberLiteral)!=(visit==NULL)) return;
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && equals(svrf_text(svrf_field(option,"kind")),"SCALE") && x<=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("SCALE requires a positive factor"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_floating(Doc *d,V *n,int kind) {
    (void)kind;
    check_setting(d,n,NULL,NULL,NULL);
}

void validate_pex_floating_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    check_setting(d,n,lookup,visit,ctx);
}
