#include "directive_scalars.h"
#include "layer_fields.h"
#include "typed_directives.h"

enum { ORDER_PRIORITY=1, ORDER_TERMINATE };

int drc_check_order_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"DRC") ||
        !equals(svrf_text(svrf_at(words,count-1)),"CHECK")) return 0;
    Str action=svrf_text(svrf_at(words,1));
    if (count==3) return equals(action,"PRIORITIZE") ? ORDER_PRIORITY : 0;
    return equals(action,"TERMINATE") && equals(svrf_text(svrf_at(words,2)),"EXECUTIVE") ?
           ORDER_TERMINATE : 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int postfix(const Parser *p,size_t op) {
    if (op>=p->limit || separator(p,op+1) || field_definition(p,op)) return 0;
    size_t next=nonl(p,op+1);
    if (at(p,op,"SIZE")) return at(p,next,"BY") && !separator(p,next+1) && !field_definition(p,next);
    return (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && has(p,next,F_COMPARISON_SYMBOLS);
}

static int prefix_operation(const Parser *p,size_t op) {
    if (at(p,op,"NOT")) {
        size_t next=nonl(p,op+1);
        if (has(p,next,F_MEASUREMENT_OPS) && !separator(p,next+1) && !field_definition(p,next))
            return !postfix(p,next);
    }
    if (!field_starts_statement(p,op)) return 0;
    /* Count operands after the complete head. A counted AND only needs one. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX && !field_starts_statement(p,right) &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) && !field_definition(p,right);
}

static size_t selector_end(const Parser *p,size_t i) {
    size_t end=group_field_end(p,i);
    if (end==i) {
        if (at(p,i,"(") && postfix(p,measure_atom_end(p,i))) return SIZE_MAX;
        return at(p,i,"{") || scalar_boundary(p,i,0) ? SIZE_MAX : i;
    }
    /* Each side of a spaced or wrapped qualifier can be a compact pattern. */
    for (;;) {
        int attached=separator(p,end-1);
        size_t sep=attached ? end-1 : nonl(p,end);
        if (!separator(p,sep)) break;
        size_t j=nonl(p,sep+1);
        if (!part(p,j) && !at(p,j,"?") && !at(p,j,"*")) return sep+1;
        size_t tail=group_field_end(p,j);
        if (p->t[sep].b.byte!=p->t[j].a.byte) {
            /* Don't complete a dangling qualifier with a separate statement. */
            if (field_definition(p,j))
                return !attached && j==sep+1 && field_definition(p,i) ? SIZE_MAX : sep+1;
            int detached=attached || j!=sep+1;
            if (tail==j+1 && (detached || can_expr(p,tail)) &&
                (field_starts_statement(p,j) || (detached && infix_at(p,j)))) return sep+1;
        }
        end=tail;
    }
    if (field_definition(p,i)) return SIZE_MAX;
    if (!part(p,i) || measure_atom_end(p,i)!=end) return end;
    if (end==i+1 && p->t[i].tag==T_ID && field_starts_statement(p,i))
        return layer_field_boundary(p,i,1) ? SIZE_MAX : end;
    if (end>=p->limit || p->t[end].tag!=T_ID) return end;
    /* An operator starting a compact pattern is not an infix word. */
    if (end+1<p->limit && p->t[end+1].tag==T_SYM && group_field_end(p,end)>end+1) return end;
    if (infix_at(p,i)) return prefix_operation(p,end) ? end : SIZE_MAX;
    return postfix(p,end) || scalar_boundary(p,i,0) ? SIZE_MAX : end;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i,tail;
    while ((tail=selector_end(p,end))!=SIZE_MAX) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) tail=close+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) tail=stop;
        }
        end=nonl(p,tail>end ? tail : end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

void parse_drc_check_order(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i),end=selector_end(p,i);
        if (end==SIZE_MAX) return;
        size_t j=i;
        while (j<end && at(p,j,".")) j++;
        if (j==end) issue(p,i,"Expected a rule or group name");
        if (at(p,end-1,":") || at(p,end-1,"::"))
            issue(p,end-1,"Incomplete qualified check name");
        for (;j<end;j++)
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
                issue(p,j,"Unterminated quoted selection name");
        p->i=end;
        if (kind==ORDER_TERMINATE && end==i+1 && p->t[i].tag==T_ID && at(p,i,"EMPTY"))
            add(d,args,measure_option(p,"EMPTY",list(d),i));
        else
            add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,pack(p,i,end,0,1,0)),i));
    }
}

void validate_drc_check_order(Doc *d,V *n,int kind) {
    (void)kind;
    validate_selection(d,n,SELECT_NAMES,NULL,NULL);
}
