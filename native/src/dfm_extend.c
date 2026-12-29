#include "measurement_fields.h"

static const char extend_op[]="DFM EXTEND", expand_op[]="DFM EXPAND ENCLOSURE";
static const char *const colors[]={"COLOR_A","COLOR_B",NULL};
enum {
    LINEENDMAX=1, SIDEMAX, SIDE, LINE, END, SPACE, STEP, NOTCH, CONNECTED,
    LIMITSIDES, MAINTAIN, SPACING, PERPENDICULAR, ALSO
};
static const char *const keys[]={
    "LINEENDMAX","SIDEMAX","SIDE","LINE","END","SPACE","STEP","NOTCH","CONNECTED",
    "LIMITSIDES","MAINTAIN","SPACING","PERPENDICULAR","ALSO",NULL
};

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}

static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i);
    p->i=i+1;
}

static void extension(Parser *p,V *operands,V *options) {
    Doc *d=p->d;
    Parser view;
    size_t i=peek(p,&view);
    measure_next_infix(p,extend_op,"a specification name");
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) ||
        field_definition(&view,i) || measure_key(&view,i,colors) ||
        (i!=p->i && view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::") &&
         field_starts_statement(&view,i)))
        measure_issue(p,lit("DFM EXTEND requires a specification name"),i);
    if (view.t[i].tag==T_STR) {
        Str text=spelling(&view,i);
        if (!text.size) measure_issue(p,lit("DFM EXTEND requires a specification name"),i);
        consume(p,&view,i);
        add(d,operands,measure_item(p,N_StringLiteral,"value",strv(d,text),i));
    } else {
        claim_token(p,&view,name_end(&view,i)-1);
        p->i=i;
        Str id=name(p,1);
        add(d,operands,measure_item(p,N_TraceName,"name",strv(d,id),i));
    }
    for (;;) {
        i=peek(p,&view);
        int color=measure_key(&view,i,colors);
        if (!color || measure_next_infix(p,extend_op,NULL)) break;
        consume(p,&view,i);
        if (svrf_count(options))
            measure_issue(p,lit("DFM EXTEND accepts only one output color"),i);
        add(d,options,measure_option(p,colors[color-1],list(d),i));
    }
}

static V *layer(Parser *p,const char *owner,const char *label) {
    Parser view;
    size_t i=peek(p,&view);
    if (i==p->i && part(&view,i) && !measure_key(&view,i,keys)) claim_token(p,&view,i);
    return measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,owner,label);
}

static void expansion(Parser *p,V *operands,V *options) {
    Doc *d=p->d;
    Parser view;
    measure_resume_before_field(p,2,keys);
    add(d,operands,layer(p,expand_op,"a via layer"));
    measure_resume_before_field(p,1,keys);
    add(d,operands,layer(p,expand_op,"a metal layer"));
    int seen[ALSO+1]={0};
    size_t i;
    for (;;) {
        i=peek(p,&view);
        int key=measure_key(&view,i,keys);
        if (!key || measure_next_infix(p,expand_op,NULL)) break;
        const char *kind=keys[key-1];
        consume(p,&view,i);
        if (key==PERPENDICULAR || key==ALSO)
            measure_issue(p,lit("PERPENDICULAR ALSO requires a SPACING clause"),i);
        if (key!=SPACING && seen[key])
            measure_issue(p,join(d,lit("Repeated enclosure option "),lit(kind)),i);
        if ((key==LINEENDMAX || key==SIDEMAX) && (seen[LINEENDMAX] || seen[SIDEMAX]))
            measure_issue(p,lit("LINEENDMAX and SIDEMAX are mutually exclusive"),i);
        if ((key==NOTCH || key==CONNECTED) && (seen[NOTCH] || seen[CONNECTED]))
            measure_issue(p,lit("NOTCH and CONNECTED are mutually exclusive"),i);
        seen[key]=1;
        V *args=list(d);
        if (key==MAINTAIN) {
            measure_require(p,"SPACING",kind);
            kind="MAINTAIN SPACING";
        } else if (key!=LIMITSIDES && key!=CONNECTED) {
            add(d,args,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,kind,"a distance"));
            if (key==SPACING) {
                add(d,args,layer(p,kind,"a spacing layer"));
                size_t j=peek(p,&view);
                if (measure_key(&view,j,keys)==PERPENDICULAR && !measure_next_infix(p,expand_op,NULL)) {
                    consume(p,&view,j);
                    measure_require(p,"ALSO","PERPENDICULAR");
                    add(d,args,measure_option(p,"PERPENDICULAR ALSO",list(d),j));
                }
            }
        }
        add(d,options,measure_option(p,kind,args,i));
    }
    if (!seen[LINEENDMAX] && !seen[SIDEMAX])
        measure_issue(p,lit("DFM EXPAND ENCLOSURE requires LINEENDMAX or SIDEMAX"),i);
    for (int k=SIDE;k<=STEP;k++)
        if (!seen[k]) measure_issue(p,join(d,lit("DFM EXPAND ENCLOSURE requires "),lit(keys[k-1])),i);
}

void dfm_extend(Parser *p,V *op) {
    int extend=equals(svrf_text(get(op,"op")),extend_op);
    V *operands=get(op,"operands"),*options=get(op,"modifiers");
    if (extend) extension(p,operands,options);
    else expansion(p,operands,options);
    measure_no_extra_field(p,extend ? extend_op : expand_op);
    measure_resume(p);
}
