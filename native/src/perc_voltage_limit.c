#include "typed_directives.h"
#include "directive_scalars.h"

static int voltage_words(const V *words) {
    return svrf_count(words)==5 && equals(svrf_text(svrf_at(words,0)),"PERC") &&
           equals(svrf_text(svrf_at(words,1)),"VOLTAGE");
}

int perc_voltage_limit_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return voltage_words(words) && equals(svrf_text(svrf_at(words,2)),"PROPAGATE") &&
           equals(svrf_text(svrf_at(words,3)),"DISTANCE") && equals(svrf_text(svrf_at(words,4)),"LIMIT");
}

int perc_voltage_enable_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!voltage_words(words) || !equals(svrf_text(svrf_at(words,4)),"ENABLE")) return 0;
    Str a=svrf_text(svrf_at(words,2)),b=svrf_text(svrf_at(words,3));
    return (equals(a,"TRACE") && equals(b,"DISTANCE")) || (equals(a,"DISTANCE") && equals(b,"TRACE"));
}

static int postfix(const Parser *p,size_t op,int complete) {
    static const char *const angle[]={"ANGLE",NULL},*const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    static const char *const selectors[]={"NET","WITH",NULL};
    static const char *const area[]={"AREA",NULL},*const ratio[]={"RATIO",NULL};
    if (op>=p->limit) return 0;
    /* These postfix operations take a comparison or BY instead of a second layer. */
    if (measure_key(p,op,angle)) return has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS);
    if (complete && measure_key(p,op,selectors)) {
        /* NET AREA RATIO is a separate prefix operation. */
        size_t key=nonl(p,op+1);
        return !(at(p,op,"NET") && measure_key(p,key,area) && measure_key(p,nonl(p,key+1),ratio));
    }
    return measure_key(p,op,size) && measure_key(p,nonl(p,op+1),by);
}

static int reserved(const Parser *p,size_t i) {
    return scalar_reserved(p,i) || postfix(p,measure_atom_end(p,i),0);
}

static void recover_postfix(Parser *p,size_t i,int complete) {
    /* Shared scalar recovery can stop at the operator instead of its layer. */
    while (i<p->recovery_stop && i<p->limit) {
        size_t end=measure_atom_end(p,i);
        if (postfix(p,end,complete)) {
            p->window.claimed=p->recovery_stop=i;
            if (p->i>i) p->i=i;
            return;
        }
        if (at(p,i,"[")) {
            size_t close=closing_bracket(p,i);
            if (close<p->limit) end=close+1;
        } else if (end==SIZE_MAX && at(p,i,"(")) return;
        i=nonl(p,end==SIZE_MAX ? i+1 : end);
    }
}

void parse_perc_voltage_limit(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t first=scalar_peek(p);
    if (!scalar_boundary(p,first,1) && !postfix(p,measure_atom_end(p,first),0)) {
        Handler h,*parent=p->handler;
        if (parent) {
            p->handler=&h;
            if (setjmp(h.jump)) {
                p->handler=parent;
                recover_postfix(p,first,svrf_count(get(n,"arguments"))!=0);
                longjmp(parent->jump,1);
            }
        }
        add(p->d,get(n,"arguments"),directive_scalar(p,first,command,"a numeric distance limit",reserved));
        size_t i=scalar_peek(p);
        if (!scalar_boundary(p,i,0) && !postfix(p,measure_atom_end(p,i),1))
            scalar_issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
        p->handler=parent;
    }
    p->window=outer;
}

static void check_limit(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_finite_scalar(d,value,&x,lookup,ctx) &&
        (x<0 || !is_integer(x) || !integral_operand(d,value,lookup,ctx)))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonnegative integer distance limit"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_perc_voltage_limit(Doc *d,V *n,int kind) {
    (void)kind;
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a voltage propagation distance limit"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(value,N_NumberLiteral)) check_limit(d,value,NULL,NULL);
}

void validate_perc_voltage_limit_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_limit(d,value,lookup,ctx);
}

typedef struct Limit {
    struct Limit *next;
    V *node;
    PPRegion *region;
    int certain;
} Limit;

typedef struct Binding {
    struct Binding *next;
    Str name;
    PPRegion *owner;
    int possible;
} Binding;

typedef struct {
    Doc *d;
    PPIndex *guards;
    PPPath *seen,*enabled,*possible;
    Limit *limits;
    Binding **inputs;
    size_t count;
    PPRegion *query;
} Configuration;

static void unresolved(void *ctx,const char *code,const char *message,V *site) {
    (void)code; (void)message; (void)site;
    *(int *)ctx=1;
}

static int numeric_input(Doc *d,V *node) {
    if (!is_node(node,N_VariableDef)) return 0;
    if (svrf_boolean(get(node,"environment"))) return 1;
    V *values=get(node,"values");
    if (svrf_count(values)!=1) return 0;
    V *value=(V *)svrf_at(values,0);
    if (is_node(value,N_StringLiteral)) return 0;
    /* With no bindings the probe reports any reference or other numeric error.
       Only a closed expression can prove a range failure here. */
    int unknown=0;
    double x;
    return probe_macro_number(d,value,&x,NULL,unresolved,&unknown) || unknown;
}

static svrf_visit check_input(void *ctx,const V *ref) {
    if (!is_node(ref,N_LayerRef)) return SVRF_VISIT_CHILDREN;
    Configuration *c=ctx;
    Str name=upper(c->d,svrf_text(svrf_field(ref,"name")));
    PPPath *invalid=NULL;
    for (Binding *b=c->inputs[str_hash(name)%c->count];b;b=b->next) {
        if (!equal(b->name,name) || !pp_compatible(b->owner,c->query)) continue;
        if (b->possible) return SVRF_SKIP_CHILDREN;
        pp_remember(c->guards,&invalid,b->owner);
    }
    if (pp_coverage(c->guards,invalid,c->query)==2)
        diagnostic(c->d,"semantic.directive.invalid_value",lit("Expected a numeric distance variable"),
                   SVRF_ERROR,svrf_value_span(ref));
    return SVRF_SKIP_CHILDREN;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Configuration *c=ctx;
    /* Keep binding checks in source order, unlike the global trace setting. */
    if (is_node(n,N_VariableDef) || is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment)) {
        Str name=upper(d,svrf_text(get(n,"name")));
        Binding **slot=&c->inputs[str_hash(name)%c->count];
        Binding *b=alloc_mem(d,sizeof(*b));
        *b=(Binding){*slot,name,region,!certain || numeric_input(d,n)};
        *slot=b;
        return;
    }
    if (!is_node(n,N_Directive) || svrf_count(get(n,"arguments"))!=1) return;
    if (perc_voltage_limit_head(n)) {
        const V *value=svrf_at(get(n,"arguments"),0);
        if (certain && !is_node(value,N_NumberLiteral)) {
            c->query=region;
            svrf_status status=svrf_walk(value,check_input,c);
            if (status!=SVRF_OK) longjmp(d->failure,status);
        }
        Limit *entry=alloc_mem(d,sizeof(*entry));
        *entry=(Limit){c->limits,n,region,certain};
        c->limits=entry;
    } else if (perc_voltage_enable_head(n)) {
        const V *mode=svrf_at(get(n,"arguments"),0);
        if (svrf_typeof(mode)!=SVRF_STRING || ((const Atom *)mode)->quoted) return;
        int yes=equals(svrf_text(mode),"YES");
        if (!yes && !equals(svrf_text(mode),"NO")) return;
        if (certain) {
            int level=pp_coverage(c->guards,c->seen,region);
            if (level) result_config_note(d,n,"semantic.perc.duplicate_voltage_trace",
                                          "Repeated PERC voltage trace setting",level==2);
            pp_remember(c->guards,&c->seen,region);
        }
        if (yes) pp_remember(c->guards,certain ? &c->enabled : &c->possible,region);
    }
}

void check_perc_voltage_limit(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.d=d,.guards=guards,.count=svrf_count(statements)+64};
    c.inputs=alloc_array(d,c.count,sizeof(*c.inputs));
    memset(c.inputs,0,c.count*sizeof(*c.inputs));
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    /* A later enable applies to the same configuration as an earlier limit. */
    for (Limit *entry=c.limits;entry;entry=entry->next) {
        int level=pp_coverage(guards,c.enabled,entry->region);
        if (level<2)
            result_config_note(d,entry->node,"semantic.perc.voltage_trace_required",
                               "Distance limit requires PERC VOLTAGE TRACE DISTANCE ENABLE YES",
                               entry->certain && !level && !pp_reachable(c.possible,entry->region));
    }
}
