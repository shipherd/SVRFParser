#include "connectivity.h"

typedef struct Shape Shape;
typedef struct Def { struct Def *next; PPRegion *guard; size_t n; SetSymbol **args; } Def;
typedef struct Variant { struct Variant *next; Shape *shape; PPRegion *guard; } Variant;
typedef struct Cache { struct Cache *next; PPRegion *region; Variant *cases; } Cache;
typedef struct User { struct User *next; Shape *shape; } User;
typedef struct SetBinding {
    Def *defs,*tail; Cache *cache; User *users; Shape *stable;
    PPPath *uniform; size_t seen,wanted,matched; int active,ready,folded;
} Binding;
struct Shape {
    Shape *next; uint64_t hash; size_t n,checked; SetSymbol **members;
    PPPath *owners; int kind,complete;
};
typedef struct Use { struct Use *next; V *node; PPRegion *guard; } Use;
typedef struct { SetSymbol *key; int head,leave; } Frame;
typedef struct Literal { struct Literal *next; Str name; SetSymbol symbol; } Literal;
struct LayerSets {
    Doc *d; PPIndex *guards; ConnectLayers *keys; Use *first,*tail;
    Literal **literals; size_t literal_cap,literal_count;
    Shape **table; size_t cap,used,serial;
    Frame *stack; SetSymbol **numbers; size_t top,stack_cap,n,number_cap;
};

LayerSets *layer_sets_new(Doc *d,PPIndex *guards,ConnectLayers *keys) {
    LayerSets *s=alloc_mem(d,sizeof(*s)); *s=(LayerSets){0}; s->d=d; s->guards=guards; s->keys=keys; return s;
}
static Binding *binding(LayerSets *s,SetSymbol *k) {
    if (!k->binding) {
        k->binding=alloc_mem(s->d,sizeof(Binding)); *k->binding=(Binding){0};
    }
    return k->binding;
}
/* Shared keys omit * and ?. Intern these names locally so forward references
   can bind to an exact LAYER declaration without expanding patterns. */
static SetSymbol *set_key(LayerSets *s,const V *value,int input) {
    SetSymbol *key=connect_layers_set_key(s->keys,value,input);
    if (key || svrf_typeof(value)!=SVRF_STRING) return key;
    Str name=svrf_text(value);
    if (!name.size || memchr(name.data,'$',name.size) ||
        (!memchr(name.data,'*',name.size) && !memchr(name.data,'?',name.size))) return NULL;
    name=upper(s->d,name);
    if (s->literal_count==s->literal_cap) {
        size_t n=s->literal_cap ? doubled(s->d,s->literal_cap,sizeof(Literal *)) : 16;
        Literal **t=alloc_array(s->d,n,sizeof(*t)); memset(t,0,n*sizeof(*t));
        for (size_t i=0;i<s->literal_cap;i++) for (Literal *p=s->literals[i];p;) {
            Literal *next=p->next; size_t j=str_hash(p->name)&(n-1);
            p->next=t[j]; t[j]=p; p=next;
        }
        s->literals=t; s->literal_cap=n;
    }
    size_t j=str_hash(name)&(s->literal_cap-1);
    for (Literal *p=s->literals[j];p;p=p->next) if (equal(p->name,name)) return &p->symbol;
    Literal *p=alloc_mem(s->d,sizeof(*p)); *p=(Literal){s->literals[j],name,{0}};
    s->literals[j]=p; s->literal_count++;
    return &p->symbol;
}
void layer_sets_define(LayerSets *s,V *node,PPRegion *r) {
    SetSymbol *k=set_key(s,get(node,"name"),0);
    if (!k) return;
    Binding *b=binding(s,k);
    const V *args=get(node,"numbers"); size_t n=svrf_count(args);
    Def *p=alloc_mem(s->d,sizeof(*p)); *p=(Def){NULL,r,n,n ? alloc_array(s->d,n,sizeof(SetSymbol *)) : NULL};
    for (size_t i=0;i<n;i++) p->args[i]=set_key(s,svrf_at(args,i),0);
    if (b->tail) b->tail->next=p; else b->defs=p;
    b->tail=p;
}
void layer_sets_use(LayerSets *s,V *node,PPRegion *r) {
    Use *u=alloc_mem(s->d,sizeof(*u)); *u=(Use){NULL,node,r};
    if (s->tail) s->tail->next=u; else s->first=u;
    s->tail=u;
}
static void push(LayerSets *s,SetSymbol *k,int head,int leave) {
    if (s->top==s->stack_cap) {
        size_t n=s->top ? doubled(s->d,s->top,sizeof(Frame)) : 32;
        Frame *v=alloc_array(s->d,n,sizeof(*v));
        if (s->top) memcpy(v,s->stack,s->top*sizeof(*v));
        s->stack=v; s->stack_cap=n;
    }
    s->stack[s->top++]=(Frame){k,head,leave};
}
static void number(LayerSets *s,SetSymbol *k) {
    if (s->n==s->number_cap) {
        size_t n=s->n ? doubled(s->d,s->n,sizeof(SetSymbol *)) : 16;
        SetSymbol **v=alloc_array(s->d,n,sizeof(*v));
        if (s->n) memcpy(v,s->numbers,s->n*sizeof(*v));
        s->numbers=v; s->number_cap=n;
    }
    s->numbers[s->n++]=k;
}
static int by_number(const void *a,const void *b) {
    unsigned x=(*(SetSymbol *const *)a)->number,y=(*(SetSymbol *const *)b)->number;
    return (x>y)-(x<y);
}
static Shape *shape(LayerSets *s,int kind,int complete) {
    if (!kind || !s->n) return NULL;
    const uint64_t prime=UINT64_C(1099511628211);
    uint64_t h=(uint64_t)(2*kind+complete);
    if (s->n>1) qsort(s->numbers,s->n,sizeof(*s->numbers),by_number);
    for (size_t i=0;i<s->n;i++) h=(h^s->numbers[i]->number)*prime;
    if (s->used==s->cap) {
        size_t n=s->cap ? doubled(s->d,s->cap,sizeof(Shape *)) : 64;
        Shape **t=alloc_array(s->d,n,sizeof(*t)); memset(t,0,n*sizeof(*t));
        for (size_t i=0;i<s->cap;i++) for (Shape *p=s->table[i];p;) {
            Shape *next=p->next; size_t j=(size_t)p->hash&(n-1); p->next=t[j]; t[j]=p; p=next;
        }
        s->table=t; s->cap=n;
    }
    size_t j=(size_t)h&(s->cap-1);
    for (Shape *p=s->table[j];p;p=p->next) {
        if (p->hash!=h || p->kind!=kind || p->complete!=complete || p->n!=s->n) continue;
        size_t i=0; while (i<s->n && p->members[i]==s->numbers[i]) i++;
        if (i==s->n) return p;
    }
    Shape *p=alloc_mem(s->d,sizeof(*p)); *p=(Shape){0};
    p->kind=kind; p->complete=complete; p->hash=h; p->n=s->n;
    p->members=alloc_array(s->d,s->n,sizeof(*p->members)); memcpy(p->members,s->numbers,s->n*sizeof(*p->members));
    p->next=s->table[j]; s->table[j]=p; s->used++;
    return p;
}
static int same_definition(LayerSets *s,const Def *a,const Def *b) {
    if ((a->n>1)!=(b->n>1)) return 0;
    size_t mark=++s->serial,want=0,found=0;
    for (size_t i=0;i<a->n;i++) {
        if (!a->args[i]) return 0;
        Binding *v=binding(s,a->args[i]);
        if (v->wanted!=mark) { v->wanted=mark; want++; }
    }
    for (size_t i=0;i<b->n;i++) {
        if (!b->args[i]) return 0;
        Binding *v=binding(s,b->args[i]);
        if (v->wanted!=mark) return 0;
        if (v->matched!=mark) { v->matched=mark; found++; }
    }
    return want==found;
}
static void fold_definitions(LayerSets *s,Binding *b) {
    Def *first=b->defs; b->folded=1;
    if (!first || !first->next) return;
    for (Def *p=first->next;p;p=p->next) if (!same_definition(s,first,p)) return;
    for (Def *p=first;p;p=p->next) pp_remember(s->guards,&b->uniform,p->guard);
    if (pp_coverage(s->guards,b->uniform,pp_root(s->guards))==2) {
        first->guard=pp_root(s->guards); first->next=NULL; b->tail=first; b->uniform=NULL;
    }
}
/* Flatten only reachable definitions. An explicit stack distinguishes a cycle
   from a shared subexpression, even on very long forward alias chains. */
static Shape *resolve(LayerSets *s,SetSymbol *key,PPRegion *q,PPRegion **choice,int *stable) {
    int kind=0,complete=1; size_t id=++s->serial;
    s->n=s->top=0; push(s,key,1,0);
    while (s->top) {
        Frame f=s->stack[--s->top];
        if (!f.key) { complete=0; continue; }
        Binding *b=binding(s,f.key);
        if (f.leave) { b->active=0; continue; }
        if (b->seen==id) { if (b->active) complete=0; continue; }
        b->seen=id; b->active=0;
        if (f.key->number) {
            if (f.head) kind=1;
            number(s,f.key); continue;
        }
        if (!b->folded) fold_definitions(s,b);
        Def *selected=NULL,*defs=b->defs;
        if (b->uniform) {
            *stable=0;
            int status=pp_coverage(s->guards,b->uniform,q);
            if (status==2) selected=defs;
            else if (status && !*choice) for (Def *d=defs;d;d=d->next)
                if (pp_compatible(d->guard,q) && !pp_guaranteed(d->guard,q)) { *choice=d->guard; break; }
            defs=NULL;
        }
        for (Def *d=defs;d;d=d->next) {
            if (d->guard!=pp_root(s->guards)) {
                *stable=0;
                if (!pp_compatible(d->guard,q)) continue;
                if (!pp_guaranteed(d->guard,q)) {
                    if (!*choice) *choice=d->guard;
                    selected=NULL; break;
                }
            }
            if (selected) { selected=NULL; break; }
            selected=d;
        }
        if (!selected || !selected->n) { complete=0; continue; }
        if (f.head && selected->n>1) kind=2;
        b->active=1; push(s,f.key,0,1);
        for (size_t i=selected->n;i;i--) push(s,selected->args[i-1],f.head && selected->n==1,0);
    }
    return shape(s,kind,complete);
}
static void variants(LayerSets *s,SetSymbol *key,PPRegion *q,unsigned *budget,unsigned depth,Variant **out) {
    PPRegion *choice=NULL; int stable=1;
    Shape *p=resolve(s,key,q,&choice,&stable);
    if (stable) { Binding *b=binding(s,key); b->ready=1; b->stable=p; }
    if (choice && *budget && depth<32) {
        PPRegion *arms=alloc_array(s->d,2,sizeof(*arms)); pp_split_query(q,choice,arms); (*budget)--;
        variants(s,key,arms,budget,depth+1,out); variants(s,key,arms+1,budget,depth+1,out); return;
    }
    /* Even at the search limit, keep members proven without the unresolved tail. */
    Variant *v=alloc_mem(s->d,sizeof(*v)); *v=(Variant){*out,p,q}; *out=v;
}
static int subset(const Shape *a,const Shape *b) {
    size_t i=0,j=0;
    while (i<a->n && j<b->n) {
        if (a->members[i]==b->members[j]) { i++; j++; }
        else if (a->members[i]->number>b->members[j]->number) j++;
        else return 0;
    }
    return i==a->n;
}
static Variant *cases_for(LayerSets *s,SetSymbol *key,PPRegion *r,Variant *single) {
    Binding *b=binding(s,key);
    if (b->ready) { *single=(Variant){NULL,b->stable,r}; return single; }
    Cache *c=b->cache; while (c && c->region!=r) c=c->next;
    if (!c) {
        unsigned budget=128; c=alloc_mem(s->d,sizeof(*c)); *c=(Cache){b->cache,r,NULL}; b->cache=c;
        variants(s,key,r,&budget,0,&c->cases);
    }
    return c->cases;
}
int layer_set_status(LayerSets *s,const V *name,PPRegion *region) {
    SetSymbol *key=set_key(s,name,0);
    if (!key || !region) return 0;
    Variant single;
    int any=0,all=1;
    for (Variant *v=cases_for(s,key,region,&single);v;v=v->next) {
        int set=v->shape && v->shape->kind==2;
        any|=set; all&=set;
    }
    return all ? 2 : any;
}
static void check(LayerSets *s,const V *value,int input,PPRegion *r) {
    SetSymbol *key=set_key(s,value,input);
    if (!key) return;
    Variant single,*list=cases_for(s,key,r,&single);
    int all[]={1,1},any[]={0,0};
    for (Variant *v=list;v;v=v->next) {
        Shape *p=v->shape; PPPath *owners[]={NULL,NULL};
        Mark scratch=arena_mark(s->d); size_t id=++s->serial;
        for (size_t i=0;p && i<p->n;i++) for (User *u=p->members[i]->binding->users;u;u=u->next) {
            Shape *old=u->shape; int k=-1;
            if (old==p || old->checked==id) continue;
            old->checked=id;
            if (old->kind!=p->kind) k=0;
            else if (p->kind==2 && ((p->complete && !subset(old,p)) || (old->complete && !subset(p,old)))) k=1;
            if (k>=0) for (PPPath *a=old->owners;a;a=a->next) pp_remember(s->guards,owners+k,a->region);
        }
        for (int k=0;k<2;k++) {
            int val=pp_coverage(s->guards,owners[k],v->guard); any[k]|=val>0; all[k]&=val==2;
        }
        arena_reset(s->d,scratch);
    }
    static const char *const codes[2][2]={{"semantic.connect.conditional_set_member","semantic.connect.set_member"},
                                          {"semantic.connect.conditional_set_overlap","semantic.connect.set_overlap"}};
    static const char *const msgs[2][2]={
        {"On some configurations: An extraction input and an original layer set containing it are both used",
         "An extraction input and an original layer set containing it are both used"},
        {"On some configurations: Distinct original layer sets used for extraction share a member",
         "Distinct original layer sets used for extraction share a member"}};
    for (int k=0;k<2;k++) if (any[k]) diagnostic(s->d,codes[k][all[k]],lit(msgs[k][all[k]]),
        all[k]||s->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(value));
    for (Variant *v=list;v;v=v->next) {
        Shape *p=v->shape;
        if (!p) continue;
        if (!p->owners) for (size_t i=0;i<p->n;i++) {
            Binding *m=p->members[i]->binding; User *u=alloc_mem(s->d,sizeof(*u)); *u=(User){m->users,p}; m->users=u;
        }
        pp_remember(s->guards,&p->owners,v->guard);
    }
}
void layer_sets_report(LayerSets *s) {
    for (Use *u=s->first;u;u=u->next) {
        V *n=u->node; PPRegion *r=u->guard;
        if (is_node(n,N_Attach)) { check(s,get(n,"layer"),1,r); check(s,get(n,"net"),1,r); }
        else if (is_node(n,N_Connect)) {
            const V *args=get(n,"layers"),*via=get(n,"via_layer");
            for (size_t i=0;i<svrf_count(args);i++) {
                const V *v=svrf_at(args,i);
                if (via && svrf_value_span(via).begin.byte<svrf_value_span(v).begin.byte) {
                    check(s,via,1,r); via=NULL;
                }
                check(s,v,1,r);
            }
            if (via) check(s,via,1,r);
        } else {
            const V *args=get(n,"arguments");
            for (size_t i=0;i<svrf_count(args);i++) check(s,svrf_at(args,i),0,r);
        }
    }
}
