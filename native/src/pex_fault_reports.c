#include "directive_scalars.h"
#include "typed_directives.h"

enum { SHORTS=1, OPENS };
static const char *const shorts_flags[]={"MINSPACING",NULL};
static const char *const opens_flags[]={"WEAKCONNECTIONS","CREATESHORTS",NULL};
static const char *const modes[]={"YES","NO",NULL};

int pex_fault_reports_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"REPORT")) return 0;
    Str suffix=svrf_text(svrf_at(words,2));
    if (equals(suffix,"SHORTS")) return SHORTS;
    if (equals(suffix,"OPENS")) return OPENS;
    return 0;
}

static int keyword(const Parser *p,size_t i,const char *const choices[]) {
    int key=measure_key(p,i,choices);
    return key && compact_field_end(p,i,1)==i+1 ? key : 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t right=measure_atom_end(p,nonl(p,end));
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int operand) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    static const char *const selections[]={"NET","WITH",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (!part(p,i)) return 0;
    size_t stop=compact_field_end(p,i,1);
    Parser view=*p;
    view.i=i;
    /* A quoted name component can continue a definition, but not a path. */
    if (at(p,stop-1,":") || at(p,stop-1,"::")) {
        return (at(p,i+1,":") || at(p,i+1,"::")) && stop<p->limit && p->t[stop].tag==T_STR &&
               p->t[stop-1].b.byte==p->t[stop].a.byte && (field_definition(p,i) || next_layer_infix(&view));
    }
    if (field_definition(p,i) || (p->t[i].tag==T_ID && stop==i+1 && field_starts_statement(p,i))) return 1;
    size_t op=name_end(p,i);
    if (at(p,op,"COPY")) return scalar_boundary(p,i,operand);
    if (measure_key(p,op,measures) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    if (!next_layer_infix(&view)) {
        if (!measure_key(p,op,selections)) return 0;
        size_t end;
        const ExprHead *head=expression_head(p,op,&end);
        if (!head || head->kind==H_PRIMARY) return 0;
    }
    /* A required field may precede a complete prefix operation. */
    return !operand || !prefix_operation(p,op);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop!=SIZE_MAX ? stop : end+1;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

void parse_pex_fault_reports(Parser *p,V *n,int kind,const char *command) {
    const char *const *flags=kind==SHORTS ? shorts_flags : opens_flags;
    size_t i=nonl(p,p->i);
    if (boundary(p,i,1)) return;
    int quoted=p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,lit("Unterminated report filename"));
    if (!quoted) {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) issue(p,last,lit("Incomplete report filename"));
    }
    V *value=keyword(p,i,flags) ? NULL : field_literal(p,NULL,1);
    if (!value) issue(p,i,lit("Expected a report filename"));
    V *args=get(n,"arguments");
    add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));

    i=nonl(p,p->i);
    for (int k=0;flags[k];k++) {
        if (keyword(p,i,flags)!=k+1 || boundary(p,i,1)) continue;
        size_t j=nonl(p,i+1);
        int mode=keyword(p,j,modes);
        if (!mode || boundary(p,j,1)) {
            issue(p,j,join(p->d,lit("Expected YES or NO after "),lit(flags[k])));
            return;
        }
        p->i=j+1;
        V *values=list(p->d);
        add(p->d,values,measure_option(p,modes[mode-1],list(p->d),j));
        add(p->d,args,measure_option(p,flags[k],values,i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

static int missing_env_name(Str path) {
    for (size_t i=0;i<path.size;i++) {
        if (path.data[i]!='$' || (i && path.data[i-1]!='/')) continue;
        if (++i==path.size || path.data[i]=='/') return 1;
        if (path.data[i]!='{') continue;
        size_t start=++i;
        while (i<path.size && path.data[i]!='/' && path.data[i]!='}') i++;
        if (i==start || i==path.size || path.data[i]!='}') return 1;
    }
    return 0;
}

void validate_pex_fault_reports(Doc *d,V *n,int kind) {
    (void)kind;
    const V *name=svrf_at(get(n,"arguments"),0);
    if (!name) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a report filename"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    Str path=svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
    if (!path.size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty report filename"),
                   SVRF_ERROR,svrf_value_span(name));
    else if (missing_env_name(path))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected an environment variable name in report filename"),
                   SVRF_ERROR,svrf_value_span(name));
}
