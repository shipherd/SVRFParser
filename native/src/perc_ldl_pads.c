#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { DISTRIBUTE_PROBE=1, PEX_PAD, PROBE_PAD };

int perc_ldl_pads_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=4 && count!=5) || !equals(svrf_text(svrf_at(words,0)),"PERC") ||
        !equals(svrf_text(svrf_at(words,1)),"LDL")) return 0;
    Str key=svrf_text(svrf_at(words,2)),tail=svrf_text(svrf_at(words,count-1));
    if (count==4) return equals(key,"DISTRIBUTE") && equals(tail,"PROBE") ? DISTRIBUTE_PROBE : 0;
    if (!equals(svrf_text(svrf_at(words,3)),"PAD")) return 0;
    if (equals(key,"PEX") && equals(tail,"LAYER")) return PEX_PAD;
    if (equals(key,"PROBE") && equals(tail,"LAYERS")) return PROBE_PAD;
    return 0;
}

static size_t field_end(const Parser *p,size_t i) {
    size_t end=layer_field_end(p,i);
    /* A qualifier can start a new line, but cannot borrow the next statement's name. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t sep=nonl(p,end);
        if (!at(p,sep,":") && !at(p,sep,"::")) break;
        if (!part(p,sep+1)) return sep;
        end=layer_field_end(p,sep+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,size_t after,Str message) {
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

static V *layer(Parser *p,size_t i,size_t end) {
    Doc *d=p->d;
    for (size_t j=i;j<end;j++) {
        Str token=raw(p,j);
        if (p->t[j].tag==T_STR) {
            if (!closed_quoted_field(token))
                issue(p,j,end,lit("Unterminated quoted layer name"));
            if (end>i+1 && token.size==2)
                issue(p,j,end,lit("Empty layer name component"));
        }
        if (p->t[j].tag==T_ID && token.size && token.data[token.size-1]=='?')
            issue(p,j,end,lit("Layer patterns must be quoted"));
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str name=pack(p,i,end,0,1,1),original=pack(p,i,end,0,0,0);
    V *value=equal(name,original) ? strv(d,name) : spelled_str(d,name,original,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_perc_ldl_pads(Parser *p,V *n,int kind,const char *command) {
    if (field_definition(p,p->i-1)) {
        p->i--;
        issue(p,p->i,p->i,lit("Incomplete PERC LDL statement"));
    }
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        size_t end=part(p,i) ? field_end(p,i) : i;
        if (end!=i && (at(p,end,":") || at(p,end,"::")))
            issue(p,end,end+1,lit("Expected a qualified layer name"));
        int full=(kind==DISTRIBUTE_PROBE && svrf_count(args)==1) || (kind==PROBE_PAD && svrf_count(args)==2);
        int wrapped=end>i+1 && p->t[i+1].tag==T_NL;
        if (full || wrapped) {
            Parser view=*p;
            view.i=i;
            if (next_layer_infix(&view) && (full || layer_field_boundary(p,end-1,1))) break;
        }
        if (wrapped ? field_definition(p,i) : layer_field_boundary(p,i,1)) break;
        if (full || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
            issue(p,i,end,join(p->d,lit("Unexpected field in "),lit(command)));
        if (kind==DISTRIBUTE_PROBE && p->t[i].tag==T_ID && at(p,i,"ALL") && end==i+1) {
            p->i=end;
            add(p->d,args,measure_option(p,"ALL",list(p->d),i));
        } else add(p->d,args,layer(p,i,end));
    }
}

void validate_perc_ldl_pads(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (svrf_count(args)<(kind==PROBE_PAD ? 2u : 1u)) {
        const char *command=kind==DISTRIBUTE_PROBE ? "PERC LDL DISTRIBUTE PROBE" :
                            kind==PEX_PAD ? "PERC LDL PEX PAD LAYER" : "PERC LDL PROBE PAD LAYERS";
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Missing layer selector in "),lit(command)),
                   SVRF_ERROR,svrf_node_span(n));
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) continue;
        Str name=cell_list_value(arg);
        if (!name.size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_value_span(arg));
        else if ((memchr(name.data,'*',name.size) || memchr(name.data,'?',name.size)) &&
                 (kind!=PEX_PAD || !is_node(arg,N_StringLiteral)))
            diagnostic(d,"semantic.directive.invalid_value",lit("Only PEX pad lists accept fully quoted layer patterns"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}
