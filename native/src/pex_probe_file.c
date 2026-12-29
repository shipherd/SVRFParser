#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const flags[]={"PROTECT","PROBEPORT",NULL};

int pex_probe_file_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"PROBE") && equals(svrf_text(svrf_at(words,2)),"FILE");
}

static int prefix_operation(const Parser *p,size_t op,size_t arg) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,arg);
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int operand) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    static const char *const by[]={"BY",NULL};
    static const char *const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (!part(p,i)) return 0;
    size_t stop=compact_field_end(p,i,1);
    /* Don't join a dangling qualifier to an independent definition. */
    if (at(p,stop-1,":") || at(p,stop-1,"::")) return 0;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && stop==i+1 && field_starts_statement(p,i))) return 1;
    size_t op=name_end(p,i),end;
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    if (measure_key(p,op,measures) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    if (push_primary(p,op,1)!=SIZE_MAX || directional_size_primary(p,op,1)!=SIZE_MAX) return 1;

    /* Like netlist filenames, a probe filename or flag can precede a full
       prefix operation. Inspect the argument after the complete operator. */
    const ExprHead *head=expression_head(p,op,&end);
    if (!head) end=op+1;
    size_t arg=nonl(p,end);
    if (at(p,op,"SIZE") || (at(p,op,"EXPAND") && at(p,end-1,"EDGE"))) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE") || (at(p,op,"NOT") && at(p,end-1,"RECTANGLE")))
        return rectangle_postfix(p,end);
    if (at(p,op,"HOLES") && measure_key(p,arg,holes)) return 1;
    if (at(p,end-1,"COPY") || at(p,end-1,"DONUT") || at(p,end-1,"HOLES"))
        return !can_expr(p,arg) || field_definition(p,arg) ||
               (arg>end && (starts_line(p,arg) || op_start(p,arg)));
    if (head && head->kind==H_NEIGHBOR && !operand) return 1;
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH || head->kind==H_NEIGHBOR)) ||
        at(p,end-1,"ANGLE") || (at(p,op,"CONVEX") && at(p,end-1,"EDGE")))
        return has(p,arg,F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_NET_NAMES || head->kind==H_TEXT)) {
        static const char *const fields[]={"PRIMARY","DEPTH","CASE","UNIQUE","INSIDE",NULL};
        size_t after=measure_atom_end(p,arg);
        if (!operand || after==SIZE_MAX) return 1;
        size_t name=nonl(p,after);
        if (at(p,name,"?")) return 0;
        return !part(p,name) || field_definition(p,name) || field_starts_statement(p,name) ||
               (name!=after && infix_line(p,name)) || (head->kind==H_TEXT && measure_key(p,name,fields));
    }
    if (at(p,op,"AND")) {
        if (has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
        if (operand && has(p,measure_atom_end(p,arg),F_COMPARISON_SYMBOLS)) return 0;
    }
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view) ||
        ((at(p,op,"NET") || at(p,op,"WITH")) && head && head->kind!=H_PRIMARY))
        return !operand || !prefix_operation(p,op,arg);
    return 0;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,1)) {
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

static int flag_at(const Parser *p,size_t i) {
    int key=measure_key(p,i,flags);
    return key && compact_field_end(p,i,1)==i+1 ? key : 0;
}

void parse_pex_probe_file(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    size_t i=nonl(p,p->i);
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_NUM)) {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) issue(p,last,lit("Incomplete probe filename"));
    }
    if (boundary(p,i,1)) return;
    int quoted=p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,lit("Unterminated probe filename"));
    V *value=flag_at(p,i) ? NULL : field_literal(p,NULL,1);
    if (!value) issue(p,i,lit("Expected a probe filename"));
    V *args=get(n,"arguments");
    add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
    i=nonl(p,p->i);
    for (int k=0;flags[k];k++) {
        if (flag_at(p,i)==k+1 && !boundary(p,i,1)) {
            p->i=i+1;
            add(p->d,args,measure_option(p,flags[k],list(p->d),i));
            i=nonl(p,p->i);
        }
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

void validate_pex_probe_file(Doc *d,V *n,int kind) {
    (void)kind;
    const V *name=svrf_at(get(n,"arguments"),0);
    if (!name) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a probe filename"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    Str path=svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
    if (!path.size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty probe filename"),
                   SVRF_ERROR,svrf_value_span(name));
    else if (missing_env_name(path))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected an environment variable name in probe filename"),
                   SVRF_ERROR,svrf_value_span(name));
}
