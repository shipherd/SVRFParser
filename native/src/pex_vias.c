#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { MAP_REQUIRED=1, REPLACE_VIANAME, DEF_MAP, REPLACE };
static const char *const inside[]={"INSIDE",NULL};

int pex_vias_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=2 && count!=3) || !equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    if (count==2) return equals(svrf_text(svrf_at(words,1)),"REPLACE") ? REPLACE : 0;
    Str second=svrf_text(svrf_at(words,1)),third=svrf_text(svrf_at(words,2));
    if (equals(second,"MAP") && equals(third,"REQUIRED")) return MAP_REQUIRED;
    if (equals(second,"REPLACE") && equals(third,"VIANAME")) return REPLACE_VIANAME;
    if (equals(second,"DEF") && equals(third,"MAP")) return DEF_MAP;
    return 0;
}

static int boundary(Parser *view,size_t i,int final_name) {
    view->i=i;
    if (at(view,i,"(")) {
        size_t end=measure_atom_end(view,i);
        return end<view->limit && has(view,end,F_INFIX_BP) && !at(view,end,"BY") &&
               !at(view,end+1,":") && !at(view,end+1,"::") && !field_definition(view,end);
    }
    /* Recover a misplaced flag with this row, but keep a following operation. */
    if (measure_key(view,i,inside)) {
        static const char *const suffix[]={"CELL","EDGE",NULL};
        return measure_key(view,nonl(view,i+1),suffix) || next_layer_infix(view);
    }
    if (i>=view->limit || view->t[i].tag==T_PP || view->t[i].tag==T_AT || at(view,i,"}") ||
        field_definition(view,i) || (view->t[i].tag==T_ID && !at(view,i+1,":") &&
        !at(view,i+1,"::") && field_starts_statement(view,i))) return 1;
    if (!next_layer_infix(view)) return 0;
    /* The final operand can be followed by a complete prefix operation. */
    if (final_name) {
        size_t op=name_end(view,i),right=measure_atom_end(view,nonl(view,op+1));
        if (field_starts_statement(view,op) && right<view->limit && can_expr(view,right) &&
            !field_definition(view,right) && !field_starts_statement(view,right)) return 0;
    }
    return 1;
}

static void bad_field(Parser *p,size_t i,const char *command) {
    Parser view;
    statement_lookahead(p,&view);
    /* Recovery must include a malformed continuation beyond the first unit. */
    p->window.ceiling=view.limit;
    size_t end=i;
    while (end<view.limit && view.t[end].tag!=T_NL && !boundary(&view,end,0)) {
        if (at(&view,end,"[")) {
            claim_token(p,&view,end);
            p->i=end;
            reject_bracket_field(p,join(p->d,lit("A layer name in "),lit(command)));
        }
        end++;
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,join(p->d,lit("Invalid layer name or field count in "),lit(command)));
}

static V *layer_name(Parser *p,const char *command,int external,int final_name) {
    Parser view;
    size_t i=field_peek(p,&view),end=i+1;
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR)) bad_field(p,i,command);
    /* Do not join a dangling qualifier to the next row's definition. */
    while (at(&view,end,":") || at(&view,end,"::")) {
        if (!part(&view,end+1)) bad_field(p,end,command);
        end+=2;
    }
    if (measure_key(&view,i,inside) || boundary(&view,i,final_name)) bad_field(p,i,command);
    claim_token(p,&view,end-1);
    p->i=end;
    Doc *d=p->d;
    if (view.t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str raw_name=pack(p,i,end,0,0,0);
    if (external) return measure_item(p,N_TraceName,"name",strv(d,raw_name),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,raw_name) ? strv(d,name) : spelled_str(d,name,raw_name,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_vias(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    Parser view;
    size_t i=field_peek(p,&view);
    if (kind==REPLACE && measure_key(&view,i,inside)) {
        static const char *const vianame[]={"VIANAME",NULL};
        claim_token(p,&view,i);
        p->i=i+1;
        add(p->d,args,measure_option(p,"INSIDE",list(p->d),i));
        i=field_peek(p,&view);
        if (measure_key(&view,i,vianame)) bad_field(p,i,command);
    }
    add(p->d,args,layer_name(p,command,kind==DEF_MAP,0));
    if (kind!=MAP_REQUIRED) add(p->d,args,layer_name(p,command,0,1));
    i=field_peek(p,&view);
    if (!boundary(&view,i,0)) bad_field(p,i,command);
}

static Str text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

void validate_pex_vias(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption) && !text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

/* Index providers separately from uses so a later declaration can satisfy
   a requirement, including declarations in complementary #IFDEF arms. */
enum { MAPPED, VIA, PHYSICAL, CONDUCTOR, CONNECTED, DEF_SOURCE, DEF_TARGET, ROLES };
typedef struct Entry {
    struct Entry *next;
    Str name;
    PPPath *paths[ROLES];
} Entry;
typedef struct {
    PPIndex *guards;
    Entry **buckets;
    size_t capacity;
    PPPath *ignored,*warnings;
    OutputNumber number;
    void *ctx;
} Layers;

static PPPath **paths(Doc *d,Layers *layers,Str name,int role) {
    if (role!=DEF_SOURCE) name=upper(d,name);
    Entry **slot=layers->buckets+str_hash(name)%layers->capacity;
    for (Entry *e=*slot;e;e=e->next)
        if (equal(e->name,name)) return &e->paths[role];
    Entry *e=alloc_mem(d,sizeof(*e));
    *e=(Entry){.next=*slot,.name=name};
    *slot=e;
    return &e->paths[role];
}

static void map_fields(Doc *d,Layers *layers,const V *args,PPRegion *region) {
    /* Optional SHORT and the calibrated name precede the physical layers. */
    size_t first=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
    for (size_t i=first;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_PercGroup))
            pp_remember(layers->guards,paths(d,layers,text(arg),MAPPED),region);
    }
}

static void connection(Doc *d,Layers *layers,Str name,int role,PPRegion *region) {
    pp_remember(layers->guards,paths(d,layers,name,role),region);
    pp_remember(layers->guards,paths(d,layers,name,CONNECTED),region);
    pp_remember(layers->guards,paths(d,layers,name,PHYSICAL),region);
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Layers *layers=ctx;
    if (is_node(n,N_Connect) && !svrf_boolean(get(n,"soft"))) {
        Str via=svrf_text(get(n,"via_layer"));
        if (via.size) connection(d,layers,via,VIA,region);
        const V *names=get(n,"layers");
        for (size_t i=0;i<svrf_count(names);i++)
            connection(d,layers,svrf_text(svrf_at(names,i)),CONDUCTOR,region);
    } else if (is_node(n,N_Directive)) {
        const V *words=get(n,"keywords"),*args=get(n,"arguments");
        if (pex_layer_map_head(n))
            map_fields(d,layers,args,region);
        else if (certain && pex_exception_head(n) && svrf_count(args)==2 &&
                 equals(upper(d,svrf_text(svrf_field(svrf_at(args,0),"name"))),"LVS_REQUIRED_MODEL_LAYER")) {
            double level;
            V *value=(V *)svrf_at(args,1);
            if (layers->number(layers->ctx,region,value,&level)==SCALAR_KNOWN) {
                if (level==0) pp_remember(layers->guards,&layers->ignored,region);
                if (level==1) pp_remember(layers->guards,&layers->warnings,region);
            }
        } else if (svrf_count(words)==4 && lvs_db_head(n)) {
            for (size_t i=0;i<svrf_count(args);i++)
                pp_remember(layers->guards,paths(d,layers,text(svrf_at(args,i)),PHYSICAL),region);
        }
    }
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    int kind=pex_vias_head(n);
    if (!kind || (kind==DEF_MAP && !certain)) return;
    Layers *layers=ctx;
    const V *args=get(n,"arguments");
    size_t first=is_node(svrf_at(args,0),N_GeometryOption) ? 1 : 0;
    for (size_t i=first;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        Str name=text(arg);
        if (!name.size) continue;
        if (kind==DEF_MAP) {
            PPPath **owners=paths(d,layers,name,i ? DEF_TARGET : DEF_SOURCE);
            if (pp_reachable(*owners,region))
                diagnostic(d,i ? "semantic.pex.duplicate_svrf_layer" : "semantic.pex.duplicate_def_layer",
                           lit("Layer already mapped by PEX DEF MAP"),SVRF_ERROR,svrf_node_span(arg));
            pp_remember(layers->guards,owners,region);
            continue;
        }
        static const char *const codes[]={
            "semantic.pex.required_mapping","semantic.pex.via_layer","semantic.pex.physical_layer",
            "semantic.pex.conductor_layer","semantic.pex.lvs_layer"
        };
        static const char *const messages[]={
            "Expected a physical layer in PEX MAP","Expected a via used by CONNECT BY",
            "Expected a CONNECT or LVS DB CONNECTIVITY LAYER input","Expected a CONNECT conductor for INSIDE",
            "Expected a conductor or via used by CONNECT"
        };
        int role=kind==MAP_REQUIRED ? MAPPED : i!=first ? PHYSICAL :
                 kind==REPLACE_VIANAME ? VIA : first ? CONDUCTOR : CONNECTED;
        PPPath *providers=*paths(d,layers,name,role);
        if (role==MAPPED)
            for (PPPath *p=layers->ignored;p;p=p->next) pp_remember(layers->guards,&providers,p->region);
        int level=pp_coverage(layers->guards,providers,region);
        if (!level && role==MAPPED && pp_reachable(layers->warnings,region)) level=1;
        if (level<2)
            diagnostic(d,codes[role],lit(messages[role]),level && !d->options.strict ? SVRF_WARNING : SVRF_ERROR,
                       svrf_node_span(arg));
    }
}

void check_pex_vias(Doc *d,V *statements,PPIndex *guards,PPRegion *root,OutputNumber number,void *ctx) {
    Layers layers={.guards=guards,.capacity=svrf_count(statements)+64,.number=number,.ctx=ctx};
    layers.buckets=alloc_array(d,layers.capacity,sizeof(*layers.buckets));
    memset(layers.buckets,0,layers.capacity*sizeof(*layers.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&layers);
    pp_visit_configuration(d,statements,guards,root,check,&layers);
}
