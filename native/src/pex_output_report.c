#include "directive_scalars.h"
#include "typed_directives.h"

static const char *const selectors[]={"LAYOUTNAMES","SOURCENAMES",NULL};
static const char *const options[]={"NUMBER","SPLIT_NET","THRESHOLD","LAYOUT","SOURCE",NULL};
enum { BASIC=1, COUPLING };

int pex_output_report_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"REPORT")) return 0;
    if (svrf_count(words)==4 && equals(svrf_text(svrf_at(words,2)),"COUPLING") &&
        equals(svrf_text(svrf_at(words,3)),"CAPACITANCE")) return COUPLING;
    if (svrf_count(words)!=2) return 0;
    /* Longer report commands can retain the short head with raw positional fields. */
    const V *first=svrf_at(svrf_field(n,"arguments"),0);
    return !first || is_node(first,N_TraceName) || is_node(first,N_StringLiteral);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || field_definition(p,i)) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && !at(p,end,"BY") &&
               has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) ||
           (p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1 && field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int selector(const Parser *p,size_t i,const char *const choices[]) {
    int key=measure_key(p,i,choices);
    return key && compact_field_end(p,i,1)==i+1 ? key : 0;
}

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,options) || scalar_reserved(p,i);
}

static void coupling_options(Parser *p,V *args) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    int previous=0;
    for (;;) {
        size_t i=scalar_peek(p),end;
        int key=measure_key(p,i,options);
        Parser view=*p;
        view.i=i;
        if (!key || next_layer_infix(&view)) {
            if (!scalar_boundary(p,i,0)) scalar_issue(p,i,lit("Unexpected coupling report field"));
            break;
        }
        int rank=key>4 ? 4 : key;
        if (rank==4 && (previous<rank ? selector_command_at(p,i,&end) : manual_at(p,i,&end))) break;
        if (rank<=previous) scalar_issue(p,i,lit("Repeated or out-of-order coupling report option"));
        previous=rank;
        p->i=i+1;
        V *values=list(p->d);
        if (key==1 || key==3) {
            size_t j=scalar_peek(p);
            if (reserved(p,j)) scalar_issue(p,i,join(p->d,lit(options[key-1]),lit(" requires a numeric value")));
            add(p->d,values,directive_scalar(p,j,options[key-1],"a numeric value",reserved));
        }
        add(p->d,args,measure_option(p,options[key-1],values,i));
    }
    p->window=outer;
}

void parse_pex_output_report(Parser *p,V *n,int kind,const char *command) {
    size_t i=nonl(p,p->i);
    /* Definition lookahead can join an unfinished qualifier to the next row. */
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_NUM)) {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) bad_field(p,last,lit("Incomplete report filename"));
    }
    if (boundary(p,i)) return;
    V *args=get(n,"arguments");
    V *value=selector(p,i,kind==COUPLING ? options : selectors) ? NULL : field_literal(p,NULL,1);
    if (!value) bad_field(p,i,lit("Expected a report filename"));
    int quoted=p->t[i].tag==T_STR;
    add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
    if (kind==COUPLING) {
        coupling_options(p,args);
        return;
    }

    i=nonl(p,p->i);
    int key=selector(p,i,selectors);
    if (!key)
        bad_field(p,i,lit("Expected LAYOUTNAMES or SOURCENAMES after the report filename"));
    p->i=i+1;
    add(p->d,args,measure_option(p,selectors[key-1],list(p->d),i));
    i=nonl(p,p->i);
    if (!boundary(p,i)) bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

void validate_pex_output_report(Doc *d,V *n,int kind) {
    (void)kind;
    const V *name=svrf_at(get(n,"arguments"),0);
    if (!name)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a report filename"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty report filename"),
                   SVRF_ERROR,svrf_value_span(name));
}

void validate_pex_output_report_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        V *value=(V *)svrf_at(svrf_field(opt,"arguments"),0);
        if (!value) continue;
        visit(ctx,value);
        double x;
        if (checked_finite_scalar(d,value,&x,lookup,ctx) &&
            equals(svrf_text(svrf_field(opt,"kind")),"NUMBER") &&
            (x<0 || x>2000000000 || !is_integer(x) || !integral_operand(d,value,lookup,ctx)))
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected an integer count from 0 to 2000000000"),
                       SVRF_ERROR,svrf_node_span(value));
    }
}

typedef struct { PPIndex *guards; PPPath *primaries; } ReportInputs;

static void collect_primary(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive) || result_control(n)!=RC_SOURCE_PRIMARY) return;
    const V *name=svrf_at(get(n,"arguments"),0);
    if (!name || (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)) return;
    ReportInputs *inputs=ctx;
    pp_remember(inputs->guards,&inputs->primaries,region);
}

static void check_source(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_output_report_head(n)!=BASIC) return;
    V *site=(V *)svrf_at(get(n,"arguments"),1);
    if (!is_node(site,N_GeometryOption) || !equals(svrf_text(get(site,"kind")),"SOURCENAMES")) return;
    ReportInputs *inputs=ctx;
    int level=pp_coverage(inputs->guards,inputs->primaries,region);
    if (level<2)
        result_config_note(d,site,"semantic.pex.report_source","SOURCENAMES requires SOURCE PRIMARY",certain && !level);
}

void check_pex_output_report(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    ReportInputs inputs={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,collect_primary,&inputs);
    pp_visit_configuration(d,statements,guards,root,check_source,&inputs);
}
