#include "layer_fields.h"
#include "typed_directives.h"

static const char *const short_key[]={"SHORT",NULL};
static const char *const photonic_key[]={"PHOTONIC",NULL};

int pex_layer_map_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"MAP");
}

static int statement_at(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    size_t next=nonl(p,i+1);
    if (at(p,next,":") || at(p,next,"::")) return 0;
    /* MASK can name a layer or marker unless it starts MASK SVDB DIRECTORY. */
    if (at(p,i,"MASK")) return manual_at(p,i,&next)!=NULL;
    return field_starts_statement(p,i);
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || statement_at(p,end);
    }
    return 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    /* Count operands after the full operation head, e.g. INSIDE EDGE. */
    size_t after=op+1;
    if (!manual_at(p,op,&after) && !field_starts_statement(p,op)) return 0;
    size_t left=nonl(p,after);
    if (statement_at(p,left)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit) return 0;
    if (at(p,op,"AND")) {
        static const char *const modes[]={"CONNECTED","LVSCAREFUL",NULL};
        if (has(p,nonl(p,right),F_COMPARISON_SYMBOLS)) return 1;
        if (measure_key(p,right,modes)) return 0;
    }
    return can_expr(p,right) && !statement_at(p,right);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    size_t op;
    if (part(p,i)) {
        op=layer_field_end(p,i);
        if (at(p,op,":") || at(p,op,"::")) return 0;
        if (statement_at(p,i)) return 1;
    } else if (at(p,i,"(")) op=measure_atom_end(p,i);
    else return p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}");
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    if (postfix(p,op)) return 1;
    if (at(p,i,"(")) {
        if (!has(p,op,F_INFIX_BP) || at(p,op,"BY")) return 0;
        /* Only a single selector can stay with the map before a prefix operation. */
        size_t item=nonl(p,i+1);
        if (!part(p,item) || nonl(p,layer_field_end(p,item))!=op-1) return 1;
    } else if (!infix_at(p,i)) return 0;
    return !prefix_operation(p,op);
}

static void issue(Parser *p,size_t i,const char *message,size_t group) {
    /* Do not resume at an operation or assignment inside a rejected selector. */
    size_t end=group==SIZE_MAX ? SIZE_MAX : measure_atom_end(p,group);
    end=end==SIZE_MAX ? i : nonl(p,end);
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=layer_field_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *map_name(Parser *p,size_t i,int physical,size_t group) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) ||
        measure_key(p,i,short_key) || boundary(p,i))
        issue(p,i,"Expected a name in PEX MAP",group);
    return layer_field_operand(p,i,!physical);
}

static V *selector(Parser *p,size_t start) {
    Doc *d=p->d;
    size_t i=nonl(p,start+1);
    V *items=list(d);
    if (measure_key(p,i,photonic_key) && !infix_at(p,i)) {
        p->i=i+1;
        add(d,items,measure_option(p,"PHOTONIC",list(d),i));
    } else if (i<p->limit && p->t[i].tag==T_NUM && layer_digits(raw(p,i)).size && !boundary(p,i)) {
        p->i=i+1;
        add(d,items,measure_item(p,N_NumberLiteral,"value",numv(d,layer_digits(raw(p,i))),i));
    } else {
        add(d,items,map_name(p,i,0,start));
    }
    i=nonl(p,p->i);
    if (!at(p,i,")")) issue(p,i,"Expected ')' after PEX MAP selector",start);
    p->i=i+1;
    return measure_item(p,N_PercGroup,"items",items,start);
}

void parse_pex_layer_map(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,short_key) && !infix_at(p,i)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,"SHORT",list(p->d),i));
        i=nonl(p,p->i);
    }
    add(p->d,args,map_name(p,i,0,SIZE_MAX));
    i=nonl(p,p->i);
    do {
        add(p->d,args,map_name(p,i,1,SIZE_MAX));
        i=nonl(p,p->i);
        if (at(p,i,"(") && !boundary(p,i)) {
            add(p->d,args,selector(p,i));
            i=nonl(p,p->i);
        }
    } while (!boundary(p,i));
    p->window=outer;
}

static Str text(const V *field) {
    return svrf_text(svrf_field(field,is_node(field,N_StringLiteral) ? "value" : "name"));
}

void validate_pex_layer_map(Doc *d,V *n,int kind) {
    (void)kind;
    /* Physical names may be supplied by an external LVS database. */
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_PercGroup)) arg=svrf_at(svrf_field(arg,"items"),0);
        if (!is_node(arg,N_GeometryOption) && !is_node(arg,N_NumberLiteral) && !text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name in PEX MAP"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

typedef struct Mapping {
    struct Mapping *next;
    Str layer,marker,model;
    int numbered;
    PPPath *regions;
} Mapping;

typedef struct {
    PPIndex *guards;
    Mapping **buckets;
    size_t capacity;
} Mappings;

static void check_map(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_layer_map_head(n)) return;
    Mappings *maps=ctx;
    const V *args=get(n,"arguments");
    size_t i=is_node(svrf_at(args,0),N_GeometryOption) ? 1 : 0;
    Str model=upper(d,text(svrf_at(args,i++)));
    while (model.size && i<svrf_count(args)) {
        const V *site=svrf_at(args,i++);
        Str layer=upper(d,text(site)),marker=lit("");
        int numbered=0;
        const V *group=svrf_at(args,i);
        if (is_node(group,N_PercGroup)) {
            const V *item=svrf_at(svrf_field(group,"items"),0);
            i++;
            /* PHOTONIC is a modifier, not a distinct physical layer marker. */
            if (!is_node(item,N_GeometryOption)) {
                numbered=is_node(item,N_NumberLiteral);
                marker=numbered ? svrf_text(svrf_field(item,"value")) : upper(d,text(item));
                if (!marker.size) continue;
            }
        }
        if (!layer.size) continue;
        Mapping **slot=maps->buckets+(str_hash(layer)^str_hash(marker))%maps->capacity;
        Mapping *owner=NULL;
        int conflict=0;
        for (Mapping *m=*slot;m;m=m->next) {
            if (numbered!=m->numbered || !equal(layer,m->layer) || !equal(marker,m->marker)) continue;
            if (equal(model,m->model)) owner=m;
            else if (pp_reachable(m->regions,region)) conflict=1;
        }
        if (conflict)
            diagnostic(d,"semantic.pex.map_conflict",lit("Physical layer maps to different calibrated names"),
                       SVRF_ERROR,svrf_node_span(site));
        if (!owner) {
            owner=alloc_mem(d,sizeof(*owner));
            *owner=(Mapping){.next=*slot,.layer=layer,.marker=marker,.model=model,.numbered=numbered};
            *slot=owner;
        }
        pp_remember(maps->guards,&owner->regions,region);
    }
}

void check_pex_layer_map(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Mappings maps={.guards=guards,.capacity=svrf_count(statements)+64};
    maps.buckets=alloc_array(d,maps.capacity,sizeof(*maps.buckets));
    memset(maps.buckets,0,maps.capacity*sizeof(*maps.buckets));
    pp_visit_configuration(d,statements,guards,root,check_map,&maps);
}
