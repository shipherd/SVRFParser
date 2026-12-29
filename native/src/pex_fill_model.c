#include "measurement_fields.h"
#include "typed_directives.h"
#include <math.h>
#include <string.h>

static const char *const keys[]={"NO",NULL};
enum { RATIO=1, SPACING, WIDTH, TYPE };

int pex_fill_model_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"FILL") && equals(svrf_text(svrf_at(words,2)),"MODEL");
}

static int prefix_operation(const Parser *p,size_t op) {
    /* With two operands of its own, a following AND need not take the last field. */
    if (!has(p,op,F_PREFIX_BOOLEAN_OPS) && !at(p,op,"NOT")) return 0;
    size_t end=measure_atom_end(p,nonl(p,op+1));
    return end<p->limit && measure_atom_end(p,end)!=SIZE_MAX &&
           !field_definition(p,end) && !field_starts_statement(p,end);
}

static int boundary(const Parser *p,size_t i,int operand) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end) && (!operand || !prefix_operation(p,end));
    }
    Tag t=p->t[i].tag;
    if (t==T_END || t==T_PP || t==T_AT || at(p,i,"}") || field_definition(p,i)) return 1;
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return (next_layer_infix(&view) && (!operand || !prefix_operation(p,name_end(p,i)))) ||
           (t==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static size_t dangling(const Parser *p,size_t i) {
    /* Do not complete a broken qualifier with the next row's definition. */
    if (part(p,i))
        for (size_t j=nonl(p,i+1);at(p,j,":") || at(p,j,"::");j=nonl(p,j+2))
            if (!part(p,j+1)) return j;
    return SIZE_MAX;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    for (;;) {
        size_t sep=dangling(p,end);
        if (sep!=SIZE_MAX) end=sep;
        else if (boundary(p,end,0)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i),sep=dangling(p,i);
    if (sep!=SIZE_MAX) issue(p,sep,"Expected a qualified name");
    return i;
}

static V *name_field(Parser *p,size_t i,size_t end) {
    p->i=end;
    Str id=pack(p,i,end,0,1,1);
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,id),i);
    V *name=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",name,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str name=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(name.data,':',name.size))
            field((V *)v,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static int product_op(const Parser *p,size_t i) {
    return at(p,i,"*") || at(p,i,"/") || at(p,i,"%") || at(p,i,"^");
}

static V *scalar_field(Parser *p,size_t index) {
    static const char *const expected[]={
        NULL,"Expected a numeric fill ratio","Expected a numeric fill spacing",
        "Expected a numeric fill width","Expected a numeric fill type"
    };
    size_t i=peek_field(p);
    /* Do not scan the next field's sign as part of a literal. */
    if (i<p->limit && p->t[i].tag==T_NUM && !product_op(p,nonl(p,i+1)) && !boundary(p,i,1)) {
        p->i=i+1;
        return measure_item(p,N_NumberLiteral,"value",numv(p->d,raw(p,i)),i);
    }
    size_t end=measure_scalar_end(p,i,reserved);
    /* Guard a continued product before expr can take a following statement as its RHS. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!product_op(p,op)) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,expected[index]);
    if (p->t[i].tag==T_ID && end>i+1 && end==name_end(p,i)) return name_field(p,i,end);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,expected[index]);
    }
    /* Signs separate positional operands. Group sums and differences explicitly. */
    size_t previous=p->recovery_stop;
    /* A malformed group in the last field cannot claim the next statement. */
    if (index==TYPE) p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,keys,SCALAR,36,MEASURE_NUMERIC,"PEX FILL MODEL","a numeric fill parameter");
    p->recovery_stop=previous;
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_pex_fill_model(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    int off=measure_key(p,i,keys);
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || boundary(p,i,off))
        issue(p,i,"Expected a conductor layer name or NO");
    size_t end=name_end(p,i);
    if (end==i+1 && off) {
        p->i=end;
        add(p->d,args,measure_option(p,"NO",list(p->d),i));
    } else {
        add(p->d,args,name_field(p,i,end));
        for (size_t j=RATIO;j<=TYPE;j++) add(p->d,args,scalar_field(p,j));
    }
    i=peek_field(p);
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field after PEX FILL MODEL");
    p->window=outer;
}

static void invalid(Doc *d,V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void check_value(Doc *d,V *value,size_t index,ScalarLookup lookup,void *ctx) {
    double x;
    if (!(index==TYPE ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) return;
    if (index==RATIO && (x<0 || x>=1))
        invalid(d,value,"Fill ratio must be at least 0 and less than 1");
    else if (index==TYPE && (x<0 || floor(x)!=x || !integral_operand(d,value,lookup,ctx)))
        invalid(d,value,"Expected a nonnegative integer fill type");
    else if (x<0)
        invalid(d,value,index==SPACING ? "Expected a nonnegative fill spacing" : "Expected a nonnegative fill width");
}

void validate_pex_fill_model(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    V *layer=(V *)svrf_at(args,0);
    if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size)
        invalid(d,layer,"Expected a nonempty conductor layer name");
    for (size_t i=RATIO;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(args,i);
        if (is_node(value,N_NumberLiteral)) check_value(d,value,i,NULL,NULL);
    }
}

void validate_pex_fill_model_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=RATIO;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(args,i);
        visit(ctx,value);
        if (!is_node(value,N_NumberLiteral)) check_value(d,value,i,lookup,ctx);
    }
}
