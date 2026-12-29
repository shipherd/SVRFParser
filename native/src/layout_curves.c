#include "typed_directives.h"
#include "directive_scalars.h"
#include "pp_guards.h"

enum { CONVERT_CIRCLE=1, SAMPLE_MULTIGON };
static const char *const automatic[]={"AUTO",NULL};
static const char *const methods[]={"DEVIATION","EDGELENGTH",NULL};

int layout_curves_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,1)),"CONVERT")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(third,"CIRCLE")) return CONVERT_CIRCLE;
    if (svrf_count(words)==4 && equals(third,"MULTIGON") &&
        equals(svrf_text(svrf_at(words,3)),"SAMPLE")) return SAMPLE_MULTIGON;
    return 0;
}

static int boundary(const Parser *p,size_t i,int after) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL},*const count[]={"AND",NULL};
    static const char *const selection[]={"WITH","NOT",NULL};
    int scalar=scalar_boundary(p,i,1);
    if (scalar && after) return 1;
    if (!part(p,i) && !at(p,i,"(")) return scalar;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit) return scalar;
    /* A prefix count operation supplies its own layer before the comparison. */
    if (measure_key(p,op,count)) {
        size_t layer=nonl(p,op+1);
        if (has(p,layer,F_COMPARISON_SYMBOLS)) return 1;
        size_t end=measure_atom_end(p,layer);
        if (end<p->limit && has(p,nonl(p,end),F_COMPARISON_SYMBOLS)) return 0;
    }
    if (measure_key(p,op,selection)) {
        size_t end;
        const ExprHead *head=expression_head(p,op,&end);
        if (head && head->kind==H_NEIGHBOR)
            return after || has(p,nonl(p,end),F_COMPARISON_SYMBOLS);
    }
    return scalar || (measure_key(p,op,size) && measure_key(p,nonl(p,op+1),by));
}

static void bad_field(Parser *p,size_t i,Str message) {
    /* Recover wrapped fields without consuming a following statement. */
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *number_field(Parser *p,const char *label) {
    Parser view;
    size_t i=field_peek(p,&view);
    int negative=at(&view,i,"-");
    size_t j=negative || at(&view,i,"+") ? nonl(&view,i+1) : i;
    if (j>=view.limit || view.t[j].tag!=T_NUM || boundary(&view,j,0))
        bad_field(p,i,join(p->d,lit("Expected "),lit(label)));
    claim_token(p,&view,j);
    p->i=j+1;
    Str digits=raw(&view,j);
    V *value=node(p->d,N_NumberLiteral,range(&view,i,p->i));
    field(value,"value",numv(p->d,negative ? join(p->d,lit("-"),digits) : digits));
    return value;
}

void parse_layout_curves(Parser *p,V *n,int kind,const char *command) {
    Parser view;
    size_t i=field_peek(p,&view);
    V *args=get(n,"arguments");
    if (kind==CONVERT_CIRCLE) {
        if (measure_key(&view,i,automatic) && !boundary(&view,i,0)) {
            claim_token(p,&view,i);
            p->i=i+1;
            add(p->d,args,measure_option(p,"AUTO",list(p->d),i));
        } else add(p->d,args,number_field(p,"a vertex count or AUTO in LAYOUT CONVERT CIRCLE"));
    } else {
        int method=measure_key(&view,i,methods);
        if (!method || boundary(&view,i,0))
            bad_field(p,i,lit("Expected DEVIATION or EDGELENGTH in LAYOUT CONVERT MULTIGON SAMPLE"));
        claim_token(p,&view,i);
        p->i=i+1;
        V *values=list(p->d);
        /* GeometryOption prints a negative distance in parentheses. */
        size_t j=field_peek(p,&view);
        int grouped=!boundary(&view,j,0) && field_take(p,"(");
        add(p->d,values,number_field(p,method==1 ? "a distance after DEVIATION" : "a distance after EDGELENGTH"));
        if (grouped && !field_take(p,")"))
            bad_field(p,nonl(p,p->i),lit(method==1 ? "Expected ')' after DEVIATION value" :
                                                    "Expected ')' after EDGELENGTH value"));
        add(p->d,args,measure_option(p,methods[method-1],values,i));
    }
    i=field_peek(p,&view);
    if (!boundary(&view,i,1)) bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

void validate_layout_curves(Doc *d,V *n,int kind) {
    V *arg=(V *)svrf_at(get(n,"arguments"),0);
    int circle=kind==CONVERT_CIRCLE;
    if (circle && is_node(arg,N_GeometryOption)) return;
    V *value=circle ? arg : (V *)svrf_at(get(arg,"arguments"),0);
    double x;
    if (!checked_finite_scalar(d,value,&x,NULL,NULL)) return;
    if (circle ? x<4 || !is_integer(x) || !integral_literal(d,value) : x<=0) {
        const char *message=circle ? "Expected an integer vertex count of at least 4" :
                                     "Expected a positive multigon sampling distance";
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } CircleSettings;

static void check_circle(Doc *d,V *n,PPRegion *region,int certain,void *context) {
    if (!certain || !is_node(n,N_Directive) || layout_curves_head(n)!=CONVERT_CIRCLE) return;
    CircleSettings *settings=context;
    int level=pp_coverage(settings->guards,settings->seen,region);
    if (level) result_config_note(d,n,"semantic.layout_curves.duplicate_circle","Repeated LAYOUT CONVERT CIRCLE",level==2);
    pp_remember(settings->guards,&settings->seen,region);
}

void check_layout_circles(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    CircleSettings settings={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_circle,&settings);
}
