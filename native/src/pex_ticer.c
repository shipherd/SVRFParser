#include "measurement_fields.h"
#include "typed_directives.h"
#include <math.h>

enum { K_PORTMERGE=1, K_MAXDEG, K_GLOBAL, K_AUTO, K_NO };
static const char *const keys[]={"PORTMERGE","MAXDEG","GLOBAL","AUTO","NO","YES",NULL};

int pex_ticer_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"REDUCE") && equals(svrf_text(svrf_at(words,2)),"TICER");
}

static int boundary(const Parser *p,size_t i,int required) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (op>=p->limit || !has(p,op,F_INFIX_BP) || at(p,op,"BY") || at(p,op+1,":") ||
            at(p,op+1,"::") || field_definition(p,op)) return 0;
    } else {
        if (!part(p,i)) return 0;
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
        op=name_end(p,i);
    }
    /* Keep A AND B intact, but allow an operand followed by prefix AND A B. */
    if (required && field_starts_statement(p,op)) {
        size_t right=measure_atom_end(p,nonl(p,op+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
            !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static size_t recovery_end(const Parser *p,size_t end) {
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,i);
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) issue(p,j,lit("Expected a qualified name in PEX REDUCE"));
    }
    return i;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name"));
        field((V *)n,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *scalar_field(Parser *p,size_t i,const char *key) {
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    for (size_t j=i+1;j<end;j++) {
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    }
    /* Keep trailing options with a malformed group, not the next statement. */
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=recovery_end(p,nonl(p,end));
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value");
    p->recovery_stop=previous;
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *flag(Parser *p,size_t i,int key) {
    p->i=i+1;
    return measure_option(p,keys[key-1],list(p->d),i);
}

static V *option(Parser *p,size_t i,int key,int auto_only) {
    if (key==K_GLOBAL) return flag(p,i,key);
    p->i=i+1;
    size_t j=peek_field(p);
    int next=measure_key(p,j,keys);
    V *values=list(p->d);
    if (key==K_MAXDEG && next==K_AUTO && !boundary(p,j,1))
        add(p->d,values,flag(p,j,K_AUTO));
    else if (auto_only)
        issue(p,j,lit("Expected AUTO when MAXDEG has no preceding frequency"));
    else if (!next && !boundary(p,j,1))
        add(p->d,values,scalar_field(p,j,keys[key-1]));
    return measure_option(p,keys[key-1],values,i);
}

void parse_pex_ticer(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    int first=measure_key(p,i,keys);
    if (first==K_NO && !boundary(p,i,1)) {
        add(p->d,args,flag(p,i,K_NO));
        i=peek_field(p);
    } else if (first==K_MAXDEG && !boundary(p,i,0)) {
        add(p->d,args,option(p,i,K_MAXDEG,1));
        i=peek_field(p);
    } else {
        add(p->d,args,scalar_field(p,i,command));
        i=peek_field(p);
        for (int key=K_PORTMERGE;key<=K_GLOBAL;key++) {
            if (measure_key(p,i,keys)==key && !boundary(p,i,1)) {
                add(p->d,args,option(p,i,key,0));
                i=peek_field(p);
            }
        }
    }
    if (!boundary(p,i,0)) issue(p,i,lit("Unexpected field after PEX REDUCE TICER"));
    p->window=outer;
}

static void check_values(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        V *value=arg;
        if (is_node(arg,N_GeometryOption)) {
            value=(V *)svrf_at(get(arg,"arguments"),0);
            if (!value || is_node(value,N_GeometryOption)) continue;
        }
        if (visit) visit(ctx,value);
        if (is_node(value,N_NumberLiteral) != (visit==NULL)) continue;
        int degree=arg!=value && equals(svrf_text(get(arg,"kind")),"MAXDEG");
        double x;
        const char *message=NULL;
        if (!(degree ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) {
            if (!visit && !degree) message="Expected a finite TICER value";
        } else if (arg==value) {
            if (x<=0) message="Expected a positive TICER frequency";
        } else if (equals(svrf_text(get(arg,"kind")),"PORTMERGE")) {
            if (x<0) message="Expected a nonnegative PORTMERGE range";
        } else if (degree && (x<2 || x>12 || x!=floor(x) || !integral_operand(d,value,lookup,ctx)))
            message="MAXDEG requires an integer from 2 to 12";
        if (message) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
    }
}

void validate_pex_ticer(Doc *d,V *n,int kind) {
    (void)kind;
    check_values(d,n,NULL,NULL,NULL);
    V *args=get(n,"arguments");
    V *last=(V *)svrf_at(args,svrf_count(args)-1);
    if (is_node(last,N_GeometryOption) && equals(svrf_text(get(last,"kind")),"GLOBAL")) {
        if (equals(svrf_text(svrf_field(svrf_at(args,1),"kind")),"PORTMERGE"))
            result_config_note(d,last,"semantic.directive.argument_shape",
                               "GLOBAL and PORTMERGE require different extraction flows",1);
        else result_config_note(d,last,"semantic.pex.deprecated_ticer_global","Deprecated TICER option GLOBAL",0);
    }
}

void validate_pex_ticer_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    check_values(d,n,lookup,visit,ctx);
}

typedef struct {
    PPIndex *guards;
    PPPath *enabled,*forced_off,*modes;
} Ticer;

static void collect_modes(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Ticer *state=ctx;
    int ticer=pex_ticer_head(n);
    if (!ticer && !pex_reduce_modes_head(n)) return;
    const V *first=svrf_at(get(n,"arguments"),0);
    Str key=svrf_text(svrf_field(first,"kind"));
    if (ticer) {
        if (!equals(key,"NO")) pp_remember(state->guards,&state->enabled,region);
    } else if (equals(key,"FORCE")) pp_remember(state->guards,&state->forced_off,region);
    else if (equals(key,"YES")) pp_remember(state->guards,&state->modes,region);
}

static void check_details(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || svrf_count(get(n,"keywords"))!=2 || !pex_netlist_head(n)) return;
    Ticer *state=ctx;
    int level=pp_coverage_excluding(state->guards,state->enabled,state->forced_off,region);
    if (!level) return;
    int shared=pp_coverage(state->guards,state->modes,region);
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) continue;
        Str key=svrf_text(get(arg,"kind"));
        int totem=equals(key,"TOTEM") || equals(key,"TOTEM CALIBRATED");
        /* Shared detail warnings are already emitted by the reduction modes. */
        if (totem || equals(key,"CLOCATION") || equals(key,"CLAYER") ||
            (!shared && (equals(key,"MLAYER") || equals(key,"RLAYER") || equals(key,"RLENGTH") ||
                         equals(key,"RLOCATION") || equals(key,"RTHICKNESS") || equals(key,"RWIDTH") ||
                         equals(key,"RWIDTH MINIMUM") || equals(key,"RWIDTH RMINWIDTH"))))
            result_config_note(d,arg,"semantic.pex.reduce_netlist","Netlist option conflicts with TICER reduction",
                               totem && level==2);
    }
}

void check_pex_ticer(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Ticer state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_modes,&state);
    if (state.enabled) pp_visit_configuration(d,statements,guards,root,check_details,&state);
}
