#include "measurement_fields.h"

static const char operation_name[]="RECTANGLE ENCLOSURE";
static const char *const words[]={
    "OPPOSITE","SQUARE","EXTENDED","ALSO","STRADDLING","ONLY",
    "GOOD","BAD","ABUT","SINGULAR","OUTSIDE","ORTHOGONAL",NULL
};
enum { OPPOSITE=1,SQUARE,EXTENDED,ALSO,STRADDLING,ONLY,GOOD,BAD,ABUT,SINGULAR,OUTSIDE,ORTHOGONAL };

static V *side(Parser *p,const char *rule) {
    Doc *d=p->d;
    Parser view;
    size_t start=field_peek(p,&view);
    int flags=MEASURE_NUMERIC|MEASURE_KEEP_NEXT;
    V *value=measure_arg(p,words,SCALAR,35,flags,rule,"four spacings"),*metric=NULL;
    size_t i=field_peek(p,&view);
    int k=measure_key(&view,i,words);
    if (k==OPPOSITE || k==SQUARE) {
        const char *key=words[k-1];
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d);
        size_t j=field_peek(p,&view);
        if (k==OPPOSITE && measure_key(&view,j,words)==EXTENDED) {
            claim_token(p,&view,j); p->i=j+1;
            key="OPPOSITE EXTENDED";
            add(d,args,measure_arg(p,words,SCALAR,35,flags,key,"a distance"));
        }
        metric=measure_option(p,key,args,i);
    }
    V *s=node(d,N_EnclosureSide,range(p,start,p->i));
    field(s,"spacing",value); field(s,"metric",metric);
    return s;
}

void rectangle_enclosure(Parser *p,V *op) {
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    V *layers=get(op,"operands"),*mods=get(op,"modifiers");
    const char *const *options=words+GOOD-1;
    for (int n=2;n;n--) {
        measure_resume_before_field(p,n,options);
        add(d,layers,measure_arg(p,options,LAYER,50,MEASURE_KEEP_NEXT,operation_name,"two polygon layers"));
    }
    unsigned seen=0;
    for (;;) {
        Parser view;
        size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,words);
        if (k<GOOD) break;
        if (k==OUTSIDE && measure_key(&view,nonl(&view,i+1),words)!=ALSO) break;
        const char *key=words[k-1];
        if (k!=GOOD && k!=BAD && (seen&(1u<<k)))
            measure_issue(p,join(d,lit("Repeated RECTANGLE ENCLOSURE "),lit(key)),i);
        seen|=1u<<k;
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d);
        if (k==GOOD || k==BAD) {
            for (int j=0;j<4;j++) add(d,args,side(p,key));
        } else if (k==ABUT) {
            measure_bounds(p,args,words,key,MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
        } else if (k==OUTSIDE) {
            measure_require(p,"ALSO",key);
            key="OUTSIDE ALSO";
            size_t j=field_peek(p,&view);
            if (measure_key(&view,j,words)==STRADDLING) {
                claim_token(p,&view,j); p->i=j+1;
                key="OUTSIDE ALSO STRADDLING";
            }
        } else if (k==ORTHOGONAL) {
            measure_require(p,"ONLY",key);
            key="ORTHOGONAL ONLY";
        }
        add(d,mods,measure_option(p,key,args,i));
    }
    if (!(seen&((1u<<GOOD)|(1u<<BAD))))
        measure_issue(p,lit("RECTANGLE ENCLOSURE requires a GOOD or BAD rule"),SIZE_MAX);
    measure_resume(p);
    measure_no_extra_field(p,operation_name);
}

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define issue(n,k,msg) diagnostic(d,"semantic.rectangle_enclosure." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

void validate_rectangle_enclosure(Doc *d,V *op,ScalarLookup numeric,GridLookup layer,void *ctx) {
    V *layers=get(op,"operands"),*mods=get(op,"modifiers");
    for (size_t i=0;i<svrf_count(layers);i++) {
        V *x=ITEM(layers,i);
        GridKind kind=layer(ctx,x);
        if (kind==GRID_EDGE || kind==GRID_ERROR)
            issue(x,"layer_kind","RECTANGLE ENCLOSURE requires polygon layers");
    }
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=ITEM(mods,i),*args=get(f,"arguments");
        Str k=svrf_text(get(f,"kind"));
        double val;
        if (equals(k,"ABUT")) {
            for (size_t j=0;j<svrf_count(args);j++) {
                V *c=ITEM(args,j);
                if (checked_scalar(d,get(c,"value"),&val,numeric,ctx) &&
                    (val<0 || val>=180 || (val==0 && equals(svrf_text(get(c,"op")),"<"))))
                    issue(c,"angle","ABUT angles must be in [0, 180)");
            }
            measure_interval(d,args,"semantic.rectangle_enclosure.interval",numeric,ctx);
        } else if (equals(k,"GOOD") || equals(k,"BAD")) {
            for (size_t j=0;j<svrf_count(args);j++) {
                V *s=ITEM(args,j),*value=get(s,"spacing"),*metric=get(s,"metric");
                if (checked_scalar(d,value,&val,numeric,ctx) && (val<0 || (val==0 && metric)))
                    issue(value,"spacing","Spacing must be non-negative and positive with a metric");
                V *distance=metric ? ITEM(get(metric,"arguments"),0) : NULL;
                if (distance && checked_scalar(d,distance,&val,numeric,ctx) && val<=0)
                    issue(distance,"extension","OPPOSITE EXTENDED requires a positive distance");
            }
        }
    }
}
