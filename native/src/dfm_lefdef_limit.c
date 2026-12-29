#include "measurement_fields.h"
#include "typed_directives.h"

int dfm_lefdef_limit_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"LEFDEF") &&
           equals(svrf_text(svrf_at(words,2)),"WARNING") &&
           equals(svrf_text(svrf_at(words,3)),"LIMIT");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    /* A dangling qualifier must not attach to a definition on the next row. */
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    Parser view=*p;
    view.i=i;
    return field_definition(p,i) || next_layer_infix(&view) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (part(p,end)) end=local_name_end(p,end);
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t next=measure_atom_end(p,end);
            end=next==SIZE_MAX ? end+1 : next;
        } else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

void parse_dfm_lefdef_limit(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) {
        int negative=at(p,i,"-");
        size_t j=negative || at(p,i,"+") ? nonl(p,i+1) : i;
        if (j>=p->limit || p->t[j].tag!=T_NUM || (j!=i && boundary(p,j)))
            issue(p,i,lit("Expected a numeric warning limit"));
        p->i=j+1;
        Str digits=raw(p,j);
        V *number=numv(p->d,negative ? join(p->d,lit("-"),digits) : digits);
        add(p->d,get(n,"arguments"),measure_item(p,N_NumberLiteral,"value",number,i));
        i=nonl(p,p->i);
        if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    }
    p->window=outer;
}

void validate_dfm_lefdef_limit(Doc *d,V *n,int kind) {
    (void)kind;
    V *field_value=(V *)svrf_at(get(n,"arguments"),0);
    double count;
    if (!field_value)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a numeric warning limit"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (!known_scalar(d,field_value,&count) || count<=0 ||
             !integral_literal(d,field_value))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer warning limit"),
                   SVRF_ERROR,svrf_value_span(field_value));
}
