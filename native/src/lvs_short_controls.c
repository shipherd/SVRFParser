#include "typed_directives.h"
#include "directive_scalars.h"
#include "pp_guards.h"

enum { SHORT_RESULTS=1, SEED_PROMOTIONS, HIGH_SHORT_CELLS };
static const char *const all_key[]={"ALL",NULL};

int lvs_short_controls_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    size_t count=svrf_count(keys);
    if (!equals(svrf_text(svrf_at(keys,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(keys,1)),third=svrf_text(svrf_at(keys,2));
    if (count==4 && equals(second,"MAXIMUM") && equals(third,"SHORT") &&
        equals(svrf_text(svrf_at(keys,3)),"RESULTS")) return SHORT_RESULTS;
    if (count==5 && equals(second,"SHOW") && equals(third,"SEED") &&
        equals(svrf_text(svrf_at(keys,3)),"PROMOTIONS") &&
        equals(svrf_text(svrf_at(keys,4)),"MAXIMUM")) return SEED_PROMOTIONS;
    if (count==7 && equals(second,"LAYOUT") && equals(third,"DISABLE") &&
        equals(svrf_text(svrf_at(keys,3)),"HIGH") && equals(svrf_text(svrf_at(keys,4)),"SHORTS") &&
        equals(svrf_text(svrf_at(keys,5)),"CELL") && equals(svrf_text(svrf_at(keys,6)),"LIST"))
        return HIGH_SHORT_CELLS;
    return 0;
}

static int dangling(const Parser *p,size_t i) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_NUM)) return 0;
    size_t last=compact_field_end(p,i,0)-1;
    return at(p,last,":") || at(p,last,"::");
}

static int boundary(const Parser *p,size_t i,int field) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (dangling(p,i)) return 0;
    if (scalar_boundary(p,i,field) || (at(p,i,"(") && infix_line(p,i))) return 1;
    if (!part(p,i)) return 0;
    size_t op=name_end(p,i);
    return measure_key(p,op,size) && measure_key(p,nonl(p,op+1),by);
}

static size_t after_sign(const Parser *p,size_t i) {
    return at(p,i,"-") || at(p,i,"+") ? nonl(p,i+1) : i;
}

static void bad_field(Parser *p,Parser *view,size_t i,Str message) {
    p->window.ceiling=p->limit;
    if (at(view,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit("An LVS short-control field"));
    }
    /* A keyword at the end of a qualified name is not a new command. */
    size_t end=after_sign(view,i);
    while (end<view->limit && view->t[end].tag!=T_NL && !boundary(view,end,0)) {
        /* Do not complete a broken qualifier with the next statement's name. */
        size_t next=dangling(view,end) ? compact_field_end(view,end,0) : measure_atom_end(view,end);
        end=next==SIZE_MAX ? end+1 : next;
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *list_name(Parser *p,Parser *view,size_t i) {
    if (!part(view,i)) bad_field(p,view,i,lit("Expected a layout cell list name"));
    int quoted=view->t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(view,i,0);
    for (size_t j=i;j<end;j++)
        if (at(view,j,"*") || at(view,j,"/"))
            bad_field(p,view,i,lit("Expected a list name, not a cell pattern"));
    claim_token(p,view,end-1);
    p->i=end;
    Span span=range(p,i,end);
    V *name=node(p->d,quoted ? N_StringLiteral : N_LayerRef,span);
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : svrf_source(p->d,span)));
    return name;
}

static V *limit_field(Parser *p,Parser *view,size_t i,int kind) {
    if (kind==SHORT_RESULTS && measure_key(view,i,all_key)) {
        claim_token(p,view,i);
        p->i=i+1;
        return measure_option(p,"ALL",list(p->d),i);
    }
    size_t j=after_sign(view,i);
    if (j>=view->limit || view->t[j].tag!=T_NUM || (j!=i && (dangling(view,j) || boundary(view,j,1))))
        bad_field(p,view,i,lit(kind==SHORT_RESULTS ? "Expected a number or ALL" : "Expected a number"));
    Str digits=raw(view,j);
    if (at(view,i,"-")) digits=join(p->d,lit("-"),digits);
    claim_token(p,view,j);
    p->i=j+1;
    V *value=node(p->d,N_NumberLiteral,range(p,i,p->i));
    field(value,"value",numv(p->d,digits));
    return value;
}

void parse_lvs_short_controls(Parser *p,V *n,int kind,const char *command) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (dangling(&view,i)) bad_field(p,&view,i,lit("Incomplete qualified name in LVS short control"));
    if (boundary(&view,i,1)) return;
    V *value=kind==HIGH_SHORT_CELLS ? list_name(p,&view,i) : limit_field(p,&view,i,kind);
    add(p->d,get(n,"arguments"),value);
    i=field_peek(p,&view);
    if (!boundary(&view,i,0))
        bad_field(p,&view,i,join(p->d,lit("Unexpected extra field after "),lit(command)));
}

void validate_lvs_short_controls(Doc *d,V *n,int kind) {
    V *site=(V *)svrf_at(get(n,"arguments"),0);
    double x;
    if (!site)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an LVS control argument"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (kind!=HIGH_SHORT_CELLS && is_node(site,N_NumberLiteral) &&
             checked_finite_scalar(d,site,&x,NULL,NULL) &&
             (x<=0 || !is_integer(x) || !integral_literal(d,site)))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer"),
                   SVRF_ERROR,svrf_value_span(site));
}

typedef struct { PPIndex *guards; PPPath *shorts,*seeds; } Limits;

static void check_once(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    int kind=lvs_short_controls_head(n);
    if (kind!=SHORT_RESULTS && kind!=SEED_PROMOTIONS) return;
    Limits *limits=ctx;
    PPPath **seen=kind==SHORT_RESULTS ? &limits->shorts : &limits->seeds;
    int level=pp_coverage(limits->guards,*seen,region);
    if (level && kind==SHORT_RESULTS)
        result_config_note(d,n,"semantic.lvs_short_controls.duplicate_short_results",
                           "LVS MAXIMUM SHORT RESULTS may be specified only once",level==2);
    else if (level)
        result_config_note(d,n,"semantic.lvs_short_controls.duplicate_seed_promotions",
                           "LVS SHOW SEED PROMOTIONS MAXIMUM may be specified only once",level==2);
    pp_remember(limits->guards,seen,region);
}

void check_lvs_short_controls(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Limits limits={guards,NULL,NULL};
    pp_visit_configuration(d,statements,guards,root,check_once,&limits);
}
