#include "typed_directives.h"
#include "measurement_fields.h"

static const char *const selectors[]={"NET","PROPERTY",NULL};
static const char *const clause[]={"CASE",NULL};
static const char *const switches[]={"YES","NO",NULL};
static const char *const net_ops[]={"AREA","INTERACT",NULL};

int layout_preserve_case_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"LAYOUT") &&
           equals(svrf_text(svrf_at(words,1)),"PRESERVE");
}

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,selectors) || measure_key(p,i,clause) || measure_key(p,i,switches) ||
           field_starts_statement(p,i);
}

static int net_operation(const Parser *p,size_t i) {
    /* Plain NET needs both a layer and a name, not just a following operand. */
    size_t j=nonl(p,i+1);
    if (measure_key(p,j,net_ops)) return 1;
    if (j>=p->limit || reserved(p,j)) return 0;
    size_t end=measure_atom_end(p,j);
    if (end==SIZE_MAX) return 0;
    size_t name=nonl(p,end);
    return part(p,name) && !reserved(p,name);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP);
    }
    if (!part(p,i)) return 0;
    size_t end=compact_field_end(p,i,0);
    if ((at(p,end-1,":") || at(p,end-1,"::")) && end<p->limit && p->t[end].tag==T_NL) return 0;
    Parser view=*p;
    view.i=i;
    if (field_definition(p,i) || next_layer_infix(&view)) return 1;
    if (p->t[i].tag!=T_ID || end!=i+1) return 0;
    return at(p,i,"NET") ? net_operation(p,i) : field_starts_statement(p,i);
}

static void bad_field(Parser *p,size_t i,Str message) {
    size_t end=i;
    p->window.ceiling=p->limit;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close>=p->limit) {
                p->i=end;
                reject_bracket_field(p,lit("A LAYOUT PRESERVE keyword"));
            }
            end=close+1;
        } else end=part(p,end) ? compact_field_end(p,end,0) : end+1;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static void option(Parser *p,V *args,const char *const choices[],const char *message) {
    size_t i=nonl(p,p->i);
    int key=measure_key(p,i,choices);
    if (!key || boundary(p,i)) {
        if (message) bad_field(p,i,lit(message));
        return;
    }
    p->i=i+1;
    add(p->d,args,measure_option(p,choices[key-1],list(p->d),i));
}

void parse_layout_preserve_case(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    V *args=get(n,"arguments");
    option(p,args,selectors,NULL);
    option(p,args,clause,"Expected CASE in LAYOUT PRESERVE");
    option(p,args,switches,"Expected YES or NO in LAYOUT PRESERVE");
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

void validate_layout_preserve_case(Doc *d,V *n,int kind) {
    /* The grammar checks all keywords. Only configuration checks remain. */
    (void)d;
    (void)n;
    (void)kind;
}

typedef struct { PPIndex *guards; PPPath *nets,*properties; } CaseSettings;

static void check_selector(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !layout_preserve_case_head(n)) return;
    CaseSettings *settings=ctx;
    const V *first=svrf_at(get(n,"arguments"),0);
    int property=equals(svrf_text(svrf_field(first,"kind")),"PROPERTY");
    PPPath **seen=property ? &settings->properties : &settings->nets;
    int level=pp_coverage(settings->guards,*seen,region);
    if (level) result_config_note(d,n,"semantic.layout_preserve_case.duplicate",
                                  property ? "Repeated LAYOUT PRESERVE selector: PROPERTY" :
                                             "Repeated LAYOUT PRESERVE selector: NET",level==2);
    pp_remember(settings->guards,seen,region);
}

void check_layout_preserve_case(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    CaseSettings settings={guards,NULL,NULL};
    pp_visit_configuration(d,statements,guards,root,check_selector,&settings);
}
