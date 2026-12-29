#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { K_OFF=1, K_COUNT_THRESHOLD, K_AREA_RATIO, K_SHAPE_FACTOR };
static const char *const keys[]={"OFF","COUNT_THRESHOLD","AREA_RATIO","SHAPE_FACTOR",NULL};

int pex_slots_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"SLOTS") &&
           equals(svrf_text(svrf_at(words,2)),"HANDLING");
}

static int infix_at(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int prefix_operation(const Parser *p,size_t op) {
    /* "AND A B" can follow a required value. Keep a complete "A AND B" intact. */
    if (!field_starts_statement(p,op)) return 0;
    size_t left=nonl(p,op+1);
    size_t right=measure_atom_end(p,left);
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int value) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end) && !(value && prefix_operation(p,end));
    }
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    return infix_at(p,i) && !(value && prefix_operation(p,name_end(p,i)));
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    if (part(p,i))
        while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int postfix(const Parser *p,size_t i,int complete) {
    static const char *const ops[]={"ANGLE","AREA","LENGTH","PERIMETER","SIZE","NET","WITH",NULL};
    static const char *const by[]={"BY",NULL};
    static const char *const area[]={"AREA",NULL},*const ratio[]={"RATIO",NULL};
    /* Postfix measurements take a comparison or BY rather than a second layer. */
    size_t op=measure_atom_end(p,i);
    if (!measure_key(p,op,ops)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    /* NET AREA RATIO starts its own operation. */
    if (at(p,op,"NET") || at(p,op,"WITH"))
        return complete && !(at(p,op,"NET") && measure_key(p,arg,area) && measure_key(p,nonl(p,arg+1),ratio));
    return has(p,arg,F_COMPARISON_SYMBOLS);
}

static size_t recovery_end(const Parser *p,size_t end) {
    /* Don't attach the next row's assignment to an incomplete qualified name. */
    for (;;) {
        size_t stop=local_name_end(p,end);
        if (part(p,end) && (at(p,stop,":") || at(p,stop,"::"))) stop++;
        else if (boundary(p,end,1) || postfix(p,end,1)) return end;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) stop=close+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) stop=after;
        }
        end=nonl(p,stop);
    }
}

static void issue(Parser *p,size_t i,Str message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,i);
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Expected a qualified name"));
    }
    return i;
}

static V *name_field(Parser *p,size_t i,size_t end) {
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1);
    V *value=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,1) || postfix(p,i,0);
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

static V *scalar_field(Parser *p,const char *key) {
    size_t i=peek_field(p);
    size_t end=measure_scalar_end(p,i,reserved);
    /* Check the RHS on operator-led continuation lines before parsing the expression. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    if (p->t[i].tag==T_ID && end==local_name_end(p,i)) return name_field(p,i,end);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    }
    /* Keep any trailing slot options with a malformed group. */
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=recovery_end(p,nonl(p,end));
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value");
    p->recovery_stop=previous;
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *option(Parser *p,size_t i,int key) {
    p->i=i+1;
    V *values=list(p->d);
    if (key!=K_OFF) add(p->d,values,scalar_field(p,keys[key-1]));
    return measure_option(p,keys[key-1],values,i);
}

void parse_pex_slots(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR) &&
        !measure_key(p,i,keys) && !boundary(p,i,0)) {
        add(p->d,args,name_field(p,i,local_name_end(p,i)));
        i=peek_field(p);
    }
    int mode=measure_key(p,i,keys);
    if ((mode!=K_OFF && mode!=K_COUNT_THRESHOLD) || boundary(p,i,1))
        issue(p,i,lit("Expected OFF or COUNT_THRESHOLD in PEX SLOTS HANDLING"));
    add(p->d,args,option(p,i,mode));
    i=peek_field(p);
    if (mode==K_COUNT_THRESHOLD) {
        for (int k=K_AREA_RATIO;k<=K_SHAPE_FACTOR;k++) {
            if (measure_key(p,i,keys)!=k || infix_at(p,i) || postfix(p,i,1)) continue;
            add(p->d,args,option(p,i,k));
            i=peek_field(p);
        }
    }
    if (!boundary(p,i,0) && !postfix(p,i,1))
        issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_value(Doc *d,Str key,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    int count=equals(key,"COUNT_THRESHOLD");
    if (!(count ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) return;
    const char *message=NULL;
    if (count && (x<0 || !is_integer(x) || !integral_operand(d,value,lookup,ctx)))
        message="COUNT_THRESHOLD must be a nonnegative integer";
    else if (equals(key,"AREA_RATIO") && (x<0 || x>1))
        message="AREA_RATIO must be between 0 and 1";
    if (message) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_slots(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_value_span(arg));
        if (!is_node(arg,N_GeometryOption)) continue;
        V *value=(V *)svrf_at(svrf_field(arg,"arguments"),0);
        if (is_node(value,N_NumberLiteral)) check_value(d,svrf_text(svrf_field(arg,"kind")),value,NULL,NULL);
    }
}

void validate_pex_slots_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) continue;
        V *value=(V *)svrf_at(svrf_field(arg,"arguments"),0);
        if (!value) continue;
        visit(ctx,value);
        if (!is_node(value,N_NumberLiteral)) check_value(d,svrf_text(svrf_field(arg,"kind")),value,lookup,ctx);
    }
}
