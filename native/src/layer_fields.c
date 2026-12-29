#include "layer_fields.h"
#include <string.h>

size_t layer_field_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        /* A dangling qualifier cannot take the following statement's name. */
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           field_starts_statement(p,i);
}

int layer_field_boundary(const Parser *p,size_t i,int allow_prefix) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    if (!part(p,i)) return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    size_t end=layer_field_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    size_t stop;
    if (field_definition(p,i) || (statement_head(p,i) &&
        !(allow_prefix && at(p,i,"MASK") && !manual_at(p,i,&stop)))) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    /* Keep the last list item before a complete prefix operation. */
    if (!allow_prefix) return 1;
    size_t op=name_end(p,i),left=nonl(p,op+1),right=measure_atom_end(p,left);
    return !field_starts_statement(p,op) || statement_head(p,left) || right>=p->limit ||
           !can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right);
}

void layer_field_issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!layer_field_boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) end=stop-1;
        } else if (part(p,end)) end=layer_field_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

V *layer_field_operand(Parser *p,size_t i,int tag) {
    Doc *d=p->d;
    if (!part(p,i) || (tag && p->t[i].tag==T_NUM))
        layer_field_issue(p,i,tag ? "Expected an ELAYER tag" : "Expected a layer name or number");
    size_t end=layer_field_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) layer_field_issue(p,end,"Incomplete qualified name");
    if (p->t[i].tag==T_NUM) {
        Str digits=layer_digits(raw(p,i));
        if (end!=i+1 || !digits.size) layer_field_issue(p,i,"Expected an integer layer number");
        p->i=end;
        return measure_item(p,N_NumberLiteral,"value",numv(d,digits),i);
    }
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) layer_field_issue(p,j,"Unterminated name");
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) layer_field_issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str source=pack(p,i,end,0,0,0);
    if (tag) return measure_item(p,N_TraceName,"name",strv(d,source),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,source) ? strv(d,name) : spelled_str(d,name,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

V *layer_field_signed(Parser *p,size_t i,const char *message) {
    Doc *d=p->d;
    size_t j=at(p,i,"-") || at(p,i,"+") ? nonl(p,i+1) : i;
    if (j<p->limit && p->t[j].tag==T_NUM) {
        if (j!=i && layer_field_boundary(p,j,1)) layer_field_issue(p,i,message);
        Str digits=raw(p,j);
        if (at(p,i,"-")) digits=join(d,lit("-"),digits);
        p->i=j+1;
        return measure_item(p,N_NumberLiteral,"value",numv(d,digits),i);
    }
    return layer_field_operand(p,i,0);
}
