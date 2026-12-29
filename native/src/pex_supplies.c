#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { GROUND=1, POWER, GROUND_LAYER };
static const char *const modes[]={"LAYOUT","SOURCE",NULL};
static const char *const stray[]={"STRAY",NULL};
static const char *const expected_net="Expected a supply net name";
static const char *const expected_layer="Expected a ground layer name";

int pex_supplies_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=2 && count!=3) || !equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    const V *arg=svrf_at(svrf_field(n,"arguments"),0);
    if (arg && svrf_typeof(arg)!=SVRF_NODE) return 0;
    Str second=svrf_text(svrf_at(words,1));
    if (count==2) return equals(second,"GROUND") ? GROUND : equals(second,"POWER") ? POWER : 0;
    return equals(second,"GROUND") && equals(svrf_text(svrf_at(words,2)),"LAYER") ? GROUND_LAYER : 0;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static size_t supply_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while (end<p->limit) {
        const Token *prev=&p->t[end-1],*token=&p->t[end];
        if (qualifier(p,end)) {
            if ((!part(p,end+1) && !at(p,end+1,"?")) ||
                (prev->b.byte==token->a.byte && token->b.byte!=p->t[end+1].a.byte)) break;
            end+=2;
        } else {
            /* The lexer may include the first '?' in an identifier. */
            if (prev->b.byte!=token->a.byte || prev->tag==T_STR) break;
            Str word=raw(p,end-1);
            if (!at(p,end,"?") && !((token->tag==T_ID || token->tag==T_NUM) &&
                                    word.size && word.data[word.size-1]=='?')) break;
            end++;
        }
    }
    return end;
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !qualifier(p,i+1) && field_starts_statement(p,i);
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t left=nonl(p,op+1);
    if (statement_head(p,left)) return 0;
    size_t right=measure_atom_end(p,left);
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end,"BY") && !qualifier(p,end+1) && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    if (qualifier(p,i+1) && qualifier(p,supply_end(p,i))) return 0;
    if (field_definition(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    if (measure_key(p,i,modes)) {
        size_t end=i;
        /* A complete LAYOUT or SOURCE command takes precedence over a mode. */
        return (manual_at(p,i,&end) && !qualifier(p,end) && !field_definition(p,end-1)) || next_layer_infix(&view);
    }
    if (statement_head(p,i)) return 1;
    return next_layer_infix(&view) && !prefix_operation(p,name_end(p,i));
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end) || at(p,end,"?")) end=supply_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *supply_name(Parser *p,size_t i,int layers) {
    if (layers) {
        if ((p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || measure_key(p,i,stray)) issue(p,i,expected_layer);
    } else if ((!part(p,i) && !at(p,i,"?")) || measure_key(p,i,modes)) issue(p,i,expected_net);
    size_t end=supply_end(p,i);
    if (qualifier(p,end)) issue(p,end,"Incomplete qualified name");
    for (size_t j=i;j<end;j++) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated name");
        if (layers && p->t[j].tag!=T_STR && memchr(word.data,'?',word.size)) issue(p,j,"Quote wildcard layer names");
    }
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str source=pack(p,i,end,0,0,0);
    if (!layers) return measure_item(p,N_TraceName,"name",strv(d,source),i);
    Str id=pack(p,i,end,0,1,1);
    V *value=equal(id,source) ? strv(d,id) : spelled_str(d,id,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_supplies(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    /* A longer dictionary match can end inside LAYER::net. */
    if (kind==GROUND_LAYER && (qualifier(p,p->i) || field_definition(p,p->i-1))) {
        ((List *)get(n,"keywords"))->n--;
        kind=GROUND;
        p->i--;
    }
    p->window.claimed=p->i;
    int layers=kind==GROUND_LAYER;
    if (layers) p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    const char *const *choices=layers ? stray : modes;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int option=measure_key(p,i,choices);
    if (option && !boundary(p,i)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,choices[option-1],list(p->d),i));
        i=nonl(p,p->i);
    }
    if (boundary(p,i)) issue(p,i,layers ? expected_layer : expected_net);
    do {
        add(p->d,args,supply_name(p,i,layers));
        i=nonl(p,p->i);
    } while (!boundary(p,i));
    p->window=outer;
}

static Str text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

void validate_pex_supplies(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption) && !text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

typedef struct Capacitor {
    struct Capacitor *next;
    Str name;
    PPPath *owners;
} Capacitor;

typedef struct {
    PPIndex *guards;
    PPPath *paths,*primaries;
    Capacitor **buckets;
    size_t capacity;
} Configuration;

static PPPath **owners(Doc *d,Configuration *c,const V *arg) {
    Str name=upper(d,text(arg));
    Capacitor **slot=c->buckets+str_hash(name)%c->capacity;
    for (Capacitor *entry=*slot;entry;entry=entry->next)
        if (equal(entry->name,name)) return &entry->owners;
    Capacitor *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Capacitor){.name=name,.next=*slot};
    *slot=entry;
    return &entry->owners;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    if (svrf_count(words)!=2 || !svrf_count(args)) return;
    Configuration *c=ctx;
    if (equals(svrf_text(svrf_at(words,0)),"SOURCE")) {
        Str second=svrf_text(svrf_at(words,1));
        const V *first=svrf_at(args,0);
        if (equals(second,"PATH") && svrf_text(first).size) pp_remember(c->guards,&c->paths,region);
        if (equals(second,"PRIMARY") && (is_node(first,N_StringLiteral) || is_node(first,N_TraceName)) &&
            text(first).size) pp_remember(c->guards,&c->primaries,region);
    } else if (certain && capacitance_head(n)) {
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i);
            if (is_node(arg,N_GeometryOption)) {
                const V *shields=svrf_field(arg,"arguments");
                for (size_t j=0;j<svrf_count(shields);j++)
                    pp_remember(c->guards,owners(d,c,svrf_at(shields,j)),region);
            } else pp_remember(c->guards,owners(d,c,arg),region);
        }
    }
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    int kind=pex_supplies_head(n);
    if (!kind) return;
    Configuration *c=ctx;
    V *args=get(n,"arguments"),*first=(V *)svrf_at(args,0);
    if (kind!=GROUND_LAYER) {
        if (!is_node(first,N_GeometryOption) || !equals(svrf_text(get(first,"kind")),"SOURCE")) return;
        int paths=pp_coverage(c->guards,c->paths,region),primaries=pp_coverage(c->guards,c->primaries,region);
        if (paths<2 || primaries<2)
            result_config_note(d,first,"semantic.pex.supply_source","SOURCE requires SOURCE PATH and SOURCE PRIMARY",
                               certain && (!paths || !primaries));
        return;
    }
    for (size_t i=is_node(first,N_GeometryOption);i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (!text(arg).size) continue;
        int level=pp_coverage(c->guards,*owners(d,c,arg),region);
        if (level) result_config_note(d,arg,"semantic.pex.ground_capacitance",
                                      "Ground layer used in a capacitance rule",certain && level==2);
    }
}

void check_pex_supplies(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.guards=guards,.capacity=svrf_count(statements)+64};
    c.buckets=alloc_array(d,c.capacity,sizeof(*c.buckets));
    memset(c.buckets,0,c.capacity*sizeof(*c.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    pp_visit_configuration(d,statements,guards,root,check,&c);
}
