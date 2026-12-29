#include "connectivity.h"

typedef PPRegion Region;
typedef struct { size_t parent,size; ptrdiff_t delta; Region *proof; } Rank;
typedef struct { size_t parent,size,next; int grounded; } Vertex;
typedef struct Alias {
    struct Alias *next,*bucket,*part; size_t a,b; PPPath *owners; int certain;
} Alias;
typedef struct Row {
    struct Row *next; const V *sites[3]; unsigned definite;
} Row;
typedef struct Use {
    struct Use *next,*part; Row *row; Region *owner; const V *site;
    size_t index,k,upper; int soft,via; unsigned failed,passed;
} Use;
typedef struct { size_t first; Alias *aliases,*alias_tail; Use *uses,*use_tail; } Component;
typedef struct { size_t stamp,first,stop; int state; } Owner;
struct PriorityNetwork {
    Doc *d; PPIndex *guards; size_t n,used,aliases_n,capacity,serial;
    Alias **table,*aliases,*alias_tail; Row *rows,*row_tail; Use *uses,*use_tail;
    Vertex *names; Rank *ranks; Component *parts; Owner *owners;
};
enum { ROLE=1, CHAIN=2, CONTACT=4 };

PriorityNetwork *priority_new(Doc *d,PPIndex *guards,size_t n) {
    if (n>(SIZE_MAX-1)/3) longjmp(d->failure,SVRF_NO_MEMORY);
    PriorityNetwork *s=alloc_mem(d,sizeof(*s)); *s=(PriorityNetwork){0};
    s->d=d; s->guards=guards; s->n=n;
    s->names=alloc_array(d,n+1,sizeof(*s->names));
    for (size_t i=0;i<=n;i++) s->names[i]=(Vertex){i,1,0,0};
    return s;
}
static size_t root(PriorityNetwork *s,size_t i) {
    while (i!=s->names[i].parent) {
        s->names[i].parent=s->names[s->names[i].parent].parent;
        i=s->names[i].parent;
    }
    return i;
}
static void join_parts(PriorityNetwork *s,size_t a,size_t b) {
    a=root(s,a); b=root(s,b); if (a==b) return;
    if (s->names[a].size<s->names[b].size) { size_t tmp=a; a=b; b=tmp; }
    s->names[b].parent=a; s->names[a].size+=s->names[b].size;
}
static size_t hash_pair(size_t a,size_t b) {
    if (a>b) { size_t tmp=a; a=b; b=tmp; }
    uint64_t h=(uint64_t)a*UINT64_C(0x9e3779b97f4a7c15)+(uint64_t)b;
    return (size_t)(h^(h>>32));
}
void priority_alias(PriorityNetwork *s,size_t a,size_t b,Region *r) {
    if (s->aliases_n==s->capacity) {
        size_t n=s->capacity ? doubled(s->d,s->capacity,sizeof(Alias *)) : 32;
        Alias **table=alloc_array(s->d,n,sizeof(*table)); memset(table,0,n*sizeof(*table));
        for (Alias *p=s->aliases;p;p=p->next) {
            size_t i=hash_pair(p->a,p->b)&(n-1); p->bucket=table[i]; table[i]=p;
        }
        s->capacity=n; s->table=table;
    }
    size_t i=hash_pair(a,b)&(s->capacity-1); Alias *p=s->table[i];
    while (p && !((p->a==a && p->b==b)||(p->a==b && p->b==a))) p=p->bucket;
    if (!p) {
        p=alloc_mem(s->d,sizeof(*p)); *p=(Alias){0};
        p->a=a; p->b=b; p->bucket=s->table[i]; s->table[i]=p; s->aliases_n++;
        if (s->alias_tail) s->alias_tail->next=p; else s->aliases=p;
        s->alias_tail=p; join_parts(s,a,b);
    }
    pp_remember(s->guards,&p->owners,r);
}
void priority_row(PriorityNetwork *s,ConnectLayers *keys,V *node,Region *owner) {
    const V *args=get(node,"layers"); size_t n=svrf_count(args);
    int soft=svrf_boolean(get(node,"soft")); Row *row=NULL;
    size_t upper=soft ? connect_layers_vertex(keys,svrf_at(args,0)) : 0;
    if (soft && !upper) upper=SIZE_MAX;
    for (size_t i=(size_t)soft;i<=n;i++) {
        const V *site=i==n ? get(node,"via_layer") : svrf_at(args,i);
        size_t k=site ? connect_layers_vertex(keys,site) : 0;
        if (!k) continue;
        if (!row) {
            row=alloc_mem(s->d,sizeof(*row)); *row=(Row){0};
            if (s->row_tail) s->row_tail->next=row; else s->rows=row;
            s->row_tail=row;
        }
        Use *u=alloc_mem(s->d,sizeof(*u)); *u=(Use){0};
        u->row=row; u->site=site; u->owner=owner; u->index=s->used++;
        u->soft=soft; u->via=i==n; u->k=k; u->upper=upper;
        if (!soft && owner==pp_root(s->guards)) s->names[k].grounded=1;
        if (s->use_tail) s->use_tail->next=u; else s->uses=u;
        s->use_tail=u;
    }
}
static size_t level(size_t k) { return 1+3*(k-1); }
typedef struct { size_t root,depth; ptrdiff_t offset; Region *proof; } Relation;
static Relation relation(Rank *r,size_t i) {
    Relation v={0};
    while (r[i].parent!=i) {
        v.depth++; v.offset+=r[i].delta;
        if (!v.proof) v.proof=r[i].proof;
        i=r[i].parent;
    }
    v.root=i; return v;
}
/* Each forest link proves level(child)-level(parent). If a rejected equation
   depends on optional evidence, return one guard on the path between its ends,
   not a guard on their common path back to the root. */
static int require(Rank *r,size_t a,size_t b,ptrdiff_t step,Region *guard,Region **pivot) {
    Relation x=relation(r,a),y=relation(r,b);
    ptrdiff_t diff=step+x.offset-y.offset; size_t ra=x.root,rb=y.root;
    if (ra!=rb) {
        if (!rb || (ra && r[ra].size<r[rb].size)) { size_t tmp=ra; ra=rb; rb=tmp; diff=-diff; }
        r[rb].parent=ra; r[rb].delta=diff; r[rb].proof=guard ? guard : x.proof ? x.proof : y.proof;
        r[ra].size+=r[rb].size; return 1;
    }
    if (!diff) return 1;
    while (a!=b && !*pivot) {
        if (x.depth>=y.depth) { *pivot=r[a].proof; a=r[a].parent; x.depth--; }
        else { *pivot=r[b].proof; b=r[b].parent; y.depth--; }
    }
    return 0;
}
static unsigned apply(Rank *r,Use *u,Region *guard,Region **pivot) {
    unsigned mask=0; size_t k=u->k;
    if (!require(r,0,k+2,u->soft && !u->via,guard,pivot)) mask|=ROLE;
    if (!mask && (!u->soft || !u->via) && u->upper!=SIZE_MAX && !require(r,u->upper,k,u->soft,guard,pivot)) mask|=CHAIN;
    if (u->via && (!u->soft || !(mask&ROLE)) && u->upper!=SIZE_MAX && !require(r,u->upper,k+1,1,guard,pivot)) mask|=CONTACT;
    return mask;
}
/* Narrow the optimistic graph only when a contradiction needs optional evidence. */
static void visit(PriorityNetwork *s,Component *c,Region *query,size_t start,size_t stop,Region *target,unsigned *budget,unsigned depth) {
    size_t stamp=++s->serial;
    s->ranks[0]=(Rank){0,1,0,NULL};
    for (size_t i=c->first;i;i=s->names[i].next) for (size_t k=level(i),j=k;j<k+3;j++) s->ranks[j]=(Rank){j,1,0,NULL};
    for (Alias *p=c->aliases;p;p=p->part) {
        int state=p->certain ? 2 : pp_coverage(s->guards,p->owners,query);
        if (!state) continue;
        Region *guard=NULL,*unused=NULL;
        if (state==1) for (PPPath *g=p->owners;g;g=g->next)
            if (pp_compatible(g->region,query) && !pp_guaranteed(g->region,query)) guard=g->region;
        for (size_t j=0;j<3;j++) require(s->ranks,level(p->a)+j,level(p->b)+j,0,guard,&unused);
    }
    for (Use *u=c->uses;u && u->index<stop;u=u->part) {
        Owner *o=&s->owners[u->owner->id];
        if (o->stamp!=stamp) {
            o->stamp=stamp;
            o->state=pp_guaranteed(u->owner,query) ? 2 : pp_compatible(u->owner,query);
        }
        if (!o->state) continue;
        Region *pivot=NULL; unsigned mask=apply(s->ranks,u,o->state==1 ? u->owner : NULL,&pivot);
        if (u->index<start) continue;
        if (pivot) {
            if (!target) {
                for (Use *v=u;v;v=v->part) {
                    Owner *owner=&s->owners[v->owner->id];
                    if (!owner->stop) owner->first=v->index;
                    owner->stop=v->index+1;
                }
                for (Use *v=u;v;v=v->part) {
                    Owner *owner=&s->owners[v->owner->id];
                    if (owner->stop && owner->first==v->index) {
                        unsigned splits=128;
                        visit(s,c,v->owner,u->index,owner->stop,v->owner,&splits,0);
                        owner->stop=0;
                    }
                }
            } else if (*budget && depth<32) {
                Region arms[2]; pp_split_query(query,pivot,arms); --*budget;
                visit(s,c,arms,u->index,stop,target,budget,depth+1);
                visit(s,c,arms+1,u->index,stop,target,budget,depth+1);
            } else for (Use *v=u;v && v->index<stop;v=v->part) if (v->owner==target) v->passed|=7u;
            return;
        }
        if (target && u->owner!=target) continue;
        if (mask && !pp_witnessed(query,u->owner)) mask=0;
        u->failed|=mask; u->passed|=7u^mask;
    }
}
void priority_report(PriorityNetwork *s) {
    Doc *d=s->d; size_t n=s->n+1,nr=pp_region_count(s->guards);
    s->parts=alloc_array(d,n,sizeof(*s->parts)); memset(s->parts,0,n*sizeof(*s->parts));
    s->owners=alloc_array(d,nr,sizeof(*s->owners)); memset(s->owners,0,nr*sizeof(*s->owners));
    s->ranks=alloc_array(d,1+3*s->n,sizeof(*s->ranks));
    /* An unconditional hard upper is a known level, not a dependency between
       the otherwise independent networks which happen to use that upper. */
    for (Use *u=s->uses;u;u=u->next) if (u->upper && u->upper!=SIZE_MAX) {
        if (s->names[u->upper].grounded) u->upper=0;
        else join_parts(s,u->k,u->upper);
    }
    for (size_t i=1;i<n;i++) {
        Component *c=&s->parts[root(s,i)]; s->names[i].next=c->first; c->first=i;
    }
    for (Alias *p=s->aliases;p;p=p->next) {
        Component *c=&s->parts[root(s,p->a)];
        p->certain=pp_coverage(s->guards,p->owners,pp_root(s->guards))==2;
        if (c->alias_tail) c->alias_tail->part=p; else c->aliases=p;
        c->alias_tail=p;
    }
    for (Use *u=s->uses;u;u=u->next) {
        Component *c=&s->parts[root(s,u->k)];
        u->k=level(u->k); if (u->upper && u->upper!=SIZE_MAX) u->upper=level(u->upper);
        if (c->use_tail) c->use_tail->part=u; else c->uses=u;
        c->use_tail=u;
    }
    for (size_t i=1;i<n;i++) if (s->parts[i].uses)
        visit(s,s->parts+i,pp_root(s->guards),0,s->used,NULL,NULL,0);
    for (Use *u=s->uses;u;u=u->next) for (unsigned i=0;i<3;i++) {
        unsigned bit=1u<<i;
        if ((u->failed&bit) && (!u->row->sites[i] || !((u->passed|u->row->definite)&bit))) {
            u->row->sites[i]=u->site;
            if (!(u->passed&bit)) u->row->definite|=bit;
        }
    }
    static const char *const codes[2][3]={
        {"semantic.connect.conditional_lower_role","semantic.connect.conditional_chain_priority","semantic.connect.conditional_contact_priority"},
        {"semantic.connect.lower_role","semantic.connect.chain_priority","semantic.connect.contact_priority"}};
    static const char *const messages[2][3]={
        {"On compatible branches: A soft lower layer cannot also be a hard-connect layer or a soft contact",
         "On compatible branches: Soft connections assign incompatible priorities to this layer",
         "On compatible branches: This contact is shared by incompatible connectivity priorities"},
        {"A soft lower layer cannot also be a hard-connect layer or a soft contact",
         "Soft connections assign incompatible priorities to this layer","This contact is shared by incompatible connectivity priorities"}};
    for (Row *r=s->rows;r;r=r->next) for (unsigned i=0;i<3;i++) if (r->sites[i]) {
        int definite=(r->definite&(1u<<i))!=0;
        diagnostic(d,codes[definite][i],lit(messages[definite][i]),definite || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(r->sites[i]));
    }
}
