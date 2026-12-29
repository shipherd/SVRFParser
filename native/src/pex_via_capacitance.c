#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const switches[]={"YES","NO",NULL};
static const char *const diagonal[]={"DIAGONAL",NULL};

int pex_via_capacitance_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"VIA") && equals(svrf_text(svrf_at(words,2)),"CAPACITANCE");
}

static size_t qualified_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int boundary(const Parser *p,size_t i,int option) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t op=measure_atom_end(p,i);
        return op<p->limit && has(p,op,F_INFIX_BP) && !at(p,op,"BY") && !at(p,op+1,":") &&
               !at(p,op+1,"::") && !field_definition(p,op);
    }
    Tag tag=p->t[i].tag;
    if (!part(p,i)) return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    size_t end=qualified_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) || (tag==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    /* An option can precede AND A B, but DIAGONAL AND B is a layer expression. */
    if (option && field_starts_statement(p,end)) {
        size_t right=measure_atom_end(p,nonl(p,end+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
            !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static void bad(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=qualified_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int take_option(Parser *p,V *args,const char *const choices[]) {
    size_t i=nonl(p,p->i);
    int key=measure_key(p,i,choices);
    if (!key || boundary(p,i,1)) return 0;
    p->i=i+1;
    add(p->d,args,measure_option(p,choices[key-1],list(p->d),i));
    return 1;
}

void parse_pex_via_capacitance(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    if (!take_option(p,args,switches))
        bad(p,nonl(p,p->i),join(p->d,lit("Expected YES or NO in "),lit(command)));
    take_option(p,args,diagonal);
    size_t i=nonl(p,p->i);
    if (!boundary(p,i,0)) bad(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

void validate_pex_via_capacitance(Doc *d,V *n,int kind) {
    /* Both fields are closed keyword choices checked during parsing. */
    (void)d;
    (void)n;
    (void)kind;
}
