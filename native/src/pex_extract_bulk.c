#include "measurement_fields.h"
#include "typed_directives.h"

int pex_extract_bulk_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"EXTRACT") && equals(svrf_text(svrf_at(words,2)),"BULK");
}

static int attached(const Parser *p,size_t i) {
    return p->t[i-1].b.byte==p->t[i].a.byte;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,"::") || (at(p,i,":") && attached(p,i));
}

static size_t bulk_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while (qualifier(p,end)) {
        if (!part(p,end+1) || (attached(p,end) && !attached(p,end+1))) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i,int in_selectors) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    /* Neither IDEAL nor an attached pin is a layer operand of a following AND. */
    if (in_selectors && at(p,i,"IDEAL") && !qualifier(p,i+1)) return field_definition(p,i);
    int attached_pin=in_selectors && i && at(p,i-1,":") && attached(p,i);
    Parser view=*p;
    view.i=i;
    return field_definition(p,i) || (!attached_pin && next_layer_infix(&view)) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        /* A command-shaped component of a qualified name is not a new statement. */
        end=nonl(p,part(p,end) ? bulk_name_end(p,end) : end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *selector(Parser *p,size_t start) {
    Doc *d=p->d;
    int pin=at(p,start,":");
    size_t i=pin ? nonl(p,start+1) : start;
    const char *expected=pin ? "Expected a bulk pin name" : "Expected a bulk selector or IDEAL";
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)) issue(p,i,expected);
    size_t end=bulk_name_end(p,i);
    if (qualifier(p,end)) issue(p,end,"Incomplete qualified bulk name");
    int bare=end==i+1;
    /* A separate pin prefix must not join this name to the next definition. */
    if (!at(p,nonl(p,end),":") && boundary(p,i,1)) issue(p,i,expected);
    if (pin && bare && at(p,i,"IDEAL")) issue(p,i,"Expected a pin name before IDEAL");
    p->i=end;
    if (!pin && bare && (at(p,i,"ALL") || at(p,i,"IDEAL")))
        return measure_option(p,at(p,i,"ALL") ? "ALL" : "IDEAL",list(d),i);
    V *value;
    if (bare && p->t[i].tag==T_STR) {
        value=measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    } else if (pin) {
        value=measure_item(p,N_TraceName,"name",strv(d,pack(p,i,end,0,0,0)),i);
    } else {
        Str raw_name=pack(p,i,end,0,0,0),name=pack(p,i,end,0,1,1);
        V *text=equal(name,raw_name) ? strv(d,name) : spelled_str(d,name,raw_name,range(p,i,end),0);
        value=measure_item(p,N_LayerRef,"name",text,i);
    }
    if (!pin) return value;
    V *args=list(d);
    add(d,args,value);
    return measure_option(p,":",args,start);
}

void parse_pex_extract_bulk(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    int all=0;
    for (;;) {
        size_t i=nonl(p,p->i);
        V *item=selector(p,i);
        Str option=svrf_text(get(item,"kind"));
        if (equals(option,"IDEAL")) {
            if (!svrf_count(args)) issue(p,i,"Expected a bulk selector before IDEAL");
            add(p->d,args,item);
            break;
        }
        if (all || (svrf_count(args) && equals(option,"ALL")))
            issue(p,i,"ALL cannot be combined with other bulk selectors");
        all=equals(option,"ALL");
        add(p->d,args,item);
    }
    size_t i=nonl(p,p->i);
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field after PEX EXTRACT BULK");
    p->window=outer;
}

void validate_pex_extract_bulk(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i+1<svrf_count(args);i++) {
        const V *item=svrf_at(args,i);
        int pin=is_node(item,N_GeometryOption);
        if (pin && equals(svrf_text(svrf_field(item,"kind")),"ALL")) {
            diagnostic(d,"semantic.pex.deprecated_bulk_all",lit("Deprecated bulk selector ALL is ignored"),
                       d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(item));
            continue;
        }
        const V *name=pin ? svrf_at(svrf_field(item,"arguments"),0) : item;
        if (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",
                       lit(pin ? "Expected a nonempty pin name" : "Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(name));
    }
}
