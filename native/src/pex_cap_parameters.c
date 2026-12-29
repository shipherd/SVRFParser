#include "directive_scalars.h"
#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { PARAMETERS=1, FRINGE };
enum { MAX_WIDTH=1, MAX_SPACING, ALIGNMENT };
static const char *const keys[]={"MAXWIDTH","MAXSPACING","THICKNESS_ALIGN",NULL};
static const char *const sides[]={"BOTTOM","TOP",NULL};

int pex_cap_parameters_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str second=svrf_text(svrf_at(words,1)),third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(second,"CAPACITANCE") && equals(third,"PARAMETERS"))
        return PARAMETERS;
    if (svrf_count(words)==4 && equals(second,"GATE") && equals(third,"FRINGE") &&
        equals(svrf_text(svrf_at(words,3)),"SINGLE")) return FRINGE;
    return 0;
}

/* Count inputs after the full operator, not just NOT or INSIDE. */
static int prefix_operation(const Parser *p,size_t op,size_t left) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    size_t end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i,int layer) {
    if (!part(p,i) && !at(p,i,"(")) return scalar_boundary(p,i,0);
    size_t end;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
        field_starts_statement(p,i) && !(layer && at(p,i,"MASK") && !manual_at(p,i,&end)))) return 1;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    static const char *const by[]={"BY",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if ((has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
    if (at(p,op,"BY") || !(has(p,op,F_INFIX_BP) || at(p,op,"NOT") || at(p,op,"WITH") || at(p,op,"NET"))) return 0;
    const ExprHead *h=expression_head(p,op,&end);
    if ((h && h->kind==H_PRIMARY) || (!h && at(p,op,"WITH"))) return 0;
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return rectangle_postfix(p,end);
    if (h) arg=nonl(p,end);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"NOT ANGLE"))) return has(p,arg,F_COMPARISON_SYMBOLS);
    return !prefix_operation(p,op,arg);
}

static void issue(Parser *p,size_t i,const char *message) {
    if (at(p,i,"[") && closing_bracket(p,i)>=p->limit) {
        p->i=i;
        reject_bracket_field(p,lit("A capacitance field"));
    }
    /* Use the same operand ownership for rejected fields as for valid ones. */
    size_t end=i;
    while (end<p->limit) {
        int name=part(p,end);
        size_t next=name ? layer_field_end(p,end) : end+1;
        if (name && (at(p,next,":") || at(p,next,"::"))) next++;
        else if (boundary(p,end,0)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) next=close+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) next=stop;
        }
        end=nonl(p,next);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static void check_qualifier(Parser *p,size_t i) {
    /* A broken qualifier must not absorb the next definition. */
    if (part(p,i)) {
        size_t end=layer_field_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name");
        for (size_t j=i;j<end;j+=2) {
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated name");
            if (p->t[j].tag==T_ID && memchr(raw(p,j).data,'?',raw(p,j).size))
                issue(p,j,"Quote wildcard names");
        }
    }
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    check_qualifier(p,i);
    return i;
}

static int reserved(const Parser *p,size_t i) {
    /* directive_scalar calls this on the live parser, including on arithmetic RHSs. */
    check_qualifier((Parser *)p,i);
    if (at(p,i,"$")) return scalar_reserved(p,i);
    if (i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,0))
        issue((Parser *)p,nonl(p,p->i),"Expected a numeric capacitance limit");
    return 0;
}

static V *scalar_field(Parser *p,const char *key) {
    size_t i=peek_field(p);
    if (at(p,i,"[") || (i<p->limit && p->t[i].tag==T_STR)) issue(p,i,"Expected a numeric capacitance limit");
    return directive_scalar(p,i,key,"a numeric value",reserved);
}

static void parameters(Parser *p,V *args) {
    int previous=0;
    size_t i=peek_field(p);
    while (!boundary(p,i,0)) {
        int key=measure_key(p,i,keys);
        if (!key) issue(p,i,"Unexpected field in PEX CAPACITANCE PARAMETERS");
        if (key<=previous) issue(p,i,"Repeated or out-of-order capacitance parameter");
        if (key==ALIGNMENT && !previous) issue(p,i,"Expected MAXWIDTH or MAXSPACING");
        previous=key;
        p->i=i+1;
        V *values=list(p->d);
        if (key==ALIGNMENT) {
            size_t j=peek_field(p);
            int side=measure_key(p,j,sides);
            if (boundary(p,j,1) || !side) issue(p,j,"Expected BOTTOM or TOP after THICKNESS_ALIGN");
            p->i=j+1;
            add(p->d,values,measure_option(p,sides[side-1],list(p->d),j));
        } else add(p->d,values,scalar_field(p,keys[key-1]));
        add(p->d,args,measure_option(p,keys[key-1],values,i));
        i=peek_field(p);
    }
    if (!previous) issue(p,i,"Expected MAXWIDTH or MAXSPACING");
}

void parse_pex_cap_parameters(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    while (!boundary(p,i,1)) {
        if ((p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || (kind==PARAMETERS && measure_key(p,i,keys)))
            issue(p,i,kind==PARAMETERS ? "Expected a calibrated layer name" : "Expected a seed layer name");
        add(p->d,args,layer_field_operand(p,i,kind==PARAMETERS));
        if (kind==PARAMETERS) {
            parameters(p,args);
            break;
        }
        i=peek_field(p);
    }
    p->window=outer;
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

static void check_limit(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && x<=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive capacitance limit"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_cap_parameters(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a layer name"),SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) {
            V *value=(V *)svrf_at(svrf_field(arg,"arguments"),0);
            if (is_node(value,N_NumberLiteral)) check_limit(d,value,NULL,NULL);
        } else if (!name_text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

void validate_pex_cap_parameters_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=svrf_field(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(svrf_field(svrf_at(args,i),"arguments"),0);
        if (!value || is_node(value,N_GeometryOption)) continue;
        visit(ctx,value);
        if (!is_node(value,N_NumberLiteral)) check_limit(d,value,lookup,ctx);
    }
}

enum { SEED, MAPPED, CONNECTED, OWNER, ROLES };
typedef struct Entry {
    struct Entry *next;
    Str name;
    PPPath *paths[ROLES];
} Entry;
typedef struct {
    PPIndex *guards;
    Entry **buckets;
    size_t capacity;
    int fringe;
} Config;

static Entry *entry(Doc *d,Config *c,Str name) {
    name=upper(d,name);
    Entry **slot=&c->buckets[str_hash(name)%c->capacity];
    for (Entry *e=*slot;e;e=e->next)
        if (equal(e->name,name)) return e;
    Entry *e=alloc_mem(d,sizeof(*e));
    *e=(Entry){.next=*slot,.name=name};
    *slot=e;
    return e;
}

static void remember(Doc *d,Config *c,Str name,int role,PPRegion *region) {
    if (name.size) pp_remember(c->guards,&entry(d,c,name)->paths[role],region);
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Config *c=ctx;
    if (is_node(n,N_Device)) {
        remember(d,c,svrf_text(get(n,"seed_layer")),SEED,region);
    } else if (is_node(n,N_Connect) && !svrf_boolean(get(n,"soft"))) {
        const V *layers=get(n,"layers");
        for (size_t i=0;i<svrf_count(layers);i++)
            remember(d,c,svrf_text(svrf_at(layers,i)),CONNECTED,region);
        remember(d,c,svrf_text(get(n,"via_layer")),CONNECTED,region);
    } else if (is_node(n,N_Directive)) {
        V *args=get(n,"arguments");
        if (!svrf_count(args)) return;
        int kind=pex_cap_parameters_head(n);
        if (kind==FRINGE) c->fringe=1;
        else if (kind==PARAMETERS && certain) {
            V *target=(V *)svrf_at(args,0);
            Str name=name_text(target);
            if (!name.size) return;
            PPPath **owners=&entry(d,c,name)->paths[OWNER];
            int level=pp_coverage(c->guards,*owners,region);
            if (level) result_config_note(d,target,"semantic.pex.duplicate_cap_parameters",
                                          "Repeated limits for a calibrated layer",level==2);
            pp_remember(c->guards,owners,region);
        } else if (pex_layer_map_head(n)) {
            /* Ignore SHORT, the calibrated target and physical layer selectors. */
            size_t first=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
            for (size_t i=first;i<svrf_count(args);i++) {
                const V *arg=svrf_at(args,i);
                if (!is_node(arg,N_PercGroup)) remember(d,c,name_text(arg),MAPPED,region);
            }
        }
    }
}

static void check_seeds(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_cap_parameters_head(n)!=FRINGE) return;
    static const char *const codes[]={
        "semantic.pex.device_seed","semantic.pex.required_mapping","semantic.pex.lvs_layer"
    };
    static const char *const messages[]={
        "Expected a DEVICE seed layer","Expected a physical layer in PEX MAP","Expected a conductor or via used by CONNECT"
    };
    Config *c=ctx;
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        Str name=name_text(arg);
        if (!name.size) continue;
        Entry *e=entry(d,c,name);
        for (int role=SEED;role<=CONNECTED;role++) {
            int level=pp_coverage(c->guards,e->paths[role],region);
            if (level<2) result_config_note(d,arg,codes[role],messages[role],certain && !level);
        }
    }
}

void check_pex_cap_parameters(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Config c={.guards=guards,.capacity=svrf_count(statements)+64};
    c.buckets=alloc_array(d,c.capacity,sizeof(*c.buckets));
    memset(c.buckets,0,c.capacity*sizeof(*c.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (c.fringe) pp_visit_configuration(d,statements,guards,root,check_seeds,&c);
}
