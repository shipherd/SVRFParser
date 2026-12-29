#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

int lvs_spice_multiplier_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    return svrf_count(keys)==4 && equals(svrf_text(svrf_at(keys,0)),"LVS") &&
           equals(svrf_text(svrf_at(keys,1)),"SPICE") &&
           equals(svrf_text(svrf_at(keys,2)),"MULTIPLIER") &&
           equals(svrf_text(svrf_at(keys,3)),"NAME");
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !separator(p,nonl(p,i+1)) && field_starts_statement(p,i);
}

static int left_operand(const Parser *p,size_t op,int can_be_name) {
    static const char *const modifiers[]={"SINGULAR","ENDPOINT","CONNECTED","LVSCAREFUL",NULL};
    static const char *const by[]={"BY",NULL},*const parity[]={"EVEN","ODD",NULL};
    static const char *const holes[]={"EMPTY","INNER","SINGULAR","ALSO","PRECISE",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op,"BY") ||
        separator(p,op+1) || field_definition(p,op)) return 0;
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if (!h) end=op+1;
    size_t left=nonl(p,end);
    if (at(p,op,"SIZE")) return measure_key(p,left,by);
    if (at(p,op,"COPY")) return !can_expr(p,left) || field_definition(p,left) ||
        (left!=end && statement_head(p,left));
    if (at(p,op,"RECTANGLE") || (h && !strcmp(h->name,"NOT RECTANGLE")))
        return rectangle_postfix(p,end);
    if (h && h->kind==H_SELECTION) {
        /* Bounds and HOLES flags can precede a prefix selection's own layer. */
        size_t stop=end;
        for (;;) {
            if (has(p,left,F_COMPARISON_SYMBOLS)) {
                stop=measure_scalar_end(p,nonl(p,left+1),statement_head);
                if (stop==SIZE_MAX) return 1;
            } else if (at(p,op,"HOLES") && measure_key(p,left,holes)) stop=left+1;
            else break;
            left=nonl(p,stop);
        }
        if (stop==end && !at(p,end-1,"HOLES") && !at(p,end-1,"DONUT")) return 0;
        return measure_atom_end(p,left)==SIZE_MAX || field_definition(p,left) ||
               statement_head(p,left) || (left!=stop && infix_line(p,left));
    }
    if (at(p,op,"ANGLE")) return has(p,left,F_COMPARISON_SYMBOLS);
    if ((h && h->kind==H_PRIMARY) || (!has(p,op,F_INFIX_BP) && !at(p,op,"NET") &&
        !(h && at(p,op,"WITH")))) return 0;
    /* Count operands after the entire operator, not after its first word. */
    if (!h && at(p,op,"NOT") && has(p,left,F_PREFIX_BOOLEAN_OPS) && !separator(p,left+1) &&
        !field_definition(p,left)) {
        op=left;
        left=nonl(p,op+1);
    }
    int comparison=has(p,left,F_COMPARISON_SYMBOLS);
    if (h && (h->kind==H_WIDTH || !strcmp(h->name,"NOT ANGLE"))) return comparison;
    if (at(p,op,"AND") && comparison) return 1;
    if (!can_expr(p,left) || field_definition(p,left)) return 0;
    if (!can_be_name || !field_starts_statement(p,op) || statement_head(p,left)) return 1;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit) return 1;
    if (at(p,op,"INTERACT") && measure_key(p,right,parity)) return 1;
    if (p->t[right].tag==T_NL) {
        right=nonl(p,right);
        if (right>=p->limit || p->t[right].a.column<=p->t[op].a.column || infix_line(p,right)) return 1;
    }
    /* A polygon-count AND needs just one input layer. */
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 0;
    return !can_expr(p,right) || field_definition(p,right) || statement_head(p,right) ||
           measure_key(p,right,modifiers);
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1,sep;
    while (separator(p,sep=nonl(p,end))) {
        size_t next=nonl(p,sep+1);
        if (!part(p,next)) break;
        /* An attached, dangling separator must not claim the next statement. */
        if (p->t[end-1].b.byte==p->t[sep].a.byte && p->t[sep].b.byte!=p->t[next].a.byte &&
            (field_definition(p,next) || statement_head(p,next) || left_operand(p,measure_atom_end(p,next),1))) break;
        end=next+1;
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) return left_operand(p,measure_atom_end(p,i),0);
    if (!part(p,i)) return 0;
    size_t end=local_name_end(p,i);
    if (separator(p,nonl(p,end))) return 0;
    return field_definition(p,i) || statement_head(p,i) || left_operand(p,end,p->t[i].tag!=T_NUM);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop!=SIZE_MAX ? stop : end+1;
        } else if (part(p,end)) end=local_name_end(p,end);
        else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *multiplier_name(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
        issue(p,i,"Expected a SPICE multiplier name");
    size_t end=local_name_end(p,i),sep=nonl(p,end);
    if (separator(p,sep)) issue(p,sep,"Incomplete qualified SPICE multiplier name");
    for (size_t j=i;j<end;j++) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word))
            issue(p,j,"Unterminated SPICE multiplier name");
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size))
            issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_lvs_spice_multiplier(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    while (!boundary(p,i=nonl(p,p->i)))
        add(p->d,args,multiplier_name(p,i));
    p->window=outer;
}

void validate_lvs_spice_multiplier(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",
                   lit("LVS SPICE MULTIPLIER NAME requires at least 1 argument(s)"),
                   SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty SPICE multiplier name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}
