#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const keys[]={"RANGE",NULL};
static const char *const expected="Expected a numeric temperature";

int pex_temperature_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"EXTRACT") &&
           equals(svrf_text(svrf_at(words,2)),"TEMPERATURE");
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (op>=p->limit || !has(p,op,F_INFIX_BP) || at(p,op+1,":") || at(p,op+1,"::") ||
            field_definition(p,op)) return 0;
    } else {
        if (!part(p,i)) return 0;
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
        op=name_end(p,i);
    }
    /* A prefix boolean with both inputs does not own the preceding temperature. */
    if (has(p,op,F_PREFIX_BOOLEAN_OPS) || at(p,op,"NOT")) {
        size_t rhs=measure_atom_end(p,nonl(p,op+1));
        if (rhs<p->limit && measure_atom_end(p,rhs)!=SIZE_MAX &&
            !field_definition(p,rhs) && !field_starts_statement(p,rhs)) return 0;
    }
    return 1;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static size_t peek_field(Parser *p,size_t start) {
    size_t i=nonl(p,start);
    /* Do not attach a broken qualifier to the next row's assignment. */
    if (part(p,i))
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) issue(p,j,"Expected a qualified variable name");
    return i;
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Span span=svrf_node_span(v);
        Str name=svrf_text(svrf_field(v,"name"));
        field((V *)v,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static V *term(Parser *p,size_t start) {
    /* Check every factor before expr can take a new statement as its RHS. */
    size_t i=start,end;
    int quoted=0;
    for (;;) {
        while (at(p,i,"+") || at(p,i,"-") || at(p,i,"!") || at(p,i,"~")) i++;
        if (reserved(p,i)) issue(p,start,expected);
        end=measure_atom_end(p,i);
        if (end<p->limit && p->t[i].tag==T_ID && at(p,end,"(") &&
            (p->t[end-1].b.byte==p->t[end].a.byte || has(p,i,F_FUNCTION_LIKE_NAMES)))
            end=measure_atom_end(p,end);
        if (end==SIZE_MAX) issue(p,start,expected);
        for (size_t j=i+1;j<end;j++) {
            quoted|=p->t[j].tag==T_STR;
            if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
                !at(p,j-1,"::") && !at(p,j-1,"$") && reserved(p,j)) issue(p,start,expected);
        }
        size_t op=nonl(p,end);
        if (!at(p,op,"*") && !at(p,op,"/") && !at(p,op,"%") && !at(p,op,"^")) break;
        i=peek_field(p,op+1);
    }
    p->i=start;
    size_t previous_stop=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,keys,SCALAR,36,MEASURE_NUMERIC,"PEX EXTRACT TEMPERATURE","a numeric temperature");
    p->recovery_stop=previous_stop;
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *temperature(Parser *p,size_t start,int split_signs) {
    V *value=term(p,start);
    for (;;) {
        size_t op=nonl(p,p->i);
        if (!at(p,op,"+") && !at(p,op,"-")) return value;
        /* "a -b" starts another field; "a-b" and "a - b" are arithmetic. */
        if (svrf_node_span(value).end.byte<p->t[op].a.byte &&
            (split_signs || op+1>=p->limit || p->t[op].b.byte==p->t[op+1].a.byte)) return value;
        V *right=term(p,peek_field(p,op+1));
        V *sum=measure_item(p,N_BinaryOp,"op",strv(p->d,spelling(p,op)),start);
        field(sum,"left",value);
        field(sum,"right",right);
        value=sum;
    }
}

V *pex_corner_temperatures(Parser *p) {
    static const char *const reserved[]={"RANGE","DP","TEMPERATURE",NULL};
    V *values=list(p->d);
    size_t i=peek_field(p,p->i);
    while (!boundary(p,i)) {
        if (measure_key(p,i,reserved)) issue(p,i,"Unexpected qualifier in corner temperatures");
        add(p->d,values,temperature(p,i,0));
        i=peek_field(p,p->i);
    }
    if (!svrf_count(values)) issue(p,i,expected);
    return values;
}

static V *temperature_range(Parser *p,size_t start) {
    /* Retry with spaced signs only when arithmetic leaves too few fields. */
    for (int split=0;;split=1) {
        p->i=start+1;
        V *values=list(p->d);
        for (int j=0;j<3;j++) {
            size_t i=peek_field(p,p->i);
            if (!split && j && boundary(p,i)) break;
            add(p->d,values,temperature(p,i,split && j<2));
        }
        if (svrf_count(values)==3) return measure_option(p,"RANGE",values,start);
    }
}

void parse_pex_temperature(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p,p->i);
    while (!boundary(p,i)) {
        if (measure_key(p,i,keys)) {
            if (svrf_count(args)!=1) issue(p,i,"RANGE requires one preceding temperature");
            add(p->d,args,temperature_range(p,i));
            i=peek_field(p,p->i);
            if (!boundary(p,i)) issue(p,i,"Unexpected field after temperature range");
            break;
        }
        add(p->d,args,temperature(p,i,0));
        i=peek_field(p,p->i);
    }
    p->window=outer;
}

void validate_pex_temperature(Doc *d,V *n,int kind) {
    (void)kind;
    if (!svrf_count(get(n,"arguments")))
        diagnostic(d,"semantic.directive.missing_argument",lit(expected),SVRF_ERROR,svrf_node_span(n));
}

void validate_pex_temperature_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        V *values=is_node(arg,N_GeometryOption) ? get(arg,"arguments") : NULL;
        size_t count=values ? svrf_count(values) : 1;
        for (size_t j=0;j<count;j++) {
            V *value=values ? (V *)svrf_at(values,j) : arg;
            visit(ctx,value);
            double x;
            checked_scalar(d,value,&x,lookup,ctx);
        }
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } Temperatures;

static void check_row(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_temperature_head(n) || !svrf_count(get(n,"arguments"))) return;
    Temperatures *state=ctx;
    if (pp_reachable(state->seen,region))
        diagnostic(d,"semantic.pex.duplicate_temperature",lit("Repeated PEX EXTRACT TEMPERATURE"),
                   d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(n));
    pp_remember(state->guards,&state->seen,region);
}

void check_pex_temperature(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Temperatures state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_row,&state);
}
