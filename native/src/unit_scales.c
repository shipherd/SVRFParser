#include "layer_fields.h"
#include "typed_directives.h"

enum { U_CAP=1, U_LENGTH, U_IND, U_RES, U_COUNT };
static const char *const factors[U_COUNT][12]={
    [U_CAP]={"AF","FF","PF","NF","UF","MF","F","KF","MEGF","GF","TF",NULL},
    [U_LENGTH]={"U","MIL","MM","CM","INCH","M",NULL},
    [U_IND]={"AH","FH","PH","NH","UH","MH","H","KH","MEGH","GH","TH",NULL},
    [U_RES]={"AOHM","FOHM","POHM","NOHM","UOHM","MOHM","OHM","KOHM","MEGOHM","GOHM","TOHM",NULL}
};
static const char *const expected="Expected a unit factor or numeric literal";

int unit_scales_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"UNIT")) return 0;
    Str key=svrf_text(svrf_at(words,1));
    if (equals(key,"CAPACITANCE")) return U_CAP;
    if (equals(key,"LENGTH")) return U_LENGTH;
    if (equals(key,"INDUCTANCE")) return U_IND;
    return equals(key,"RESISTANCE") ? U_RES : 0;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static V *scale(Parser *p,size_t i,int kind) {
    if (part(p,i)) {
        size_t end=layer_field_end(p,i);
        if (qualifier(p,end)) layer_field_issue(p,end,"Incomplete qualified name");
    }
    int key=measure_key(p,i,factors[kind]);
    if (key) {
        p->i=i+1;
        return measure_option(p,factors[kind][key-1],list(p->d),i);
    }
    size_t j=at(p,i,"-") || at(p,i,"+") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || qualifier(p,j+1)) layer_field_issue(p,i,expected);
    return layer_field_signed(p,i,expected);
}

void parse_unit_scales(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=nonl(p,p->i);
    if (!layer_field_boundary(p,i,1)) {
        add(p->d,get(n,"arguments"),scale(p,i,kind));
        i=nonl(p,p->i);
        if (!layer_field_boundary(p,i,0)) layer_field_issue(p,i,"Unexpected field after unit scale");
    }
    p->window=outer;
}

static int inductance_scale(V *arg,double x) {
    if (x!=1e-18 && x!=1e-15 && x!=1e-12 && x!=1e-9 && x!=1e-6 && x!=1e-3 && x!=1)
        return 0;
    /* Every permitted scale is a power of ten. A rounded neighbour can
       match x but cannot have exactly one significant digit equal to 1. */
    Str raw=svrf_text(get(arg,"value"));
    int one=0;
    for (size_t i=0;i<raw.size && raw.data[i]!='e' && raw.data[i]!='E';i++) {
        char c=raw.data[i];
        if (c<'1' || c>'9') continue;
        if (one || c!='1') return 0;
        one=1;
    }
    return one;
}

void validate_unit_scales(Doc *d,V *n,int kind) {
    V *arg=(V *)svrf_at(get(n,"arguments"),0);
    if (!arg) {
        diagnostic(d,"semantic.directive.missing_argument",lit(expected),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (!is_node(arg,N_NumberLiteral)) return;
    double x;
    if (!known_scalar(d,arg,&x) || x<=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive unit scale"),
                   SVRF_ERROR,svrf_node_span(arg));
    else if (kind==U_IND && !inductance_scale(arg,x))
        diagnostic(d,"semantic.directive.invalid_value",lit("Unsupported numeric inductance scale"),
                   SVRF_ERROR,svrf_node_span(arg));
}

typedef struct { PPIndex *guards; PPPath *seen[U_COUNT]; } Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !svrf_count(get(n,"arguments"))) return;
    int kind=unit_scales_head(n);
    if (!kind || kind==U_IND) return;
    Settings *settings=ctx;
    PPPath **owners=&settings->seen[kind];
    int level=pp_coverage(settings->guards,*owners,region);
    if (level) result_config_note(d,n,"semantic.unit_scales.duplicate",
                                  "Repeated unit scale for the same quantity",level==2);
    pp_remember(settings->guards,owners,region);
}

void check_unit_scales(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
