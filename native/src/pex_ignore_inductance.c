#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

static const char *const flags[]={"GLOBAL",NULL};

int pex_ignore_inductance_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"IGNORE") &&
           equals(svrf_text(svrf_at(words,2)),"INDUCTANCE");
}

static size_t layer_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        /* A dangling qualifier cannot borrow the next statement's name. */
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           field_starts_statement(p,i);
}

static int boundary(const Parser *p,size_t i,int required) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    if (!part(p,i)) return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    size_t end=layer_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) || statement_head(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    /* A required layer can be followed by a complete prefix operation. */
    if (required && tag!=T_NUM) {
        size_t op=name_end(p,i),left=nonl(p,op+1),right=measure_atom_end(p,left);
        if (field_starts_statement(p,op) && !statement_head(p,left) && right<p->limit && can_expr(p,right) &&
            !field_definition(p,right) && !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=layer_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *read_layer(Parser *p,size_t i) {
    Doc *d=p->d;
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || measure_key(p,i,flags))
        issue(p,i,"Expected a layer name in PEX IGNORE INDUCTANCE");
    size_t end=layer_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified layer name");
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated layer name");
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) issue(p,j,"Quote wildcard layer names");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str source=pack(p,i,end,0,0,0),name=pack(p,i,end,0,1,1);
    V *value=equal(name,source) ? strv(d,name) : spelled_str(d,name,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_ignore_inductance(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,flags) && !boundary(p,i,0)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,"GLOBAL",list(p->d),i));
        i=nonl(p,p->i);
    }
    if (boundary(p,i,1)) issue(p,i,"Expected a layer name in PEX IGNORE INDUCTANCE");
    do {
        add(p->d,args,read_layer(p,i));
        i=nonl(p,p->i);
    } while (!boundary(p,i,0));
    p->window=outer;
}

void validate_pex_ignore_inductance(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption) && !cell_list_value(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

typedef struct Mapping {
    struct Mapping *next;
    Str name;
    PPProviders providers;
} Mapping;

typedef struct {
    PPIndex *guards;
    PPProviders elayer,lefdef;
    Mapping **buckets;
    size_t capacity;
} Config;

static PPProviders *mapping(Doc *d,Config *c,Str name,int create) {
    if (!c->buckets) {
        if (!create) return NULL;
        c->buckets=alloc_array(d,c->capacity,sizeof(*c->buckets));
        memset(c->buckets,0,c->capacity*sizeof(*c->buckets));
    }
    name=upper(d,name);
    Mapping **slot=c->buckets+str_hash(name)%c->capacity;
    for (Mapping *m=*slot;m;m=m->next)
        if (equal(m->name,name)) return &m->providers;
    if (!create) return NULL;
    Mapping *m=alloc_mem(d,sizeof(*m));
    *m=(Mapping){.next=*slot,.name=name};
    *slot=m;
    return &m->providers;
}

static void remember(Config *c,PPProviders *paths,PPRegion *region,int certain) {
    pp_remember(c->guards,certain ? &paths->certain : &paths->possible,region);
}

static int level(Config *c,PPProviders *paths,PPRegion *region) {
    if (!paths) return 0;
    int known=pp_coverage(c->guards,paths->certain,region);
    return known ? known : pp_reachable(paths->possible,region);
}

static int keyword(const V *v,const char *key) {
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted && equals(svrf_text(v),key);
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    Config *c=ctx;
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    size_t count=svrf_count(words);
    if (pex_layer_map_head(n)) {
        /* Only physical names participate, not SHORT, the model or a selector. */
        size_t first=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
        for (size_t i=first;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i);
            if (!is_node(arg,N_PercGroup))
                remember(c,mapping(d,c,cell_list_value(arg),1),region,certain);
        }
    } else if (count==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
               equals(svrf_text(svrf_at(words,1)),"ELAYER") && svrf_count(args)) {
        remember(c,&c->elayer,region,certain);
    } else if (equals(svrf_text(svrf_at(words,0)),"LAYOUT") && count>=2 && count+svrf_count(args)==3) {
        Str system=svrf_text(svrf_at(words,1));
        if ((equals(system,"SYSTEM") || equals(system,"SYSTEM2")) &&
            keyword(count==3 ? svrf_at(words,2) : svrf_at(args,0),"LEFDEF"))
            remember(c,&c->lefdef,region,certain);
    }
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pex_ignore_inductance_head(n)) return;
    Config *c=ctx;
    int conflict=level(c,&c->elayer,region);
    if (conflict) result_config_note(d,n,"semantic.pex.elayer_conflict",
        "PEX IGNORE INDUCTANCE conflicts with PEX ELAYER",certain && conflict==2);
    conflict=level(c,&c->lefdef,region);
    if (conflict) result_config_note(d,n,"semantic.pex.lefdef_conflict",
        "PEX IGNORE INDUCTANCE conflicts with LEFDEF input",certain && conflict==2);
    V *args=get(n,"arguments");
    if (!is_node(svrf_at(args,0),N_GeometryOption)) return;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        Str name=cell_list_value(arg);
        if (!name.size) continue;
        int mapped=level(c,mapping(d,c,name,0),region);
        if (mapped<2) result_config_note(d,arg,"semantic.pex.required_mapping",
            "GLOBAL requires a physical layer in PEX MAP",certain && !mapped);
    }
}

void check_pex_ignore_inductance(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Config config={.guards=guards,.capacity=svrf_count(statements)+64};
    pp_visit_configuration(d,statements,guards,root,collect,&config);
    pp_visit_configuration(d,statements,guards,root,check,&config);
}
