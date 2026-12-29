#include "directive_scalars.h"
#include "typed_directives.h"
#include <string.h>

enum { SELECT_ALL=1, SELECT_BY };
static const char *const modes[]={"ALL","BY",NULL};
static const char *const layer_key[]={"LAYER",NULL};

int lvs_select_connects_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=4 || !equals(svrf_text(svrf_at(words,0)),"LVS") ||
        !equals(svrf_text(svrf_at(words,2)),"SELECT") ||
        !equals(svrf_text(svrf_at(words,3)),"CONNECTS")) return 0;
    Str mode=svrf_text(svrf_at(words,1));
    return equals(mode,"RECON") || equals(mode,"SI");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    /* BY introduces a contact inside a connection, not a new layer expression. */
    return next_field_infix(&view,modes);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (!part(p,i)) return 0;
    if (scalar_boundary(p,i,1)) return 1;
    return tag==T_ID && !measure_key(p,i,modes) && !at(p,i+1,":") && !at(p,i+1,"::") &&
           has(p,i,F_INFIX_BP);
}

static int layer_keyword(const Parser *p,size_t i) {
    static const char *const commands[]={"RESOLUTION","MAP",NULL};
    if (!measure_key(p,i,layer_key)) return 0;
    /* A dangling BY must not claim a declaration, even when its fields wrap. */
    size_t j=nonl(p,i+1);
    if (!part(p,j) || p->t[j].tag==T_NUM) return 1;
    size_t k=nonl(p,name_end(p,j));
    int command=measure_key(p,j,commands);
    if (command==1 && part(p,k) && p->t[k].tag!=T_NUM) return 0;
    if (command==2 && has(p,k,F_COMPARISON_SYMBOLS)) return 0;
    return k>=p->limit || p->t[k].tag!=T_NUM || boundary(p,j) || boundary(p,k);
}

static void issue(Parser *p,size_t i,size_t opening,Str message) {
    /* A closed list owns even assignment-like contents. An unfinished one
       must leave the following statement to the outer parser. */
    size_t last=opening==SIZE_MAX ? SIZE_MAX : closing_bracket(p,opening);
    size_t end=last<p->limit ? nonl(p,last+1) : i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (measure_key(p,end,modes)==SELECT_BY) {
            size_t j=nonl(p,end+1);
            if (layer_keyword(p,j)) end=j;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *layer(Parser *p,size_t i,size_t opening) {
    Doc *d=p->d;
    int name=i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR);
    size_t end=i+1;
    /* Check qualifiers before field_definition can cross a newline. */
    while (name && (at(p,end,":") || at(p,end,"::"))) {
        if (!part(p,end+1)) issue(p,end,opening,lit("Expected a qualified layer name"));
        end+=2;
    }
    int stop=boundary(p,i);
    if (stop && opening==SIZE_MAX) return NULL;
    if (!name || stop || measure_key(p,i,modes)) issue(p,i,opening,lit("Expected a layer name"));
    for (size_t j=i;j<end;j+=2) {
        if (p->t[j].tag!=T_STR) continue;
        Str token=raw(p,j);
        if (!closed_quoted_field(token)) issue(p,j,opening,lit("Unterminated quoted layer name"));
        if (opening!=SIZE_MAX && memchr(token.data,'*',token.size))
            issue(p,j,opening,lit("Layer patterns require BY LAYER"));
    }
    p->i=end;
    int quoted=p->t[i].tag==T_STR && end==i+1;
    Str id=pack(p,i,end,0,1,1);
    V *value=end==i+1 ? strv(d,id) : spelled_str(d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",value,i);
}

static V *connection(Parser *p,size_t opening) {
    Doc *d=p->d;
    V *items=list(d);
    p->i=opening+1;
    for (int j=0;j<2;j++) add(d,items,layer(p,nonl(p,p->i),opening));
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,modes)==SELECT_BY) {
        p->i=i+1;
        V *contact=list(d);
        add(d,contact,layer(p,nonl(p,p->i),opening));
        add(d,items,measure_option(p,"BY",contact,i));
        i=nonl(p,p->i);
    }
    if (!at(p,i,"]")) issue(p,i,opening,lit("Expected ']' after connection layers"));
    p->i=i+1;
    return measure_item(p,N_BracketExpr,"items",items,opening);
}

void parse_lvs_select_connects(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    Doc *d=p->d;
    size_t first=nonl(p,p->i);
    int mode=measure_key(p,first,modes);
    if (!mode || (infix_at(p,first) && scalar_boundary(p,first,1)))
        issue(p,first,SIZE_MAX,join(d,lit("Expected ALL or BY in "),lit(command)));
    const char *label=modes[mode-1];
    p->i=first+1;
    V *values=list(d);
    size_t i=nonl(p,p->i);
    if (mode==SELECT_BY) {
        if (layer_keyword(p,i)) {
            label="BY LAYER";
            p->i=i+1;
            for (;;) {
                i=nonl(p,p->i);
                V *item=layer(p,i,SIZE_MAX);
                if (!item) break;
                add(d,values,item);
            }
            if (!svrf_count(values)) issue(p,i,SIZE_MAX,lit("Expected a layer name after BY LAYER"));
        } else {
            while (at(p,i,"[")) {
                add(d,values,connection(p,i));
                i=nonl(p,p->i);
            }
            if (!svrf_count(values)) issue(p,i,SIZE_MAX,lit("Expected a bracketed connection after BY"));
        }
    }
    if (!boundary(p,i)) issue(p,i,SIZE_MAX,join(d,lit("Unexpected field in "),lit(command)));
    add(d,get(n,"arguments"),measure_option(p,label,values,first));
}

static void layers(Doc *d,V *items,V *refs) {
    for (size_t i=0;i<svrf_count(items);i++) {
        V *item=(V *)svrf_at(items,i);
        if (is_node(item,N_GeometryOption)) layers(d,get(item,"arguments"),refs);
        else if (is_node(item,N_BracketExpr)) layers(d,get(item,"items"),refs);
        else {
            Str name=svrf_text(get(item,is_node(item,N_LayerRef) ? "name" : "value"));
            if (refs) {
                if (name.size && !memchr(name.data,'*',name.size)) add(d,refs,item);
            } else if (!name.size) {
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                           SVRF_ERROR,svrf_node_span(item));
            }
        }
    }
}

V *lvs_select_connects_layers(Doc *d,V *n) {
    V *refs=list(d);
    layers(d,get(n,"arguments"),refs);
    return refs;
}

void validate_lvs_select_connects(Doc *d,V *n,int kind) {
    (void)kind;
    layers(d,get(n,"arguments"),NULL);
}
