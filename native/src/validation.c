#include "internal.h"
#include "typed_directives.h"
#include "def_validation.h"
#include "dependency_graph.h"
#include "binding_index.h"
#include "dfm_clause_validation.h"
#include "rdb_layout_check.h"
#include "connectivity.h"
#include "transition_fields.h"
#include "measurement_fields.h"
#include "macro_numbers.h"
#include "macro_layers.h"
#include <float.h>
#include <math.h>

typedef enum { R_GENERIC, R_LAYER, R_SCALAR, R_LITERAL, R_PROPERTY, R_DIRECTIVE, R_DFM_VALUE,
               R_MEASUREMENT_VALUE, R_RDB_OPTIONS } Role;
typedef enum { S_LAYER, S_VAR, S_MACRO, S_GROUP, S_RULE, S_PARAM, S_ENABLE, S_PATTERN_MAP,
               S_ASCII_OUTPUT, S_DEF_SETTING, S_THICKNESS_EQN,
               S_VRA, S_VIA_COUNT, S_VIA_COUNT_SEEN, S_LAYOUT_CELL_LIST, S_LITHO, S_RENAME_CELL,
               S_DEVICE_ANNOTATION, S_DEVICE_PUSH, S_EXTEND_SPEC, S_CONTOUR_SPEC } SymbolKind;
typedef MacroGuard Guard;
typedef struct Scope { struct Scope *parent; V *owner; RdbDefaults *defaults; LayerTemplate *layer_template; } Scope;
typedef struct Def {
    struct Def *next;
    V *node; Scope *scope; Guard *guard; SymbolKind kind;
    Vertex *vertex; GridKind selection_alias; int scalar_status; double scalar;
    LayerInstance *instances;
    size_t binding;
    struct FormalFlow *flow;
} Def;
typedef enum { POLY_UNKNOWN, POLY_MERGED, POLY_UNMERGED } PolyState;
typedef struct PolyFact { struct PolyFact *next; V *owner; PPRegion *region; size_t end; PolyState state; int virtual_property; Str source; } PolyFact;
typedef struct DeviceChoice {
    struct DeviceChoice *next;
    V *node,*owner;
    PPRegion *region;
    int kind,sides;
    Str type,model,model_key;
} DeviceChoice;
typedef struct Name { struct Name *next; Str id; Def *defs; uint64_t hash; PolyFact *poly; NameVariable *string_var; DeviceChoice *choices; } Name;
typedef struct { V *n; Scope *scope; Guard *guard; Role role,tag; Def *assignment; V *owner; } Task;
typedef struct QueuedUse { struct QueuedUse *next; Task task; } QueuedUse;
typedef struct FormalFlow { QueuedUse *inputs; unsigned roles; } FormalFlow;
typedef struct Activation { struct Activation *next; FormalFlow *flow; Role role; } Activation;
typedef struct LayoutModes {
    struct LayoutModes *next;
    V *owner;
    PPPath *ignored[2],*rename_all;
} LayoutModes;
typedef struct {
    Doc *d; Name **table; size_t slots,used; Task *queue; size_t n,cap;
    Def *assignment;
    V *owner;
    DependencyGraph graph;
    size_t def_count; int needs_connectivity,tracks_connect_inputs,has_composite,has_extraction,has_assignment;
    PPIndex *guards; PPRegion *base; PPPath *layout_place,*group_regex,*layout_preserved;
    PPPath *case_names,*case_types,*case_subtypes,*case_either;
    DatabaseUnits *units;
    RdbLayouts *rdb_layouts;
    RdbDefaults *defaults;
    LayoutModes *layout_modes;
    LayerSets *edit_layers;
    PreservedLayers *preservation;
    MacroNumbers *numeric_calls;
    LayerPlan *layer_plan;
    int caller_symbols;
    int density_static,has_pin_swaps,has_hcells,has_net_lists;
    size_t single_settings;
    int has_perc_pattern;
    V *tolerance_uses;
    QueuedUse *fill_uses,*last_fill;
    Activation *pending_inputs;
    unsigned char typed_families[TF_COUNT];
    PPPath *perc_waiver_paths;
} Check;
struct Contract {
    const char *name; size_t args,cs,ms; int content; Role roles[3],single,variadic;
    size_t max_args;
    const char *arity_code;
};
static const Contract contracts[]={
#include "contracts.inc"
};
static const struct { const char *name; size_t min; unsigned mask; } directive_counts[]={
#include "directive_counts.inc"
};
#define FN(v,k) get(v,k)
#define TXT(v,k) svrf_text(get(v,k))
#define ITEM(v,i) ((V *)svrf_at(v,i))

static void note(Check *c,V *n,const char *code,Str msg,int error) {
    diagnostic(c->d,code,msg,error || c->d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(n));
}
static void error(Check *c,V *n,const char *code,const char *message) { note(c,n,code,lit(message),1); }
static void annotated(Check *c,V *v,Scope *s,Guard *g,Role r,Role tag) {
    if (!v || (v->type!=SVRF_ARRAY && v->type!=SVRF_NODE)) return;
    if (c->n==c->cap) {
        size_t cap=doubled(c->d,c->cap,sizeof(Task));
        Task *q=alloc_array(c->d,cap,sizeof(*q));
        if (c->n) memcpy(q,c->queue,c->n*sizeof(*q));
        c->queue=q; c->cap=cap;
    }
    c->queue[c->n++]=(Task){v,s,g,r,tag,c->assignment,c->owner};
}
static void queue(Check *c,V *v,Scope *s,Guard *g,Role r) { annotated(c,v,s,g,r,r); }
/* Forward validation passes enqueue references in source order. Reverse only
   their additions so the LIFO walk visits those references left to right. */
static void forward_references(Check *c,size_t first) {
    for (size_t end=c->n;first+1<end;first++) {
        end--;
        Task tmp=c->queue[first];
        c->queue[first]=c->queue[end];
        c->queue[end]=tmp;
    }
}
static void children(Check *c,Task t) {
    size_t i;
    for (i=svrf_count(t.n);i;i--) annotated(c,ITEM(t.n,i-1),t.scope,t.guard,t.role,t.tag);
}
static Name *name_key(Check *c,Str id,int create) {
    /* A read-only probe can run inside a scratch mark. Never install a
       persistent table there: arena_reset would invalidate c->table. */
    if (!create && !c->slots) return NULL;
    uint64_t hash=str_hash(id);
    size_t i,b; Name *e;
    if (create && c->used>=c->slots) {
        size_t slots=c->slots ? doubled(c->d,c->slots,sizeof(Name *)) : 128;
        Name **table=alloc_array(c->d,slots,sizeof(*table)); memset(table,0,slots*sizeof(*table));
        for (i=0;i<c->slots;i++) for (e=c->table[i];e;) {
            Name *next=e->next; b=(size_t)e->hash&(slots-1); e->next=table[b]; table[b]=e; e=next;
        }
        c->slots=slots; c->table=table;
    }
    b=(size_t)hash&(c->slots-1);
    for (e=c->table[b];e;e=e->next) if (e->hash==hash && equal(e->id,id)) return e;
    if (!create) return NULL;
    e=alloc_mem(c->d,sizeof(*e)); *e=(Name){.next=c->table[b],.id=id,.hash=hash}; c->table[b]=e; c->used++; return e;
}
static Name *symbol(Check *c,Str id,int create) { return name_key(c,upper(c->d,id),create); }
static NameVariable *string_var_lookup(void *ctx,Str id) {
    Name *e=symbol(ctx,id,0); return e ? e->string_var : NULL;
}
static void watch_string_var(Check *c,V *site) {
    Name *e=symbol(c,TXT(site,"name"),1);
    if (!e->string_var) { e->string_var=alloc_mem(c->d,sizeof(*e->string_var)); e->string_var->current=NULL; }
}
static int compatible(const Guard *a,const Guard *b) {
    const Guard *j;
    for (;a;a=a->parent) for (j=b;j;j=j->parent) if (j->key==a->key && j->yes!=a->yes) return 0;
    return 1;
}
static int visible(Scope *outer,Scope *inner) {
    for (;outer;outer=outer->parent) if (inner && inner->owner==outer->owner) return 1;
    return !inner;
}
static Guard *guard(Check *c,Guard *parent,V *v,int yes) {
    PPRegion *r=parent ? parent->logical : c->base;
    Guard *g=alloc_mem(c->d,sizeof(*g)); *g=(Guard){parent,v,yes,r ? pp_arm(c->guards,r,v,yes) : NULL}; return g;
}
static PPRegion *condition(Check *c,Guard *g) { return g ? g->logical : c->base; }
static int symbol_compatible(Check *c,Guard *owner,Guard *use) {
    PPRegion *a=condition(c,owner),*b=condition(c,use);
    return a && b && pp_compatible(a,b);
}
static Scope *scope(Check *c,Scope *parent,V *v) {
    Scope *s=alloc_mem(c->d,sizeof(*s)); *s=(Scope){parent,v,parent ? parent->defaults : c->defaults,NULL}; return s;
}
static Scope *macro_scope(Scope *s) {
    while (s && !is_node(s->owner,N_DMacro)) s=s->parent;
    return s;
}
static LayoutModes *layout_modes(Check *c,Scope *s,int create) {
    Scope *scope_=macro_scope(s);
    V *owner=scope_ ? scope_->owner : NULL;
    for (LayoutModes *p=c->layout_modes;p;p=p->next) if (p->owner==owner) return p;
    if (!create) return NULL;
    LayoutModes *m=alloc_mem(c->d,sizeof(*m));
    *m=(LayoutModes){.next=c->layout_modes,.owner=owner};
    c->layout_modes=m;
    return m;
}
static Scope *local_list_scope(Check *c,Scope *s,V *site) {
    if (!s || !is_node(site,N_StringLiteral)) return NULL;
    Str id=cell_list_value(site);
    if (id.size<8 || id.data[id.size-1]!=')' || !equals(upper(c->d,sub(id,0,6)),"LOCAL(") ||
        !valid_cell_list_name(sub(id,6,id.size-1))) return NULL;
    return macro_scope(s);
}
static void make_vertex(Check *c,Def *d,DependencyKind family) {
    if (!d->vertex) d->vertex=dependency_vertex(c->d,&c->graph,family);
}
static void define(Check *c,Str id,V *n,Scope *s,Guard *g,SymbolKind kind) {
    Name *e; Def *d;
    if (!id.size) return;
    e=symbol(c,id,1);
    if (s && is_node(s->owner,N_RuleCheckBlock) && kind==S_LAYER && is_node(n,N_LayerAssignment)) {
        for (d=e->defs;d;d=d->next) {
            if (d->scope!=s || !is_node(d->node,N_LayerAssignment) || !symbol_compatible(c,g,d->guard)) continue;
            V *later=svrf_node_span(n).begin.byte>svrf_node_span(d->node).begin.byte ? n : d->node;
            note(c,later,"semantic.duplicate_layer",join(c->d,lit("Duplicate layer definition for "),id),1);
            break;
        }
    }
    if (kind==S_LITHO || kind==S_RENAME_CELL || kind==S_DEVICE_ANNOTATION || kind==S_DEVICE_PUSH) {
        PPPath *prior=NULL;
        PPRegion *query=condition(c,g);
        if (!query) return;
        for (d=e->defs;d;d=d->next) {
            if (d->kind!=kind || d->scope!=s) continue;
            if (kind==S_RENAME_CELL && !equal(id,TXT(ITEM(get(d->node,"arguments"),0),"value"))) continue;
            pp_remember(c->guards,&prior,condition(c,d->guard));
        }
        int level=pp_coverage(c->guards,prior,query);
        if (level) {
            V *site=ITEM(get(n,"arguments"),0);
            if (kind==S_LITHO) note(c,site,"semantic.litho.duplicate",lit("Duplicate LITHO FILE name"),level==2);
            else if (kind==S_DEVICE_PUSH)
                note(c,site,"semantic.device_layer.duplicate_push",lit("Repeated form of LVS PUSH DEVICES"),level==2);
            else if (kind==S_DEVICE_ANNOTATION)
                note(c,site,"semantic.device_layer.duplicate_annotation",lit("Duplicate LVS ANNOTATE DEVICES layer"),level==2);
            else note(c,site,"semantic.layout_edit.duplicate_cell",lit("Cell already has a rename declaration"),level==2);
        }
    } else if (kind==S_LAYOUT_CELL_LIST) {
        for (d=e->defs;d;d=d->next) if (d->kind==kind && d->scope==s && symbol_compatible(c,g,d->guard)) {
            error(c,ITEM(get(n,"arguments"),0),"semantic.cell_list.duplicate","Duplicate layout cell list"); break;
        }
    } else if (!s && kind!=S_PARAM && (!is_node(n,N_DfmSpec) || kind==S_PATTERN_MAP)) {
        static const char *const codes[]={"semantic.duplicate_layer","semantic.duplicate_variable","semantic.duplicate_macro",
            "semantic.duplicate_group","semantic.duplicate_rule"};
        PPPath *originals=NULL; int duplicate=0;
        for (d=e->defs;d;d=d->next) if (d->kind==kind && !d->scope) {
            /* A named DFM specification may share its name with a derived layer. */
            if (kind==S_LAYER && is_node(d->node,N_DfmSpec)) continue;
            if (kind==S_PATTERN_MAP && !g && !d->guard) {
                error(c,n,"semantic.duplicate_pattern_map","Duplicate pattern layer map"); break;
            }
            if (kind==S_ENABLE && symbol_compatible(c,g,d->guard)) {
                error(c,n,"semantic.preprocessor.duplicate_using","#USING KEYWORD FMACRO may only appear once"); break;
            }
            if (kind<S_PARAM && !g && !d->guard) {
                note(c,n,codes[kind],join(c->d,lit("Duplicate definition for "),id),1); duplicate=1; break;
            }
            /* A partial guarded VARIABLE override is not a definite repeat.
               Count only prior definitions confined to the current region. */
            if (kind==S_VAR && is_node(n,N_VariableDef) && is_node(d->node,N_VariableDef) &&
                pp_guaranteed(condition(c,g),condition(c,d->guard)))
                pp_remember(c->guards,&originals,condition(c,d->guard));
            if (is_node(n,N_LayerDef) && is_node(d->node,N_LayerDef))
                pp_remember(c->guards,&originals,condition(c,d->guard));
        }
        if (!duplicate && originals) {
            int level=pp_coverage(c->guards,originals,condition(c,g));
            if (kind==S_VAR) {
                if (level==2) note(c,n,codes[kind],join(c->d,lit("Duplicate variable definition for "),id),1);
            } else if (level) note(c,n,"semantic.duplicate_layer",lit("Duplicate original layer definition"),level==2);
        }
    }
    d=alloc_mem(c->d,sizeof(*d));
    *d=(Def){.next=e->defs,.node=n,.scope=s,.guard=g,.kind=kind,.scalar=NAN};
    e->defs=d;
    if (c->d->bindings && condition(c,g)) {
        static const char *const names[]={"layer","variable","macro","group","rule","parameter"};
        const char *type=kind<=S_PARAM ? names[kind] : kind==S_PATTERN_MAP ? "pattern_map" :
                         kind==S_LAYOUT_CELL_LIST ? "cell_list" : NULL;
        if (type) d->binding=bindings_define(c->d,e->id,type,n,s ? s->owner : NULL,g!=NULL);
        if (kind==S_PARAM && is_node(n,N_DMacro)) {
            d->flow=alloc_mem(c->d,sizeof(*d->flow));
            *d->flow=(FormalFlow){0};
        }
    }
    if (kind==S_MACRO || kind==S_LAYOUT_CELL_LIST) make_vertex(c,d,kind==S_MACRO ? GRAPH_MACRO : GRAPH_CELL);
}
static void scoped(Check *c,V *body,Task t,int collect) {
    V *n=t.n; Scope *s=scope(c,t.scope,n); size_t i; V *params;
    Role r=is_node(n,N_PropertyBlock) ? R_PROPERTY : R_LAYER;
    if (collect) {
        if (!t.scope && is_node(n,N_DMacro))
            s->layer_template=layer_template(c->d,&c->layer_plan,n,condition(c,t.guard));
        params=get(n,is_node(n,N_PropertyBlock) ? "properties" : "params");
        int duplicate=0;
        for (i=0;i<svrf_count(params);i++) {
            Str id=svrf_text(svrf_at(params,i));
            if (r==R_PROPERTY && !duplicate) {
                Name *prior=symbol(c,id,0);
                if (prior && prior->defs && prior->defs->scope==s) duplicate=1;
            }
            define(c,id,n,s,t.guard,S_PARAM);
        }
        if (duplicate) error(c,n,"semantic.device.duplicate_property","Duplicate name in PROPERTY list");
        if (is_node(n,N_PropertyBlock)) {
            const char *names[]={"B","D","G","NEG","POS","S"};
            for (i=0;i<sizeof(names)/sizeof(*names);i++) define(c,lit(names[i]),n,s,t.guard,S_PARAM);
        }
    }
    queue(c,body,s,t.guard,r);
}
static void branch(Check *c,Task t) {
    Guard *a=guard(c,t.guard,t.n,1),*b=guard(c,t.guard,t.n,0);
    if (b->logical) queue(c,get(t.n,"else_body"),t.scope,b,t.role);
    if (a->logical) queue(c,get(t.n,"then_body"),t.scope,a,t.role);
}
static int is_if(V *n) { return is_control(n); }
static int head(V *v,const char *s) { return equals(svrf_text(svrf_at(FN(v,"keywords"),0)),s); }
static int pattern_report(V *v) {
    V *k=get(v,"keywords");
    return svrf_count(k)==4 && head(v,"DFM") && equals(svrf_text(ITEM(k,1)),"PATTERN") &&
           equals(svrf_text(ITEM(k,2)),"MATCH") && equals(svrf_text(ITEM(k,3)),"REPORT");
}
static int contains(Str s,const char *needle) {
    size_t i,n=strlen(needle);
    for (i=0;i+n<=s.size;i++) if (!memcmp(s.data+i,needle,n)) return 1;
    return 0;
}
static Str thickness_layer(V *n) {
    V *layer=get(n,"layer");
    return TXT(layer,is_node(layer,N_LayerRef) ? "name" : "value");
}
static void collect_layout_edit(Check *c,Task t,V *kw,V *args) {
    PPRegion *query=condition(c,t.guard);
    if (!query || svrf_count(kw)!=3) return;
    int kind=layout_edit_head(t.n);
    if (kind==EDIT_RENAME_CELL) {
        Str id=TXT(ITEM(args,0),"value");
        if (!id.size || memchr(id.data,'$',id.size)) return;
        Scope *owner=macro_scope(t.scope);
        if (owner) {
            V *params=get(owner->owner,"params");
            Str key=upper(c->d,id);
            for (size_t i=0;i<svrf_count(params);i++) if (equal(key,svrf_text(ITEM(params,i)))) return;
        }
        define(c,id,t.n,owner,t.guard,S_RENAME_CELL);
    } else if (kind==EDIT_IGNORE_LAYER) {
        LayoutModes *m=layout_modes(c,t.scope,1);
        int inverse=is_node(ITEM(args,0),N_GeometryOption);
        int level=pp_coverage(c->guards,m->ignored[!inverse],query);
        if (level) note(c,ITEM(args,0),"semantic.layout_edit.inverse",
                        lit("Cannot mix normal and INVERSE LAYOUT IGNORE LAYER"),level==2);
        pp_remember(c->guards,&m->ignored[inverse],query);
    } else if (equals(svrf_text(ITEM(kw,1)),"RENAME") && equals(svrf_text(ITEM(kw,2)),"ALL") &&
               svrf_count(args)==1 && equals(svrf_text(ITEM(args,0)),"YES")) {
        pp_remember(c->guards,&layout_modes(c,t.scope,1)->rename_all,query);
    }
}
static void device_programs(Check *c,Task t,int collecting) {
    V *first=get(t.n,"property_specification"),*annotation=get(t.n,"annotation_program");
    if (!annotation && !is_node(first,N_PropertyBlock)) return;
    Scope *inputs=scope(c,t.scope,t.n);
    if (collecting) {
        V *pins=get(t.n,"pins");
        for (size_t i=0;i<svrf_count(pins);i++) {
            V *pin=ITEM(ITEM(pins,i),1);
            if (pin) define(c,svrf_text(pin),t.n,inputs,t.guard,S_PARAM);
        }
        if (annotation) {
            Scope *outputs=scope(c,inputs,annotation);
            V *names=get(first,"properties"),*layers=get(t.n,"annotation_layers");
            for (size_t i=0;i<svrf_count(names);i++)
                define(c,svrf_text(ITEM(names,i)),first,inputs,t.guard,S_PARAM);
            for (size_t i=0;i<svrf_count(layers);i++)
                define(c,TXT(ITEM(layers,i),"name"),t.n,outputs,t.guard,S_PARAM);
        }
    }
    queue(c,annotation,inputs,t.guard,R_PROPERTY);
    if (is_node(first,N_PropertyBlock)) queue(c,first,inputs,t.guard,R_PROPERTY);
}
static void remember_scalar(Check *c,Task t,V *args);
static void collect_scoped(Check *c,V *root,Scope *owner,Guard *path) {
    size_t base=c->n;
    queue(c,root,owner,path,R_GENERIC);
    while (c->n>base) {
        Task t=c->queue[--c->n]; V *v=t.n; SymbolKind k;
        if (v->type==SVRF_ARRAY) { children(c,t); continue; }
        if (is_if(v)) { branch(c,t); continue; }
        if (is_node(v,N_MacroCall)) {
            if (!t.scope || t.scope->layer_template || is_node(t.scope->owner,N_RuleCheckBlock))
                layer_macro_call(c->d,&c->layer_plan,t.scope ? t.scope->layer_template : NULL,v,t.scope,condition(c,t.guard));
            continue;
        }
        if (is_node(v,N_Program)||is_node(v,N_EncryptedBlock)||is_node(v,N_TvfScript)||is_node(v,N_IfExpr)) { children(c,t); continue; }
        if (is_node(v,N_PropertyBlock)) { scoped(c,get(v,"body"),t,1); continue; }
        if (is_node(v,N_PropertyDeclaration) && t.scope) {
            V *names=get(v,"properties");
            Scope *outer=t.scope->parent;
            int exported=outer && is_node(outer->owner,N_Device) &&
                         get(outer->owner,"property_specification")==t.scope->owner && get(outer->owner,"annotation_program");
            for (size_t i=0;i<svrf_count(names);i++) {
                Str name=svrf_text(ITEM(names,i));
                define(c,name,v,t.scope,t.guard,S_PARAM);
                if (exported) define(c,name,v,outer,t.guard,S_PARAM);
            }
            continue;
        }
        if (is_node(v,N_Device)) { device_programs(c,t,1); continue; }
        if (!t.scope && is_node(v,N_Directive) && head(v,"LVS") &&
            equals(svrf_text(svrf_at(get(v,"keywords"),1)),"COMPARE") &&
            equals(svrf_text(svrf_at(get(v,"keywords"),2)),"CASE")) {
            PPRegion *r=condition(c,t.guard);
            if (!r) continue;
            V *fields=get(v,"keywords");
            if (equals(svrf_text(svrf_at(fields,3)),"STRICT")) continue;
            size_t first=3;
            if (svrf_count(fields)==3) { fields=get(v,"arguments"); first=0; }
            for (size_t i=first;i<svrf_count(fields);i++) {
                Str key=svrf_text(svrf_at(fields,i));
                int all=equals(key,"YES"),types=all || equals(key,"TYPES"),models=all || equals(key,"SUBTYPES");
                if (all || equals(key,"NAMES")) pp_remember(c->guards,&c->case_names,r);
                if (types) pp_remember(c->guards,&c->case_types,r);
                if (models) pp_remember(c->guards,&c->case_subtypes,r);
                if (types || models) pp_remember(c->guards,&c->case_either,r);
            }
            continue;
        }
        if (is_node(v,N_Directive) && head(v,"LVS") && device_layer_head(v)==DL_PUSH) {
            Str option=TXT(ITEM(get(v,"arguments"),0),"kind");
            int separate=equals(option,"SEPARATE PROPERTIES YES") || equals(option,"SEPARATE PROPERTIES YES AGF") ||
                         equals(option,"SEPARATE PROPERTIES NO");
            define(c,lit(separate ? "LVS PUSH DEVICES SEPARATE PROPERTIES" : "LVS PUSH DEVICES"),
                   v,t.scope,t.guard,S_DEVICE_PUSH);
            continue;
        }
        if (c->d->semantic_features&HAS_NAME_VARIABLES) {
            if (is_node(v,N_Directive)) {
                V *args=get(v,"arguments"); size_t count=string_name_fields(args,result_control(v));
                for (size_t j=0;j<count;j++) if (is_node(svrf_at(args,j),N_TraceName)) watch_string_var(c,ITEM(args,j));
            } else if (is_node(v,N_VariableDef)) {
                V *values=get(v,"values"),*alias=ITEM(values,0);
                if (svrf_count(values)==1 && is_node(alias,N_LayerRef)) watch_string_var(c,alias);
            }
        }
        if (is_node(v,N_Directive) && head(v,"LAYOUT")) {
            V *kw=get(v,"keywords"),*args=get(v,"arguments");
            collect_layout_edit(c,t,kw,args);
            size_t nk=svrf_count(kw);
            if (!t.scope && equals(svrf_text(nk>1 ? svrf_at(kw,1) : svrf_at(args,0)),"PLACE") &&
                equals(svrf_text(nk>2 ? svrf_at(kw,2) : svrf_at(args,2-nk)),"CELL") && condition(c,t.guard))
                pp_remember(c->guards,&c->layout_place,condition(c,t.guard));
            if (cell_list_head(v)==CELL_LIST_DECLARE) {
                V *site=ITEM(args,0); Str id=cell_list_value(site); Scope *local=local_list_scope(c,t.scope,site);
                if (local || (!t.scope && valid_cell_list_name(id))) define(c,id,v,local,t.guard,S_LAYOUT_CELL_LIST);
            }
        }
        if (is_node(v,N_Directive) && head(v,"DFM")) {
            V *keys=get(v,"keywords");
            if (dfm_spec_contour_head(v)) {
                define(c,TXT(ITEM(get(v,"arguments"),0),"value"),v,t.scope,t.guard,S_CONTOUR_SPEC);
                continue;
            }
            if (svrf_count(keys)==3 && equals(svrf_text(ITEM(keys,1)),"SPEC") && equals(svrf_text(ITEM(keys,2)),"EXTEND")) {
                V *first=ITEM(get(v,"arguments"),0);
                if (first) define(c,TXT(first,is_node(first,N_StringLiteral) ? "value" : "name"),v,t.scope,t.guard,S_EXTEND_SPEC);
                continue;
            }
        }
        if (is_node(v,N_Directive) && head(v,"LITHO") && equals(svrf_text(ITEM(get(v,"keywords"),1)),"FILE")) {
            define(c,TXT(ITEM(get(v,"arguments"),0),"value"),v,macro_scope(t.scope),t.guard,S_LITHO);
            continue;
        }
        if (is_node(v,N_PexThickness)) {
            if (equals(TXT(v,"kind"),"EQN") && !get(v,"ronly")) define(c,thickness_layer(v),v,t.scope,t.guard,S_THICKNESS_EQN);
            continue;
        }
        if (is_node(v,N_Directive) && head(v,"#USING") && equals(svrf_text(svrf_at(get(v,"keywords"),1)),"KEYWORD") &&
            svrf_count(get(v,"arguments"))==1 && equals(svrf_text(svrf_at(get(v,"arguments"),0)),"FMACRO")) {
            define(c,lit("#USING FMACRO"),v,NULL,t.guard,S_ENABLE); continue;
        }
        if (!t.scope && is_node(v,N_Directive) && head(v,"#USING") && equals(svrf_text(svrf_at(get(v,"keywords"),1)),"REGEXP") &&
            svrf_count(get(v,"arguments"))==1 && equals(svrf_text(svrf_at(get(v,"arguments"),0)),"GROUP") && condition(c,t.guard))
            pp_remember(c->guards,&c->group_regex,condition(c,t.guard));
        if (dfm_random_head(v)) continue;
        if (is_node(v,N_DfmSpec) && equals(TXT(v,"kind"),"PATTERN MATCH")) k=S_PATTERN_MAP;
        else if (is_node(v,N_DfmSpec) && equals(TXT(v,"kind"),"VIA") && equals(TXT(v,"variant"),"REDUNDANCY COUNT")) k=S_VIA_COUNT;
        else if (is_node(v,N_DfmSpec) && equals(TXT(v,"kind"),"VIA") && equals(TXT(v,"variant"),"REDUNDANCY")) k=S_VRA;
        else if (is_node(v,N_LayerAssignment)||is_node(v,N_LayerDef)||is_node(v,N_DfmSpec)) k=S_LAYER;
        else if (is_node(v,N_VariableDef)) {
            k=S_VAR;
            /* Only DMACRO, not a rule check, gives VARIABLE local scope. */
            if (t.scope && is_node(t.scope->owner,N_RuleCheckBlock)) t.scope=macro_scope(t.scope);
        }
        else if (is_node(v,N_DMacro)) k=S_MACRO;
        else if (is_node(v,N_RuleCheckBlock)) k=S_RULE;
        else if (is_node(v,N_Group)) k=S_GROUP;
        else continue;
        define(c,TXT(v,"name"),v,t.scope,t.guard,k);
        if (!t.scope && (k==S_VAR || k==S_RULE || is_node(v,N_LayerDef) || is_node(v,N_LayerAssignment)))
            c->caller_symbols=1;
        if (t.scope && t.scope->layer_template && is_node(v,N_LayerAssignment) && TXT(v,"name").size) {
            Name *entry=symbol(c,TXT(v,"name"),0);
            layer_template_assignment(c->d,t.scope->layer_template,v,entry->defs,condition(c,t.guard));
        }
        /* A later PRECISION declaration may govern an earlier operation. */
        if (k==S_VAR) remember_scalar(c,t,get(v,"values"));
        if (k==S_MACRO || k==S_RULE) scoped(c,get(v,"body"),t,1);
    }
}
static Guard *layer_guard(Check *c,PPRegion *region) {
    if (region==c->base) return NULL;
    Guard *g=alloc_mem(c->d,sizeof(*g));
    *g=(Guard){.logical=region};
    return g;
}
static void collect(Check *c,V *root) {
    collect_scoped(c,root,NULL,NULL);
    for (LayerOutput *out=layer_outputs(c->d,c->layer_plan,c->guards);out;out=out->next) {
        LayerBinding target=out->target;
        Def *source=out->source,*assignment;
        Guard *g=layer_guard(c,out->instance.region);
        if (target.local) {
            Def **list=private_layer(c->d,target,1);
            assignment=alloc_mem(c->d,sizeof(*assignment));
            *assignment=(Def){.next=*list,.node=source->node,.kind=S_LAYER,.guard=g,.scalar=NAN};
            *list=assignment;
        } else {
            V *instance=node(c->d,N_LayerAssignment,svrf_node_span(target.site));
            field(instance,"name",strv(c->d,target.name));
            field(instance,"expression",get(source->node,"expression"));
            define(c,target.name,instance,out->instance.scope,g,S_LAYER);
            assignment=name_key(c,target.name,0)->defs;
        }
        out->instance.assignment=assignment;
        out->instance.next=source->instances;
        source->instances=&out->instance;
    }
}
static int skip(Str name,int expression) {
    static const char *const names[]={
#include "skip_names.inc"
    };
    static const char *const prefixes[]={"ANGLE","LENGTH","OPPOSITE"};
    size_t i,lo=0,hi=sizeof(names)/sizeof(*names);
    if (!name.size || name.data[0]=='$') return 1;
    for (i=0;i<name.size;i++) if (strchr("*?[]\\/:",name.data[i])) return 1;
    if (!expression) return 0;
    for (i=0;i<3;i++) {
        size_t n=strlen(prefixes[i]),j;
        if (name.size<=n || memcmp(name.data,prefixes[i],n)) continue;
        for (j=n;j<name.size && digit_((unsigned char)name.data[j]);j++) {}
        if (j==name.size) return 1;
    }
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2,n=strlen(names[mid]);
        int cmp=memcmp(name.data,names[mid],name.size<n ? name.size : n);
        if (cmp==0) cmp=name.size<n ? -1 : name.size!=n;
        if (cmp==0) return 1;
        if (cmp<0) hi=mid; else lo=mid+1;
    }
    return 0;
}
#define BIT(k) (1u<<(k))
/* A rule-check group is not a layer, a macro parameter or a scalar. */
#define LAYER_REFS (BIT(S_LAYER)|BIT(S_PARAM))
#define REFS (LAYER_REFS|BIT(S_VAR))
/* Return whether reachable definitions cover every remaining choice. Key a
   choice by the conditional occurrence, not just by its macro's spelling. */
static Guard *undecided(Guard *a,Guard *g) {
    for (;a;a=a->parent) {
        Guard *b;
        for (b=g;b && b->key!=a->key;b=b->parent) {}
        if (!b) break;
    }
    return a;
}
static int covers(Check *c,Name *e,Scope *s,Guard *g,unsigned kinds) {
    typedef struct Proof { struct Proof *next; V *key; unsigned sides; } Proof;
    Def *d; Proof **table;
    size_t count=0,cap=8; int found=0; Mark scratch;
    for (d=e ? e->defs : NULL;d;d=d->next) {
        if (!(kinds&BIT(d->kind)) || !visible(s,d->scope) || !compatible(g,d->guard)) continue;
        if (!undecided(d->guard,g)) return 1;
        count++;
    }
    if (count<2) return 0;
    scratch=arena_mark(c->d);
    while (cap<count) cap=doubled(c->d,cap,sizeof(*table));
    table=alloc_array(c->d,cap,sizeof(*table)); memset(table,0,cap*sizeof(*table));
    /* Each conditional occurrence has a unique parent path in the syntax
       tree. Cover both sides of it and its parent is covered in turn. */
    for (d=e->defs;d && !found;d=d->next) {
        Guard *a;
        if (!(kinds&BIT(d->kind)) || !visible(s,d->scope) || !compatible(g,d->guard)) continue;
        for (a=undecided(d->guard,g);a;a=undecided(a->parent,g)) {
            size_t bucket=((uintptr_t)a->key>>4)&(cap-1); unsigned side=1u<<a->yes; Proof *p;
            for (p=table[bucket];p && p->key!=a->key;p=p->next) {}
            if (!p) { p=alloc_mem(c->d,sizeof(*p)); *p=(Proof){table[bucket],a->key,0}; table[bucket]=p; }
            if (p->sides&side) break;
            p->sides|=side; if (p->sides!=3) break;
        }
        found=a==NULL;
    }
    arena_reset(c->d,scratch); return found;
}
static int contour_has_output(Doc *d,V *spec,Str output) {
    V *args=get(spec,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (is_node(arg,N_GeometryOption) && equals(TXT(arg,"kind"),"OUTPUT") &&
            equal(upper(d,TXT(ITEM(get(arg,"arguments"),0),"value")),output)) return 1;
    }
    return 0;
}

static int symbol_cover_for(Check *c,Name *e,Task use,unsigned kinds,size_t before,Str output) {
    PPRegion *query=condition(c,use.guard); PPPath *paths=NULL; int status=0;
    Mark scratch=arena_mark(c->d);
    for (Def *d=e ? e->defs : NULL;d;d=d->next) {
        if (!(kinds&BIT(d->kind)) || !visible(use.scope,d->scope)) continue;
        if (output.size && !contour_has_output(c->d,d->node,output)) continue;
        if (d->kind==S_VAR && !is_node(d->node,N_LocalSvrf) && svrf_node_span(d->node).end.byte>before) continue;
        PPRegion *r=condition(c,d->guard);
        if (!r || !pp_compatible(r,query)) continue;
        if (pp_guaranteed(r,query)) { status=2; break; }
        pp_remember(c->guards,&paths,r);
    }
    if (!status && paths) status=pp_coverage(c->guards,paths,query);
    arena_reset(c->d,scratch); return status;
}
static int symbol_cover(Check *c,Name *e,Task use,unsigned kinds,size_t before) {
    return symbol_cover_for(c,e,use,kinds,before,lit(""));
}
static void dependency(Check *c,Def *from,Def *to,V *site,Guard *use);
static void check_reference(Check *c,Task t,Str name,unsigned kinds,const char *cod,int named);
/* Reuse the operand roles determined while checking the macro body. The
   same reference may resolve to a different assignment at every call. */
static void bound_dependencies(Check *c,Task t,Str name) {
    Str key=upper(c->d,name);
    for (LayerInstance *inst=t.assignment->instances;inst;inst=inst->next) {
        LayerBinding binding=layer_binding(inst->frame,key,is_node(t.n,N_StringLiteral));
        if (!binding.name.size) continue;
        PPRegion *active=pp_intersect(c->guards,inst->region,condition(c,t.guard));
        if (!active) continue;
        Def **locals=binding.local ? private_layer(c->d,binding,0) : NULL;
        Name *entry=locals ? NULL : name_key(c,binding.name,0);
        Def *targets=locals ? *locals : entry ? entry->defs : NULL;
        Scope *scope_=binding.local ? NULL : inst->scope;
        V *site=binding.local && !locals ? t.n : binding.site;
        Guard *guard=layer_guard(c,active);
        if (c->caller_symbols && binding.reported && !*binding.reported && !macro_scope(inst->scope)) {
            size_t before=c->d->nd;
            Task actual={.n=binding.site,.scope=inst->scope,.guard=guard,.role=R_LAYER};
            Str spelling=TXT(binding.site,is_node(binding.site,N_StringLiteral) ? "value" : "name");
            check_reference(c,actual,spelling,REFS,"semantic.reference.undefined",0);
            if (before!=c->d->nd) *binding.reported=1;
        }
        for (Def *d=targets;d;d=d->next) {
            if (!is_node(d->node,N_LayerAssignment) || (!locals && d->scope!=scope_) ||
                !symbol_compatible(c,d->guard,guard)) continue;
            make_vertex(c,inst->assignment,GRAPH_ASSIGNMENT);
            make_vertex(c,d,GRAPH_ASSIGNMENT);
            dependency(c,inst->assignment,d,site,guard);
        }
    }
}
/* Project the validator's candidate set before policy filtering. A guaranteed
   local hides outer declarations; partial overrides retain fallback edges. */
static unsigned candidate_rank(Check *c,Task t,Def *d,unsigned kinds,size_t before,int original) {
    if (!d->binding || !(kinds&BIT(d->kind)) || !visible(t.scope,d->scope) ||
        (original && !is_node(d->node,N_LayerDef)) || !symbol_compatible(c,d->guard,t.guard)) return 0;
    if (d->kind==S_VAR && !is_node(d->node,N_LocalSvrf) &&
        svrf_node_span(d->node).end.byte>before) return 0;
    unsigned rank=1;
    if (d->kind==S_PARAM || (d->kind==S_VAR && t.role==R_SCALAR) ||
        (d->kind==S_LAYER && t.role==R_LAYER)) rank++;
    if (d->scope) rank+=2;
    return rank;
}

/* A parameter becomes an input only when its body consumes it. Drain after
   collecting all calls, so definition order and recursive forwarding do not
   require text expansion. Each (formal, role) can be activated only once. */
static void activate_input(Check *c,FormalFlow *flow,Role role) {
    if (role==R_DIRECTIVE) role=R_SCALAR;
    if ((role!=R_LAYER && role!=R_SCALAR) || (flow->roles&BIT(role))) return;
    flow->roles|=BIT(role);
    Activation *pending=alloc_mem(c->d,sizeof(*pending));
    *pending=(Activation){c->pending_inputs,flow,role};
    c->pending_inputs=pending;
}

static void record_use(Check *c,Task t,Name *entry,Str name,unsigned kinds,
                       size_t before,const char *status,int original) {
    if (!c->d->bindings || !condition(c,t.guard)) return;
    const char *role=kinds==BIT(S_MACRO) ? "macro" : kinds==BIT(S_VAR) ? "scalar" :
        t.role==R_SCALAR || t.role==R_DIRECTIVE ? "scalar" :
        t.role==R_LAYER || kinds==LAYER_REFS ? "layer" :
        t.role==R_PROPERTY ? "property" : "generic";
    size_t count=0;
    unsigned floor=1;
    Def *head=entry ? entry->defs : NULL;
    for (Def *d=head;d;d=d->next) {
        unsigned rank=candidate_rank(c,t,d,kinds,before,original);
        if (rank<floor) continue;
        count++;
        if (rank>floor && pp_guaranteed(condition(c,d->guard),condition(c,t.guard))) floor=rank;
    }
    size_t *targets=count ? alloc_array(c->d,count,sizeof(*targets)) : NULL;
    size_t first=count;
    for (Def *d=head;d;d=d->next) {
        if (candidate_rank(c,t,d,kinds,before,original)<floor) continue;
        targets[--first]=d->binding-1;
        if (d->flow) activate_input(c,d->flow,t.role);
    }
    V *owner=t.owner ? t.owner : t.assignment ? t.assignment->node : t.scope ? t.scope->owner : NULL;
    bindings_use(c->d,entry ? entry->id : upper(c->d,name),role,status,t.n,owner,
                 count ? targets+first : NULL,count-first,t.guard!=NULL);
}

static void check_reference(Check *c,Task t,Str name,unsigned kinds,const char *cod,int named) {
    Name *e; Def *d;
    int reachable=0,visible_def=0,local=0,future=0,ready=0,macro_body=0,prior;
    Scope *s;
    const char *code=cod,*prefix="Unknown reference ";
    if (t.role==R_LITERAL || !name.size) return;
    if (t.assignment && t.assignment->instances && t.role==R_LAYER && kinds==REFS)
        bound_dependencies(c,t,name);
    e=symbol(c,name,0);
    for (s=t.scope;s;s=s->parent) if (is_node(s->owner,N_DMacro)) macro_body=1;
    for (d=e ? e->defs : NULL;d;d=d->next) if (kinds&BIT(d->kind)) {
        if (!visible(t.scope,d->scope)) {
            /* Operation placeholders and device inputs are not local definitions
               of the layer or variable referenced outside their owner. */
            if (!is_node(d->scope->owner,N_DRCOp) && !is_node(d->node,N_Device)) local=1;
            continue;
        }
        visible_def=1;
        if (symbol_compatible(c,d->guard,t.guard)) {
            reachable=1;
            /* Only same-scope layer operands can lead back to this assignment. */
            if (t.assignment && t.role==R_LAYER && kinds==REFS && d->scope==t.assignment->scope &&
                is_node(d->node,N_LayerAssignment)) {
                make_vertex(c,t.assignment,GRAPH_ASSIGNMENT);
                make_vertex(c,d,GRAPH_ASSIGNMENT);
                dependency(c,t.assignment,d,t.n,t.guard);
            }
            if (!macro_body && d->kind==S_VAR && !is_node(d->node,N_LocalSvrf) &&
                svrf_node_span(d->node).end.byte>svrf_node_span(t.n).begin.byte) future=1;
            else ready=1;
        }
    }
    size_t before=macro_body ? SIZE_MAX : svrf_node_span(t.n).begin.byte;
    prior=ready ? symbol_cover(c,e,t,kinds,before) : 0;
    if (prior==2) {
        record_use(c,t,e,name,kinds,before,"bound",0);
        return;
    }
    if (!named && !visible_def && !local && kinds!=BIT(S_VAR) && !is_node(t.n,N_StringLiteral) &&
        skip(upper(c->d,name),kinds==REFS)) return;
    const char *status="unresolved";
    if (reachable && (prior==1 || symbol_cover(c,e,t,kinds,SIZE_MAX)!=2)) { code="semantic.reference.conditional"; prefix="Conditionally defined reference "; status="conditional"; }
    else if (!reachable && visible_def) { code="semantic.reference.unavailable_branch"; prefix="Reference defined in the other branch "; status="unavailable_branch"; }
    else if (future) { code="semantic.variable.before_definition"; prefix="Variable used before its declaration: "; status="before_definition"; }
    else if (local) { code="semantic.reference.local_scope_only"; status="out_of_scope"; }
    else if ((t.role==R_SCALAR||t.role==R_DIRECTIVE) && kinds==REFS) code="semantic.reference.scalar_undefined";
    record_use(c,t,e,name,kinds,before,status,0);
    if (!cod) return; /* Index-only lookup of a caller operand. */
    note(c,t.n,code,join(c->d,lit(prefix),name),future && !ready);
    c->d->diag[c->d->nd-1].symbol=name;
    c->d->diag[c->d->nd-1].reference_context=t.role==R_SCALAR||t.role==R_DIRECTIVE ? "scalar" :
        t.role==R_PROPERTY ? "property_expression" : t.role==R_LAYER ? "layer" : "generic";
}
static void reference(Check *c,Task t,Str name,unsigned kinds,const char *cod) {
    check_reference(c,t,name,kinds,cod,0);
}
static void device_layer_reference(Check *c,Task t,V *site,const char *code) {
    t.n=site;
    reference(c,t,svrf_text(site),LAYER_REFS,code);
}
static void dependency(Check *c,Def *from,Def *to,V *site,Guard *use) {
    dependency_edge(c->d,&c->graph,from->vertex,to->vertex,site,condition(c,use),condition(c,to->guard));
}
static void layer_definition_check(Check *c,Task t) {
    V *n=t.n,*members=get(n,"numbers"); Def *owner=NULL;
    if (!TXT(n,"name").size) error(c,n,"semantic.layer.name","Expected a nonempty original layer name");
    if (!svrf_count(members)) error(c,n,"semantic.layer.missing_member","An original layer needs at least one member");
    for (size_t i=0;i<svrf_count(members);i++) {
        V *site=ITEM(members,i); Str val=svrf_text(site);
        if (svrf_typeof(site)==SVRF_NUMBER) {
            Str digits=layer_digits(val);
            if (!digits.size || !in_layer_range(digits)) error(c,site,"semantic.layer.number","Original layer ID must be an integer from 0 to 1048575");
            continue;
        }
        if (contains(val,"$")) continue;
        if (!owner) {
            Name *name=symbol(c,TXT(n,"name"),0);
            for (owner=name ? name->defs : NULL;owner && owner->node!=n;owner=owner->next) {}
        }
        Name *name=symbol(c,val,0); PPPath *paths=NULL;
        for (Def *d=name ? name->defs : NULL;d;d=d->next) {
            if (!is_node(d->node,N_LayerDef) || !visible(t.scope,d->scope) || !symbol_compatible(c,t.guard,d->guard)) continue;
            pp_remember(c->guards,&paths,condition(c,d->guard));
            if (owner) { make_vertex(c,owner,GRAPH_LAYER); make_vertex(c,d,GRAPH_LAYER); dependency(c,owner,d,site,t.guard); }
        }
        int level=pp_coverage(c->guards,paths,condition(c,t.guard));
        if (c->d->bindings) {
            Task member=t;
            member.n=site; member.owner=n; member.role=R_LAYER;
            record_use(c,member,name,val,BIT(S_LAYER),SIZE_MAX,
                       level==2 ? "bound" : level ? "conditional" : "unresolved",1);
        }
        if (level<2) note(c,site,"semantic.layer.member",lit("Member does not resolve to an original layer on every active path"),!level);
    }
}
typedef struct { V *params; int dependent; } Placeholder;
static int macro_placeholder(void *ctx,V *ref,double *value) {
    Placeholder *p=ctx; Str name=svrf_text(svrf_field(ref,"name"));
    (void)value;
    for (size_t i=0;i<svrf_count(p->params);i++) if (equal(name,svrf_text(svrf_at(p->params,i)))) { p->dependent=1; return -1; }
    return 0;
}
static unsigned char *assertion_call(Check *c,Task t,V *macro);
static void connect_inputs(Check *c,Task t,Def *macro,V *args) {
    PPRegion *active=pp_intersect(c->guards,condition(c,t.guard),condition(c,macro->guard));
    if (!active) return;
    Guard *g=layer_guard(c,active);
    V *params=get(macro->node,"params");
    for (size_t i=0;i<svrf_count(params);i++) {
        V *arg=ITEM(args,i);
        if (!is_node(arg,N_LayerRef) && !is_node(arg,N_MacroNumericArgument)) continue;
        Name *entry=symbol(c,svrf_text(ITEM(params,i)),0);
        for (Def *p=entry ? entry->defs : NULL;p;p=p->next) {
            if (!p->flow || p->node!=macro->node) continue;
            QueuedUse *input=alloc_mem(c->d,sizeof(*input));
            *input=(QueuedUse){p->flow->inputs,{.n=arg,.scope=t.scope,.guard=g,.owner=t.owner}};
            p->flow->inputs=input;
            break;
        }
    }
}

static void resolve_inputs(Check *c) {
    while (c->pending_inputs) {
        Activation *pending=c->pending_inputs;
        c->pending_inputs=pending->next;
        for (QueuedUse *input=pending->flow->inputs;input;input=input->next) {
            Task t=input->task;
            if (pending->role!=R_SCALAR && is_node(t.n,N_MacroNumericArgument)) continue;
            c->assignment=NULL;
            c->owner=t.owner;
            queue(c,t.n,t.scope,t.guard,pending->role);
            while (c->n) {
                Task next=c->queue[--c->n];
                if (is_node(next.n,N_LayerRef))
                    check_reference(c,next,TXT(next.n,"name"),REFS,NULL,0);
                else children(c,next);
            }
        }
    }
}

static void macro_call(Check *c,Task t,int device) {
    Str id=TXT(t.n,device ? "cmacro" : "name"); Name *e=symbol(c,id,0); Def *d;
    size_t count=svrf_count(get(t.n,device ? "cmacro_args" : "arguments")),min=SIZE_MAX,first=SIZE_MAX;
    int mismatch=0,match=0,declared=0;
    Scope *owner_scope=macro_scope(t.scope);
    Placeholder formals={.params=owner_scope ? get(owner_scope->owner,"params") : NULL};
    NumericCall *record=NULL; size_t before=c->d->nd;
    V *args=get(t.n,device ? "cmacro_args" : "arguments");
    Def *only=NULL;
    for (d=e ? e->defs : NULL;d;d=d->next) if (d->kind==S_MACRO) {
        only=declared ? NULL : d;
        declared=1;
        if (!only) break;
    }
    unsigned char *asserted=NULL;
    if (!device && !owner_scope && only && !only->guard && equals(TXT(t.n,"kind"),"CMACRO") &&
        count==svrf_count(get(only->node,"params")) && dfm_assert_only(only->node))
        asserted=assertion_call(c,t,only->node);
    for (size_t i=0;i<count;i++) {
        V *arg=ITEM(args,i);
        if (is_node(arg,N_MacroNumericArgument)) {
            if (asserted && asserted[i]) continue; /* Already checked in the caller's scalar scope. */
            double value; checked_macro_number(c->d,get(arg,"expression"),&value,macro_placeholder,&formals);
        } else if (arg->type==SVRF_NODE && !is_node(arg,N_LayerRef) && !is_node(arg,N_StringLiteral) && !is_node(arg,N_NumberLiteral)) {
            if (!signed_macro_literal(c->d,arg)) error(c,arg,"semantic.macro.argument_expression","Enclose a macro numeric expression in parentheses");
        }
    }
    if ((c->d->semantic_features&HAS_MACRO_NUMBERS) && before==c->d->nd) {
        if (!c->numeric_calls) c->numeric_calls=macro_numbers_new(c->d,c->guards);
        record=macro_numbers_record(c->numeric_calls,t.n,args,owner_scope ? owner_scope->owner : NULL,
                                    t.guard,condition(c,t.guard),formals.dependent);
    }
    for (d=e ? e->defs : NULL;d;d=d->next) if (d->kind==S_MACRO && symbol_compatible(c,d->guard,t.guard)) {
        Scope *owner=t.scope;
        size_t len=svrf_count(get(d->node,"params")); if (first==SIZE_MAX) first=len;
        if (c->d->bindings && len && (len==count || (device && count>len))) connect_inputs(c,t,d,args);
        if (record && (count==len || (device && count>len))) macro_numbers_target(c->numeric_calls,record,d->node,d->guard,condition(c,d->guard));
        if (len<min) min=len;
        if (len!=first) mismatch=1;
        if (len==count) match=1;
        while (owner && !is_node(owner->owner,N_DMacro)) owner=owner->parent;
        if (owner) {
            Name *src=symbol(c,TXT(owner->owner,"name"),0); Def *srcdef;
            for (srcdef=src ? src->defs : NULL;srcdef;srcdef=srcdef->next) if (srcdef->vertex && srcdef->node==owner->owner) {
                dependency(c,srcdef,d,t.n,t.guard); break;
            }
        }
    }
    if (!declared) {
        record_use(c,t,e,id,BIT(S_MACRO),SIZE_MAX,"unresolved",0);
        if (c->numeric_calls) macro_numbers_external(c->numeric_calls);
        error(c,t.n,device ? "semantic.device.undefined_cmacro" : "semantic.macro.undefined","Undefined macro");
    }
    else {
        reference(c,t,id,BIT(S_MACRO),"semantic.macro.undefined");
        if (min!=SIZE_MAX && !match && (!device||count<min)) error(c,t.n,"semantic.macro.argument_count","Incorrect macro argument count");
        else if (!device && mismatch && match) note(c,t.n,"semantic.macro.conditional_argument_count",lit("Argument count does not fit all reachable definitions"),0);
    }
    if (!device && equals(TXT(t.n,"kind"),"FMACRO") && symbol_cover(c,symbol(c,lit("#USING FMACRO"),0),t,BIT(S_ENABLE),SIZE_MAX)!=2)
        note(c,t.n,"semantic.macro.fmacro_not_enabled",lit("FMACRO requires #USING KEYWORD FMACRO"),0);
}
static void finish_number_calls(Check *c,V *statements) {
    if (!c->numeric_calls) return;
    Name *e=symbol(c,lit("#USING FMACRO"),0);
    for (Def *d=e ? e->defs : NULL;d;d=d->next) if (d->kind==S_ENABLE) {
        PPRegion *r=condition(c,d->guard); if (r) macro_numbers_enable(c->numeric_calls,d->guard,r);
    }
    macro_numbers_finish(c->numeric_calls,statements);
}
static int produces(V *listval) {
    size_t i;
    for (i=0;i<svrf_count(listval);i++) {
        V *v=ITEM(listval,i); Kind k=((Node *)v)->kind;
        if ((k>=N_BinaryOp && k<=N_DRCOp && k!=N_Constraint)||k==N_MacroCall) return 1;
        if (k==N_Directive && pattern_report(v)) return 1;
        if ((is_if(v)||k==N_IfExpr) && (produces(get(v,"then_body"))||produces(get(v,"else_body")))) return 1;
        if (k==N_EncryptedBlock && (equals(TXT(v,"parse_status"),"opaque") || produces(get(v,"body")))) return 1;
        if (k==N_IfExpr) {
            V *branches=get(v,"elseifs"); size_t j;
            for (j=0;j<svrf_count(branches);j++) if (produces(ITEM(ITEM(branches,j),1))) return 1;
        }
    }
    return 0;
}
static int in_rule_or_macro(Scope *s) {
    while (s && !is_node(s->owner,N_RuleCheckBlock) && !is_node(s->owner,N_DMacro)) s=s->parent;
    return s!=NULL;
}
static int rdb_state(Check *c,Task t,int target) {
    for (Scope *s=t.scope;s;s=s->parent)
        if (is_node(s->owner,N_DMacro)) return 0; /* Defaults apply at macro expansion. */
    RdbDefaults *settings=t.scope ? t.scope->defaults : c->defaults;
    return rdb_file_state(c->d,settings,target,c->guards,condition(c,t.guard));
}
static void rdb_default(Check *c,Task t,V *where,int target) {
    int state=rdb_state(c,t,target);
    if (state==RDB_NO_FILE) error(c,where,"semantic.rdb.missing_destination","No preceding default supplies the RDB filename");
    else if (state&RDB_NO_FILE) note(c,where,"semantic.rdb.conditional_destination",lit("The RDB filename is defined only on some branches"),0);
}
static void ascii_output(Check *c,Task t,V *dest) {
    Str path=TXT(dest,"value");
    int in_rule=0;
    for (Scope *s=t.scope;s;s=s->parent) {
        if (is_node(s->owner,N_DMacro)) return;
        if (is_node(s->owner,N_RuleCheckBlock)) in_rule=1;
    }
    if (!in_rule || memchr(path.data,'$',path.size)) return;
    /* Filenames are case-sensitive literal keys, unlike SVRF symbol names. */
    Name *e=name_key(c,join(c->d,lit(":ascii output:"),path),1);
    if (covers(c,e,NULL,t.guard,BIT(S_ASCII_OUTPUT))) {
        error(c,dest,"semantic.rdb.duplicate_output","An earlier ASCII operation uses this output file"); return;
    }
    for (Def *d=e->defs;d;d=d->next) if (compatible(d->guard,t.guard)) {
        note(c,dest,"semantic.rdb.conditional_output",lit("An earlier branch may use this ASCII output file"),0); break;
    }
    Def *mark=alloc_mem(c->d,sizeof(*mark));
    *mark=(Def){.next=e->defs,.node=dest,.guard=t.guard,.kind=S_ASCII_OUTPUT,.scalar=NAN}; e->defs=mark;
}
struct DefCheck { Check *c; Task t; Str local; int global; };
void def_value(DefCheck *ctx,V *v,int scalar) {
    queue(ctx->c,v,ctx->t.scope,ctx->t.guard,scalar ? R_SCALAR : R_LAYER);
}
int def_variable(DefCheck *ctx,Str id) {
    Check *c=ctx->c; Name *e=symbol(c,id,0),earlier={0};
    if (!e) return 0;
    size_t start=svrf_node_span(ctx->t.n).begin.byte;
    Mark scratch=arena_mark(c->d);
    for (Def *v=e->defs;v;v=v->next) {
        if (v->kind!=S_VAR || svrf_node_span(v->node).begin.byte>=start) continue;
        Def *copy=alloc_mem(c->d,sizeof(*copy)); *copy=*v; copy->next=earlier.defs; earlier.defs=copy;
    }
    int found=covers(c,&earlier,ctx->t.scope,ctx->t.guard,BIT(S_VAR));
    arena_reset(c->d,scratch); return found;
}
int def_number(Doc *d,V *v,double *out) { return is_node(v,N_NumberLiteral) && numeric(d,v,out); }
V *def_slot(DefCheck *ctx,const char *space,Str key,V *set) {
    Doc *d=ctx->c->d;
    Name *e=name_key(ctx->c,join(d,join(d,ctx->local,lit(space)),key),set!=NULL);
    V *old=e && e->defs ? e->defs->node : NULL;
    if (set) {
        if (!e->defs) { e->defs=alloc_mem(d,sizeof(Def)); *e->defs=(Def){0}; }
        e->defs->node=set;
    }
    return old;
}
void def_setting(DefCheck *ctx,const char *space,Str key,Str setting,V *where,const char *code,const char *message) {
    if (!ctx->global) return;
    Check *c=ctx->c; Guard *g=ctx->t.guard;
    Name *e=name_key(c,join(c->d,join(c->d,lit(":def:"),lit(space)),key),1);
    Mark scratch=arena_mark(c->d); Name conflicts={0}; int recorded=0;
    for (Def *v=e->defs;v;v=v->next) {
        int same=setting.data ? (v->node && equal(setting,svrf_text(v->node))) : !v->node;
        if (same && v->guard==g) recorded=1;
        if ((setting.data && same) || !compatible(g,v->guard)) continue;
        Def *copy=alloc_mem(c->d,sizeof(*copy)); *copy=*v; copy->next=conflicts.defs; conflicts.defs=copy;
    }
    int level=conflicts.defs ? (covers(c,&conflicts,NULL,g,BIT(S_DEF_SETTING)) ? 2 : 1) : 0;
    arena_reset(c->d,scratch);
    if (level) note(c,where,code,lit(message),level==2);
    if (recorded) return;
    Def *mark=alloc_mem(c->d,sizeof(*mark));
    *mark=(Def){.next=e->defs,.node=setting.data ? strv(c->d,setting) : NULL,.guard=g,.kind=S_DEF_SETTING,.scalar=NAN}; e->defs=mark;
}
typedef struct { Check *c; Task t; } Variables;
static int prior_scalar(void *ctx,V *ref,double *result);
static void rdb_check(Check *c,Task t,V *layers,V *ms) {
    size_t n=svrf_count(layers),i;
    V *dest=ITEM(ms,0);
    if (!in_rule_or_macro(t.scope)) error(c,t.n,"semantic.rdb.scope","DFM RDB must appear in a rule check");
    if (equals(TXT(t.n,"op"),"DFM RDB ASCII")) {
        ascii_output(c,t,dest);
        int found=0;
        for (i=n;i>0;i--) {
            V *inputs=get(ITEM(layers,i-1),"layers");
            if (svrf_count(inputs)) found=1;
            queue(c,inputs,t.scope,t.guard,R_LAYER);
        }
        if (!found) error(c,t.n,"semantic.rdb.ascii_layers","At least one ASCII output specification must name a layer");
        return;
    }
    if ((is_node(dest,N_RdbLayoutChoice) || equals(TXT(t.n,"op"),"DFM RDB GDS") ||
         equals(TXT(t.n,"op"),"DFM RDB OASIS")) && in_rule_or_macro(t.scope) && !macro_scope(t.scope)) {
        DefCheck ctx={c,t,{0},1};
        validate_rdb_layout(&ctx,c->d,&c->rdb_layouts,t.scope->defaults,t.n,c->guards,condition(c,t.guard));
    }
    if (equals(TXT(t.n,"op"),"DFM RDB CSG") && n!=1)
        error(c,t.n,"semantic.rdb.layer_count","CSG output requires exactly one input layer");
    if (equals(TXT(dest,"kind"),"INHERITED")) rdb_default(c,t,t.n,0);
    else if (equals(TXT(dest,"kind"),"DEFAULT")) rdb_default(c,t,dest,equals(TXT(t.n,"op"),"DFM RDB GDS") ? 1 : 2);
    /* Visit the format selector, then input layers, then dependent options. */
    if (svrf_count(ms)>1 || equals(TXT(t.n,"op"),"DFM RDB DEF"))
        queue(c,t.n,t.scope,t.guard,R_RDB_OPTIONS);
    queue(c,layers,t.scope,t.guard,R_LAYER);
    if (is_node(dest,N_RdbLayoutChoice)) queue(c,get(dest,"selector"),t.scope,t.guard,R_LITERAL);
}
static void rdb_options(Check *c,Task t) {
    V *layers=get(t.n,"operands"),*ms=get(t.n,"modifiers");
    size_t n=svrf_count(layers),nc=svrf_count(ms),i;
    if (equals(TXT(t.n,"op"),"DFM RDB DEF")) {
        char id[64]; snprintf(id,sizeof(id),":def-local:%zu:",++c->def_count);
        DefCheck ctx={c,t,lit(id),0};
        for (Scope *s=t.scope;s;s=s->parent) {
            if (is_node(s->owner,N_DMacro)) { ctx.global=0; break; }
            if (is_node(s->owner,N_RuleCheckBlock)) ctx.global=1;
        }
        size_t first=c->n;
        validate_rdb_def(&ctx,c->d,t.n,layers,ms);
        forward_references(c,first);
        return;
    }
    int transition=0,inherited=equals(TXT(ITEM(ms,0),"kind"),"INHERITED") ? rdb_state(c,t,0) : 0;
    for (i=1;i<nc;i++) if (head(ITEM(ms,i),"TRANSITION")) transition=1;
    for (i=1;i<nc;i++) {
        V *m=ITEM(ms,i),*keys=get(m,"keywords"),*arg=ITEM(get(m,"arguments"),0);
        if ((inherited&RDB_NULL) && !rdb_null_option(svrf_text(ITEM(keys,0)))) {
            if (inherited==RDB_NULL)
                error(c,m,"semantic.rdb.default_option","This option is unavailable with an inherited NULL destination");
            else note(c,m,"semantic.rdb.conditional_option",lit("This option is unavailable on branches that inherit NULL"),0);
        }
        if (head(m,"TRANSITION") && n!=3) error(c,m,"semantic.rdb.layer_count","TRANSITION requires exactly three input layers");
        else if (head(m,"NODAL") && svrf_count(keys)==2) {
            if (transition) error(c,m,"semantic.rdb.option_conflict","NODAL ALL and OTHER are not allowed with TRANSITION");
            else if (n<2) error(c,m,"semantic.rdb.layer_count","NODAL ALL and OTHER require multiple input layers");
        } else if (((head(m,"SAME")||head(m,"ABUT")) && n<2) || (head(m,"CELL") && (n!=1 || transition)))
            error(c,m,"semantic.rdb.layer_count","This DFM RDB option is incompatible with the input layers");
        else if (head(m,"MAXIMUM") && arg) {
            double x;
            Variables vars={c,t};
            if (!integral_operand(c->d,arg,prior_scalar,&vars) ||
                (known_scalar_using(c->d,arg,&x,prior_scalar,&vars) && (x<=0 || !is_integer(x))))
                error(c,arg,"semantic.rdb.maximum","MAXIMUM requires a positive integer");
            queue(c,arg,t.scope,t.guard,R_SCALAR);
        }
    }
}
const Contract *operation_contract(Str op) {
    Str contract=op.size>7 && equals(sub(op,0,7),"DFM DV ") ? lit("DFM DV") : op;
    for (size_t i=0;i<sizeof(contracts)/sizeof(*contracts);i++) if (equals(contract,contracts[i].name)) return contracts+i;
    return NULL;
}
static Role operand_role(const Contract *ct,size_t i,size_t n) {
    if (!ct) return R_LAYER;
    if (ct->single && n==1) return ct->single;
    if (i<3 && ct->roles[i]) return ct->roles[i];
    if (!strcmp(ct->name,"DFM RECTANGLES")) return R_SCALAR;
    return ct->variadic ? ct->variadic : R_LAYER;
}
int layer_operand(const Contract *ct,size_t i,size_t n) { return operand_role(ct,i,n)==R_LAYER; }
static void queue_modifiers(Check *c,Task t,V *ms,const ScalarGrammar *sg) {
    for (size_t i=svrf_count(ms);i;i--) {
        V *m=ITEM(ms,i-1);
        if (svrf_typeof(m)==SVRF_ARRAY && svrf_count(m)==2 && svrf_typeof(ITEM(m,0))==SVRF_STRING) {
            Str key=svrf_text(ITEM(m,0)); Role role=t.role;
            if (equals(key,"RDB")) role=R_LITERAL;
            if (equals(key,"BY")||equals(key,"WINDOW")||equals(key,"LENGTH")||equals(key,"WIDTH")||equals(key,"SCALE")||equals(key,"STEP")||
                (key.size>3 && equals(sub(key,key.size-3,key.size)," BY"))) role=R_SCALAR;
            if (equals(key,"BY") && (equals(TXT(ITEM(m,1),"name"),"NET") ||
                (is_node(ITEM(m,1),N_StringLiteral) && equals(TXT(t.n,"op"),"DFM NARAC")))) role=R_LITERAL;
            if (sg) {
                V *value=ITEM(m,1); double x;
                role=R_SCALAR;
                if (is_node(value,N_NumberLiteral) && numeric(c->d,value,&x) && x<=0)
                    error(c,value,"semantic.drc.geometry_value","Clause value must be positive");
            }
            queue(c,ITEM(m,1),t.scope,t.guard,role);
        }
        else if (is_node(m,N_BracketExpr) && (ratio_variant(TXT(t.n,"op")) || equals(TXT(t.n,"op"),"DENSITY") ||
                                            equals(TXT(t.n,"op"),"DENSITY CONVOLVE")))
            queue(c,m,t.scope,t.guard,R_MEASUREMENT_VALUE);
        else queue(c,m,t.scope,t.guard,t.role);
    }
}
typedef struct { V *site,*actual; Str spelling; double value; int numeric,known; } DensityValue;
typedef struct DensityBinding {
    struct DensityBinding *parent; V *definition,*origin; DensityValue *values;
} DensityBinding;
typedef struct { Doc *d; DensityBinding *binding; V *site; int multiple,invalid; } DensityLookup;

static DensityValue *density_parameter(Doc *d,DensityBinding *b,Str name) {
    V *params=b ? get(b->definition,"params") : NULL;
    Str id=upper(d,name);
    for (size_t i=0;i<svrf_count(params);i++)
        if (equal(id,upper(d,svrf_text(ITEM(params,i))))) return b->values+i;
    return NULL;
}
static int density_number_lookup(void *ctx,V *ref,double *value) {
    DensityLookup *p=ctx;
    DensityValue *arg=density_parameter(p->d,p->binding,TXT(ref,"name"));
    if (!arg) return 0;
    if (p->site && p->site!=arg->site) p->multiple=1;
    p->site=arg->site;
    if (!arg->numeric) return 0;
    if (!arg->known) return -1;
    *value=arg->value; return 1;
}
static void density_argument_issue(void *ctx,const char *code,const char *message,V *site) {
    DensityLookup *p=ctx;
    (void)code; (void)message; (void)site;
    p->invalid=1; /* General macro validation owns invalid actuals. */
}
static int density_arguments(Doc *d,V *args,DensityBinding *outer,DensityValue *values) {
    for (size_t i=0;i<svrf_count(args);i++) {
        V *a=ITEM(args,i),*site=outer ? outer->origin : a;
        DensityValue arg={.site=site,.actual=a,.spelling=svrf_source(d,svrf_value_span(a))};
        if (is_node(a,N_MacroNumericArgument)) {
            DensityLookup q={.d=d,.binding=outer};
            arg.numeric=1;
            arg.known=probe_macro_number(d,get(a,"expression"),&arg.value,density_number_lookup,density_argument_issue,&q);
            if (q.invalid) return 0;
            if (q.site && !q.multiple) arg.site=q.site;
            arg.spelling=lit("");
            if (arg.known) {
                char buf[64]; int n=snprintf(buf,sizeof(buf),"%.17g",arg.value);
                if (n>0 && (size_t)n<sizeof(buf)) {
                    char *copy=alloc_mem(d,(size_t)n); memcpy(copy,buf,(size_t)n);
                    arg.spelling=(Str){copy,(size_t)n};
                }
            }
        } else if (is_node(a,N_LayerRef)) {
            DensityValue *b=density_parameter(d,outer,TXT(a,"name"));
            if (b) arg=*b;
        } else if (is_node(a,N_NumberLiteral) || signed_macro_literal(d,a)) {
            arg.numeric=1;
            arg.known=known_scalar(d,a,&arg.value);
        } else if (!is_node(a,N_StringLiteral)) return 0;
        values[i]=arg;
    }
    return 1;
}

enum { DO_RDB, DO_CORNER, DO_INTERSECT, DO_CENTERED, DO_EXTENT, DO_POLYGON, DO_RECTANGLE, DO_EXTENDED,
       DO_MAG, DO_MAXIMUM, DO_COMBINE, DO_RELATIVE, DO_ABSOLUTE, DO_GRADIENT, DO_MAGNITUDE, DO_CENTERS, DO_LAYER, DO_COUNT };
static const char *const density_option_names[]={
    "RDB","CORNER","INTERSECTING","CENTERED","BY EXTENT","BY POLYGON","BY RECTANGLE","EXTENDED",
    "MAG","MAXIMUM","COMBINE","RELATIVE","ABSOLUTE","GRADIENT","MAGNITUDE","CENTERS","INSIDE OF LAYER"
};
typedef struct {
    V *grids[2],*reports[2],*axis[2],*options[DO_COUNT]; double dims[2][2]; unsigned keys;
} DensityState;
typedef struct DensityFinding {
    struct DensityFinding *next; const char *code; Str message; V *site; PPPath *regions;
} DensityFinding;
typedef struct {
    Check *c; PPRegion *region; DensityFinding **findings; DensityArea *areas;
    Variables *vars;
} DensityReporter;
static void density_note(DensityReporter *p,V *v,const char *code,Str message) {
    if (!p->findings) { note(p->c,v,code,message,1); return; }
    DensityFinding **f=p->findings;
    while (*f && ((*f)->site!=v || strcmp((*f)->code,code) || !equal((*f)->message,message))) f=&(*f)->next;
    if (!*f) {
        *f=alloc_mem(p->c->d,sizeof(**f));
        **f=(DensityFinding){.code=code,.message=message,.site=v};
    }
    pp_remember(p->c->guards,&(*f)->regions,p->region);
}
static void density_apply(DensityReporter *p,DensityState *s,V *m,DensityBinding *b,int cog) {
    V *site=b ? b->origin : m;
    Doc *d=p->c->d;
    if (is_node(m,N_DensityReport)) {
        int k=equals(TXT(m,"kind"),"RDB");
        if (s->reports[!k] && (svrf_boolean(get(m,"only")) || svrf_boolean(get(s->reports[!k],"only"))))
            density_note(p,site,"semantic.density.output",lit("PRINT and RDB cannot be combined with ONLY"));
        s->reports[k]=m;
        if (k) s->keys|=1u<<DO_RDB;
    } else if (is_node(m,N_DensityDimensions)) {
        int k=equals(TXT(m,"kind"),"STEP");
        V *args=get(m,"values");
        s->grids[k]=site;
        for (size_t j=0;j<svrf_count(args) && j<2;j++) {
            V *v=ITEM(args,j); double n;
            DensityLookup q={.d=d,.binding=b};
            int known=b ? known_scalar_using(d,v,&n,density_number_lookup,&q) :
                      p->vars ? known_scalar_using(d,v,&n,prior_scalar,p->vars) : known_scalar(d,v,&n);
            V *arg=b ? (q.site && !q.multiple ? q.site : site) : v;
            s->dims[k][j]=known ? n : 0;
            if (k) s->axis[j]=arg;
            if (known && n<=0) {
                density_note(p,arg,cog ? "semantic.cog.dimension" : "semantic.density.dimension",lit("Grid dimensions must be positive"));
            }
        }
        if (svrf_count(args)==1) { s->dims[k][1]=s->dims[k][0]; if (k) s->axis[1]=s->axis[0]; }
    } else if (!cog && is_node(m,N_GeometryOption)) {
        if (p->areas && equals(TXT(m,"kind"),"INSIDE OF LAYER") && svrf_count(get(m,"arguments"))) {
            V *layer=ITEM(get(m,"arguments"),0);
            if (b && is_node(layer,N_LayerRef)) {
                DensityValue *actual=density_parameter(d,b,TXT(layer,"name"));
                if (actual) layer=actual->actual;
            }
            LayerOperandKey key=layer_operand_key(d,layer);
            for (DensityArea *a=p->areas;a;a=a->next)
                if (key.number==a->key.number && equal(key.name,a->key.name))
                    density_note(p,a->site,"semantic.density.input",lit("AREA cannot use the INSIDE OF LAYER boundary"));
        }
        for (size_t i=1;i<DO_COUNT;i++) if (equals(TXT(m,"kind"),density_option_names[i])) {
            s->options[i]=site; s->keys|=1u<<i; break;
        }
    }
}
static void density_dependencies(DensityReporter *p,const DensityState *s,int complete) {
    #define D(k) (1u<<DO_##k)
    static const struct { size_t key; unsigned providers; const char *label; } require[]={
        {DO_CORNER,D(GRADIENT),"GRADIENT"}, {DO_INTERSECT,D(LAYER),"INSIDE OF LAYER"},
        {DO_CENTERED,D(LAYER),"INSIDE OF LAYER"}, {DO_EXTENT,D(LAYER),"INSIDE OF LAYER"},
        {DO_POLYGON,D(LAYER),"INSIDE OF LAYER"}, {DO_RECTANGLE,D(LAYER),"INSIDE OF LAYER"},
        {DO_EXTENDED,D(RECTANGLE),"BY RECTANGLE"}, {DO_MAG,D(RDB),"RDB"}, {DO_MAXIMUM,D(RDB),"RDB"},
        {DO_COMBINE,D(RDB),"RDB"}, {DO_RELATIVE,D(GRADIENT)|D(MAGNITUDE)|D(COMBINE),"COMBINE or GRADIENT or MAGNITUDE"},
        {DO_ABSOLUTE,D(GRADIENT)|D(MAGNITUDE)|D(COMBINE),"COMBINE or GRADIENT or MAGNITUDE"}
    };
    if (complete) for (size_t i=0;i<sizeof(require)/sizeof(*require);i++) {
        size_t k=require[i].key;
        if (s->options[k] && !(s->keys&require[i].providers))
            density_note(p,s->options[k],"semantic.density.option_dependency",
                         join(p->c->d,join(p->c->d,lit(density_option_names[k]),lit(" requires ")),lit(require[i].label)));
    }
    if (s->options[DO_COMBINE] && (s->keys&(D(GRADIENT)|D(MAGNITUDE)|D(CENTERS)|D(POLYGON)|D(RECTANGLE))))
        density_note(p,s->options[DO_COMBINE],"semantic.density.option_conflict",lit("COMBINE is incompatible with another DENSITY option"));
    if (s->options[DO_MAXIMUM] && (s->keys&(D(COMBINE)|D(MAGNITUDE))))
        density_note(p,s->options[DO_MAXIMUM],"semantic.density.option_conflict",lit("MAXIMUM is incompatible with another DENSITY option"));
    #undef D
}
static void density_finish_fields(DensityReporter *p,const DensityState *s,int cog,int complete) {
    if (!cog) density_dependencies(p,s,complete);
    if (!complete || !s->grids[1]) return;
    if (!s->grids[0]) {
        density_note(p,s->grids[1],cog ? "semantic.cog.window" : "semantic.density.window",lit("STEP requires WINDOW"));
        return;
    }
    V *flagged=NULL;
    for (size_t j=0;j<2;j++) {
        V *v=s->axis[j];
        if (s->dims[0][j]<=0 || s->dims[1][j]<=0 || flagged==v) continue;
        double q=s->dims[0][j]/s->dims[1][j];
        if (q<4503599627370496.0) {
            double nearest=(double)(uint64_t)(q+0.5);
            if (nearest<1 || fabs(q-nearest)>8*DBL_EPSILON*(q>1 ? q : 1)) {
                density_note(p,v,cog ? "semantic.cog.step" : "semantic.density.step",lit("STEP must evenly divide WINDOW on each axis"));
                flagged=v;
            }
        }
    }
}
static void check_density(Check *c,V *ms,int cog,DensityArea *areas,Variables *vars) {
    DensityState state={0}; DensityReporter p={.c=c,.areas=areas,.vars=vars};
    for (size_t i=0;i<svrf_count(ms);i++) density_apply(&p,&state,ITEM(ms,i),NULL,cog);
    density_finish_fields(&p,&state,cog,1);
}

static void check_kernel(Check *c,Task t,V *file,V *args) {
    static const struct { const char *code,*message; } issues[DC_ISSUES]={
        {"semantic.density.kernel_fields","Expected SCALE and either GAUSS or FRACTAL with their values"},
        {"semantic.density.kernel","GAUSS and FRACTAL kernels cannot be combined"},
        {"semantic.density.fractal","A numeric FRACTAL exponent must be positive"},
        {"semantic.density.rmax","A FRACTAL kernel requires RMAX"},
        {"semantic.density.partial","PARTIAL AUTO requires CONVOLUTION_GRID AUTO on the same kernel"},
        {"semantic.density.marker","The marker layer and fill_layer must be specified together"}
    };
    PPRegion *query=condition(c,t.guard);
    PPPath *bad[DC_ISSUES]={0};
    int marker=svrf_count(args)>1;
    if (!query) return;
    Str text=TXT(file,"inline_text");
    if (text.size) {
        unsigned flags=density_kernel_issues(text,marker);
        for (int i=0;i<DC_ISSUES;i++) if (flags&(1u<<i)) pp_remember(c->guards,&bad[i],query);
    } else {
        Str id=upper(c->d,TXT(file,"parameter_block"));
        Scope *owner=macro_scope(t.scope);
        V *params=owner ? get(owner->owner,"params") : NULL;
        for (size_t i=0;i<svrf_count(params);i++) if (equal(id,svrf_text(ITEM(params,i)))) return;
        Name *e=name_key(c,id,0);
        /* An unmatched name can refer to an external file. Never open it. */
        for (Def *d=e ? e->defs : NULL;d;d=d->next) {
            if (d->kind!=S_LITHO || (d->scope && (!owner || d->scope->owner!=owner->owner))) continue;
            PPRegion *r=condition(c,d->guard);
            if (!pp_compatible(r,query)) continue;
            text=TXT(ITEM(get(d->node,"arguments"),1),"text");
            unsigned flags=density_kernel_issues(text,marker);
            for (int i=0;i<DC_ISSUES;i++) if (flags&(1u<<i)) pp_remember(c->guards,&bad[i],r);
        }
    }
    for (int i=0;i<DC_ISSUES;i++) if (bad[i]) {
        int level=pp_coverage(c->guards,bad[i],query),extra=(i==DC_MARKER && marker);
        if (level) note(c,extra ? ITEM(args,1) : file,issues[i].code,lit(issues[i].message),level==2 && !extra);
    }
}
static void check_convolve(Check *c,Task t,DensityArea *areas) {
    V *op=t.n;
    static const char *const allowed[]={"WINDOW","INSIDE OF EXTENT","INSIDE OF LAYER","INSIDE OF","PRINT",
                                        "TRUNCATE","WRAP","GRADIENT","RELATIVE","ABSOLUTE","CORNER",NULL};
    DensityState state={0};
    Variables vars={c,t};
    DensityReporter reporter={.c=c,.areas=areas,.vars=&vars};
    V *args=get(op,"operands"),*mods=get(op,"modifiers");
    int seen=0;
    Str boundary={0};
    if (svrf_count(args)>2)
        error(c,ITEM(args,2),"semantic.density.layers","Expected one input layer and at most one marker");
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *m=ITEM(mods,i);
        if (is_node(m,N_DensityFile)) {
            if (seen) error(c,m,"semantic.density.file","DENSITY CONVOLVE accepts only one FILE");
            check_kernel(c,t,m,args);
            seen=1;
        } else if (is_node(m,N_DensityDimensions) || is_node(m,N_DensityReport) || is_node(m,N_GeometryOption)) {
            Str kind=TXT(m,"kind");
            size_t j=0;
            while (allowed[j] && !equals(kind,allowed[j])) j++;
            if (!allowed[j]) {
                error(c,m,"semantic.density.option","Option is not defined for DENSITY CONVOLVE");
                continue;
            }
            if (equals(kind,"TRUNCATE") || equals(kind,"WRAP")) {
                if (!boundary.size) boundary=kind;
                else if (!equal(boundary,kind))
                    error(c,m,"semantic.density.option_conflict","TRUNCATE and WRAP are mutually exclusive");
            }
            if (is_node(m,N_DensityDimensions) && svrf_count(get(m,"values"))>1)
                error(c,ITEM(get(m,"values"),1),"semantic.density.axes","DENSITY CONVOLVE requires a square WINDOW");
            density_apply(&reporter,&state,m,NULL,0);
        }
    }
    if (!seen) error(c,op,"semantic.density.file","DENSITY CONVOLVE requires FILE");
    density_finish_fields(&reporter,&state,0,1);
}

typedef struct DensityStream {
    struct DensityStream *parent; V *nodes; DensityBinding *binding; size_t index;
} DensityStream;
typedef struct DensityWork {
    struct DensityWork *next; PPRegion *region; DensityStream *stream; DensityState state; int complete;
} DensityWork;
static DensityStream *density_stream(Doc *d,DensityStream *parent,V *nodes,DensityBinding *binding,size_t index) {
    DensityStream *s=alloc_mem(d,sizeof(*s));
    *s=(DensityStream){parent,nodes,binding,index}; return s;
}
static void density_push(Doc *d,DensityWork **todo,const DensityWork *work,DensityStream *stream,PPRegion *region) {
    DensityWork *w=alloc_mem(d,sizeof(*w)); *w=*work;
    w->next=*todo; w->region=region; w->stream=stream; *todo=w;
}
static svrf_visit density_control_change(void *ctx,const V *v) {
    Check *c=ctx;
    if (macro_control_change(v)) { c->density_static=-1; return SVRF_STOP; }
    if (is_node(v,N_MacroCall) || (is_node(v,N_Device) && get((V *)v,"cmacro"))) {
        Name *e=symbol(c,TXT((V *)v,is_node(v,N_Device) ? "cmacro" : "name"),0);
        Def *d=e ? e->defs : NULL;
        for (;d && d->kind!=S_MACRO;d=d->next) {}
        if (!d) { c->density_static=-1; return SVRF_STOP; }
    }
    return SVRF_VISIT_CHILDREN;
}
static PPRegion *density_arm(Check *c,PPRegion *region,V *n,int side,DensityBinding *b) {
    if (c->density_static<0) return pp_arm(c->guards,region,n,side);
    Str name=TXT(n,"name"),value=TXT(n,"value");
    DensityValue *arg=density_parameter(c->d,b,name);
    if (arg && arg->spelling.size) {
        name=arg->spelling;
        if (name.size>=2 && (name.data[0]=='"' || name.data[0]=='\'') && name.data[name.size-1]==name.data[0])
            name=sub(name,1,name.size-1);
    }
    arg=value.size ? density_parameter(c->d,b,value) : NULL;
    if (arg && arg->spelling.size) value=arg->spelling;
    return pp_immutable_arm(c->guards,region,n,side,name,value);
}
static PPRegion *density_query(Check *c,Guard *guard_path) {
    if (c->density_static<0 || !guard_path) return condition(c,guard_path);
    size_t n=0; Guard *g=guard_path;
    for (;g;g=g->parent) n++;
    Guard **path=alloc_array(c->d,n,sizeof(*path));
    for (size_t i=0;i<n;i++,guard_path=guard_path->parent) path[i]=guard_path;
    PPRegion *r=c->base;
    while (n && r) { g=path[--n]; r=density_arm(c,r,g->key,g->yes,NULL); }
    return r;
}
static void check_density_macros(Check *c,Task t,V *mods,DensityArea *areas) {
    int has_call=0;
    for (size_t i=0;i<svrf_count(mods);i++) if (is_node(ITEM(mods,i),N_MacroCall)) { has_call=1; break; }
    if (!has_call) {
        Variables vars={c,t};
        check_density(c,mods,0,areas,&vars);
        return;
    }
    if (!c->density_static) {
        c->density_static=1;
        if (svrf_walk(c->d->root,density_control_change,c)==SVRF_NO_MEMORY) longjmp(c->d->failure,SVRF_NO_MEMORY);
    }
    PPRegion *query=density_query(c,t.guard);
    if (!query) return;
    Doc *d=c->d;
    DensityStream first={.nodes=mods};
    DensityWork init={.region=query,.stream=&first,.complete=1},*todo=&init;
    DensityFinding *findings=NULL;
    DensityReporter reporter={c,query,&findings,areas,NULL};
    Name *using=symbol(c,lit("#USING FMACRO"),0);
    size_t budget=16384;
    while (todo && budget) {
        DensityWork w=*todo; todo=todo->next; reporter.region=w.region;
        while (w.stream && budget) {
            budget--;
            DensityStream *s=w.stream;
            if (s->index==svrf_count(s->nodes)) { w.stream=s->parent; continue; }
            V *m=ITEM(s->nodes,s->index);
            DensityBinding *b=s->binding;
            w.stream=density_stream(d,s->parent,s->nodes,b,s->index+1);
            if (is_node(m,N_DensityOptions)) {
                w.stream=density_stream(d,w.stream,get(m,"modifiers"),b,0);
            } else if (b && (is_node(m,N_IfDef) || is_node(m,N_IfDefExp))) {
                for (int side=0;side<2;side++) {
                    PPRegion *arm=density_arm(c,w.region,m,side,b);
                    if (arm) density_push(d,&todo,&w,density_stream(d,w.stream,get(m,side ? "then_body" : "else_body"),b,0),arm);
                }
                w.stream=NULL; w.complete=-1; break;
            } else if (b && is_node(m,N_EncryptedBlock) && equals(TXT(m,"parse_status"),"plaintext")) {
                w.stream=density_stream(d,w.stream,get(m,"body"),b,0);
            } else if (is_node(m,N_MacroCall)) {
                V *args=get(m,"arguments");
                size_t count=svrf_count(args);
                DensityValue *values=alloc_array(d,count ? count : 1,sizeof(*values));
                Name *macro=symbol(c,TXT(m,"name"),0);
                PPPath *provided=NULL;
                int function=equals(TXT(m,"kind"),"FMACRO");
                if (density_arguments(d,args,b,values))
                    for (Def *def=macro ? macro->defs : NULL;def;def=def->next) {
                        if (def->kind!=S_MACRO || svrf_count(get(def->node,"params"))!=count) continue;
                        DensityBinding *active=b;
                        while (active && active->definition!=def->node) active=active->parent;
                        if (active) continue;
                        PPRegion *base=density_query(c,def->guard);
                        PPRegion *part=base ? pp_intersect(c->guards,w.region,base) : NULL;
                        if (!part) continue;
                        DensityBinding *in=alloc_mem(d,sizeof(*in));
                        *in=(DensityBinding){b,def->node,b ? b->origin : m,values};
                        DensityStream *body=density_stream(d,w.stream,get(def->node,"body"),in,0);
                        if (!function) {
                            pp_remember(c->guards,&provided,part); density_push(d,&todo,&w,body,part);
                        } else for (Def *e=using ? using->defs : NULL;e;e=e->next) {
                            PPRegion *enable=e->kind==S_ENABLE ? density_query(c,e->guard) : NULL;
                            PPRegion *region=enable ? pp_intersect(c->guards,part,enable) : NULL;
                            if (region) { pp_remember(c->guards,&provided,region); density_push(d,&todo,&w,body,region); }
                        }
                    }
                if (pp_coverage(c->guards,provided,w.region)==2) { w.stream=NULL; w.complete=-1; break; }
                w.complete=0;
            } else if (is_node(m,N_DensityDimensions) || is_node(m,N_DensityReport) || is_node(m,N_GeometryOption)) {
                density_apply(&reporter,&w.state,m,b,0);
            } else if (b) w.complete=0;
        }
        if (!w.stream && w.complete>=0) density_finish_fields(&reporter,&w.state,0,w.complete);
    }
    if (!budget) note(c,t.n,"semantic.density.macro_limit",lit("DENSITY option macro check exceeded its work limit"),0);
    for (DensityFinding *f=findings;f;f=f->next)
        note(c,f->site,f->code,f->message,pp_coverage(c->guards,f->regions,query)==2);
}
static void unique_geometry(Check *c,V *ms,int cog) {
    static const char *const heads[]={"OBTUSE","PATH_CENTERLINE","TOLERANCE","EDGE","INSIDE","WINDOW","STEP","BACKUP","CENTERS","ERROR","RDB"};
    unsigned seen=0;
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=ITEM(ms,i); Str k=TXT(m,"kind"); size_t n=0;
        while (n<k.size && k.data[n]!=' ') n++;
        for (size_t j=0;j<sizeof heads/sizeof *heads;j++) if (equals(sub(k,0,n),heads[j])) {
            if (seen&(1u<<j)) error(c,m,cog ? "semantic.cog.duplicate" : "semantic.angle.duplicate","Repeated measurement option");
            seen|=1u<<j; break;
        }
    }
}
static void check_convex(Check *c,V *v,V *cs,V *ms) {
    static const char *const names[]={"ANGLE1","LENGTH1","ANGLE2","LENGTH2","WITH LENGTH","ANGLE"};
    unsigned seen=0; V *detail=NULL;
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=ITEM(ms,i);
        if (!is_node(m,N_GeometryOption)) continue;
        for (size_t j=0;j<sizeof(names)/sizeof(*names);j++) if (equals(TXT(m,"kind"),names[j])) {
            if (seen&(1u<<j)) error(c,m,"semantic.convex.duplicate","Repeated CONVEX EDGE option");
            seen|=1u<<j;
            if (j<4 && !detail) detail=m;
            if (j==5) error(c,m,"semantic.convex.angle","Use ANGLE1 and ANGLE2 for endpoint angles");
            break;
        }
    }
    if (svrf_count(cs) && detail)
        error(c,detail,"semantic.convex.form","An endpoint count cannot be combined with detailed endpoint options");
    else if (!svrf_count(cs) && (seen&5u)!=5u)
        error(c,detail ? detail : v,"semantic.convex.endpoints","CONVEX EDGE requires an endpoint count or both ANGLE1 and ANGLE2");
}
static void check_angle(Check *c,V *v) {
    V *ms=get(v,"modifiers"),*cs=get(v,"constraints"); int obtuse=0;
    for (size_t i=0;i<svrf_count(ms);i++) obtuse|=equals(TXT(ITEM(ms,i),"kind"),"OBTUSE");
    if (!svrf_count(cs)) error(c,v,"semantic.angle.constraint","ANGLE requires an angle constraint");
    for (size_t i=0;i<svrf_count(cs);i++) {
        V *b=ITEM(cs,i),*val=get(b,"value"); double x;
        if (known_scalar(c->d,val,&x) && (x<0 || (obtuse ? x>=180 : x>90 || (x==90 && equals(TXT(b,"op"),">")))))
            error(c,val,"semantic.angle.range","Angle bound is outside the selected measurement range");
    }
    unique_geometry(c,ms,0);
}
static void check_align(Check *c,V *ms) {
    size_t count=svrf_count(ms),i=0;
    while (i<count && !equals(TXT(ITEM(ms,i),"kind"),"MAXLENGTH")) i++;
    if (i==count) return;
    for (i=0;i<count;i++) {
        V *m=ITEM(ms,i),*val=ITEM(get(m,"arguments"),0);
        Str k=TXT(m,"kind"); double x;
        if ((equals(k,"OUTSIDE BY") || equals(k,"FILL_OUT")) && known_scalar(c->d,val,&x) && x==0)
            error(c,val,"semantic.align.zero_distance",equals(k,"FILL_OUT") ?
                  "FILL_OUT cannot be zero with MAXLENGTH" : "OUTSIDE BY cannot be zero with MAXLENGTH");
    }
}
static void check_cog(Check *c,V *cs,V *ms) {
    int ellipse=equals(TXT(ITEM(cs,0),"kind"),"ELLIPSEDEN"); V *window=NULL,*step=NULL;
    check_density(c,ms,1,NULL,NULL); unique_geometry(c,ms,1);
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=ITEM(ms,i); Str k=TXT(m,"kind");
        if (equals(k,"WINDOW")) window=get(m,"values");
        else if (equals(k,"STEP")) step=get(m,"values");
    }
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=ITEM(ms,i),*val=ITEM(get(m,"arguments"),0); Str k=TXT(m,"kind"); double x;
        if (equals(k,"EDGE COUNT")) {
            if (!ellipse) error(c,m,"semantic.cog.ellipse","EDGE COUNT requires ELLIPSEDEN");
            if (known_scalar(c->d,val,&x) &&
                (x<=0 || (x<(double)UINT64_MAX && ((double)(uint64_t)x!=x || (uint64_t)x%4))))
                error(c,val,"semantic.cog.edges","EDGE COUNT must be a positive multiple of four");
        } else if (equals(k,"BACKUP") && !window) error(c,m,"semantic.cog.window","BACKUP requires WINDOW");
        else if (equals(k,"CENTERS") && known_scalar(c->d,val,&x)) {
            V *dims=step ? step : window; int invalid=x<=0;
            for (size_t j=0;j<svrf_count(dims);j++) {
                double axis;
                if (known_scalar(c->d,ITEM(dims,j),&axis) && axis>0 && x>=axis) invalid=1;
            }
            if (invalid) error(c,val,"semantic.cog.center","Center size must be positive and smaller than the grid");
        }
    }
}
typedef enum { ORIGINAL_INPUT, DFM_INPUT, ANNOTATED_OUTPUT } Origin;

static int wrong_origin(const Def *def,Origin expected) {
    if (expected==ORIGINAL_INPUT) return is_node(def->node,N_LayerAssignment);
    if (def->kind==S_PARAM) return 0;
    if (!is_node(def->node,N_LayerAssignment)) return 1;
    V *expr=get(def->node,"expression");
    if (is_node(expr,N_MacroCall)) return 0;
    if (!is_node(expr,N_DRCOp)) return 1;
    Str op=TXT(expr,"op");
    if (expected==DFM_INPUT)
        return !equals(op,"DFM PROPERTY") && !(op.size>13 && equals(sub(op,0,13),"DFM PROPERTY "));
    if (!equals(op,"DEVICE LAYER")) return 1;
    V *ms=get(expr,"modifiers");
    for (size_t i=0;i<svrf_count(ms);i++) if (equals(svrf_text(ITEM(ms,i)),"ANNOTATE")) return 0;
    return 1;
}

static int origin_mismatch(Check *c,Task t,V *layer,Origin expected) {
    if (!is_node(layer,N_LayerRef) && !is_node(layer,N_StringLiteral)) return 0;
    Str id=TXT(layer,is_node(layer,N_LayerRef) ? "name" : "value");
    PPRegion *query=condition(c,t.guard);
    if (!query || !id.size || contains(id,"$") || contains(id,"*") || contains(id,"?")) return 0;
    Mark scratch=arena_mark(c->d);
    Name *e=symbol(c,id,0);
    PPPath *hidden=NULL;
    int other=0,bad=0,covered=0;
    for (Scope *s=t.scope;e;s=s->parent) {
        PPPath *accepted=NULL,*mismatches=NULL;
        for (Def *p=e->defs;p;p=p->next) {
            if ((s ? s->owner : NULL)!=(p->scope ? p->scope->owner : NULL)) continue;
            if (p->kind!=S_LAYER && p->kind!=S_PARAM && p->kind!=S_VAR) continue;
            PPRegion *r=condition(c,p->guard);
            if (r) pp_remember(c->guards,wrong_origin(p,expected) ? &mismatches : &accepted,r);
        }
        other |= pp_coverage_excluding(c->guards,accepted,hidden,query)!=0;
        bad |= pp_coverage_excluding(c->guards,mismatches,hidden,query)!=0;
        for (PPPath *p=accepted;p;p=p->next) pp_remember(c->guards,&hidden,p->region);
        for (PPPath *p=mismatches;p;p=p->next) pp_remember(c->guards,&hidden,p->region);
        covered=pp_coverage(c->guards,hidden,query)==2;
        if (covered || !s) break;
    }
    arena_reset(c->d,scratch);
    return bad ? (other || !covered ? 1 : 2) : 0;
}

static int known_derived_layer(Check *c,Task t,V *layer) {
    return origin_mismatch(c,t,layer,ORIGINAL_INPUT);
}

static void check_cell_filters(Check *c,V *v,V *ms,size_t n) {
    int match=0,distance=0,layer=0,text=0,primary=0,placement=0,listed=0,negative=0;
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=ITEM(ms,i);
        Str k=is_node(m,N_CellFilter) ? TXT(m,"kind") : svrf_text(m);
        match|=equals(k,"WITH MATCH")||equals(k,"WITH MATCH GOLDEN");
        distance|=equals(k,"OVER")||equals(k,"UNDER");
        layer|=equals(k,"WITH LAYER")||equals(k,"WITH LAYER HIER")||equals(k,"NOT WITH LAYER");
        text|=contains(k,"WITH_TEXT"); primary|=equals(k,"PRIMARY ONLY");
    }
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=ITEM(ms,i);
        if (!is_node(m,N_CellFilter)) continue;
        Str k=TXT(m,"kind"); const char *problem=NULL;
        if (equals(k,"LIST")) {
            if (listed || n>1) problem="Specify one LIST instead of explicit cell names";
            listed=1;
        } else if (equals(k,"INSIDE PLACEMENT")||equals(k,"NOT INSIDE PLACEMENT")) {
            if (match||distance||layer||text||primary) problem="Placement selection is incompatible with another filter";
            placement=1;
        } else if ((equals(k,"WITH PLACEMENT PROPERTY")||equals(k,"NOT WITH PLACEMENT PROPERTY")) && !placement)
            problem="Placement properties require a preceding placement selection";
        else if (equals(k,"WITH PROPERTY")||equals(k,"NOT WITH PROPERTY")) {
            if (match||distance) problem="Geometry properties cannot be combined with matching, UNDER or OVER";
            else if (equals(k,"NOT WITH PROPERTY") && negative) problem="NOT WITH PROPERTY may appear only once";
            negative|=equals(k,"NOT WITH PROPERTY");
        } else if (contains(k,"WITH_TEXT") && match) problem="Text selection cannot be combined with matching";
        else if (equals(TXT(v,"op"),"NOT INSIDE CELL") &&
                 (equals(k,"WITH LAYER")||equals(k,"WITH LAYER HIER")||equals(k,"NOT WITH LAYER")) &&
                 svrf_count(get(m,"arguments"))>1)
            error(c,ITEM(get(m,"arguments"),1),"semantic.cell.filter_layer_count","Expected one filter layer");
        if (problem) error(c,m,"semantic.cell.filter_conflict",problem);
    }
    if (!n || (n==1 && !listed)) error(c,v,"semantic.cell.selector","Expected an input layer and cell names or LIST");
}
static V *select_macro(Scope *s) {
    s=macro_scope(s); return s ? s->owner : NULL;
}
static V *common_grid_fields(Guard *guard,V *op) {
    if (guard && is_node(guard->key,N_GridDirectionChoice) &&
        grid_header(get(guard->key,guard->yes ? "then_body" : "else_body"))==op)
        return get(guard->key,"rows");
    return NULL;
}
static double read_precision(void *ctx,V *node,PPRegion *region);
static DatabaseUnits *database_units(Check *c) {
    if (!c->units) c->units=db_units_build(c->d,get(c->d->root,"statements"),c->guards,read_precision,c);
    return c->units;
}
static int numeric_layer_expr(V *v) {
    if (is_node(v,N_NumberLiteral)) return 1;
    if (is_node(v,N_FuncCall)) return numeric_function(TXT(v,"name"));
    Str op=TXT(v,"op");
    if (is_node(v,N_UnaryOp)) return equals(op,"+") || equals(op,"-") || equals(op,"~") || equals(op,"!");
    return is_node(v,N_BinaryOp) && (equals(op,"+") || equals(op,"-") || equals(op,"*") || equals(op,"/") ||
           equals(op,"%") || equals(op,"^") || equals(op,"&&") || equals(op,"||"));
}
static GridKind numeric_layer_kind(double n) {
    return n>=0 && n<=1048575 && is_integer(n) ? GRID_ORIGINAL : GRID_INVALID;
}
static GridKind grid_type(GridKind k) {
    return k==GRID_ORIGINAL ? GRID_POLYGON : k==GRID_INVALID ? GRID_UNKNOWN : k;
}
static int copy_or_alias(V *v) {
    return is_node(v,N_LayerRef) || is_node(v,N_StringLiteral) ||
           (is_node(v,N_DRCOp) && (equals(TXT(v,"op"),"DFM COPY") || equals(TXT(v,"op"),"DFM OR") ||
                                  equals(TXT(v,"op"),"ROTATE") || equals(TXT(v,"op"),"DFM SHIFT"))) ||
           (is_node(v,N_UnaryOp) && equals(TXT(v,"op"),"COPY"));
}
static int named_fact(void *ctx,V *ref,Str name,double *result,int layer,PPRegion *query) {
    Variables *vars=ctx; Check *c=vars->c; Task t=vars->t;
    Name *e=symbol(c,name,0);
    if (!query) query=condition(c,t.guard);
    if (!e || !query) return 0;
    V *macro=select_macro(t.scope);
    for (Def *d=e->defs;macro && d;d=d->next)
        if (d->kind==S_PARAM && d->scope && d->scope->owner==macro) return 0;
    for (Scope *s=t.scope;;s=s->parent) {
        PPPath *paths=NULL;
        double agreed=0;
        int status=SCALAR_UNKNOWN;
        if (s && is_node(s->owner,N_PropertyBlock))
            for (Def *d=e->defs;d;d=d->next)
                if (d->kind==S_PARAM && d->node==s->owner) return 0;
        for (Def *d=e->defs;d;d=d->next) {
            int variable=d->kind==S_VAR && is_node(d->node,N_VariableDef);
            if ((layer ? d->kind!=S_LAYER && !(layer==2 && variable) : !variable) ||
                (s ? !d->scope || d->scope->owner!=s->owner : d->scope!=NULL) ||
                svrf_node_span(d->node).end.byte>svrf_node_span(ref).begin.byte) continue;
            PPRegion *r=condition(c,d->guard);
            if (!r || !pp_compatible(r,query)) continue;
            double number;
            if (layer && !variable) {
                V *expr=get(d->node,"expression");
                number=is_node(d->node,N_LayerDef) ? (layer==2 ? GRID_ORIGINAL : GRID_POLYGON) :
                    copy_or_alias(expr) ? (layer==2 ? d->selection_alias : grid_type(d->selection_alias)) :
                    layer==2 && numeric_layer_expr(expr) ? d->selection_alias :
                    grid_output_kind(expr,common_grid_fields(d->guard,expr),c->guards,r,query);
                if (number==GRID_UNKNOWN) return 0;
            } else {
                number=d->scalar;
                if (!isfinite(number)) return 0;
                status|=d->scalar_status;
                if (layer==2) number=(d->scalar_status & SCALAR_KNOWN) && integral_literal(c->d,ITEM(get(d->node,"values"),0)) ?
                    numeric_layer_kind(number) : GRID_INVALID;
            }
            if (paths && number!=agreed) return 0;
            agreed=number; pp_remember(c->guards,&paths,r);
        }
        if (paths) {
            if (pp_coverage(c->guards,paths,query)!=2) return 0;
            *result=agreed;
            return layer ? SCALAR_KNOWN : status;
        }
        if (!s) return 0;
    }
}
static int grid_or_scalar_fact(void *ctx,V *ref,double *result,int layer,PPRegion *query) {
    return named_fact(ctx,ref,TXT(ref,is_node(ref,N_LayerRef) ? "name" : "value"),result,layer,query);
}
/* All covering declarations must be nonnumeric before rejecting a variable. */
static int nonscalar_variable(Check *c,Task t,Name *e,size_t before) {
    for (Def *d=e->defs;d;d=d->next) {
        if (d->kind!=S_VAR || !visible(t.scope,d->scope) || !symbol_compatible(c,d->guard,t.guard) ||
            svrf_node_span(d->node).end.byte>before) continue;
        V *values=get(d->node,"values");
        if (!is_node(d->node,N_VariableDef) || svrf_boolean(get(d->node,"environment")) ||
            (svrf_count(values)==1 && !is_node(ITEM(values,0),N_StringLiteral))) return 0;
    }
    return 1;
}
static int precision_lookup(void *ctx,Str name,double *value) {
    Variables *vars=ctx;
    Task t=vars->t;
    Name *e=symbol(vars->c,name,0);
    size_t before=svrf_node_span(t.n).begin.byte;
    if (symbol_cover(vars->c,e,t,BIT(S_VAR),before)!=2) return 0;
    int status=named_fact(ctx,t.n,name,value,0,NULL);
    if (status) return status;
    *value=nonscalar_variable(vars->c,t,e,before) ? 0 : NAN;
    return SCALAR_KNOWN;
}
static double read_precision(void *ctx,V *node,PPRegion *region) {
    Check *c=ctx;
    Guard guard={.logical=region};
    Variables vars={c,{.n=node,.guard=&guard}};
    return precision_scale(c->d,get(node,"arguments"),precision_head(get(node,"keywords"))==PREC_DECK,
                           precision_lookup,&vars);
}
static int prior_scalar(void *ctx,V *ref,double *result) { return grid_or_scalar_fact(ctx,ref,result,0,NULL); }
int def_prior_scalar(void *ctx,V *ref,double *result) {
    DefCheck *def=ctx;
    Variables vars={def->c,def->t};
    return prior_scalar(&vars,ref,result);
}
static int output_number(void *ctx,PPRegion *region,V *expr,double *result) {
    Guard guard={.logical=region}; Variables vars={ctx,{.guard=&guard}};
    if (!known_scalar_using(vars.c->d,expr,result,prior_scalar,&vars)) return SCALAR_UNKNOWN;
    if (is_integer(fabs(*result)) && !integral_named_operand(vars.c->d,expr,prior_scalar,&vars))
        return SCALAR_FRACTION;
    return SCALAR_KNOWN;
}
static void result_scalar(void *ctx,V *v) {
    Variables *var=ctx; queue(var->c,v,var->t.scope,var->t.guard,R_SCALAR);
}
static int variable_operand(void *ctx,V *ref,double *result) {
    return is_node(ref,N_LayerRef) && prior_scalar(ctx,ref,result);
}
static void remember_scalar(Check *c,Task t,V *args) {
    if (svrf_count(args)!=1 || svrf_boolean(get(t.n,"environment"))) return;
    Variables source={c,t}; V *rhs=ITEM(args,0); double value;
    if (!known_scalar_using(c->d,rhs,&value,variable_operand,&source)) return;
    Name *e=symbol(c,TXT(t.n,"name"),0);
    for (Def *d=e ? e->defs : NULL;d;d=d->next) if (d->node==t.n) {
        d->scalar=value;
        if (fabs(value)==1) d->scalar_status=unit_sides(c->d,rhs,prior_scalar,&source);
        else d->scalar_status=is_integer(fabs(value)) && !integral_operand(c->d,rhs,prior_scalar,&source) ?
            SCALAR_FRACTION : SCALAR_KNOWN;
        break;
    }
}
static int region_scalar(void *ctx,PPRegion *r,V *ref,double *result) { return grid_or_scalar_fact(ctx,ref,result,0,r); }
static GridKind layer_type(void *ctx,V *ref);
static void assertion_layer(void *ctx,V *arg) {
    Variables *vars=ctx;
    Task t=vars->t;
    t.n=arg;
    t.role=R_LAYER;
    Str name=TXT(arg,is_node(arg,N_StringLiteral) ? "value" : "name");
    check_reference(vars->c,t,name,LAYER_REFS,"semantic.reference.undefined",1);
}
static int assertion_scalar(void *ctx,V *ref,double *result) {
    /* A reference in the assertion body has the definition's span, not the call's. */
    Variables *vars=ctx;
    return named_fact(ctx,vars->t.n,TXT(ref,"name"),result,0,NULL);
}
static unsigned char *assertion_call(Check *c,Task t,V *macro) {
    Variables vars={c,t};
    return validate_dfm_assert_call(c->d,macro,t.n,assertion_scalar,layer_type,result_scalar,assertion_layer,&vars,
                                    db_scale(database_units(c),condition(c,t.guard)));
}
static V *dfm_or_input(void *ctx,V *layer,GridKind *kind,int strict);
static int copy_facets(void *ctx,V *layer,int multiple);
static GridKind grid_layer_kind(void *ctx,V *ref) {
    if (is_node(ref,N_LayerRef) || is_node(ref,N_StringLiteral)) {
        double value;
        return grid_or_scalar_fact(ctx,ref,&value,1,NULL) ? (GridKind)(int)value : GRID_UNKNOWN;
    }
    if (copy_or_alias(ref)) return grid_type(layer_type(ctx,ref));
    Variables *vars=ctx; PPRegion *r=condition(vars->c,vars->t.guard);
    return r ? grid_output_kind(ref,NULL,vars->c->guards,r,r) : GRID_UNKNOWN;
}
static GridKind layer_type(void *ctx,V *ref) {
    int derived=0,copied=0;
    while ((is_node(ref,N_UnaryOp) && equals(TXT(ref,"op"),"COPY")) ||
           (is_node(ref,N_DRCOp) && (equals(TXT(ref,"op"),"ROTATE") || equals(TXT(ref,"op"),"DFM SHIFT")))) {
        derived=1; copied|=is_node(ref,N_UnaryOp);
        ref=is_node(ref,N_UnaryOp) ? get(ref,"operand") : ITEM(get(ref,"operands"),0);
    }
    GridKind k;
    if (is_node(ref,N_LayerRef) || is_node(ref,N_StringLiteral)) {
        double value;
        k=grid_or_scalar_fact(ctx,ref,&value,2,NULL) ? (GridKind)(int)value : GRID_UNKNOWN;
    } else if (numeric_layer_expr(ref)) {
        Variables *vars=ctx; double value;
        if (!integral_literal(vars->c->d,ref)) k=GRID_INVALID;
        else k=known_scalar_using(vars->c->d,ref,&value,prior_scalar,ctx) ? numeric_layer_kind(value) : GRID_ORIGINAL;
    } else if (is_node(ref,N_DRCOp) && equals(TXT(ref,"op"),"DFM COPY"))
        k=dfm_copy_result(((Variables *)ctx)->c->d,ref,layer_type,copy_facets,ctx,0);
    else if (is_node(ref,N_DRCOp) && equals(TXT(ref,"op"),"DFM OR"))
        k=dfm_or_result(((Variables *)ctx)->c->d,ref,dfm_or_input,ctx,0);
    else k=grid_layer_kind(ctx,ref);
    if (copied && (k==GRID_ERROR || k==GRID_INVALID)) return GRID_UNKNOWN;
    return derived && k==GRID_ORIGINAL ? GRID_POLYGON : k;
}
/* DFM OR needs the property producer as well as its primary geometry. Follow
   only unambiguous earlier definitions, in their own scope and guard. */
static V *dfm_or_input(void *ctx,V *layer,GridKind *kind,int strict) {
    Variables vars=*(Variables *)ctx;
    Check *c=vars.c;
    V *source=NULL;
    for (;;) {
        *kind=layer_type(&vars,layer);
        if (*kind!=GRID_UNKNOWN && (!strict || source)) return source;
        while (is_node(layer,N_LayerRef) || is_node(layer,N_StringLiteral)) {
            Name *e=symbol(c,TXT(layer,is_node(layer,N_LayerRef) ? "name" : "value"),0);
            PPRegion *query=condition(c,vars.t.guard);
            if (!e || !query) return source;
            Def *owner=NULL;
            for (Scope *s=vars.t.scope;;s=s->parent) {
                for (Def *p=e->defs;p;p=p->next) {
                    if ((s ? s->owner : NULL)!=(p->scope ? p->scope->owner : NULL)) continue;
                    if (p->kind!=S_LAYER && p->kind!=S_PARAM && p->kind!=S_VAR) continue;
                    PPRegion *r=condition(c,p->guard);
                    if (!r || !pp_compatible(r,query)) continue;
                    if (p->kind==S_PARAM) return source;
                    if (svrf_node_span(p->node).end.byte>svrf_node_span(layer).begin.byte) continue;
                    if (owner || !pp_guaranteed(r,query) || !is_node(p->node,N_LayerAssignment)) return source;
                    owner=p;
                }
                if (owner || !s) break;
            }
            if (!owner) return source;
            vars.t.scope=owner->scope; vars.t.guard=owner->guard;
            layer=get(owner->node,"expression");
        }
        if (!is_node(layer,N_DRCOp) || !svrf_count(get(layer,"operands"))) return source;
        if (equals(TXT(layer,"op"),"DFM PROPERTY MERGE")) {
            *kind=GRID_POLYGON;
            return source ? source : layer;
        }
        if (!equals(TXT(layer,"op"),"DFM PROPERTY")) return source;
        if (!source) source=layer;
        layer=ITEM(get(layer,"operands"),0);
    }
}
static GridKind selection_layer_kind(void *ctx,V *ref) {
    GridKind k=layer_type(ctx,ref);
    return k==GRID_INVALID ? GRID_ERROR : k;
}
static void remember_selection_alias(Check *c,Task t) {
    V *expr=get(t.n,"expression");
    if (!copy_or_alias(expr) && (!(c->d->semantic_features&NEED_SELECTION_LAYER_KIND) || !numeric_layer_expr(expr))) return;
    Name *e=symbol(c,TXT(t.n,"name"),0);
    for (Def *d=e ? e->defs : NULL;d;d=d->next) if (d->node==t.n) {
        Variables source={c,t};
        d->selection_alias=layer_type(&source,expr); break;
    }
}
static GridCheck grid_check(Variables *vars) {
    Check *c=vars->c;
    return (GridCheck){c->guards,condition(c,vars->t.guard),database_units(c),region_scalar,grid_layer_kind,vars};
}
static int prior_polygon_fact(Check *c,Task t,V *expr,int want_virtual,PPRegion *r,Str *source) {
    Name *e=symbol(c,TXT(expr,is_node(expr,N_LayerRef) ? "name" : "value"),0);
    V *params=get(select_macro(t.scope),"params");
    if (!e || !r) return 0;
    for (size_t i=0;i<svrf_count(params);i++) if (equal(e->id,svrf_text(ITEM(params,i)))) return 0;
    for (Scope *s=t.scope;;s=s->parent) {
        PPPath *paths=NULL; int agreed=0; Str name={0};
        if (s && is_node(s->owner,N_PropertyBlock)) {
            for (Def *d=e->defs;d;d=d->next)
                if (d->kind==S_PARAM && d->node==s->owner) return 0;
        }
        for (PolyFact *f=e->poly;f;f=f->next) {
            if (f->owner!=(s ? s->owner : NULL) || f->end>svrf_node_span(expr).begin.byte || !pp_compatible(f->region,r)) continue;
            int value=want_virtual ? f->virtual_property : (int)f->state;
            if (source) {
                if (!f->source.data || (paths && !equal(name,f->source))) return 0;
                name=f->source; value=1;
            }
            if (!value || (!want_virtual && paths && value!=agreed)) return 0;
            agreed=want_virtual ? agreed|value : value; pp_remember(c->guards,&paths,f->region);
        }
        if (paths) {
            if (pp_coverage(c->guards,paths,r)!=2) return 0;
            if (source) *source=name;
            return agreed;
        }
        if (!s) return 0;
    }
}
static int property_origin(void *ctx,V *expr,PPRegion *r) {
    Variables *vars=ctx;
    if (is_node(expr,N_LayerRef) || is_node(expr,N_StringLiteral))
        return prior_polygon_fact(vars->c,vars->t,expr,1,r,NULL);
    if (is_node(expr,N_NumberLiteral)) {
        Str digits=layer_digits(TXT(expr,"value")); return digits.size && in_layer_range(digits) ? ORIGIN_PHYSICAL : 0;
    }
    Str op=TXT(expr,"op");
    if (equals(op,"DFM PROPERTY SINGLETON")) return ORIGIN_SINGLETON;
    if (equals(op,"DFM PROPERTY NET")) return ORIGIN_INDEXED;
    return equals(op,"RECTANGLES") || equals(op,"DFM DIRECTION") || equals(op,"OFFGRID") ||
           equals(op,"OFFGRID DIRECTIONAL") ? ORIGIN_PHYSICAL : 0;
}
static PolyState polygon_state(Check *c,Task t,V *expr) {
    for (;;) {
        if (is_node(expr,N_UnaryOp) && equals(TXT(expr,"op"),"COPY")) expr=get(expr,"operand");
        else if (is_node(expr,N_DRCOp) && polygon_op_name(TXT(expr,"op")) && !equals(TXT(expr,"op"),"HOLES"))
            expr=ITEM(get(expr,"operands"),0);
        else break;
    }
    if (is_node(expr,N_LayerRef) || is_node(expr,N_StringLiteral))
        return (PolyState)prior_polygon_fact(c,t,expr,0,condition(c,t.guard),NULL);
    if (is_node(expr,N_NumberLiteral)) {
        Str num=layer_digits(TXT(expr,"value")); return num.size && in_layer_range(num) ? POLY_MERGED : POLY_UNKNOWN;
    }
    Str op=TXT(expr,"op");
    if (equals(op,"DFM TEXT") || equals(op,"DFM READ")) return POLY_UNMERGED;
    if (equals(op,"DFM EXPAND EDGE")) {
        V *ms=get(expr,"modifiers");
        for (size_t i=0;i<svrf_count(ms);i++) if (equals(TXT(ITEM(ms,i),"kind"),"UNMERGED")) return POLY_UNMERGED;
        return POLY_MERGED;
    }
    if (equals(op,"DFM MERGE") || equals(op,"DFM PROPERTY MERGE") || equals(op,"OR") || equals(op,"EXTENTS") || equals(op,"HOLES") || equals(op,"EXPAND TEXT")) return POLY_MERGED;
    if (equals(op,"DFM COPY")) {
        V *ms=get(expr,"modifiers");
        for (size_t i=0;i<svrf_count(ms);i++) {
            V *f=ITEM(ms,i);
            if (equals(TXT(f,"kind"),"UNMERGED")) return POLY_UNMERGED;
            if (equals(TXT(f,"kind"),"REGION")) {
                V *a=get(f,"arguments");
                for (size_t j=0;j<svrf_count(a);j++) if (equals(TXT(ITEM(a,j),"kind"),"UNMERGED")) return POLY_UNMERGED;
                return POLY_MERGED;
            }
        }
    }
    return POLY_UNKNOWN;
}
static Str copy_source(Check *c,Task t,V *expr,PPRegion *r) {
    Str src={0};
    for (;;) {
        if (is_node(expr,N_UnaryOp) && equals(TXT(expr,"op"),"COPY")) expr=get(expr,"operand");
        else if (is_node(expr,N_DRCOp) && equals(TXT(expr,"op"),"DFM COPY")) {
            V *ms=get(expr,"modifiers"),*args=get(expr,"operands"); int keep=svrf_count(args)==1;
            for (size_t i=0;i<svrf_count(ms);i++) {
                Str mode=TXT(ITEM(ms,i),"kind");
                if (equals(mode,"REGION") || equals(mode,"OUTER") || equals(mode,"UNMERGED")) return lit("");
                if (!equals(mode,"SELECT") && !equals(mode,"CELL LIST") && !equals(mode,"UID")) keep=0;
            }
            if (!keep) return src;
            expr=ITEM(args,0);
        } else break;
    }
    if (is_node(expr,N_LayerRef) || is_node(expr,N_StringLiteral)) prior_polygon_fact(c,t,expr,0,r,&src);
    return src;
}
static int size_preserving(void *ctx,V *layer) {
    Variables *v=ctx; PPRegion *r=condition(v->c,v->t.guard);
    return preserving_kind(v->c->preservation,copy_source(v->c,v->t,layer,r),r);
}
static int copy_facets(void *ctx,V *layer,int multiple) {
    Variables *vars=ctx; Check *c=vars->c; Task t=vars->t; PPRegion *r=condition(c,t.guard);
    Str src=copy_source(c,t,layer,r);
    int k=src.data && !src.size ? COPY_DEFAULT : preserving_kind(c->preservation,src,r);
    if (polygon_state(c,t,layer)==POLY_UNMERGED) k|=COPY_UNMERGED;
    if (multiple && (c->d->semantic_features&NEED_VIRTUAL_PROPERTY_LAYER)) {
        int origin=property_origin(ctx,layer,r);
        if (origin && !(origin&ORIGIN_PHYSICAL)) k|=COPY_VIRTUAL;
    }
    return k;
}
static void remember_polygon(Check *c,Task t) {
    unsigned flags=c->d->semantic_features;
    if (!(flags&(NEED_POLYGON_STATE|NEED_VIRTUAL_PROPERTY_LAYER|NEED_COPY_FACTS|HAS_PRESERVATION))) return;
    PPRegion *r=condition(c,t.guard); if (!r) return;
    Name *e=symbol(c,TXT(t.n,"name"),1);
    V *expr=get(t.n,"expression"); Variables vars={c,t};
    int virtual_property=!(flags&NEED_VIRTUAL_PROPERTY_LAYER) ? 0 :
                         is_node(t.n,N_LayerDef) ? ORIGIN_PHYSICAL : property_origin(&vars,expr,r);
    PolyState state=!(flags&(NEED_POLYGON_STATE|NEED_COPY_FACTS)) ? POLY_UNKNOWN :
                    is_node(t.n,N_LayerDef) ? POLY_MERGED : polygon_state(c,t,expr);
    Str src={0};
    if ((flags&NEED_COPY_FACTS) || c->preservation) {
        if (!is_node(t.n,N_LayerDef)) src=copy_source(c,t,expr,r);
        else if (c->preservation) src=e->id;
    }
    PolyFact *f=alloc_mem(c->d,sizeof(*f));
    *f=(PolyFact){e->poly,t.scope ? t.scope->owner : NULL,r,svrf_node_span(t.n).end.byte,state,virtual_property,src}; e->poly=f;
}
static void push_input(Check *c,Task t,V *layer) {
    Variables vars={c,t};
    GridKind kind=grid_layer_kind(&vars,layer);
    if (kind==GRID_EDGE || kind==GRID_ERROR)
        error(c,layer,"semantic.push.layer_kind","PUSH requires an original or derived polygon layer");
}
enum { VIA_REDUNDANCY, VIA_COUNT, VIA_TRANSITION };
static void via_spec(Check *c,Task t,V *site,int family) {
    PPRegion *query=condition(c,t.guard); PPPath *all=NULL,*prior=NULL;
    V *macro=select_macro(t.scope);
    Str id=TXT(site,"value");
    int count=family==VIA_COUNT,transition=family==VIA_TRANSITION;
    if (!query || (transition && id.size && memchr(id.data,'$',id.size))) return;
    Name *e=symbol(c,id,0);
    for (Def *d=e ? e->defs : NULL;d;d=d->next) {
        if (!visible(t.scope,d->scope)) continue;
        if (d->kind==S_PARAM && macro && d->scope && d->scope->owner==macro) return;
        PPRegion *r=condition(c,d->guard);
        if (!r) continue;
        if (count && d->kind==S_VIA_COUNT_SEEN) pp_remember(c->guards,&prior,r);
        else if (transition ? (d->kind==S_LAYER && is_node(d->node,N_DfmSpec) && equals(TXT(d->node,"kind"),"VIA") &&
                                !TXT(d->node,"variant").size) : d->kind==(count ? S_VIA_COUNT : S_VRA)) {
            pp_remember(c->guards,&all,r);
            if (!count || (macro && macro!=select_macro(d->scope))) pp_remember(c->guards,&prior,r);
        }
    }
    int level=pp_coverage(c->guards,prior,query);
    if (level==2) return;
    int full=pp_coverage(c->guards,all,query);
    if (transition) note(c,site,level ? "semantic.transition.conditional_spec" : "semantic.transition.unknown_spec",
                         lit(level ? "The via specification is not available on every path" : "No matching DFM SPEC VIA"),0);
    else if (full==2 && !level) error(c,site,"semantic.via.spec_order","The count specification must precede this operation");
    else if (level || full) note(c,site,"semantic.via.conditional_spec",lit("The required specification is not available on every path"),0);
    else note(c,site,"semantic.via.unknown_spec",lit("No matching via redundancy specification"),0);
}
static void stack_shape(void *ctx,V *site) {
    Variables *vars=ctx;
    Check *c=vars->c;
    Task t=vars->t;
    PPRegion *query=condition(c,t.guard);
    Str id=TXT(site,is_node(site,N_StringLiteral) ? "value" : "name");
    if (!query || (id.size && memchr(id.data,'$',id.size))) return;
    V *params=get(select_macro(t.scope),"params");
    if (svrf_count(params)) {
        Str key=upper(c->d,id);
        for (size_t i=0;i<svrf_count(params);i++) if (equal(key,svrf_text(ITEM(params,i)))) return;
    }
    Name *e=symbol(c,id,0);
    PPPath *all=NULL,*stripe=NULL;
    for (Def *d=e ? e->defs : NULL;d;d=d->next) {
        if (d->kind!=S_LAYER || !is_node(d->node,N_DfmSpec) || !equals(TXT(d->node,"kind"),"FILL") ||
            !equals(TXT(d->node,"variant"),"SHAPE") || !visible(t.scope,d->scope)) continue;
        PPRegion *r=condition(c,d->guard);
        if (!r) continue;
        pp_remember(c->guards,&all,r);
        V *body=get(d->node,"body");
        for (size_t j=0;j<svrf_count(body);j++) {
            if (is_node(ITEM(body,j),N_DfmClause) && head(ITEM(body,j),"STRIPE"))
                pp_remember(c->guards,&stripe,r);
        }
    }
    int level=pp_coverage(c->guards,all,query);
    if (level<2) note(c,site,level ? "semantic.dfm_fill.conditional_shape" : "semantic.dfm_fill.unknown_shape",
                      lit(level ? "The fill shape is not available on every path" : "No matching DFM SPEC FILL SHAPE"),0);
    else if (pp_coverage(c->guards,stripe,query)==2)
        error(c,site,"semantic.dfm_fill.stack_stripe","FILLSTACK cannot use a STRIPE shape");
}

static void fill_spec(Check *c,Task t,V *site) {
    PPRegion *query=condition(c,t.guard);
    Str id=TXT(site,is_node(site,N_StringLiteral) ? "value" : "name");
    if (!query || (id.size && memchr(id.data,'$',id.size))) return;
    V *params=get(select_macro(t.scope),"params");
    if (svrf_count(params)) {
        Str key=upper(c->d,id);
        for (size_t i=0;i<svrf_count(params);i++) if (equal(key,svrf_text(ITEM(params,i)))) return;
    }
    Name *e=symbol(c,id,0);
    PPPath *paths=NULL;
    V *single=NULL;
    size_t count=0;
    for (Def *d=e ? e->defs : NULL;d;d=d->next) {
        if (d->kind!=S_LAYER || !is_node(d->node,N_DfmSpec) || !equals(TXT(d->node,"kind"),"FILL") ||
            TXT(d->node,"variant").size || !visible(t.scope,d->scope)) continue;
        PPRegion *r=condition(c,d->guard);
        if (!r) continue;
        pp_remember(c->guards,&paths,r);
        single=d->node; count++;
    }
    int level=pp_coverage(c->guards,paths,query);
    if (level!=2) note(c,site,level ? "semantic.dfm_fill.conditional_spec" : "semantic.dfm_fill.unknown_spec",
                       lit(level ? "The fill specification is not available on every path" : "No matching DFM SPEC FILL"),0);
    else if (count==1) validate_fill_outputs(c->d,t.n,single,params);
}
static void original_operand(Check *c,Task t,V *layer,Str op,const char *range_code,const char *kind_code) {
    V *literal=is_node(layer,N_UnaryOp) && equals(TXT(layer,"op"),"+") ? get(layer,"operand") : layer;
    if (is_node(literal,N_NumberLiteral)) {
        if (original_layer_number(c->d,literal)<0)
            error(c,layer,range_code,"Original layer number must be an integer from 0 to 1048575");
    } else {
        int mismatch=is_node(layer,N_UnaryOp) || is_node(layer,N_BinaryOp) || is_node(layer,N_DRCOp) ||
                     is_node(layer,N_ConstrainedExpr) || is_node(layer,N_FuncCall) ? 2 : known_derived_layer(c,t,layer);
        if (is_node(t.n,N_Directive) && layout_shapes_head(t.n)==LS_POLYGON &&
            (is_node(layer,N_LayerRef) || is_node(layer,N_StringLiteral))) {
            Name *e=symbol(c,TXT(layer,is_node(layer,N_LayerRef) ? "name" : "value"),0);
            if (e && symbol_cover(c,e,t,BIT(S_VAR),svrf_node_span(layer).begin.byte)==2 &&
                !symbol_cover(c,e,t,LAYER_REFS,SIZE_MAX)) mismatch=2;
        }
        if (mismatch) note(c,layer,kind_code,join(c->d,op,lit(" requires an original input layer")),mismatch==2);
    }
}
static void selection_original(void *ctx,V *arg) {
    Variables *vars=ctx;
    original_operand(vars->c,vars->t,arg,lit("Check selection"),NULL,"semantic.rule_selection.original_layer");
    queue(vars->c,arg,vars->t.scope,vars->t.guard,R_LAYER);
}
static void check_device_layer(Check *c,Task t,V *ms) {
    size_t count=0;
    V *block=NULL,*second=NULL;
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *field=ITEM(ms,i);
        if (is_node(field,N_PropertyBlock)) block=field;
        else if (is_node(field,N_LayerRef) || is_node(field,N_StringLiteral)) {
            if (++count==2) second=field;
            int bad=origin_mismatch(c,t,field,DFM_INPUT);
            if (bad) note(c,field,"semantic.device_layer.property_source",
                          lit("ANNOTATE requires a DFM PROPERTY output layer"),bad==2);
            queue(c,field,t.scope,t.guard,R_LAYER);
        }
    }
    if (second && (!block || !svrf_count(get(block,"properties"))))
        error(c,second,"semantic.device_layer.annotation_program",
              "Multiple annotation layers require a device annotation program");
    if (block) {
        /* Declaration collection normally stops at a layer assignment. */
        collect_scoped(c,block,t.scope,t.guard);
        queue(c,block,t.scope,t.guard,R_PROPERTY);
    }
}

static Str comparison_name(V *v) {
    return v ? TXT(v,is_node(v,N_StringLiteral) ? "value" : "name") : lit("");
}

static void record_device_choice(Check *c,Task t,int kind,int sides,int names,V *site) {
    Str type=comparison_name(kind==LVS_DEVICE_TYPE ? site : get(site,"component_type"));
    Str model=kind==LVS_DEVICE_TYPE ? lit("") : comparison_name(get(site,"component_subtype"));
    Str model_key=upper(c->d,model);
    Name *key=symbol(c,type,1);
    V *owner=t.scope ? t.scope->owner : NULL;
    PPRegion *region=condition(c,t.guard);
    /* Group case-only conflicts separately so conditional CASE declarations
       can remove them without suppressing exact duplicate declarations. */
    PPPath *conflicts[4]={NULL},*excluded[4]={NULL,c->case_types,c->case_subtypes,c->case_either};
    for (DeviceChoice *r=key->choices;r;r=r->next) {
        if (r->kind!=kind || !(sides&r->sides) || r->owner!=owner || !equal(r->model_key,model_key)) continue;
        if (kind==LVS_FILTER && same_short_groups(c->d,r->node,t.n,names)) continue;
        int diff=c->case_types && !equal(type,r->type) && !lvs_component_family(key->id).size;
        if (c->case_subtypes && !equal(model,r->model)) diff|=2;
        pp_remember(c->guards,&conflicts[diff],r->region);
    }
    int level=0;
    for (int i=0;i<4 && level<2;i++) if (conflicts[i]) {
        int hit=pp_coverage_excluding(c->guards,conflicts[i],excluded[i],region);
        if (hit>level) level=hit;
    }
    if (level) {
        if (kind==LVS_DEVICE_TYPE)
            note(c,site,"semantic.lvs_device.duplicate_type",lit("Repeated LVS DEVICE TYPE user type"),level==2);
        else if (kind==LVS_MAP_DEVICE)
            note(c,site,"semantic.lvs_device.duplicate_map",lit("Repeated LVS MAP DEVICE source selector"),level==2);
        else
            note(c,site,"semantic.lvs_filter.conflicting_shorts",lit("Conflicting LVS FILTER SHORT groups"),level==2);
    }
    DeviceChoice *record=alloc_mem(c->d,sizeof(*record));
    *record=(DeviceChoice){key->choices,t.n,owner,region,kind,sides,type,model,model_key};
    key->choices=record;
}

static void check_lvs_devices(Check *c,Task t,int kind) {
    PPRegion *r=condition(c,t.guard);
    if (!r) return;
    int names=pp_coverage(c->guards,c->case_names,r)==2;
    V *args=get(t.n,"arguments"),*first=ITEM(args,0);
    if (kind==LVS_DEVICE_TYPE || kind==LVS_MAP_DEVICE) {
        validate_device_types(c->d,t.n,kind,pp_coverage(c->guards,c->case_types,r)==2,
                             pp_coverage(c->guards,c->case_subtypes,r)==2);
    } else {
        Variables vars={c,t};
        validate_lvs_filter(c->d,t.n,kind,prior_scalar,&vars,names);
        if (kind==LVS_UNUSED_OPTION) return;
    }
    int sides=0,has_short=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *a=ITEM(args,i);
        if (is_node(a,N_GeometryOption)) {
            Str key=TXT(a,"kind");
            if (equals(key,"LAYOUT")) sides|=1;
            if (equals(key,"SOURCE")) sides|=2;
            if (equals(key,"SHORT")) has_short=1;
            if (equals(key,"PROPERTY")) a=ITEM(get(a,"arguments"),0);
        }
        if (is_node(a,N_FilterProperty)) {
            V *bounds=get(a,"constraints");
            for (size_t j=svrf_count(bounds);j;j--) {
                V *val=get(ITEM(bounds,j-1),"value");
                if (is_node(val,N_LayerRef)) queue(c,val,t.scope,t.guard,R_SCALAR);
            }
        }
    }
    if (!sides) sides=3;
    if (kind==LVS_FILTER && !has_short) return;
    if (kind==LVS_DEVICE_TYPE) {
        for (size_t i=1;i<svrf_count(args);i++) {
            V *user=ITEM(args,i);
            if (!(is_node(user,N_TraceName) || is_node(user,N_StringLiteral))) break;
            record_device_choice(c,t,kind,sides,names,user);
        }
    } else if (is_node(first,N_GeometryOption)) {
        V *items=get(first,"arguments");
        for (size_t i=0;i<svrf_count(items);i++) record_device_choice(c,t,kind,sides,names,ITEM(items,i));
    } else record_device_choice(c,t,kind,sides,names,first);
}

static void check_device_layer_directive(Check *c,Task t,int kind) {
    V *args=get(t.n,"arguments");
    if (kind==DL_PUSH) {
        V *site=ITEM(args,0);
        PPRegion *query=condition(c,t.guard);
        if (!query || !(equals(TXT(site,"kind"),"SEPARATE PROPERTIES YES") ||
                        equals(TXT(site,"kind"),"SEPARATE PROPERTIES YES AGF"))) return;
        Name *e=symbol(c,lit("LVS PUSH DEVICES"),0);
        PPPath *off=NULL;
        for (Def *p=e ? e->defs : NULL;p;p=p->next) {
            if (p->kind!=S_DEVICE_PUSH || (p->scope ? p->scope->owner : NULL)!=(t.scope ? t.scope->owner : NULL))
                continue;
            if (equals(TXT(ITEM(get(p->node,"arguments"),0),"kind"),"NO"))
                pp_remember(c->guards,&off,condition(c,p->guard));
        }
        int level=pp_coverage(c->guards,off,query);
        if (level) note(c,site,"semantic.device_layer.push_disabled",
                        lit("Property separation requires device pushdown"),level==2);
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *layer=ITEM(args,i);
        if (kind==DL_LARGE) {
            original_operand(c,t,layer,lit("LVS LARGE DEVICE LAYER"),NULL,"semantic.device_layer.original_layer");
        } else {
            int bad=origin_mismatch(c,t,layer,ANNOTATED_OUTPUT);
            if (bad) note(c,layer,"semantic.device_layer.annotation_source",
                          lit("LVS ANNOTATE DEVICES requires a DEVICE LAYER ANNOTATE result"),bad==2);
            Str id=TXT(layer,is_node(layer,N_LayerRef) ? "name" : "value");
            if (!contains(id,"$") && !contains(id,"*") && !contains(id,"?"))
                define(c,id,t.n,t.scope,t.guard,S_DEVICE_ANNOTATION);
        }
        queue(c,layer,t.scope,t.guard,R_LAYER);
    }
}

static int dynamic_spec_name(Check *c,Task t,Str id) {
    if (!id.size || memchr(id.data,'$',id.size)) return 1;
    Name *e=symbol(c,id,0);
    V *macro=select_macro(t.scope);
    if (macro && e) for (Def *d=e->defs;d;d=d->next)
        if (d->kind==S_PARAM && d->node==macro) return 1;
    return 0;
}

static void contour_spec(Check *c,Task t,V *site,V *output) {
    Str id=comparison_name(site),label=comparison_name(output);
    if (!condition(c,t.guard) || dynamic_spec_name(c,t,id)) return;
    Name *e=symbol(c,id,0);
    int level=symbol_cover(c,e,t,BIT(S_CONTOUR_SPEC),SIZE_MAX);
    if (level!=2) {
        note(c,site,level ? "semantic.dfm_contour.conditional_spec" : "semantic.dfm_contour.unknown_spec",
             lit(level ? "The contour specification is not available on every path" : "No matching DFM SPEC CONTOUR"),0);
        return;
    }
    if (dynamic_spec_name(c,t,label)) return;
    level=symbol_cover_for(c,e,t,BIT(S_CONTOUR_SPEC),SIZE_MAX,upper(c->d,label));
    if (level!=2) note(c,output,level ? "semantic.dfm_contour.conditional_output" : "semantic.dfm_contour.unknown_output",
                       lit(level ? "The contour output is not available on every path" : "No matching OUTPUT in DFM SPEC CONTOUR"),0);
}

static void extend_spec(Check *c,Task t,V *site) {
    Str id=comparison_name(site);
    if (!condition(c,t.guard) || dynamic_spec_name(c,t,id)) return;
    Name *e=symbol(c,id,0);
    int level=symbol_cover(c,e,t,BIT(S_EXTEND_SPEC),SIZE_MAX);
    if (level!=2) note(c,site,level ? "semantic.dfm_extend.conditional_spec" : "semantic.dfm_extend.unknown_spec",
                       lit(level ? "The extension specification is not available on every path" : "No matching DFM SPEC EXTEND"),0);
}

static void opcheck(Check *c,Task t) {
    V *v=t.n,*args=get(v,"operands"),*cs=get(v,"constraints"),*ms=get(v,"modifiers");
    Str op=TXT(v,"op"); size_t i,n=svrf_count(args);
    if (equals(op,"DEVICE LAYER") && svrf_count(ms)) { check_device_layer(c,t,ms); return; }
    if (equals(op,"SIZE")) {
        Variables vars={c,t}; validate_size(c->d,v,prior_scalar,grid_layer_kind,c->preservation ? size_preserving : NULL,
                                           &vars,db_scale(database_units(c),condition(c,t.guard)));
    }
    if (equals(op,"DFM SIZE")) {
        Variables vars={c,t}; validate_dfm_size(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (polygon_op_name(op)) {
        Variables vars={c,t}; validate_polygon_selection(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (length_selection(op)) {
        Variables vars={c,t}; validate_length_selection(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"WITH NEIGHBOR") || equals(op,"NOT WITH NEIGHBOR")) {
        Variables vars={c,t}; validate_neighbor(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    EdgePair pair_mode=edge_pair_mode(op);
    if (pair_mode) {
        Variables vars={c,t};
        validate_edge_pair(c->d,v,pair_mode,selection_layer_kind,&vars);
        if (pair_mode==EDGE_PAIR_COUNT) validate_edge_count(c->d,cs,prior_scalar,&vars);
    }
    if (equals(op,"WITH WIDTH") || equals(op,"NOT WITH WIDTH")) {
        Variables vars={c,t}; validate_width(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"GROW") || equals(op,"SHRINK")) {
        Variables vars={c,t}; validate_directional_size(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"DFM HISTOGRAM")) {
        Variables vars={c,t};
        validate_histogram(c->d,v,prior_scalar,&vars);
    }
    if (op.size>4 && !memcmp(op.data,"DFM ",4)) {
        Variables vars={c,t}; validate_dfm_geometry(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"DFM COPY")) {
        Variables vars={c,t}; dfm_copy_result(c->d,v,layer_type,copy_facets,&vars,1);
    }
    if (equals(op,"DFM OR")) {
        Variables vars={c,t}; dfm_or_result(c->d,v,dfm_or_input,&vars,1);
    }
    if (equals(op,"DFM ARRAY REGION")) validate_array_region(c->d,v);
    if (equals(op,"PUSH") && n) push_input(c,t,ITEM(args,0));
    int extent=layout_extent_kind(op);
    if (extent==1 && n) {
        Variables vars={c,t}; V *x=ITEM(args,0);
        if (is_node(x,N_NumberLiteral) || (is_node(x,N_UnaryOp) && equals(TXT(x,"op"),"+")))
            original_operand(c,t,x,op,"semantic.extent.layer_number","semantic.extent.layer_kind");
        else if (is_node(x,N_FuncCall) || grid_layer_kind(&vars,x)==GRID_ERROR)
            error(c,x,"semantic.extent.layer_kind","EXTENT requires an original, polygon or edge layer");
    } else if (extent==2) {
        for (i=0;i<n;i++) original_operand(c,t,ITEM(args,i),op,"semantic.extent_drawn.layer_number","semantic.extent_drawn.original_layer");
        for (i=0;i<svrf_count(ms);i++) {
            V *ignored=get(ITEM(ms,i),"arguments");
            for (size_t j=0;j<svrf_count(ignored);j++)
                original_operand(c,t,ITEM(ignored,j),op,"semantic.extent_drawn.layer_number","semantic.extent_drawn.original_layer");
        }
    } else if (extent==3) {
        Variables vars={c,t}; validate_extent_cell(c->d,v,prior_scalar,&vars);
    }
    if (equals(op,"EXTENTS")) {
        Variables vars={c,t};
        V *mode=ITEM(ms,0);
        if (mode && equals(TXT(mode,"kind"),"CENTERS") && svrf_count(get(mode,"arguments"))) {
            double x; checked_named_scalar(c->d,ITEM(get(mode,"arguments"),0),&x,prior_scalar,&vars);
        }
        V *layers[2]={ITEM(args,0),mode && equals(TXT(mode,"kind"),"INSIDE OF LAYER") ?
                                   ITEM(get(mode,"arguments"),0) : NULL};
        for (i=0;i<2;i++) if (layers[i]) {
            GridKind kind=grid_layer_kind(&vars,layers[i]);
            if (is_node(layers[i],N_NumberLiteral) && original_layer_number(c->d,layers[i])<0)
                error(c,layers[i],"semantic.extents.layer_number","Original layer number must be an integer from 0 to 1048575");
            else if (kind==GRID_EDGE || kind==GRID_ERROR)
                error(c,layers[i],"semantic.extents.layer_kind","EXTENTS requires an original or derived polygon layer");
        }
    }
    if (equals(op,"DFM WRAP")) {
        Variables vars={c,t}; validate_wrap(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"DFM TRANSITION")) {
        Variables vars={c,t}; validate_transition(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"DFM READ") || equals(op,"DFM TEXT")) {
        int text=equals(op,"DFM TEXT");
        original_operand(c,t,ITEM(args,0),op,text ? "semantic.dfm_text.layer_number" : "semantic.dfm_read.layer_number",
                         text ? "semantic.dfm_text.original_layer" : "semantic.dfm_read.original_layer");
    }
    if (equals(op,"DFM PITCH")) {
        Variables vars={c,t};
        for (i=0;i<n;i++) {
            GridKind kind=grid_layer_kind(&vars,ITEM(args,i));
            if (kind==GRID_EDGE || kind==GRID_ERROR)
                error(c,ITEM(args,i),"semantic.dfm_pitch.layer_kind","DFM PITCH requires a polygon layer");
        }
    }
    if (equals(op,"OFFGRID")) {
        Variables vars={c,t};
        validate_offgrid(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"OFFGRID DIRECTIONAL")) {
        Variables vars={c,t}; GridCheck g=grid_check(&vars);
        validate_directional(c->d,v,common_grid_fields(t.guard,v),&g);
    }
    if (equals(op,"PATHCHK")) validate_path_check(c->d,v,select_macro(t.scope));
    if (equals(op,"DFM REDUNDANT VIAS COUNT") || equals(op,"DFM REDUNDANT VIAS") || equals(op,"DFM NON REDUNDANT VIAS")) {
        int count=equals(op,"DFM REDUNDANT VIAS COUNT");
        Variables vars={c,t};
        validate_via_fields(c->d,v,prior_scalar,&vars);
        via_spec(c,t,ITEM(args,count ? 0 : 1),count ? VIA_COUNT : VIA_REDUNDANCY);
    }
    if (equals(op,"DFM CRITICAL AREA")) validate_critical_area(c->d,v);
    if (equals(op,"DFM ANALYZE")) {
        Variables vars={c,t}; validate_analyze(c->d,v,prior_scalar,grid_layer_kind,&vars,c->guards,condition(c,t.guard));
    }
    PropertyMode pm=property_mode(op);
    if ((c->d->semantic_features&NEED_VIRTUAL_PROPERTY_LAYER) && (pm || equals(op,"DFM PROPERTY SELECT SECONDARY"))) {
        Variables vars={c,t}; validate_virtual_inputs(c->d,v,property_origin,&vars,c->guards,condition(c,t.guard));
    }
    if (pm) {
        Variables vars={c,t}; validate_property(c->d,v,select_macro(t.scope),prior_scalar,grid_layer_kind,&vars,c->guards,condition(c,t.guard));
        if (equals(op,"DFM PROPERTY MERGE") && n) {
            for (i=0;i<n && polygon_state(c,t,ITEM(args,i))==POLY_MERGED;i++) {}
            if (i==n) error(c,ITEM(args,0),"semantic.property.unmerged","DFM PROPERTY MERGE requires at least one unmerged polygon input");
        }
    }
    if (equals(op,"RECTANGLE") || equals(op,"NOT RECTANGLE") || equals(op,"ENCLOSE RECTANGLE") ||
        equals(op,"NOT ENCLOSE RECTANGLE")) validate_rectangle(c->d,v);
    if (equals(op,"RECTANGLES")) {
        Variables vars={c,t}; validate_rectangle_fill(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"DFM RECTANGLES")) {
        Variables vars={c,t}; validate_dfm_rectangles(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"RECTANGLE ENCLOSURE")) {
        Variables vars={c,t}; validate_rectangle_enclosure(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"DFM SPACE")) {
        Variables vars={c,t}; validate_dfm_space(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"DFM FILL")) {
        Variables vars={c,t}; validate_dfm_fill(c->d,v,prior_scalar,selection_layer_kind,&vars);
        QueuedUse *use=alloc_mem(c->d,sizeof(*use));
        *use=(QueuedUse){NULL,t};
        if (c->last_fill) c->last_fill->next=use;
        else c->fill_uses=use;
        c->last_fill=use;
    }
    if (equals(op,"DFM EXTEND") && n) extend_spec(c,t,ITEM(args,0));
    if (equals(op,"DFM CONTOUR") && n==2) contour_spec(c,t,ITEM(args,0),ITEM(args,1));
    int ratio=ratio_variant(op);
    if (ratio) {
        Variables vars={c,t};
        validate_ratio(c->d,v,ratio,select_macro(t.scope)!=NULL,prior_scalar,&vars);
    }
    if (equals(op,"NET AREA")) {
        Variables vars={c,t};
        if (n>1) error(c,ITEM(args,1),"semantic.net_area.arity","NET AREA takes one layer");
        for (i=0;i<svrf_count(cs);i++) {
            V *value=get(ITEM(cs,i),"value"); double x;
            if (known_scalar_using(c->d,value,&x,prior_scalar,&vars) && x<0)
                error(c,value,"semantic.net_area.range","Expected a nonnegative net area");
        }
    }
    if (dimensional_op(op)) {
        int seen=0;
        for (i=0;i<n;i++) if (is_node(ITEM(args,i),N_EdgeDirectedLayer)) {
            if (seen) error(c,ITEM(args,i),"semantic.dimensional.multiple_edge_outputs","Only one input layer may select output edges");
            seen=1;
        }
        if (seen) for (i=0;i<n;i++) {
            V *x=ITEM(args,i);
            if (dimensional_implicit(is_node(x,N_EdgeDirectedLayer) ? get(x,"layer") : x))
                error(c,x,"semantic.dimensional.implicit_edge_input","Edge-directed dimensional checks cannot use implicit layer definitions");
        }
    }
    if (equals(op,"DFM PROPERTY SELECT SECONDARY")) {
        validate_dfm_select(c->d,v,select_macro(t.scope));
        queue(c,ms,t.scope,t.guard,R_PROPERTY); queue(c,args,t.scope,t.guard,R_LAYER); return;
    }
    if (equals(op,"AND")) {
        size_t nc=svrf_count(cs),nm=svrf_count(ms);
        double endpoints[2]={NAN,NAN};
        Variables vars={c,t};
        if (nm && n!=2) error(c,ITEM(ms,0),"semantic.boolean.arity","An AND selection mode requires two layers");
        if (nm>1) error(c,ITEM(ms,1),"semantic.boolean.mode_conflict","Specify only one AND selection mode");
        if (nc && n!=1) error(c,ITEM(cs,0),"semantic.boolean.arity","A polygon count requires a single input layer");
        for (i=0;i<nc;i++) {
            V *bound=ITEM(cs,i),*arg=get(bound,"value"); double x;
            int known=known_scalar_using(c->d,arg,&x,prior_scalar,&vars);
            if (!integral_named_operand(c->d,arg,prior_scalar,&vars) ||
                (known && (x<0 || !is_integer(x) || (x==0 && equals(TXT(bound,"op"),"<")))))
                error(c,arg,"semantic.boolean.count","Expected a non-negative integer count; < 0 is not permitted");
            else if (known && i<2) endpoints[i]=x;
        }
        measure_count_interval(c->d,cs,"semantic.boolean.interval",endpoints);
    }
    if (equals(op,"DENSITY") || equals(op,"DENSITY CONVOLVE")) {
        DensityArea *areas=density_formula_areas(c->d,v,select_macro(t.scope)!=NULL);
        if (equals(op,"DENSITY CONVOLVE")) check_convolve(c,t,areas);
        else check_density_macros(c,t,ms,areas);
    }
    if (equals(op,"DFM ALIGN")) check_align(c,ms);
    if (equals(op,"DFM COG")) check_cog(c,cs,ms);
    if (equals(op,"CONVEX EDGE")) check_convex(c,v,cs,ms);
    if (transform_name(op)) {
        if (equals(op,"EXPAND TEXT") && n>1)
            original_operand(c,t,ITEM(args,1),op,"semantic.expand_text.layer_number","semantic.expand_text.original_layer");
        const DatabaseScale *scale=equals(op,"DEANGLE") ? db_scale(database_units(c),condition(c,t.guard)) : NULL;
        Variables vars={c,t}; validate_transform(c->d,v,prior_scalar,grid_layer_kind,&vars,scale);
    }
    if (equals(op,"DFM DEANGLE") || equals(op,"DFM MERGE")) {
        Variables vars={c,t}; validate_dfm_polygon_edits(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"DFM PARTITION")) {
        Variables vars={c,t}; validate_dfm_partition(c->d,v,prior_scalar,selection_layer_kind,&vars);
    }
    if (equals(op,"DFM OR EDGE")) {
        Variables vars={c,t}; validate_dfm_or_edge(c->d,v,layer_type,&vars);
    }
    if (equals(op,"DFM SHIFT")) {
        Variables vars={c,t}; validate_dfm_shift(c->d,v,prior_scalar,layer_type,&vars);
    }
    if (equals(op,"DFM SHIFT EDGE") || equals(op,"DFM EXPAND EDGE") || equals(op,"DFM DIRECTION")) {
        Variables vars={c,t};
        validate_dfm_edge_geometry(c->d,v,prior_scalar,equals(op,"DFM DIRECTION") ? selection_layer_kind : grid_layer_kind,&vars);
    }
    if (equals(op,"DFM GROW")) {
        Variables vars={c,t}; validate_grow(c->d,v,prior_scalar,grid_layer_kind,&vars);
    }
    if (equals(op,"DFM MEASURE") || equals(op,"TDDRC"))
        validate_measurement(c->d,v,c->guards,condition(c,t.guard));
    if (equals(op,"INSIDE CELL")||equals(op,"NOT INSIDE CELL")) check_cell_filters(c,v,ms,n);
    int voltage=voltage_variant(op);
    if (voltage) {
        Variables vars={c,t};
        validate_voltage(c->d,v,voltage,c->guards,condition(c,t.guard),region_scalar,&vars);
    }
    const Contract *ct=operation_contract(op);
    if (ct && ct->content && !n && !svrf_count(cs) && !svrf_count(ms))
        error(c,v,"semantic.drc.with_empty","Operation requires an operand, constraint, or modifier");
    if (equals(op,"WITH TEXT")||equals(op,"NOT WITH TEXT")) {
        PPRegion *query=condition(c,t.guard);
        validate_text_selection(c->d,v,query && c->layout_place ? pp_coverage(c->guards,c->layout_place,query) : 0);
        V *layer=ITEM(args,2);
        int kind=known_derived_layer(c,t,layer);
        if (kind) note(c,layer,"semantic.text_filter.text_layer",lit("The text layer must be an original layer or layer set"),kind==2);
    }
    if (is_node(ITEM(ms,0),N_RdbDestination)||is_node(ITEM(ms,0),N_RdbLayoutChoice)) { rdb_check(c,t,args,ms); return; }
    const ScalarGrammar *sg=scalar_grammar(op);
    if (n && equals(op,"EXPAND EDGE")) {
        /* An unqualified BY expands both sides. EXTEND BY moves the endpoints only. */
        unsigned used=0,direction=3;
        for (size_t j=0;j<svrf_count(ms);j++) {
            V *m=ITEM(ms,j);
            Str key=svrf_text(m);
            if (svrf_typeof(m)==SVRF_STRING)
                direction=equals(key,"INSIDE") ? 1u : equals(key,"OUTSIDE") ? 2u : equals(key,"EXTEND") ? 0u : 3u;
            else if (equals(svrf_text(ITEM(m,0)),"BY") || equals(svrf_text(ITEM(m,0)),"BY FACTOR")) {
                double amount;
                if (used & direction) {
                    error(c,v,"semantic.expand_edge.direction","Repeated expansion direction");
                    break;
                }
                used|=direction;
                if (direction && known_scalar(c->d,ITEM(m,1),&amount) && amount<0)
                    error(c,ITEM(m,1),"semantic.expand_edge.distance","Expected a nonnegative expansion");
                direction=3;
            }
        }
        if (!used) error(c,v,"semantic.drc.missing_modifier","EXPAND EDGE requires an expansion amount");
    }
    if (n && equals(op,"DFM NARAC")) {
        if (!svrf_count(ms)) error(c,v,"semantic.drc.missing_modifier","DFM NARAC requires BY property");
        else if (svrf_count(ms)!=1 || !equals(svrf_text(ITEM(ITEM(ms,0),0)),"BY"))
            error(c,v,"semantic.dfm.narac_property","Expected a single BY property");
    }
    if (ct) {
        /* DV variants share operand roles, but validate_voltage owns their distinct minima. */
        if (n<ct->args && equals(op,ct->name)) error(c,v,"semantic.drc.missing_operand","Operation is missing an operand");
        if (ct->arity_code && n>ct->max_args)
            error(c,ITEM(args,ct->max_args),ct->arity_code,"Operation has too many operands");
        if (svrf_count(cs)<ct->cs) error(c,v,"semantic.drc.missing_constraint","Operation requires a constraint");
        if (svrf_count(ms)<ct->ms) error(c,v,equals(op,"DEVICE LAYER") ? "semantic.device_layer.missing_modifier" : "semantic.drc.missing_modifier","Operation requires a modifier");
    }
    if (sg) for (i=0;i<sg->count;i++) {
        const ScalarClause *clause=sg->clauses+i;
        if (!clause->default_variable) continue;
        size_t j=0;
        while (j<svrf_count(ms) && !equals(svrf_text(ITEM(ITEM(ms,j),0)),clause->key)) j++;
        if (j==svrf_count(ms) && !covers(c,symbol(c,lit(clause->default_variable),0),t.scope,t.guard,BIT(S_VAR)))
            error(c,v,"semantic.drc.missing_modifier","No clause or default variable supplied");
    }
    if (!pm && op.size>13 && equals(sub(op,0,13),"DFM PROPERTY ")) {
        size_t base=c->n;
        t.scope=scope(c,t.scope,v);
        queue(c,ms,t.scope,t.guard,R_GENERIC); queue(c,cs,t.scope,t.guard,R_GENERIC);
        while (c->n>base) {
            Task scan=c->queue[--c->n]; V *m=scan.n;
            if (is_node(m,N_BinaryOp) && equals(TXT(m,"op"),"=") && is_node(get(m,"left"),N_LayerRef))
                define(c,TXT(get(m,"left"),"name"),m,t.scope,t.guard,S_PARAM);
            if (is_node(m,N_FuncCall) && contains(TXT(m,"name"),"PROPERTY") && !contains(TXT(m,"name"),"PROPERTY_REF")) {
                V *source=ITEM(get(m,"args"),0);
                if (is_node(source,N_LayerRef)) define(c,TXT(source,"name"),m,t.scope,t.guard,S_PARAM);
            }
            children(c,scan);
        }
    }
    queue_modifiers(c,t,ms,sg);
    queue(c,cs,t.scope,t.guard,R_SCALAR);
    for (i=n;i;i--) {
        queue(c,ITEM(args,i-1),t.scope,t.guard,operand_role(ct,i-1,n));
    }
}
static int known_variable(void *ctx,Str id) {
    Variables *vars=ctx;
    return covers(vars->c,symbol(vars->c,id,0),vars->t.scope,vars->t.guard,BIT(S_VAR));
}
static void resistance_body(Check *c,V *node,V *args,Str model) {
    int device_seed=equals(model,"RESISTANCE DEVICE_SEED");
    size_t n=svrf_count(args);
    if (n<(device_seed ? 2u : 1u)) return;
    V *tail=ITEM(args,n-1);
    Str text=is_node(tail,N_OperationClause) ? TXT(tail,"text") : lit("");
    int valid=n>=2 && text.size>=2 && text.data[0]=='[';
    for (size_t i=0;i+1<n;i++) if (is_node(ITEM(args,i),N_OperationClause)) valid=0;
    const char *shape="semantic.directive.argument_shape";
    if (!valid) {
        error(c,node,shape,"Expected one bracketed resistance model");
        return;
    }
    /* OperationClause preserves legacy expressions. Check literal payloads only. */
    const char *ws=" \t\r\n\f\v",*delims=" \t\r\n\f\v[]";
    size_t count=0,pos=1,end=text.size-1;
    int invalid=0,brackets=0;
    while (pos<end) {
        while (pos<end && strchr(ws,text.data[pos])) pos++;
        if (pos==end) break;
        /* SHEET permits TC1/TC2 either inline or in a nested pair. */
        if (text.data[pos]=='[' || text.data[pos]==']') {
            if (text.data[pos]=='[' && !brackets && count==2) brackets=1;
            else if (text.data[pos]==']' && brackets==1 && count==4) brackets=2;
            else valid=0;
            pos++;
            continue;
        }
        size_t start=pos;
        while (pos<end && !strchr(delims,text.data[pos])) pos++;
        Str literal=sub(text,start,pos);
        if (equals(literal,"-") || equals(literal,"+")) {
            while (pos<end && strchr(ws,text.data[pos])) pos++;
            start=pos;
            while (pos<end && !strchr(delims,text.data[pos])) pos++;
            literal=join(c->d,literal,sub(text,start,pos));
        }
        double x;
        if (!numeric(c->d,strv(c->d,literal),&x)) return;
        count++;
        if (!isfinite(x) || (count<=2 && x<0) || (device_seed && count==2 && x!=0)) invalid=1;
    }
    int extended=equals(model,"RESISTANCE SHEET") && count==4;
    if (!valid || !count || (count>2 && !extended) || (brackets && (!extended || brackets!=2)))
        error(c,tail,shape,"Invalid resistance coefficient list");
    else if (invalid) error(c,tail,"semantic.directive.invalid_value","Invalid resistance coefficients");
}
static void directive_check(Check *c,Task t) {
    V *v=t.n;
    V *keys=get(v,"keywords"),*args=get(v,"arguments"); size_t i,n=svrf_count(args);
    size_t before=c->d->nd;
    Str name=lit("");
    for (i=0;i<svrf_count(keys);i++) { if (i) name=join(c->d,name,lit(" ")); name=join(c->d,name,svrf_text(ITEM(keys,i))); }
    if (n>=2 && pattern_report(v)) {
        if (!in_rule_or_macro(t.scope)) error(c,v,"semantic.dfm.report_scope","Pattern match reports must appear in a rule check");
        else if (!svrf_text(ITEM(args,0)).size || !svrf_text(ITEM(args,1)).size)
            error(c,v,"semantic.directive.invalid_value","Expected a nonempty count layer and report filename");
        else reference(c,t,svrf_text(ITEM(args,0)),LAYER_REFS,"semantic.dfm.unknown_count_layer");
    }
    for (i=0;i<sizeof(directive_counts)/sizeof(*directive_counts);i++) if (equals(name,directive_counts[i].name)) {
        if (n<directive_counts[i].min) error(c,v,"semantic.directive.missing_argument","Missing directive arguments");
        else if (directive_counts[i].mask && (n>=sizeof(unsigned)*8 || !(directive_counts[i].mask&(1u<<n))))
            error(c,v,"semantic.directive.argument_shape","Invalid directive argument count");
        break;
    }
    if (c->d->nd==before && (equals(name,"RESISTANCE RHO") || equals(name,"RESISTANCE SHEET") ||
                            equals(name,"RESISTANCE DEVICE_SEED")))
        resistance_body(c,v,args,name);
    if (c->d->nd==before && n && (equals(name,"DFM FUNCTION") || equals(name,"RESISTANCE CONNECTION"))) {
        V *tail=ITEM(args,n-1);
        Str text=is_node(tail,N_OperationClause) ? TXT(tail,"text") : lit("");
        size_t pos=1;
        while (pos<text.size && strchr(" \t\r\n\f\v",text.data[pos])) pos++;
        if (pos+1>=text.size || text.data[0]!='[' || (equals(name,"DFM FUNCTION") && n!=1))
            error(c,v,"semantic.directive.argument_shape","Expected a nonempty bracketed body");
    }
    int precision=precision_head(keys);
    if (precision && c->d->nd==before) {
        Variables vars={c,t};
        if (precision_scale(c->d,args,precision==PREC_DECK,precision_lookup,&vars)==0)
            error(c,v,"semantic.directive.invalid_value","Expected a positive number or two positive integers");
        else c->single_settings++;
    } else if (head(v,"LVS")||head(v,"PEX")||head(v,"DRC")||head(v,"ERC")) {
        Variables vars={c,t}; directive_values(c->d,v,name,known_variable,&vars);
    }
    NamedFields named=named_fields(keys);
    if (named) validate_named_fields(c->d,v,named);
    if (equals(name,"LVS COMPARE CASE")) {
        const char *ordered[]={"NAMES","TYPES","SUBTYPES","VALUES"}; size_t k=0;
        for (i=0;i<n;i++) {
            while (k<4 && !equals(svrf_text(ITEM(args,i)),ordered[k])) k++;
            if (k==4) { error(c,v,"semantic.directive.invalid_value","Expected ordered LVS COMPARE CASE fields"); break; }
            k++;
        }
    }
    if (equals(name,"SNAP OFFGRID")) {
        Str value=svrf_text(ITEM(args,0));
        if (n!=1 || (!equals(value,"YES")&&!equals(value,"NO"))) error(c,v,"semantic.directive.invalid_value","SNAP OFFGRID expects YES or NO");
    } else if (head(v,"#PRAGMA")) {
        if ((!equals(name,"#PRAGMA ENV")&&!equals(name,"#PRAGMA DEFENV")) || n!=2 || !svrf_text(ITEM(args,0)).size ||
            contains(svrf_text(ITEM(args,1)),"$")) error(c,v,"semantic.preprocessor.pragma_arguments","Invalid pragma default");
    } else if (head(v,"#USING")) {
        Str value=svrf_text(ITEM(args,0));
        if (!((equals(name,"#USING ENV")&&n==3&&equals(value,"LAYOUT")&&equals(svrf_text(ITEM(args,1)),"PLACE")&&equals(svrf_text(ITEM(args,2)),"CELL")) ||
            (equals(name,"#USING KEYWORD")&&n==1&&equals(value,"FMACRO")) ||
            (equals(name,"#USING REGEXP")&&n==1&&equals(value,"GROUP"))))
            error(c,v,"semantic.preprocessor.using_arguments","Invalid #USING option");
    }
    if (c->d->nd==before && manual_validate(c->d,v)) c->single_settings++;
    if (equals(name,"PERC PATTERN PATH")) c->has_perc_pattern=1;
    if (c->d->nd==before && equals(name,"DFM DEFAULTS")) {
        if (!macro_scope(t.scope)) {
            DefCheck ctx={c,t,{0},1};
            rdb_defaults(&ctx,c->d,t.scope ? &t.scope->defaults : &c->defaults,args,condition(c,t.guard));
        }
    }
}
static void check_connectivity(Check *c,V *body,int closed) {
    int sets=c->has_composite && c->has_extraction;
    int derived=c->has_assignment && c->has_extraction;
    if (c->needs_connectivity || sets || derived)
        validate_connectivity(c->d,body,closed,closed ? c->guards : NULL,c->tracks_connect_inputs,sets,derived,
                              closed ? c->layer_plan : NULL);
}
typedef struct { Check *check; int calculation; } EquationCheck;
static svrf_visit equation_check(void *context,const V *node) {
    EquationCheck *state=context;
    if (is_node(node,N_EquationAssignment)||is_node(node,N_Include)) state->calculation=1;
    if (is_node(node,N_FuncCall) && svrf_count(svrf_field(node,"args"))) {
        Str fn=svrf_text(svrf_field(node,"name"));
        if (raw_word_is(fn,"WIDTH") || raw_word_is(fn,"DENSITY"))
            error(state->check,(V *)node,"semantic.pex.measurement_arity","width() and density() take no arguments");
    }
    return SVRF_VISIT_CHILDREN;
}
static void check_thickness(Check *c,Task t) {
    V *v=t.n,*layer=get(v,"layer"),*mode=get(v,"ronly");
    queue(c,layer,t.scope,t.guard,R_LAYER);
    if (equals(TXT(v,"kind"),"NOMINAL")) queue(c,get(v,"value"),t.scope,t.guard,R_SCALAR);
    else {
        V *body=get(v,"body"); EquationCheck state={c,0};
        for (size_t i=0;i<svrf_count(body);i++) {
            V *row=ITEM(body,i);
            if (!is_node(row,N_EquationProperty) && !is_node(row,N_IfExpr)) state.calculation=1;
            svrf_status status=svrf_walk(row,equation_check,&state);
            if (status!=SVRF_OK) longjmp(c->d->failure,status);
        }
        if (!state.calculation) error(c,v,"semantic.pex.empty_equation","Expected a thickness calculation");
    }
    Str id=thickness_layer(v);
    if (!id.size || contains(id,"$") || contains(id,"*") || contains(id,"?")) return;
    Name *e=symbol(c,id,0); PPPath *orig=NULL,*other=NULL,*donors=NULL;
    PPRegion *query=condition(c,t.guard); int param=0,macro=0;
    if (!query) return;
    for (Scope *s=t.scope;s;s=s->parent) if (is_node(s->owner,N_DMacro)) macro=1;
    for (Def *d=e ? e->defs : NULL;d;d=d->next) {
        if (!visible(t.scope,d->scope)) continue;
        PPRegion *r=condition(c,d->guard);
        if (!r) continue;
        if (d->kind==S_THICKNESS_EQN) pp_remember(c->guards,&donors,r);
        else if (d->kind==S_PARAM && d->scope && is_node(d->scope->owner,N_DMacro)) param=1;
        else if (is_node(d->node,N_LayerDef)) pp_remember(c->guards,&orig,r);
        else if (is_node(d->node,N_LayerAssignment)||is_node(d->node,N_Group)||is_node(d->node,N_VariableDef))
            pp_remember(c->guards,&other,r);
    }
    int derived=pp_coverage(c->guards,other,query),original=pp_coverage(c->guards,orig,query);
    if (!param && derived && original!=2)
        note(c,layer,"semantic.pex.original_layer",lit("Thickness requires an original layer, not a derived value"),derived==2 && !original);
    if (mode) {
        int level=pp_coverage(c->guards,donors,query);
        if (!level) note(c,mode,"semantic.pex.ronly_companion",lit("RONLY needs a non-RONLY equation for this layer"),!macro);
        if (level==1) note(c,mode,"semantic.pex.conditional_companion",lit("The non-RONLY equation exists on only some branches"),0);
    }
}
enum { USE_CELL_LIST, USE_EXTENT_LIST, USE_ANALYZE_LIST, USE_WINDOW_LIST, USE_EDIT_LIST };
static void cell_list_use(Check *c,Task t,V *site,Str id,int kind,Def *owner) {
    static const char *const codes[][2]={
        {"semantic.cell_list.unknown_cell_list","semantic.cell_list.conditional_cell_list"},
        {"semantic.extent_cell.unknown_cell_list","semantic.extent_cell.conditional_cell_list"},
        {"semantic.analyze.unknown_cell_list","semantic.analyze.conditional_cell_list"},
        {"semantic.window_cell.unknown_cell_list","semantic.window_cell.conditional_cell_list"},
        {"semantic.layout_edit.unknown_cell_list","semantic.layout_edit.conditional_cell_list"}
    };
    PPRegion *query=condition(c,t.guard); PPPath *paths=NULL;
    if (!query || (id.size && id.data[0]=='$')) return;
    V *params=get(select_macro(t.scope),"params");
    if (svrf_count(params)) {
        Str normalized=upper(c->d,id);
        for (size_t i=0;i<svrf_count(params);i++) if (equal(normalized,svrf_text(ITEM(params,i)))) return;
    }
    Name *e=symbol(c,id,0);
    for (Def *def=e ? e->defs : NULL;def;def=def->next) {
        if (def->kind!=S_LAYOUT_CELL_LIST || !visible(t.scope,def->scope) || !symbol_compatible(c,def->guard,t.guard)) continue;
        if ((kind==USE_EXTENT_LIST || kind==USE_WINDOW_LIST) &&
            !equal(id,cell_list_value(ITEM(get(def->node,"arguments"),0)))) continue;
        pp_remember(c->guards,&paths,condition(c,def->guard));
        if (owner) dependency(c,owner,def,site,t.guard);
    }
    int level=pp_coverage(c->guards,paths,query);
    if (level<2) {
        note(c,site,codes[kind][level!=0],lit(level ? "Cell list exists on only some paths" : "No matching LAYOUT CELL LIST"),0);
    }
}
static void exact_list_use(Check *c,Task t,V *site,int kind) {
    Str id=cell_list_value(site);
    if (!valid_cell_list_name(id) && !local_list_scope(c,t.scope,site))
        error(c,site,kind==USE_WINDOW_LIST ? "semantic.window_cell.list_name" : "semantic.extent_cell.list_name",
              "Invalid layout cell list name");
    else cell_list_use(c,t,site,id,kind,NULL);
}
static void warning_list_use(void *ctx,V *site) {
    Variables *vars=ctx; Check *c=vars->c; Task t=vars->t; Str id=cell_list_value(site);
    if (!valid_cell_list_name(id) && !local_list_scope(c,t.scope,site))
        error(c,site,"semantic.cell_list.list_name","Invalid layout cell list name");
    else cell_list_use(c,t,site,id,USE_CELL_LIST,NULL);
}

static void check_renamed_primary(Check *c,Task t) {
    V *site=ITEM(get(t.n,"arguments"),0);
    if (!is_node(site,N_TraceName) && !is_node(site,N_StringLiteral)) return;
    PPRegion *query=condition(c,t.guard);
    if (!query) return;
    Str id=TXT(site,is_node(site,N_TraceName) ? "name" : "value");
    if (!id.size) return;
    if (memchr(id.data,'*',id.size)) {
        LayoutModes *m=layout_modes(c,t.scope,0);
        if (!m || !is_node(site,N_StringLiteral)) return;
        int level=pp_coverage(c->guards,m->rename_all,query);
        if (level) note(c,site,"semantic.layout_edit.wildcard",
                        lit("LAYOUT RENAME ALL YES does not allow a wildcard primary"),level==2);
        return;
    }
    Name *e=symbol(c,id,0);
    PPPath *paths=NULL;
    for (Def *d=e ? e->defs : NULL;d;d=d->next) {
        if (d->kind!=S_RENAME_CELL || select_macro(t.scope)!=select_macro(d->scope)) continue;
        V *args=get(d->node,"arguments");
        if (svrf_count(args)!=2 || !equal(id,TXT(ITEM(args,0),"value"))) continue;
        Str target=TXT(ITEM(args,1),"value");
        if (target.size && !equal(id,target) && !memchr(target.data,'$',target.size))
            pp_remember(c->guards,&paths,condition(c,d->guard));
    }
    int level=pp_coverage(c->guards,paths,query);
    if (level) note(c,site,"semantic.layout_edit.primary",lit("Specify the target cell name as the layout primary"),level==2);
}

static void check_text_destination(Check *c,Task t,V *site) {
    if (!c->edit_layers) {
        c->edit_layers=layer_sets_new(c->d,c->guards,connect_layers_new(c->d,c->guards));
        for (size_t i=0;i<c->slots;i++) for (Name *e=c->table[i];e;e=e->next)
            for (Def *d=e->defs;d;d=d->next) {
                if (d->scope || d->kind!=S_LAYER || !is_node(d->node,N_LayerDef)) continue;
                PPRegion *region=condition(c,d->guard);
                if (region) layer_sets_define(c->edit_layers,d->node,region);
            }
    }
    V *value=get(site,is_node(site,N_LayerRef) ? "name" : "value");
    int level=layer_set_status(c->edit_layers,value,condition(c,t.guard));
    if (level) note(c,site,"semantic.layout_edit.destination_set",
                    lit("TO requires a single original layer, not a layer set"),level==2);
}

static void check_edit_layer(Check *c,Task t,V *site,const char *mode) {
    int ignore=!strcmp(mode,"IGNORE");
    if (is_node(site,N_NumberLiteral) && ignore) {
        error(c,site,"semantic.layout_edit.layer_name","LAYOUT IGNORE LAYER requires a name, not a number");
        return;
    }
    if (!is_node(site,N_NumberLiteral)) {
        Str id=cell_list_value(site);
        if (!id.size) { error(c,site,"semantic.layout_edit.layer_name","Expected a nonempty layer name"); return; }
        if (ignore && memchr(id.data,'*',id.size)) return;
        if (is_node(site,N_StringLiteral) || id.data[0]!='$')
            check_reference(c,(Task){site,t.scope,t.guard,R_LAYER,R_LAYER,NULL,t.owner},id,LAYER_REFS,
                            "semantic.layout_edit.unknown_layer",1);
        if (!strcmp(mode,"TO")) check_text_destination(c,t,site);
    }
    original_operand(c,t,site,lit(mode),"semantic.layout_edit.layer_number","semantic.layout_edit.original_layer");
}

static void check_layout_edit(Check *c,Task t,int kind) {
    V *args=get(t.n,"arguments");
    unsigned seen=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (kind==EDIT_IGNORE_LAYER) {
            if (!is_node(arg,N_GeometryOption)) check_edit_layer(c,t,arg,"IGNORE");
        } else if (kind==EDIT_RENAME_CELL) {
            if (!TXT(arg,"value").size) error(c,arg,"semantic.layout_edit.empty","Expected a nonempty cell name or filename");
        } else if (is_node(arg,N_LayoutTextEdit)) {
            if (!valid_text_flags(TXT(arg,"flags")))
                error(c,arg,"semantic.layout_edit.flags","Invalid or conflicting substitution flags");
        } else {
            Str key=TXT(arg,"kind");
            unsigned bit=equals(key,"BY LAYER") ? 1 : equals(key,"TO") ? 2 : equals(key,"CELL LIST") ? 4 :
                         equals(key,"DATABASE") ? 8 : 16;
            if (seen&bit) error(c,arg,"semantic.layout_edit.repeated","Repeated layout text option");
            seen|=bit;
            V *site=ITEM(get(arg,"arguments"),0);
            if (bit==4) {
                Str id=cell_list_value(site);
                if (!valid_cell_list_name(id) && !local_list_scope(c,t.scope,site))
                    error(c,site,"semantic.layout_edit.list_name","Invalid layout cell list name");
                else cell_list_use(c,t,site,id,USE_EDIT_LIST,NULL);
            } else if (bit==1 || bit==2) check_edit_layer(c,t,site,bit==1 ? "BY LAYER" : "TO");
        }
    }
}

static int typed_number(void *ctx,V *ref,double *result,const char *code,const char *message) {
    if (prior_scalar(ctx,ref,result)) return 1;
    Variables *vars=ctx;
    Check *c=vars->c;
    Task t=vars->t;
    Name *e=symbol(c,TXT(ref,"name"),0);
    if (!e || symbol_cover(c,e,t,BIT(S_PARAM),SIZE_MAX)) return 0;
    size_t before=svrf_node_span(ref).begin.byte;
    int declared=symbol_cover(c,e,t,BIT(S_VAR),before);
    if (declared==2) {
        if (!nonscalar_variable(c,t,e,before)) return 0;
    } else if (declared || symbol_cover(c,e,t,BIT(S_LAYER),SIZE_MAX)!=2) return 0;
    error(c,ref,code,message);
    return 0;
}
static int depth_scalar(void *ctx,V *ref,double *result) {
    return typed_number(ctx,ref,result,"semantic.text_depth.type","Expected a numeric depth variable");
}
static int window_distance(void *ctx,V *ref,double *result) {
    Variables *vars=ctx;
    if (prior_scalar(ctx,ref,result)) return 1;
    Check *c=vars->c;
    Task t=vars->t;
    Name *e=symbol(c,TXT(ref,"name"),0);
    size_t before=svrf_node_span(ref).begin.byte;
    if (e && !symbol_cover(c,e,t,BIT(S_PARAM),SIZE_MAX) &&
        symbol_cover(c,e,t,BIT(S_VAR),before)==2 && nonscalar_variable(c,t,e,before))
        error(c,ref,"semantic.window_cell.distance","Expected a numeric HALO distance");
    return 0;
}
static int clone_scalar(void *ctx,V *ref,double *result) {
    return typed_number(ctx,ref,result,"semantic.layout_clone.coordinate","Expected a numeric clone coordinate");
}
static int shape_scalar(void *ctx,V *ref,double *result) {
    return typed_number(ctx,ref,result,"semantic.layout_shape.coordinate","Expected a numeric coordinate");
}
static void check_text_control(Check *c,Task t,int kind) {
    V *args=get(t.n,"arguments");
    if (kind==TC_DEPTH) {
        Variables vars={c,t}; V *value=ITEM(args,0); double x;
        if (!integral_operand(c->d,value,prior_scalar,&vars) ||
            (checked_scalar(c->d,value,&x,depth_scalar,&vars) && (x<0 || !is_integer(x))))
            error(c,value,"semantic.text_depth.range","Expected a non-negative integer hierarchy depth");
        queue(c,value,t.scope,t.guard,R_SCALAR);
        return;
    }
    size_t first=c->n;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        V *sub=is_node(arg,N_GeometryOption) ? get(arg,"arguments") : NULL;
        size_t count=sub ? svrf_count(sub) : 1;
        for (size_t j=0;j<count;j++) {
            V *layer=sub ? ITEM(sub,j) : arg;
            if (is_node(layer,N_StringLiteral) && !TXT(layer,"value").size) {
                error(c,layer,"semantic.text_layer.name","Expected a nonempty layer name");
                continue;
            }
            if (is_node(layer,N_LayerRef)) {
                Name *e=symbol(c,TXT(layer,"name"),0);
                if (e && symbol_cover(c,e,t,BIT(S_VAR),svrf_node_span(layer).begin.byte)==2 &&
                    !symbol_cover(c,e,t,LAYER_REFS,SIZE_MAX)) {
                    error(c,layer,"semantic.text_layer.original_layer","Text or port selection requires an original input layer");
                    continue;
                }
            }
            original_operand(c,t,layer,lit("Text or port selection"),"semantic.text_layer.layer_number",
                             "semantic.text_layer.original_layer");
            queue(c,layer,t.scope,t.guard,R_LAYER);
        }
    }
    forward_references(c,first);
}
static void check_window_layer(Check *c,Task t,V *site,int preserve) {
    Str id=cell_list_value(site);
    if (!id.size) { error(c,site,"semantic.window_cell.layer_name","Expected a nonempty layer name"); return; }
    if (preserve && is_node(site,N_StringLiteral) && memchr(id.data,'*',id.size)) return;
    if (is_node(site,N_StringLiteral) || id.data[0]!='$')
        check_reference(c,(Task){site,t.scope,t.guard,R_LAYER,R_LAYER,NULL,t.owner},id,LAYER_REFS,
                        "semantic.window_cell.unknown_layer",1);
    if (preserve) original_operand(c,t,site,lit("HIER PRESERVE"),"semantic.window_cell.layer_name","semantic.window_cell.original_layer");
}

static void check_layout_window(Check *c,Task t,int kind) {
    V *args=get(t.n,"arguments"); unsigned seen=0; int hier=0;
    if (kind==LW_WINDOW || kind==LW_WINDEL) {
        Str op=lit(kind==LW_WINDOW ? "LAYOUT WINDOW LAYER" : "LAYOUT WINDEL LAYER");
        for (size_t i=0;i<svrf_count(args);i++)
            original_operand(c,t,ITEM(args,i),op,"semantic.window_layer.layer_number","semantic.window_layer.original_layer");
        queue(c,args,t.scope,t.guard,R_LAYER);
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) if (equals(TXT(ITEM(args,i),"kind"),"HIER")) hier=1;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=ITEM(args,i),*values=get(f,"arguments"),*x=ITEM(values,0);
        if (!is_node(f,N_GeometryOption)) {
            Str id=cell_list_value(f);
            if (!id.size || (is_node(f,N_LayerRef) && equals(id,"$")))
                error(c,f,"semantic.window_cell.cell_name","Expected a nonempty cell or string variable name");
            continue;
        }
        Str k=TXT(f,"kind"); unsigned bit;
        if (equals(k,"LIST")) { bit=1; exact_list_use(c,t,x,USE_WINDOW_LIST); }
        else if (equals(k,"HIER")) {
            bit=2; V *layers=get(x,"arguments");
            for (size_t j=0;j<svrf_count(layers);j++) check_window_layer(c,t,ITEM(layers,j),1);
        } else if (equals(k,"HALO") || equals(k,"HALO OVER")) {
            bit=4; Variables vars={c,t}; double distance;
            if (checked_scalar(c->d,x,&distance,window_distance,&vars) && distance<=0)
                error(c,x,"semantic.window_cell.distance","HALO distance must be positive");
            queue(c,x,t.scope,t.guard,R_SCALAR);
        } else {
            bit=8; /* BY LAYER and ORIGINAL are alternatives of the same selection. */
            if (equals(k,"BY LAYER")) {
                if (kind==CW_WINDEL && !hier) error(c,f,"semantic.window_cell.hier","WINDEL CELL BY LAYER requires HIER");
                check_window_layer(c,t,x,0);
            }
        }
        if (seen&bit) error(c,f,"semantic.window_cell.conflict","Repeated or incompatible window option");
        seen|=bit;
    }
}

static void check_cell_list(Check *c,Task t,int kind) {
    V *args=get(t.n,"arguments"),*site=ITEM(args,0);
    Str name=cell_list_value(site); Scope *local=local_list_scope(c,t.scope,site);
    int valid=local || valid_cell_list_name(name);
    if (!valid) error(c,site,"semantic.cell_list.name","Invalid layout cell list name");
    if (kind!=CELL_LIST_DECLARE) {
        if (kind==CELL_LIST_PRESERVE && !t.scope) {
            PPRegion *query=condition(c,t.guard);
            if (pp_reachable(c->layout_preserved,query))
                error(c,site,"semantic.cell_list.duplicate_preserve","LAYOUT PRESERVE CELL LIST may appear only once");
            pp_remember(c->guards,&c->layout_preserved,query);
        }
        if (valid) cell_list_use(c,t,site,name,USE_CELL_LIST,NULL);
        return;
    }
    Def *owner=NULL; unsigned seen=0;
    if (valid && (!t.scope || local)) {
        Name *entry=symbol(c,name,0);
        for (owner=entry ? entry->defs : NULL;owner && owner->node!=t.n;owner=owner->next) {}
    }
    for (size_t i=1;i<svrf_count(args);i++) {
        V *v=ITEM(args,i);
        if (is_node(v,N_GeometryOption)) {
            Str k=TXT(v,"kind");
            if (equals(k,"BY LAYER")) {
                V *layers=get(v,"arguments");
                for (size_t j=0;j<svrf_count(layers);j++) {
                    V *x=ITEM(layers,j);
                    Str id=cell_list_value(x);
                    if (!id.size) error(c,x,"semantic.cell_list.layer_name","Expected a nonempty layer name");
                    else if (is_node(x,N_StringLiteral) || id.data[0]!='$')
                        check_reference(c,(Task){x,t.scope,t.guard,R_LAYER,R_LAYER,NULL,t.owner},id,
                                        LAYER_REFS,"semantic.cell_list.unknown_layer",1);
                }
            } else {
                unsigned bit=equals(k,"TEXTED") ? 1u : equals(k,"LVS_BOX_BLACK") ? 2u : 4u;
                if ((seen&bit) || (bit!=1 && (seen&6u)))
                    error(c,v,"semantic.cell_list.filter","Repeated or incompatible cell list filter");
                seen|=bit;
            }
        } else {
            Str ref=cell_list_pattern(c->d,v,i==1);
            if (ref.size) cell_list_use(c,t,v,ref,USE_CELL_LIST,owner);
        }
    }
}

static void named_directive_layer(Variables *vars,V *layer,DirectiveId family,size_t index) {
    Check *c=vars->c;
    Task t=vars->t;
    if (is_node(layer,N_NumberLiteral)) return;
    Str id=TXT(layer,is_node(layer,N_StringLiteral) ? "value" : "name");
    if (!id.size || ((family==TF_layout_optics || family==TF_layout_fill_layers || family==TF_pex_emir) &&
                     memchr(id.data,'*',id.size))) return;
    if (family==TF_perc_ldl_pads && (memchr(id.data,'*',id.size) || memchr(id.data,'?',id.size))) return;
    check_reference(c,(Task){layer,t.scope,t.guard,R_LAYER,R_LAYER,NULL,t.owner},id,
                    LAYER_REFS,
                    family==TF_grid_resolution ? "semantic.layer_resolution.unknown_layer" : "semantic.reference.undefined",1);
    if (family==TF_grid_resolution) {
        original_operand(c,t,layer,lit("LAYER RESOLUTION"),NULL,"semantic.layer_resolution.original_layer");
    } else if (family==TF_layout_input_layers) {
        original_operand(c,t,layer,lit("Layout input"),NULL,"semantic.layout_input_layers.original_layer");
    } else if (family==TF_input_exclusions) {
        original_operand(c,t,layer,lit("Layer exclusion"),NULL,"semantic.input_exclusions.original_layer");
    } else if (family==TF_layout_optics) {
        original_operand(c,t,layer,lit("Layout optics"),NULL,"semantic.layout_optics.original_layer");
    } else if (family==TF_layout_base) {
        original_operand(c,t,layer,lit("Layout base"),NULL,"semantic.layout_base.original_layer");
    } else if (family==TF_layout_fill_layers) {
        original_operand(c,t,layer,lit("Layout fill"),NULL,"semantic.layout_fill_layers.original_layer");
    } else if (family==TF_lvs_box_ports && index==1) {
        original_operand(c,t,layer,lit("LVS BLACK BOX PORT"),NULL,"semantic.lvs_box.original_layer");
    } else if (family==TF_capacitance || family==TF_pex_cap_parameters || family==TF_pex_supplies ||
               family==TF_pex_fracture_2d || family==TF_pex_resistance_parameters ||
               family==TF_pex_extract_rgate || family==TF_pex_reduce_via || family==TF_pex_ign_capacitance ||
               family==TF_pex_slots || family==TF_pex_fill_model || family==TF_parasitic_variation) {
        GridKind output=layer_type(vars,layer);
        if (output==GRID_EDGE || output==GRID_ERROR || output==GRID_INVALID)
            error(c,layer,"semantic.pex.polygon","Expected a polygon layer");
    } else if (family==TF_lvs_softchk || family==TF_lvs_box_ports || (family==TF_lvs_db && svrf_count(get(t.n,"keywords"))==4)) {
        GridKind output=layer_type(vars,layer);
        if (output==GRID_EDGE || output==GRID_ERROR || output==GRID_INVALID) {
            if (family==TF_lvs_softchk) error(c,layer,"semantic.lvs_softchk.polygon","LVS SOFTCHK requires a polygon layer");
            else if (family==TF_lvs_box_ports) error(c,layer,"semantic.lvs_box.polygon","Expected a polygon layer in LVS BLACK BOX PORT");
            else error(c,layer,"semantic.lvs_db.polygon","LVS DB CONNECTIVITY LAYER requires a polygon layer");
        }
    }
}

static void typed_references(Check *c,Task t,DirectiveId family,int kind) {
    V *v=t.n,*args=get(v,"arguments"),*keys=get(v,"keywords");
    const size_t n=svrf_count(args);
    Variables vars={c,t};
    size_t start=0,end=n;
    switch (family) {
    case TF_grid_resolution:
        end=validate_grid_resolution_scalars(c->d,v,known_variable,prior_scalar,result_scalar,&vars);
        break;
    case TF_input_exclusions:
        if (equals(svrf_text(ITEM(keys,1)),"CELL")) return;
        break;
    case TF_layout_input_layers:
        if (n && is_node(ITEM(args,0),N_GeometryOption)) return;
        break;
    case TF_pex_parallel_mos:
        validate_pex_parallel_mos_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_cap_parameters:
        if (svrf_count(keys)==4) break;
        validate_pex_cap_parameters_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_output_report:
        validate_pex_output_report_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_net_summary:
        validate_pex_net_summary_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_netlist: {
        if (svrf_count(keys)!=2 || !n) return;
        V *format=ITEM(args,is_node(ITEM(args,0),N_GeometryOption) ? 2 : 1);
        V *scale=ITEM(get(format,"arguments"),0);
        double x;
        if (is_node(scale,N_TraceName) && !equals(TXT(format,"kind"),"SPEF") &&
            named_fact(&vars,scale,TXT(scale,"name"),&x,0,NULL) && x<=0)
            error(c,scale,"semantic.directive.invalid_value","Expected a positive netlist scale");
        return;
    }
    case TF_pex_netlist_limits:
        validate_pex_netlist_limits_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_drc_measure_scale:
        validate_drc_measure_scale_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_drc_print:
        args=drc_print_layers(c->d,v,layer_type,&vars);
        end=svrf_count(args);
        break;
    case TF_layout_base:
        if (kind==1) return;
        break;
    case TF_layout_coordinates:
        validate_layout_coordinates_scalars(c->d,v,shape_scalar,result_scalar,&vars);
        return;
    case TF_layout_shapes:
        if (kind==LS_CLONE_LAYER) {
            for (size_t j=0;j<n;j++)
                original_operand(c,t,ITEM(args,j),lit("LAYOUT CLONE BY LAYER"),
                                 "semantic.layout_clone.layer_number","semantic.layout_clone.original_layer");
            queue(c,args,t.scope,t.guard,R_LAYER);
        } else {
            V *layer=validate_layout_shape_fields(c->d,v,kind,kind==LS_CLONE_POLYGON ? clone_scalar : shape_scalar,
                                                 result_scalar,&vars);
            if (layer) {
                original_operand(c,t,layer,lit("Layout object"),"semantic.layout_shape.layer_number",
                                 "semantic.layout_shape.original_layer");
                queue(c,layer,t.scope,t.guard,R_LAYER);
            }
        }
        return;
    case TF_drc_limits:
        validate_drc_limits_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_lvs_softchk:
        if (svrf_count(keys)==4) validate_lvs_softchk_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        else if (n) named_directive_layer(&vars,ITEM(args,0),family,0);
        return;
    case TF_lvs_limits:
        validate_lvs_limits_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_lvs_split_ratio:
        validate_lvs_split_ratio_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_floating:
        validate_pex_floating_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_ticer:
        validate_pex_ticer_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_drc_recon:
        if (kind==SELECT_LAYERS) validate_selection(c->d,v,kind,selection_original,&vars);
        return;
    case TF_drc_density:
        args=drc_density_layers(c->d,v,layer_type,&vars);
        end=svrf_count(args);
        break;
    case TF_dfm_assert:
        validate_dfm_assert_scalars(c->d,v,prior_scalar,layer_type,result_scalar,&vars,
                                    db_scale(database_units(c),condition(c,t.guard)));
        if (n && equals(TXT(ITEM(args,0),"kind"),"LAYERS")) {
            V *children=get(ITEM(args,0),"arguments");
            for (size_t j=0;j<svrf_count(children);j++)
                if (!is_node(ITEM(children,j),N_BracketExpr)) named_directive_layer(&vars,ITEM(children,j),family,j);
        }
        return;
    case TF_perc_property:
        validate_perc_property_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_exception:
        validate_pex_exception_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_reduce_modes:
        validate_pex_reduce_modes_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_mincap:
        validate_pex_mincap_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_ideal:
        if (n) named_directive_layer(&vars,ITEM(args,0),family,0);
        validate_pex_ideal_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_corner:
        if (n>1 && equals(svrf_text(ITEM(keys,1)),"XACT") && equals(TXT(ITEM(args,n-1),"kind"),"TEMPERATURE"))
            validate_pex_temperature_scalars(c->d,ITEM(args,n-1),prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_temperature:
        validate_pex_temperature_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_ign_capacitance:
        args=pex_ign_capacitance_layers(c->d,v,warning_list_use,&vars);
        end=svrf_count(args);
        break;
    case TF_pex_ign_resistance:
        for (size_t j=0;j<n;j++) {
            V *arg=ITEM(args,j);
            if (!is_node(arg,N_GeometryOption)) {
                named_directive_layer(&vars,arg,family,j);
                continue;
            }
            V *children=get(arg,"arguments");
            if (equals(TXT(arg,"kind"),"VIA")) {
                for (size_t i=0;i<2 && i<svrf_count(children);i++)
                    named_directive_layer(&vars,ITEM(children,i),family,i);
            } else if (equals(TXT(arg,"kind"),"CELL_LIST")) {
                for (size_t i=0;i<svrf_count(children);i++) warning_list_use(&vars,ITEM(children,i));
            }
        }
        return;
    case TF_dfm_spec_contour:
        validate_dfm_spec_contour_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        queue(c,dfm_spec_contour_layers(c->d,v,layer_type,&vars),t.scope,t.guard,R_LAYER);
        return;
    case TF_dfm_spec_spacegroup:
        validate_dfm_spec_spacegroup_scalars(c->d,v,prior_scalar,layer_type,result_scalar,&vars);
        for (size_t j=n;j>1;j--) {
            V *rule=get(ITEM(args,j-1),"arguments");
            if (svrf_count(rule)) queue(c,ITEM(rule,svrf_count(rule)-1),t.scope,t.guard,R_LAYER);
        }
        return;
    case TF_dfm_spec_optimizer: {
        validate_dfm_spec_optimizer_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        Scope *formula=scope(c,t.scope,v);
        for (size_t j=n;j>1;j--) {
            V *item=ITEM(args,j-1);
            if (is_node(item,N_GeometryOption)) {
                V *options=get(item,"arguments");
                Str key=TXT(item,"kind");
                if (equals(key,"INSIDE OF LAYER") || equals(key,"INSIDE OF LAYER BY POLYGON"))
                    queue(c,options,t.scope,t.guard,R_LAYER);
                item=ITEM(options,0);
            } else if (!is_node(item,N_BracketExpr) && !is_node(item,N_Constraint)) {
                queue(c,item,t.scope,t.guard,R_LAYER);
            }
            if (is_node(item,N_BracketExpr)) queue(c,get(item,"items"),formula,t.guard,R_DFM_VALUE);
        }
        return;
    }
    case TF_perc_ldl_reduce:
        if (kind==1) {
            if (n) warning_list_use(&vars,ITEM(args,0));
            return;
        }
        break;
    case TF_perc_voltage_limit:
        validate_perc_voltage_limit_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_unshort:
        validate_pex_unshort_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_solver_mode:
        if (n<3 || !equals(TXT(ITEM(args,1),"kind"),"LAYERS")) return;
        start=2;
        break;
    case TF_pex_cell_array:
        validate_pex_cell_array_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_reduce_cc:
        validate_pex_reduce_cc_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_xcell:
        validate_pex_xcell_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        for (size_t j=1;j<n;j++) {
            V *option=ITEM(args,j);
            if (equals(TXT(option,"kind"),"DEVICELAYER"))
                named_directive_layer(&vars,ITEM(get(option,"arguments"),0),family,j);
        }
        return;
    case TF_parasitic_variation:
        validate_parasitic_variation_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (n) named_directive_layer(&vars,ITEM(args,0),family,0);
        return;
    case TF_lvs_gate_tolerance:
        validate_lvs_gate_tolerance_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_fill_model:
        validate_pex_fill_model_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (n!=5) return;
        end=1;
        break;
    case TF_capacitance:
        for (size_t i=0;i<n;i++) {
            V *layer=ITEM(args,i);
            if (!is_node(layer,N_GeometryOption)) named_directive_layer(&vars,layer,family,i);
            else {
                V *shields=get(layer,"arguments");
                for (size_t j=0;j<svrf_count(shields);j++) named_directive_layer(&vars,ITEM(shields,j),family,j);
            }
        }
        return;
    case TF_pex_unmap:
    case TF_pex_resistance_layers:
    case TF_lvs_db: case TF_lvs_device_selection: case TF_layout_optics: case TF_layout_fill_layers:
        break;
    case TF_pex_fin:
        start=kind==2;
        break;
    case TF_pex_port_map:
        start=1;
        break;
    case TF_pex_supplies:
        if (svrf_count(keys)!=3) return;
        start=n && is_node(ITEM(args,0),N_GeometryOption);
        break;
    case TF_pex_emir:
        if (n && is_node(ITEM(args,0),N_GeometryOption)) return;
        break;
    case TF_lvs_select_connects:
        args=lvs_select_connects_layers(c->d,v);
        end=svrf_count(args);
        break;
    case TF_lvs_box_ports:
        if (!equals(svrf_text(ITEM(keys,1)),"BLACK") || n<3) return;
        break;
    case TF_pex_vias:
        if (equals(svrf_text(ITEM(keys,1)),"DEF") || is_node(ITEM(args,0),N_GeometryOption)) start=1;
        break;
    case TF_pex_inductance_freq:
        validate_pex_inductance_freq_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_inductance_limits:
        validate_pex_inductance_limits_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_inductance_nets:
        validate_pex_inductance_nets_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        return;
    case TF_pex_inductance_settings:
        if (!equals(svrf_text(ITEM(keys,2)),"EXTRACT")) return;
        break;
    case TF_pex_fracture_2d:
        if (n && equals(svrf_text(ITEM(keys,1)),"IGNORE")) start=n-1;
        break;
    case TF_perc_ldl_pads:
    case TF_pex_ignore_inductance:
    case TF_pex_density:
    case TF_pex_slots:
    case TF_pex_resistance_parameters:
    case TF_pex_extract_bulk:
    case TF_pex_extract_rgate:
    case TF_pex_reduce_via:
        if (family==TF_perc_ldl_pads && kind==3) return; /* External probe/pad pairs. */
        if (family==TF_pex_extract_rgate) validate_pex_extract_rgate_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (family==TF_pex_reduce_via) validate_pex_reduce_via_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (family==TF_pex_density) validate_pex_density_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (family==TF_pex_slots) validate_pex_slots_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (family==TF_pex_resistance_parameters)
            validate_pex_resistance_parameters_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        for (size_t j=0;j<n;j++)
            if (!is_node(ITEM(args,j),N_GeometryOption)) named_directive_layer(&vars,ITEM(args,j),family,j);
        return;
    case TF_perc_current_density: {
        V *limit=ITEM(args,0);
        if (svrf_count(keys)==3) {
            named_directive_layer(&vars,limit,family,0);
            limit=ITEM(get(ITEM(args,1),"arguments"),0);
        }
        if (is_node(limit,N_MacroCall)) queue(c,limit,t.scope,t.guard,R_GENERIC);
        return;
    }
    case TF_pex_scale:
        validate_pex_scale_scalars(c->d,v,prior_scalar,result_scalar,&vars);
        if (n<2 || svrf_count(keys)==2) return;
        end=n-1;
        break;
    case TF_pex_reduce:
        validate_pex_reduce_scalars(c->d,v,prior_scalar,&vars);
        for (size_t j=0;j<n;j++)
            if (!is_node(ITEM(args,j),N_GeometryOption)) result_scalar(&vars,ITEM(args,j));
        return;
    case TF_pex_netlist_comments:
        if (!equals(svrf_text(ITEM(keys,2)),"SIMPLE")) return;
        validate_pex_netlist_comments_scalars(c->d,v,prior_scalar,&vars);
        result_scalar(&vars,get(ITEM(args,1),"arguments"));
        return;
    case TF_pex_fieldsolver:
        validate_pex_fieldsolver_scalars(c->d,v,prior_scalar,&vars);
        if (svrf_count(keys)==4) result_scalar(&vars,args);
        else if (equals(svrf_text(ITEM(keys,2)),"BOUNDARY") && n>2)
            result_scalar(&vars,get(ITEM(args,2),"arguments"));
        return;
    case TF_pex_coupling:
        validate_pex_coupling_scalars(c->d,v,prior_scalar,&vars);
        for (size_t j=0;j<n;j++)
            if (is_node(ITEM(args,j),N_GeometryOption)) result_scalar(&vars,get(ITEM(args,j),"arguments"));
        return;
    case TF_lvs_short_controls:
        if (n && equals(svrf_text(ITEM(keys,1)),"LAYOUT")) warning_list_use(&vars,ITEM(args,0));
        return;
    case TF_perc_waivers:
        validate_perc_waiver_context(c->d,v,kind,c->guards,condition(c,t.guard),
                                    t.scope ? NULL : &c->perc_waiver_paths,known_variable,&vars);
        return;
    default: return;
    }
    for (size_t j=start;j<end;j++) named_directive_layer(&vars,ITEM(args,j),family,j);
}

static void finish_directives(Check *c,V *stmts) {
    if (c->group_regex) check_group_targets(c->d,stmts);
    if (c->single_settings>1) check_single_settings(c->d,stmts,c->guards,c->base,read_precision,c);
    check_drc_tolerances(c->d,stmts,c->guards,c->base,c->tolerance_uses,output_number,c);
    finish_typed_directives(c->d,stmts,c->guards,c->base,c->typed_families);
    if (c->has_perc_pattern) check_perc_pattern(c->d,stmts,c->guards,c->base);
}
static void finish_scope(Check *c,V *statements,int global);

static void check_node(Check *c,Task t) {
    V *v=t.n,*args;
    size_t i;
    c->assignment=t.assignment;
    c->owner=t.owner;
    if (c->d->bindings && (is_node(v,N_LayerAssignment) || is_node(v,N_VariableDef) ||
        is_node(v,N_DMacro) || is_node(v,N_RuleCheckBlock) || is_node(v,N_LayerDef)))
        c->owner=v;
    if (t.role==R_RDB_OPTIONS) { rdb_options(c,t); return; }
    if (t.role==R_GENERIC||t.tag==R_LITERAL) t.role=t.tag;
    if (v->type==SVRF_ARRAY) { children(c,t); return; }
    if (t.role==R_MEASUREMENT_VALUE) {
        if (is_node(v,N_BracketExpr) || is_node(v,N_BinaryOp) || is_node(v,N_UnaryOp)) {
            children(c,t); return;
        }
        if (is_node(v,N_FuncCall)) {
            Str name=TXT(v,"name");
            int layer=equals(name,"AREA") || equals(name,"PERIMETER") || equals(name,"COUNT") || equals(name,"VALUE");
            queue(c,get(v,"args"),t.scope,t.guard,layer ? R_LAYER : R_MEASUREMENT_VALUE);
            return;
        }
        t.role=t.tag=R_SCALAR;
    }
    if (t.role==R_DFM_VALUE) {
        if (is_node(v,N_DfmFormulaChoice)) { branch(c,t); return; }
        if (is_node(v,N_BinaryOp) || is_node(v,N_UnaryOp)) { children(c,t); return; }
        if (is_node(v,N_FuncCall)) {
            Str name=TXT(v,"name");
            const PropertyFunction *fn=property_function(name);
            args=get(v,"args");
            for (i=svrf_count(args);i;i--) {
                V *arg=ITEM(args,i-1);
                queue(c,arg,t.scope,t.guard,fn && fn->layer && i==1 ? R_LAYER : is_node(arg,N_StringLiteral) ? R_LITERAL : R_DFM_VALUE);
            }
            return;
        }
        t.role=t.tag=is_node(v,N_StringLiteral) ? R_LITERAL : R_SCALAR;
    }
    switch (((Node *)v)->kind) {
    case N_LayerDef:
        layer_definition_check(c,t);
        remember_polygon(c,t);
        if (svrf_count(get(v,"numbers"))>1) c->has_composite=1;
        break;
    case N_EncryptedBlock: if (equals(TXT(v,"parse_status"),"opaque")) record_opaque(c->d,v);
        children(c,t); break;
    case N_TvfScript: {
        Str content=TXT(v,"content");
        int program=content.size && content.data[0]=='[' && macro_scope(t.scope);
        if (!program && !equals(TXT(v,"parse_status"),"literal")) {
            V *status=get(v,"parse_status");
            error(c,svrf_value_span(status).begin.line ? status : v,
                  "semantic.tvf.incomplete","Cannot validate unevaluated TVF commands");
        }
        children(c,t); break;
    }
    case N_PercLoad:
        c->has_perc_pattern=1;
        c->typed_families[TF_perc_groups]=1;
        children(c,t); break;
    case N_Program: case N_BracketExpr: children(c,t); break;
    case N_ErrorNode: note(c,v,"semantic.error_node",TXT(v,"message"),1); break;
    case N_IfDef: case N_IfDefExp: case N_GridDirectionChoice:
        if (is_node(v,N_GridDirectionChoice)) {
            Variables vars={c,t}; GridCheck g=grid_check(&vars);
            validate_grid_choice(c->d,v,&g);
            queue(c,get(v,"rows"),t.scope,t.guard,R_SCALAR);
        }
        if (!TXT(v,"name").size || equals(TXT(v,"name"),"$")) error(c,v,"semantic.ifdef.missing_name","Missing preprocessor symbol name");
        branch(c,t); break;
    case N_Define:
        if (!TXT(v,"name").size || equals(TXT(v,"name"),"$")) error(c,v,"semantic.define.missing_name","Missing #DEFINE name");
        queue(c,get(v,"value"),t.scope,t.guard,R_GENERIC);
        break;
    case N_Include: if (!TXT(v,"path").size) error(c,v,"semantic.include.empty_path","INCLUDE path is empty"); break;
    case N_RuleCheckBlock:
        if (!svrf_count(get(v,"body"))) note(c,v,"semantic.rule.empty_body",lit("Rule check has an empty body"),0);
        else if (!produces(get(v,"body"))) error(c,v,"semantic.rule.missing_output","Rule check has no result-producing operation");
        scoped(c,get(v,"body"),t,0); queue(c,get(v,"comments"),t.scope,t.guard,R_GENERIC); break;
    case N_DMacro:
        args=get(v,"params");
        for (i=0;i<svrf_count(args);i++) {
            size_t j;
            for (j=0;j<i;j++) if (equal(svrf_text(ITEM(args,j)),svrf_text(ITEM(args,i)))) break;
            if (j<i) { error(c,v,"semantic.macro.duplicate_parameter","DMACRO parameter names must be distinct"); break; }
        }
        scoped(c,get(v,"body"),t,0); break;
    case N_PropertyBlock:
        args=get(v,"controls");
        for (i=0;i<svrf_count(args);i++) {
            V *layers=get(ITEM(args,i),"layers");
            for (size_t j=0;j<svrf_count(layers);j++) {
                Task site=t; site.n=ITEM(layers,j);
                reference(c,site,TXT(site.n,"name"),LAYER_REFS,"semantic.device.unknown_selection_layer");
            }
        }
        scoped(c,get(v,"body"),t,0);
        break;
    case N_Group: {
        remember_polygon(c,t);
        PPRegion *query=condition(c,t.guard);
        validate_group_fields(c->d,v,query && c->group_regex ? pp_coverage(c->guards,c->group_regex,query) : 0);
        V *name=get(v,"name");
        if (!t.scope && svrf_text(name).size) {
            int level=symbol_cover(c,symbol(c,svrf_text(name),0),t,BIT(S_RULE),SIZE_MAX);
            if (level) note(c,name,"semantic.group.rule_collision",lit("A rule check uses this group name"),level==2);
        }
        break;
    }
    case N_LayerAssignment:
        remember_polygon(c,t);
        remember_selection_alias(c,t);
        c->has_assignment=1;
        c->assignment=NULL;
        if (t.role!=R_PROPERTY) {
            Name *name=symbol(c,TXT(v,"name"),0);
            for (Def *d=name ? name->defs : NULL;d;d=d->next)
                if (d->node==v) { c->assignment=d; break; }
        }
        if (!get(v,"expression")) error(c,v,"semantic.assignment.empty_expression","Assignment has no expression");
        queue(c,get(v,"expression"),t.scope,t.guard,t.role==R_PROPERTY ? R_PROPERTY : R_LAYER); break;
    case N_VariableDef:
        args=get(v,"values");
        remember_polygon(c,t);
        /* Precollection is silent: report invalid calls in statement order. */
        if (svrf_count(args)==1 && is_node(ITEM(args,0),N_FuncCall) && numeric_function(TXT(ITEM(args,0),"name"))) {
            Variables vars={c,t}; double value;
            checked_scalar(c->d,ITEM(args,0),&value,variable_operand,&vars);
        }
        for (i=svrf_count(args);i;i--) if (!is_node(svrf_at(args,i-1),N_StringLiteral)) queue(c,ITEM(args,i-1),t.scope,t.guard,R_SCALAR);
        break;
    case N_MacroCall: macro_call(c,t,0); break;
    case N_IfExpr:
        queue(c,get(v,"else_body"),t.scope,t.guard,t.role);
        args=get(v,"elseifs");
        for (i=svrf_count(args);i;i--) {
            queue(c,ITEM(ITEM(args,i-1),1),t.scope,t.guard,t.role); queue(c,ITEM(ITEM(args,i-1),0),t.scope,t.guard,R_SCALAR);
        }
        queue(c,get(v,"then_body"),t.scope,t.guard,t.role); queue(c,get(v,"condition"),t.scope,t.guard,R_SCALAR); break;
    case N_PexThickness: check_thickness(c,t); break;
    case N_Directive:
        if (head(v,"LITHO") && equals(svrf_text(ITEM(get(v,"keywords"),1)),"FILE")) break;
        {
            int kind;
            const DirectiveFamily *family=typed_directive(v,&kind);
            if (perc_voltage_enable_head(v)) c->typed_families[TF_perc_voltage_limit]=1;
            if (input_flags_path_head(v)) c->typed_families[TF_input_flags]=1;
            if (family) {
                c->typed_families[family->id]=1;
                family->validate(c->d,v,kind);
                if (family->head==dfm_spec_extend_head) queue(c,get(v,"arguments"),t.scope,t.guard,R_GENERIC);
                if (family->head==lvs_box_head && svrf_count(get(v,"keywords"))<=2) c->has_hcells=1;
                if (family->head==layout_net_list_head) c->has_net_lists=1;
                if (family->head==lvs_box_head && svrf_count(get(v,"keywords"))==4) {
                    V *layers=get(v,"arguments");
                    for (size_t j=0;j<svrf_count(layers);j++)
                        original_operand(c,t,ITEM(layers,j),lit("LVS BOX PEEK LAYER"),
                                         "semantic.lvs_box.layer_number","semantic.lvs_box.original_layer");
                    queue(c,layers,t.scope,t.guard,R_LAYER);
                }
                if (family->head==layout_place_head) {
                    Variables vars={c,t};
                    validate_layout_place_scalars(c->d,v,prior_scalar,&vars);
                    V *fields=get(v,"arguments");
                    for (size_t j=svrf_count(fields);j;j--) {
                        V *field=ITEM(fields,j-1);
                        if (!is_node(field,N_StringLiteral) && !is_node(field,N_TraceName) && !is_node(field,N_GeometryOption))
                            queue(c,field,t.scope,t.guard,R_SCALAR);
                    }
                }
                typed_references(c,t,family->id,kind);
                break;
            }
            if (head(v,"LVS")) {
                Str key=svrf_text(ITEM(get(v,"keywords"),1));
                if (equals(key,"BUILTIN") || equals(key,"PREFER")) c->has_pin_swaps=1;
            }
        }
        if (head(v,"LVS") && is_lvs_reduce(v)) { validate_lvs_reduce(c->d,v); break; }
        if (head(v,"LVS")) {
            int kind=device_layer_head(v);
            if (kind) { check_device_layer_directive(c,t,kind); break; }
            kind=lvs_device_head(v);
            if (kind) { check_lvs_devices(c,t,kind); break; }
        }
        if (head(v,"TEXT") || head(v,"PORT") || head(v,"DRC") || head(v,"LVS")) {
            int kind=text_control_head(v);
            if (kind) { check_text_control(c,t,kind); break; }
        }
        if (head(v,"LAYOUT")) {
            int edit=layout_edit_head(v);
            if (edit) { check_layout_edit(c,t,edit); break; }
            Str key=svrf_text(ITEM(get(v,"keywords"),1));
            if (equals(key,"PRIMARY") || equals(key,"PRIMARY2")) check_renamed_primary(c,t);
        }
        if (selection_head(v)) {
            Variables vars={c,t};
            validate_selection(c->d,v,selection_head(v),selection_original,&vars);
            break;
        }
        if (c->d->semantic_features&HAS_RESULT_CONTROLS) {
            int kind=result_control(v);
            if (layout_system_kind(kind)) { layout_system_setting(c->d,v); break; }
            if (typed_result_control(kind)) {
                Variables vars={c,t};
                if (kind==RC_WARNINGS) validate_report_warnings(c->d,v,prior_scalar,result_scalar,warning_list_use,&vars);
                else if (virtual_fields(kind)) {
                    if (!configuration_has_formals(c->d,v,select_macro(t.scope))) validate_virtual_connect(c->d,v,kind);
                }
                else if (layout_control(kind)) validate_layout_input(c->d,v,kind,prior_scalar,result_scalar,&vars);
                else if (kind==RC_PINS || kind==RC_SVDB) validate_pin_report(c->d,v,kind,c->guards,condition(c,t.guard));
                else validate_result_control(c->d,v,kind,prior_scalar,result_scalar,&vars,c->preservation,condition(c,t.guard));
                break;
            }
        }
        if (head(v,"LAYOUT") || head(v,"PEX")) {
            int lists=cell_list_head(v),window;
            int preservation=preservation_head(v);
            if (preservation) {
                args=get(v,"arguments");
                for (i=0;i<svrf_count(args);i++) {
                    V *arg=ITEM(args,i);
                    if (is_node(arg,N_GeometryOption)) continue;
                    Str id=cell_list_value(arg);
                    if (!memchr(id.data,'*',id.size)) {
                        original_operand(c,t,arg,lit("Preservation"),NULL,"semantic.preservation.original_layer");
                        queue(c,arg,t.scope,t.guard,R_LAYER);
                    }
                    int conflict=t.scope ? 0 : preservation_conflict(c->preservation,arg,preservation,condition(c,t.guard));
                    if (conflict) note(c,arg,"semantic.preservation.conflict",lit("A layer cannot be both path- and multigon-preserving"),conflict==2);
                }
                break;
            }
            if (lists) { check_cell_list(c,t,lists); break; }
            if ((window=layout_window_head(v))) { check_layout_window(c,t,window); break; }
        }
        if (head(v,"DFM") && equals(svrf_text(ITEM(get(v,"keywords"),1)),"DATABASE") && svrf_count(get(v,"keywords"))==2) {
            validate_database(c->d,v); break;
        }
        directive_check(c,t); args=get(v,"arguments");
        Tolerance domain=geometry_tolerance(v);
        if (domain) {
            Variables vars={c,t}; V *value=ITEM(args,0);
            validate_drc_tolerance(c->d,value,domain,prior_scalar,&vars,&c->tolerance_uses);
            queue(c,value,t.scope,t.guard,R_SCALAR); break;
        }
        if (head(v,"LABEL") && equals(svrf_text(ITEM(get(v,"keywords"),1)),"ORDER"))
            c->has_extraction=c->tracks_connect_inputs=c->needs_connectivity=1;
        else if (head(v,"DISCONNECT"))
            c->needs_connectivity=1;
        if (head(v,"#UNDEFINE")) {
            Str target=svrf_text(ITEM(args,0));
            if (svrf_count(args)!=1 || !target.size || equals(target,"$"))
                error(c,v,"semantic.preprocessor.undefine_name","#UNDEFINE expects one control variable name");
            break;
        }
        queue(c,get(v,"property_block"),t.scope,t.guard,R_PROPERTY);
        for (i=svrf_count(args);i;i--) {
            if (i==2 && head(v,"LVS") && (equals(svrf_text(ITEM(get(v,"keywords"),1)),"FILTER") ||
                equals(svrf_text(ITEM(get(v,"keywords"),1)),"REDUCE"))) continue;
            queue(c,ITEM(args,i-1),t.scope,t.guard,R_DIRECTIVE);
        }
        break;
    case N_Connect:
        c->has_extraction=1;
        if (svrf_boolean(get(v,"soft"))) c->tracks_connect_inputs=c->needs_connectivity=1;
        args=get(v,"layers");
        if (!svrf_boolean(get(v,"soft")) && (get(v,"link_name") || svrf_boolean(get(v,"abut_also"))))
            error(c,v,"semantic.connect.soft_option","LINK and ABUT ALSO apply only to SCONNECT");
        if (!svrf_boolean(get(v,"soft")) && svrf_count(args)>32) error(c,ITEM(args,32),"semantic.connect.too_many_layers","CONNECT permits at most 32 layers");
        if (!svrf_boolean(get(v,"soft")) && !svrf_count(args)) error(c,v,"semantic.connect.too_few_layers","Not enough CONNECT layers");
        if (svrf_boolean(get(v,"soft"))) {
            if (svrf_count(args)<2) error(c,v,"semantic.connect.too_few_layers","SCONNECT needs an upper and a lower layer");
            if (get(v,"via_layer") && svrf_count(args)>33) error(c,ITEM(args,33),"semantic.connect.too_many_lower_layers","SCONNECT BY permits at most 32 lower layers");
            if (get(v,"via_layer") && svrf_boolean(get(v,"abut_also"))) error(c,v,"semantic.connect.invalid_abut","SCONNECT ABUT ALSO cannot be combined with BY");
            if (!get(v,"via_layer") && svrf_count(args)>2) error(c,ITEM(args,2),"semantic.connect.invalid_layer_count","SCONNECT without BY accepts two layers");
        }
        for (i=0;i<=svrf_count(args);i++) {
            int via=i==svrf_count(args);
            t.n=via ? get(v,"via_layer") : ITEM(args,i);
            if (!t.n) continue;
            Str digits=connect_number(t.n);
            if (!digits.size)
                reference(c,t,svrf_text(t.n),LAYER_REFS,
                          via ? "semantic.connect.unknown_via" : "semantic.connect.unknown_layer");
            else if (!in_layer_range(digits))
                error(c,t.n,"semantic.connect.layer_number_range","Original layer number must be between 0 and 1048575");
        }
        break;
    case N_Attach:
        c->needs_connectivity=c->tracks_connect_inputs=c->has_extraction=1;
        if (!TXT(v,"layer").size) error(c,v,"semantic.attach.missing_layer","ATTACH requires a layer");
        if (!TXT(v,"net").size) error(c,v,"semantic.attach.missing_net","ATTACH requires a target layer");
        break;
    case N_TraceProperty:
        if (!configuration_has_formals(c->d,v,select_macro(t.scope))) validate_trace(c->d,v);
        break;
    case N_Device:
        if (c->d->semantic_features&HAS_DEVICE_LAYER) c->has_extraction=1;
        if (equals(TXT(v,"device_name"),"LAYER") && !TXT(v,"seed_layer").size && !svrf_count(get(v,"aux_layers")) &&
            !svrf_count(get(v,"pins")) && !get(v,"cmacro")) { error(c,v,"semantic.device_layer.missing_modifier","DEVICE LAYER requires a layer or modifier"); break; }
        if (!TXT(v,"seed_layer").size) error(c,v,"semantic.device.missing_seed","DEVICE is missing a seed layer");
        else device_layer_reference(c,t,get(v,"seed_layer"),"semantic.device.unknown_seed_layer");
        args=get(v,"pins");
        for (i=0;i<svrf_count(args);i++)
            device_layer_reference(c,t,ITEM(ITEM(args,i),0),"semantic.device.unknown_pin_layer");
        args=get(v,"aux_layers");
        for (i=0;i<svrf_count(args);i++) {
            Str id=svrf_text(ITEM(args,i)); size_t j; V *call=get(v,"cmacro_args");
            for (j=0;j<svrf_count(call);j++) if (equal(id,svrf_text(ITEM(call,j)))) break;
            if (j==svrf_count(call) && id.size && id.data[0]!='[')
                device_layer_reference(c,t,ITEM(args,i),"semantic.device.unknown_aux_layer");
        }
        if (get(v,"text_model_layer"))
            device_layer_reference(c,t,get(v,"text_model_layer"),"semantic.device.unknown_text_layer");
        args=get(v,"text_property_layers");
        for (i=0;i<svrf_count(args);i++)
            device_layer_reference(c,t,ITEM(args,i),"semantic.device.unknown_text_layer");
        args=ITEM(get(v,"signature"),1);
        for (i=0;i<svrf_count(args);i++)
            device_layer_reference(c,t,ITEM(args,i),"semantic.device.unknown_signature_layer");
        if (!svrf_count(get(v,"pins")) && !get(v,"cmacro")) note(c,v,"semantic.device.no_pins",lit("DEVICE has no parsed pins"),0);
        if (get(v,"cmacro")) macro_call(c,t,1);
        args=get(v,"annotation_layers");
        for (i=0;i<svrf_count(args);i++) {
            Task layer=t; layer.n=ITEM(args,i);
            reference(c,layer,TXT(layer.n,"name"),LAYER_REFS,"semantic.device.unknown_annotation_layer");
        }
        device_programs(c,t,0);
        if (is_node(get(v,"property_specification"),N_DeviceParameters)) {
            V *spec=get(v,"property_specification"),*values=get(spec,"values");
            Str element=upper(c->d,TXT(v,get(v,"device_type") ? "device_type" : "device_name"));
            Scope *owner=macro_scope(t.scope);
            V *params=owner ? get(owner->owner,"params") : NULL;
            for (i=0;i<svrf_count(params);i++) if (equal(element,svrf_text(ITEM(params,i)))) break;
            if (i==svrf_count(params) && !equals(element,"D")) {
                size_t limit=equals(element,"C") ? 2 : 1;
                if (limit==1 && !equals(element,"R") && !equals(element,"MN") && !equals(element,"MP") &&
                    !equals(element,"MD") && !equals(element,"ME"))
                    error(c,spec,"semantic.device.parameter_type","This device has no numeric parameter set");
                else if (svrf_count(values)>limit)
                    error(c,ITEM(values,limit),"semantic.device.parameter_count","Too many numeric device parameters");
            }
            queue(c,values,t.scope,t.guard,R_SCALAR);
        }
        break;
    case N_LayerMap: validate_layer_map(c->d,v); break;
    case N_LocalSvrf: {
        Check sub={0}; V *body=get(v,"body"); size_t b;
        sub.d=c->d; sub.guards=c->guards; sub.base=condition(c,t.guard); sub.preservation=c->preservation; collect(&sub,body);
        args=get(v,"outputs");
        for (i=0;i<svrf_count(args);i++) {
            Name *e=symbol(&sub,svrf_text(ITEM(args,i)),0); Def *d;
            for (d=e ? e->defs : NULL;d && (d->scope || d->kind!=S_LAYER);d=d->next) {}
            if (!d) error(c,v,"semantic.dfm.local_output","Local SVRF output is not defined by the body");
        }
        for (b=0;b<c->slots;b++) {
            Name *e;
            for (e=c->table[b];e;e=e->next) {
                Def *d;
                for (d=e->defs;d;d=d->next) if (d->kind==S_VAR && visible(t.scope,d->scope) && compatible(t.guard,d->guard) &&
                    (is_node(d->node,N_LocalSvrf)||svrf_node_span(d->node).end.byte<=svrf_node_span(v).begin.byte)) {
                    if (covers(&sub,symbol(&sub,e->id,0),NULL,t.guard,BIT(S_VAR)))
                        error(c,v,"semantic.dfm.local_variable","Conflicting local SVRF variable declarations");
                    define(&sub,e->id,d->node,NULL,d->guard,S_VAR);
                }
            }
        }
        args=get(v,"variables");
        for (i=0;i<svrf_count(args);i++) {
            Str id=svrf_text(ITEM(ITEM(args,i),0));
            if (covers(&sub,symbol(&sub,id,0),NULL,t.guard,BIT(S_VAR)))
                error(c,v,"semantic.dfm.local_variable","Conflicting local SVRF variable declarations");
            else define(&sub,id,v,NULL,NULL,S_VAR);
        }
        args=get(v,"inputs");
        for (i=0;i<svrf_count(args);i++) define(&sub,svrf_text(ITEM(ITEM(args,i),0)),v,NULL,NULL,S_PARAM);
        queue(&sub,body,NULL,t.guard,R_GENERIC);
        while (sub.n) check_node(&sub,sub.queue[--sub.n]);
        resolve_inputs(&sub);
        finish_scope(&sub,body,0);
        break;
    }
    case N_DfmSpec:
        if (dfm_random_head(v)) {
            validate_dfm_random(c->d,v,1);
            V *clauses=get(v,"body");
            for (i=svrf_count(clauses);i;i--) {
                args=get(ITEM(clauses,i-1),"arguments");
                for (size_t j=svrf_count(args);j;j--) {
                    V *input=ITEM(args,j-1);
                    if (is_node(input,N_LayerRef)) queue(c,input,t.scope,t.guard,R_LAYER);
                }
            }
            break;
        }
        if (equals(TXT(v,"kind"),"VIA") && equals(TXT(v,"variant"),"REDUNDANCY COUNT"))
            define(c,TXT(v,"name"),v,t.scope,t.guard,S_VIA_COUNT_SEEN);
        if (equals(TXT(v,"kind"),"FILL") && !TXT(v,"variant").size) {
            Variables vars={c,t};
            validate_fill_windows(c->d,v,prior_scalar,&vars);
            validate_fill_stacks(c->d,v,stack_shape,&vars);
        }
        if (equals(TXT(v,"kind"),"OPTIMIZE") && !TXT(v,"variant").size)
            validate_dfm_optimize_spec(c->d,v);
        if (equals(TXT(v,"kind"),"FILL") && equals(TXT(v,"variant"),"SHAPE"))
            validate_dfm_fill_shape(c->d,v);
        if (equals(TXT(v,"kind"),"FILL") && !TXT(v,"variant").size) {
            V *body=get(v,"body");
            size_t first=c->n;
            int property_fill=0;
            for (size_t j=0;j<svrf_count(body);j++) {
                V *clause=ITEM(body,j);
                Role role=R_GENERIC;
                if (is_node(clause,N_DfmClause)) {
                    if (head(clause,"INSIDE") && equals(svrf_text(ITEM(get(clause,"keywords"),2)),"PROPLAYER"))
                        property_fill=1;
                    else if (property_fill && (head(clause,"STEP") || head(clause,"DISPLACE") || head(clause,"OFFSET")))
                        role=R_PROPERTY;
                }
                queue(c,clause,t.scope,t.guard,role);
            }
            forward_references(c,first);
        } else queue(c,get(v,"body"),t.scope,t.guard,R_GENERIC);
        if (equals(TXT(v,"kind"),"OPTIMIZE") && equals(TXT(v,"variant"),"DATA"))
            validate_dfm_optimize_dimensions(c->d,v);
        if ((equals(TXT(v,"kind"),"FILL") && !TXT(v,"variant").size) ||
            (equals(TXT(v,"kind"),"OPTIMIZE") && equals(TXT(v,"variant"),"DATA"))) {
            Scope *formula=scope(c,t.scope,v);
            args=get(v,"arguments");
            for (i=svrf_count(args);i;i--) {
                V *arg=ITEM(args,i-1);
                /* A quoted bound names a polygon property, not a scalar variable. */
                if (equals(TXT(v,"kind"),"OPTIMIZE") && is_node(arg,N_Constraint) &&
                    is_node(get(arg,"value"),N_StringLiteral)) continue;
                queue(c,arg,is_node(arg,N_BracketExpr) ? formula : t.scope,t.guard,R_LITERAL);
            }
            break;
        }
        queue(c,get(v,"arguments"),t.scope,t.guard,R_LITERAL); break;
    case N_DfmClause:
        args=get(v,"arguments");
        if (head(v,"LAYER_MAP_SPEC")) {
            t.n=ITEM(args,0); t.role=R_GENERIC;
            reference(c,t,TXT(t.n,"value"),BIT(S_PATTERN_MAP)|BIT(S_PARAM),"semantic.dfm.unknown_pattern_map"); break;
        }
        if (head(v,"MAGNIFICATION")) {
            V *value=ITEM(args,0); double scale;
            if (is_node(value,N_NumberLiteral) && numeric(c->d,value,&scale) && scale<=0)
                error(c,value,"semantic.drc.geometry_value","Pattern magnification must be positive");
            queue(c,value,t.scope,t.guard,R_SCALAR); break;
        }
        for (i=svrf_count(args);i;i--) {
            int scalar=head(v,"STEP")||head(v,"DISPLACE")||head(v,"OFFSET")||head(v,"SETBACK")||head(v,"WINDOW")||head(v,"GWINDOW")||
                head(v,"ALLOW")||head(v,"ALLOWX")||head(v,"ALLOWY")||head(v,"VIASHAPE")||head(v,"ENC1")||head(v,"ENC2");
            int layer=(head(v,"INSIDE") && equals(svrf_text(ITEM(get(v,"keywords"),2)),"LAYER")) ||
                (i==1 && head(v,"INSIDE") && equals(svrf_text(ITEM(get(v,"keywords"),2)),"PROPLAYER")) ||
                (i==svrf_count(args) && (head(v,"SPACE")||head(v,"SPACEX")||head(v,"SPACEY")||head(v,"SPACEXY")));
            if (t.role==R_PROPERTY && is_node(ITEM(args,i-1),N_StringLiteral)) scalar=0;
            if (i>1 && (head(v,"WINDOW") || head(v,"GWINDOW") || head(v,"STEP")) &&
                is_node(ITEM(args,i-1),N_LayerRef) && (equals(TXT(ITEM(args,i-1),"name"),"WRAP") ||
                equals(TXT(ITEM(args,i-1),"name"),"BACKUP"))) scalar=0;
            if (i>1 && i<svrf_count(args) && (head(v,"WINDOW") || head(v,"STEP")) &&
                is_node(ITEM(args,i-1),N_LayerRef) && equals(TXT(ITEM(args,i-1),"name"),"SMOOTH") &&
                is_node(ITEM(args,i),N_Constraint)) scalar=0;
            double x;
            if ((head(v,"ENC1")||head(v,"ENC2")) && numeric(c->d,ITEM(args,i-1),&x) && x<0)
                error(c,ITEM(args,i-1),"semantic.dfm.via_dimension","Via enclosure cannot be negative");
            queue(c,ITEM(args,i-1),t.scope,t.guard,layer ? R_LAYER : scalar ? R_SCALAR : R_LITERAL);
        }
        break;
    case N_RdbLayoutHeader:
        if (equals(TXT(get(v,"destination"),"kind"),"DEFAULT"))
            rdb_default(c,t,get(v,"destination"),equals(TXT(v,"format"),"GDS") ? 1 : 2);
        break;
    case N_RdbLayerMapping: {
        V *nums[]={get(v,"number"),get(v,"datatype")};
        for (i=0;i<2;i++) {
            double x;
            if (nums[i] && numeric(c->d,nums[i],&x) && (!is_integer(x) || !integral_literal(c->d,nums[i])))
                error(c,nums[i],"semantic.rdb.layer_mapping","Expected a nonnegative integer layer number or datatype");
        }
        queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    }
    case N_PatternMapEntry: {
        V *target=get(v,"layout");
        if (!target) target=get(v,"pattern");
        if (is_node(target,N_NumberLiteral)) break;
        Str id=TXT(target,is_node(target,N_LayerRef) ? "name" : "value");
        size_t j=0;
        while (j<id.size && digit_((unsigned char)id.data[j])) j++;
        if (j!=id.size) {
            t.n=target; t.role=R_GENERIC;
            check_reference(c,t,id,LAYER_REFS,"semantic.dfm.unknown_layout_layer",1);
        }
        break;
    }
    case N_DensityDimensions: queue(c,get(v,"values"),t.scope,t.guard,R_SCALAR); break;
    case N_EdgeDirectedLayer: queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    case N_SizeRestriction:
        queue(c,get(v,"step"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    case N_RatioInput:
        queue(c,get(v,"scale"),t.scope,t.guard,R_MEASUREMENT_VALUE);
        queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    case N_RatioReport:
        queue(c,get(v,"fields"),t.scope,t.guard,R_GENERIC);
        queue(c,get(v,"destination"),t.scope,t.guard,R_LITERAL); break;
    case N_RatioReportLayer:
        queue(c,get(v,"maximum"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    case N_DfmLayerDerivation:
        if (select_macro(t.scope)) error(c,v,"semantic.select.macro_derivation","Pass a derived layer as a macro argument");
        queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    case N_DfmSelectClause:
        queue(c,get(v,"properties"),t.scope,t.guard,R_PROPERTY);
        queue(c,get(v,"target"),t.scope,t.guard,R_LAYER); break;
    case N_DfmPropertyDefinition: {
        V *name=get(v,"name"),*tol=get(v,"tolerance"); Str id=TXT(name,"value"); double x;
        if (id.size>1 && id.data[0]=='-') error(c,name,"semantic.select.property_name","Only the discard name may start with -");
        if (tol && known_scalar(c->d,tol,&x) && x<0) error(c,tol,"semantic.select.tolerance","Absolute tolerance cannot be negative");
        queue(c,tol,t.scope,t.guard,R_SCALAR); queue(c,get(v,"constraints"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"expression"),t.scope,t.guard,R_DFM_VALUE); break;
    }
    case N_AnalyzeFormula: queue(c,get(v,"constraints"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"expression"),t.scope,t.guard,R_DFM_VALUE); break;
    case N_DatabaseAnnotation: break; /* Both values are metadata, not symbol references. */
    case N_PathBreakCell: break; /* Both the cell and its nets are layout names. */
    case N_DefectRadius: queue(c,get(v,"value"),t.scope,t.guard,R_SCALAR); break;
    case N_TransitionClause: {
        V *values=get(v,"arguments"); int k=transition_kind(v);
        for (i=svrf_count(values);i;i--) {
            V *x=ITEM(values,i-1);
            if (k==K_USEVIAS) via_spec(c,t,x,VIA_TRANSITION);
            Role role=k==K_USEVIAS || (k==K_RDB && is_node(x,N_StringLiteral)) ? R_LITERAL :
                transition_layer_at(v,i-1) ? R_LAYER : R_SCALAR;
            queue(c,x,t.scope,t.guard,role);
        }
        break;
    }
    case N_EnclosureSide:
        queue(c,get(v,"metric"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"spacing"),t.scope,t.guard,R_SCALAR);
        break;
    case N_GeometryOption: {
        Str k=TXT(v,"kind"); V *values=get(v,"arguments");
        int extent_list=equals(k,"LIST");
        if (extent_list || equals(k,"RESULT CELLS")) {
            V *site=ITEM(values,0); Str id=cell_list_value(site);
            if (extent_list) exact_list_use(c,t,site,USE_EXTENT_LIST);
            else cell_list_use(c,t,site,id,USE_ANALYZE_LIST,NULL);
        }
        int property=(equals(k,"TARGETAREA") || equals(k,"MINWIDTH") || equals(k,"STEP") || equals(k,"ITERATIONS"))
                     && is_node(ITEM(values,0),N_StringLiteral);
        Role role=(equals(k,"INSIDE OF") && svrf_count(values)!=4) || equals(k,"OUTSIDE OF") || equals(k,"INSIDE OF LAYER") || equals(k,"ACCUMULATE") || equals(k,"OPENVIA") || equals(k,"EXCLUDE EDGE") || equals(k,"LOCATE") || equals(k,"IGNORE") ? R_LAYER :
            equals(k,"RDB") || equals(k,"RDB ONLY") || equals(k,"PROPERTY") || equals(k,"COMMENT") || equals(k,"INSIDE OF CELL") || equals(k,"CELL LIST") || extent_list ||
            equals(k,"PRINT NETS") || equals(k,"PRINT POLYGONS") || equals(k,"POWERNAME") || equals(k,"GROUNDNAME") || equals(k,"LABELNAME") || equals(k,"BREAKNAME") || equals(k,"RESULT CELLS") || property ? R_LITERAL : R_SCALAR;
        if (equals(k,"BY LAYER") || equals(k,"BLOCKOUT") || equals(k,"CLUSTER")) role=R_LAYER;
        if (equals(k,"EXTENDABLE") || equals(k,"EXTEND_REGION") || equals(k,"BLOCKER") || equals(k,"REFERENCE")) role=R_LAYER;
        if (equals(k,"EXCLUDE FAULTS BETWEEN") || equals(k,"PORTSLAYER") || equals(k,"GROUPED BY")) role=R_LAYER;
        if (equals(k,"RESULT NETS") || equals(k,"CELL")) role=R_LITERAL;
        if (pattern_measure_layers(k)) role=R_LAYER;
        if (equals(k,"LAYER_HOTSPOT") || equals(k,"LAYER_PATTERN_MASK") || equals(k,"LAYER_MASK") ||
            equals(k,"LAYER_REGION") || equals(k,"PRESERVE") || equals(k,"UNMERGED")) role=R_LAYER;
        if (equals(k,"OUTFILE") || equals(k,"REFERENCE_LIB") || equals(k,"OUTREF_ALL") ||
            equals(k,"OUTFILE_NEW") || equals(k,"OUTFILE_COMMON") || equals(k,"LAYER_EMPTY") ||
            equals(k,"PATTERN_KEY") || equals(k,"PATTERN_NAME_PREFIX") || equals(k,"WINDOW_MARKER")) role=R_LITERAL;
        if (equals(k,"COLOR") || equals(k,"TEXTTAG") || (equals(k,"COMPRESS") && is_node(ITEM(values,0),N_StringLiteral)))
            role=R_LITERAL;
        if (equals(k,"LAYER_TARGET") || equals(k,"LAYER_CGLOBAL") || equals(k,"LAYER_PATTERN_MARKER") || equals(k,"PATTERN_ATTR")) {
            for (i=svrf_count(values);i;i--) {
                V *arg=ITEM(values,i-1);
                Role field_role=equals(k,"LAYER_PATTERN_MARKER") ? (i==svrf_count(values) ? R_LITERAL : R_LAYER) :
                    equals(k,"PATTERN_ATTR") ? (is_node(arg,N_StringLiteral) ? R_LITERAL : R_SCALAR) :
                    i==(equals(k,"LAYER_TARGET") ? 1u : 2u) ? R_LAYER : R_SCALAR;
                queue(c,arg,t.scope,t.guard,field_role);
            }
        } else if (equals(k,"BLOCK") || equals(k,"ANCHOR_EDGES")) {
            for (i=svrf_count(values);i;i--)
                queue(c,ITEM(values,i-1),t.scope,t.guard,
                      (equals(k,"BLOCK") ? i==2 : i<=2) ? R_LAYER : R_SCALAR);
        } else if (equals(k,"PROPERTY") && svrf_count(values)==3 && is_node(ITEM(values,0),N_GeometryOption))
            queue(c,ITEM(values,1),t.scope,t.guard,R_SCALAR);
        else queue(c,values,t.scope,t.guard,role);
        break;
    }
    case N_DensityOptions: queue(c,get(v,"modifiers"),t.scope,t.guard,R_GENERIC); break;
    case N_DensityReport: case N_DensityFile: break;
    case N_VoltageLayer: queue(c,get(v,"layer"),t.scope,t.guard,R_LAYER); break;
    case N_VoltageParameters:
        queue(c,get(v,"constraints"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"max_default"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"min_default"),t.scope,t.guard,R_SCALAR);
        queue(c,get(v,"net_layer"),t.scope,t.guard,R_LAYER); break;
    case N_VoltageOption: {
        Context role=voltage_option_role(TXT(v,"kind"));
        queue(c,get(v,"arguments"),t.scope,t.guard,role==MODIFIER ? R_LITERAL : role==LAYER ? R_LAYER : R_SCALAR); break;
    }
    case N_CellFilter:
        args=get(v,"arguments");
        for (i=svrf_count(args);i;i--) {
            Context ctx=cell_argument_context(TXT(v,"kind"),i-1);
            queue(c,ITEM(args,i-1),t.scope,t.guard,ctx==LAYER ? R_LAYER : ctx==SCALAR ? R_SCALAR : R_LITERAL);
        }
        break;
    case N_DRCOp: opcheck(c,t); break;
    case N_LayerRef:
        if (t.scope && is_node(t.scope->owner,N_Directive) && dfm_spec_optimizer_head(t.scope->owner) &&
            equals(TXT(v,"name"),"_FILL_")) break;
        if (t.scope && is_node(t.scope->owner,N_DfmSpec) && equals(TXT(v,"name"),"_FILL_") &&
            ((equals(TXT(t.scope->owner,"kind"),"OPTIMIZE") && equals(TXT(t.scope->owner,"variant"),"DATA")) ||
             (equals(TXT(t.scope->owner,"kind"),"FILL") && !TXT(t.scope->owner,"variant").size))) break;
        reference(c,t,TXT(v,"name"),REFS,"semantic.reference.undefined"); break;
    case N_StringLiteral: if (t.role==R_LAYER || t.role==R_SCALAR) reference(c,t,TXT(v,"value"),REFS,"semantic.reference.undefined"); break;
    case N_VarRef: reference(c,t,TXT(v,"name"),BIT(S_VAR),"semantic.varref.undefined"); break;
    case N_Constraint: queue(c,get(v,"value"),t.scope,t.guard,R_SCALAR); break;
    case N_ConstrainedExpr: {
        V *base=get(v,"expr");
        if (is_node(base,N_BinaryOp) && edge_pair_mode(TXT(base,"op"))==EDGE_PAIR_COUNT) {
            Variables vars={c,t}; validate_edge_count(c->d,get(v,"constraints"),prior_scalar,&vars);
        }
        if (is_node(base,N_UnaryOp) && equals(TXT(base,"op"),"ANGLE")) {
            check_angle(c,v); base=get(base,"operand");
        }
        queue_modifiers(c,t,get(v,"modifiers"),NULL);
        queue(c,get(v,"constraints"),t.scope,t.guard,R_SCALAR);
        annotated(c,base,t.scope,t.guard,t.role,t.tag); break;
    }
    case N_BinaryOp: case N_UnaryOp: {
        Str op=TXT(v,"op");
        if (t.role==R_GENERIC && is_node(v,N_BinaryOp)) t.tag=t.role=R_LAYER;
        EdgePair mode=edge_pair_mode(op);
        if (mode) {
            Variables vars={c,t}; validate_edge_pair(c->d,v,mode,selection_layer_kind,&vars);
            t.tag=t.role=R_LAYER;
        }
        if (is_node(v,N_BinaryOp) && equals(op,"STAMP")) {
            V *layers[]={get(v,"left"),get(v,"right")}; Variables vars={c,t};
            for (size_t j=0;j<2;j++) {
                GridKind kind=selection_layer_kind(&vars,layers[j]);
                if (kind==GRID_EDGE || kind==GRID_ERROR)
                    error(c,layers[j],"semantic.stamp.layer_kind","STAMP requires original layers or derived polygons");
            }
            t.tag=t.role=R_LAYER;
        }
        if (t.role==R_LAYER && is_node(v,N_UnaryOp) && equals(op,"NOT")) {
            V *input=get(v,"operand");
            if (is_node(input,N_LayerRef) || is_node(input,N_NumberLiteral) || is_node(input,N_StringLiteral)) {
                /* A symbolic ! has the same normalized operator but is not a two-layer command. */
                Str src=svrf_source(c->d,svrf_node_span(v));
                size_t start=0;
                while (start<src.size && strchr("( \t\r\n",src.data[start])) start++;
                if (src.size-start>=3 && raw_word_is(sub(src,start,start+3),"NOT"))
                    error(c,v,"semantic.drc.missing_operand","NOT requires two layers");
            }
        }
        if (is_node(v,N_UnaryOp) && equals(op,"ANGLE")) error(c,v,"semantic.angle.constraint","ANGLE requires an angle constraint");
        if (is_node(v,N_UnaryOp) && equals(op,"PUSH")) push_input(c,t,get(v,"operand"));
        if (is_node(v,N_UnaryOp) && equals(op,"COPY")) {
            Variables vars={c,t}; V *input=get(v,"operand");
            if (selection_layer_kind(&vars,input)==GRID_ERROR)
                error(c,input,"semantic.copy.layer_kind","COPY requires an original, polygon or edge layer");
        }
        if (op.size==1 && strchr("+-*/^%~!",op.data[0])) t.tag=t.role=R_SCALAR;
        else if (equals(op,"COPY") || equals(op,"PUSH")) t.tag=t.role=R_LAYER;
        else if (equals(op,"?:")) {
            if (t.role==R_GENERIC) t.tag=t.role=R_LAYER;
            annotated(c,get(v,"right"),t.scope,t.guard,t.role,t.tag);
            queue(c,get(v,"left"),t.scope,t.guard,R_SCALAR); break;
        }
        children(c,t); break;
    }
    case N_FuncCall:
        args=get(v,"args");
        for (i=svrf_count(args);i;i--) {
            Str id=TXT(v,"name");
            if (contains(id,"PROPERTY") && (i>1 || contains(id,"PROPERTY_REF") || contains(id,"SET_"))) continue;
            annotated(c,ITEM(args,i-1),t.scope,t.guard,R_GENERIC,t.tag);
        }
        break;
    default: children(c,t); break;
    }
}
static int svrf_construct(const V *v) {
    Kind k=((const Node *)v)->kind;
    if (k==N_TvfScript) {
        const V *body=svrf_field(v,"body");
        size_t i;
        for (i=0;i<svrf_count(body);i++) if (svrf_construct(svrf_at(body,i))) return 1;
    }
    return is_deck_statement(k);
}
static void check_global_declarations(Check *c,V *stmts) {
    Doc *d=c->d;
    for (QueuedUse *use=c->fill_uses;use;use=use->next)
        fill_spec(c,use->task,ITEM(get(use->task.n,"operands"),0));
    if (c->preservation) check_preservation_settings(d,c->preservation);
    if (d->semantic_features&HAS_LVS_FILTER) check_filter_context(d,stmts,c->guards,c->base);
    if (d->semantic_features&HAS_LVS_DEVICE_TYPE) check_lvs_pins(d,stmts,c->guards,c->base);
    if (c->has_pin_swaps) check_lvs_pin_swaps(d,stmts,c->guards,c->base);
    if (c->has_hcells) check_hcells(d,stmts,c->guards,c->base);
    if (c->has_net_lists) check_layout_net_lists(d,stmts,c->guards,c->base);
}
static void finish_scope(Check *c,V *stmts,int global) {
    Doc *d=c->d;
    finish_directives(c,stmts);
    if (global) {
        if (c->typed_families[TF_pex_vias]) check_pex_vias(d,stmts,c->guards,c->base,output_number,c);
        if (d->semantic_features&HAS_RESULT_CONTROLS) check_result_configuration(d,stmts,c->guards,c->base,output_number,c);
        if (d->semantic_features&HAS_NAME_VARIABLES) check_name_variables(d,stmts,c->guards,string_var_lookup,c);
    }
    check_connectivity(c,stmts,global);
    dependency_cycles(d,&c->graph,c->base);
    finish_number_calls(c,stmts);
}
static void check_deck_shape(Doc *d,V *stmts) {
    size_t i,total=svrf_count(stmts),svrf=0;
    for (i=0;i<total;i++) {
        if (svrf_construct(ITEM(stmts,i))) svrf++;
    }
    if (!total) input_error(d,"validation.no_statements",lit("Parsed file contains no statements"),(Span){{0,0,1,1},{0,0,1,1}});
    else if (!svrf) input_error(d,"validation.no_svrf_constructs",lit("No recognizable SVRF statements"),svrf_node_span(d->root));
    else if (svrf<total/5+(total%5!=0))
        input_error(d,"validation.low_svrf_ratio",lit("Too few recognizable SVRF statements"),svrf_node_span(d->root));
}

void validate_tree(Doc *d) {
    Check c={0};
    V *stmts=get(d->root,"statements");
    c.d=d;
    if (d->analyze) bindings_begin(d);
    c.guards=pp_build(d,stmts);
    c.base=pp_root(c.guards);
    collect(&c,d->root);
    if (d->semantic_features&HAS_PRESERVATION) c.preservation=preservation_index(d,stmts,c.guards,c.base);
    queue(&c,d->root,NULL,NULL,R_GENERIC);
    while (c.n) check_node(&c,c.queue[--c.n]);
    resolve_inputs(&c);
    check_global_declarations(&c,stmts);
    finish_scope(&c,stmts,1);
    check_deck_shape(d,stmts);
    if (d->bindings) bindings_finish(d);
}
