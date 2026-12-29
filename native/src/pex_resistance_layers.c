#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

int pex_resistance_layers_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=4 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"RESISTANCE")) return 0;
    Str action=svrf_text(svrf_at(words,2)),target=svrf_text(svrf_at(words,3));
    return (equals(action,"BAR") && equals(target,"VIA")) ||
           (equals(action,"OPEN") && equals(target,"LAYER"));
}

static size_t layer_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        /* Keep a dangling qualifier separate from the next definition. */
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int statement_head(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    size_t next=nonl(p,i+1);
    if (at(p,next,":") || at(p,next,"::")) return 0;
    if (at(p,i,"MASK")) return manual_at(p,i,&next)!=NULL;
    return field_starts_statement(p,i);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || field_definition(p,op)) return 0;
    if (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || statement_head(p,end);
    }
    return 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count complete operands after the entire operation head, including qualified names. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t op=measure_atom_end(p,i);
        return postfix(p,op) || (op<p->limit && p->t[op].tag==T_ID && has(p,op,F_INFIX_BP) &&
               !at(p,op,"BY") && !at(p,op+1,":") && !at(p,op+1,"::") && !field_definition(p,op));
    }
    Tag tag=p->t[i].tag;
    if (!part(p,i)) return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    size_t end=layer_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (statement_head(p,i) || postfix(p,end)) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    if (at(p,end,"NOT")) {
        size_t op=nonl(p,end+1);
        if (has(p,op,F_MEASUREMENT_OPS) && !at(p,op+1,":") && !at(p,op+1,"::") && !field_definition(p,op))
            return postfix(p,op);
    }
    return tag==T_NUM || !prefix_operation(p,end);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) end=stop-1;
        } else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=layer_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *layer_name(Parser *p,size_t i) {
    size_t end=layer_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified layer name"));
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,lit("Unterminated layer name"));
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) issue(p,j,lit("Quote wildcard layer names"));
    }
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str name=pack(p,i,end,0,1,1),source=pack(p,i,end,0,0,0);
    V *value=equal(name,source) ? strv(d,name) : spelled_str(d,name,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_resistance_layers(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *layers=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (!boundary(p,i)) {
        if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
            issue(p,i,join(p->d,lit("Expected a layer name in "),lit(command)));
        add(p->d,layers,layer_name(p,i));
        i=nonl(p,p->i);
    }
    if (!svrf_count(layers)) issue(p,i,join(p->d,lit("Expected a layer name in "),lit(command)));
    p->window=outer;
}

void validate_pex_resistance_layers(Doc *d,V *n,int kind) {
    (void)kind;
    const V *layers=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(layers);i++) {
        const V *layer=svrf_at(layers,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(layer));
    }
}
