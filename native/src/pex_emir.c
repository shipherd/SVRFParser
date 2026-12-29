#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

static const char *const expected="Expected ALL or a layer name in PEX NETLIST EMIR_RES";
static const char *const mixed="ALL must be the only selector in PEX NETLIST EMIR_RES";

int pex_emir_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"NETLIST") && equals(svrf_text(svrf_at(words,2)),"EMIR_RES");
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int statement_at(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID || qualifier(p,nonl(p,i+1))) return 0;
    size_t end;
    if (at(p,i,"MASK")) return manual_at(p,i,&end)!=NULL;
    return field_starts_statement(p,i);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte) return 0;
    size_t arg=nonl(p,op+1);
    if (qualifier(p,arg)) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || statement_at(p,end);
    }
    return 0;
}

static int boundary(const Parser *p,size_t i,int after_all) {
    if (i>=p->limit) return 1;
    size_t op;
    if (part(p,i)) {
        op=layer_field_end(p,i);
        if (qualifier(p,op)) return 0;
        if (statement_at(p,i)) return 1;
    } else if (at(p,i,"(")) op=measure_atom_end(p,i);
    else return p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}");
    if (op>=p->limit || p->t[op].tag!=T_ID || qualifier(p,op+1) || field_definition(p,op)) return 0;
    if (postfix(p,op)) return 1;
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return rectangle_postfix(p,end);
    size_t left=nonl(p,h ? end : op+1);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"NOT ANGLE") || !strcmp(h->name,"WITH AREA") ||
              !strcmp(h->name,"WITH LENGTH"))) return has(p,left,F_COMPARISON_SYMBOLS);
    if (!h || strcmp(h->name,"WITH EDGE")) {
        if (at(p,i,"(")) return has(p,op,F_INFIX_BP) && !at(p,op,"BY");
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
    }
    /* Count inputs after the full head, not after the first word. */
    if (!field_starts_statement(p,op) || statement_at(p,left)) return 1;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit) return 1;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 0;
    /* Only an infix boolean list can use a layer number or an input after ALL. */
    int starts_list=p->t[i].tag==T_NUM ? layer_digits(raw(p,i)).size!=0 : after_all;
    if (starts_list && !h && has(p,op,F_PREFIX_BOOLEAN_OPS)) return 1;
    return measure_atom_end(p,right)==SIZE_MAX || statement_at(p,right) ||
           (has(p,right,F_MODIFIER_STARTERS) && !qualifier(p,right+1));
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=layer_field_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *layer_name(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) issue(p,i,expected);
    size_t end=layer_field_end(p,i);
    if (qualifier(p,end)) issue(p,end,"Incomplete qualified layer name");
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated layer name");
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1),source=pack(p,i,end,0,0,0);
    V *value=equal(id,source) ? strv(d,id) : spelled_str(d,id,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_emir(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    static const char *const all[]={"ALL",NULL};
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    while (!boundary(p,i=nonl(p,p->i),0)) {
        if (measure_key(p,i,all)) {
            if (svrf_count(args)) issue(p,i,mixed);
            p->i=i+1;
            add(p->d,args,measure_option(p,"ALL",list(p->d),i));
            i=nonl(p,p->i);
            if (!boundary(p,i,1)) issue(p,i,mixed);
            break;
        }
        add(p->d,args,layer_name(p,i));
    }
    p->window=outer;
}

void validate_pex_emir(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit(expected),SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) continue;
        int quoted=is_node(arg,N_StringLiteral);
        Str name=svrf_text(svrf_field(arg,quoted ? "value" : "name"));
        if (!name.size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(arg));
        else if (!quoted && memchr(name.data,'*',name.size))
            diagnostic(d,"semantic.directive.invalid_value",lit("Quote the entire layer pattern"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

typedef struct Request {
    V *node;
    PPRegion *region;
    struct Request *next;
} Request;

typedef struct {
    PPIndex *guards;
    PPPath *seen,*outputs,*dspf,*conly;
    Request *requests;
} Settings;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    Settings *s=ctx;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) return;
    if (pex_emir_head(n)) {
        int level=pp_coverage(s->guards,s->seen,region);
        if (level) result_config_note(d,n,"semantic.pex.duplicate_emir_res","Repeated PEX NETLIST EMIR_RES",level==2);
        pp_remember(s->guards,&s->seen,region);
        Request *r=alloc_mem(d,sizeof(*r));
        *r=(Request){n,region,s->requests};
        s->requests=r;
    } else if (svrf_count(svrf_field(n,"keywords"))==2 && pex_netlist_head(n)) {
        size_t format=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
        pp_remember(s->guards,&s->outputs,region);
        if (equals(svrf_text(svrf_field(svrf_at(args,format),"kind")),"DSPF"))
            pp_remember(s->guards,&s->dspf,region);
    } else if (pex_xcell_head(n)==1) {
        for (size_t i=1;i<svrf_count(args);i++)
            if (equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),"CONLY"))
                pp_remember(s->guards,&s->conly,region);
    }
}

void check_pex_emir(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&s);
    for (Request *r=s.requests;r;r=r->next) {
        int level=pp_coverage_excluding(guards,s.outputs,s.dspf,r->region);
        if (level) result_config_note(d,r->node,"semantic.pex.emir_res_format",
                                      "PEX NETLIST EMIR_RES requires DSPF output",level==2);
        if (pp_reachable(s.conly,r->region))
            result_config_note(d,r->node,"semantic.pex.emir_res_conly","PCDEF CONLY overrides PEX NETLIST EMIR_RES",0);
    }
}
