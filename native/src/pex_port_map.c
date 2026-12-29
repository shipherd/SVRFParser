#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

int pex_port_map_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"DEF") && equals(svrf_text(svrf_at(words,2)),"PORT") &&
           equals(svrf_text(svrf_at(words,3)),"MAP");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        /* A dangling qualifier must not claim a following definition. */
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           field_starts_statement(p,i);
}

static int boundary(const Parser *p,size_t i,int final_name) {
    static const char *const bounded[]={"AREA","LENGTH","PERIMETER","AND",NULL};
    static const char *const copy[]={"COPY",NULL};
    static const char *const selections[]={"NET","WITH",NULL};
    static const char *const modifiers[]={"CONNECTED","SINGULAR","ENDPOINT","LVSCAREFUL","BY",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (part(p,i)) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
        if (field_definition(p,i) || statement_head(p,i)) return 1;
    } else if (!at(p,i,"(")) return 0;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit) return 0;
    if (measure_key(p,op,bounded) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    if (measure_key(p,op,copy)) {
        size_t arg=nonl(p,op+1);
        return !can_expr(p,arg) || field_definition(p,arg);
    }
    if (at(p,i,"(") && p->t[op].tag==T_ID && has(p,op,F_INFIX_BP) && !at(p,op,"BY") &&
        !at(p,op+1,":") && !at(p,op+1,"::") && !field_definition(p,op)) return 1;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view) && !(measure_key(p,op,selections) && head && head->kind!=H_PRIMARY)) return 0;
    /* Count inputs after the entire operator, not just the first word of NOT INSIDE. */
    size_t left=nonl(p,head ? end : op+1);
    if (head && head->kind==H_WIDTH) return has(p,left,F_COMPARISON_SYMBOLS);
    if (!final_name || !field_starts_statement(p,op) || statement_head(p,left)) return 1;
    size_t right=measure_atom_end(p,left);
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 0;
    return right>=p->limit || measure_atom_end(p,right)==SIZE_MAX || field_definition(p,right) ||
           statement_head(p,right) || measure_key(p,right,modifiers);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *operand(Parser *p,int layer) {
    size_t i=nonl(p,p->i);
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || boundary(p,i,layer))
        issue(p,i,layer ? "Expected an SVRF layer name in PEX DEF PORT MAP" :
                          "Expected a DEF pin name in PEX DEF PORT MAP");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name in PEX DEF PORT MAP");
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated name in PEX DEF PORT MAP");
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str source=pack(p,i,end,0,0,0);
    if (!layer) return measure_item(p,N_TraceName,"name",strv(d,source),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,source) ? strv(d,name) : spelled_str(d,name,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_port_map(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    add(p->d,args,operand(p,0));
    add(p->d,args,operand(p,1));
    size_t i=nonl(p,p->i);
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field after PEX DEF PORT MAP");
    p->window=outer;
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

void validate_pex_port_map(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!name_text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",
                       lit(i ? "Expected a nonempty layer name" : "Expected a nonempty DEF pin name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

typedef struct Entry {
    struct Entry *next;
    Str name;
    PPPath *pins,*layers;
} Entry;

typedef struct {
    PPIndex *guards;
    Entry **buckets;
    size_t capacity;
} Mappings;

static Entry *mapping_entry(Doc *d,Mappings *m,Str name) {
    Entry **slot=m->buckets+str_hash(name)%m->capacity;
    for (Entry *e=*slot;e;e=e->next)
        if (equal(e->name,name)) return e;
    Entry *e=alloc_mem(d,sizeof(*e));
    *e=(Entry){.next=*slot,.name=name};
    *slot=e;
    return e;
}

static void check_mapping(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_port_map_head(n)) return;
    Mappings *m=ctx;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        Str name=name_text(arg);
        if (!name.size) continue;
        Entry *e=mapping_entry(d,m,i ? upper(d,name) : name);
        PPPath **owners=i ? &e->layers : &e->pins;
        if (pp_reachable(*owners,region))
            diagnostic(d,i ? "semantic.pex.duplicate_svrf_layer" : "semantic.pex.duplicate_def_pin",
                       lit("Name already mapped by PEX DEF PORT MAP"),SVRF_ERROR,svrf_node_span(arg));
        pp_remember(m->guards,owners,region);
    }
}

void check_pex_port_map(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Mappings m={.guards=guards,.capacity=svrf_count(statements)+64};
    m.buckets=alloc_array(d,m.capacity,sizeof(*m.buckets));
    memset(m.buckets,0,m.capacity*sizeof(*m.buckets));
    pp_visit_configuration(d,statements,guards,root,check_mapping,&m);
}
