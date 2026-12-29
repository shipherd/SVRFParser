#include "measurement_fields.h"

static const char *const words[]={"ALL","BY","HORIZONTAL","VERTICAL","REGION","RECTANGLE_FILTER",
                                  "COUNT","MEASURE","NOT","CONNECTED","GRID",NULL};
enum { ALL=1,BY,HORIZONTAL,VERTICAL,REGION,FILTER,COUNT,MEASURE,NOT,CONNECTED,GRID };
static const char *const methods[]={"EXT","INT","ENC",NULL};

static V *space_input(Parser *p) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (at(&view,i,"[") || at(&view,i,"(")) {
        claim_token(p,&view,i); p->i=i;
        return edge_directed_layer(p,1);
    }
    return measure_arg(p,words,LAYER,50,MEASURE_KEEP_NEXT,"DFM SPACE","an input layer");
}

void dfm_space(Parser *p,V *op) {
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    V *layers=get(op,"operands"),*cs=get(op,"constraints"),*fields=get(op,"modifiers");
    int flags=MEASURE_NUMERIC|MEASURE_KEEP_NEXT;
    Parser view;
    add(d,layers,space_input(p));
    size_t i=field_peek(p,&view);
    if (!has(&view,i,F_COMPARISON_SYMBOLS)) add(d,layers,space_input(p));
    measure_bounds(p,cs,words,"DFM SPACE",flags);
    if (!svrf_count(cs)) measure_issue(p,lit("DFM SPACE requires a distance constraint"),SIZE_MAX);

    i=field_peek(p,&view);
    int slot=measure_key(&view,i,words);
    const char *method="ALL";
    if (slot==ALL) {
        claim_token(p,&view,i); p->i=i+1;
    } else {
        size_t j=slot==BY ? nonl(&view,i+1) : i;
        int choice=slot==BY ? measure_key(&view,j,methods) : 0;
        if (!choice) measure_issue(p,lit("DFM SPACE requires BY EXT, BY INT, BY ENC or ALL"),i);
        method=choice==1 ? "BY EXT" : choice==2 ? "BY INT" : "BY ENC";
        claim_token(p,&view,j); p->i=j+1;
    }
    add(d,fields,measure_option(p,method,list(d),i));
    unsigned seen=0;
    int previous=0;
    for (;;) {
        i=field_peek(p,&view);
        int k=measure_key(&view,i,words);
        if (!k || (k==NOT && measure_key(&view,nonl(&view,i+1),words)!=CONNECTED)) break;
        const char *key=words[k-1];
        if (k==ALL || ((k==HORIZONTAL || k==VERTICAL) && seen && !(k==VERTICAL && seen==(1u<<HORIZONTAL))))
            measure_issue(p,join(d,join(d,lit("Unexpected "),lit(key)),lit(" after DFM SPACE method")),i);
        if (k==FILTER && previous!=REGION)
            measure_issue(p,lit("RECTANGLE_FILTER must follow REGION"),i);
        previous=k;
        slot=k==NOT ? CONNECTED : k;
        if (seen&(1u<<slot))
            measure_issue(p,join(d,lit("Repeated DFM SPACE "),lit(words[slot-1])),i);
        seen|=1u<<slot;
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d);
        if (k==COUNT) {
            measure_bounds(p,args,words,key,flags);
            if (!svrf_count(args)) measure_issue(p,lit("COUNT requires a shielding constraint"),SIZE_MAX);
        } else if (k==BY) {
            measure_require(p,"LAYER",key); key="BY LAYER";
            add(d,args,measure_arg(p,words,LAYER,50,MEASURE_KEEP_NEXT,key,"a shielding layer"));
        } else if (k==MEASURE || k==NOT) {
            measure_require(p,k==MEASURE ? "ALL" : "CONNECTED",key);
            key=k==MEASURE ? "MEASURE ALL" : "NOT CONNECTED";
        } else if (k==GRID) {
            add(d,args,measure_arg(p,words,SCALAR,35,flags,key,"a step"));
        }
        add(d,fields,measure_option(p,key,args,i));
    }
    measure_resume(p);
    measure_no_extra_field(p,"DFM SPACE");
}

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define issue(n,k,msg) diagnostic(d,"semantic.dfm_space." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static void constraint_bounds(Doc *d,V *cs,ScalarLookup numeric,void *ctx) {
    measure_nonnegative_bounds(d,cs,numeric,ctx,"semantic.dfm_space.range","Expected a non-negative bound",
                               "semantic.dfm_space.interval",BOUNDS_REAL);
    if (svrf_count(cs)==1) {
        V *c=ITEM(cs,0); Str op=svrf_text(get(c,"op"));
        if (!equals(op,"<") && !equals(op,"<=") && !equals(op,"=="))
            issue(c,"upper_bound","DFM SPACE requires an upper bound");
    }
}
static int filter_input(Doc *d,V *layer,int horizontal,ScalarLookup numeric,void *ctx) {
    if (!dimensional_implicit(layer)) return 1;
    if (!is_node(layer,N_ConstrainedExpr) || !equals(svrf_text(get(get(layer,"expr"),"op")),"ANGLE")) return 0;
    V *cs=get(layer,"constraints"),*c=ITEM(cs,0);
    if (svrf_count(cs)!=1 || !equals(svrf_text(get(c,"op")),"==")) return 0;
    double angle;
    return !known_scalar_using(d,get(c,"value"),&angle,numeric,ctx) || angle==(horizontal ? 90 : 0);
}
static int shield_matches(Doc *d,V **layers,V *ref) {
    LayerOperandKey key=layer_operand_key(d,ref);
    if (!key.name.size) return 1;
    for (size_t i=0;i<2;i++) {
        LayerOperandKey input=layer_operand_key(d,layers[i]);
        if (!input.name.size || (input.number==key.number && equal(input.name,key.name))) return 1;
    }
    return 0;
}
void validate_dfm_space(Doc *d,V *op,ScalarLookup numeric,GridLookup layer,void *ctx) {
    V *args=get(op,"operands"),*fields=get(op,"modifiers"),*inputs[2]={NULL,NULL};
    size_t count=svrf_count(args);
    int directed=0,horizontal=0,vertical=0,internal=0;
    V *filter=NULL;
    for (size_t i=0;i<count && i<2;i++) {
        V *x=ITEM(args,i);
        if (is_node(x,N_EdgeDirectedLayer)) {
            if (directed || !equals(svrf_text(get(x,"mode")),"positive"))
                issue(x,"edge_output","Only one positive edge selector is allowed");
            directed=1;
            x=get(x,"layer");
        }
        inputs[i]=x;
        if (layer(ctx,x)==GRID_ERROR) issue(x,"layer_kind","DFM SPACE requires polygon or edge inputs");
    }
    constraint_bounds(d,get(op,"constraints"),numeric,ctx);
    for (size_t i=0;i<svrf_count(fields);i++) {
        V *f=ITEM(fields,i),*values=get(f,"arguments"),*x=ITEM(values,0);
        Str k=svrf_text(get(f,"kind"));
        if (equals(k,"REGION") && directed) issue(f,"region","REGION cannot be used with edge output");
        else if (equals(k,"BY ENC") && count!=2) issue(f,"enclosure","BY ENC requires two input layers");
        else if (equals(k,"BY INT")) internal=1;
        else if (equals(k,"HORIZONTAL")) horizontal=1;
        else if (equals(k,"VERTICAL")) vertical=1;
        else if (equals(k,"COUNT")) constraint_bounds(d,values,numeric,ctx);
        else if (equals(k,"BY LAYER") && (count!=2 || !shield_matches(d,inputs,x)))
            issue(x,"shield","BY LAYER must select one of two inputs");
        else if (equals(k,"GRID")) {
            double step;
            if (checked_scalar(d,x,&step,numeric,ctx) && step<=0) issue(x,"grid","GRID requires a positive step");
        } else if (equals(k,"RECTANGLE_FILTER")) filter=f;
    }
    if (filter && (count!=1 || !internal || horizontal==vertical || svrf_count(fields)!=4 ||
                   (layer(ctx,inputs[0])==GRID_EDGE && !filter_input(d,inputs[0],horizontal,numeric,ctx))))
        issue(filter,"filter","RECTANGLE_FILTER requires a one-axis BY INT region on one input");
}
