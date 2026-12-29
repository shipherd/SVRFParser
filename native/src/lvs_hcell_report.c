#include "measurement_fields.h"
#include "typed_directives.h"
#include <math.h>

enum { K_BY=1, K_WITH, K_HCELL, K_REJECTION, K_EXPANDED };
static const char *const keys[]={"BY","WITH","HCELL","REJECTION","EXPANDED",NULL};

int lvs_hcell_report_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"HCELL") && equals(svrf_text(svrf_at(words,2)),"REPORT");
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    if (!head) end=op+1;
    size_t right=measure_atom_end(p,nonl(p,end));
    /* A prefix WITH WIDTH supplies its own layer before the comparison. */
    if (head && head->kind==H_WIDTH && at(p,op,"WITH") && right<p->limit &&
        has(p,nonl(p,right),F_COMPARISON_SYMBOLS)) return 1;
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    if (!k || compact_field_end(p,i,1)!=i+1 || (infix_at(p,i) && !prefix_operation(p,i+1))) return 0;
    return k;
}

static int operation(const Parser *p,size_t i) {
    size_t end;
    const ExprHead *head=expression_head(p,i,&end);
    return head && head->kind!=H_PRIMARY;
}

static int boundary(const Parser *p,size_t i,int operand) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    static const char *const selections[]={"NET","WITH",NULL};
    static const char *const property[]={"PROPERTY",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (at(p,i,"[")) return measure_key(p,nonl(p,i+1),property);
    if (!part(p,i)) return 0;
    /* WITH can also start a layer operation, but not with an arbitrary suffix. */
    if (key(p,i)==K_WITH) return operation(p,i);
    size_t stop=compact_field_end(p,i,1);
    if (at(p,stop-1,":") || at(p,stop-1,"::")) return 0;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && stop==i+1 && field_starts_statement(p,i))) return 1;
    size_t op=name_end(p,i);
    if (measure_key(p,op,measures) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    if (!infix_at(p,i) && !(measure_key(p,op,selections) && operation(p,op))) return 0;
    return !operand || !prefix_operation(p,op);
}

static int grouping(const Parser *p,size_t i) {
    int k=key(p,i);
    if (k!=K_HCELL) return k==K_REJECTION ? k : 0;
    /* Leave an independent HCELL mapping intact after a dangling BY. */
    size_t j=nonl(p,i+1);
    for (int count=0;count<2;count++) {
        int word=measure_key(p,j,keys);
        if (!part(p,j) || p->t[j].tag==T_NUM || boundary(p,j,0) || word==K_BY || word==K_WITH) return k;
        j=nonl(p,compact_field_end(p,j,1));
    }
    return boundary(p,j,0) ? 0 : k;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t tail=measure_atom_end(p,end);
            end=tail==SIZE_MAX ? end+1 : tail;
        } else if (at(p,end,"+") || at(p,end,"-")) {
            end++; /* A dangling sign is not a path prefix for the next statement. */
        } else if (key(p,end)==K_BY) {
            end=nonl(p,end+1);
            if (grouping(p,end)) end++;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *filename(Parser *p,size_t i) {
    int quoted=p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,"Unterminated HCELL report filename");
    if (p->t[i].tag==T_ID || p->t[i].tag==T_NUM) {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) issue(p,last,"Incomplete HCELL report filename");
    }
    int k=key(p,i);
    V *value=k==K_BY || k==K_WITH ? NULL : field_literal(p,NULL,1);
    if (!value) issue(p,i,"Expected an HCELL report filename");
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
}

static int threshold_group(const Parser *p,size_t j) {
    static const char *const unary[]={"COPY","AREA","LENGTH","PERIMETER",NULL};
    /* Only a single grouped number can take precedence over a layer expression. */
    if (j>=p->limit || p->t[j].tag!=T_NUM) return 0;
    size_t close=nonl(p,j+1);
    if (!at(p,close,")")) return 0;
    size_t op=close+1;
    int k=measure_key(p,op,keys);
    if (field_definition(p,op) || k==K_BY || (k==K_WITH && !boundary(p,op,0))) return 1;
    if (measure_key(p,op,unary)) return measure_atom_end(p,nonl(p,op+1))!=SIZE_MAX;
    return prefix_operation(p,op);
}

static V *threshold(Parser *p) {
    size_t start=nonl(p,p->i);
    /* The formatter groups a negative option operand. */
    int grouped=at(p,start,"(");
    size_t i=grouped ? nonl(p,start+1) : start,j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (grouped && infix_line(p,start) && !threshold_group(p,j))
        issue(p,start,"Expected a numeric threshold after WITH EXPANDED");
    if (j>=p->limit || p->t[j].tag!=T_NUM || boundary(p,j,1))
        issue(p,i,"Expected a numeric threshold after WITH EXPANDED");
    p->i=j+1;
    if (grouped && !field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after HCELL report threshold");
    Str digits=raw(p,j);
    if (at(p,i,"-")) digits=join(p->d,lit("-"),digits);
    return measure_item(p,N_NumberLiteral,"value",numv(p->d,digits),start);
}

void parse_lvs_hcell_report(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    size_t i=nonl(p,p->i);
    if (boundary(p,i,1)) return;
    V *args=get(n,"arguments");
    add(p->d,args,filename(p,i));
    i=nonl(p,p->i);
    if (key(p,i)==K_BY) {
        size_t j=nonl(p,i+1);
        int group=grouping(p,j);
        if (!group) issue(p,j,"Expected REJECTION or HCELL after BY");
        p->i=j+1;
        add(p->d,args,measure_option(p,group==K_HCELL ? "BY HCELL" : "BY REJECTION",list(p->d),i));
        i=nonl(p,p->i);
    }
    if (key(p,i)==K_WITH && !boundary(p,i,0)) {
        size_t j=nonl(p,i+1);
        if (measure_key(p,j,keys)!=K_EXPANDED) issue(p,j,"Expected EXPANDED after WITH");
        p->i=j+1;
        V *values=list(p->d);
        add(p->d,values,threshold(p));
        add(p->d,args,measure_option(p,"WITH EXPANDED",values,i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field after LVS HCELL REPORT");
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

void validate_lvs_hcell_report(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments"),*name=svrf_at(args,0);
    if (!name) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an HCELL report filename"),
                   SVRF_ERROR,svrf_value_span(n));
        return;
    }
    Str path=svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
    if (!path.size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty HCELL report filename"),
                   SVRF_ERROR,svrf_value_span(name));
    else if (missing_env_name(path))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected an environment variable name in HCELL report filename"),
                   SVRF_ERROR,svrf_value_span(name));
    for (size_t i=1;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(svrf_field(svrf_at(args,i),"arguments"),0);
        double x;
        if (value && (!numeric(d,value,&x) || !isfinite(x) || x<=0 || x!=floor(x) || !integral_literal(d,value)))
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer threshold"),
                       SVRF_ERROR,svrf_value_span(value));
    }
}
