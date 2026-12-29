#include "measurement_fields.h"
#include "typed_directives.h"

enum { PHOTONICS_LAYER=1, GRATING_LAYER };

int layout_optics_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,2)),"LAYER")) return 0;
    Str mode=svrf_text(svrf_at(words,1));
    return equals(mode,"PHOTONICS") ? PHOTONICS_LAYER : equals(mode,"GRATING") ? GRATING_LAYER : 0;
}

static void bad_field(Parser *p,size_t i,Str message) {
    /* Keep the malformed row, but not a statement that follows it. */
    Parser view=*p;
    view.i=i;
    while (view.i<view.limit) {
        Tag tag=view.t[view.i].tag;
        if (tag==T_NL || tag==T_END || tag==T_PP || tag==T_AT || at(&view,view.i,"}") ||
            field_definition(&view,view.i) || field_starts_statement(&view,view.i) ||
            next_layer_infix(&view)) break;
        view.i++;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=view.i;
    syntax_at(p,i,message);
}

void parse_layout_optics(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i;
    while ((i=nonl(p,p->i))<p->limit) {
        Tag tag=p->t[i].tag;
        /* A dangling qualifier must not claim the next line's definition. */
        size_t end=i+1;
        while ((tag==T_ID || tag==T_STR) && (at(p,end,":") || at(p,end,"::"))) {
            if (!part(p,end+1))
                bad_field(p,end,join(d,lit("Expected a qualified layer name in "),lit(command)));
            end+=2;
        }
        if (field_definition(p,i) || next_layer_infix(p) || (at(p,i,"(") && infix_line(p,i))) break;
        if (at(p,i,"[")) {
            p->i=i;
            p->window.ceiling=p->limit;
            reject_bracket_field(p,join(d,lit("A layer name in "),lit(command)));
        }
        if (at(p,i,"*")) bad_field(p,i,lit("Layer patterns must be quoted"));
        if (tag==T_NUM || (tag==T_SYM && !at(p,i,"}")))
            bad_field(p,i,join(d,lit("Expected an original layer name in "),lit(command)));
        if (tag!=T_ID && tag!=T_STR) break;
        if (tag==T_ID && end==i+1 && (field_starts_statement(p,i) || has(p,i,F_INFIX_BP))) break;
        for (size_t j=i;j<end;j+=2)
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
                bad_field(p,j,lit("Unterminated quoted layer name"));
        p->i=end;
        int quoted=tag==T_STR && end==i+1;
        Str id=pack(p,i,end,0,1,1);
        V *value=end==i+1 ? strv(d,id) : spelled_str(d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
        add(d,args,measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",value,i));
    }
}

void validate_layout_optics(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an original layer name"),
                   SVRF_ERROR,svrf_node_span(n));
    /* The caller resolves non-pattern names against the active layer scope. */
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *layer=svrf_at(args,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_value_span(layer));
    }
}
