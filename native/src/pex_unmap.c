#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

int pex_unmap_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"UNMAP");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i,int named) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    /* A complete prefix operation can follow the last layer on the same row. */
    size_t op=name_end(p,i);
    if (!named || !field_starts_statement(p,op)) return 1;
    size_t right=measure_atom_end(p,nonl(p,op+1));
    return right>=p->limit || !can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    for (;;) {
        size_t stop=part(p,end) ? local_name_end(p,end) : end+1;
        if (part(p,end) && (at(p,stop,":") || at(p,stop,"::"))) stop++;
        else if (boundary(p,end,0)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) stop=close+1;
        }
        end=nonl(p,stop);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *layer_name(Parser *p,size_t i,size_t end) {
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated layer name");
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1),source=pack(p,i,end,0,0,0);
    V *value=equal(id,source) ? strv(d,id) : spelled_str(d,id,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_unmap(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *layers=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (i<p->limit) {
        int named=p->t[i].tag==T_ID || p->t[i].tag==T_STR;
        size_t end=named ? local_name_end(p,i) : i+1;
        /* Reject a dangling qualifier before definition lookahead crosses a row. */
        if (named && (at(p,end,":") || at(p,end,"::"))) issue(p,end,"Incomplete qualified layer name");
        if (boundary(p,i,named)) break;
        if (!named) issue(p,i,"Expected a layer name in PEX UNMAP");
        add(p->d,layers,layer_name(p,i,end));
        i=nonl(p,p->i);
    }
    if (!svrf_count(layers)) issue(p,i,"Expected a layer name in PEX UNMAP");
    p->window=outer;
}

void validate_pex_unmap(Doc *d,V *n,int kind) {
    (void)kind;
    const V *layers=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(layers);i++) {
        const V *layer=svrf_at(layers,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(layer));
    }
}
