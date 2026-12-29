#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const switches[]={"NO","YES",NULL};
static const char expected[]="Expected a positive resistance or NO";

int pex_unshort_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==5 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"NETLIST") && equals(svrf_text(svrf_at(words,2)),"UNSHORT") &&
           equals(svrf_text(svrf_at(words,3)),"DEVICE") && equals(svrf_text(svrf_at(words,4)),"PINS");
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) || (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
                                      field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,const char *message) {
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

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,switches) || boundary(p,i);
}

static svrf_visit preserve_spelling(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name"));
        field((V *)n,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *resistance(Parser *p,size_t i,const char *command) {
    size_t end=measure_scalar_end(p,i,reserved);
    /* Numeric expressions can continue with an operator on the next line. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) bad_field(p,i,expected);
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            bad_field(p,i,expected);
    V *value=measure_arg(p,switches,SCALAR,35,MEASURE_NUMERIC,command,"a numeric value");
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_spelling,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_pex_unshort(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (field_definition(p,p->i-1)) {
        p->i--;
        bad_field(p,p->i,"Expected PINS after UNSHORT DEVICE");
    }
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        /* A dangling qualifier must not join a variable to the next definition. */
        if (part(p,i)) {
            for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
                if (!part(p,j+1)) bad_field(p,j,"Expected a qualified variable name");
        }
        if (boundary(p,i)) break;
        int key=measure_key(p,i,switches);
        if (key) {
            p->i=i+1;
            add(p->d,args,measure_option(p,switches[key-1],list(p->d),i));
        } else add(p->d,args,resistance(p,i,command));
    }
    p->window=outer;
}

static void invalid(Doc *d,V *value) {
    diagnostic(d,"semantic.directive.invalid_value",lit(expected),SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_unshort(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    if (svrf_count(args)!=1) {
        diagnostic(d,"semantic.directive.argument_shape",lit("Expected exactly one resistance or NO"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    V *value=(V *)svrf_at(args,0);
    double x;
    if (is_node(value,N_GeometryOption)) {
        if (!equals(svrf_text(get(value,"kind")),"NO")) invalid(d,value);
    } else if (is_node(value,N_NumberLiteral) && (!checked_scalar(d,value,&x,NULL,NULL) || x<=0)) {
        invalid(d,value);
    }
}

void validate_pex_unshort_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    if (svrf_count(args)!=1) return;
    V *value=(V *)svrf_at(args,0);
    if (is_node(value,N_GeometryOption) || is_node(value,N_NumberLiteral)) return;
    visit(ctx,value);
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && x<=0) invalid(d,value);
}
