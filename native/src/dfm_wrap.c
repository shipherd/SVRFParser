#include "measurement_fields.h"

enum { BLOCK=1, ONE_D, TWO_D, EDGES, WIDTH, LENGTH, ANCHORSPACE, STEP, MINANCHOR,
       MINLENGTH, MINGAP, DISTRIBUTE, EXTEND, CORNER, CONFLICT, ALSO, ONLY };
static const char *const keys[]={"BLOCK","1D","2D","ANCHOR_EDGES","WIDTH","RECTLENGTH",
    "ANCHORSPACE","STEP","MINANCHOR","MINLENGTH","MINGAP","DISTRIBUTE","EXTEND","CORNER",
    "CONFLICT","45_ALSO","45_ONLY",NULL};
static const char *const dirs[]={"H","HORIZONTAL","V","VERTICAL","L","LONG","S","SHORT",NULL};
static const char *const one_dir[]={"H","HORIZONTAL","V","VERTICAL",NULL};
static const char *const corners[]={"OVERLAP","BALANCED","EMPTY",NULL};
static const char *const conflicts[]={"DEFAULT","CENTER","REMOVE",NULL};
static const char *const maximum[]={"MAX",NULL};
static const char *const angles[]={"45_ALSO","45_ONLY",NULL};

static V *choice(Parser *p,const char *owner,const char *const choices[],int optional) {
    Parser view; size_t i=field_peek(p,&view);
    int n=measure_key(&view,i,choices);
    if (!n) {
        if (!optional) measure_issue(p,join(p->d,lit(owner),lit(" requires a valid choice")),i);
        return NULL;
    }
    claim_token(p,&view,i); p->i=i+1;
    const char *word=choices[n-1];
    if (choices==dirs || choices==one_dir) word=dirs[(n-1)|1];
    return measure_option(p,word,list(p->d),i);
}
static V *number(Parser *p,const char *key,int optional) {
    if (!optional) measure_resume_before_field(p,1,keys);
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,key,optional ? NULL : "a numeric value");
}
static V *wrap_field(Parser *p,size_t start,int k) {
    const char *key=keys[k-1]; V *args=list(p->d),*v=NULL;
    if (k==ONE_D || k==TWO_D) add(p->d,args,choice(p,key,k==ONE_D ? one_dir : dirs,0));
    else if (k==EDGES) {
        for (int j=2;j;j--) {
            measure_resume_before_field(p,j,keys);
            add(p->d,args,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,key,"an edge layer"));
        }
        if ((v=choice(p,key,angles,1))!=NULL) add(p->d,args,v);
    } else if (k==CORNER || k==CONFLICT) add(p->d,args,choice(p,key,k==CORNER ? corners : conflicts,0));
    else if (k==LENGTH && (v=choice(p,key,maximum,1))!=NULL) add(p->d,args,v);
    else if (k==BLOCK) {
        add(p->d,args,number(p,key,0));
        add(p->d,args,measure_arg(p,keys+1,LAYER,50,MEASURE_KEEP_NEXT,key,"a block layer"));
    } else {
        if (k==EXTEND) { measure_require(p,"BY",key); key="EXTEND BY"; }
        add(p->d,args,number(p,key,0));
        if ((k==ANCHORSPACE || k==STEP) && (v=number(p,key,1))!=NULL) add(p->d,args,v);
    }
    return measure_option(p,key,args,start);
}
void dfm_wrap(Parser *p,V *op) {
    const char *name="DFM WRAP"; V *inputs=get(op,"operands");
    measure_resume_before_field(p,2,keys);
    add(p->d,inputs,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,name,"an anchor layer"));
    add(p->d,inputs,number(p,name,0));
    unsigned seen=0;
    static const int required[]={ONE_D,WIDTH,LENGTH,ANCHORSPACE,STEP};
    static const char *const by[]={"BY",NULL};
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,keys); const char *missing=NULL;
        for (size_t j=0;j<sizeof(required)/sizeof(required[0]);j++) {
            int slot=required[j];
            if (!(seen&(1u<<slot))) { missing=j ? keys[slot-1] : "wrap mode"; break; }
        }
        if (!(k==EXTEND && measure_key(&view,nonl(&view,i+1),by)) && measure_next_infix(p,name,missing)) break;
        if (!k) {
            if (missing) measure_issue(p,join(p->d,lit("DFM WRAP requires "),lit(missing)),i);
            break;
        }
        if (k==ALSO || k==ONLY) measure_issue(p,join(p->d,lit(keys[k-1]),lit(" requires ANCHOR_EDGES")),i);
        int slot=k==TWO_D || k==EDGES ? ONE_D : k;
        if (seen&(1u<<slot)) measure_issue(p,join(p->d,lit("DFM WRAP repeats "),lit(slot==ONE_D ? "wrap mode" : keys[k-1])),i);
        claim_token(p,&view,i); p->i=i+1;
        add(p->d,get(op,"modifiers"),wrap_field(p,i,k));
        seen|=1u<<slot;
    }
    measure_no_extra(p,name);
    measure_resume(p);
}

static void layer_kind(Doc *d,V *v,GridKind expected,GridLookup lookup,void *ctx) {
    GridKind k=lookup(ctx,v);
    if (k!=GRID_UNKNOWN && k!=expected)
        diagnostic(d,"semantic.wrap.layer_kind",lit(expected==GRID_EDGE ? "DFM WRAP requires an edge layer here" :
                   "DFM WRAP requires a polygon layer here"),SVRF_ERROR,svrf_value_span(v));
}
void validate_wrap(Doc *d,V *op,ScalarLookup scalar,GridLookup layer,void *ctx) {
    V *mods=get(op,"modifiers"); int one_d=0; double count;
    layer_kind(d,(V *)svrf_at(get(op,"operands"),0),GRID_POLYGON,layer,ctx);
    checked_scalar(d,(V *)svrf_at(get(op,"operands"),1),&count,scalar,ctx);
    for (size_t i=0;i<svrf_count(mods);i++)
        if (equals(svrf_text(svrf_field(svrf_at(mods,i),"kind")),"1D")) one_d=1;
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=(V *)svrf_at(mods,i),*args=get(f,"arguments"),*first=(V *)svrf_at(args,0);
        Str key=svrf_text(get(f,"kind")); double x;
        if (equals(key,"ANCHOR_EDGES")) {
            for (size_t j=0;j<2;j++) layer_kind(d,(V *)svrf_at(args,j),GRID_EDGE,layer,ctx);
        } else if (equals(key,"BLOCK")) {
            layer_kind(d,(V *)svrf_at(args,1),GRID_POLYGON,layer,ctx);
            if (checked_scalar(d,first,&x,scalar,ctx) && x<0)
                diagnostic(d,"semantic.wrap.block_distance",lit("BLOCK distance cannot be negative"),SVRF_ERROR,svrf_value_span(first));
        } else if (equals(key,"ANCHORSPACE") || equals(key,"STEP")) {
            if (svrf_count(args)==2 && !one_d)
                diagnostic(d,"semantic.wrap.end_space",lit("Separate end spacing requires 1D"),SVRF_ERROR,svrf_value_span(first));
            for (size_t j=0;j<svrf_count(args);j++) {
                V *a=(V *)svrf_at(args,j);
                if (checked_scalar(d,a,&x,scalar,ctx) && x<=0)
                    diagnostic(d,"semantic.wrap.spacing",lit("Wrap spacing must be positive"),SVRF_ERROR,svrf_value_span(a));
            }
        } else if (!is_node(first,N_GeometryOption) && checked_scalar(d,first,&x,scalar,ctx) && equals(key,"DISTRIBUTE") &&
                   x!=0 && x!=2 && x!=3 && x!=4 && x!=5 && x!=6)
            diagnostic(d,"semantic.wrap.distribute",lit("DISTRIBUTE requires mode 0, 2, 3, 4, 5 or 6"),SVRF_ERROR,svrf_value_span(first));
    }
}
