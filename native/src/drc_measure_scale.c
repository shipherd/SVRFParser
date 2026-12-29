#include "typed_directives.h"
#include "directive_scalars.h"

enum { SCALE_DENSITY=1, SCALE_NAR };

int drc_measure_scale_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"DRC") ||
        !equals(svrf_text(svrf_at(words,1)),"MAGNIFY")) return 0;
    Str last=svrf_text(svrf_at(words,2));
    if (equals(last,"DENSITY")) return SCALE_DENSITY;
    return equals(last,"NAR") ? SCALE_NAR : 0;
}

void parse_drc_measure_scale(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=scalar_peek(p);
    if (!scalar_boundary(p,i,1)) {
        add(p->d,get(n,"arguments"),directive_scalar(p,i,command,"a numeric magnification",scalar_reserved));
        i=scalar_peek(p);
        if (!scalar_boundary(p,i,0)) scalar_issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    }
    p->window=outer;
}

static void check_factor(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    V *literal=value;
    while (is_node(literal,N_UnaryOp)) {
        Str op=svrf_text(get(literal,"op"));
        if (!equals(op,"+") && !equals(op,"-")) break;
        literal=get(literal,"operand");
    }
    if (checked_scalar(d,value,&x,lookup,ctx) ? x<=0 : is_node(literal,N_NumberLiteral))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive magnification"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_drc_measure_scale(Doc *d,V *n,int kind) {
    (void)kind;
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a numeric magnification"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(value,N_NumberLiteral)) check_factor(d,value,NULL,NULL);
}

void validate_drc_measure_scale_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_factor(d,value,lookup,ctx);
}

typedef struct { PPIndex *guards; PPPath *seen[2]; } MeasureScales;

static void check_once(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    int kind=drc_measure_scale_head(n);
    if (!kind) return;
    MeasureScales *state=ctx;
    PPPath **previous=&state->seen[kind-1];
    int level=pp_coverage(state->guards,*previous,region);
    if (level) result_config_note(d,n,"semantic.results.duplicate",
        kind==SCALE_DENSITY ? "Repeated DRC MAGNIFY DENSITY" : "Repeated DRC MAGNIFY NAR",level==2);
    pp_remember(state->guards,previous,region);
}

void check_drc_measure_scale(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    MeasureScales state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_once,&state);
}
