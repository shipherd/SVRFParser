#include "layer_fields.h"
#include "typed_directives.h"

enum { HYPER=1, NETLIST };
enum { YES_MODE=1, NO_MODE, LAYOUT_MODE, SOURCE_MODE, ALL_OPTION, ANNOTATED_OPTION };
static const char *const options[]={"YES","NO","LAYOUT","SOURCE","ALL","ANNOTATED",NULL};
static const char *const expected[]={NULL,"Expected YES or NO","Expected LAYOUT or SOURCE"};

int extraction_modes_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    Str first=svrf_text(svrf_at(words,0)),second=svrf_text(svrf_at(words,1));
    if (svrf_count(words)==3 && equals(first,"DRC") && equals(second,"HYPER") &&
        equals(svrf_text(svrf_at(words,2)),"CONNECT")) return HYPER;
    return svrf_count(words)==2 && equals(first,"PERC") && equals(second,"NETLIST") ? NETLIST : 0;
}

static int boundary(const Parser *p,size_t i,int accept_mode) {
    if (!measure_key(p,i,options)) return layer_field_boundary(p,i,0);
    /* A complete LAYOUT or SOURCE command takes precedence over a mode. */
    size_t end=i;
    const ManualCommand *hit=accept_mode ? selector_command_at(p,i,&end) : manual_at(p,i,&end);
    if (hit && !at(p,end,":") && !at(p,end,"::") && !field_definition(p,end-1)) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    if (!field_starts_statement(p,i+1)) return 1;
    size_t right=measure_atom_end(p,nonl(p,i+2));
    return right>=p->limit || !can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t next=measure_atom_end(p,end);
            end=next==SIZE_MAX ? end+1 : next;
        } else if (part(p,end)) end=layer_field_end(p,end);
        else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t take_option(Parser *p,V *args,size_t i,int key) {
    p->i=i+1;
    add(p->d,args,measure_option(p,options[key-1],list(p->d),i));
    return nonl(p,p->i);
}

void parse_extraction_modes(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (!boundary(p,i,kind==NETLIST)) {
        int mode=measure_key(p,i,options);
        if (kind==HYPER ? mode!=YES_MODE && mode!=NO_MODE : mode!=LAYOUT_MODE && mode!=SOURCE_MODE)
            issue(p,i,lit(expected[kind]));
        i=take_option(p,args,i,mode);
        int suffix=mode==YES_MODE ? ALL_OPTION : mode==LAYOUT_MODE ? ANNOTATED_OPTION : 0;
        if (suffix && measure_key(p,i,options)==suffix && !boundary(p,i,0))
            i=take_option(p,args,i,suffix);
        if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected option after "),lit(command)));
    }
    p->window=outer;
}

void validate_extraction_modes(Doc *d,V *n,int kind) {
    if (!svrf_count(get(n,"arguments")))
        diagnostic(d,"semantic.directive.missing_argument",lit(expected[kind]),SVRF_ERROR,svrf_node_span(n));
}

typedef struct {
    PPIndex *guards;
    PPPath *seen[NETLIST+1],*opaque;
    PPProviders devices,properties;
    int annotated;
} Config;

static int declares_properties(V *n) {
    if (lvs_property_map_head(n)) return is_node(get(n,"property_block"),N_PropertyBlock);
    if (!perc_property_head(n)) return 0;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_TraceName) || is_node(arg,N_StringLiteral)) return 1;
    }
    return 0;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Config *c=ctx;
    if (is_node(n,N_Include) || is_node(n,N_MacroCall) || is_node(n,N_EncryptedBlock) ||
        is_node(n,N_TvfScript) || is_node(n,N_ErrorNode))
        pp_remember(c->guards,&c->opaque,region);
    if (!is_node(n,N_Directive) || !svrf_count(get(n,"arguments"))) return;
    int kind=extraction_modes_head(n);
    if (kind) {
        if (certain) {
            int level=pp_coverage(c->guards,c->seen[kind],region);
            if (level) result_config_note(d,n,"semantic.extraction_modes.duplicate",
                kind==HYPER ? "Repeated DRC HYPER CONNECT" : "Repeated PERC NETLIST",level==2);
            pp_remember(c->guards,&c->seen[kind],region);
        }
        if (kind==NETLIST && svrf_count(get(n,"arguments"))==2) c->annotated=1;
    } else {
        PPProviders *providers=device_layer_head(n)==DL_ANNOTATE ? &c->devices :
                               declares_properties(n) ? &c->properties : NULL;
        if (providers) pp_remember(c->guards,certain ? &providers->certain : &providers->possible,region);
    }
}

static void require_provider(Doc *d,Config *c,V *site,PPRegion *region,int certain,PPProviders providers,
                             const char *code,const char *message) {
    int level=pp_coverage(c->guards,providers.certain,region);
    if (level<2)
        result_config_note(d,site,code,message,certain && !level && !pp_reachable(providers.possible,region) &&
                           !pp_reachable(c->opaque,region));
}

static void check_annotation(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || extraction_modes_head(n)!=NETLIST) return;
    V *site=(V *)svrf_at(get(n,"arguments"),1);
    if (!site) return;
    Config *c=ctx;
    /* Neither the topology nor the LDL run mode follows from this statement. */
    require_provider(d,c,site,region,certain,c->devices,"semantic.perc.annotation_devices",
                     "ANNOTATED requires LVS ANNOTATE DEVICES");
    require_provider(d,c,site,region,certain,c->properties,"semantic.perc.annotation_properties",
                     "ANNOTATED requires PERC PROPERTY or LVS PROPERTY INITIALIZE");
}

void check_extraction_modes(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Config c={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (c.annotated) pp_visit_configuration(d,statements,guards,root,check_annotation,&c);
}
