#include "measurement_fields.h"
#include "typed_directives.h"

int pex_delimiters_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=4 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"NETLIST") ||
        !equals(svrf_text(svrf_at(words,3)),"DELIMITER")) return 0;
    Str target=svrf_text(svrf_at(words,2));
    return equals(target,"REPLICATED_DEVICE") || equals(target,"SMASHED_NET") ||
           equals(target,"SMASHED_DEVICE");
}

static int prefix_operation(const Parser *v,size_t op,size_t end) {
    if (!field_starts_statement(v,op)) return 0;
    size_t right=measure_atom_end(v,nonl(v,end));
    return right<v->limit && measure_atom_end(v,right)!=SIZE_MAX &&
           !(has(v,right,F_MODIFIER_STARTERS) && !at(v,right+1,":") && !at(v,right+1,"::")) &&
           !field_definition(v,right) && !field_starts_statement(v,right);
}

static int boundary(const Parser *v,int in_field) {
    size_t i=v->i;
    if (i>=v->limit) return 1;
    Tag tag=v->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(v,i,"}")) return 1;
    size_t op=i+1;
    if (part(v,i)) {
        /* A dangling qualifier must not extend into the next definition. */
        while (at(v,op,":") || at(v,op,"::")) {
            if (!part(v,op+1) || (v->t[op-1].b.byte==v->t[op].a.byte &&
                                  v->t[op].b.byte!=v->t[op+1].a.byte)) return 0;
            op+=2;
        }
        if (field_definition(v,i) || (tag==T_ID && op==i+1 && field_starts_statement(v,i))) return 1;
    } else if (at(v,i,"(")) op=measure_atom_end(v,i);
    else return 0;
    if (op>=v->limit || v->t[op].tag!=T_ID || at(v,op+1,":") || at(v,op+1,"::") ||
        field_definition(v,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(v,op,&end);
    if (!head) end=op+1;
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH)) || at(v,op,"COPY")) {
        size_t arg=nonl(v,end);
        return !can_expr(v,arg) || field_definition(v,arg);
    }
    if (at(v,op,"AND")) {
        /* A polygon count constrains a single layer on either side of AND. */
        size_t arg=nonl(v,op+1);
        if (has(v,arg,F_COMPARISON_SYMBOLS)) return 1;
        if (in_field && has(v,measure_atom_end(v,arg),F_COMPARISON_SYMBOLS)) return 0;
    }
    if (at(v,i,"("))
        return (has(v,op,F_INFIX_BP) && !at(v,op,"BY")) ||
               (head && (head->kind==H_NEGATIVE || head->kind==H_NET_NAMES));
    /* A complete prefix operation leaves the required delimiter in place. */
    if ((head && head->kind==H_NET_NAMES) || next_layer_infix(v))
        return !in_field || !prefix_operation(v,op,end);
    return 0;
}

static void bad_field(Parser *p,Parser *v,const char *command) {
    size_t i=v->i;
    /* Dictionary dispatch has no unit window for a wrapped, malformed field. */
    p->window.ceiling=p->limit;
    if (at(v,i,"[")) {
        p->i=i;
        reject_bracket_field(p,join(p->d,lit("The delimiter in "),lit(command)));
    }
    while (!boundary(v,0) && v->t[v->i].tag!=T_NL) {
        if (at(v,v->i,"[")) {
            size_t close=closing_bracket(v,v->i);
            if (close<v->limit) v->i=close;
        }
        v->i++;
    }
    p->window.claimed=p->recovery_stop=v->i;
    syntax_at(p,i,join(p->d,lit(command),lit(" requires one delimiter string")));
}

static void check_quote(Parser *p,const Parser *v,size_t i) {
    if (i<v->limit && v->t[i].tag==T_STR && !closed_quoted_field(raw(v,i))) {
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=i+1;
        syntax_at(p,i,lit("Unterminated delimiter string"));
    }
}

void parse_pex_delimiters(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    Parser v;
    size_t i=field_peek(p,&v);
    v.i=i;
    check_quote(p,&v,i);
    if (boundary(&v,i<v.limit && (v.t[i].tag==T_ID || v.t[i].tag==T_STR))) return;
    if (v.t[i].tag!=T_ID && v.t[i].tag!=T_STR) bad_field(p,&v,command);
    size_t end=i+1;
    while ((at(&v,end,":") || at(&v,end,"::")) && part(&v,end+1)) {
        v.i=end+1;
        check_quote(p,&v,v.i);
        if (v.t[end].b.byte!=v.t[end+1].a.byte && boundary(&v,0)) break;
        end+=2;
    }
    claim_token(p,&v,end-1);
    p->i=end;
    /* Keep the full source operand even for the first-character-only formatter. */
    int quoted=v.t[i].tag==T_STR && end==i+1;
    Str text=quoted ? spelling(&v,i) : pack(&v,i,end,0,0,0);
    V *arg=measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",
                        strv(p->d,text),i);
    add(p->d,get(n,"arguments"),arg);
    v.i=nonl(&v,end);
    if (!boundary(&v,0)) bad_field(p,&v,command);
}

void validate_pex_delimiters(Doc *d,V *n,int kind) {
    (void)kind;
    const V *arg=svrf_at(svrf_field(n,"arguments"),0);
    if (!arg)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a delimiter string"),
                   SVRF_ERROR,svrf_node_span(n));
    else if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty delimiter"),
                   SVRF_ERROR,svrf_value_span(arg));
}
