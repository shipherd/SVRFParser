#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { K_ABSOLUTE=1, K_RATIO, K_NO, K_AND, K_OR, K_SCALE };
static const char *const keys[]={"ABSOLUTE","RATIO","NO","AND","OR","SCALE",NULL};

int pex_reduce_cc_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"REDUCE") && equals(svrf_text(svrf_at(words,2)),"CC");
}

static int connector(const Parser *p,size_t i) {
    /* With layer operands, AND/OR starts a separate operation. */
    int key=measure_key(p,i,keys);
    if (key!=K_AND && key!=K_OR) return 0;
    size_t j=nonl(p,i+1);
    if (j>=p->limit || measure_key(p,j,keys) || !can_expr(p,j) ||
        field_definition(p,j) || field_starts_statement(p,j)) return 1;
    Parser view=*p;
    view.i=j;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i,int value) {
    if (i>=p->limit) return 1;
    int key=measure_key(p,i,keys);
    if (key==K_AND || key==K_OR) return !connector(p,i);
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (op>=p->limit || !has(p,op,F_INFIX_BP) || at(p,op+1,":") ||
            at(p,op+1,"::") || field_definition(p,op)) return 0;
    } else {
        if (!part(p,i)) return 0;
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
        op=name_end(p,i);
    }
    if (connector(p,op)) return 0;
    /* Leave 'A AND B' intact, but a required value may precede 'AND A B'. */
    if (value && field_starts_statement(p,op)) {
        size_t right=measure_atom_end(p,nonl(p,op+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
            !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) issue(p,j,lit("Expected a qualified name in PEX REDUCE CC"));
    }
    return i;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,1);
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
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    }
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value");
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *option(Parser *p,size_t i,int key) {
    p->i=i+1;
    V *values=list(p->d);
    if (key==K_ABSOLUTE || key==K_RATIO || key==K_SCALE)
        add(p->d,values,scalar_field(p,keys[key-1]));
    return measure_option(p,keys[key-1],values,i);
}

void parse_pex_reduce_cc(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    int mode=measure_key(p,i,keys);
    if (!mode || mode>K_NO || boundary(p,i,1))
        issue(p,i,lit("Expected ABSOLUTE, RATIO or NO in PEX REDUCE CC"));
    add(p->d,args,option(p,i,mode));
    i=peek_field(p);
    if (mode==K_ABSOLUTE) {
        if (connector(p,i)) {
            int key=measure_key(p,i,keys);
            add(p->d,args,option(p,i,key));
            i=peek_field(p);
            if (measure_key(p,i,keys)!=K_RATIO || boundary(p,i,0))
                issue(p,i,join(p->d,lit("Expected RATIO after "),lit(keys[key-1])));
        }
        if (measure_key(p,i,keys)==K_RATIO && !boundary(p,i,0)) {
            add(p->d,args,option(p,i,K_RATIO));
            i=peek_field(p);
        }
    }
    if (mode!=K_NO && measure_key(p,i,keys)==K_SCALE && !boundary(p,i,0)) {
        add(p->d,args,option(p,i,K_SCALE));
        i=peek_field(p);
    }
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_values(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        V *value=(V *)svrf_at(svrf_field(arg,"arguments"),0);
        if (!value) continue;
        if (visit) visit(ctx,value);
        if (is_node(value,N_NumberLiteral) != (visit==NULL)) continue;
        double x;
        if (!checked_scalar(d,value,&x,lookup,ctx)) continue;
        Str key=svrf_text(svrf_field(arg,"kind"));
        const char *message;
        if (equals(key,"ABSOLUTE") && x<=0) message="ABSOLUTE requires a positive capacitance";
        else if (equals(key,"RATIO") && (x<0 || x>1)) message="RATIO must be between 0 and 1";
        else continue;
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
    }
}

void validate_pex_reduce_cc(Doc *d,V *n,int kind) {
    (void)kind;
    check_values(d,n,NULL,NULL,NULL);
}

void validate_pex_reduce_cc_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    check_values(d,n,lookup,visit,ctx);
}

typedef struct {
    PPIndex *guards;
    PPPath *owners;
} Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_reduce_cc_head(n)) return;
    Settings *settings=ctx;
    int level=pp_coverage(settings->guards,settings->owners,region);
    if (level) result_config_note(d,n,"semantic.pex.duplicate_reduce_cc","Repeated PEX REDUCE CC",level==2);
    pp_remember(settings->guards,&settings->owners,region);
}

void check_pex_reduce_cc(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
