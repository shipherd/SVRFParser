#include "rdb_layout_check.h"
#include <ctype.h>

/* FILE, TOP, PREFIX and APPEND are independent accumulated defaults. */
enum { HIERARCHY, PREFIX, APPEND, FILE_NAME, MAXIMUM_VALUE, AUTOREF, METACELL, SUBCELL, MAPPING };
static const struct { const char *code,*message; } issues[]={
    {"semantic.rdb.layout_hierarchy","Layout operations writing the same file must specify the same hierarchy option"},
    {"semantic.rdb.layout_prefix","Layout operations writing the same file must use the same prefix"},
    {"semantic.rdb.layout_append","Layout operations writing the same file must use the same suffix"},
    {NULL,NULL},
    {"semantic.rdb.layout_maximum","Layout operations writing the same file must use the same maximum"},
    {"semantic.rdb.layout_autoref","AUTOREF prefixes differ for the same layout file"},
    {"semantic.rdb.layout_metacell","All operations writing the same layout file must agree on METACELL use"},
    {"semantic.rdb.layout_subcell","The same input layer cannot be written to different subcells of one file"},
    {"semantic.rdb.layout_mapping","Repeated layer number and datatype for the same input layer and subcell"}
};
typedef struct Value { struct Value *next; PPRegion *owner; Str value; } Value;
typedef struct Entry { struct Entry *next; Str key; uint64_t hash; Value *values; } Entry;
struct RdbDefaults { Value *ordinary,*layout[2][4]; };
struct RdbLayouts { Entry **slots; size_t used,capacity; };
typedef struct Conflict {
    struct Conflict *next;
    int kind;
    V *site;
    PPRegion *region;
    PPPath *paths;
} Conflict;
typedef struct {
    Doc *d;
    DefCheck *ctx;
    PPIndex *guards;
    PPRegion *query;
    RdbLayouts *state;
    RdbDefaults *settings;
    V *dest,*rows,*options[METACELL+1];
    Conflict *conflicts;
} Output;
static V *item(V *v,size_t i) { return (V *)svrf_at(v,i); }
static Str text(V *v,const char *key) { return svrf_text(get(v,key)); }
static Str head(V *v) { return svrf_text(item(get(v,"keywords"),0)); }
static V *arg(V *v) { return item(get(v,"arguments"),0); }
static const char unknown[]="";
static Str literal(DefCheck *ctx,Str s) {
    if (!s.data || memchr(s.data,'$',s.size) || def_variable(ctx,s)) return (Str){unknown,0};
    return s;
}
static RdbLayouts *layouts(Doc *d,RdbLayouts **state) {
    if (!*state) { *state=alloc_mem(d,sizeof(**state)); **state=(RdbLayouts){0}; }
    return *state;
}
static void remember(Doc *d,Value **list,PPRegion *owner,Str value) {
    Value *v=alloc_mem(d,sizeof(*v));
    *v=(Value){*list,owner,value}; *list=v;
}
static int pipe_name(Str s) {
    size_t i=0;
    while (i<s.size && isspace((unsigned char)s.data[i])) i++;
    for (const char *t="PIPE";*t;t++,i++)
        if (i>=s.size || toupper((unsigned char)s.data[i])!=*t) return 0;
    return i==s.size || isspace((unsigned char)s.data[i]);
}
void rdb_defaults(DefCheck *ctx,Doc *d,RdbDefaults **state,V *args,PPRegion *region) {
    Str fmt=svrf_text(item(args,1));
    if (!region || !equals(svrf_text(item(args,0)),"RDB")) return;
    /* A lexical child inherits the old snapshot. Preprocessor arms write
       to the same scope and retain the guards on their assignments. */
    RdbDefaults *next=alloc_mem(d,sizeof(*next));
    *next=*state ? **state : (RdbDefaults){0};
    *state=next;
    if (!equals(fmt,"GDS") && !equals(fmt,"OASIS")) {
        int target,state_code=defaults_file_change(args,&target);
        if (state_code) {
            if (!region->parent) next->ordinary=NULL;
            Str setting=state_code==RDB_FILE ? lit("FILE") : state_code==RDB_NULL ? lit("NULL") : (Str){0};
            remember(d,&next->ordinary,region,setting);
        }
        return;
    }
    Value **fields=next->layout[equals(fmt,"OASIS")];
    for (size_t i=2;i<svrf_count(args);i++) {
        Str key=svrf_text(item(args,i)),value=key;
        if (equals(key,"FILLONLY")) continue;
        int kind=equals(key,"FILE") ? FILE_NAME : equals(key,"PREFIX") ? PREFIX : equals(key,"APPEND") ? APPEND : HIERARCHY;
        if (kind!=HIERARCHY) {
            V *field=item(args,++i);
            value=svrf_typeof(field)==SVRF_STRING ? literal(ctx,svrf_text(field)) : (Str){unknown,0};
            if (kind==FILE_NAME && pipe_name(value)) value=(Str){unknown,0};
        }
        if (!region->parent) fields[kind]=NULL;
        remember(d,&fields[kind],region,value);
    }
}

/* Partition only on defaults that still affect this field, newest first. */
static Value *effective(Output *o,Value *history,PPRegion *query) {
    Value *result=NULL;
    PPPath *pending=NULL;
    pp_remember(o->guards,&pending,query);
    for (;history && pending;history=history->next) {
        PPPath *parts=pending;
        pending=NULL;
        while (parts) {
            PPRegion *part=parts->region,*owner=history->owner;
            parts=parts->next;
            if (!pp_compatible(owner,part)) { pp_remember(o->guards,&pending,part); continue; }
            while (!pp_guaranteed(owner,part)) {
                PPRegion *arms[2];
                pp_partition(o->guards,part,owner,arms);
                int side=pp_compatible(owner,arms[1]);
                pp_remember(o->guards,&pending,arms[!side]);
                part=arms[side];
            }
            remember(o->d,&result,part,history->value);
        }
    }
    for (;pending;pending=pending->next) remember(o->d,&result,pending->region,(Str){0});
    return result;
}
int rdb_file_state(Doc *d,RdbDefaults *state,int target,PPIndex *guards,PPRegion *query) {
    if (!query) return 0;
    if (!state) return RDB_NO_FILE;
    Value *history=target ? state->layout[target-1][FILE_NAME] : state->ordinary;
    Output o={.d=d,.guards=guards};
    int status=0;
    for (Value *v=effective(&o,history,query);v;v=v->next) {
        if (!v->value.data) status|=RDB_NO_FILE;
        else status|=!target && equals(v->value,"NULL") ? RDB_NULL : RDB_FILE;
    }
    return status;
}
static Entry *entry(Output *o,Str key) {
    RdbLayouts *s=o->state;
    if (s->used==s->capacity) {
        size_t cap=s->capacity ? doubled(o->d,s->capacity,sizeof(Entry *)) : 32;
        Entry **slots=alloc_array(o->d,cap,sizeof(*slots));
        memset(slots,0,cap*sizeof(*slots));
        for (size_t i=0;i<s->capacity;i++) for (Entry *e=s->slots[i];e;) {
            Entry *next=e->next; size_t b=(size_t)e->hash&(cap-1);
            e->next=slots[b]; slots[b]=e; e=next;
        }
        s->slots=slots; s->capacity=cap;
    }
    uint64_t hash=str_hash(key);
    size_t b=(size_t)hash&(s->capacity-1);
    for (Entry *e=s->slots[b];e;e=e->next) if (e->hash==hash && equal(e->key,key)) return e;
    Entry *e=alloc_mem(o->d,sizeof(*e));
    *e=(Entry){s->slots[b],key,hash,NULL}; s->slots[b]=e; s->used++;
    return e;
}
static void record(Output *o,Str path,PPRegion *owner,int kind,Str value,V *site,Str detail,PPRegion *query) {
    Str fields[]={path,lit(issues[kind].code),detail};
    Entry *e=entry(o,rdb_tuple(o->d,fields,3));
    int recorded=0;
    for (Value *v=e->values;v;v=v->next) {
        Str old=v->value;
        int same=old.data==value.data && old.size==value.size;
        if (old.data && value.data && old.data!=unknown && value.data!=unknown) same=equal(old,value);
        if (same && v->owner==owner) recorded=1;
        if (kind!=MAPPING && (same || (old.data && value.data && (old.data==unknown || value.data==unknown)))) continue;
        PPRegion *part=pp_intersect(o->guards,owner,v->owner);
        if (!part) continue;
        Conflict *c=o->conflicts;
        while (c && (c->kind!=kind || c->site!=site)) c=c->next;
        if (!c) {
            c=alloc_mem(o->d,sizeof(*c));
            *c=(Conflict){o->conflicts,kind,site,query,NULL}; o->conflicts=c;
        }
        pp_remember(o->guards,&c->paths,part);
    }
    if (!recorded) remember(o->d,&e->values,owner,value);
}

static Str number(Doc *d,V *v) {
    double x=0;
    if (v) numeric(d,v,&x);
    if (x==0) return lit("0");
    char *s=alloc_mem(d,32);
    snprintf(s,32,"%.17g",x);
    return lit(s);
}
static void mappings(Output *o,Str path,PPRegion *owner,Str suffix) {
    PPFieldFrame rows={NULL,o->rows,0,o->query},*stack=&rows;
    PPRegion *region;
    V *row;
    while ((row=pp_next_field(o->guards,&stack,&region))) {
        V *layer=get(row,"layer");
        if (!is_node(layer,N_LayerRef) && !is_node(layer,N_StringLiteral)) continue;
        PPRegion *part=pp_intersect(o->guards,owner,region);
        if (!part) continue;
        Str name=upper(o->d,text(layer,is_node(layer,N_LayerRef) ? "name" : "value"));
        if (name.size && memchr(name.data,'$',name.size)) continue;
        record(o,path,part,SUBCELL,suffix,row,name,region);
        Str key[]={name,suffix,number(o->d,get(row,"number")),number(o->d,get(row,"datatype"))};
        record(o,path,part,MAPPING,(Str){0},row,rdb_tuple(o->d,key,4),region);
    }
}
static void check_file(Output *o,Value **defaults,Str path,PPRegion *owner) {
    if (!path.size) return;
    for (int kind=HIERARCHY;kind<=APPEND;kind++) {
        V *clause=o->options[kind];
        if (clause) {
            Str value=kind==HIERARCHY ? head(clause) : literal(o->ctx,text(arg(clause),"value"));
            record(o,path,owner,kind,value,clause,(Str){0},o->query);
        } else {
            for (Value *v=effective(o,defaults[kind],owner);v;v=v->next)
                record(o,path,v->owner,kind,v->value,o->dest,(Str){0},o->query);
        }
    }
    V *limit=o->options[MAXIMUM_VALUE],*count=limit ? arg(limit) : NULL;
    if (!count || is_node(count,N_NumberLiteral))
        record(o,path,owner,MAXIMUM_VALUE,count ? number(o->d,count) : lit("ALL"),limit ? limit : o->dest,(Str){0},o->query);
    V *auto_ref=o->options[AUTOREF],*meta=o->options[METACELL];
    if (auto_ref) {
        Str value=arg(auto_ref) ? literal(o->ctx,text(arg(auto_ref),"value")) : lit("A");
        record(o,path,owner,AUTOREF,value,auto_ref,(Str){0},o->query);
    }
    record(o,path,owner,METACELL,lit(meta ? "YES" : "NO"),meta ? meta : o->dest,(Str){0},o->query);
    if (meta) {
        Str suffix=literal(o->ctx,text(arg(meta),"value"));
        if (suffix.data!=unknown) mappings(o,path,owner,suffix);
    }
}
static void destination(Output *o,V *dest,int oasis,PPRegion *owner) {
    if (!owner) return;
    Value *empty[4]={0};
    Value **defaults=o->settings ? o->settings->layout[oasis] : empty;
    if (equals(text(dest,"kind"),"FILE")) check_file(o,defaults,literal(o->ctx,text(dest,"value")),owner);
    else if (equals(text(dest,"kind"),"DEFAULT")) {
        for (Value *v=effective(o,defaults[FILE_NAME],owner);v;v=v->next)
            check_file(o,defaults,v->value,v->owner);
    }
}
void validate_rdb_layout(DefCheck *ctx,Doc *d,RdbLayouts **state,RdbDefaults *settings,V *node,PPIndex *guards,PPRegion *query) {
    if (!query) return;
    V *ms=get(node,"modifiers"),*dest=item(ms,0);
    Output o={d,ctx,guards,query,layouts(d,state),settings,dest,get(node,"operands"),{0},NULL};
    for (size_t i=1;i<svrf_count(ms);i++) {
        V *clause=item(ms,i);
        Str key=head(clause);
        if (equals(key,"PREFIX")) o.options[PREFIX]=clause;
        else if (equals(key,"APPEND")) o.options[APPEND]=clause;
        else if (equals(key,"MAXIMUM")) o.options[MAXIMUM_VALUE]=clause;
        else if (equals(key,"AUTOREF")) o.options[AUTOREF]=clause;
        else if (equals(key,"METACELL")) o.options[METACELL]=clause;
        else if (equals(key,"TOP") || equals(key,"USER") || equals(key,"USERMERGED") ||
                 equals(key,"PSEUDO") || equals(key,"COMBINE")) o.options[HIERARCHY]=clause;
    }
    if (is_node(dest,N_RdbLayoutChoice)) {
        V *selector=get(dest,"selector");
        for (int yes=1;yes>=0;yes--) {
            V *header=item(get(selector,yes ? "then_body" : "else_body"),0);
            destination(&o,get(header,"destination"),equals(text(header,"format"),"OASIS"),
                        pp_arm(guards,query,selector,yes));
        }
    } else destination(&o,dest,equals(text(node,"op"),"DFM RDB OASIS"),query);
    for (Conflict *c=o.conflicts;c;c=c->next) {
        int level=pp_coverage(guards,c->paths,c->region);
        diagnostic(d,issues[c->kind].code,lit(issues[c->kind].message),
                   level==2 || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(c->site));
    }
}
