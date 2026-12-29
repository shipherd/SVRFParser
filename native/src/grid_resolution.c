#include "directive_scalars.h"
#include "layer_fields.h"
#include "typed_directives.h"

enum { DEFAULT_GRID=1, LAYER_GRID };

int grid_resolution_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)==1 && equals(svrf_text(svrf_at(words,0)),"RESOLUTION")) return DEFAULT_GRID;
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"LAYER") &&
           equals(svrf_text(svrf_at(words,1)),"RESOLUTION") ? LAYER_GRID : 0;
}

void parse_grid_resolution(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t minimum=kind==LAYER_GRID ? 2 : 1;
    size_t i=nonl(p,p->i);
    while (!layer_field_boundary(p,i,1)) {
        /* Keep a postfix input separate without dropping a step before a prefix op. */
        if (svrf_count(args)>=minimum && !at(p,i,"MASK") && scalar_boundary(p,i,1)) break;
        add(p->d,args,layer_field_signed(p,i,"Expected a grid step"));
        i=nonl(p,p->i);
    }
    p->window=outer;
}

static Str grid_name(const V *v) {
    return svrf_text(svrf_field(v,is_node(v,N_StringLiteral) ? "value" : "name"));
}

static size_t split(const V *args,SvrfKnownVariable known,void *ctx) {
    size_t i=svrf_count(args);
    while (i) {
        const V *arg=svrf_at(args,i-1);
        if (!is_node(arg,N_NumberLiteral) && !(is_node(arg,N_LayerRef) && known(ctx,grid_name(arg)))) break;
        i--;
    }
    return i;
}

void validate_grid_resolution(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a grid step"),SVRF_ERROR,svrf_node_span(n));
    else if (kind==DEFAULT_GRID && svrf_count(args)>2)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected one or two grid steps"),
                   SVRF_ERROR,svrf_node_span(svrf_at(args,2)));
}

size_t validate_grid_resolution_scalars(Doc *d,V *n,SvrfKnownVariable known,ScalarLookup lookup,
                                        void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args),first=0;
    if (!count) return 0;
    if (grid_resolution_head(n)==LAYER_GRID) {
        first=split(args,known,ctx);
        size_t i=0;
        while (i<first && !is_node(svrf_at(args,i),N_NumberLiteral)) i++;
        if (!first || i!=first || first==count || count-first>2) {
            diagnostic(d,"semantic.directive.argument_shape",lit("Expected layer names and one or two grid steps"),
                       SVRF_ERROR,svrf_node_span(n));
            return 0;
        }
        for (i=0;i<first;i++) {
            const V *layer=svrf_at(args,i);
            if (!grid_name(layer).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                           SVRF_ERROR,svrf_node_span(layer));
        }
    } else if (count>2) return 0;
    for (size_t i=first;i<count;i++) {
        V *step=(V *)svrf_at(args,i);
        if (!is_node(step,N_StringLiteral)) {
            double x;
            visit(ctx,step);
            if (!checked_finite_scalar(d,step,&x,lookup,ctx)) continue;
            if (x>0 && is_integer(x) && integral_operand(d,step,lookup,ctx)) continue;
        }
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer grid step"),
                   SVRF_ERROR,svrf_node_span(step));
    }
    return first;
}

typedef struct GridName {
    struct GridName *next;
    Str key;
    PPPath *layers,*variables;
} GridName;

typedef struct {
    Doc *d;
    PPIndex *guards;
    PPRegion *query;
    PPPath *defaults;
    GridName *buckets[127];
} Settings;

static GridName *entry(Settings *s,Str id) {
    Str key=upper(s->d,id);
    GridName **slot=&s->buckets[str_hash(key)%127];
    for (GridName *row=*slot;row;row=row->next) if (equal(key,row->key)) return row;
    GridName *row=alloc_mem(s->d,sizeof(*row));
    *row=(GridName){.next=*slot,.key=key};
    return *slot=row;
}

static int variable(void *ctx,Str id) {
    Settings *s=ctx;
    return pp_coverage(s->guards,entry(s,id)->variables,s->query);
}

static void record(Settings *s,V *site,PPPath **owners) {
    int level=pp_coverage(s->guards,*owners,s->query);
    if (level) result_config_note(s->d,site,"semantic.resolution.duplicate","Repeated grid specification",level==2);
    pp_remember(s->guards,owners,s->query);
}

static void collect(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain) return;
    Settings *s=ctx;
    s->query=region;
    if (is_node(node,N_VariableDef)) {
        pp_remember(s->guards,&entry(s,grid_name(node))->variables,region);
        return;
    }
    if (!is_node(node,N_Directive)) return;
    int kind=grid_resolution_head(node);
    if (!kind) return;
    V *args=get(node,"arguments");
    size_t count=svrf_count(args);
    if (!count) return;
    if (kind==DEFAULT_GRID) record(s,node,&s->defaults);
    else {
        size_t first=split(args,variable,s);
        if (first==count || count-first>2) return;
        for (size_t i=0;i<first;i++) {
            V *site=(V *)svrf_at(args,i);
            if (!is_node(site,N_NumberLiteral)) record(s,site,&entry(s,grid_name(site))->layers);
        }
    }
}

void check_grid_resolution(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.d=d,.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&s);
}
