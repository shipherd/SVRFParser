#include "measurement_fields.h"
#include "pp_guards.h"

int preservation_head(const V *n) {
    const V *k=svrf_field(n,"keywords");
    if (svrf_count(k)!=3 || !equals(svrf_text(svrf_at(k,0)),"LAYOUT") || !equals(svrf_text(svrf_at(k,2)),"LAYER")) return 0;
    Str mode=svrf_text(svrf_at(k,1));
    return equals(mode,"PATH") ? 1 : equals(mode,"MULTIGON") ? 2 : 0;
}

void parse_preservation(Parser *p,V *n,int path) {
    static const char *const skew[]={"SKEW",NULL},*const no_keys[]={NULL};
    Doc *d=p->d; V *args=get(n,"arguments"); Parser v; size_t i=field_peek(p,&v);
    d->semantic_features|=HAS_PRESERVATION;
    if (path && measure_key(&v,i,skew)) {
        claim_token(p,&v,i); p->i=i+1;
        measure_require(p,"PATH","SKEW PATH ONLY"); measure_require(p,"ONLY","SKEW PATH ONLY");
        add(d,args,measure_option(p,"SKEW PATH ONLY",list(d),i));
    }
    size_t first=svrf_count(args);
    for (;;) {
        i=field_peek(p,&v);
        if (measure_key(&v,i,skew)) measure_issue(p,lit("SKEW PATH ONLY must precede the path layer names"),i);
        if ((i!=p->i || svrf_count(args)>first) && infix_line(&v,i)) break;
        V *f=cell_field(p,no_keys,CELL_LAYER_NAME);
        if (!f) break;
        if (v.t[i].tag==T_NUM && p->i==i+1) measure_issue(p,lit("Expected a layer name, not a layer number"),i);
        if (is_node(f,N_StringLiteral) && !cell_list_value(f).size) measure_issue(p,lit("Expected a nonempty layer name"),i);
        add(d,args,f);
    }
    if (svrf_count(args)==first) measure_issue(p,lit("Expected an original layer name"),i);
}

typedef struct Designation { struct Designation *next; Str pattern; V *site; PPRegion *r; int kind,certain; } Designation;
typedef struct System { struct System *next; PPRegion *r; int formats; } System;
typedef struct { V *site; PPRegion *r; int side,kinds; } ConfigEvent;
struct PreservedLayers {
    PPIndex *guards; Designation *rows; System *systems;
    ConfigEvent *events; size_t count,cap; int has_settings;
};

static int matches(Str pattern,Str name) {
    return matches_name(pattern,name,'*');
}
static int term(const V *keys,const V *args,size_t i,const char *word) {
    size_t nk=svrf_count(keys);
    const V *v=i<nk ? svrf_at(keys,i) : svrf_at(args,i-nk);
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted && equals(svrf_text(v),word);
}
static int setting(V *node,V *keys,V *args) {
    size_t nk=svrf_count(keys),n=nk+svrf_count(args);
    int both=COPY_PATH|COPY_MULTIGON;
    int output=result_control(node);
    if ((output==RC_MAP || output==RC_GLOBAL) && directional_control(args)) return COPY_PATH;
    if (layout_window_head(node)) return both;
    if (nk==2 && term(keys,args,1,"CELL") && (term(keys,args,0,"PUSH") || term(keys,args,0,"FLATTEN"))) return both;
    if (nk==3 && term(keys,args,0,"FLATTEN") && term(keys,args,1,"INSIDE") && term(keys,args,2,"CELL")) return both;
    if (n==3 && term(keys,args,0,"SNAP") && term(keys,args,1,"OFFGRID") && term(keys,args,2,"YES")) return both;
    if (term(keys,args,0,"LAYOUT")) {
        if (n==4 && term(keys,args,1,"WINDOW") && term(keys,args,2,"CLIP") && term(keys,args,3,"YES")) return COPY_PATH;
        if (n==5 && term(keys,args,1,"MERGE") && term(keys,args,2,"ON") && term(keys,args,3,"INPUT") &&
            (term(keys,args,4,"YES") || (nk==4 && is_node(svrf_at(args,0),N_GeometryOption) &&
             equals(svrf_text(svrf_field(svrf_at(args,0),"kind")),"YES")))) return both;
    }
    return 0;
}
static void designation(Doc *d,V *node,PPRegion *r,int certain,void *ctx) {
    if (!is_node(node,N_Directive)) return;
    PreservedLayers *idx=ctx; int kind=preservation_head(node);
    V *args=get(node,"arguments"),*keys=get(node,"keywords");
    if (certain) {
        int pending=!kind && result_control(node)==RC_SEVERITY && path_exception(svrf_text(get((V *)svrf_at(args,0),"name")));
        int mask=kind ? kind : pending ? COPY_PATH : setting(node,keys,args);
        if (mask) {
            if (idx->count==idx->cap) {
                size_t cap=doubled(d,idx->cap,sizeof(ConfigEvent)); ConfigEvent *next=alloc_array(d,cap,sizeof(*next));
                if (idx->count) memcpy(next,idx->events,idx->count*sizeof(*next));
                idx->cap=cap; idx->events=next;
            }
            idx->events[idx->count++]=(ConfigEvent){node,r,pending ? 2 : !kind,mask};
            if (!kind && !pending) idx->has_settings=1;
        }
    }
    if (kind) {
        for (size_t i=0;i<svrf_count(args);i++) {
            V *arg=(V *)svrf_at(args,i);
            if (is_node(arg,N_GeometryOption)) continue;
            Designation *row=alloc_mem(d,sizeof(*row));
            *row=(Designation){idx->rows,upper(d,cell_list_value(arg)),arg,r,kind,certain}; idx->rows=row;
        }
    } else if (equals(svrf_text(svrf_at(keys,0)),"LAYOUT") && equals(svrf_text(svrf_at(keys,1)),"SYSTEM")) {
        size_t nk=svrf_count(keys),na=svrf_count(args); Str fmt={0};
        if (nk+na==3) fmt=svrf_text(nk==3 ? svrf_at(keys,2) : svrf_at(args,0));
        int active=equals(fmt,"OASIS") ? COPY_PATH|COPY_MULTIGON : equals(fmt,"MFG") ? COPY_MULTIGON :
                   (equals(fmt,"GDS") || equals(fmt,"GDS2") || equals(fmt,"GDSII")) ? COPY_PATH : 0;
        System *sys=alloc_mem(d,sizeof(*sys)); *sys=(System){idx->systems,r,active}; idx->systems=sys;
    }
}
PreservedLayers *preservation_index(Doc *d,V *rows,PPIndex *guards,PPRegion *root) {
    PreservedLayers *idx=alloc_mem(d,sizeof(*idx)); *idx=(PreservedLayers){0}; idx->guards=guards;
    pp_visit_configuration(d,rows,guards,root,designation,idx); return idx;
}
void block_path_setting(PreservedLayers *idx,V *site,PPRegion *region) {
    if (!idx) return;
    for (size_t i=0;i<idx->count;i++) {
        ConfigEvent *e=&idx->events[i];
        if (e->site==site && e->r==region && e->side==2) { e->side=1; idx->has_settings=1; return; }
    }
}
void check_preservation_settings(Doc *d,PreservedLayers *idx) {
    if (!idx || !idx->has_settings) return;
    PPPath *seen[2][4]={{0}};
    for (size_t i=0;i<idx->count;i++) {
        ConfigEvent e=idx->events[i];
        if (e.side==2) continue;
        int level=pp_coverage(idx->guards,seen[1-e.side][e.kinds],e.r);
        if (level) diagnostic(d,"semantic.preservation.setting_conflict",
            lit("A preserving-layer declaration and this layout setting cannot be active together"),
            level==2 || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(e.site));
        /* Keep a union for the settings that disallow either kind, even on different branches. */
        for (int mask=1;mask<=3;mask++) if (mask&e.kinds) pp_remember(idx->guards,&seen[e.side][mask],e.r);
    }
}
int preserving_kind(PreservedLayers *idx,Str name,PPRegion *query) {
    if (!idx || !query || !name.size) return 0;
    int mode=0,guaranteed=0; PPPath *covered=NULL;
    for (Designation *r=idx->rows;r;r=r->next) if (pp_compatible(r->r,query) && matches(r->pattern,name)) {
        mode|=r->kind;
        if (r->certain && !guaranteed) {
            int active=1;
            for (System *s=idx->systems;s;s=s->next) if (!(s->formats&r->kind) &&
                    pp_compatible(s->r,query) && pp_compatible(s->r,r->r)) { active=0; break; }
            if (!active) continue;
            if (pp_guaranteed(r->r,query)) guaranteed=1;
            else pp_remember(idx->guards,&covered,r->r);
        }
    }
    if (!mode || (!guaranteed && pp_coverage(idx->guards,covered,query)!=2)) return 0;
    /* Opposite arms can prove that a layer is preserving even if its precise kind varies. */
    if (mode==(COPY_PATH|COPY_MULTIGON)) {
        for (Designation *a=idx->rows;a;a=a->next) if (a->kind==COPY_PATH && pp_compatible(a->r,query) && matches(a->pattern,name))
            for (Designation *b=idx->rows;b;b=b->next) if (b->kind==COPY_MULTIGON && pp_compatible(b->r,query) &&
                    pp_compatible(a->r,b->r) && pp_compatible(b->r,a->r) && matches(b->pattern,name)) return 0;
    }
    return mode;
}
int preservation_conflict(PreservedLayers *idx,V *site,int kind,PPRegion *query) {
    if (!idx || !query) return 0;
    Designation *cur=idx->rows;
    while (cur && cur->site!=site) cur=cur->next;
    if (!cur) return 0;
    Str name=cur->pattern;
    PPPath *prior=NULL;
    for (Designation *r=cur->next;r;r=r->next) if (r->kind!=kind && r->certain && pp_compatible(r->r,query) &&
            (equal(name,r->pattern) || (!memchr(name.data,'*',name.size) && matches(r->pattern,name)) ||
             (!memchr(r->pattern.data,'*',r->pattern.size) && matches(name,r->pattern)))) pp_remember(idx->guards,&prior,r->r);
    int level=pp_coverage(idx->guards,prior,query);
    return !cur->certain && level==2 ? 1 : level;
}
