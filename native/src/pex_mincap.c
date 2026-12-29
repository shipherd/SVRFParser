#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { MINCAP=1, RONLY };
enum { K_COMBINE=1, K_REMOVE, K_NO };
static const char *const cap_keys[]={"COMBINE","REMOVE","NO",NULL};
static const char *const res_modes[]={"SPARSIFY","AGGRESSIVE",NULL};

int pex_mincap_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"REDUCE")) return 0;
    Str last=svrf_text(svrf_at(words,2));
    if (equals(last,"MINCAP")) return MINCAP;
    return equals(last,"RONLY") ? RONLY : 0;
}

static int boundary(const Parser *p,size_t i,int in_field) {
    if (i>=p->limit) return 1;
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
    /* A field may precede a prefix AND A B, but must not take A from A AND B. */
    if (in_field && field_starts_statement(p,op)) {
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
    /* A trailing qualifier must not absorb the next row's definition. */
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) issue(p,j,lit("Incomplete qualified name in PEX REDUCE"));
    }
    return i;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,cap_keys) || boundary(p,i,1);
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

static V *threshold(Parser *p,size_t i) {
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,lit("MINCAP requires a numeric threshold"));
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,lit("MINCAP requires a numeric threshold"));
    }
    V *value=measure_arg(p,cap_keys,SCALAR,35,MEASURE_NUMERIC,"MINCAP","a numeric threshold");
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *flag(Parser *p,size_t i,const char *key) {
    p->i=i+1;
    return measure_option(p,key,list(p->d),i);
}

void parse_pex_mincap(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    if (kind==MINCAP) {
        int mode=measure_key(p,i,cap_keys);
        if ((mode!=K_COMBINE && mode!=K_REMOVE) || boundary(p,i,0))
            issue(p,i,lit("Expected COMBINE or REMOVE in PEX REDUCE MINCAP"));
        add(p->d,args,flag(p,i,cap_keys[mode-1]));
        i=peek_field(p);
        if (mode==K_REMOVE && measure_key(p,i,cap_keys)==K_NO && !boundary(p,i,1))
            add(p->d,args,flag(p,i,cap_keys[K_NO-1]));
        else add(p->d,args,threshold(p,i));
        i=peek_field(p);
    } else {
        int mode=measure_key(p,i,res_modes);
        if (mode && !boundary(p,i,1)) {
            add(p->d,args,flag(p,i,res_modes[mode-1]));
            i=peek_field(p);
        }
    }
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_threshold(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),1);
    if (!value || is_node(value,N_GeometryOption)) return;
    if (visit) visit(ctx,value);
    if (is_node(value,N_NumberLiteral) != (visit==NULL)) return;
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && x<=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("MINCAP requires a positive capacitance"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_mincap(Doc *d,V *n,int kind) {
    if (kind==MINCAP) check_threshold(d,n,NULL,NULL,NULL);
}

void validate_pex_mincap_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    check_threshold(d,n,lookup,visit,ctx);
}
