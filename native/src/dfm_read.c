#include "measurement_fields.h"

static const char *const prop[]={"PROPERTY",NULL};
static const char *const text_heads[]={"PROPERTY","PRIMARY","ONLY","STRING","INVALID","NUMBER",NULL};
static const char *const text_types[]={"STRING","NUMBER","INVALID",NULL};
static const char *const types[]={"STRING","NUMBER","VECTOR","VSTRING",NULL};
static int reserved(const Parser *p,size_t i) {
    return has(p,i,F_DIRECTIVE_HEAD|F_DRC_MODIFIER|F_EXPR_STARTER|F_SVRF_KEYWORD);
}
static int property_head(const Parser *p,size_t i) {
    return measure_key(p,i,prop);
}
static int attribute(const Parser *p,size_t i,size_t value_end) {
    if (i>=p->limit) return 0;
    if (p->t[i].tag==T_NUM || at(p,i,"(") || at(p,i,"$") || at(p,i,"+") || at(p,i,"-")) return 1;
    if (p->t[i].tag!=T_ID || reserved(p,i)) return 0;
    /* Compact arithmetic is a literal name unless a separate name follows. */
    size_t compact=compact_field_end(p,i,0);
    if (compact!=i+1 && (value_end==SIZE_MAX || value_end<compact)) return 0;
    size_t end=compact==i+1 ? i+1 : value_end;
    size_t j=nonl(p,end);
    if (j>=p->limit) return 0;
    if (at(p,j,"+") || at(p,j,"-") || at(p,j,"*") || at(p,j,"/")) return end==i+1;
    return (p->t[j].tag==T_STR || (p->t[j].tag==T_ID && !reserved(p,j) && !field_starts_statement(p,j))) &&
           !field_definition(p,j) && (j==end || !infix_line(p,j));
}
static V *property_name(Parser *p) {
    Parser view; size_t i=field_peek(p,&view);
    /* Adjacent punctuation belongs to a literal name, not an infix statement. */
    if (i>=view.limit || view.t[i].tag!=T_ID || compact_field_end(&view,i,0)<=name_end(&view,i))
        measure_next_infix(p,"PROPERTY","a property name");
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) || field_definition(&view,i))
        measure_issue(p,lit("PROPERTY requires a property name"),i);
    if (view.t[i].tag==T_ID && reserved(&view,i) && compact_field_end(&view,i,0)==i+1)
        measure_issue(p,lit("Quote a property name that conflicts with an SVRF keyword"),i);
    V *name=field_literal(p,NULL,0);
    if (!name) measure_issue(p,lit("PROPERTY requires a property name"),i);
    if (!svrf_text(name).size) measure_issue(p,lit("PROPERTY requires a nonempty property name"),i);
    V *v=node(p->d,N_StringLiteral,range(p,i,p->i));
    field(v,"value",strv(p->d,svrf_text(name))); return v;
}
static V *read_property(Parser *p,size_t start) {
    Parser view; size_t i=field_peek(p,&view);
    int type=measure_key(&view,i,types);
    if (!type) measure_issue(p,lit("PROPERTY requires STRING, NUMBER, VECTOR or VSTRING"),i);
    claim_token(p,&view,i); p->i=i+1;
    V *fields=list(p->d); add(p->d,fields,measure_option(p,types[type-1],list(p->d),i));
    i=field_peek(p,&view);
    size_t value_end=measure_scalar_end(&view,i,property_head);
    if (attribute(&view,i,value_end)) {
        if (value_end==SIZE_MAX && !field_definition(&view,i)) {
            p->window.claimed=line_end(&view,i);
            measure_issue(p,lit("PROPERTY requires a numeric attribute"),i);
        }
        add(p->d,fields,measure_arg(p,prop,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,"PROPERTY","a numeric attribute"));
    }
    add(p->d,fields,property_name(p));
    return measure_option(p,"PROPERTY",fields,start);
}
static V *original_layer(Parser *p,const char *const heads[],const char *op) {
    measure_resume_before_field(p,1,heads);
    if (p->i==p->limit) {
        Parser view; operation_lookahead(p,&view);
        size_t i=p->i;
        if (i<view.limit && view.t[i].tag==T_ID && !field_definition(&view,i) && !measure_key(&view,i,heads))
            claim_token(p,&view,i);
    }
    Parser look; size_t first=field_peek(p,&look);
    int sign=(at(&look,first,"+") || at(&look,first,"-")) && first+1<look.limit && look.t[first+1].tag==T_NUM;
    return measure_arg(p,heads,sign ? SCALAR : LAYER,50,MEASURE_KEEP_NEXT,op,"an original layer");
}
void dfm_read(Parser *p,V *op) {
    V *props=get(op,"modifiers");
    add(p->d,get(op,"operands"),original_layer(p,prop,"DFM READ"));
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        if (measure_next_infix(p,"DFM READ",svrf_count(props) ? NULL : "PROPERTY")) break;
        if (!measure_key(&view,i,prop)) {
            if (!svrf_count(props)) measure_issue(p,lit("DFM READ requires PROPERTY"),i);
            break;
        }
        claim_token(p,&view,i); p->i=i+1;
        add(p->d,props,read_property(p,i));
    }
    measure_no_extra_field(p,"DFM READ");
    measure_resume(p);
}
void dfm_text(Parser *p,V *op) {
    const char *word="DFM TEXT"; V *ms=get(op,"modifiers"),*fields=list(p->d);
    add(p->d,get(op,"operands"),original_layer(p,text_heads,word));
    Parser look; size_t i=field_peek(p,&look);
    measure_next_infix(p,word,"PROPERTY");
    if (measure_key(&look,i,text_heads)==2) {
        claim_token(p,&look,i); p->i=i+1;
        measure_require(p,"ONLY","PRIMARY"); add(p->d,ms,measure_option(p,"PRIMARY ONLY",list(p->d),i));
        i=field_peek(p,&look);
    }
    if (!measure_key(&look,i,prop)) {
        measure_next_infix(p,word,"PROPERTY");
        measure_issue(p,lit("DFM TEXT requires PROPERTY"),i);
    }
    claim_token(p,&look,i); p->i=i+1;
    size_t j=field_peek(p,&look); int kind=measure_key(&look,j,text_types);
    if (!kind) {
        measure_next_infix(p,"PROPERTY","STRING, NUMBER or INVALID NUMBER");
        measure_issue(p,lit("PROPERTY requires STRING, NUMBER or INVALID NUMBER"),j);
    }
    claim_token(p,&look,j); p->i=j+1;
    const char *type=text_types[kind-1];
    if (kind==3) { measure_require(p,"NUMBER","INVALID"); type="INVALID NUMBER"; }
    add(p->d,fields,measure_option(p,type,list(p->d),j));
    add(p->d,fields,property_name(p));
    add(p->d,ms,measure_option(p,"PROPERTY",fields,i));
    j=field_peek(p,&look);
    if (measure_key(&look,j,text_heads) && !measure_next_infix(p,word,NULL))
        measure_issue(p,lit("The property name must be last in DFM TEXT"),j);
    measure_no_extra_field(p,word); measure_resume(p);
}
