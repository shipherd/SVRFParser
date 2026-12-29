#include "directive_scalars.h"
#include "typed_directives.h"

enum { TEXT_ATTRIBUTE=1, OASIS_NAMES };

int layout_property_text_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,1)),"PROPERTY") ||
        !equals(svrf_text(svrf_at(words,2)),"TEXT")) return 0;
    if (count==3) return TEXT_ATTRIBUTE;
    return equals(svrf_text(svrf_at(words,3)),"OASIS") ? OASIS_NAMES : 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static size_t property_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while (end<p->limit) {
        size_t sep=nonl(p,end);
        if (separator(p,sep)) {
            /* A trailing separator cannot borrow the next statement's name. */
            if (!part(p,sep+1) || (p->t[end-1].b.byte==p->t[sep].a.byte &&
                                   p->t[sep].b.byte!=p->t[sep+1].a.byte)) return sep;
            end=sep+2;
        } else if (p->t[end-1].tag!=T_STR && p->t[end-1].b.byte==p->t[end].a.byte &&
                   (p->t[end].tag==T_ID || p->t[end].tag==T_NUM || at(p,end,".") || at(p,end,"/") ||
                    at(p,end,"\\") || at(p,end,"-") || at(p,end,"+") || at(p,end,"*") ||
                    at(p,end,"~") || at(p,end,"$") || at(p,end,"?"))) end++;
        else break;
    }
    return end;
}

static int postfix(const Parser *p,size_t i) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (measure_key(p,i,size)) return measure_key(p,nonl(p,i+1),by);
    return (has(p,i,F_MEASUREMENT_OPS) || at(p,i,"AND")) && !separator(p,i+1) &&
           !field_definition(p,i) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

/* A counted AND has just one input, even when its comparison wraps. */
static int counted_and(const Parser *p,size_t op) {
    static const char *const conjunction[]={"AND",NULL};
    if (!measure_key(p,op,conjunction)) return 0;
    size_t left=nonl(p,op+1),end=measure_atom_end(p,left);
    return end<p->limit && !field_starts_statement(p,left) && has(p,nonl(p,end),F_COMPARISON_SYMBOLS);
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count inputs after the full operator, not inside a nested right operand. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    if (at(p,i,"(")) {
        static const char *const negation[]={"NOT",NULL};
        size_t end=measure_atom_end(p,i);
        return end!=SIZE_MAX && !counted_and(p,end) &&
               (postfix(p,end) || measure_key(p,end,negation) || scalar_boundary(p,i,0));
    }
    if (!part(p,i)) return scalar_boundary(p,i,0);
    size_t end=property_end(p,i);
    if (separator(p,end)) return 0;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    if (end!=i+1 && measure_atom_end(p,i)!=end) return 0;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) {
        if (at(p,end,"NOT")) {
            size_t op=nonl(p,end+1);
            if (has(p,op,F_MEASUREMENT_OPS) && !separator(p,op+1) && !field_definition(p,op))
                return postfix(p,op);
        }
        return !prefix_operation(p,end) && !counted_and(p,end);
    }
    /* Scalar lookahead sees a bare keyword before a wrapped qualifier. */
    int wrapped_head=end>i+1 && p->t[i+1].tag==T_NL && field_starts_statement(p,i);
    return postfix(p,end) || (!wrapped_head && scalar_boundary(p,i,0));
}

static void issue(Parser *p,size_t i,size_t site,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close>=p->limit) {
                p->i=end;
                reject_bracket_field(p,lit("A text property"));
            }
            end=close+1;
        } else if (at(p,end,"(")) {
            size_t next=measure_atom_end(p,end);
            end=next==SIZE_MAX ? end+1 : next;
        } else end=part(p,end) ? property_end(p,end) : end+1;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,site,lit(message));
}

static V *property_name(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) issue(p,i,i,"Expected an OASIS property name");
    size_t end=property_end(p,i);
    if (separator(p,end)) issue(p,i,end,"Incomplete OASIS property name");
    for (size_t j=i;j<end;j++) {
        if (p->t[j].tag==T_STR) {
            Str quoted=raw(p,j);
            if (!closed_quoted_field(quoted)) issue(p,i,j,"Unterminated OASIS property name");
            if (end>i+1 && quoted.size==2) issue(p,i,j,"Empty OASIS property name component");
            continue;
        }
        if (at(p,j,"+") || at(p,j,"*") || at(p,j,"$") || at(p,j,"~") || at(p,j,"?") ||
            (p->t[j].tag==T_ID && memchr(raw(p,j).data,'?',raw(p,j).size)))
            issue(p,i,j,"Quote operators in an OASIS property name");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_layout_property_text(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (kind==OASIS_NAMES) {
        while (!boundary(p,i)) {
            add(p->d,args,property_name(p,i));
            i=nonl(p,p->i);
        }
    } else if (!boundary(p,i)) {
        int negative=at(p,i,"-");
        size_t j=negative || at(p,i,"+") ? nonl(p,i+1) : i;
        if (j>=p->limit || p->t[j].tag!=T_NUM || (j!=i && boundary(p,j)))
            issue(p,i,i,"Expected a numeric text attribute");
        p->i=j+1;
        Str digits=raw(p,j);
        V *number=numv(p->d,negative ? join(p->d,lit("-"),digits) : digits);
        add(p->d,args,measure_item(p,N_NumberLiteral,"value",number,i));
        i=nonl(p,p->i);
        if (!boundary(p,i)) issue(p,i,i,"Unexpected field after LAYOUT PROPERTY TEXT");
    }
    p->window=outer;
}

void validate_layout_property_text(Doc *d,V *n,int kind) {
    const V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",
                   kind==OASIS_NAMES ? lit("Expected an OASIS property name") : lit("Expected a numeric text attribute"),
                   SVRF_ERROR,svrf_node_span(n));
    } else if (kind==TEXT_ATTRIBUTE) {
        V *item=(V *)svrf_at(args,0);
        double value;
        if (!integral_literal(d,item) || (known_scalar(d,item,&value) && (value<=0 || !is_integer(value))))
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer text attribute"),
                       SVRF_ERROR,svrf_value_span(item));
    } else {
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *item=svrf_at(args,i);
            if (is_node(item,N_StringLiteral) && !svrf_text(svrf_field(item,"value")).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty OASIS property name"),
                           SVRF_ERROR,svrf_value_span(item));
        }
    }
}
