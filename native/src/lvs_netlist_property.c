#include "measurement_fields.h"
#include "typed_directives.h"

int lvs_netlist_property_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"NETLIST") &&
           equals(svrf_text(svrf_at(words,2)),"PROPERTY");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static size_t local_name_end(const Parser *p,size_t i) {
    /* Leave a dangling qualifier on this statement, not on the next definition. */
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!at(p,sep,":") && !at(p,sep,"::")) return i+1;
        i=nonl(p,sep+1);
        if (!part(p,i) || (i!=sep+1 && (field_starts_statement(p,i) || infix_at(p,i)))) return sep;
    }
}

static int measure_word(const Parser *p,size_t i) {
    return at(p,i,"AREA") || at(p,i,"LENGTH") || at(p,i,"PERIMETER");
}

static int postfix_measure(const Parser *p,size_t i) {
    return measure_word(p,i) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static int qualified(const Parser *p,size_t i) {
    size_t sep=nonl(p,i+1);
    return at(p,sep,":") || at(p,sep,"::");
}

static int prefix_boolean(const Parser *p,size_t op) {
    if (!has(p,op,F_PREFIX_BOOLEAN_OPS) || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op) || !field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    if (left<p->limit && p->t[left].tag==T_ID && !qualified(p,left) && field_starts_statement(p,left))
        return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit) return 0;
    if (at(p,op,"AND") && has(p,nonl(p,right),F_COMPARISON_SYMBOLS)) return 1;
    if (head && head->kind==H_EDGE && p->t[right].tag==T_NL) {
        right=nonl(p,right);
        if (right>=p->limit || infix_line(p,right)) return 0;
    }
    return measure_atom_end(p,right)!=SIZE_MAX && !field_definition(p,right) &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           (qualified(p,right) || !field_starts_statement(p,right));
}

static int boundary(const Parser *p,size_t i,int first_property) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && (postfix_measure(p,end) ||
               (has(p,end,F_INFIX_BP) && !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end)));
    }
    if (!part(p,i)) return 0;
    size_t tail=local_name_end(p,i);
    if (at(p,tail,":") || at(p,tail,"::")) return 0;
    if (field_definition(p,i) || postfix_measure(p,tail)) return 1;
    if (infix_at(p,i)) {
        size_t op=tail;
        if (at(p,tail,"NOT")) {
            op=nonl(p,tail+1);
            if (measure_word(p,op) && !at(p,op+1,":") && !at(p,op+1,"::")) return postfix_measure(p,op);
        }
        /* Only the required property takes precedence over a multi-input infix operation. */
        if (!first_property || p->t[i].tag==T_NUM || !prefix_boolean(p,op)) return 1;
    }
    if (p->t[i].tag!=T_ID || tail!=i+1) return 0;
    /* A measurement spelling can name a property. A selection needs a bound. */
    if (measure_word(p,i)) {
        size_t next=nonl(p,i+1),end=measure_atom_end(p,next);
        return has(p,end==SIZE_MAX ? next : nonl(p,end),F_COMPARISON_SYMBOLS);
    }
    return field_starts_statement(p,i);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *literal_name(Parser *p,size_t i,const char *message,int enclosed) {
    if (!part(p,i)) issue(p,i,message);
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Expected a qualified name");
    if ((end==i+1 && p->t[i].tag==T_NUM) || (enclosed && !at(p,nonl(p,end),")") && boundary(p,i,0)))
        issue(p,i,message);
    p->i=end;
    if (end==i+1 && p->t[i].tag==T_STR)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_lvs_netlist_property(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    size_t i=nonl(p,p->i);
    if (boundary(p,i,0)) return;
    V *args=get(n,"arguments");
    V *type=literal_name(p,i,"Expected a device component type",0),*model=NULL;
    size_t opening=nonl(p,p->i);
    if (at(p,opening,"(") && !boundary(p,opening,0)) {
        p->i=opening+1;
        model=literal_name(p,nonl(p,p->i),"Expected a component subtype",1);
        if (!field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after a component subtype");
    }
    V *selector=node(p->d,N_DeviceSelector,range(p,i,p->i));
    field(selector,"component_type",type);
    field(selector,"component_subtype",model);
    add(p->d,args,selector);
    while (!boundary(p,i=nonl(p,p->i),svrf_count(args)==1))
        add(p->d,args,literal_name(p,i,"Expected a device property name",0));
}

static void check_name(Doc *d,const V *value) {
    if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty device or property name"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_lvs_netlist_property(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (svrf_count(args)<2) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a device and at least one property"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    const V *selector=svrf_at(args,0);
    check_name(d,svrf_field(selector,"component_type"));
    check_name(d,svrf_field(selector,"component_subtype"));
    for (size_t i=1;i<svrf_count(args);i++) check_name(d,svrf_at(args,i));
}
