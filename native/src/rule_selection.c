#include "internal.h"

int selection_name(const char *s) {
    if (strncmp(s,"DRC ",4) && strncmp(s,"DFM ",4) && strncmp(s,"ERC ",4)) return SELECT_NONE;
    if (!strcmp(s+4,"SELECT CHECK")) return s[0]=='E' ? SELECT_ERC : s[1]=='F' ? SELECT_DFM : SELECT_NAMES;
    if (!strcmp(s+4,"UNSELECT CHECK")) return SELECT_NAMES;
    if (!strncmp(s,"DRC ",4)) {
        if (!strcmp(s+4,"SELECT CHECK BY LAYER") || !strcmp(s+4,"UNSELECT CHECK BY LAYER")) return SELECT_LAYERS;
        if (!strcmp(s+4,"UNSELECT CHECK IF EMPTY")) return SELECT_EMPTY;
    }
    return SELECT_NONE;
}
int selection_head(const V *n) {
    const V *kw=svrf_field(n,"keywords"); size_t count=svrf_count(kw);
    if ((count!=3 && count!=5) || !equals(svrf_text(svrf_at(kw,2)),"CHECK")) return SELECT_NONE;
    Str family=svrf_text(svrf_at(kw,0)),action=svrf_text(svrf_at(kw,1));
    if (!equals(action,"SELECT") && !equals(action,"UNSELECT")) return SELECT_NONE;
    if (count==5) {
        if (!equals(family,"DRC")) return SELECT_NONE;
        Str a=svrf_text(svrf_at(kw,3)),b=svrf_text(svrf_at(kw,4));
        return equals(a,"BY") && equals(b,"LAYER") ? SELECT_LAYERS :
               equals(action,"UNSELECT") && equals(a,"IF") && equals(b,"EMPTY") ? SELECT_EMPTY : SELECT_NONE;
    }
    if (equals(family,"DRC")) return SELECT_NAMES;
    if (!equals(family,"DFM") && !equals(family,"ERC")) return SELECT_NONE;
    return equals(action,"UNSELECT") ? SELECT_NAMES : equals(family,"ERC") ? SELECT_ERC : SELECT_DFM;
}
static int word(const Parser *p,size_t i,const char *s) {
    return i<p->limit && p->t[i].tag==T_ID && raw_word_is(raw(p,i),s) &&
           group_field_end(p,i)==i+1 && !field_definition(p,i);
}
const char *selection_option(const Parser *p,int kind,size_t i,size_t *end) {
    if (kind==SELECT_DFM && word(p,i,"NODAL")) { *end=i+1; return "NODAL"; }
    if (kind!=SELECT_ERC) return NULL;
    size_t j=nonl(p,i+1),next=j;
    if (word(p,i,"SVDB")) {
        if (word(p,j,"ONLY")) { *end=j+1; return "SVDB ONLY"; }
        *end=i+1; return "SVDB";
    }
    if (word(p,i,"ABORT") && word(p,j,"LVS") && !manual_at(p,j,&next)) { *end=j+1; return "ABORT LVS"; }
    return NULL;
}
int selection_layer(int kind,size_t index) { return kind==SELECT_LAYERS || (kind==SELECT_EMPTY && !index); }
void parse_selection(Parser *p,V *n,int kind) {
    Doc *d=p->d; V *args=get(n,"arguments"); size_t limit=selector_list_end(p,p->i,kind),i;
    while ((i=nonl(p,p->i))<limit) {
        size_t end=group_field_end(p,i); V *f;
        const char *option=selection_option(p,kind,i,&end);
        if (option) {
            f=node(d,N_GeometryOption,range(p,i,end)); field(f,"kind",strv(d,lit(option))); array_field(d,f,"arguments");
        } else {
            int layer=selection_layer(kind,svrf_count(args)),quoted=p->t[i].tag==T_STR && end==i+1;
            for (size_t j=i;j<end;j++) if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) {
                p->i=end; p->recovery_stop=limit; syntax_at(p,j,lit("Unterminated quoted selection name"));
            }
            Span span=range(p,i,end);
            int sign=(at(p,i,"+") || at(p,i,"-")) && end==i+2 && p->t[i+1].tag==T_NUM;
            if (layer && (sign || (end==i+1 && p->t[i].tag==T_NUM))) {
                p->i=i+(size_t)sign; V *v=scalar(p);
                if (sign && at(p,i,"-")) v=numv(d,join(d,lit("-"),svrf_text(v)));
                f=node(d,N_NumberLiteral,span); field(f,"value",v);
            } else {
                int ref=layer && !quoted;
                f=node(d,ref ? N_LayerRef : N_StringLiteral,span);
                Str val=pack(p,i,end,0,1,0);
                field(f,ref ? "name" : "value",spelled_str(d,ref ? upper(d,val) : val,svrf_source(d,span),span,quoted));
            }
        }
        add(d,args,f); p->i=end;
    }
}
static void issue(Doc *d,V *f,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_node_span(f));
}
void validate_selection(Doc *d,V *n,int kind,void (*layer)(void *,V *),void *ctx) {
    V *args=get(n,"arguments"); size_t names=0; int stage=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i);
        if (is_node(f,N_GeometryOption)) {
            int order=equals(svrf_text(get(f,"kind")),"NODAL") || equals(svrf_text(get(f,"kind")),"ABORT LVS") ? 1 : 2;
            if (names || order<=stage) issue(d,f,"semantic.rule_selection.option_order","Selection options must precede names in the documented order");
            Span s=svrf_node_span(f); size_t line=svrf_node_span(n).begin.line;
            if (kind==SELECT_ERC && (s.begin.line!=line || s.end.line!=line))
                issue(d,f,"semantic.rule_selection.option_line","ERC selection options must be on the primary statement line");
            stage=order;
        } else if (selection_layer(kind,i)) {
            Str name=svrf_text(get(f,is_node(f,N_LayerRef) ? "name" : "value"));
            int star=name.size && memchr(name.data,'*',name.size)!=NULL;
            if (is_node(f,N_NumberLiteral) || !name.size || (star && (!is_node(f,N_StringLiteral) || kind!=SELECT_LAYERS)))
                issue(d,f,"semantic.rule_selection.layer_name","Expected a layer name or a permitted quoted layer pattern");
            else if (!star) layer(ctx,f);
        } else {
            names++;
            if (!svrf_text(get(f,"value")).size) issue(d,f,"semantic.rule_selection.empty_name","Expected a nonempty rule or group name");
        }
    }
    if (!svrf_count(args) || (!names && kind!=SELECT_LAYERS))
        issue(d,n,"semantic.directive.missing_argument","Expected a selection name");
}
