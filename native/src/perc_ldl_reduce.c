#include "layer_fields.h"
#include "typed_directives.h"

enum { REDUCE_CELL_LIST=1, REDUCE_TOP_LAYERS };

int perc_ldl_reduce_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=6 || !equals(svrf_text(svrf_at(words,0)),"PERC") ||
        !equals(svrf_text(svrf_at(words,1)),"LDL") ||
        !equals(svrf_text(svrf_at(words,2)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,3)),"REDUCE")) return 0;
    Str key=svrf_text(svrf_at(words,4)),tail=svrf_text(svrf_at(words,5));
    if (equals(key,"CELL") && equals(tail,"LIST")) return REDUCE_CELL_LIST;
    if (equals(key,"TOP") && equals(tail,"LAYERS")) return REDUCE_TOP_LAYERS;
    return 0;
}

static size_t selector_end(const Parser *p,size_t i,int wrap) {
    size_t end=layer_field_end(p,i);
    /* A line may wrap before a qualifier, not after it. */
    while (wrap && end<p->limit && p->t[end].tag==T_NL) {
        size_t sep=nonl(p,end);
        if (!at(p,sep,":") && !at(p,sep,"::")) break;
        if (!part(p,sep+1)) return sep;
        end=layer_field_end(p,sep+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,size_t after,Str message) {
    /* Never reinterpret the rejected field as the left input of an operation. */
    size_t end=nonl(p,after);
    while (!layer_field_boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        } else if (part(p,end)) end=layer_field_end(p,end);
        else end++;
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *operand(Parser *p,size_t i,size_t end,int cells) {
    Doc *d=p->d;
    if (!cells && p->t[i].tag==T_NUM) {
        Str digits=layer_digits(raw(p,i));
        if (end!=i+1 || !digits.size) issue(p,i,end,lit("Expected an integer routing layer number"));
        p->i=end;
        return measure_item(p,N_NumberLiteral,"value",numv(d,digits),i);
    }
    if (p->t[i].tag==T_STR && end==i+1) {
        p->i=end;
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    }
    if (cells) {
        end=compact_field_end(p,i,0);
        for (size_t j=i;j<end;j++)
            if (at(p,j,"*") || at(p,j,"/")) issue(p,i,end,lit("Expected a list name, not a cell pattern"));
        p->i=end;
        return measure_item(p,N_LayerRef,"name",strv(d,svrf_source(d,range(p,i,end))),i);
    }
    p->i=end;
    Str name=pack(p,i,end,0,1,1),original=pack(p,i,end,0,0,0);
    V *value=equal(name,original) ? strv(d,name) : spelled_str(d,name,original,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_perc_ldl_reduce(Parser *p,V *n,int kind,const char *command) {
    if (field_definition(p,p->i-1)) {
        p->i--;
        issue(p,p->i,p->i,lit("Incomplete PERC LDL LAYOUT REDUCE statement"));
    }
    V *args=get(n,"arguments");
    int cells=kind==REDUCE_CELL_LIST;
    for (;;) {
        size_t i=nonl(p,p->i);
        size_t end=part(p,i) ? selector_end(p,i,!cells && p->t[i].tag!=T_NUM) : i;
        if (end!=i && (at(p,end,":") || at(p,end,"::"))) issue(p,end,end+1,lit("Expected a qualified name"));
        if (end>i+1 && p->t[i+1].tag==T_NL) {
            /* A wrapped keyword is a name component. Check the operator at the last component. */
            Parser view=*p;
            view.i=i;
            if (field_definition(p,i) || (next_layer_infix(&view) && layer_field_boundary(p,end-1,1))) break;
        } else if (layer_field_boundary(p,i,1)) break;
        if (end==i || (cells && svrf_count(args)))
            issue(p,i,end,join(p->d,lit("Unexpected field in "),lit(command)));
        for (size_t j=i;j<end;j++) {
            Str word=raw(p,j);
            if (p->t[j].tag==T_STR && !closed_quoted_field(word))
                issue(p,j,end,lit("Unterminated name"));
            if (!cells && p->t[j].tag==T_ID && word.size && word.data[word.size-1]=='?')
                issue(p,j,end,lit("Quote wildcard names"));
        }
        add(p->d,args,operand(p,i,end,cells));
    }
}

void validate_perc_ldl_reduce(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) {
        const char *command=kind==REDUCE_CELL_LIST ? "PERC LDL LAYOUT REDUCE CELL LIST" :
                                                    "PERC LDL LAYOUT REDUCE TOP LAYERS";
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Expected an argument for "),lit(command)),
                   SVRF_ERROR,svrf_node_span(n));
    } else if (kind==REDUCE_TOP_LAYERS) {
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *layer=svrf_at(args,i);
            if (is_node(layer,N_NumberLiteral)) {
                if (!in_layer_range(svrf_text(svrf_field(layer,"value"))))
                    diagnostic(d,"semantic.perc_ldl_reduce.layer_number",
                               lit("Original layer number must be an integer from 0 to 1048575"),
                               SVRF_ERROR,svrf_value_span(layer));
            } else if (!cell_list_value(layer).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                           SVRF_ERROR,svrf_value_span(layer));
        }
    }
}
