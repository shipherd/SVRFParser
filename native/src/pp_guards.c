#include "pp_guards.h"
#include "ast_fields.h"

typedef PPRegion Region;
typedef PPPath Path;
typedef PPChoice Choice;
typedef struct { V **at,**end; Region *r; int certain; } ConfigRun;
typedef struct { ConfigRun *items; size_t n,cap; Temp *mem; } ConfigRuns;
enum { CONFIG_NEW, CONFIG_STREAM, CONFIG_READY };
enum { CONFIG_RUN_LIMIT=65536 };
typedef struct PPProof { struct PPProof *next; Choice *test; int result; } Proof;
typedef struct Fact { struct Fact *next; Path path; V *node; size_t epoch,serial; } Fact;
typedef struct { Choice *control; int result[2]; } Conditional;
struct PPChoice {
    Choice *next; Region *owner,*arms[2]; Str name,value;
    size_t epoch,version; unsigned kind; uint64_t hash; size_t stamp;
    Fact *fact;
    Conditional *binding;
};
typedef struct Repeat { struct Repeat *next; Choice *test; } Repeat;
typedef struct Entry { struct Entry *next; V *header; Choice *test; Repeat *others; } Entry;
struct PPIndex {
    Doc *d; Region *root,*all; size_t count,query_n,serial;
    Choice **choices; size_t slots,used;
    Entry **entries; size_t capacity,headers;
    V *source; size_t source_regions;
    ConfigRuns config; int config_state;
};

static void append_run(Doc *d,ConfigRuns *runs,ConfigRun run) {
    if (runs->n==runs->cap) {
        int first=!runs->mem;
        if (first) runs->mem=temp_new(d);
        runs->cap=doubled(d,runs->cap,sizeof(run));
        temp_resize(d,runs->mem,runs->cap*sizeof(run));
        if (first && runs->n) memcpy(runs->mem->data,runs->items,runs->n*sizeof(run));
        runs->items=runs->mem->data;
    }
    runs->items[runs->n++]=run;
}
static void push_config(Doc *d,ConfigRuns *stack,V *rows,Region *r,int certain) {
    size_t n=r ? svrf_count(rows) : 0;
    if (!n) return;
    V **items=rows->type==SVRF_ARRAY ? ((List *)rows)->items : ((Node *)rows)->fields;
    append_run(d,stack,(ConfigRun){items,items+n,r,certain});
}
static int readable_payload(const V *v) {
    V *status=EncryptedBlock_parse_status(v);
    if (!status) status=TvfScript_parse_status(v);
    if (!status) return 0;
    Str s=svrf_text(status);
    return equals(s,"plaintext") || equals(s,"literal");
}
static V *payload_body(const V *v) {
    return is_node(v,N_EncryptedBlock) ? EncryptedBlock_body(v) : TvfScript_body(v);
}
static int config_container(V *v) {
    return is_control(v) || is_node(v,N_IfExpr) || readable_payload(v);
}
static void visit_run(Doc *d,ConfigRun run,ConfigVisit visit,void *ctx) {
    for (;run.at!=run.end;run.at++) visit(d,*run.at,run.r,run.certain,ctx);
}
void pp_visit_configuration(Doc *d,V *statements,PPIndex *guards,Region *root,ConfigVisit visit,void *ctx) {
    if (!root || !svrf_count(statements)) return;
    ConfigRuns *cache=NULL;
    /* Only the index's own immutable source and owner are stable. Rule bodies
       and alternate owners stream without retaining or evicting any runs. */
    if (guards && d==guards->d && statements==guards->source && root==guards->root) {
        if (guards->config_state==CONFIG_READY) {
            for (size_t i=0;i<guards->config.n;i++) visit_run(d,guards->config.items[i],visit,ctx);
            return;
        }
        if (guards->config_state==CONFIG_NEW) {
            guards->config_state=CONFIG_STREAM; /* Reentrant visitors must not replay a prefix. */
            cache=&guards->config;
        }
    }
    ConfigRun local[8];
    ConfigRuns stack={.items=local,.cap=sizeof(local)/sizeof(*local)};
    push_config(d,&stack,statements,root,1);
    while (stack.n) {
        ConfigRun *g=&stack.items[stack.n-1];
        V **start=g->at;
        while (g->at!=g->end && !config_container(*g->at)) g->at++;
        if (start!=g->at) {
            ConfigRun run={start,g->at,g->r,g->certain};
            /* Temp storage survives scratch rewinds; only borrow regions
               that already belonged to the index when pp_build returned. */
            if (cache && (cache->n==CONFIG_RUN_LIMIT || run.r->id>=guards->source_regions)) {
                if (cache->mem) temp_drop(d,cache->mem);
                *cache=(ConfigRuns){0};
                cache=NULL;
            }
            if (cache) append_run(d,cache,run);
            visit_run(d,run,visit,ctx);
        }
        if (g->at==g->end) { stack.n--; continue; }
        V *v=*g->at++;
        Region *r=g->r;
        int certain=g->certain;
        if (is_control(v)) {
            push_config(d,&stack,IfDef_else_body(v),pp_arm(guards,r,v,0),certain);
            push_config(d,&stack,IfDef_then_body(v),pp_arm(guards,r,v,1),certain);
        } else if (is_node(v,N_IfExpr)) {
            V *arms=IfExpr_elseifs(v);
            push_config(d,&stack,IfExpr_else_body(v),r,0);
            for (size_t j=svrf_count(arms);j>0;j--) push_config(d,&stack,(V *)svrf_at(svrf_at(arms,j-1),1),r,0);
            push_config(d,&stack,IfExpr_then_body(v),r,0);
        } else push_config(d,&stack,payload_body(v),r,certain);
    }
    if (stack.mem) temp_drop(d,stack.mem);
    if (cache) guards->config_state=CONFIG_READY;
}

PPRegion *pp_root(PPIndex *m) { return m->root; }
PPRegion *pp_regions(PPIndex *m) { return m->all; }
size_t pp_region_count(PPIndex *m) { return m->count; }
static Region *region(PPIndex *m,Region *parent,Choice *condition,int arm) {
    Region *r=alloc_mem(m->d,sizeof(*r)); *r=(Region){0};
    r->parent=parent; r->condition=condition; r->arm=arm; r->all=m->all; m->all=r; r->id=m->count++;
    if (parent) {
        r->depth=parent->depth+1;
        if (parent->last) parent->last->next=r; else parent->first=r;
        parent->last=r;
    }
    return r;
}
static Choice *choice(PPIndex *m,Region *owner,Str name,Str value,unsigned kind,size_t epoch,size_t ver) {
    const uint64_t prime=UINT64_C(1099511628211);
    uint64_t h=(((uint64_t)(uintptr_t)owner*prime+kind)*prime+epoch)*prime+ver;
    size_t i,b;
    for (i=0;i<name.size;i++) h=(h^(unsigned char)name.data[i])*prime;
    for (i=0;i<value.size;i++) h=(h^(unsigned char)value.data[i])*prime;
    if (m->used>=m->slots) {
        size_t slots=m->slots ? doubled(m->d,m->slots,sizeof(Choice *)) : 64;
        Choice **t=alloc_array(m->d,slots,sizeof(*t)); memset(t,0,slots*sizeof(*t));
        for (i=0;i<m->slots;i++) for (Choice *v=m->choices[i];v;) {
            Choice *next=v->next; b=(size_t)v->hash&(slots-1); v->next=t[b]; t[b]=v; v=next;
        }
        m->choices=t; m->slots=slots;
    }
    b=(size_t)h&(m->slots-1);
    for (Choice *v=m->choices[b];v;v=v->next) if (v->hash==h && v->owner==owner && v->kind==kind &&
        v->epoch==epoch && (kind==0 || v->version==ver) && equal(v->name,name) && equal(v->value,value)) return v;
    Choice *v=alloc_mem(m->d,sizeof(*v));
    *v=(Choice){.next=m->choices[b],.owner=owner,.name=name,.value=value,.epoch=epoch,
                .version=ver,.kind=kind,.hash=h};
    m->choices[b]=v; m->used++; return v;
}
static Choice *binding(PPIndex *m,Str name,size_t domain) { return choice(m,NULL,name,lit(""),0,domain,0); }
static Choice *reparent(PPIndex *m,Region *owner,const Choice *test) {
    Choice *copy=choice(m,owner,test->name,test->value,test->kind,test->epoch,test->version);
    if (test->binding) copy->binding=test->binding;
    return copy;
}
static int same_test(const Choice *a,const Choice *b) {
    return a->epoch==b->epoch && a->version==b->version && a->kind==b->kind && equal(a->name,b->name) && equal(a->value,b->value);
}
/* -1 means the other predicate's truth is not established by this fact. */
static int consequence(const Choice *p,int side,const Choice *q) {
    if (same_test(p,q)) return side;
    /* A direct implication and its contrapositive, never a recursive walk. */
    if (q->binding && same_test(q->binding->control,p)) return q->binding->result[side];
    if (p->binding && same_test(p->binding->control,q)) {
        for (int i=0;i<2;i++)
            if (p->binding->result[i]>=0 && p->binding->result[i]!=side) return !i;
    }
    if (p->epoch!=q->epoch || p->version!=q->version || !equal(p->name,q->name)) return -1;
    if (p->kind==1 && !side) return 0;
    if (side && q->kind==1) return 1;
    if (side && p->kind==2 && q->kind==2) return 0;
    return -1;
}
static int known(const Region *r,const Choice *test) {
    if (test->kind==6 || test->kind==7) return test->kind==7;
    for (;r->parent;r=r->parent) {
        int v=consequence(r->condition,r->arm,test);
        if (v>=0) return v;
        for (Proof *p=r->implied;p;p=p->next) {
            v=consequence(p->test,p->result,test);
            if (v>=0) return v;
        }
    }
    return -1;
}
static Region *arm(PPIndex *m,Region *parent,Choice *test,int on) {
    int v=known(parent,test);
    if (v>=0) return v==on ? parent : NULL;
    if (!test->arms[on]) {
        Region *r=region(m,parent,test,on);
        test->arms[on]=r; r->opposite=test->arms[!on];
        if (r->opposite) r->opposite->opposite=r;
    }
    return test->arms[on];
}
PPRegion *pp_intersect(PPIndex *m,PPRegion *query,PPRegion *owner) {
    if (!query || !owner || !pp_compatible(owner,query)) return NULL;
    if (pp_guaranteed(owner,query)) return query;
    if (pp_guaranteed(query,owner)) return owner;
    Region **path=alloc_array(m->d,owner->depth,sizeof(*path)); size_t n=0;
    for (Region *p=owner;p->parent;p=p->parent) path[n++]=p;
    while (n && query) {
        Region *p=path[--n]; Choice *c=p->condition;
        if (known(query,c)<0) query=arm(m,query,reparent(m,query,c),p->arm);
    }
    return query;
}
void pp_remember(PPIndex *m,Path **paths,Region *r) {
    Path *p;
    if (*paths && (!(*paths)->region->parent || (*paths)->region==r)) return;
    p=alloc_mem(m->d,sizeof(*p)); *p=(Path){r->parent ? *paths : NULL,r}; *paths=p;
}
int pp_compatible(const Region *owner,const Region *query) {
    for (;owner->parent;owner=owner->parent) if (known(query,owner->condition)==!owner->arm) return 0;
    return 1;
}
int pp_reachable(Path *p,const Region *query) {
    for (;p;p=p->next) if (pp_compatible(p->region,query)) return 1;
    return 0;
}
static uint64_t allowed_pair(uint64_t allowed,const Choice *p,const Choice *q,uint64_t a,uint64_t b) {
    for (int side=0;side<2;side++) {
        int implied=consequence(p,side,q);
        if (implied>=0) allowed&=~((side ? a : ~a)&(implied ? ~b : b));
    }
    return allowed;
}
static int known_in(const Region *query,const Region *within,const Choice *test) {
    int v=known(query,test);
    return v<0 && within ? known(within,test) : v;
}
enum { COVERAGE_SPLITS=8 };
static void split_test(Region *query,Choice *test,Region arms[2]) {
    for (int i=0;i<2;i++) {
        arms[i]=(Region){0}; arms[i].parent=query; arms[i].condition=test;
        arms[i].arm=i; arms[i].depth=query->depth+1;
        arms[i].opposite=&arms[!i];
    }
}
static int guard_compare(Str a,Str b) {
    size_t n=a.size<b.size ? a.size : b.size;
    int cmp=n ? memcmp(a.data,b.data,n) : 0;
    return cmp ? cmp : (a.size>b.size)-(a.size<b.size);
}
static int before_pivot(const Choice *a,const Choice *b) {
    int cmp=guard_compare(a->name,b->name);
    if (cmp) return cmp<0;
    if (a->kind!=b->kind) return a->kind<b->kind;
    cmp=guard_compare(a->value,b->value);
    if (cmp) return cmp<0;
    if (a->epoch!=b->epoch) return a->epoch<b->epoch;
    return a->version<b->version;
}
static Choice *coverage_pivot(Path *paths,Region *query,Region *within) {
    /* Favor short paths, independently of declaration/list order. */
    Choice *pivot=NULL;
    size_t depth=SIZE_MAX;
    for (Path *p=paths;p;p=p->next) {
        Region *r=p->region;
        if (r->depth>depth || !pp_compatible(r,query) || (within && !pp_compatible(r,within))) continue;
        Choice *test=NULL;
        for (Region *a=r;a->parent;a=a->parent)
            if (known_in(query,within,a->condition)<0) test=a->condition;
        if (test && (!pivot || r->depth<depth || before_pivot(test,pivot))) {
            pivot=test;
            depth=r->depth;
        }
    }
    return pivot;
}
static int coverage_pass(PPIndex *m,Path *paths,Region *query,Region *within,unsigned *budget) {
    static const uint64_t masks[]={UINT64_C(0xaaaaaaaaaaaaaaaa),UINT64_C(0xcccccccccccccccc),
        UINT64_C(0xf0f0f0f0f0f0f0f0),UINT64_C(0xff00ff00ff00ff00),
        UINT64_C(0xffff0000ffff0000),UINT64_C(0xffffffff00000000)};
    const Choice *bits[6]; size_t count=0; int overflow=0;
    uint64_t covered=0,allowed=UINT64_MAX;
    size_t id=++m->query_n;
    int any=0;
    if (!paths || !paths->region->parent) return paths ? 2 : 0;
    for (Path *p=paths;p;p=p->next) {
        Region *r=p->region;
        uint64_t clause=UINT64_MAX;
        if (!pp_compatible(r,query) || (within && !pp_compatible(r,within))) continue;
        any=1;
        while (r->proved!=id) {
            if (!r->parent) return 2;
            r->proved=id;
            if (known_in(query,within,r->condition)!=r->arm && (!r->opposite || r->opposite->proved!=id)) break;
            r=r->parent;
        }
        /* A complete subtree proves availability at any depth. The small
           truth mask also recognizes covers with different nesting orders. */
        if (overflow) continue;
        for (r=p->region;r->parent;r=r->parent) {
            const Choice *test=r->condition; size_t i=0;
            if (known_in(query,within,test)>=0) continue;
            while (i<count && !same_test(bits[i],test)) i++;
            if (i==count) {
                if (count==6) { overflow=1; break; }
                for (size_t j=0;j<i;j++) {
                    allowed=allowed_pair(allowed,test,bits[j],masks[i],masks[j]);
                    allowed=allowed_pair(allowed,bits[j],test,masks[j],masks[i]);
                }
                bits[count++]=test;
            }
            clause&=r->arm ? masks[i] : ~masks[i];
        }
        if (!overflow) covered|=clause;
    }
    if (!overflow) return (covered&allowed)==allowed ? 2 : any;
    /* Share a hard limit across both children. No persistent regions or
       arena allocations are needed for a speculative coverage proof. */
    if (!*budget) return 1;
    Choice *pivot=coverage_pivot(paths,query,within);
    if (!pivot) return 1;
    --*budget;
    Region arms[2];
    split_test(query,pivot,arms);
    return coverage_pass(m,paths,arms,within,budget)==2 &&
           coverage_pass(m,paths,arms+1,within,budget)==2 ? 2 : 1;
}
int pp_coverage_within(PPIndex *m,Path *paths,Region *query,Region *within) {
    unsigned budget=COVERAGE_SPLITS;
    return coverage_pass(m,paths,query,within,&budget);
}
int pp_coverage(PPIndex *m,Path *paths,Region *query) { return pp_coverage_within(m,paths,query,NULL); }
int pp_coverage_excluding(PPIndex *m,Path *owners,Path *excluded,Region *query) {
    int enabled=pp_coverage(m,owners,query),blocked;
    if (!enabled || !excluded) return enabled;
    blocked=pp_coverage(m,excluded,query);
    if (!blocked) return enabled;
    if (blocked==2) return 0;
    /* One setting and the operation together can imply an excluded mode
       even when neither region implies that mode on its own. */
    for (Path *p=owners;p;p=p->next)
        if (pp_compatible(p->region,query) && pp_coverage_within(m,excluded,query,p->region)!=2) return 1;
    return 0;
}
static int simple_literal(Str value) {
    for (size_t i=0;i<value.size;i++) {
        char c=value.data[i];
        if (!((c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9') ||
              c=='_' || c=='.' || c=='-' || c=='$')) return 0;
    }
    return value.size!=0;
}
static int quoted_literal(Str v) {
    if (v.size<2 || (v.data[0]!='\'' && v.data[0]!='"') || v.data[v.size-1]!=v.data[0]) return 0;
    for (size_t i=1;i+1<v.size;i++) if (v.data[i]==v.data[0] || v.data[i]=='\\') return 0;
    return 1;
}
static Str control_key(Doc *d,Str name) { return name.size && name.data[0]=='$' ? name : upper(d,name); }
static int expression_test(const V *v) {
    return is_node(v,N_IfDefExp) || svrf_boolean(GridDirectionChoice_expression_test(v)) ||
           svrf_boolean(DfmFormulaChoice_expression_test(v));
}
static Choice *predicate(PPIndex *m,Region *r,V *v,Str name,Str value,size_t epoch,size_t version) {
    unsigned kind=!value.size ? 1u : expression_test(v) ? 3u :
        (!equals(name,"CALIBRE_VERSION") && (simple_literal(value)||quoted_literal(value)) ? 2u : 4u);
    if (kind==2 && quoted_literal(value)) value=sub(value,1,value.size-1);
    if (kind==2) value=upper(m->d,value);
    return choice(m,r,name,value,kind,epoch,version);
}
PPRegion *pp_immutable_arm(PPIndex *m,PPRegion *r,V *v,int yes,Str name,Str value) {
    Choice *test=predicate(m,r,v,control_key(m->d,name),value,0,0);
    return arm(m,r,test,yes!=svrf_boolean(IfDef_negated(v)));
}
static int consistent_choices(const Region *x,const Region *y) {
    const Choice *p=x->condition,*q=y->condition;
    if (p->epoch!=q->epoch) return 0;
    if (!equal(p->name,q->name)) return 1;
    int forward=consequence(p,x->arm,q),back=consequence(q,y->arm,p);
    if (p->version!=q->version || (forward>=0 && forward!=y->arm) || (back>=0 && back!=x->arm)) return 0;
    return forward>=0 || back>=0 || (p->kind==2 && q->kind==2 && !x->arm && !y->arm);
}
int pp_witnessed(const Region *query,const Region *owner) {
    for (const Region *x=query;x->parent;x=x->parent) {
        if (known(owner,x->condition)==x->arm) continue;
        for (const Region *y=owner;y->parent;y=y->parent) if (!consistent_choices(x,y)) return 0;
        for (const Region *y=x->parent;y->parent;y=y->parent)
            if (known(owner,y->condition)!=y->arm && !consistent_choices(x,y)) return 0;
    }
    return 1;
}

int pp_guaranteed(const Region *owner,const Region *query) {
    for (;owner->parent;owner=owner->parent) if (known(query,owner->condition)!=owner->arm) return 0;
    return 1;
}
void pp_split_query(Region *query,const Region *owner,Region arms[2]) {
    /* Choose the outermost undecided predicate; never extend the stored index. */
    Choice *test=NULL;
    for (;owner->parent;owner=owner->parent)
        if (known(query,owner->condition)<0) test=owner->condition;
    split_test(query,test,arms);
}
void pp_partition(PPIndex *m,Region *query,Region *owner,Region *parts[2]) {
    Region tmp[2]; pp_split_query(query,owner,tmp); Choice *c=tmp[0].condition;
    c=reparent(m,query,c);
    parts[0]=arm(m,query,c,0); parts[1]=arm(m,query,c,1);
}
static Entry *entry(PPIndex *m,V *v,int create) {
    size_t h=(size_t)((uintptr_t)v>>4),b;
    if (!m->capacity && !create) return NULL;
    if (create && m->headers>=m->capacity) {
        size_t cap=m->capacity ? doubled(m->d,m->capacity,sizeof(Entry *)) : 64;
        Entry **t=alloc_array(m->d,cap,sizeof(*t)); memset(t,0,cap*sizeof(*t));
        for (size_t i=0;i<m->capacity;i++) for (Entry *p=m->entries[i];p;) {
            Entry *next=p->next; b=((uintptr_t)p->header>>4)&(cap-1);
            p->next=t[b]; t[b]=p; p=next;
        }
        m->entries=t; m->capacity=cap;
    }
    b=h&(m->capacity-1);
    for (Entry *p=m->entries[b];p;p=p->next) if (p->header==v) return p;
    if (!create) return NULL;
    Entry *p=alloc_mem(m->d,sizeof(*p)); *p=(Entry){m->entries[b],v,NULL,NULL}; m->entries[b]=p; m->headers++; return p;
}
static Choice *occurrence(PPIndex *m,Region *parent,V *v) {
    Entry *e=entry(m,v,0);
    if (!e) return NULL;
    if (e->test->owner!=parent) for (Repeat *a=e->others;a;a=a->next) if (a->test->owner==parent) return a->test;
    return e->test;
}
/* The topology pass borrows the index across a scratch-arena reset. Looking
   up an actual source arm must never allocate or extend that persistent tree. */
Region *pp_source_arm(PPIndex *m,Region *parent,V *v,int yes) {
    Choice *p=occurrence(m,parent,v);
    if (!p || p->owner!=parent) return NULL;
    int on=yes!=svrf_boolean(IfDef_negated(v)),value=known(parent,p);
    return value<0 ? p->arms[on] : value==on ? parent : NULL;
}
Region *pp_arm(PPIndex *m,Region *parent,V *v,int yes) {
    Choice *p=occurrence(m,parent,v);
    if (!p) { /* Unindexed conditions in embedded expressions remain occurrence-local. */
        p=choice(m,parent,lit(""),lit(""),5,SIZE_MAX,(size_t)(uintptr_t)v);
    } else if (p->owner!=parent) p=reparent(m,parent,p);
    return arm(m,parent,p,yes!=svrf_boolean(IfDef_negated(v)));
}
typedef struct Change { struct Change *next; Choice *key; size_t old; } Change;
typedef struct {
    size_t epoch,domain,depth;
    Change *log,*writes;
    V *params,*calls;
    int opaque;
} State;
typedef struct MacroEffect {
    struct MacroEffect *next,*applied;
    Str name;
    Region *owner;
    size_t arity,visit;
    int active;
    State *body;
} MacroEffect;
typedef struct { MacroEffect **slots; size_t capacity,count,visit; } MacroIndex;

static void record_macro(Doc *d,MacroIndex *index,V *v,Region *r,State *body) {
    if (index->count==index->capacity) {
        size_t cap=index->capacity ? doubled(d,index->capacity,sizeof(MacroEffect *)) : 32;
        MacroEffect **slots=alloc_array(d,cap,sizeof(*slots));
        memset(slots,0,cap*sizeof(*slots));
        for (size_t i=0;i<index->capacity;i++) for (MacroEffect *p=index->slots[i];p;) {
            MacroEffect *next=p->next;
            size_t b=str_hash(p->name)%cap;
            p->next=slots[b]; slots[b]=p; p=next;
        }
        index->slots=slots;
        index->capacity=cap;
    }
    Str name=upper(d,svrf_text(DMacro_name(v)));
    size_t b=str_hash(name)%index->capacity;
    MacroEffect *e=alloc_mem(d,sizeof(*e));
    body->params=DMacro_params(v);
    *e=(MacroEffect){.next=index->slots[b],.name=name,.owner=r,.arity=svrf_count(body->params),.body=body};
    index->slots[b]=e;
    index->count++;
}

typedef struct { Change *mark,*changed; } Fork;
typedef struct Frame { struct Frame *back; V *list; size_t i; Region *region; State *state; int barrier; Fork *fork; } Frame;
static void change(PPIndex *m,State *s,Choice *key) {
    if (s->params && key && !key->version) {
        Change *item=alloc_mem(m->d,sizeof(*item));
        *item=(Change){s->writes,key,0}; s->writes=item;
    }
    size_t *value=key ? &key->version : &s->epoch;
    if (s->depth) {
        Change *c=alloc_mem(m->d,sizeof(*c)); *c=(Change){s->log,key,*value}; s->log=c;
    }
    *value=++m->serial;
}
static void assign_control(PPIndex *m,State *s,Region *owner,Str name,V *node) {
    Choice *key=binding(m,control_key(m->d,name),s->domain);
    change(m,s,key);
    if (!s->domain && name.size && !equals(name,"$")) {
        Fact *fact=alloc_mem(m->d,sizeof(*fact));
        *fact=(Fact){owner->parent ? key->fact : NULL,{NULL,owner},node,s->epoch,key->version};
        key->fact=fact;
    }
}
static int assigned_truth(PPIndex *m,Choice *test,V *node) {
    if (!node) return -1; /* A macro may change this name. */
    if (is_node(node,N_Directive)) return 0; /* #UNDEFINE */
    if (test->kind==1) return 1;
    V *assigned=Define_value(node);
    if (!assigned) return 0;
    if (test->kind!=2) return -1;
    Choice *value=predicate(m,m->root,node,test->name,svrf_text(assigned),0,0);
    return value->kind==2 ? equal(value->value,test->value) : -1;
}
static int last_truth(PPIndex *m,Choice *test,Fact *fact,Region *query) {
    Path *covered=NULL;
    int result=-1;
    /* Walk newest first. Only assignments not shadowed on every relevant
       path need to agree. Reuse each fact's path for this query only. */
    for (;fact;fact=fact->next) {
        Region *owner=fact->path.region;
        if (fact->epoch!=test->epoch || !pp_compatible(owner,query)) continue;
        int truth=assigned_truth(m,test,fact->node);
        if (truth<0 || (result>=0 && result!=truth)) {
            if (covered && pp_coverage_within(m,covered,query,owner)==2) continue;
            return -1;
        }
        result=truth;
        if (pp_guaranteed(owner,query)) break;
        fact->path.next=covered;
        covered=&fact->path;
    }
    return fact || pp_coverage(m,covered,query)==2 ? result : -1;
}
static Choice *conditional_binding(PPIndex *m,Choice *test,Fact *fact) {
    Region *owner=fact->path.region;
    /* A restored version cannot inherit a newer write from its sibling. */
    if (test->binding || fact->epoch!=test->epoch || fact->serial>test->version || !owner->parent)
        return test;
    Conditional link={owner->condition,{-1,-1}};
    if (owner->parent->parent) {
        /* Nested writes require a proof outside their original context.
           Try two independent splits, never a recursive decision tree. */
        unsigned count=0;
        for (Fact *f=fact;f;f=f->next)
            if (++count>8 || f->path.region->depth>2) return test;
        if (count<2) return test;
        for (Region *r=owner;r->parent;r=r->parent) {
            Region arms[2];
            link.control=r->condition;
            split_test(m->root,link.control,arms);
            for (int i=0;i<2;i++) link.result[i]=last_truth(m,test,fact,arms+i);
            if (link.result[0]!=link.result[1]) break;
        }
    } else {
        link.result[owner->arm]=assigned_truth(m,test,fact->node);
        Fact *prior=fact->next;
        if (prior && prior->epoch==test->epoch &&
            (prior->path.region==owner->opposite || !prior->path.region->parent))
            link.result[!owner->arm]=assigned_truth(m,test,prior->node);
    }
    if (link.result[0]!=link.result[1]) {
        test->binding=alloc_mem(m->d,sizeof(*test->binding));
        *test->binding=link;
    }
    return test;
}
static Choice *bound_test(PPIndex *m,Choice *test,Fact *fact) {
    if (!fact || equals(test->name,"CALIBRE_VERSION")) return test;
    Region *query=test->owner;
    int result=last_truth(m,test,fact,query);
    if (result<0) return conditional_binding(m,test,fact);
    /* Keep the implication available to uses guarded by the same test.
       It is not an additional restriction on declarations in this region. */
    if (query->parent && fact->path.region->parent && known(query,test)<0) {
        Proof *proof=alloc_mem(m->d,sizeof(*proof));
        *proof=(Proof){query->implied,test,result};
        query->implied=proof;
    }
    /* Preserve the occurrence for later arm lookups, without splitting its region. */
    return choice(m,test->owner,test->name,test->value,result ? 7u : 6u,test->epoch,test->version);
}
static void invalidate(PPIndex *m,State *s) {
    s->opaque=1;
    change(m,s,NULL);
}
static int parameter(Doc *d,State *s,Str name) {
    name=upper(d,name);
    for (size_t i=0;i<svrf_count(s->params);i++)
        if (equal(name,upper(d,svrf_text(svrf_at(s->params,i))))) return 1;
    return 0;
}
typedef struct CallFrame {
    struct CallFrame *next;
    V *call;
    MacroEffect *finish;
} CallFrame;

/* Resolve nested calls against the definitions visible at invocation. Mark a
   callee active until its children finish; a back edge has unknown effects. */
static int macro_effects(PPIndex *m,MacroIndex *index,V *root,Region *r,MacroEffect **applied) {
    if (!index->count) return 0;
    size_t visit=++index->visit;
    CallFrame first={NULL,root,NULL},*work=&first;
    while (work) {
        CallFrame *frame=work;
        work=frame->next;
        if (frame->finish) { frame->finish->active=0; continue; }
        V *call=frame->call;
        Str name=upper(m->d,svrf_text(MacroCall_name(call)));
        size_t b=str_hash(name)%index->capacity;
        Path *owners=NULL;
        int done=0;
        for (MacroEffect *e=index->slots[b];e;e=e->next) {
            if (!equal(e->name,name) || !pp_compatible(e->owner,r)) continue;
            State *body=e->body;
            if (body->opaque || e->arity!=svrf_count(MacroCall_arguments(call))) return 0;
            if (e->visit==visit) {
                if (e->active) return 0;
                done=1; break;
            }
            if (!owners) {
                e->active=1;
                *frame=(CallFrame){work,NULL,e}; work=frame;
            }
            e->visit=visit;
            pp_remember(m,&owners,e->owner);
            for (Change *w=body->writes;w;w=w->next) {
                Str id=w->key->name;
                while (id.size && *id.data=='$') id=sub(id,1,id.size);
                if (parameter(m->d,body,id)) return 0;
            }
            if (body->writes) { e->applied=*applied; *applied=e; }
            for (size_t i=0;i<svrf_count(body->calls);i++) {
                V *nested=(V *)svrf_at(body->calls,i);
                CallFrame *next=alloc_mem(m->d,sizeof(*next));
                *next=(CallFrame){work,nested,NULL}; work=next;
            }
        }
        if (!done && (!owners || pp_coverage(m,owners,r)!=2)) return 0;
    }
    return 1;
}
static void apply_macro(PPIndex *m,MacroIndex *index,State *s,V *call,Region *r) {
    MacroEffect *effects=NULL;
    Mark scratch=arena_mark(m->d);
    int resolved=macro_effects(m,index,call,r,&effects);
    arena_reset(m->d,scratch);
    if (!resolved) { invalidate(m,s); return; }
    for (MacroEffect *e=effects;e;e=e->applied)
        for (Change *w=e->body->writes;w;w=w->next)
            assign_control(m,s,r,w->key->name,NULL);
}
static void boundary(PPIndex *m,Frame **stack,State *s,Fork *fork,int finish) {
    Frame *f=alloc_mem(m->d,sizeof(*f)); *f=(Frame){*stack,NULL,0,NULL,s,finish,fork}; *stack=f;
}
static void rewind_arm(PPIndex *m,State *s,Fork *fork,int finish) {
    while (s->log!=fork->mark) {
        Change *c=s->log; s->log=c->next;
        if (c->key) c->key->version=c->old;
        else s->epoch=c->old;
        c->next=fork->changed; fork->changed=c;
    }
    if (finish) {
        size_t stamp=++m->serial; int unknown=0; s->depth--;
        for (Change *c=fork->changed;c;c=c->next) {
            if (c->key) {
                if (c->key->stamp==stamp) continue;
                c->key->stamp=stamp;
            } else if (unknown) continue;
            else unknown=1;
            change(m,s,c->key);
        }
    }
}
static void push(PPIndex *m,Frame **stack,V *body,Region *r,State *state,int barrier) {
    if (body && svrf_count(body) && r) {
        Frame *f=alloc_mem(m->d,sizeof(*f)); *f=(Frame){*stack,body,0,r,state,barrier,NULL}; *stack=f;
    }
}
static int composite(const V *v) {
    if (svrf_typeof(v)!=SVRF_NODE) return 0;
    switch (((const Node *)v)->kind) {
    case N_MacroCall: case N_MacroNumericArgument:
    case N_DRCOp: case N_BinaryOp: case N_UnaryOp: case N_ConstrainedExpr: case N_BracketExpr: case N_FuncCall: case N_EdgeDirectedLayer: case N_SizeRestriction:
    case N_Constraint: case N_VoltageOption: case N_VoltageLayer: case N_VoltageParameters: case N_GeometryOption:
    case N_DfmPropertyDefinition: case N_DfmSelectClause: case N_DfmFormulaChoice: case N_AnalyzeFormula: return 1;
    default: return 0;
    }
}
static void field_arm(PPIndex *m,PPFieldFrame **stack,V *items,PPRegion *owner) {
    if (!owner || !svrf_count(items)) return;
    PPFieldFrame *f=alloc_mem(m->d,sizeof(*f));
    *f=(PPFieldFrame){*stack,items,0,owner}; *stack=f;
}
V *pp_next_field(PPIndex *m,PPFieldFrame **stack,PPRegion **owner) {
    while (*stack) {
        PPFieldFrame *f=*stack;
        if (f->i>=svrf_count(f->items)) { *stack=f->parent; continue; }
        V *v=(V *)svrf_at(f->items,f->i++);
        if (is_node(v,N_IfDef) || is_node(v,N_IfDefExp)) {
            field_arm(m,stack,IfDef_else_body(v),pp_arm(m,f->region,v,0));
            field_arm(m,stack,IfDef_then_body(v),pp_arm(m,f->region,v,1));
        } else { *owner=f->region; return v; }
    }
    return NULL;
}
static V *operation_controls(Doc *d,List *work,V *root) {
    /* Calls in expressions share the standalone effect analysis, including arguments. */
    V *found=NULL;
    add(d,(V *)work,root);
    while (work->n) {
        V *v=work->items[--work->n];
        if (is_node(v,N_DfmFormulaChoice) || is_node(v,N_MacroCall)) {
            if (!found) found=list(d);
            add(d,found,v); continue;
        }
        Str op=is_node(v,N_DRCOp) ? svrf_text(DRCOp_op(v)) : (Str){0};
        if (equals(op,"DFM RDB") || equals(op,"DFM RDB GDS") || equals(op,"DFM RDB OASIS")) {
            V *dest=(V *)svrf_at(DRCOp_modifiers(v),0),*rows=DRCOp_operands(v);
            if (is_node(dest,N_RdbLayoutChoice)) {
                if (!found) found=list(d);
                add(d,found,RdbLayoutChoice_selector(dest));
            }
            for (size_t i=0;i<svrf_count(rows);i++) {
                V *row=(V *)svrf_at(rows,i);
                if (!is_node(row,N_IfDef) && !is_node(row,N_IfDefExp)) continue;
                if (!found) found=list(d);
                add(d,found,row);
            }
        }
        if (voltage_variant(op) || equals(op,"DFM MEASURE") || equals(op,"TDDRC") ||
            equals(op,"OFFGRID DIRECTIONAL") || is_node(v,N_GeometryOption)) {
            V *ms=is_node(v,N_GeometryOption) ? GeometryOption_arguments(v) : DRCOp_modifiers(v);
            for (size_t i=0;i<svrf_count(ms);i++) {
                V *m=(V *)svrf_at(ms,i);
                if (is_node(m,N_IfDef)||is_node(m,N_IfDefExp)) {
                    if (!found) found=list(d);
                    add(d,found,m);
                }
            }
        }
        int array=v->type==SVRF_ARRAY;
        size_t n=array ? ((List *)v)->n : field_counts[((Node *)v)->kind];
        V **items=array ? ((List *)v)->items : ((Node *)v)->fields;
        while (n) {
            V *item=items[--n];
            if (composite(item) || (svrf_typeof(item)==SVRF_ARRAY && ((List *)item)->n)) add(d,(V *)work,item);
        }
    }
    return found;
}
PPIndex *pp_build(Doc *d,V *body) {
    PPIndex *m=alloc_mem(d,sizeof(*m)); State base={0}; Frame *stack=NULL;
    MacroIndex macros={0};
    *m=(PPIndex){0}; m->d=d; m->root=region(m,NULL,NULL,0);
    List *expressions=(List *)list(d);
    push(m,&stack,body,m->root,&base,0);
    while (stack) {
        Frame *f=stack; State *st=f->state; Region *r=f->region;
        if (f->fork) { rewind_arm(m,st,f->fork,f->barrier); stack=f->back; continue; }
        if (f->i==svrf_count(f->list)) {
            if (f->barrier) change(m,st,NULL);
            stack=f->back; continue;
        }
        V *v=(V *)svrf_at(f->list,f->i++);
        if (is_control(v)) {
            Str name=control_key(d,svrf_text(IfDef_name(v))),value=svrf_text(IfDef_value(v));
            Choice *key=binding(m,name,st->domain);
            Choice *p=bound_test(m,predicate(m,r,v,name,value,st->epoch,key->version),key->fact);
            int neg=svrf_boolean(IfDef_negated(v));
            Region *yes=arm(m,r,p,!neg),*no=arm(m,r,p,neg);
            Entry *e=entry(m,v,1);
            if (!e->test) e->test=p;
            else if (e->test!=p) { Repeat *a=alloc_mem(d,sizeof(*a)); *a=(Repeat){e->others,p}; e->others=a; }
            Fork *fork=NULL;
            if (is_node(v,N_GridDirectionChoice)) push(m,&stack,GridDirectionChoice_rows(v),r,st,0);
            if (yes && no) {
                fork=alloc_mem(d,sizeof(*fork)); *fork=(Fork){st->log,NULL}; st->depth++;
                boundary(m,&stack,st,fork,1);
            }
            push(m,&stack,IfDef_else_body(v),no,st,0);
            if (fork) boundary(m,&stack,st,fork,0);
            push(m,&stack,IfDef_then_body(v),yes,st,0);
        } else if (is_node(v,N_EncryptedBlock)||is_node(v,N_TvfScript)) {
            int unknown=!readable_payload(v);
            if (unknown) invalidate(m,st);
            push(m,&stack,payload_body(v),r,st,unknown);
        } else if (is_node(v,N_MacroCall)) {
            V *args=MacroCall_arguments(v);
            for (size_t i=0;i<svrf_count(args);i++) {
                if (!composite(svrf_at(args,i))) continue;
                push(m,&stack,operation_controls(d,expressions,args),r,st,0);
                break;
            }
            if (st==&base) apply_macro(m,&macros,st,v,r);
            else {
                if (parameter(d,st,svrf_text(MacroCall_name(v)))) st->opaque=1;
                if (!st->calls) st->calls=list(d);
                add(d,st->calls,v);
                change(m,st,NULL);
            }
        } else if (is_node(v,N_Include)||is_node(v,N_ErrorNode)) invalidate(m,st);
        else if (is_node(v,N_Define)) assign_control(m,st,r,svrf_text(Define_name(v)),v);
        else if (is_node(v,N_Directive)) {
            V *kw=Directive_keywords(v),*args=Directive_arguments(v); Str first=svrf_text(svrf_at(kw,0));
            if (svrf_count(kw)==1 && equals(first,"#UNDEFINE") && svrf_count(args)==1)
                assign_control(m,st,r,svrf_text(svrf_at(args,0)),v);
            if (equals(first,"#PRAGMA") && equals(svrf_text(svrf_at(kw,1)),"ENV")) invalidate(m,st);
            if (equals(first,"MASK") && result_control(v)==RC_SVDB) push(m,&stack,args,r,st,0);
        } else if (is_node(v,N_DMacro)||is_node(v,N_LocalSvrf)) {
            State *sub=alloc_mem(d,sizeof(*sub)); *sub=(State){0}; sub->epoch=sub->domain=++m->serial;
            int macro=is_node(v,N_DMacro);
            if (macro) {
                if (st==&base) record_macro(d,&macros,v,r,sub);
                else st->opaque=1;
            }
            push(m,&stack,macro ? DMacro_body(v) : LocalSvrf_body(v),r,sub,0);
        } else if (is_node(v,N_Device)) {
            push(m,&stack,get(get(v,"annotation_program"),"body"),r,st,0);
            push(m,&stack,get(get(v,"property_specification"),"body"),r,st,0);
        } else if (is_node(v,N_RuleCheckBlock)||is_node(v,N_PropertyBlock)||is_node(v,N_DfmSpec)||is_node(v,N_PercLoad))
            push(m,&stack,get(v,"body"),r,st,0);
        else if (is_node(v,N_LayerAssignment)||composite(v)) {
            V *expr=is_node(v,N_LayerAssignment) ? LayerAssignment_expression(v) : v;
            if (composite(expr)) push(m,&stack,operation_controls(d,expressions,expr),r,st,0);
        } else if (is_node(v,N_IfExpr)) {
            V *arms=IfExpr_elseifs(v);
            push(m,&stack,IfExpr_else_body(v),r,st,0);
            for (size_t i=svrf_count(arms);i;i--) push(m,&stack,(V *)svrf_at(svrf_at(arms,i-1),1),r,st,0);
            push(m,&stack,IfExpr_then_body(v),r,st,0);
        }
    }
    m->source=body;
    m->source_regions=m->count;
    return m;
}
