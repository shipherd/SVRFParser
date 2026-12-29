#include "directive_scalars.h"
#include "typed_directives.h"

static const char *const operations[]={"DEN","NAR","DFMRDB",NULL};

int drc_rdb_select_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"DRC") ||
        !equals(svrf_text(svrf_at(words,2)),"RDB")) return 0;
    Str action=svrf_text(svrf_at(words,1));
    return equals(action,"SELECT") || equals(action,"UNSELECT");
}

void reject_drc_rdb_select_prefix(Parser *p) {
    size_t i=p->i,end=i+2;
    if (end>=p->limit || p->t[i].tag!=T_ID || !at(p,i+1,":") ||
        p->t[i].b.byte!=p->t[i+1].a.byte || p->t[i+1].b.byte==p->t[end].a.byte) return;
    const ManualCommand *m=manual_at(p,i+2,&end);
    if (m && (!strcmp(m->name,"DRC SELECT RDB") || !strcmp(m->name,"DRC UNSELECT RDB"))) {
        p->recovery_stop=i+2;
        syntax_at(p,i+1,lit("Unexpected label before RDB selection"));
    }
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int postfix(const Parser *p,size_t i) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (measure_key(p,i,size)) return measure_key(p,nonl(p,i+1),by);
    return (has(p,i,F_MEASUREMENT_OPS) || at(p,i,"AND")) && !separator(p,i+1) &&
           !field_definition(p,i) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static int operand_boundary(const Parser *p,size_t i) {
    if (scalar_boundary(p,i,0)) return 1;
    size_t op=measure_atom_end(p,i);
    return op<p->limit && postfix(p,op);
}

static size_t selector_name_end(const Parser *p,size_t i) {
    /* A qualifier can connect two compact patterns across spaces or comments. */
    size_t end=group_field_end(p,i);
    if (end==i) return i;
    for (;;) {
        int attached=separator(p,end-1);
        size_t sep=attached ? end-1 : nonl(p,end);
        if (!separator(p,sep)) return end;
        size_t j=nonl(p,sep+1);
        if (!part(p,j) && !at(p,j,"?") && !at(p,j,"*")) return sep+1;
        if (p->t[sep].b.byte!=p->t[j].a.byte) {
            /* A dangling separator cannot borrow the next statement's first token. */
            if (attached || j!=sep+1) {
                if (operand_boundary(p,j)) return sep+1;
            } else if (can_expr(p,j+1) && field_starts_statement(p,j) && !operand_boundary(p,j+1))
                return sep+1;
        }
        end=group_field_end(p,j);
    }
}

static int prefix_operation(const Parser *p,size_t op) {
    if (at(p,op,"NOT")) {
        size_t next=nonl(p,op+1);
        if (has(p,next,F_MEASUREMENT_OPS) && !separator(p,next+1) && !field_definition(p,next))
            return !postfix(p,next);
    }
    if (!field_starts_statement(p,op)) return 0;
    /* Count inputs after the whole operator, not the first word of its head. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static size_t selector_end(const Parser *p,size_t i) {
    static const char *const other_postfix[]={"COPY","NET","WITH",NULL};
    size_t end=selector_name_end(p,i);
    if (end==i) {
        if (at(p,i,"(") && field_definition(p,nonl(p,i+1))) return i;
        return at(p,i,"{") || operand_boundary(p,i) ? SIZE_MAX : i;
    }
    if (separator(p,end-1)) return end;
    if (field_definition(p,i)) return SIZE_MAX;
    if (!part(p,i) || measure_atom_end(p,i)!=end) return end;
    if (end==i+1 && p->t[i].tag==T_ID && field_starts_statement(p,i)) return SIZE_MAX;
    if (end>=p->limit || p->t[end].tag!=T_ID || group_field_end(p,end)!=end+1) return end;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return prefix_operation(p,end) ? end : SIZE_MAX;
    return postfix(p,end) || (measure_key(p,end,other_postfix) && scalar_boundary(p,i,0)) ? SIZE_MAX : end;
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

void parse_drc_rdb_select(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i),end=selector_end(p,i);
        if (end==SIZE_MAX) return;
        int op=end==i+1 ? measure_key(p,i,operations) : 0;
        if (op) {
            p->i=end;
            add(d,args,measure_option(p,operations[op-1],list(d),i));
            continue;
        }
        if (!svrf_count(args)) issue(p,i,"Expected DEN, NAR or DFMRDB");
        size_t j=i;
        while (j<end && at(p,j,".")) j++;
        if (j==end) issue(p,i,"Expected a rule or group name");
        for (;j<end;j++) {
            if (separator(p,j) && (j==i || j==end-1 || separator(p,j-1)))
                issue(p,j,"Incomplete qualified check name");
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
                issue(p,j,"Unterminated quoted selection name");
        }
        p->i=end;
        add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,pack(p,i,end,0,1,0)),i));
    }
}

void validate_drc_rdb_select(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    int names=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) {
            if (names) diagnostic(d,"semantic.rule_selection.option_order",
                                  lit("RDB operations must precede the names"),SVRF_ERROR,svrf_value_span(arg));
        } else {
            names=1;
            if (!svrf_text(svrf_field(arg,"value")).size)
                diagnostic(d,"semantic.rule_selection.empty_name",lit("Expected a nonempty rule or group name"),
                           SVRF_ERROR,svrf_value_span(arg));
        }
    }
    if (!names) diagnostic(d,"semantic.directive.missing_argument",lit("Expected an RDB operation and a rule or group name"),
                           SVRF_ERROR,svrf_node_span(n));
}
