#include "measurement_fields.h"
#include "typed_directives.h"

enum { IGNORE=1, IGNORE_DEVICE };
enum { STOP, GLOBAL, INDIE, EXCEPT, VIA, VIANAME, CELL, CELL_LIST, NAME };
static const char *const keys[]={"GLOBAL","INDIE","EXCEPT","VIA","VIANAME","CELL","CELL_LIST",NULL};

int pex_ign_resistance_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"IGNORE") ||
        !equals(svrf_text(svrf_at(words,2)),"RESISTANCE")) return 0;
    if (count==3) return IGNORE;
    return equals(svrf_text(svrf_at(words,3)),"DEVICE") ? IGNORE_DEVICE : 0;
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) {
        Tag tag=p->t[i].tag;
        return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    }
    /* A dangling qualifier cannot borrow a following definition. */
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int peek(const Parser *p) {
    size_t i=nonl(p,p->i);
    if (boundary(p,i)) return STOP;
    int key=measure_key(p,i,keys);
    return key ? key : NAME;
}

static V *read_name(Parser *p,int kind) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
        issue(p,i,lit("Expected a name in PEX IGNORE RESISTANCE"));
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified name"));
    if (kind==CELL && p->t[i].tag==T_ID) {
        size_t compact=compact_field_end(p,i,0);
        if (compact>end) end=compact;
    }
    for (size_t j=i;j<end;j++) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,lit("Unterminated name"));
        if (at(p,j,"*") || at(p,j,"?") || (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)))
            issue(p,j,lit("Quote wildcard names"));
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str source=pack(p,i,end,0,0,0);
    if (kind!=NAME)
        return measure_item(p,kind==CELL_LIST ? N_LayerRef : N_TraceName,"name",strv(d,source),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,source) ? strv(d,name) : spelled_str(d,name,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static void names(Parser *p,V *args,int kind) {
    size_t first=svrf_count(args);
    while (peek(p)==NAME) add(p->d,args,read_name(p,kind));
    if (svrf_count(args)==first)
        issue(p,nonl(p,p->i),kind==NAME ? lit("Expected a layer name") :
              join(p->d,lit("Expected a name after "),lit(keys[kind-1])));
}

static V *resistance_selector(Parser *p,int key) {
    size_t i=nonl(p,p->i);
    p->i=i+1;
    V *values=list(p->d);
    names(p,values,key);
    return measure_option(p,keys[key-1],values,i);
}

static V *via(Parser *p,int device) {
    size_t start=nonl(p,p->i);
    p->i=start+1;
    V *pair=list(p->d);
    for (int j=0;j<2;j++) {
        if (peek(p)!=NAME) issue(p,nonl(p,p->i),lit("Expected two layers after VIA"));
        add(p->d,pair,read_name(p,NAME));
    }
    if (!device && peek(p)==VIANAME) add(p->d,pair,resistance_selector(p,VIANAME));
    return measure_option(p,"VIA",pair,start);
}

void parse_pex_ign_resistance(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    int key=peek(p),device=kind==IGNORE_DEVICE;
    if (!device && (key==VIA || key==VIANAME)) {
        /* A standalone name filter may precede a pair or follow its filter. */
        while (key==VIA || key==VIANAME) {
            add(d,args,key==VIA ? via(p,0) : resistance_selector(p,key));
            key=peek(p);
        }
    } else {
        int flags[]={GLOBAL,device ? EXCEPT : INDIE};
        for (int j=0;j<2;j++) {
            if (key!=flags[j]) continue;
            size_t i=nonl(p,p->i);
            p->i=i+1;
            add(d,args,measure_option(p,keys[key-1],list(d),i));
            key=peek(p);
        }
        size_t first=svrf_count(args);
        names(p,args,NAME);
        key=peek(p);
        if (device) {
            int bare_pins=!first && svrf_count(args)>=2 && key!=VIA;
            while (key==VIA) {
                add(d,args,via(p,1));
                key=peek(p);
            }
            if (key==CELL || key==CELL_LIST) {
                add(d,args,resistance_selector(p,key));
                key=peek(p);
            } else if (!bare_pins) {
                issue(p,nonl(p,p->i),lit("Expected CELL, CELL_LIST or a device marker layer"));
            }
        }
    }
    if (key!=STOP) issue(p,nonl(p,p->i),join(d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_names(Doc *d,const V *args,int layer) {
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) {
            Str key=svrf_text(svrf_field(arg,"kind"));
            /* Scoped validation checks each CELL_LIST name and its declaration. */
            if (!equals(key,"CELL_LIST")) check_names(d,svrf_field(arg,"arguments"),equals(key,"VIA"));
        } else if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size) {
            diagnostic(d,"semantic.directive.invalid_value",
                       lit(layer ? "Expected a nonempty layer name" : "Expected a nonempty name"),
                       SVRF_ERROR,svrf_node_span(arg));
        }
    }
}

void validate_pex_ign_resistance(Doc *d,V *n,int kind) {
    (void)kind;
    check_names(d,get(n,"arguments"),1);
}

typedef struct Mapping {
    struct Mapping *next;
    Str name;
    PPPath *regions;
} Mapping;

typedef struct {
    PPIndex *guards;
    Mapping **buckets;
    size_t capacity;
} Mappings;

static PPPath **regions(Doc *d,Mappings *maps,Str name) {
    name=upper(d,name);
    Mapping **slot=maps->buckets+str_hash(name)%maps->capacity;
    for (Mapping *m=*slot;m;m=m->next)
        if (equal(m->name,name)) return &m->regions;
    Mapping *m=alloc_mem(d,sizeof(*m));
    *m=(Mapping){.next=*slot,.name=name};
    *slot=m;
    return &m->regions;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)certain;
    if (!is_node(n,N_Directive) || !pex_layer_map_head(n)) return;
    Mappings *maps=ctx;
    const V *args=get(n,"arguments");
    size_t first=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
    for (size_t i=first;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_PercGroup))
            pp_remember(maps->guards,regions(d,maps,cell_list_value(arg)),region);
    }
}

static void check_global(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pex_ign_resistance_head(n)) return;
    const V *args=get(n,"arguments");
    if (!equals(svrf_text(svrf_field(svrf_at(args,0),"kind")),"GLOBAL")) return;
    Mappings *maps=ctx;
    /* GLOBAL expands the physical layer list, not the endpoints of VIA pairs. */
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) continue;
        Str name=cell_list_value(arg);
        if (!name.size) continue;
        int level=pp_coverage(maps->guards,*regions(d,maps,name),region);
        if (level<2)
            diagnostic(d,"semantic.pex.required_mapping",lit("GLOBAL requires a physical layer in PEX MAP"),
                       d->options.strict || (certain && !level) ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(arg));
    }
}

void check_pex_ign_resistance(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Mappings maps={.guards=guards,.capacity=svrf_count(statements)+64};
    maps.buckets=alloc_array(d,maps.capacity,sizeof(*maps.buckets));
    memset(maps.buckets,0,maps.capacity*sizeof(*maps.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&maps);
    pp_visit_configuration(d,statements,guards,root,check_global,&maps);
}
