#include "measurement_fields.h"
#include "typed_directives.h"

int lvs_summary_report_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"SUMMARY") && equals(svrf_text(svrf_at(words,2)),"REPORT");
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (at(p,i,"[")) return at(p,nonl(p,i+1),"PROPERTY");
    Parser view=*p;
    view.i=i;
    return field_definition(p,i) || next_layer_infix(&view) ||
           (p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1 && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int valid_script(Str text) {
    if (text.size<6 || memcmp(text.data,"[/*",3) || memcmp(text.data+text.size-3,"*/]",3)) return 0;
    size_t start=3,end=text.size-3;
    while (start<end && strchr(" \t\f",text.data[start])) start++;
    while (end>start && strchr(" \t\f",text.data[end-1])) end--;
    if (start==end || !strchr("\r\n",text.data[start]) || !strchr("\r\n",text.data[end-1])) return 0;
    int content=0;
    for (size_t i=start;i<end;i++) {
        if (text.data[i]=='*' && text.data[i+1]=='/') return 0;
        if (!strchr(" \t\f\r\n",text.data[i])) content=1;
    }
    return content;
}

static V *query_script(Parser *p,size_t i) {
    /* Recover the skipped block comment verbatim, including any nested Tcl brackets. */
    if (!at(p,i+1,"]")) issue(p,i,lit("Expected a comment-wrapped query script"));
    Span span=range(p,i,i+2);
    Str text=verbatim_source(p->d,span);
    if (!valid_script(text)) issue(p,i,lit("Expected a query script on separate lines inside [/* and */]"));
    p->i=i+2;
    return measure_item(p,N_OperationClause,"text",strv(p->d,text),i);
}

void parse_lvs_summary_report(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    size_t i=nonl(p,p->i);
    if (boundary(p,i)) return;
    V *args=get(n,"arguments");
    int quoted=p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,lit("Unterminated summary filename"));
    V *value=field_literal(p,NULL,1);
    if (!value) issue(p,i,lit("Expected an LVS summary filename"));
    add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
    i=nonl(p,p->i);
    if (at(p,i,"[") && !boundary(p,i)) {
        add(p->d,args,query_script(p,i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

static int has_filename(const V *name) {
    return name && (!is_node(name,N_StringLiteral) || svrf_text(svrf_field(name,"value")).size);
}

void validate_lvs_summary_report(Doc *d,V *n,int kind) {
    (void)kind;
    const V *name=svrf_at(get(n,"arguments"),0);
    if (!name)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an LVS summary filename"),
                   SVRF_ERROR,svrf_value_span(n));
    else if (!has_filename(name))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty LVS summary filename"),
                   SVRF_ERROR,svrf_value_span(name));
}

typedef struct { PPIndex *guards; PPPath *queries,*possible,*seen; } Reports;

static void collect_query(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!is_node(n,N_Directive) || result_control(n)!=RC_SVDB) return;
    V *args=get(n,"arguments");
    if (!svrf_text(svrf_field(svrf_at(args,0),"value")).size) return;
    Reports *r=ctx;
    PPFieldFrame first={NULL,args,1,region},*stack=&first;
    PPRegion *arm;
    V *flag;
    while ((flag=pp_next_field(r->guards,&stack,&arm))) {
        if (!equals(svrf_text(get(flag,"kind")),"QUERY")) continue;
        pp_remember(r->guards,&r->possible,arm);
        if (certain) pp_remember(r->guards,&r->queries,arm);
    }
}

static void check_report(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !lvs_summary_report_head(n) || !has_filename(svrf_at(get(n,"arguments"),0)))
        return;
    Reports *r=ctx;
    if (pp_coverage(r->guards,r->queries,region)<2)
        result_config_note(d,n,"semantic.lvs_summary.missing_query","LVS SUMMARY REPORT requires MASK SVDB DIRECTORY with QUERY",
                           certain && !pp_coverage(r->guards,r->possible,region));
    if (!certain) return;
    int level=pp_coverage(r->guards,r->seen,region);
    if (level) result_config_note(d,n,"semantic.results.duplicate","LVS SUMMARY REPORT can be specified only once",level==2);
    pp_remember(r->guards,&r->seen,region);
}

void check_lvs_summary_report(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Reports reports={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_query,&reports);
    pp_visit_configuration(d,statements,guards,root,check_report,&reports);
}
