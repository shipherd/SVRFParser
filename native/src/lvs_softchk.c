#include "connectivity.h"
#include "layer_fields.h"
#include "typed_directives.h"

enum { SOFTCHK=1, MAXIMUM_RESULTS };
static const char *const selectors[]={"LOWER","CONTACT","UPPER",NULL};
static const char *const all_key[]={"ALL",NULL};

int lvs_softchk_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"LVS") || !equals(svrf_text(svrf_at(words,1)),"SOFTCHK"))
        return 0;
    if (svrf_count(words)==2) return SOFTCHK;
    if (svrf_count(words)==4 && equals(svrf_text(svrf_at(words,2)),"MAXIMUM") &&
        equals(svrf_text(svrf_at(words,3)),"RESULTS")) return MAXIMUM_RESULTS;
    return 0;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static void option(Parser *p,V *args,const char *const choices[]) {
    size_t i=nonl(p,p->i);
    int key=measure_key(p,i,choices);
    if (key && !layer_field_boundary(p,i,1)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,choices[key-1],list(p->d),i));
    }
}

void parse_lvs_softchk(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=nonl(p,p->i);
    if (kind==MAXIMUM_RESULTS) {
        /* Protect the following command from a trailing qualifier. */
        if (part(p,i)) {
            size_t end=layer_field_end(p,i);
            if (qualifier(p,end)) layer_field_issue(p,end,"Incomplete qualified name");
        }
        p->window=outer;
        parse_lvs_limits(p,n,kind,command);
        return;
    }
    if (!layer_field_boundary(p,i,1)) {
        V *args=get(n,"arguments");
        p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
        add(p->d,args,layer_field_signed(p,i,"Expected an original layer number"));
        option(p,args,selectors);
        option(p,args,all_key);
        i=nonl(p,p->i);
        if (!layer_field_boundary(p,i,0)) layer_field_issue(p,i,"Unexpected field in LVS SOFTCHK");
    }
    p->window=outer;
}

static int above_maximum(V *value,double x) {
    if (x!=0x1p64) return x>0x1p64;
    while (is_node(value,N_UnaryOp)) {
        Str op=svrf_text(get(value,"op"));
        if (!equals(op,"+") && !equals(op,"-")) return 0;
        value=get(value,"operand");
    }
    if (!is_node(value,N_NumberLiteral)) return 0;
    /* An integer rounding to 2^64 has exactly 20 decimal digits. Compare
       significant digits, with any missing zeros implied
       by the exponent. The scalar evaluator already handled the sign. */
    static const char maximum[]="18446744073709551616";
    Str raw=svrf_text(get(value,"value"));
    size_t digits=0;
    for (size_t i=0;i<raw.size && digits<sizeof(maximum)-1;i++) {
        char c=raw.data[i];
        if (c=='e' || c=='E') break;
        if (c=='.' || c=='-' || c=='+' || (!digits && c=='0')) continue;
        if (c!=maximum[digits]) return c>maximum[digits];
        digits++;
    }
    return 0;
}

static void check_limit(Doc *d,V *value,ScalarLookup resolve,void *ctx) {
    double x;
    if (checked_finite_scalar(d,value,&x,resolve,ctx) &&
        (x<1 || !is_integer(x) || !integral_operand(d,value,resolve,ctx) || above_maximum(value,x)))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected an integer from 1 to 2^64"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_lvs_softchk(Doc *d,V *n,int kind) {
    V *site=(V *)svrf_at(get(n,"arguments"),0);
    if (!site)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an LVS SOFTCHK argument"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (kind==MAXIMUM_RESULTS) {
        if (is_node(site,N_NumberLiteral)) check_limit(d,site,NULL,NULL);
    } else if (is_node(site,N_NumberLiteral) && original_layer_number(d,site)<0)
        diagnostic(d,"semantic.lvs_softchk.layer_number",lit("Original layer number must be an integer from 0 to 1048575"),
                   SVRF_ERROR,svrf_node_span(site));
    else if (is_node(site,N_StringLiteral) && !svrf_text(get(site,"value")).size)
        diagnostic(d,"semantic.lvs_softchk.name",lit("Expected a nonempty layer name"),SVRF_ERROR,svrf_node_span(site));
}

void validate_lvs_softchk_scalars(Doc *d,V *n,ScalarLookup resolve,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value || is_node(value,N_GeometryOption)) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_limit(d,value,resolve,ctx);
}

typedef struct Use {
    struct Use *next;
    V *site,*key;
    PPRegion *region;
} Use;

typedef struct {
    PPIndex *guards;
    PPPath *seen,*opaque;
    Use *uses;
    ConnectLayers *layers;
} Checks;

static void collect(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(node,N_Directive) || !svrf_count(get(node,"arguments"))) return;
    Checks *c=ctx;
    int kind=lvs_softchk_head(node);
    if (kind==MAXIMUM_RESULTS) {
        int level=pp_coverage(c->guards,c->seen,region);
        if (level) result_config_note(d,node,"semantic.lvs_softchk.duplicate_maximum",
                                      "Repeated LVS SOFTCHK MAXIMUM RESULTS",level==2);
        pp_remember(c->guards,&c->seen,region);
    } else if (kind==SOFTCHK) {
        V *site=(V *)svrf_at(get(node,"arguments"),0),*key=connect_layers_input_key(d,site);
        if (!key) return;
        Use *use=alloc_mem(d,sizeof(*use));
        *use=(Use){c->uses,site,key,region};
        c->uses=use;
    }
}

static void definitions(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    (void)d;
    Checks *c=ctx;
    if (!certain || is_node(node,N_Include) || is_node(node,N_MacroCall) || is_node(node,N_ErrorNode) ||
        is_node(node,N_EncryptedBlock) || is_node(node,N_TvfScript))
        pp_remember(c->guards,&c->opaque,region);
    else if (is_node(node,N_LayerDef)) connect_layers_alias(c->layers,node,region);
    else if (is_node(node,N_LayerAssignment)) connect_layers_copy(c->layers,node,region);
}

static void lowers(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(node,N_Connect) || !svrf_boolean(get(node,"soft"))) return;
    Checks *c=ctx;
    V *layers=get(node,"layers");
    size_t count=svrf_count(layers);
    if (count<2 || count>33 || (get(node,"via_layer") ? svrf_boolean(get(node,"abut_also")) : count!=2)) {
        pp_remember(c->guards,&c->opaque,region);
        return;
    }
    /* Only lower operands donate to this query, never the contact or upper. */
    for (size_t i=1;i<count;i++)
        connect_layers_input(c->layers,svrf_at(layers,i),region,0,1);
}

void check_lvs_softchk(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Checks c={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (!c.uses) return;
    c.layers=connect_layers_new(d,guards);
    pp_visit_configuration(d,statements,guards,root,definitions,&c);
    connect_layers_project(c.layers);
    pp_visit_configuration(d,statements,guards,root,lowers,&c);
    for (Use *u=c.uses;u;u=u->next) connect_layers_input(c.layers,u->key,u->region,1,0);
    connect_layers_prepare(c.layers,c.opaque,1);
    for (Use *u=c.uses;u;u=u->next) {
        int level=connect_layers_upper(c.layers,u->key,u->region);
        if (level<2) result_config_note(d,u->site,
            level ? "semantic.lvs_softchk.conditional" : "semantic.lvs_softchk.not_lower",
            level ? "Not an SCONNECT lower layer on every branch" : "Expected an SCONNECT lower layer",!level);
    }
}
