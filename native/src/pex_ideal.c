#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

static const char *const expected_layer="Expected a layer name in PEX IDEAL";
static const char *const expected_value="Expected a numeric resistance in PEX IDEAL";

int pex_ideal_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"IDEAL");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i,int value) {
    if (i>=p->limit) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (op>=p->limit || p->t[op].tag!=T_ID || !has(p,op,F_INFIX_BP) || at(p,op,"BY") ||
            at(p,op+1,":") || at(p,op+1,"::") || field_definition(p,op)) return 0;
    } else {
        Tag tag=p->t[i].tag;
        if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
            (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
        if (!part(p,i)) return 0;
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
        op=name_end(p,i);
    }
    /* A complete prefix operation may follow either positional field. */
    if (!value || !field_starts_statement(p,op)) return 1;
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

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR)) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name");
    }
    return i;
}

static V *name_field(Parser *p,size_t i,size_t end) {
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1),source=pack(p,i,end,0,0,0);
    V *value=equal(id,source) ? strv(d,id) : spelled_str(d,id,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *resistance(Parser *p,size_t i) {
    static const char *const none[]={NULL};
    size_t end=measure_scalar_end(p,i,reserved);
    /* Guard the RHS of an operator-led continuation before invoking expr. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,expected_value);
    if (p->t[i].tag==T_ID && end==local_name_end(p,i)) return name_field(p,i,end);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j)) issue(p,i,expected_value);
    }
    V *value=measure_arg(p,none,SCALAR,35,MEASURE_NUMERIC,"PEX IDEAL","a numeric resistance");
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_pex_ideal(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    if (!boundary(p,i,1)) {
        if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) issue(p,i,expected_layer);
        size_t end=local_name_end(p,i);
        for (size_t j=i;j<end;j+=2) {
            Str word=raw(p,j);
            if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated layer name");
            if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) issue(p,j,"Quote wildcard names");
        }
        add(p->d,args,name_field(p,i,end));
        i=peek_field(p);
        if (!boundary(p,i,1)) {
            add(p->d,args,resistance(p,i));
            i=peek_field(p);
            if (!boundary(p,i,0)) issue(p,i,"Unexpected field after PEX IDEAL");
        }
    }
    p->window=outer;
}

void validate_pex_ideal(Doc *d,V *n,int kind) {
    (void)kind;
    const V *layer=svrf_at(svrf_field(n,"arguments"),0);
    if (!layer)
        diagnostic(d,"semantic.directive.missing_argument",lit(expected_layer),SVRF_ERROR,svrf_node_span(n));
    else if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                   SVRF_ERROR,svrf_node_span(layer));
}

void validate_pex_ideal_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(svrf_field(n,"arguments"),1);
    if (!value) return;
    visit(ctx,value);
    double x;
    checked_scalar(d,value,&x,lookup,ctx);
}
