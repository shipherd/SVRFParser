#include "measurement_fields.h"
#include "typed_directives.h"

int lvs_selection_boundary(const Parser *p,size_t i,int seed);

int lvs_device_selection_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    if (svrf_count(keys)!=6 || !equals(svrf_text(svrf_at(keys,0)),"LVS") ||
        !equals(svrf_text(svrf_at(keys,2)),"DEVICE") || !equals(svrf_text(svrf_at(keys,3)),"BY") ||
        !equals(svrf_text(svrf_at(keys,4)),"SEED") || !equals(svrf_text(svrf_at(keys,5)),"LAYER")) return 0;
    Str action=svrf_text(svrf_at(keys,1));
    return equals(action,"SELECT") || equals(action,"UNSELECT");
}

static void bad_field(Parser *p,size_t i,Str message) {
    /* A new statement can start on the same row as the malformed field. */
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

void parse_lvs_device_selection(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    V *layers=get(n,"arguments");
    size_t i;
    while ((i=nonl(p,p->i))<p->limit) {
        Tag tag=p->t[i].tag;
        if (tag==T_PP || tag==T_AT || tag==T_END || at(p,i,"}")) break;
        /* Check qualifiers before field_definition can look across a newline. */
        size_t end=i+1;
        while ((tag==T_ID || tag==T_STR) && (at(p,end,":") || at(p,end,"::"))) {
            if (!part(p,end+1))
                bad_field(p,end,join(p->d,lit("Expected a seed layer name in "),lit(command)));
            end+=2;
        }
        if (lvs_selection_boundary(p,i,1)) break;
        if (at(p,i,"[")) {
            p->i=i;
            p->window.ceiling=p->limit;
            reject_bracket_field(p,join(p->d,lit("A seed layer name in "),lit(command)));
        }
        if (tag!=T_ID && tag!=T_STR)
            bad_field(p,i,join(p->d,lit("Expected a seed layer name in "),lit(command)));
        p->i=end;
        int quoted=tag==T_STR && end==i+1;
        Str id=pack(p,i,end,0,1,1);
        V *value=end==i+1 ? strv(p->d,id) : spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
        add(p->d,layers,measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",value,i));
    }
    if (!svrf_count(layers))
        bad_field(p,i,join(p->d,lit(command),lit(" requires a seed layer name")));
}

void validate_lvs_device_selection(Doc *d,V *n,int kind) {
    (void)kind;
    const V *layers=svrf_field(n,"arguments");
    /* Named layer references are resolved by the caller in the active scope. */
    for (size_t i=0;i<svrf_count(layers);i++) {
        const V *layer=svrf_at(layers,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty seed layer name"),
                       SVRF_ERROR,svrf_node_span(layer));
    }
}
