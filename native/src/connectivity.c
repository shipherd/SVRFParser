#include "connectivity.h"
#include "macro_layers.h"

typedef PPRegion Region;
typedef PPPath Path;
enum { HARD, SOFT, LABEL_ORDER, DISCONNECT_ROW, ROW_KINDS };
typedef struct Row { struct Row *next; V *node; } Row;
typedef struct { Row *rows[ROW_KINDS],*tails[ROW_KINDS]; } Rows;
typedef struct { Path *enabled,*mask,*outside,*uncertain,*unknown; int has_disconnect; } IncrementalMode;
typedef struct Frame { struct Frame *back; V *list; size_t i; Region *region; } Frame;
typedef struct {
    Doc *d; PPIndex *guards; Rows *regions; size_t n;
    Path *opaque; int closed;
    IncrementalMode mode;
    ConnectLayers *inputs;
    LayerSets *sets;
    Derivations *derivations,*devices;
} Model;

static void push(Model *m,Frame **stack,V *list,Region *r) {
    Frame *f=alloc_mem(m->d,sizeof(*f)); *f=(Frame){*stack,list,0,r}; *stack=f;
}
static void add_row(Model *m,Region *r,V *v,int kind) {
    Rows *list=&m->regions[r->id];
    Row *row=alloc_mem(m->d,sizeof(*row)); *row=(Row){NULL,v};
    if (list->tails[kind]) list->tails[kind]->next=row; else list->rows[kind]=row;
    list->tails[kind]=row;
}
static void mode_directive(Model *m,Region *r,V *v) {
    V *keys=get(v,"keywords"),*args=get(v,"arguments");
    size_t nk=svrf_count(keys),na=svrf_count(args);
    Str first=svrf_text(svrf_at(keys,0)),second=svrf_text(svrf_at(keys,1));
    IncrementalMode *s=&m->mode;
    if (get(v,"property_block")) return;
    if (equals(first,"DRC") && equals(second,"INCREMENTAL") && equals(svrf_text(svrf_at(keys,2)),"CONNECT")) {
        Str flag=svrf_text(svrf_at(keys,3));
        if (nk==4 && !na && equals(flag,"YES")) pp_remember(m->guards,&s->enabled,r);
        else if (nk==4 && !na && equals(flag,"NO")) pp_remember(m->guards,&s->uncertain,r);
        else if (!equals(flag,"WARNING")) {
            pp_remember(m->guards,&s->unknown,r);
            pp_remember(m->guards,&s->uncertain,r);
        }
    } else if (equals(first,"LABEL") && equals(second,"ORDER") && nk==2 && na) {
        add_row(m,r,v,LABEL_ORDER);
        if (m->inputs) connect_layers_order(m->inputs,v,r);
        if (m->sets) layer_sets_use(m->sets,v,r);
    } else if (equals(first,"DISCONNECT") && nk==1 && !na) {
        m->mode.has_disconnect=1;
        add_row(m,r,v,DISCONNECT_ROW);
    } else if (equals(first,"LAYOUT") && equals(second,"SYSTEM")) {
        LayoutFormat format=layout_system_setting(NULL,v);
        if (format==LF_MASK || format==LF_OPENACCESS)
            pp_remember(m->guards,&s->mask,r);
        else if (format==LF_NON_DRC)
            pp_remember(m->guards,&s->outside,r);
        else pp_remember(m->guards,&s->uncertain,r);
    }
}
static void report_incremental(Model *m) {
    IncrementalMode *s=&m->mode;
    if (s->has_disconnect && m->closed) {
        Path *covered=s->enabled;
        for (Path *p=s->outside;p;p=p->next) pp_remember(m->guards,&covered,p->region);
        for (Path *p=m->opaque;p;p=p->next) pp_remember(m->guards,&covered,p->region);
        for (Region *r=pp_regions(m->guards);r;r=r->all) {
            Row *row=m->regions[r->id].rows[DISCONNECT_ROW];
            if (!row) continue;
            int status=pp_coverage(m->guards,covered,r);
            if (status==2) continue;
            for (;row;row=row->next)
                diagnostic(m->d,status ? "semantic.connect.disconnect_conditional" : "semantic.connect.disconnect_inactive",
                           status ? lit("DISCONNECT may have no effect: incremental connectivity is not established on every branch")
                                  : lit("DISCONNECT has no effect without DRC INCREMENTAL CONNECT YES"),
                           m->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(row->node));
        }
    }
    if (!s->enabled) return;
    for (Region *r=pp_regions(m->guards);r;r=r->all) {
        Rows *list=&m->regions[r->id];
        if (!list->rows[SOFT] && !list->rows[LABEL_ORDER]) continue;
        int enabled=pp_coverage_excluding(m->guards,s->enabled,s->outside,r);
        if (!enabled) continue;
        int definite=enabled==2 && pp_coverage(m->guards,s->mask,r)==2 && !pp_reachable(s->uncertain,r);
        for (int kind=SOFT;kind<=LABEL_ORDER;kind++) for (Row *p=list->rows[kind];p;p=p->next) {
            const char *msg=definite
                ? (kind==SOFT ? "SCONNECT is not allowed with DRC INCREMENTAL CONNECT YES in mask mode"
                              : "LABEL ORDER is not allowed with DRC INCREMENTAL CONNECT YES in mask mode")
                : (kind==SOFT ? "SCONNECT conflicts if DRC INCREMENTAL CONNECT YES applies in mask mode"
                              : "LABEL ORDER conflicts if DRC INCREMENTAL CONNECT YES applies in mask mode");
            diagnostic(m->d,definite ? "semantic.connect.incremental_conflict" : "semantic.connect.incremental_conditional",
                       lit(msg),definite||m->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(p->node));
        }
    }
}
static V *next_statement(Model *m,Frame **stack,Region **owner,int collecting) {
    Frame *f=*stack;
    while (f) {
        V *v; Region *r=f->region;
        if (f->i==svrf_count(f->list)) { f=f->back; continue; }
        v=(V *)svrf_at(f->list,f->i++);
        if (is_control(v)) {
            V *yes=get(v,"then_body"),*no=get(v,"else_body");
            Region *a=svrf_count(yes) ? pp_source_arm(m->guards,r,v,1) : NULL;
            if (svrf_count(no)) {
                Region *b=pp_source_arm(m->guards,r,v,0);
                if (b) push(m,&f,no,b);
            }
            if (a) push(m,&f,yes,a);
        } else if (is_node(v,N_EncryptedBlock)||is_node(v,N_TvfScript)) {
            Str s=svrf_text(get(v,"parse_status"));
            int unknown=!equals(s,"plaintext") && !equals(s,"literal");
            if (unknown && collecting) pp_remember(m->guards,&m->opaque,r);
            if (svrf_count(get(v,"body"))) push(m,&f,get(v,"body"),r);
        } else {
            *stack=f; *owner=r; return v;
        }
    }
    *stack=NULL; return NULL;
}
static void collect(Model *m,V *body,Region *root,LayerPlan *macros) {
    Frame *f=NULL; Region *r; V *v;
    push(m,&f,body,root);
    while ((v=next_statement(m,&f,&r,1))!=NULL) {
        if (is_node(v,N_Include)||is_node(v,N_MacroCall)||is_node(v,N_ErrorNode)) {
            if (!layer_assignment_only(macros,v)) pp_remember(m->guards,&m->opaque,r);
        } else if (is_node(v,N_Directive)) {
            mode_directive(m,r,v);
        } else if (is_node(v,N_LayerDef)) {
            if (m->derivations) derivations_define(m->derivations,v,r);
            if (m->devices) derivations_define(m->devices,v,r);
            if (m->inputs) connect_layers_alias(m->inputs,v,r);
            if (m->sets) layer_sets_define(m->sets,v,r);
        } else if (is_node(v,N_LayerAssignment) && get(v,"expression")) {
            if (m->inputs) connect_layers_copy(m->inputs,v,r);
            if (m->derivations) derivations_define(m->derivations,v,r);
            if (m->devices) derivations_define(m->devices,v,r);
        } else if (is_node(v,N_Device) && m->devices) {
            derivations_use(m->devices,v,r);
        } else if (is_node(v,N_Attach)) {
            if (svrf_text(get(v,"layer")).size && svrf_text(get(v,"net")).size) {
                if (m->derivations) derivations_use(m->derivations,v,r);
                if (m->sets) layer_sets_use(m->sets,v,r);
                if (m->inputs) connect_layers_attach(m->inputs,v,r);
            }
        } else if (is_node(v,N_Connect)) {
            V *layers=get(v,"layers"),*via=get(v,"via_layer"); size_t n=svrf_count(layers);
            int soft=svrf_boolean(get(v,"soft")),abut=svrf_boolean(get(v,"abut_also"));
            if (soft ? n<2 || n>33 || (via ? abut : n!=2) : !n || n>32 || abut || get(v,"link_name")) {
                pp_remember(m->guards,&m->opaque,r); continue;
            }
            add_row(m,r,v,soft ? SOFT : HARD);
            if (m->derivations) derivations_use(m->derivations,v,r);
            if (m->devices) derivations_use(m->devices,v,r);
            if (m->sets) layer_sets_use(m->sets,v,r);
        }
    }
}
typedef struct ZoneRow {
    struct ZoneRow *prev; Region *owner; V *node; size_t start,count;
} ZoneRow;
typedef struct ZoneUse {
    struct ZoneUse *next; ZoneRow *history; Region *owner; const V *site; V *key;
} ZoneUse;
typedef struct {
    Model *m; ZoneRow *definitions,*changes; ZoneUse *first,*last;
    Region *owner; Path *blocked,*choices; size_t inputs;
} Zones;
typedef struct { ConnectLayers *keys; size_t *slots; } ZoneProjection;

static void zone_row(Doc *d,ZoneRow **rows,Region *owner,V *node) {
    ZoneRow *p=alloc_mem(d,sizeof(*p)); *p=(ZoneRow){*rows,owner,node,0,0}; *rows=p;
}
static svrf_visit zone_operation(void *ctx,const V *op) {
    Zones *z=ctx; Doc *d=z->m->d;
    if (is_node(op,N_DRCOp) && equals(svrf_text(svrf_field(op,"op")),"NET AREA")) {
        const V *args=svrf_field(op,"operands"),*site=svrf_at(args,0);
        if (svrf_count(args)==1) {
            LayerOperandKey key=layer_operand_key(d,site);
            if (key.name.size) {
                ZoneUse *use=alloc_mem(d,sizeof(*use));
                *use=(ZoneUse){NULL,z->changes,z->owner,site,key.number ? strv(d,key.name) : quotedv(d,key.name)};
                if (z->last) z->last->next=use; else z->first=use;
                z->last=use;
            }
        }
    }
    return SVRF_VISIT_CHILDREN;
}
static void zone_expression(Zones *z,V *v,Region *r) {
    if (!v || v->type!=SVRF_NODE) return;
    Kind kind=((Node *)v)->kind;
    if (kind!=N_LayerAssignment && (kind<N_BinaryOp || kind>N_DRCOp)) return;
    z->owner=r;
    svrf_status rc=svrf_walk(v,zone_operation,z);
    if (rc!=SVRF_OK) longjmp(z->m->d->failure,rc);
}
static void zone_collect(Zones *z,V *body) {
    Model *m=z->m; Region *root=pp_root(m->guards),*r; Frame *f=NULL;
    V *v; int pending=0,started=0;
    push(m,&f,body,root);
    while ((v=next_statement(m,&f,&r,0))!=NULL) {
        V *expr=is_node(v,N_LayerAssignment) ? get(v,"expression") : NULL;
        if ((is_node(v,N_LayerDef) && svrf_count(get(v,"numbers"))==1) ||
            (is_node(expr,N_UnaryOp) && equals(svrf_text(get(expr,"op")),"COPY"))) {
            zone_row(m->d,&z->definitions,r,v);
            if (r!=root) pp_remember(m->guards,&z->choices,r);
        }
        if (is_node(v,N_Directive) && svrf_count(get(v,"keywords"))==1 &&
            equals(svrf_text(svrf_at(get(v,"keywords"),0)),"DISCONNECT") &&
            !svrf_count(get(v,"arguments")) && !get(v,"property_block")) {
            pending=1;
            zone_row(m->d,&z->changes,r,NULL);
        } else if (is_node(v,N_Connect) && !svrf_boolean(get(v,"soft"))) {
            started|=pending;
            zone_row(m->d,&z->changes,r,v);
            z->changes->start=z->inputs;
            z->changes->count=svrf_count(get(v,"layers"))+(get(v,"via_layer")!=NULL);
            z->inputs+=z->changes->count;
        } else if (started && is_node(v,N_RuleCheckBlock)) {
            Frame *rule=NULL; Region *owner; V *item;
            push(m,&rule,get(v,"body"),r);
            while ((item=next_statement(m,&rule,&owner,0))!=NULL) zone_expression(z,item,owner);
        } else if (started) zone_expression(z,v,r);
    }
}
static ZoneProjection *zone_project(Zones *z,Region *query) {
    Model *m=z->m; Region *root=pp_root(m->guards);
    ConnectLayers *keys=connect_layers_new(m->d,m->guards);
    ZoneProjection *projection=alloc_mem(m->d,sizeof(*projection));
    projection->keys=keys;
    projection->slots=alloc_array(m->d,z->inputs,sizeof(*projection->slots));
    for (ZoneRow *p=z->definitions;p;p=p->prev) {
        if (!pp_compatible(p->owner,query)) continue;
        if (is_node(p->node,N_LayerDef)) connect_layers_alias(keys,p->node,root);
        else connect_layers_copy(keys,p->node,root);
    }
    connect_layers_project(keys);
    /* Reserve identity slots without donating to the deck-wide soft network. */
    for (ZoneRow *p=z->changes;p;p=p->prev) if (p->node) {
        V *args=get(p->node,"layers"),*via=get(p->node,"via_layer");
        for (size_t i=0;i<p->count;i++) {
            const V *arg=i<svrf_count(args) ? svrf_at(args,i) : via;
            connect_layers_input(keys,arg,root,1,0);
            projection->slots[p->start+i]=connect_layers_vertex(keys,arg);
        }
    }
    return projection;
}
static int zone_lost(ZoneUse *use,ZoneProjection *projection,Region *query,Region **pivot) {
    size_t target=connect_layers_vertex(projection->keys,use->key);
    int started=0,reset=0;
    if (!target) return 0;
    /* In reverse order we need CONNECT, DISCONNECT, then a donor. A trailing
       DISCONNECT does not start a new zone, and a newer donor wins. */
    for (ZoneRow *p=use->history;p;p=p->prev) {
        if (!pp_compatible(p->owner,query)) continue;
        if (!p->node) {
            if (!started || reset) continue;
            if (!pp_guaranteed(p->owner,query)) { *pivot=p->owner; return 0; }
            reset=1;
        } else {
            int match=0,unknown=0;
            for (size_t i=0;i<p->count;i++) {
                size_t slot=projection->slots[p->start+i];
                match|=slot==target; unknown|=!slot;
            }
            if (started && !match && (reset || !unknown)) continue;
            if (!pp_guaranteed(p->owner,query)) { *pivot=p->owner; return 0; }
            if (match) return reset;
            if (!reset && unknown) return 0;
            started=1;
        }
    }
    return 0;
}
static int zone_status(Zones *z,ZoneUse *use,Region *query,ZoneProjection *projection,unsigned *budget,unsigned depth) {
    Model *m=z->m; Region *pivot=NULL;
    int enabled=pp_coverage_excluding(m->guards,m->mode.enabled,z->blocked,query);
    if (!enabled) return 0;
    Mark mark=arena_mark(m->d);
    int local=!projection;
    if (!projection) {
        for (Path *p=z->choices;p;p=p->next)
            if (pp_compatible(p->region,query) && !pp_guaranteed(p->region,query)) { pivot=p->region; break; }
        if (!pivot) projection=zone_project(z,query);
    }
    int level=0;
    if (!pivot && zone_lost(use,projection,query,&pivot))
        level=pp_reachable(m->mode.uncertain,query) ? 1 : enabled;
    if (pivot && *budget && depth<32) {
        Region arms[2]; pp_split_query(query,pivot,arms); (*budget)--;
        level=zone_status(z,use,&arms[0],projection,budget,depth+1);
        if (level!=1 && zone_status(z,use,&arms[1],projection,budget,depth+1)!=level) level=1;
    }
    if (local) arena_reset(m->d,mark);
    return level;
}
static void check_disconnects(Model *m,V *body) {
    Zones z={.m=m,.blocked=m->mode.outside};
    for (Path *p=m->opaque;p;p=p->next) pp_remember(m->guards,&z.blocked,p->region);
    zone_collect(&z,body);
    if (!z.first) return;
    ZoneProjection *base=z.choices ? NULL : zone_project(&z,pp_root(m->guards));
    for (ZoneUse *use=z.first;use;use=use->next) {
        unsigned budget=128;
        int level=zone_status(&z,use,use->owner,base,&budget,0);
        if (level) diagnostic(m->d,level==2 ? "semantic.connect.lost_connectivity" : "semantic.connect.conditional_lost_connectivity",
            level==2 ? lit("NET AREA layer was not reconnected after DISCONNECT")
                     : lit("NET AREA layer may have lost connectivity after DISCONNECT"),
            level==2 || m->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(use->site));
    }
}
static void check_upper(Model *m,V *node,Region *r) {
    const V *site=svrf_at(get(node,"layers"),0);
    int status=connect_layers_upper(m->inputs,site,r);
    if (!status) diagnostic(m->d,"semantic.connect.upper_unconnected",
        lit("The upper layer has no hard connection or incoming soft connection"),SVRF_ERROR,svrf_value_span(site));
    else if (status==1) diagnostic(m->d,"semantic.connect.upper_conditional",
        lit("An incoming connection for the upper layer is not guaranteed by the known branches"),
        m->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(site));
}
void validate_connectivity(Doc *d,V *body,int closed,PPIndex *guards,int track_inputs,int track_sets,int track_derivations,
                           LayerPlan *macros) {
    Model m={0}; Region *r,*root; size_t n; Mark scratch=arena_mark(d);
    m.d=d; m.closed=closed; m.guards=guards ? guards : pp_build(d,body); root=pp_root(m.guards);
    if (track_inputs || track_sets || track_derivations) {
        ConnectLayers *keys=connect_layers_new(d,m.guards);
        if (track_derivations) m.derivations=derivations_new(d,m.guards,keys,0);
        if (track_derivations && (d->semantic_features&HAS_DEVICE_LAYER))
            m.devices=derivations_new(d,m.guards,connect_layers_new(d,m.guards),1);
        if (track_inputs) m.inputs=keys;
        if (track_sets) m.sets=layer_sets_new(d,m.guards,keys);
    }
    n=pp_region_count(m.guards);
    m.regions=alloc_array(d,n,sizeof(*m.regions)); memset(m.regions,0,n*sizeof(*m.regions));
    if (m.derivations) derivations_project(m.derivations,macros);
    if (m.devices) derivations_project(m.devices,macros);
    if (m.inputs) connect_layers_macro_copies(m.inputs,macros);
    collect(&m,body,root,macros);
    report_incremental(&m);
    if (closed && m.mode.enabled && m.mode.has_disconnect) check_disconnects(&m,body);
    if (m.derivations) derivations_report(m.derivations,m.mode.enabled,m.mode.outside,m.mode.uncertain,m.mode.unknown,m.opaque,closed);
    if (m.devices) derivations_report(m.devices,NULL,NULL,NULL,NULL,NULL,1);
    if (m.sets) layer_sets_report(m.sets);
    if (m.inputs) {
        connect_layers_project(m.inputs);
        for (r=pp_regions(m.guards);r;r=r->all) for (int k=HARD;k<=SOFT;k++)
            for (Row *row=m.regions[r->id].rows[k];row;row=row->next) {
                V *layers=get(row->node,"layers");
                for (size_t i=0;i<svrf_count(layers);i++)
                    connect_layers_input(m.inputs,svrf_at(layers,i),r,k==SOFT,k==HARD||i>0);
                if (get(row->node,"via_layer")) connect_layers_input(m.inputs,get(row->node,"via_layer"),r,k==SOFT,k==HARD);
            }
        m.n=connect_layers_prepare(m.inputs,m.opaque,closed);
    }
    if (m.n) {
        PriorityNetwork *net=priority_new(d,m.guards,m.n);
        connect_layers_priorities(m.inputs,net);
        for (r=root;r;) {
            for (int k=HARD;k<=SOFT;k++) for (Row *p=m.regions[r->id].rows[k];p;p=p->next) {
                if (k==SOFT && closed) check_upper(&m,p->node,r);
                priority_row(net,m.inputs,p->node,r);
            }
            if (r->first) { r=r->first; continue; }
            while (r && !r->next) r=r->parent;
            if (r) r=r->next;
        }
        priority_report(net);
    }
    /* Diagnostics reference permanent source locations and static messages. */
    arena_reset(d,scratch);
}
