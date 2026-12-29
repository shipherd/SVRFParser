#include "measurement_fields.h"

static const char *const prefix[]={"MAP",NULL};
static const char *const kinds[]={"DATATYPE","TEXTTYPE",NULL};

/* A numeric rule name can be the last token inside a generic statement
   window, with its opening brace just outside. Look ahead, but claim only fields. */
static size_t peek(const Parser *p,Parser *v) {
    *v=*p;
    if (p->limit==p->window.end) v->limit=p->window.ceiling;
    return nonl(v,p->i);
}

enum { REAL=1, OPTIONAL=2, TARGET=4 };
static int independent(const Parser *v,size_t i,size_t cursor,unsigned mode) {
    size_t j=nonl(v,i+1);
    if ((at(v,j,"=") || at(v,j,"{") || at(v,j,":") || at(v,j,"::") ||
         (j<v->limit && v->t[j].tag==T_ID && v->t[j].a.byte==v->t[i].b.byte)) &&
        field_definition(v,i)) return 1;
    return i!=cursor && (infix_line(v,i) || ((mode&TARGET) && j==i+1 &&
           (at(v,j,"?") || at(v,j,"/") || at(v,j,"*") || has(v,j,F_COMPARISON_SYMBOLS) ||
            ((mode&OPTIONAL) && (has(v,j,F_ARITHMETIC_BP) || at(v,j,"&&") || at(v,j,"||"))))));
}

static void missing(Parser *p,const Parser *v,const char *label,size_t i,int independent_number) {
    if (independent_number || (i<v->limit && v->t[i].tag==T_ID && field_starts_statement(v,i))) {
        p->window.claimed=p->recovery_stop=i;
        syntax_at(p,i,lit(label));
    }
    measure_issue(p,lit(label),i);
}

static V *number(Parser *p,const char *label,unsigned mode,size_t *start) {
    Parser v;
    size_t i=peek(p,&v),j=i;
    int neg=at(&v,i,"-"),sign=neg || at(&v,i,"+");
    if (sign) j=nonl(&v,i+1);
    /* A sign on the same line does not make the digits a new statement. */
    if (j>=v.limit || v.t[j].tag!=T_NUM || independent(&v,j,sign ? i+1 : p->i,mode)) {
        if ((mode&OPTIONAL) && !sign) return NULL;
        missing(p,&v,label,j,j<v.limit && v.t[j].tag==T_NUM);
    }
    Str s=raw(&v,j);
    if (!(mode&REAL) && !layer_digits(s).size) measure_issue(p,lit(label),j);
    if (neg && !equals(layer_digits(s),"0")) s=join(p->d,lit("-"),s);
    *start=i; claim_token(p,&v,j); p->i=j+1;
    return numv(p->d,s);
}

static V *selector(Parser *p) {
    Parser v;
    size_t a,i=peek(p,&v);
    if (!has(&v,i,F_COMPARISON_SYMBOLS)) {
        const char *msg="Expected a non-negative LAYER MAP source number";
        V *n=number(p,msg,0,&a);
        if (!layer_digits(svrf_text(n)).size) measure_issue(p,lit(msg),a);
        return n;
    }
    V *items=list(p->d);
    do {
        claim_token(p,&v,i); p->i=i+1;
        V *x=number(p,"Expected a numeric LAYER MAP constraint",REAL,&a);
        V *operand=node(p->d,N_NumberLiteral,range(p,a,p->i)),*c=node(p->d,N_Constraint,range(p,i,p->i));
        field(operand,"value",x); field(c,"value",operand); field(c,"op",strv(p->d,spelling(p,i)));
        add(p->d,items,c); i=peek(p,&v);
    } while (has(&v,i,F_COMPARISON_SYMBOLS));
    return items;
}

static int target_in_range(V *value,int text) {
    Str digits=layer_digits(svrf_text(value));
    return digits.size && (text ? digits.size<5 || (digits.size==5 && memcmp(digits.data,"65535",5)<=0)
                                : in_layer_range(digits));
}

static V *simple_map(Parser *p,const Parser *v,size_t start,size_t i) {
    if (i+4>=v->limit || v->t[i+1].tag!=T_NUM || v->t[i+2].tag!=T_ID ||
        v->t[i+3].tag!=T_NUM || v->t[i+4].tag!=T_NUM) return NULL;
    int text=at(v,i+2,"TEXTTYPE");
    if (!text && !at(v,i+2,"DATATYPE")) return NULL;
    size_t end=i+5;
    int extra=text && end<v->limit && v->t[end].tag==T_NUM;
    end+=extra;
    if (end<v->limit && v->t[end].tag!=T_NL) return NULL;
    size_t next=nonl(v,end);
    if (at(v,next,"{") || at(v,next,"=") || at(v,next,":") || at(v,next,"::") ||
        (text && !extra && next<v->limit && (v->t[next].tag==T_NUM || at(v,next,"+") || at(v,next,"-")))) return NULL;
    Str source=layer_digits(raw(v,i+1)),subtype=layer_digits(raw(v,i+3)),target=layer_digits(raw(v,i+4));
    if (!source.size || !subtype.size || !target.size || !in_layer_range(target)) return NULL;
    Str output={0};
    if (extra) {
        output=layer_digits(raw(v,i+5));
        if (!output.size || output.size>5 || (output.size==5 && memcmp(output.data,"65535",5)>0)) return NULL;
    }
    Doc *d=p->d;
    claim_token(p,v,end-1); p->i=end;
    V *n=node(d,N_LayerMap,range(p,start,end));
    field(n,"gds_num",numv(d,raw(v,i+1))); field(n,"type_num",numv(d,raw(v,i+3))); field(n,"internal_num",numv(d,raw(v,i+4)));
    field(n,"map_type",strv(d,lit(text ? "TEXTTYPE" : "DATATYPE")));
    if (extra) field(n,"target_texttype",numv(d,raw(v,i+5)));
    return n;
}

V *try_layer_map(Parser *p,size_t start) {
    Parser v;
    size_t i=peek(p,&v);
    if (!measure_key(&v,i,prefix)) return NULL;
    V *flat=simple_map(p,&v,start,i);
    if (flat) return flat;
    claim_token(p,&v,i); p->i=i+1;
    V *n=node(p->d,N_LayerMap,range(p,start,p->i));
    field(n,"gds_num",selector(p)); i=peek(p,&v);
    int kind=measure_key(&v,i,kinds);
    if (!kind) missing(p,&v,"Expected DATATYPE or TEXTTYPE",i,0);
    field(n,"map_type",strv(p->d,lit(kinds[kind-1]))); claim_token(p,&v,i); p->i=i+1;
    field(n,"type_num",selector(p));
    for (int text=0;text<kind;text++) {
        size_t a;
        V *val=number(p,"Expected an integer LAYER MAP target",TARGET|(text ? OPTIONAL : 0),&a);
        if (!val) break;
        if (!target_in_range(val,text)) val=locate_scalar(p->d,val,range(p,a,p->i));
        field(n,text ? "target_texttype" : "internal_num",val);
    }
    i=peek(p,&v);
    if (i==p->i && i<v.limit && (at(&v,i,"+") || at(&v,i,"-") ||
        (v.t[i].tag==T_NUM && !independent(&v,i,p->i,0)))) measure_issue(p,lit("Unexpected extra LAYER MAP target"),i);
    return n;
}

void validate_layer_map(Doc *d,V *n) {
    for (int j=0;j<2;j++) {
        V *s=get(n,j ? "type_num" : "gds_num");
        if (svrf_typeof(s)==SVRF_ARRAY) measure_nonnegative_bounds(d,s,NULL,NULL,"semantic.layer_map.bound",
            "LAYER MAP bounds must be nonnegative and cannot be < 0","semantic.layer_map.interval",BOUNDS_LITERAL);
    }
    for (int text=0;text<2;text++) {
        V *x=get(n,text ? "target_texttype" : "internal_num");
        if (x && !target_in_range(x,text)) diagnostic(d,"semantic.layer_map.target_range",
            lit(text ? "LAYER MAP target must be between 0 and 65535" : "LAYER MAP target must be between 0 and 1048575"),
            SVRF_ERROR,svrf_value_span(x));
    }
}
