#include "layer_fields.h"
#include "typed_directives.h"

static const char *const keys[]={"YES","NO","NAMES","TYPES","SUBTYPES","VALUES",NULL};

static int compare_prefix(const V *words) {
    return equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"COMPARE") &&
           equals(svrf_text(svrf_at(words,2)),"CASE");
}

int lvs_compare_case_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && compare_prefix(words);
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static size_t choice_end(const Parser *p,size_t i) {
    /* A qualified name is one invalid selector, even across whitespace. */
    size_t sep;
    while (part(p,i) && qualifier(p,sep=nonl(p,i+1))) {
        size_t piece=nonl(p,sep+1);
        if (!part(p,piece)) return sep+1;
        if (p->t[sep].b.byte!=p->t[piece].a.byte) {
            if (field_definition(p,piece)) {
                if (piece!=sep+1) return sep+1;
            } else {
                Parser view=*p;
                view.i=piece;
                if (field_starts_statement(p,piece) || (piece!=sep+1 && next_layer_infix(&view))) return sep+1;
            }
        }
        i=piece;
    }
    return p->t[i].tag==T_STR ? i+1 : compact_field_end(p,i,1);
}

static int postfix(const Parser *p,size_t op) {
    if (op>=p->limit || p->t[op].tag!=T_ID) return 0;
    size_t j=nonl(p,op+1);
    if (qualifier(p,j) || field_definition(p,op)) return 0;
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
    if (at(p,op,"NET") && j<p->limit && p->t[j].tag==T_STR)
        return layer_field_boundary(p,nonl(p,j+1),1);
    if (at(p,op,"WITH") && measure_key(p,j,width)) j=nonl(p,j+1);
    else if (!has(p,op,F_MEASUREMENT_OPS) && !at(p,op,"AND")) return 0;
    return has(p,j,F_COMPARISON_SYMBOLS);
}

static int prefix_operation(const Parser *p,size_t op) {
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    if (at(p,op,"NOT")) {
        size_t measure=nonl(p,op+1);
        if ((head && head->kind==H_WIDTH) ||
            (has(p,measure,F_MEASUREMENT_OPS) && !qualifier(p,measure+1) && !field_definition(p,measure)))
            return !postfix(p,measure);
    }
    if (!field_starts_statement(p,op)) return 0;
    /* A complete prefix operation does not consume the last selector. */
    if (!head) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

void parse_lvs_compare_case(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
            at(p,i,"{") || at(p,i,"}")) break;
        if (at(p,i,"(")) {
            size_t end=measure_atom_end(p,i);
            if ((end<p->limit && has(p,end,F_INFIX_BP) && !qualifier(p,end+1) &&
                 !field_definition(p,end)) || postfix(p,end)) break;
            p->window.claimed=p->recovery_stop=end==SIZE_MAX ? i+1 : end;
            syntax_at(p,i,lit("Unexpected group in LVS COMPARE CASE"));
        }
        if (at(p,i,"[")) {
            p->i=i;
            reject_bracket_field(p,lit(command));
        }
        size_t end=choice_end(p,i);
        int key=end==i+1 ? measure_key(p,i,keys) : 0;
        /* A dangling qualifier must not join a bad field to the next definition. */
        if (!qualifier(p,end-1)) {
            if (field_definition(p,i)) break;
            if (!key && p->t[i].tag==T_ID && end==i+1 && field_starts_statement(p,i)) break;
            if ((!key || svrf_count(args)) && part(p,i) &&
                (postfix(p,end) || (next_layer_infix(p) && !(key && prefix_operation(p,end))))) break;
        }
        for (size_t j=i;j<end;j++) {
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) {
                p->window.claimed=p->recovery_stop=end;
                syntax_at(p,j,lit("Unterminated quoted field"));
            }
        }
        Span span=range(p,i,end);
        /* Preserve quotes and qualifiers so invalid fields never become switches. */
        Str value=key ? lit(keys[key-1]) : pack(p,i,end,0,0,0);
        add(p->d,args,located_str(p->d,value,span));
        p->i=end;
    }
    p->window=outer;
}

void validate_lvs_compare_case(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args);
    if (!count) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an LVS comparison setting"),
                   SVRF_ERROR,svrf_value_span(n));
        return;
    }
    Str first=svrf_text(svrf_at(args,0));
    if (equals(first,"YES") || equals(first,"NO")) {
        if (count>1)
            diagnostic(d,"semantic.directive.argument_shape",lit("YES and NO must stand alone"),
                       SVRF_ERROR,svrf_value_span(svrf_at(args,1)));
        return;
    }
    size_t next=2;
    for (size_t i=0;i<count;i++) {
        const V *field=svrf_at(args,i);
        while (keys[next] && !equals(svrf_text(field),keys[next])) next++;
        if (!keys[next]) {
            diagnostic(d,"semantic.directive.invalid_value",lit("Invalid or out-of-order LVS comparison selector"),
                       SVRF_ERROR,svrf_value_span(field));
            return;
        }
        next++;
    }
}

typedef struct {
    PPIndex *guards;
    PPProviders strict,layout,source;
} CaseConfig;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!is_node(n,N_Directive) || svrf_count(get(n,"arguments"))) return;
    CaseConfig *c=ctx;
    V *words=get(n,"keywords");
    PPProviders *paths;
    if (svrf_count(words)==5 && compare_prefix(words) && equals(svrf_text(svrf_at(words,3)),"STRICT") &&
        equals(svrf_text(svrf_at(words,4)),"YES")) {
        paths=&c->strict;
    } else {
        unsigned flags=trace_case_flags(n);
        if (flags&(1u<<TRACE_LAYOUT_CASE)) paths=&c->layout;
        else if (flags&(1u<<TRACE_SOURCE_CASE)) paths=&c->source;
        else return;
    }
    pp_remember(c->guards,&paths->possible,region);
    if (certain) pp_remember(c->guards,&paths->certain,region);
}

static int full_comparison(const V *args) {
    size_t count=svrf_count(args);
    if (count==1) return equals(svrf_text(svrf_at(args,0)),"YES");
    if (count!=4) return 0;
    for (size_t i=0;i<count;i++)
        if (!equals(svrf_text(svrf_at(args,i)),keys[i+2])) return 0;
    return 1;
}

static int both_inputs_possible(CaseConfig *c,PPRegion *region) {
    /* Opposite arms can supply one input each but never both together. */
    for (PPPath *p=c->layout.possible;p;p=p->next)
        if (pp_compatible(p->region,region) &&
            pp_coverage_within(c->guards,c->source.possible,region,p->region)) return 1;
    return 0;
}

static void check_comparison(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !lvs_compare_case_head(n) || !full_comparison(get(n,"arguments"))) return;
    CaseConfig *c=ctx;
    if (!pp_coverage_excluding(c->guards,c->strict.possible,c->layout.certain,region) &&
        !pp_coverage_excluding(c->guards,c->strict.possible,c->source.certain,region)) return;
    int definite=certain && pp_coverage(c->guards,c->strict.certain,region)==2 && !both_inputs_possible(c,region);
    result_config_note(d,n,"semantic.lvs_compare_case.strict",
                       "Strict LVS comparison requires LAYOUT CASE YES and SOURCE CASE YES",definite);
}

void check_lvs_compare_case(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    CaseConfig c={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (c.strict.possible) pp_visit_configuration(d,statements,guards,root,check_comparison,&c);
}
