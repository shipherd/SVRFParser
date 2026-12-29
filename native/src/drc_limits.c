#include "directive_scalars.h"
#include "typed_directives.h"

enum { LIMIT_CELL=1, LIMIT_LABEL, LIMIT_DENSITY };
enum { K_PRINT=1, K_ALSO, K_ALL };
static const char *const keys[]={"PRINT","ALSO","ALL","ESTIMATE",NULL};

int drc_limits_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=4 && count!=5) || !equals(svrf_text(svrf_at(words,0)),"DRC") ||
        !equals(svrf_text(svrf_at(words,1)),"MAXIMUM")) return 0;
    Str a=svrf_text(svrf_at(words,2)),b=svrf_text(svrf_at(words,3));
    if (count==4) return equals(a,"RESULTS") && equals(b,"DENSITY") ? LIMIT_DENSITY : 0;
    Str c=svrf_text(svrf_at(words,4));
    if (equals(a,"CELL") && equals(b,"NAME") && equals(c,"LENGTH")) return LIMIT_CELL;
    return equals(a,"UNATTACHED") && equals(b,"LABEL") && equals(c,"WARNINGS") ? LIMIT_LABEL : 0;
}

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,keys) || scalar_reserved(p,i);
}

void parse_drc_limits(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (field_definition(p,p->i-1)) {
        p->i--;
        scalar_issue(p,p->i,lit("Incomplete DRC MAXIMUM directive"));
    }
    V *args=get(n,"arguments");
    size_t i=scalar_peek(p);
    if (kind==LIMIT_DENSITY && measure_key(p,i,keys)==K_PRINT && !scalar_boundary(p,i,1)) {
        size_t j=nonl(p,i+1);
        if (scalar_boundary(p,j,1)) {
            /* PRINT belongs to this directive, not to the following prefix operation. */
            p->window.claimed=p->recovery_stop=j;
            syntax_at(p,i,lit("Expected ALSO after PRINT"));
        }
        if (measure_key(p,j,keys)!=K_ALSO) scalar_issue(p,j,lit("Expected ALSO after PRINT"));
        p->i=j+1;
        add(p->d,args,measure_option(p,"PRINT ALSO",list(p->d),i));
        i=scalar_peek(p);
    }
    if (!scalar_boundary(p,i,1)) {
        if (kind==LIMIT_DENSITY && measure_key(p,i,keys)==K_ALL) {
            p->i=i+1;
            add(p->d,args,measure_option(p,"ALL",list(p->d),i));
        } else {
            V *value=directive_scalar(p,i,command,"a numeric limit",reserved);
            /* The expression parser also accepts bracketed formulas as groups. */
            for (size_t j=i;j<p->i;j++)
                if (at(p,j,"[")) scalar_issue(p,j,lit("Use parentheses in a numeric limit"));
            add(p->d,args,value);
        }
        i=scalar_peek(p);
        if (!scalar_boundary(p,i,0)) scalar_issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    }
    p->window=outer;
}

static V *last_field(V *n) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    return count ? (V *)svrf_at(args,count-1) : NULL;
}

static void check_count(Doc *d,V *value,int kind,ScalarLookup lookup,void *ctx) {
    double x;
    int positive=kind==LIMIT_CELL;
    if (checked_finite_scalar(d,value,&x,lookup,ctx) &&
        (!is_integer(x) || x<positive || !integral_operand(d,value,lookup,ctx)))
        diagnostic(d,"semantic.directive.invalid_value",
                   lit(positive ? "Expected an integer of at least 1" : "Expected an integer of at least 0"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_drc_limits(Doc *d,V *n,int kind) {
    V *value=last_field(n);
    if (is_node(value,N_GeometryOption) && equals(svrf_text(get(value,"kind")),"ALL")) return;
    if (!value || is_node(value,N_GeometryOption))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a maximum count"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(value,N_NumberLiteral)) check_count(d,value,kind,NULL,NULL);
}

void validate_drc_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=last_field(n);
    if (!value || is_node(value,N_GeometryOption)) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_count(d,value,drc_limits_head(n),lookup,ctx);
}

typedef struct LimitInput {
    struct LimitInput *next;
    Str name;
    PPPath *invalid,*possible;
} LimitInput;

typedef struct {
    Doc *d;
    PPIndex *guards;
    PPPath *seen;
    LimitInput *inputs;
    PPRegion *query;
} Limits;

static LimitInput *find_input(Limits *limits,const V *n) {
    Str name=upper(limits->d,svrf_text(svrf_field(n,"name")));
    for (LimitInput *input=limits->inputs;input;input=input->next)
        if (equal(name,input->name)) return input;
    return NULL;
}

static svrf_visit limit_reference(void *ctx,const V *n) {
    if (!is_node(n,N_LayerRef)) return SVRF_VISIT_CHILDREN;
    Limits *limits=ctx;
    LimitInput *input=find_input(limits,n);
    Doc *d=limits->d;
    if (!limits->query && !input) {
        input=alloc_mem(d,sizeof(*input));
        *input=(LimitInput){.next=limits->inputs,.name=upper(d,svrf_text(svrf_field(n,"name")))};
        limits->inputs=input;
    } else if (limits->query && input && !pp_reachable(input->possible,limits->query) &&
               pp_coverage(limits->guards,input->invalid,limits->query)==2) {
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected one numeric limit value"),
                   SVRF_ERROR,svrf_value_span(n));
    }
    return SVRF_SKIP_CHILDREN;
}

static void visit_inputs(Limits *limits,V *n,PPRegion *query) {
    V *value=last_field(n);
    if (!value || is_node(value,N_NumberLiteral) || is_node(value,N_GeometryOption)) return;
    limits->query=query;
    svrf_status status=svrf_walk(value,limit_reference,limits);
    if (status!=SVRF_OK) longjmp(limits->d->failure,status);
}

static void collect_limits(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    int kind=drc_limits_head(n);
    if (!kind) return;
    Limits *limits=ctx;
    visit_inputs(limits,n,NULL);
    if (kind!=LIMIT_CELL) return;
    int level=pp_coverage(limits->guards,limits->seen,region);
    if (level) result_config_note(d,n,"semantic.results.duplicate","Repeated cell name length limit",level==2);
    pp_remember(limits->guards,&limits->seen,region);
}

static int invalid_input(Doc *d,V *n) {
    if (!is_node(n,N_VariableDef)) return 1;
    if (svrf_boolean(get(n,"environment"))) return 0;
    V *values=get(n,"values");
    if (svrf_count(values)!=1) return 1;
    V *value=(V *)svrf_at(values,0);
    double x;
    return is_node(value,N_StringLiteral) || (is_node(value,N_NumberLiteral) && !known_scalar(d,value,&x));
}

/* An unknown scalar may still be valid. Check only watched names, in source order. */
static void check_inputs(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Limits *limits=ctx;
    if (is_node(n,N_VariableDef) || is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment) || is_node(n,N_Group)) {
        LimitInput *input=find_input(limits,n);
        if (input) pp_remember(limits->guards,certain && invalid_input(d,n) ? &input->invalid : &input->possible,region);
    } else if (certain && is_node(n,N_Directive) && drc_limits_head(n)) {
        visit_inputs(limits,n,region);
    }
}

void check_drc_limits(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Limits limits={.d=d,.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_limits,&limits);
    if (limits.inputs) pp_visit_configuration(d,statements,guards,root,check_inputs,&limits);
}
