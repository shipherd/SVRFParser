#include "pp_guards.h"

enum { NUMERIC, STRINGS, PROGRAM, BUILTIN_LOCAL, PROGRAM_LOCAL, BUILTIN_ANY, PROGRAM_ANY };
typedef struct { int mode; Str type,list,subtype,source,param; } Key;
typedef struct Variant { struct Variant *next; Str type,subtype; PPProviders paths; } Variant;
typedef struct Group { struct Group *next; Key key; Variant *variants; } Group;
typedef struct Fork { struct Fork *parent,*child; PPRegion arms[2]; int side; } Fork;
struct TraceConfiguration {
    Doc *d; PPIndex *guards; Group **table; size_t slots; PPProviders cases[TRACE_CASE_COUNT],stops; Fork *scratch; int has_programs;
};

static Str atom_name(const V *v) {
    return is_node(v,N_TraceName) ? svrf_text(svrf_field(v,"name")) :
           is_node(v,N_StringLiteral) ? svrf_text(svrf_field(v,"value")) : lit("");
}
static int primitive(Str type) {
    static const char *const names[]={"M","MP","MN","ME","MD","LDD","LDDP","LDDN","LDDE","LDDD","J","L","D","C","R","Q","V"};
    for (size_t i=0;i<sizeof(names)/sizeof(*names);i++) if (equals(type,names[i])) return 1;
    return 0;
}
static unsigned compare_flag(Str s) {
    if (equals(s,"YES")) return (1u<<TRACE_TYPES_CASE)|(1u<<TRACE_SUBTYPES_CASE);
    if (equals(s,"TYPES")) return 1u<<TRACE_TYPES_CASE;
    if (equals(s,"SUBTYPES")) return 1u<<TRACE_SUBTYPES_CASE;
    return 0;
}
unsigned trace_case_flags(V *n) {
    V *k=get(n,"keywords"); Str first=svrf_text(svrf_at(k,0)),second=svrf_text(svrf_at(k,1));
    if (equals(second,"CASE") && svrf_count(k)==3 && equals(svrf_text(svrf_at(k,2)),"YES")) {
        if (equals(first,"LAYOUT")) return 1u<<TRACE_LAYOUT_CASE;
        if (equals(first,"SOURCE")) return 1u<<TRACE_SOURCE_CASE;
    }
    if (!equals(first,"LVS") || !equals(second,"COMPARE") || !equals(svrf_text(svrf_at(k,2)),"CASE")) return 0;
    unsigned flags=0;
    for (size_t i=3;i<svrf_count(k);i++) {
        Str v=svrf_text(svrf_at(k,i));
        if (equals(v,"STRICT")) return 0;
        flags|=compare_flag(v);
    }
    V *a=get(n,"arguments");
    for (size_t i=0;i<svrf_count(a);i++) flags|=compare_flag(svrf_text(svrf_at(a,i)));
    return flags;
}
TraceConfiguration *trace_config_new(Doc *d,PPIndex *guards,size_t count,int has_programs) {
    TraceConfiguration *c=alloc_mem(d,sizeof(*c));
    *c=(TraceConfiguration){.d=d,.guards=guards,.slots=count,.table=alloc_array(d,count,sizeof(*c->table)),.has_programs=has_programs};
    memset(c->table,0,count*sizeof(*c->table)); return c;
}
static void remember(TraceConfiguration *c,PPProviders *p,PPRegion *r,int certain) {
    pp_remember(c->guards,&p->possible,r);
    if (certain) pp_remember(c->guards,&p->certain,r);
}
void trace_config_case(TraceConfiguration *c,unsigned flags,PPRegion *r,int certain) {
    for (int i=0;i<TRACE_CASE_COUNT;i++) if (flags&(1u<<i)) remember(c,&c->cases[i],r,certain);
}
static Group *group(TraceConfiguration *c,Key k,int create) {
    uint64_t h=(uint64_t)k.mode;
    const Str fields[]={k.type,k.list,k.subtype,k.source,k.param};
    for (size_t i=0;i<sizeof(fields)/sizeof(*fields);i++) h=h*UINT64_C(16777619)^str_hash(fields[i]);
    Group **slot=c->table+h%c->slots;
    for (Group *g=*slot;g;g=g->next) {
        Key a=g->key;
        if (a.mode==k.mode && equal(a.type,k.type) && equal(a.list,k.list) && equal(a.subtype,k.subtype) &&
            equal(a.source,k.source) && equal(a.param,k.param)) return g;
    }
    if (!create) return NULL;
    Group *g=alloc_mem(c->d,sizeof(*g)); *g=(Group){.next=*slot,.key=k}; *slot=g; return g;
}
static void record(TraceConfiguration *c,Key key,Str type,Str subtype,PPRegion *r,int certain) {
    Group *g=group(c,key,1);
    Variant *v=g->variants;
    while (v && !(equal(v->type,type) && equal(v->subtype,subtype))) v=v->next;
    if (!v) {
        v=alloc_mem(c->d,sizeof(*v)); *v=(Variant){.next=g->variants,.type=type,.subtype=subtype};
        g->variants=v;
    }
    remember(c,&v->paths,r,certain);
}
static int smaller(int a,int b) { return a<b ? a : b; }
static int larger(int a,int b) { return a>b ? a : b; }
typedef struct {
    TraceConfiguration *config; PPRegion *r,*witness; Group *groups[2]; const PPProviders *list;
    Str type,subtype; int missing_list;
} Query;
static int presence(Query *q,const PPProviders *p) {
    if (!p || !p->possible) return 0;
    PPIndex *g=q->config->guards;
    if (pp_coverage(g,p->certain,q->r)==2) return 2;
    if (!pp_coverage(g,p->possible,q->r)) return 0;
    if (!q->witness) {
        PPPath *groups[]={p->certain,p->possible};
        for (int i=0;i<2 && !q->witness;i++) for (PPPath *o=groups[i];o;o=o->next)
            if (pp_compatible(o->region,q->r) && !pp_guaranteed(o->region,q->r)) { q->witness=o->region; break; }
    }
    return 1;
}
static int evaluate(Query *q) {
    TraceConfiguration *c=q->config;
    int active=2-presence(q,&c->stops);
    if (!active) return 0;
    if (q->missing_list) return smaller(active,2-presence(q,q->list));
    int result=0;
    for (int i=0;i<2;i++) if (q->groups[i]) for (Variant *v=q->groups[i]->variants;v;v=v->next) {
        int match=presence(q,&v->paths),type=!equal(q->type,v->type),subtype=!equal(q->subtype,v->subtype);
        if (match && (type || subtype)) {
            int sensitive=type ? presence(q,c->cases+TRACE_TYPES_CASE) : 0;
            if (subtype) sensitive=larger(sensitive,presence(q,c->cases+TRACE_SUBTYPES_CASE));
            sensitive=smaller(sensitive,presence(q,c->cases+TRACE_LAYOUT_CASE));
            sensitive=smaller(sensitive,presence(q,c->cases+TRACE_SOURCE_CASE));
            match=smaller(match,2-sensitive);
        }
        result=larger(result,match);
        if (result==2) return active;
    }
    return smaller(result,active);
}
static int level(Query q) {
    if (!q.missing_list && !q.groups[0] && !q.groups[1]) return 0;
    /* Reuse one pair of query regions per depth. No Cartesian product is stored. */
    Fork *stack=NULL; int observed=-1;
    for (;;) {
        q.witness=NULL;
        int value=evaluate(&q);
        if (value==1 && q.witness) {
            Fork **slot=stack ? &stack->child : &q.config->scratch;
            if (!*slot) { *slot=alloc_mem(q.config->d,sizeof(**slot)); **slot=(Fork){.parent=stack}; }
            stack=*slot; stack->side=0; pp_split_query(q.r,q.witness,stack->arms); q.r=&stack->arms[0]; continue;
        }
        if (value==1 || (observed>=0 && value!=observed)) return 1;
        observed=value;
        while (stack && stack->side) stack=stack->parent;
        if (!stack) return observed;
        stack->side=1; q.r=&stack->arms[1];
    }
}
void trace_config_check(TraceConfiguration *c,V *n,VirtualConfiguration *lists,PPRegion *r,int certain) {
    V *args=get(n,"args"),*selector=get(n,"selector");
    if (!selector) {
        if (raw_word_is(svrf_text(get(n,"device")),"NO") && !svrf_count(args)) remember(c,&c->stops,r,certain);
        return;
    }
    if (pp_coverage(c->guards,c->stops.certain,r)==2) return;
    Str type=atom_name(get(selector,"component_type")),subtype=atom_name(get(selector,"component_subtype")),empty=lit("");
    Str first=svrf_text(svrf_field(svrf_at(args,0),"kind"));
    if (!type.size || (!equals(first,"SOURCE") && !equals(first,"COMPUTATION"))) return;
    V *source=NULL,*layout=NULL,*scope=NULL; int program=0,string=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i); Str k=svrf_text(get(f,"kind"));
        if (equals(k,"SOURCE")) { if (source) return; source=f; }
        else if (equals(k,"LAYOUT")) { if (layout) return; layout=f; }
        else if (equals(k,"CELL LIST") || equals(k,"NO CELL LIST")) { if (scope) return; scope=f; }
        else if (equals(k,"COMPUTATION")) { if (program) return; program=1; }
        else if (equals(k,"STRING")) { if (string) return; string=1; }
    }
    Str prop=atom_name(get(source,"value"));
    if (program==!!source || (!program && (!prop.size || !layout))) return;
    V *site=get(scope,"value"); Str list=upper(c->d,atom_name(site));
    if (scope && !list.size) return;
    Query q={.config=c,.r=r};
    if (scope) {
        q.missing_list=1; q.list=lvs_list_paths(lists,list);
        int missing=level(q);
        if (missing) result_config_note(c->d,site,"semantic.trace_property.cell_list","No matching LVS CELL LIST",certain && missing==2);
        q.missing_list=0;
    }
    Str family=upper(c->d,type); if (primitive(family)) type=family;
    Key sig={program ? PROGRAM : string ? STRINGS : NUMERIC,family,list,upper(c->d,subtype),upper(c->d,prop),
             upper(c->d,atom_name(get(source,"parameter")))};
    q.type=type; q.subtype=subtype; q.groups[0]=group(c,sig,0);
    int duplicate=level(q);
    if (duplicate) result_config_note(c->d,program ? selector : source,"semantic.trace_property.duplicate_rule",
                                      "Repeated TRACE PROPERTY comparison in the same scope",certain && duplicate==2);
    record(c,sig,type,subtype,r,certain);
    if (!c->has_programs) return;
    Key local={.mode=program ? BUILTIN_LOCAL : PROGRAM_LOCAL,.type=family,.list=list};
    Key any={.mode=program ? BUILTIN_ANY : PROGRAM_ANY,.type=family};
    q.subtype=empty;
    if (scope) {
        q.groups[0]=group(c,local,0); Key generic=local; generic.list=empty; q.groups[1]=group(c,generic,0);
    } else q.groups[0]=group(c,any,0);
    int mixed=level(q);
    if (mixed) result_config_note(c->d,selector,"semantic.trace_property.mixed_program",
                                   "Programmed and built-in comparisons for this device have overlapping scopes",certain && mixed==2);
    local.mode=program ? PROGRAM_LOCAL : BUILTIN_LOCAL; any.mode=program ? PROGRAM_ANY : BUILTIN_ANY;
    record(c,local,type,empty,r,certain); record(c,any,type,empty,r,certain);
}
