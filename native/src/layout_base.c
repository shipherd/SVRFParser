#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { BASE_CELL=1, BASE_LAYER };

int layout_base_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,1)),"BASE")) return 0;
    Str mode=svrf_text(svrf_at(words,2));
    return equals(mode,"CELL") ? BASE_CELL : equals(mode,"LAYER") ? BASE_LAYER : 0;
}

static int postfix_measure(const Parser *p,size_t i) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    return measure_key(p,i,measures) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static int boundary(const Parser *p,size_t i,size_t end) {
    Tag tag=p->t[i].tag;
    if (at(p,i,"(")) {
        size_t op=measure_atom_end(p,i);
        return op<p->limit && (postfix_measure(p,op) ||
               ((has(p,op,F_INFIX_BP) || at(p,op,"NOT")) && !at(p,op,"BY") &&
                !at(p,op+1,":") && !at(p,op+1,"::") && !field_definition(p,op)));
    }
    if (!part(p,i)) return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    if (field_definition(p,i) || postfix_measure(p,end)) return 1;
    if (end==i+1 && tag==T_ID && (field_starts_statement(p,i) ||
        (has(p,i,F_INFIX_BP) && !at(p,i,"BY")))) return 1;
    if (!next_layer_infix(p)) return 0;
    /* A complete prefix operation owns its two inputs, not the last list item. */
    size_t left=nonl(p,end+1);
    if (field_starts_statement(p,left) || !field_starts_statement(p,end)) return 1;
    size_t right=measure_atom_end(p,left);
    return right>=p->limit || !can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right);
}

static size_t base_name_end(const Parser *p,size_t i) {
    /* Allow a wrap before a separator, but never attach the next statement
       to a dangling separator during definition lookahead. */
    if (!part(p,i)) return i+1;
    size_t end=layer_field_end(p,i);
    for (;;) {
        size_t sep=nonl(p,end);
        if (!at(p,sep,":") && !at(p,sep,"::")) return end;
        if (sep==end || !part(p,sep+1)) return sep;
        end=layer_field_end(p,sep+1);
    }
}

static void issue(Parser *p,size_t i,const char *message) {
    /* Resume at a whole statement, including the input of a postfix measure. */
    Parser view=*p;
    view.i=i;
    while (view.i<view.limit && view.t[view.i].tag!=T_NL) {
        size_t end=base_name_end(&view,view.i);
        if (boundary(&view,view.i,end)) break;
        if (at(&view,view.i,"(")) {
            size_t after=measure_atom_end(&view,view.i);
            if (after!=SIZE_MAX) end=after;
        } else if (at(&view,view.i,"[")) {
            size_t close=closing_bracket(&view,view.i);
            if (close<view.limit) end=close+1;
        }
        view.i=end;
    }
    p->window.claimed=p->recovery_stop=view.i;
    syntax_at(p,i,lit(message));
}

static size_t base_field_end(Parser *p,size_t i,int kind) {
    size_t end=base_name_end(p,i);
    if (part(p,i)) {
        if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name");
    } else if (!at(p,i,"$")) return end;
    if (kind!=BASE_CELL || p->t[end-1].tag==T_STR) return end;
    end=compact_field_end(p,end-1,0);
    if (at(p,i,"$")) {
        size_t close=i+2;
        if (at(p,i+1,"{")) while (close<end && !at(p,close,"}")) close++;
        if (end==i+1 || (at(p,i+1,"{") && (close==i+2 || close==end))) {
            p->window.claimed=p->recovery_stop=end;
            syntax_at(p,i,lit("Incomplete base cell variable"));
        }
    }
    if (at(p,end-1,":") || at(p,end-1,"::")) issue(p,end-1,"Incomplete base cell name");
    return end;
}

void parse_layout_base(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    /* The final keyword can instead start a definition. */
    if (field_definition(p,p->i-1)) {
        ((List *)get(n,"keywords"))->n--;
        p->i--;
        return;
    }
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i;
    while ((i=nonl(p,p->i))<p->limit) {
        Tag tag=p->t[i].tag;
        size_t end=base_field_end(p,i,kind);
        if (boundary(p,i,end)) break;
        if (at(p,i,"[")) {
            p->i=i;
            reject_bracket_field(p,lit("A base name"));
        }
        if (kind==BASE_CELL) {
            if (!part(p,i) && !at(p,i,"$"))
                issue(p,i,"Expected a base cell name");
        } else if (tag!=T_ID && tag!=T_STR) issue(p,i,"Expected an original layer name");
        for (size_t j=i;j<end;j++) {
            Str word=raw(p,j);
            if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated name");
            if (at(p,j,"*") || at(p,j,"?") || (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)))
                issue(p,j,"Quote wildcard names");
        }
        p->i=end;
        if (tag==T_STR && end==i+1) {
            add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i));
        } else if (kind==BASE_CELL) {
            add(d,args,measure_item(p,N_TraceName,"name",strv(d,pack(p,i,end,0,0,0)),i));
        } else {
            Str name=pack(p,i,end,0,1,1);
            V *value=end==i+1 ? strv(d,name) : spelled_str(d,name,pack(p,i,end,0,0,0),range(p,i,end),0);
            add(d,args,measure_item(p,N_LayerRef,"name",value,i));
        }
    }
    p->window=outer;
}

void validate_layout_base(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",
                   lit(kind==BASE_CELL ? "Expected a name in LAYOUT BASE CELL" : "Expected a name in LAYOUT BASE LAYER"),
                   SVRF_ERROR,svrf_node_span(n));
    /* The caller resolves exact layer names in the active scope, never cell names. */
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}
