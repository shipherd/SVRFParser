#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { ORDER=1, INTRINSIC, CROSSOVER };

int capacitance_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"CAPACITANCE")) return 0;
    Str name=svrf_text(svrf_at(words,1));
    return equals(name,"ORDER") ? ORDER : equals(name,"INTRINSIC") ? INTRINSIC :
           equals(name,"CROSSOVER") ? CROSSOVER : 0;
}

void parse_capacitance(Parser *p,V *n,int kind,const char *command) {
    static const char *const keys[]={"INSIDE",NULL};
    V *args=get(n,"arguments");
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    named_layers(p,args,command,kind==ORDER ? NULL : keys);
    size_t i=nonl(p,p->i);
    if (kind==ORDER || !at(p,i,"INSIDE")) return;
    size_t of=nonl(p,i+1);
    if (at(p,of,"OF")) {
        V *shields=list(p->d);
        p->i=of+1;
        named_layers(p,shields,kind==INTRINSIC ? "CAPACITANCE INTRINSIC INSIDE OF" :
                     "CAPACITANCE CROSSOVER INSIDE OF",NULL);
        add(p->d,args,measure_option(p,"INSIDE OF",shields,i));
    }
}

static Str layer_name(Doc *d,const V *arg) {
    return upper(d,svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name")));
}
static void issue(Doc *d,const V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_node_span(site));
}
static void check_names(Doc *d,V *args,size_t count) {
    for (size_t i=0;i<count;i++) {
        const V *layer=svrf_at(args,i);
        if (!layer_name(d,layer).size)
            issue(d,layer,"semantic.directive.invalid_value","Expected a nonempty conductor name");
    }
}
void validate_capacitance(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    V *last=count ? (V *)svrf_at(args,count-1) : NULL;
    V *shields=is_node(last,N_GeometryOption) ? get(last,"arguments") : NULL;
    if (shields) count--;
    if (kind!=ORDER && (count>2 || (kind==CROSSOVER && count!=2) ||
                        svrf_count(shields)>(kind==CROSSOVER ? 2u : 1u)))
        issue(d,n,"semantic.directive.argument_shape","Invalid number of capacitance layers");
    check_names(d,args,count);
    check_names(d,shields,svrf_count(shields));
}

typedef struct Row { struct Row *next; V *node; PPRegion *owner; size_t position; } Row;
typedef struct {
    Row *orders,*calculations,*vias,*breaks;
    PPIndex *guards;
    PPPath *enabled;
    size_t position;
} Stack;
typedef struct Rank { struct Rank *next; Str name; size_t index; } Rank;

static int together(Doc *d,Stack *stack,Row *a,Row *b) {
    if (!pp_compatible(a->owner,b->owner)) return 0;
    if (!stack->enabled || a->position==b->position) return 1;
    if (pp_coverage_within(stack->guards,stack->enabled,a->owner,b->owner)!=2) return 1;
    size_t lo=a->position,hi=b->position;
    if (lo>hi) { lo=b->position; hi=a->position; }
    Mark mark=arena_mark(d);
    PPPath *between=NULL;
    for (Row *r=stack->breaks;r && r->position>lo;r=r->next)
        if (r->position<=hi) pp_remember(stack->guards,&between,r->owner);
    int separated=pp_coverage_within(stack->guards,between,a->owner,b->owner)==2;
    arena_reset(d,mark);
    return !separated;
}

static size_t rank_of(Rank **table,size_t size,Str name) {
    for (Rank *r=table[str_hash(name)%size];r;r=r->next)
        if (equal(r->name,name)) return r->index;
    return SIZE_MAX;
}

static void check_shields(Doc *d,Rank **table,size_t size,V *calc) {
    V *args=get(calc,"arguments");
    size_t count=svrf_count(args);
    if (count<2 || count>3) return;
    V *last=(V *)svrf_at(args,count-1);
    if (!is_node(last,N_GeometryOption)) return;
    V *shields=get(last,"arguments");
    size_t n=svrf_count(shields);
    if (!n || n>2) return;
    size_t lo=SIZE_MAX,hi=0;
    for (size_t i=0;i<count-1;i++) {
        size_t pos=rank_of(table,size,layer_name(d,svrf_at(args,i)));
        if (pos==SIZE_MAX) return;
        if (pos<lo) lo=pos;
        if (pos>hi) hi=pos;
    }
    size_t first=rank_of(table,size,layer_name(d,svrf_at(shields,0)));
    if (first==SIZE_MAX) return;
    int ordered;
    if (capacitance_head(calc)==INTRINSIC) ordered=hi<first;
    else if (n==1) ordered=hi<first || lo>first;
    else {
        size_t second=rank_of(table,size,layer_name(d,svrf_at(shields,1)));
        ordered=second==SIZE_MAX || (first<lo && hi<second);
    }
    if (!ordered) issue(d,last,"semantic.capacitance.shield_order","Shield conflicts with CAPACITANCE ORDER");
}

static void check_stack(Doc *d,Stack *stack) {
    for (Row *row=stack->orders;row;row=row->next) {
        for (Row *old=row->next;old;old=old->next) {
            if (together(d,stack,old,row)) {
                issue(d,row->node,"semantic.capacitance.duplicate_order","Repeated CAPACITANCE ORDER");
                break;
            }
        }
        V *layers=get(row->node,"arguments");
        size_t count=svrf_count(layers);
        if (!count) continue;
        Rank **table=alloc_array(d,count,sizeof(*table));
        memset(table,0,count*sizeof(*table));
        for (size_t i=0;i<count;i++) {
            const V *layer=svrf_at(layers,i);
            Str name=layer_name(d,layer);
            if (!name.size) continue;
            if (rank_of(table,count,name)!=SIZE_MAX)
                issue(d,layer,"semantic.capacitance.duplicate_layer","Repeated layer in CAPACITANCE ORDER");
            size_t b=str_hash(name)%count;
            Rank *r=alloc_mem(d,sizeof(*r));
            *r=(Rank){table[b],name,i}; table[b]=r;
            for (Row *via=stack->vias;via;via=via->next) {
                if (equal(name,svrf_text(get(via->node,"via_layer"))) && together(d,stack,via,row)) {
                    issue(d,layer,"semantic.capacitance.via_layer","A via is not a conductor in CAPACITANCE ORDER");
                    break;
                }
            }
        }
        for (Row *calc=stack->calculations;calc;calc=calc->next)
            if (together(d,stack,calc,row)) check_shields(d,table,count,calc->node);
    }
}

static void collect(Doc *d,V *n,PPRegion *owner,int certain,void *ctx) {
    Stack *stack=ctx;
    Row **rows;
    if (!certain) return;
    if (is_node(n,N_Connect) && !svrf_boolean(get(n,"soft")) && get(n,"via_layer"))
        rows=&stack->vias;
    else if (is_node(n,N_Directive)) {
        V *kw=get(n,"keywords");
        Str first=svrf_text(svrf_at(kw,0));
        if (equals(first,"DRC") && svrf_count(kw)==4 && !svrf_count(get(n,"arguments")) &&
            equals(svrf_text(svrf_at(kw,1)),"INCREMENTAL") && equals(svrf_text(svrf_at(kw,2)),"CONNECT") &&
            equals(svrf_text(svrf_at(kw,3)),"YES")) {
            pp_remember(stack->guards,&stack->enabled,owner);
            return;
        }
        if (equals(first,"DISCONNECT") && svrf_count(kw)==1 && !svrf_count(get(n,"arguments"))) {
            stack->position++;
            rows=&stack->breaks;
        } else {
            int kind=capacitance_head(n);
            if (!kind) return;
            rows=kind==ORDER ? &stack->orders : &stack->calculations;
        }
    } else return;
    Row *item=alloc_mem(d,sizeof(*item));
    *item=(Row){*rows,n,owner,stack->position};
    *rows=item;
}

void check_capacitance(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Stack stack={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&stack);
    check_stack(d,&stack);
}
