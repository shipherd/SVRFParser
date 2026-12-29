#include "pp_guards.h"

static int in_range(Tolerance domain,double x) {
    switch (domain) {
    case TOL_ANGLE: return x>=0 && x<=180;
    case TOL_DISTANCE: return x>=0;
    case TOL_FACTOR: return x>0;
    case TOL_RATIO: return x>=0 && x<1;
    default: return 1;
    }
}

static void range_error(Doc *d,V *value,Tolerance domain) {
    static const struct { const char *code,*message; } errors[]={
        [TOL_ANGLE]={"semantic.drc_tolerance.angle","Expected an angle from 0 to 180 degrees"},
        [TOL_DISTANCE]={"semantic.drc_tolerance.distance","Expected a nonnegative distance"},
        [TOL_FACTOR]={"semantic.drc_tolerance.factor","Expected a positive tolerance factor"},
        [TOL_RATIO]={"semantic.drc_tolerance.ratio","Expected a tolerance in [0, 1)"}
    };
    diagnostic(d,errors[domain].code,lit(errors[domain].message),SVRF_ERROR,svrf_value_span(value));
}

void validate_drc_tolerance(Doc *d,V *value,Tolerance domain,ScalarLookup lookup,void *ctx,V **pending) {
    size_t before=d->nd;
    double x;
    int known=checked_scalar(d,value,&x,lookup,ctx);
    if (known && !in_range(domain,x)) range_error(d,value,domain);
    int unresolved=!known && d->nd==before;
    if (unresolved || domain==TOL_FACTOR || domain==TOL_RATIO) {
        if (!*pending) *pending=list(d);
        if (unresolved) add(d,*pending,value);
    }
}

/* The private work list contains only unresolved, syntactically valid expressions. */
static int compare_site(const void *a,const void *b) {
    uintptr_t x=(uintptr_t)*(V *const *)a,y=(uintptr_t)*(V *const *)b;
    return (x>y)-(x<y);
}

typedef struct Binding {
    struct Binding *next;
    Str name;
    PPRegion *owner;
    int nonscalar;
} Binding;

typedef struct {
    Doc *d;
    PPIndex *guards;
    List *pending;
    PPPath *seen[3];
    Binding *bindings;
    int has_list,has_choice;
    OutputNumber read;
    void *ctx;
    PPRegion *query,*pivot;
} Tolerances;

static svrf_visit check_arity(void *ctx,const V *ref) {
    Tolerances *t=ctx;
    if (!is_node(ref,N_LayerRef)) return SVRF_VISIT_CHILDREN;
    Str name=upper(t->d,svrf_text(svrf_field(ref,"name")));
    PPPath *paths=NULL;
    for (Binding *b=t->bindings;b;b=b->next) {
        if (!equal(name,b->name) || !pp_compatible(b->owner,t->query)) continue;
        if (!b->nonscalar) return SVRF_SKIP_CHILDREN;
        pp_remember(t->guards,&paths,b->owner);
    }
    if (pp_coverage(t->guards,paths,t->query)==2)
        diagnostic(t->d,"semantic.drc_tolerance.arity",lit("Expected one numeric tolerance value"),
                   SVRF_ERROR,svrf_value_span(ref));
    return SVRF_SKIP_CHILDREN;
}

static int operand(void *ctx,V *ref,double *x) {
    Tolerances *t=ctx;
    if (!is_node(ref,N_LayerRef)) return 0;
    if (t->read(t->ctx,t->query,ref,x)) return 1;
    Str name=upper(t->d,svrf_text(get(ref,"name")));
    for (Binding *b=t->bindings;b;b=b->next) {
        if (equal(name,b->name) && pp_compatible(b->owner,t->query) && !pp_guaranteed(b->owner,t->query)) {
            t->pivot=b->owner;
            break;
        }
    }
    return 0;
}

/* Keep all operands in the same configuration when refining a disagreement. */
static int always_invalid(Tolerances *t,V *value,Tolerance domain,PPRegion *region) {
    enum { LIMIT=8 };
    PPRegion arms[LIMIT][2],*pending[LIMIT+1]={region};
    size_t n=1,splits=0;
    while (n) {
        double x;
        t->query=pending[--n];
        t->pivot=NULL;
        if (known_scalar_using(t->d,value,&x,operand,t)) {
            if (!splits || in_range(domain,x)) return 0;
        } else {
            if (!t->pivot || splits==LIMIT) return 0;
            PPRegion *pair=arms[splits++];
            pp_split_query(t->query,t->pivot,pair);
            pending[n++]=&pair[0];
            pending[n++]=&pair[1];
        }
    }
    return 1;
}

static void check_row(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    Tolerances *t=ctx;
    if (t->pending->n && is_node(node,N_VariableDef)) {
        Binding *b=alloc_mem(d,sizeof(*b));
        int nonscalar=certain && !svrf_boolean(get(node,"environment")) && svrf_count(get(node,"values"))!=1;
        *b=(Binding){t->bindings,upper(d,svrf_text(get(node,"name"))),region,nonscalar};
        t->bindings=b;
        t->has_list|=nonscalar;
        t->has_choice|=region->parent!=NULL;
        return;
    }
    if (!certain || !is_node(node,N_Directive)) return;
    Tolerance domain=geometry_tolerance(node);
    V *args=get(node,"arguments");
    if (!domain || svrf_count(args)!=1) return;
    V *value=(V *)svrf_at(args,0);
    if (t->pending->n && bsearch(&value,t->pending->items,t->pending->n,sizeof(value),compare_site)) {
        if (t->has_list) {
            t->query=region;
            svrf_status status=svrf_walk(value,check_arity,t);
            if (status!=SVRF_OK) longjmp(d->failure,status);
        }
        if (t->has_choice && always_invalid(t,value,domain,region)) range_error(d,value,domain);
    }
    if (domain!=TOL_FACTOR && domain!=TOL_RATIO) return;
    static const char *const names[]={"DRC TOLERANCE FACTOR","DRC TOLERANCE FACTOR NOT","DRC TOLERANCE FACTOR NAR"};
    int kind=domain==TOL_RATIO ? 2 : svrf_count(get(node,"keywords"))==4;
    PPPath **previous=&t->seen[kind];
    int level=pp_coverage(t->guards,*previous,region);
    if (level)
        diagnostic(d,"semantic.directive.duplicate",join(d,lit(names[kind]),lit(" may be specified only once")),
                   level==2 || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(node));
    pp_remember(t->guards,previous,region);
}

void check_drc_tolerances(Doc *d,V *statements,PPIndex *guards,PPRegion *root,V *pending,OutputNumber read,void *ctx) {
    if (!pending) return;
    List *uses=(List *)pending;
    if (uses->n>1) qsort(uses->items,uses->n,sizeof(*uses->items),compare_site);
    Tolerances t={.d=d,.guards=guards,.pending=uses,.read=read,.ctx=ctx};
    pp_visit_configuration(d,statements,guards,root,check_row,&t);
}
