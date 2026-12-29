#include "typed_directives.h"
#include "directive_scalars.h"

enum { MAX_RETURNS=1, MINLENGTH, INDUCTANCE_RANGE };

int pex_inductance_limits_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"INDUCTANCE")) return 0;
    Str key=svrf_text(svrf_at(words,2));
    if (count==4)
        return equals(key,"MAX") && equals(svrf_text(svrf_at(words,3)),"RETURNS") ? MAX_RETURNS : 0;
    if (equals(key,"MINLENGTH")) return MINLENGTH;
    return equals(key,"RANGE") ? INDUCTANCE_RANGE : 0;
}

void parse_pex_inductance_limits(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=scalar_peek(p);
    if (!scalar_boundary(p,i,1)) {
        add(p->d,get(n,"arguments"),directive_scalar(p,i,command,"a numeric value",scalar_reserved));
        i=scalar_peek(p);
        if (!scalar_boundary(p,i,0)) scalar_issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    }
    p->window=outer;
}

static void check_limit(Doc *d,V *value,int kind,ScalarLookup lookup,void *ctx) {
    double x;
    if (!(kind==MAX_RETURNS ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) return;
    const char *message=NULL;
    if (kind==MAX_RETURNS) {
        if (x<=0 || !is_integer(x) || !integral_operand(d,value,lookup,ctx))
            message="Expected a positive integer return count";
    } else if (x<0) message="Expected a nonnegative distance";
    if (message) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_inductance_limits(Doc *d,V *n,int kind) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a numeric inductance limit"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(value,N_NumberLiteral)) check_limit(d,value,kind,NULL,NULL);
}

void validate_pex_inductance_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_limit(d,value,pex_inductance_limits_head(n),lookup,ctx);
}
