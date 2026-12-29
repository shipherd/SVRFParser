#include "connectivity.h"
#include "macro_layers.h"

/* Only derivations reachable from extraction inputs are compiled. Geometry
   cycles use iterative graph walks; only bounded Boolean refinements recurse. */
typedef struct DerivedName Name;
typedef struct Edge { struct Edge *next; Name *to; } Edge;
typedef struct DerivationDef {
    struct DerivationDef *next; PPRegion *region; V *expr; Edge *refs; int direct;
    LayerFrame *frame;
} Def;
typedef struct Group { struct Group *next; Def *effect; PPPath *owners; size_t count; } Group;
struct DerivedName {
    Def *defs,*tail,*last_ref; Group *groups; Edge *users,*stable;
    Name *all,*work; size_t seen,member; int queued,may,always;
    PPPath *original,*derived; PPRegion *last_region; int last_status;
};
typedef struct Use { struct Use *next; Name *name; const V *site; PPRegion *region; int attach; } Use;
struct Derivations {
    Doc *d; PPIndex *guards; ConnectLayers *keys; Name *all; Use *uses,*tail;
    V *stack; size_t serial; int device;
    PPPath *enabled,*outside,*uncertain,*unknown,*opaque; int closed;
};

Derivations *derivations_new(Doc *d,PPIndex *guards,ConnectLayers *keys,int device) {
    Derivations *s=alloc_mem(d,sizeof(*s)); *s=(Derivations){0};
    s->device=device;
    s->d=d; s->guards=guards; s->keys=keys; s->stack=list(d); return s;
}
static Name *new_name(Derivations *s) {
    Name *p=alloc_mem(s->d,sizeof(*p)); *p=(Name){0};
    p->all=s->all; s->all=p; return p;
}
static Name *name_of(Derivations *s,const V *v,int input,int create) {
    SetSymbol *symbol=connect_layers_set_key(s->keys,v,input);
    if (!symbol || symbol->number) return NULL;
    if (!symbol->derivation && create) symbol->derivation=new_name(s);
    return symbol->derivation;
}
static void define(Derivations *s,Name *p,V *expr,PPRegion *region,LayerFrame *frame) {
    if (!p) return;
    Def *d=alloc_mem(s->d,sizeof(*d)); *d=(Def){.region=region,.expr=expr,.frame=frame};
    if (p->tail) p->tail->next=d; else p->defs=d;
    p->tail=d;
    pp_remember(s->guards,d->expr ? &p->derived : &p->original,region);
}
void derivations_define(Derivations *s,V *v,PPRegion *region) {
    define(s,name_of(s,get(v,"name"),0,1),get(v,"expression"),region,NULL);
}
void derivations_project(Derivations *s,LayerPlan *macros) {
    for (LayerOutput *out=layer_projections(macros);out;out=out->next) {
        if (out->instance.scope) continue;
        LayerBinding target=out->target;
        Name *name;
        if (target.local) {
            Name **slot=layer_derivation(target,s->device);
            if (!slot) continue;
            if (!*slot) *slot=new_name(s);
            name=*slot;
        } else name=name_of(s,strv(s->d,target.name),0,1);
        define(s,name,out->expression,out->instance.region,out->instance.frame);
    }
}
static void use(Derivations *s,const V *site,PPRegion *region,int attach) {
    Name *p=name_of(s,site,1,1);
    if (!p) return;
    Use *u=alloc_mem(s->d,sizeof(*u)); *u=(Use){NULL,p,site,region,attach};
    if (s->tail) s->tail->next=u; else s->uses=u;
    s->tail=u;
}
void derivations_use(Derivations *s,V *v,PPRegion *region) {
    if (is_node(v,N_Attach)) use(s,get(v,"layer"),region,1);
    else if (is_node(v,N_Device)) {
        V *pins=get(v,"pins"),*aux=get(v,"aux_layers");
        use(s,get(v,"seed_layer"),region,0);
        for (size_t i=0;i<svrf_count(pins);i++) use(s,svrf_at(svrf_at(pins,i),0),region,0);
        for (size_t i=0;i<svrf_count(aux);i++) use(s,svrf_at(aux,i),region,0);
    }
    else {
        V *args=get(v,"layers");
        for (size_t i=0;i<svrf_count(args);i++) use(s,svrf_at(args,i),region,0);
        if (get(v,"via_layer")) use(s,get(v,"via_layer"),region,0);
    }
}
static void edge(Derivations *s,Edge **list,Name *p) {
    Edge *e=alloc_mem(s->d,sizeof(*e)); *e=(Edge){*list,p}; *list=e;
}
static void reference(Derivations *s,Def *d,const V *v,int quoted) {
    Name *p;
    if (d->frame) {
        LayerBinding binding=layer_binding(d->frame,upper(s->d,svrf_text(v)),quoted);
        if (!binding.name.size) return;
        Name **slot=binding.local ? layer_derivation(binding,s->device) : NULL;
        p=slot ? *slot : name_of(s,strv(s->d,binding.name),0,0);
    } else p=name_of(s,v,0,0);
    if (p && p->derived && p->last_ref!=d) { p->last_ref=d; edge(s,&d->refs,p); }
}
static int word(const V *v,const char *w) {
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted && equals(svrf_text(v),w);
}
static void compile(Derivations *s,Def *d) {
    List *stack=(List *)s->stack; stack->n=0;
    if (svrf_typeof(d->expr)==SVRF_ARRAY) {
        for (size_t i=0;i<svrf_count(d->expr);i++) add(s->d,s->stack,(V *)svrf_at(d->expr,i));
    } else if (d->expr) add(s->d,s->stack,d->expr);
    while (stack->n) {
        V *n=stack->items[--stack->n],*cs=NULL,*ms=NULL;
        Str op=svrf_text(get(n,"op"));
        if (is_node(n,N_VoltageLayer) || is_node(n,N_EdgeDirectedLayer) || is_node(n,N_SizeRestriction)) {
            add(s->d,s->stack,get(n,"layer")); continue;
        }
        if (is_node(n,N_IfDef)||is_node(n,N_IfDefExp)) {
            /* An embedded choice is an unnamed layer with guarded definitions. */
            Name *choice=new_name(s);
            for (int yes=0;yes<2;yes++) {
                V *rows=get(n,yes ? "then_body" : "else_body");
                if (!svrf_count(rows)) continue;
                PPRegion *r=pp_source_arm(s->guards,d->region,n,yes);
                if (!r) continue;
                Def *arm=alloc_mem(s->d,sizeof(*arm));
                *arm=(Def){.next=choice->defs,.region=r,.expr=rows,.frame=d->frame}; choice->defs=arm;
            }
            if (choice->defs) edge(s,&d->refs,choice);
            continue;
        }
        if (is_node(n,N_VoltageParameters)) { add(s->d,s->stack,get(n,"net_layer")); continue; }
        if (is_node(n,N_VoltageOption)) {
            V *a=get(n,"arguments");
            if (voltage_option_role(svrf_text(get(n,"kind")))==LAYER)
                for (size_t i=0;i<svrf_count(a);i++) add(s->d,s->stack,(V *)svrf_at(a,i));
            continue;
        }
        if (is_node(n,N_LayerRef) || is_node(n,N_StringLiteral)) {
            reference(s,d,get(n,is_node(n,N_LayerRef) ? "name" : "value"),is_node(n,N_StringLiteral)); continue;
        }
        if (is_node(n,N_ConstrainedExpr)) {
            V *child=get(n,"expr"); op=svrf_text(get(child,"op"));
            cs=get(n,"constraints"); ms=get(n,"modifiers"); add(s->d,s->stack,child);
        } else if (is_node(n,N_DRCOp)) {
            V *args=get(n,"operands"); size_t count=svrf_count(args);
            const Contract *ct=operation_contract(op);
            cs=get(n,"constraints"); ms=get(n,"modifiers");
            for (size_t i=0;i<count;i++) if (layer_operand(ct,i,count)) add(s->d,s->stack,(V *)svrf_at(args,i));
            if (voltage_variant(op))
                for (size_t i=0;i<svrf_count(ms);i++) add(s->d,s->stack,(V *)svrf_at(ms,i));
            if (equals(op,"SIZE"))
                for (size_t i=0;i<svrf_count(ms);i++) if (is_node(svrf_at(ms,i),N_SizeRestriction))
                    add(s->d,s->stack,(V *)svrf_at(ms,i));
        } else if ((is_node(n,N_BinaryOp)||is_node(n,N_UnaryOp)) && op.size && alpha_((unsigned char)op.data[0])) {
            if (is_node(n,N_UnaryOp)) add(s->d,s->stack,get(n,"operand"));
            else { add(s->d,s->stack,get(n,"left")); add(s->d,s->stack,get(n,"right")); }
        } else continue;
        ConnectivityDependency kind=connectivity_dependency(op);
        if (s->device ? equals(op,"DEVICE LAYER") : kind==CD_ALWAYS) { d->direct=1; return; }
        if (kind==CD_CRITICAL_AREA) {
            int nodal=0,polygonal=0;
            for (size_t i=0;i<svrf_count(ms);i++) {
                const V *m=svrf_at(ms,i); Str key=svrf_text(svrf_field(m,"kind"));
                nodal|=equals(key,"SHORT"); polygonal|=equals(key,"POLYGONAL");
                if (equals(key,"OPENVIA") || equals(key,"EXCLUDE EDGE")) {
                    const V *args=svrf_field(m,"arguments");
                    for (size_t j=0;j<svrf_count(args);j++) add(s->d,s->stack,(V *)svrf_at(args,j));
                }
            }
            if (!s->device && nodal && !polygonal) { d->direct=1; return; }
        }
        if (s->device) kind=CD_NONE;
        for (size_t i=0;i<svrf_count(ms);i++) {
            const V *m=svrf_at(ms,i);
            if (kind==CD_FILTER && is_node(m,N_GeometryOption) &&
                (equals(svrf_text(svrf_field(m,"kind")),"CONNECTED") || equals(svrf_text(svrf_field(m,"kind")),"NOT CONNECTED"))) {
                d->direct=1; return;
            }
            if (is_node(m,N_GeometryOption) && (equals(svrf_text(svrf_field(m,"kind")),"INSIDE OF LAYER") ||
                                               equals(svrf_text(svrf_field(m,"kind")),"BLOCKOUT") ||
                                               equals(svrf_text(svrf_field(m,"kind")),"LOCATE")))
                add(s->d,s->stack,(V *)svrf_at(svrf_field(m,"arguments"),0));
            if (is_node(m,N_GeometryOption) && equals(svrf_text(svrf_field(m,"kind")),"ANCHOR_EDGES"))
                for (size_t j=0;j<2;j++) add(s->d,s->stack,(V *)svrf_at(svrf_field(m,"arguments"),j));
            if (is_node(m,N_GeometryOption) && equals(svrf_text(svrf_field(m,"kind")),"BLOCK"))
                add(s->d,s->stack,(V *)svrf_at(svrf_field(m,"arguments"),1));
            if (kind==CD_BY_NET && svrf_count(cs) && svrf_typeof(m)==SVRF_ARRAY &&
                word(svrf_at(m,0),"BY") && is_node(svrf_at(m,1),N_LayerRef) &&
                equals(svrf_text(svrf_field(svrf_at(m,1),"name")),"NET")) { d->direct=1; return; }
            if (word(m,"INSIDE") && word(svrf_at(ms,i+1),"OF") && word(svrf_at(ms,i+2),"LAYER") && i+3<svrf_count(ms)) {
                const V *v=svrf_at(ms,i+=3);
                if (svrf_typeof(v)==SVRF_STRING) {
                    Str id=svrf_text(v); size_t start=i;
                    while ((word(svrf_at(ms,i+1),":") || word(svrf_at(ms,i+1),"::")) && svrf_typeof(svrf_at(ms,i+2))==SVRF_STRING) {
                        id=join(s->d,join(s->d,id,svrf_text(svrf_at(ms,i+1))),svrf_text(svrf_at(ms,i+2))); i+=2;
                    }
                    reference(s,d,start==i ? v : strv(s->d,id),start==i && ((const Atom *)v)->quoted);
                }
            } else if (kind==CD_FILTER && (word(m,"CONNECTED")||word(m,"NOT CONNECTED"))) { d->direct=1; return; }
        }
    }
}
static void push(Name **work,Name *p) { p->work=*work; *work=p; }
static Name *pop(Name **work) { Name *p=*work; *work=p->work; return p; }
static void flood(Name *work,int stable) {
    while (work) {
        Name *n=pop(&work);
        for (Edge *e=stable ? n->stable : n->users;e;e=e->next) {
            Name *p=e->to; int *seen=stable ? &p->always : &p->may;
            if (!*seen) { *seen=1; push(&work,p); }
        }
    }
}
static void group(Derivations *s,Name *n,Def *d) {
    size_t count=0,stamp=++s->serial;
    if (!d->direct) for (Edge *e=d->refs;e;e=e->next) if (e->to->may) { e->to->member=stamp; count++; }
    Group *g=n->groups;
    for (;g;g=g->next) {
        if (g->effect->direct!=d->direct || g->count!=count) continue;
        Edge *e=d->direct ? NULL : g->effect->refs;
        while (e && (!e->to->may || e->to->member==stamp)) e=e->next;
        if (!e) break;
    }
    if (!g) { g=alloc_mem(s->d,sizeof(*g)); *g=(Group){n->groups,d,NULL,count}; n->groups=g; }
    pp_remember(s->guards,&g->owners,d->region);
}
static void prepare(Derivations *s) {
    Name *work=NULL;
    for (Use *u=s->uses;u;u=u->next) if (!u->attach && u->name->derived && !u->name->queued) {
        u->name->queued=1; push(&work,u->name);
    }
    while (work) {
        Name *n=pop(&work);
        for (Def *d=n->defs;d;d=d->next) {
            compile(s,d);
            if (d->direct) n->may=1;
            else for (Edge *e=d->refs;e;e=e->next) {
                Name *p=e->to; edge(s,&p->users,n);
                if (!p->queued) { p->queued=1; push(&work,p); }
            }
        }
    }
    for (Name *n=s->all;n;n=n->all) if (n->may) push(&work,n);
    flood(work,0); work=NULL;
    for (Name *n=s->all;n;n=n->all) if (n->may) {
        for (Def *d=n->defs;d;d=d->next) group(s,n,d);
        Group *g=n->groups;
        if (!g->next && pp_coverage(s->guards,g->owners,pp_root(s->guards))==2) {
            if (g->effect->direct) { n->always=1; push(&work,n); }
            else for (Edge *e=g->effect->refs;e;e=e->next) if (e->to->may) edge(s,&e->to->stable,n);
        }
    }
    flood(work,1);
}
static PPRegion *undecided(PPPath *owners,PPRegion *query) {
    for (PPPath *p=owners;p;p=p->next) if (pp_compatible(p->region,query) && !pp_guaranteed(p->region,query)) return p->region;
    return NULL;
}
static int trace(Derivations *s,Name *key,PPRegion *r,PPRegion **pivot) {
    size_t stamp=++s->serial; Name *work=NULL;
    key->seen=stamp; push(&work,key);
    while (work) {
        Name *n=pop(&work);
        if (n->always) return 1;
        Group *one=NULL; size_t count=0; int state=0,possible=0; PPRegion *candidate=NULL;
        for (Group *g=n->groups;g;g=g->next) {
            int cov=pp_coverage(s->guards,g->owners,r);
            if (!cov) continue;
            one=g; count++; state=cov;
            if (g->effect->direct || g->count) possible=1;
            if (cov==1 && !candidate && !*pivot) candidate=undecided(g->owners,r);
        }
        if (count==1 && state==2) {
            if (one->effect->direct) return 1;
            for (Edge *e=one->effect->refs;e;e=e->next) if (e->to->may && e->to->seen!=stamp) {
                e->to->seen=stamp; push(&work,e->to);
            }
        } else if (possible && !*pivot) *pivot=candidate;
    }
    return 0;
}
static int status(Derivations *s,Name *key,PPRegion *r,unsigned *budget,unsigned depth) {
    int en=pp_coverage(s->guards,s->enabled,r),out=pp_coverage(s->guards,s->outside,r),unc=pp_coverage(s->guards,s->uncertain,r);
    if (en==2 && !out && !unc) return 0;
    PPRegion *pivot=NULL; int found=trace(s,key,r,&pivot);
    if (found) {
        if (s->device || out==2) return 2;
        if (!en) return pp_reachable(s->unknown,r) || !s->closed || pp_reachable(s->opaque,r) ? 1 : 2;
        pivot=en==1 ? undecided(s->enabled,r) : NULL;
        if (!pivot && out==1) pivot=undecided(s->outside,r);
        if (!pivot && unc==1) pivot=undecided(s->uncertain,r);
        if (!pivot) return 1;
    }
    if (!pivot) return 0;
    if (depth>=32 || !*budget) return found;
    PPRegion arms[2]; pp_split_query(r,pivot,arms); --*budget;
    int a=status(s,key,arms,budget,depth+1),b=status(s,key,arms+1,budget,depth+1);
    return a==b ? a : 1;
}
void derivations_report(Derivations *s,PPPath *enabled,PPPath *outside,PPPath *uncertain,PPPath *unknown,PPPath *opaque,int closed) {
    s->enabled=enabled; s->outside=outside; s->uncertain=uncertain; s->unknown=unknown; s->opaque=opaque; s->closed=closed;
    prepare(s);
    for (Use *u=s->uses;u;u=u->next) {
        Name *n=u->name; int result; const char *code,*message;
        if (u->attach) {
            result=pp_coverage_excluding(s->guards,n->derived,n->original,u->region);
            code=result==2 ? "semantic.attach.derived_source" : "semantic.attach.conditional_derived_source";
            message=result==2 ? "ATTACH source must be an original layer" : "ATTACH source is derived on some branches";
        } else {
            if (!n->may) continue;
            if (n->last_region!=u->region) {
                unsigned budget=128; n->last_status=status(s,n,u->region,&budget,0); n->last_region=u->region;
            }
            result=n->last_status;
            if (s->device) {
                code="semantic.device_layer.extraction_input";
                message="Device seed output cannot feed CONNECT, SCONNECT or device recognition";
            } else {
                code=result==2 ? "semantic.connect.dependent_layer" : "semantic.connect.conditional_dependent_layer";
                message=result==2 ? "Extraction input depends on connectivity without applicable incremental DRC"
                                  : "Extraction input may depend on connectivity without applicable incremental DRC";
            }
        }
        if (result) diagnostic(s->d,code,lit(message),result==2 || s->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(u->site));
    }
}
