#include "layer_fields.h"
#include "typed_directives.h"

enum { FIN_LAYERS=1, EQUIVALENT_LAYERS };

int pex_fin_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str key=svrf_text(svrf_at(words,1));
    if (equals(key,"FIN")) return FIN_LAYERS;
    return equals(key,"ELAYER") ? EQUIVALENT_LAYERS : 0;
}

void parse_pex_fin(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (!layer_field_boundary(p,i,1)) {
        add(p->d,args,layer_field_operand(p,i,kind==EQUIVALENT_LAYERS && !svrf_count(args)));
        i=nonl(p,p->i);
    }
    if (kind==EQUIVALENT_LAYERS && svrf_count(args) && svrf_count(args)<3)
        layer_field_issue(p,i,"Expected at least two layers after the ELAYER tag");
    p->window=outer;
}

void validate_pex_fin(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) {
        const char *message=kind==FIN_LAYERS ? "Expected an argument for PEX FIN" : "Expected an argument for PEX ELAYER";
        diagnostic(d,"semantic.directive.missing_argument",lit(message),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_NumberLiteral)) {
            if (!in_layer_range(svrf_text(svrf_field(arg,"value"))))
                diagnostic(d,"semantic.pex.layer_number",lit("Original layer number must be an integer from 0 to 1048575"),
                           SVRF_ERROR,svrf_node_span(arg));
        } else if (!svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name")).size) {
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),SVRF_ERROR,svrf_node_span(arg));
        }
    }
}

typedef struct {
    PPIndex *guards;
    PPProviders maps;
} Config;

static void collect_map(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    Config *c=ctx;
    if (is_node(n,N_Directive) && pex_layer_map_head(n))
        pp_remember(c->guards,certain ? &c->maps.certain : &c->maps.possible,region);
}

static void check_group(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_fin_head(n)!=EQUIVALENT_LAYERS || !svrf_count(get(n,"arguments"))) return;
    Config *c=ctx;
    int level=pp_coverage(c->guards,c->maps.certain,region);
    if (level || pp_reachable(c->maps.possible,region))
        result_config_note(d,n,"semantic.pex.elayer_conflict","PEX ELAYER conflicts with PEX MAP",certain && level==2);
}

void check_pex_fin(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Config config={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_map,&config);
    if (config.maps.certain || config.maps.possible)
        pp_visit_configuration(d,statements,guards,root,check_group,&config);
}
