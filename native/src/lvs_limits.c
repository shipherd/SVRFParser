#include "typed_directives.h"
#include "measurement_fields.h"

enum { PROPERTY_LIMIT=1, SIGNATURE_LIMIT };
static const char *const all_key[]={"ALL",NULL};

int lvs_limits_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"LVS") ||
        !equals(svrf_text(svrf_at(words,count-1)),"MAXIMUM")) return 0;
    Str key=svrf_text(svrf_at(words,1));
    if (count==3) return equals(key,"SIGNATURE") ? SIGNATURE_LIMIT : 0;
    return equals(key,"PROPERTY") && equals(svrf_text(svrf_at(words,2)),"RESOLUTION") ? PROPERTY_LIMIT : 0;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int boundary(const Parser *p,size_t i,int in_field) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !qualifier(p,i+1) && field_starts_statement(p,i))) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (!has(p,op,F_INFIX_BP) || qualifier(p,op+1) || field_definition(p,op)) return 0;
    } else {
        if (!part(p,i)) return 0;
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
        op=name_end(p,i);
    }
    /* Keep a count before prefix AND A B, but preserve the left input of A AND B. */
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

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    for (;;) {
        /* A trailing qualifier cannot claim a definition on the next row. */
        size_t tail=local_name_end(p,end);
        if (part(p,end) && qualifier(p,tail)) tail++;
        else if (boundary(p,end,0)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) tail=close+1;
        }
        end=nonl(p,tail);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        size_t end=local_name_end(p,i);
        if (qualifier(p,end)) issue(p,end,lit("Expected a qualified name"));
    }
    return i;
}

static int reserved(const Parser *p,size_t i) {
    if (at(p,i,"$")) return boundary(p,i+1,0);
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,all_key) || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *node) {
    if (is_node(node,N_LayerRef)) {
        Doc *d=ctx;
        Span span=svrf_node_span(node);
        Str name=svrf_text(svrf_field(node,"name")),spelling=svrf_source(d,span);
        if (!equal(name,spelling)) field((V *)node,"name",spelled_str(d,name,spelling,span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *limit_value(Parser *p,size_t i,const char *command) {
    if (measure_key(p,i,all_key)) {
        p->i=i+1;
        return measure_option(p,"ALL",list(p->d),i);
    }
    /* A function-like namespace (e.g. Count::N) is not itself a call. */
    size_t name=local_name_end(p,i);
    size_t end=name>i+1 && at(p,name,"(") && p->t[name-1].b.byte!=p->t[name].a.byte
        ? name : measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(command),lit(" requires a numeric limit or ALL")));
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !qualifier(p,j-1) && reserved(p,j))
            issue(p,i,join(p->d,lit(command),lit(" requires a numeric limit or ALL")));
    /* A balanced group can still contain a malformed expression. */
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,all_key,SCALAR,35,MEASURE_NUMERIC,command,"a numeric limit or ALL");
    p->recovery_stop=previous;
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_lvs_limits(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=peek_field(p);
    if (!boundary(p,i,1)) {
        add(p->d,get(n,"arguments"),limit_value(p,i,command));
        i=peek_field(p);
        if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    }
    p->window=outer;
}

static void check_limit(Doc *d,V *value,int kind,ScalarLookup lookup,void *ctx) {
    double x;
    int positive=kind==SIGNATURE_LIMIT;
    if (checked_scalar(d,value,&x,lookup,ctx) &&
        (!is_integer(x) || x<(positive ? 1 : 0) || !integral_operand(d,value,lookup,ctx)))
        diagnostic(d,"semantic.directive.invalid_value",
                   lit(positive ? "Expected a positive integer" : "Expected a nonnegative integer"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_lvs_limits(Doc *d,V *n,int kind) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a numeric limit or ALL"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(value,N_NumberLiteral)) check_limit(d,value,kind,NULL,NULL);
}

void validate_lvs_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value || is_node(value,N_GeometryOption)) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_limit(d,value,lvs_limits_head(n),lookup,ctx);
}

typedef struct { PPIndex *guards; PPPath *seen; } PropertyLimits;

static void check_property(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || lvs_limits_head(n)!=PROPERTY_LIMIT) return;
    PropertyLimits *limits=ctx;
    int level=pp_coverage(limits->guards,limits->seen,region);
    if (level) result_config_note(d,n,"semantic.lvs_limits.duplicate_property_resolution",
                                  "Repeated LVS PROPERTY RESOLUTION MAXIMUM",level==2);
    pp_remember(limits->guards,&limits->seen,region);
}

void check_lvs_limits(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    PropertyLimits limits={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_property,&limits);
}
