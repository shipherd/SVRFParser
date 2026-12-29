#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { CAP_BASE=1, CAP_VIANAME };
enum { K_ALL=1, K_GLOBAL, K_INTRINSIC, K_FRINGE, K_PLATE, K_NEARBODY, K_COUPLING, K_DEVICE,
       K_SUBSTRATE, K_ENDCAP, K_CFINTRINSIC, K_VIA, K_VIANAME, K_CELL, K_CELL_LIST };
static const char *const keys[]={
    "ALL","GLOBAL","INTRINSIC","FRINGE","PLATE","NEARBODY","COUPLING","DEVICE",
    "SUBSTRATE","ENDCAP","CFINTRINSIC","VIA","VIANAME","CELL","CELL_LIST",NULL
};
enum { MIXED, LAYERS, PAIR, MARKER, DEVICE_SCOPE, VIA_NAMES };

int pex_ign_capacitance_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"IGNORE") ||
        !equals(svrf_text(svrf_at(words,2)),"CAPACITANCE")) return 0;
    if (count==3) return CAP_BASE;
    return equals(svrf_text(svrf_at(words,3)),"VIANAME") ? CAP_VIANAME : 0;
}

static int infix_at(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i,int required) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    if (!infix_at(p,i)) return 0;
    /* A required name can precede a complete prefix operation on the same row. */
    if (required) {
        size_t op=name_end(p,i),right=measure_atom_end(p,nonl(p,op+1));
        if (field_starts_statement(p,op) && right<p->limit && can_expr(p,right) &&
            !field_definition(p,right) && !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int flag(Parser *p,V *args,int first,int last) {
    size_t i=nonl(p,p->i);
    int k=measure_key(p,i,keys);
    if (k<first || k>last || infix_at(p,i)) return 0;
    p->i=i+1;
    add(p->d,args,measure_option(p,keys[k-1],list(p->d),i));
    return k;
}

static int effect_prefix(Parser *p,V *args) {
    int effect=flag(p,args,K_ALL,K_DEVICE);
    if (effect==K_GLOBAL) {
        int intrinsic=flag(p,args,K_INTRINSIC,K_INTRINSIC);
        if (!flag(p,args,K_ALL,K_ALL))
            issue(p,nonl(p,p->i),lit("Expected ALL after GLOBAL or GLOBAL INTRINSIC"));
        if (intrinsic) return MIXED;
    }
    if (effect==K_ALL || effect==K_GLOBAL) {
        flag(p,args,K_SUBSTRATE,K_SUBSTRATE);
        return MIXED;
    }
    if (effect==K_INTRINSIC) {
        if (flag(p,args,K_ALL,K_ALL)) return MIXED;
        if (!flag(p,args,K_FRINGE,K_PLATE))
            issue(p,nonl(p,p->i),lit("Expected ALL, FRINGE or PLATE after INTRINSIC"));
        flag(p,args,K_GLOBAL,K_GLOBAL);
        return LAYERS;
    }
    if (!effect) issue(p,nonl(p,p->i),lit("Expected a capacitance effect"));
    flag(p,args,K_GLOBAL,K_GLOBAL);
    if (effect==K_FRINGE || effect==K_PLATE) return PAIR;
    if (effect==K_COUPLING || effect==K_DEVICE) flag(p,args,K_INTRINSIC,K_INTRINSIC);
    if (effect==K_DEVICE) {
        int endcap=flag(p,args,K_ENDCAP,K_ENDCAP);
        int cf=flag(p,args,K_CFINTRINSIC,K_CFINTRINSIC);
        return endcap || cf ? MARKER : DEVICE_SCOPE;
    }
    return MIXED;
}

static V *read_name(Parser *p,int cell,int required) {
    size_t i=nonl(p,p->i),end=i+1;
    int named=i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR);
    /* Definition lookahead can otherwise attach the next row to a broken qualifier. */
    if (named) {
        while (at(p,end,":") || at(p,end,"::")) {
            if (!part(p,end+1)) issue(p,end,lit("Expected a qualified name"));
            end+=2;
        }
    }
    if (boundary(p,i,required)) return NULL;
    if (!named || measure_key(p,i,keys))
        issue(p,i,lit("Expected a name in PEX IGNORE CAPACITANCE"));
    Doc *d=p->d;
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    if (cell) {
        size_t compact=compact_field_end(p,i,0);
        if (compact>end) p->i=compact;
        return measure_item(p,cell==K_CELL ? N_TraceName : N_LayerRef,"name",strv(d,pack(p,i,p->i,0,0,0)),i);
    }
    Str raw=pack(p,i,end,0,0,0),id=pack(p,i,end,0,1,1);
    V *value=equal(id,raw) ? strv(d,id) : spelled_str(d,id,raw,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_ign_capacitance(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int mode=VIA_NAMES;
    if (kind==CAP_BASE) {
        /* DEVICE also starts a standalone statement outside the effect position. */
        static const char *const layer[]={"LAYER",NULL};
        if (boundary(p,i,0) && !(measure_key(p,i,keys)==K_DEVICE && !measure_key(p,i+1,layer) && !infix_at(p,i))) {
            p->window=outer;
            return;
        }
        mode=effect_prefix(p,args);
    }
    size_t first=svrf_count(args),minimum=(mode==PAIR || mode==MARKER || mode==DEVICE_SCOPE) ? 2 : 1;
    for (;;) {
        i=nonl(p,p->i);
        int k=measure_key(p,i,keys);
        if (mode==MIXED && k==K_VIA && !infix_at(p,i)) {
            p->i=i+1;
            V *pair=list(d);
            for (int j=0;j<2;j++) {
                V *item=read_name(p,0,1);
                if (!item) issue(p,nonl(p,p->i),lit("Expected a layer name"));
                add(d,pair,item);
            }
            add(d,args,measure_option(p,"VIA",pair,i));
        } else if (mode==DEVICE_SCOPE && (k==K_CELL || k==K_CELL_LIST) && !infix_at(p,i)) {
            if (svrf_count(args)==first) issue(p,i,lit("Expected a device layer before the cell scope"));
            p->i=i+1;
            V *names=list(d),*item;
            while ((item=read_name(p,k,!svrf_count(names)))!=NULL) add(d,names,item);
            if (!svrf_count(names)) issue(p,nonl(p,p->i),join(d,lit("Expected a name after "),lit(keys[k-1])));
            add(d,args,measure_option(p,keys[k-1],names,i));
            break;
        } else {
            V *item=read_name(p,0,svrf_count(args)-first<minimum);
            if (!item) {
                if (svrf_count(args) && svrf_count(args)-first<minimum)
                    issue(p,i,lit("Missing layer in PEX IGNORE CAPACITANCE"));
                break;
            }
            add(d,args,item);
        }
    }
    p->window=outer;
}

static Str text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

static int option_is(const V *arg,const char *key) {
    return is_node(arg,N_GeometryOption) && equals(svrf_text(svrf_field(arg,"kind")),key);
}

static void fields(Doc *d,V *args,V *refs,void (*list_use)(void *,V *),void *ctx) {
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (option_is(arg,"CELL_LIST")) {
            V *items=get(arg,"arguments");
            if (list_use) {
                for (size_t j=0;j<svrf_count(items);j++) list_use(ctx,(V *)svrf_at(items,j));
            }
        } else if (is_node(arg,N_GeometryOption)) {
            if (!refs || option_is(arg,"VIA")) fields(d,get(arg,"arguments"),refs,list_use,ctx);
        } else if (refs) {
            add(d,refs,arg);
        } else if (!text(arg).size) {
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_node_span(arg));
        }
    }
}

V *pex_ign_capacitance_layers(Doc *d,V *n,void (*list_use)(void *,V *),void *ctx) {
    V *refs=list(d);
    fields(d,get(n,"arguments"),refs,list_use,ctx);
    return refs;
}

void validate_pex_ign_capacitance(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        const char *message=kind==CAP_BASE ? "Expected an argument for PEX IGNORE CAPACITANCE" :
                                            "Expected an argument for PEX IGNORE CAPACITANCE VIANAME";
        diagnostic(d,"semantic.directive.missing_argument",lit(message),SVRF_ERROR,svrf_node_span(n));
    } else fields(d,args,NULL,NULL,NULL);
}

typedef struct Mapping {
    struct Mapping *next;
    Str layer;
    PPPath *paths;
} Mapping;

typedef struct {
    PPIndex *guards;
    Mapping **buckets;
    size_t capacity;
    PPProviders elayers;
} Providers;

static Mapping *mapping(Doc *d,Providers *providers,Str layer) {
    layer=upper(d,layer);
    Mapping **slot=providers->buckets+str_hash(layer)%providers->capacity;
    for (Mapping *e=*slot;e;e=e->next)
        if (equal(e->layer,layer)) return e;
    Mapping *e=alloc_mem(d,sizeof(*e));
    *e=(Mapping){.next=*slot,.layer=layer};
    *slot=e;
    return e;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    Providers *providers=ctx;
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    if (pex_layer_map_head(n)) {
        /* Skip SHORT, the calibrated name and the optional per-layer selectors. */
        size_t first=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
        for (size_t i=first;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i);
            if (!is_node(arg,N_PercGroup))
                pp_remember(providers->guards,&mapping(d,providers,text(arg))->paths,region);
        }
    } else if (svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
               equals(svrf_text(svrf_at(words,1)),"ELAYER") && svrf_count(args)) {
        PPProviders *paths=&providers->elayers;
        pp_remember(providers->guards,certain ? &paths->certain : &paths->possible,region);
    }
}

static void check_mapping(Doc *d,Providers *providers,const V *arg,PPRegion *region,int certain) {
    Str layer=text(arg);
    if (!layer.size) return;
    int level=pp_coverage(providers->guards,mapping(d,providers,layer)->paths,region);
    if (level<2)
        diagnostic(d,"semantic.pex.required_mapping",lit("Expected a physical layer in PEX MAP"),
                   d->options.strict || (certain && !level) ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(arg));
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_ign_capacitance_head(n)!=CAP_BASE) return;
    const V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (!count) return;
    Providers *providers=ctx;
    int level=pp_coverage(providers->guards,providers->elayers.certain,region);
    if (level || pp_reachable(providers->elayers.possible,region))
        diagnostic(d,"semantic.pex.elayer_conflict",lit("PEX IGNORE CAPACITANCE conflicts with PEX ELAYER"),
                   d->options.strict || (certain && level==2) ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(n));
    /* A device marker is not a mapping target. */
    if (option_is(svrf_at(args,0),"DEVICE")) count--;
    int global=0;
    for (size_t i=0;i<count;i++) {
        const V *arg=svrf_at(args,i);
        if (option_is(arg,"GLOBAL")) global=1;
        else if (global && option_is(arg,"VIA")) {
            const V *pair=svrf_field(arg,"arguments");
            for (size_t j=0;j<svrf_count(pair);j++) check_mapping(d,providers,svrf_at(pair,j),region,certain);
        } else if (global && !is_node(arg,N_GeometryOption)) check_mapping(d,providers,arg,region,certain);
    }
}

void check_pex_ign_capacitance(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Providers providers={.guards=guards,.capacity=svrf_count(statements)+64};
    providers.buckets=alloc_array(d,providers.capacity,sizeof(*providers.buckets));
    memset(providers.buckets,0,providers.capacity*sizeof(*providers.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&providers);
    pp_visit_configuration(d,statements,guards,root,check,&providers);
}
