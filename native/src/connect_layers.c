#include "connectivity.h"
#include "macro_layers.h"
#include <stdio.h>

typedef struct Name Name;
typedef struct CopyRule {
    struct CopyRule *next,*next_copy; Name *dest,*source; size_t depth; PPRegion *guard;
} CopyRule;
typedef struct { CopyRule *rules; Name *base,*trail; size_t depth; int ready,visiting; } CopyBinding;
typedef struct Edge { struct Edge *next; Name *to; PPRegion *guard; size_t index; } Edge;
struct Name {
    Name *next,*parent,*work; size_t size,seen; uint64_t hash; Str key; int number;
    Edge *edges; PPPath *owners[2]; PPRegion *last[2]; int status[2]; size_t slot;
    SetSymbol symbol;
    CopyBinding *copy; size_t depth; int projected;
    LayerFrame *frame;
};
typedef struct Alias { struct Alias *next; Name *a,*b; PPRegion *guard; size_t index; } Alias;
typedef struct Order { struct Order *next; V *node; PPRegion *guard; } Order;
struct ConnectLayers {
    Doc *d; PPIndex *guards; Name **table; size_t cap,used,serial,edge_count,vertices;
    Alias *aliases,*alias_tail; Order *first,*tail,*attachments,*attach_tail; PPPath *unknown[2]; signed char *open_inputs;
    CopyRule *copies; size_t copy_limit;
};

ConnectLayers *connect_layers_new(Doc *d,PPIndex *guards) {
    ConnectLayers *s=alloc_mem(d,sizeof(*s)); *s=(ConnectLayers){0}; s->d=d; s->guards=guards; return s;
}
typedef enum { ORDINARY_NAME, DECLARED_NAME, INPUT_NAME } NameRole;
static Name *identity_at(ConnectLayers *s,Str key,int number,size_t depth,NameRole role,LayerFrame *frame) {
    const uint64_t prime=UINT64_C(1099511628211);
    uint64_t hash=UINT64_C(14695981039346656037)^(unsigned)number;
    int lookup_only=0;
    if (!key.size) return NULL;
    if (!number && !depth) key=upper(s->d,key);
    if (depth) hash=(hash^(uint64_t)depth)*prime;
    if (frame) hash=(hash^(uint64_t)(uintptr_t)frame)*prime;
    for (size_t i=0;i<key.size;i++) {
        if (!number && key.data[i]=='$') return NULL;
        if (!number && (key.data[i]=='*'||key.data[i]=='?')) {
            /* Only an explicit LAYER declaration establishes a literal name. */
            if (role==ORDINARY_NAME) return NULL;
            lookup_only=role==INPUT_NAME;
        }
        hash=(hash^(unsigned char)key.data[i])*prime;
    }
    if (s->used>=s->cap) {
        size_t n=s->cap ? doubled(s->d,s->cap,sizeof(Name *)) : 64;
        Name **t=alloc_array(s->d,n,sizeof(*t)); memset(t,0,n*sizeof(*t));
        for (size_t i=0;i<s->cap;i++) for (Name *p=s->table[i];p;) {
            Name *next=p->next; size_t slot=(size_t)p->hash&(n-1);
            p->next=t[slot]; t[slot]=p; p=next;
        }
        s->table=t; s->cap=n;
    }
    size_t b=(size_t)hash&(s->cap-1);
    for (Name *p=s->table[b];p;p=p->next)
        if (p->hash==hash && p->number==number && p->depth==depth && p->frame==frame && equal(p->key,key)) return p;
    if (lookup_only) return NULL;
    Name *p=alloc_mem(s->d,sizeof(*p)); *p=(Name){0};
    p->frame=frame;
    p->next=s->table[b]; s->table[b]=p; p->hash=hash; p->key=key; p->number=number; p->depth=depth; p->size=1; s->used++;
    return p;
}
static Name *identity(ConnectLayers *s,Str key,int number) {
    return identity_at(s,key,number,0,ORDINARY_NAME,NULL);
}
static Name *original(ConnectLayers *s,const V *v) {
    if (svrf_typeof(v)==SVRF_NUMBER) return identity(s,layer_digits(svrf_text(v)),1);
    return svrf_typeof(v)==SVRF_STRING ? identity(s,svrf_text(v),0) : NULL;
}
static Name *root(Name *v) {
    while (v->parent) {
        Name *p=v->parent; if (p->parent) v->parent=p->parent; v=p;
    }
    return v;
}
static void relate(ConnectLayers *s,Name *a,Name *b,PPRegion *r) {
    if (r==pp_root(s->guards)) {
        a=root(a); b=root(b);
        if (a==b) return;
        if (a->size<b->size) { Name *tmp=a; a=b; b=tmp; }
        b->parent=a; a->size+=b->size;
    } else {
        Alias *v=alloc_mem(s->d,sizeof(*v)); *v=(Alias){NULL,a,b,r,s->edge_count++};
        if (s->alias_tail) s->alias_tail->next=v; else s->aliases=v;
        s->alias_tail=v;
    }
}
static void record(ConnectLayers *s,Name *dest,Name *source,size_t depth,PPRegion *guard) {
    if (!dest || !source) return;
    CopyBinding *b=dest->copy;
    if (!b) { b=dest->copy=alloc_mem(s->d,sizeof(*b)); *b=(CopyBinding){0}; }
    CopyRule *rule=alloc_mem(s->d,sizeof(*rule));
    *rule=(CopyRule){b->rules,s->copies,dest,source,depth,guard}; b->rules=rule;
    if (depth) { s->copies=rule; s->copy_limit+=depth; }
}
void connect_layers_alias(ConnectLayers *s,V *node,PPRegion *r) {
    const V *args=get(node,"numbers");
    Name *a=identity_at(s,svrf_text(get(node,"name")),0,0,DECLARED_NAME,NULL);
    if (svrf_count(args)!=1) return; /* A layer set is not any one of its members. */
    Name *b=original(s,svrf_at(args,0));
    if (a && b) { record(s,a,b,0,r); relate(s,a,b,r); }
}
static void copy_input(ConnectLayers *s,V *expr,PPRegion *r,LayerOutput *out,V *node) {
    const V *atom=NULL; size_t depth=0;
    while (is_node(expr,N_UnaryOp) && equals(svrf_text(get(expr,"op")),"COPY")) {
        depth++; expr=get(expr,"operand");
    }
    if (!depth) return;
    if (is_node(expr,N_LayerRef)) atom=get(expr,"name");
    else if (is_node(expr,N_StringLiteral)) atom=get(expr,"value");
    else if (!is_node(expr,N_NumberLiteral)) return;
    Name *source=NULL,*dest;
    if (out && atom) {
        LayerBinding key=layer_binding(out->instance.frame,upper(s->d,svrf_text(atom)),is_node(expr,N_StringLiteral));
        if (is_node(key.site,N_NumberLiteral)) expr=key.site;
        else {
            LayerFrame *local=key.local && private_layer(s->d,key,0) ? key.local : NULL;
            source=identity_at(s,key.name,0,0,ORDINARY_NAME,local);
        }
    }
    if (is_node(expr,N_NumberLiteral)) {
        atom=get(expr,"value"); Str digits=layer_digits(svrf_text(atom));
        if (!digits.size || !in_layer_range(digits)) return;
        source=original(s,atom);
    } else if (!out) source=original(s,atom);
    if (out) dest=identity_at(s,out->target.name,0,0,ORDINARY_NAME,out->target.local);
    else dest=original(s,get(node,"name"));
    record(s,dest,source,depth,r);
}
void connect_layers_copy(ConnectLayers *s,V *node,PPRegion *r) {
    copy_input(s,get(node,"expression"),r,NULL,node);
}
void connect_layers_macro_copies(ConnectLayers *s,LayerPlan *macros) {
    for (LayerOutput *out=layer_projections(macros);out;out=out->next)
        if (!out->instance.scope) copy_input(s,out->expression,out->instance.region,out,NULL);
}
/* Only unique unconditional steps can be compressed. Leave alternatives as
   vertices so their guards stay attached to the individual equalities. */
static Name *normal(ConnectLayers *s,Name *p,size_t *depth) {
    Name *trail=NULL; size_t extra=0;
    while (p->copy) {
        CopyBinding *b=p->copy; CopyRule *q=b->rules;
        if (b->ready) { p=b->base; extra=b->depth; break; }
        if (b->visiting) { p=NULL; break; }
        if (q->next || q->guard!=pp_root(s->guards)) break;
        b->visiting=1; b->trail=trail; trail=p; p=q->source;
    }
    while (trail) {
        CopyBinding *b=trail->copy; trail=b->trail; extra+=b->rules->depth;
        b->ready=1; b->visiting=0; b->base=p; b->depth=extra;
    }
    *depth+=extra; return p;
}
typedef struct Projection { struct Projection *next; Name *image,*base; } Projection;
static Name *lifted(ConnectLayers *s,Name *p,size_t depth,Projection **work) {
    p=normal(s,p,&depth);
    /* A non-cyclic derivation cannot contain a COPY definition twice. */
    if (!p || depth>s->copy_limit) return NULL;
    Name *v=identity_at(s,p->key,p->number,depth,ORDINARY_NAME,p->frame);
    if (p->copy && !v->projected) {
        Projection *q=alloc_mem(s->d,sizeof(*q)); *q=(Projection){*work,v,p}; *work=q; v->projected=1;
    }
    return v;
}
void connect_layers_project(ConnectLayers *s) {
    Projection *work=NULL;
    for (CopyRule *q=s->copies;q;q=q->next_copy) {
        Name *v=lifted(s,q->source,q->depth,&work);
        if (v) relate(s,q->dest,v,q->guard);
    }
    while (work) {
        Projection *here=work; work=here->next;
        for (CopyRule *q=here->base->copy->rules;q;q=q->next) {
            Name *v=lifted(s,q->source,here->image->depth+q->depth,&work);
            if (v && v!=here->image) relate(s,here->image,v,q->guard);
        }
    }
}
static void remember_use(ConnectLayers *s,Order **first,Order **tail,V *node,PPRegion *r) {
    Order *p=alloc_mem(s->d,sizeof(*p)); *p=(Order){NULL,node,r};
    if (*tail) (*tail)->next=p; else *first=p;
    *tail=p;
}
void connect_layers_order(ConnectLayers *s,V *node,PPRegion *r) {
    remember_use(s,&s->first,&s->tail,node,r);
}
void connect_layers_attach(ConnectLayers *s,V *node,PPRegion *r) {
    remember_use(s,&s->attachments,&s->attach_tail,node,r);
}
static Name *raw_input(ConnectLayers *s,const V *value,NameRole role) {
    Str digits=connect_number(value);
    return digits.size ? identity(s,digits,1) : identity_at(s,svrf_text(value),0,0,role,NULL);
}
SetSymbol *connect_layers_set_key(ConnectLayers *s,const V *value,int input) {
    Name *p=input ? raw_input(s,value,ORDINARY_NAME) : original(s,value);
    if (!p) return NULL;
    if (p->number && !p->symbol.number) {
        unsigned n=0;
        if (!in_layer_range(p->key)) return NULL;
        for (size_t i=0;i<p->key.size;i++) n=n*10u+(unsigned)(p->key.data[i]-'0');
        p->symbol.number=n+1;
    }
    return &p->symbol;
}
static Name *input_name(ConnectLayers *s,const V *value) {
    Name *p=raw_input(s,value,INPUT_NAME);
    return p ? root(p) : NULL;
}
V *connect_layers_input_key(Doc *d,V *layer) {
    if (is_node(layer,N_NumberLiteral)) {
        int value=original_layer_number(d,layer);
        if (value<0) return NULL;
        size_t capacity=3*sizeof(value)+2;
        char *digits=alloc_mem(d,capacity);
        snprintf(digits,capacity,"%d",value);
        return strv(d,lit(digits));
    }
    LayerOperandKey key=layer_operand_key(d,layer);
    return key.name.size ? quotedv(d,key.name) : NULL;
}

void connect_layers_input(ConnectLayers *s,const V *value,PPRegion *r,int soft,int upper_donor) {
    Name *p=input_name(s,value);
    if (soft && p && !p->slot) p->slot=++s->vertices;
    if (s->first || s->attachments) pp_remember(s->guards,p ? &p->owners[0] : &s->unknown[0],r);
    if (upper_donor) pp_remember(s->guards,p ? &p->owners[1] : &s->unknown[1],r);
}
size_t connect_layers_vertex(ConnectLayers *s,const V *value) {
    Name *p=input_name(s,value); return p ? p->slot : 0;
}
void connect_layers_priorities(ConnectLayers *s,PriorityNetwork *net) {
    for (Alias *v=s->aliases;v;v=v->next) {
        size_t a=root(v->a)->slot,b=root(v->b)->slot;
        if (a && b && a!=b) priority_alias(net,a,b,v->guard);
    }
}
static void edge(ConnectLayers *s,Name *a,Name *b,Alias *alias) {
    Edge *e=alloc_mem(s->d,sizeof(*e)); *e=(Edge){a->edges,b,alias->guard,alias->index}; a->edges=e;
}
static int scan(ConnectLayers *s,Name *start,PPRegion *query,int upper,int certain,Edge **boundary) {
    Mark tmp=arena_mark(s->d); PPPath *owners=s->unknown[upper]; Name *work=start;
    size_t serial=++s->serial; start->seen=serial; start->work=NULL;
    while (work) {
        Name *p=work; work=p->work;
        for (PPPath *v=p->owners[upper];v;v=v->next) pp_remember(s->guards,&owners,v->region);
        for (Edge *e=p->edges;e;e=e->next) {
            Name *v=e->to;
            if (v->seen==serial || !pp_compatible(e->guard,query)) continue;
            if (certain && !pp_guaranteed(e->guard,query)) {
                if (!*boundary || e->index<(*boundary)->index) *boundary=e;
                continue;
            }
            v->seen=serial; v->work=work; work=v;
        }
    }
    int status=pp_coverage(s->guards,owners,query);
    arena_reset(s->d,tmp); return status;
}
static int participation(ConnectLayers *s,Name *p,PPRegion *query,int upper,unsigned *budget,unsigned depth) {
    Edge *choice=NULL;
    int low=scan(s,p,query,upper,1,&choice);
    if (low==2 || !choice || scan(s,p,query,upper,0,NULL)==low) return low;
    /* Branch only on an unresolved alias. Leave a complex case conditional
       rather than issuing an unproven error or enumerating every setting. */
    if (!*budget || depth==32) return 1;
    (*budget)--;
    PPRegion arms[2]; pp_split_query(query,choice->guard,arms);
    int left=participation(s,p,&arms[0],upper,budget,depth+1);
    return left==1 || participation(s,p,&arms[1],upper,budget,depth+1)!=left ? 1 : left;
}
static int status(ConnectLayers *s,Name *p,PPRegion *r,int upper) {
    if (p->last[upper]!=r) {
        unsigned budget=128;
        if (p->owners[upper] && p->owners[upper]->region==pp_root(s->guards)) p->status[upper]=2;
        else if (!p->edges && !s->unknown[upper]) p->status[upper]=pp_coverage(s->guards,p->owners[upper],r);
        else p->status[upper]=participation(s,p,r,upper,&budget,0);
        p->last[upper]=r;
    }
    return p->status[upper];
}
int connect_layers_upper(ConnectLayers *s,const V *value,PPRegion *r) {
    if (s->open_inputs) {
        if (s->open_inputs[r->id]<0) s->open_inputs[r->id]=(signed char)pp_reachable(s->unknown[1],r);
        if (s->open_inputs[r->id]) return 2;
    }
    Name *p=input_name(s,value); return p ? status(s,p,r,1) : 2;
}
static int valid_number(ConnectLayers *s,Name *n,Span span) {
    if (n->number && !in_layer_range(n->key)) {
        diagnostic(s->d,"semantic.connect.layer_number_range",lit("Original layer number must be between 0 and 1048575"),SVRF_ERROR,span);
        return 0;
    }
    return 1;
}
size_t connect_layers_prepare(ConnectLayers *s,PPPath *opaque,int closed) {
    PPPath *prior=NULL;
    if (closed) {
        for (;opaque;opaque=opaque->next)
            for (int i=0;i<2;i++) pp_remember(s->guards,&s->unknown[i],opaque->region);
        if (s->unknown[1] && s->vertices) {
            size_t count=pp_region_count(s->guards);
            s->open_inputs=alloc_array(s->d,count,sizeof(*s->open_inputs));
            for (size_t i=0;i<count;i++) s->open_inputs[i]=-1;
        }
    }
    for (Alias *v=s->aliases;v;v=v->next) {
        Name *a=root(v->a),*b=root(v->b);
        if (a!=b) { edge(s,a,b,v); edge(s,b,a,v); }
    }
    if (s->vertices && s->aliases) {
        Name *work=NULL;
        for (size_t i=0;i<s->cap;i++) for (Name *p=s->table[i];p;p=p->next)
            if (p->slot) { p->work=work; work=p; }
        while (work) {
            Name *p=work; work=p->work;
            for (Edge *e=p->edges;e;e=e->next) if (!e->to->slot) {
                e->to->slot=++s->vertices;
                e->to->work=work; work=e->to;
            }
        }
    }
    svrf_severity warning=s->d->options.strict ? SVRF_ERROR : SVRF_WARNING;
    for (Order *p=s->first;p;p=p->next) {
        int earlier=pp_coverage(s->guards,prior,p->guard);
        if (earlier==2) diagnostic(s->d,"semantic.connect.duplicate_label_order",
            lit("Only one LABEL ORDER is allowed in an extraction mode"),SVRF_ERROR,svrf_node_span(p->node));
        else if (earlier) diagnostic(s->d,"semantic.connect.conditional_label_order",
            lit("An earlier LABEL ORDER may apply in the same extraction mode"),warning,svrf_node_span(p->node));
        pp_remember(s->guards,&prior,p->guard);
        const V *args=get(p->node,"arguments");
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i); Name *n=original(s,arg);
            if (!n) continue;
            Span span=svrf_value_span(arg);
            if (!valid_number(s,n,span) || !closed) continue;
            int available=status(s,root(n),p->guard,0);
            if (!available) diagnostic(s->d,"semantic.connect.label_not_connected",
                lit("LABEL ORDER layer is not an input to CONNECT or SCONNECT"),SVRF_ERROR,span);
            else if (available==1) diagnostic(s->d,"semantic.connect.label_conditional",
                lit("LABEL ORDER layer is not connected on every known branch"),warning,span);
        }
    }
    for (Order *p=s->attachments;p;p=p->next) for (int i=0;i<2;i++) {
        const V *arg=get(p->node,i ? "net" : "layer"); Name *n=raw_input(s,arg,ORDINARY_NAME); Span span=svrf_value_span(arg);
        if (!n || !valid_number(s,n,span) || !i || !closed) continue;
        int available=status(s,root(n),p->guard,0);
        if (!available) diagnostic(s->d,"semantic.attach.target_not_connected",
            lit("ATTACH target is not an input to CONNECT or SCONNECT"),SVRF_ERROR,span);
        else if (available==1) diagnostic(s->d,"semantic.attach.target_conditional",
            lit("ATTACH target is not connected on every known branch"),warning,span);
    }
    return s->vertices;
}
