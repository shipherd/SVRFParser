#include "typed_directives.h"
#include "measurement_fields.h"

enum { MINRES=1, MINMUTUAL };
enum { K_COMBINE=1, K_SHORT, K_LAYERWISE, K_FIXEDNODES };
static const char *const keys[]={"COMBINE","SHORT","LAYERWISE","FIXEDNODES",NULL};

int pex_reduce_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"REDUCE")) return 0;
    Str last=svrf_text(svrf_at(words,2));
    if (equals(last,"MINRES")) return MINRES;
    return equals(last,"MINMUTUAL") ? MINMUTUAL : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) || (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
                                       field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    if (at(p,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit("A PEX reduction"));
    }
    size_t end=i;
    while (!boundary(p,end)) {
        if (p->t[end].tag==T_NL) {
            end=nonl(p,end);
            if (end>=p->limit || (!measure_key(p,end,keys) && p->t[end].tag!=T_NUM)) break;
        } else end++;
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    /* A dangling qualifier must not absorb the next row's definition. */
    if (i<p->limit && p->t[i].tag==T_ID) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) bad_field(p,j,lit("Expected a qualified name in PEX REDUCE"));
    }
    return i;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static void option(Parser *p,V *args,size_t i,int key) {
    p->i=i+1;
    add(p->d,args,measure_option(p,keys[key-1],list(p->d),i));
}

void parse_pex_reduce(Parser *p,V *n,int kind,const char *command) {
    /* Dictionary statements bypass simple_unit. Include wrapped fields in recovery. */
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    int flag=0;
    size_t i=peek_field(p);
    if (kind==MINRES) {
        int mode=measure_key(p,i,keys);
        if ((mode!=K_COMBINE && mode!=K_SHORT) || next_layer_infix(p))
            bad_field(p,i,lit("Expected COMBINE or SHORT in PEX REDUCE MINRES"));
        option(p,args,i,mode);
        flag=mode==K_COMBINE ? K_LAYERWISE : K_FIXEDNODES;
        i=peek_field(p);
    } else if (boundary(p,i)) {
        /* Preserve the semantic missing-argument diagnostic for MINMUTUAL. */
        p->window=outer;
        return;
    }
    if (measure_scalar_end(p,i,reserved)==SIZE_MAX)
        bad_field(p,i,join(p->d,lit(command),lit(" requires a numeric threshold")));
    add(p->d,args,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,command,"a numeric threshold"));
    i=peek_field(p);
    if (flag && measure_key(p,i,keys)==flag && !next_layer_infix(p)) {
        option(p,args,i,flag);
        i=peek_field(p);
    }
    if (!boundary(p,i)) bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_threshold(Doc *d,V *value,int kind,ScalarLookup lookup,void *ctx) {
    double x;
    if (!checked_scalar(d,value,&x,lookup,ctx)) return;
    const char *message=NULL;
    if (kind==MINRES && x<0) message="MINRES requires a nonnegative resistance";
    if (kind==MINMUTUAL && (x<=0 || x>=1))
        message="MINMUTUAL requires a coupling coefficient strictly between 0 and 1";
    if (message) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_reduce_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    int kind=pex_reduce_head(n);
    V *value=(V *)svrf_at(get(n,"arguments"),kind==MINRES ? 1 : 0);
    if (value && !is_node(value,N_NumberLiteral)) check_threshold(d,value,kind,lookup,ctx);
}

void validate_pex_reduce(Doc *d,V *n,int kind) {
    V *value=(V *)svrf_at(get(n,"arguments"),kind==MINRES ? 1 : 0);
    if (!value)
        diagnostic(d,"semantic.directive.missing_argument",lit("PEX REDUCE MINMUTUAL requires a numeric threshold"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(value,N_NumberLiteral)) check_threshold(d,value,kind,NULL,NULL);
}
