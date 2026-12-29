#include "measurement_fields.h"

typedef struct {
    Doc *d;
    LayerOperandKey *keys;
    size_t count;
    int variant,unknown;
    ScalarLookup lookup;
    void *ctx;
} RatioCheck;

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define TEXT(v,k) svrf_text(svrf_field(v,k))
#define issue(d,n,k,msg) diagnostic(d,"semantic.ratio." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static void check_input(RatioCheck *r,const V *v) {
    if (r->unknown || !r->count) return;
    LayerOperandKey k=layer_operand_key(r->d,v);
    if (!k.name.size) return;
    for (size_t i=0;i<r->count;i++)
        if (k.number==r->keys[i].number && equal(k.name,r->keys[i].name)) return;
    issue(r->d,v,"input","Expected a layer from this ratio's input list");
}

static svrf_visit check_call(void *context,const V *call) {
    if (!is_node(call,N_FuncCall)) return SVRF_VISIT_CHILDREN;
    RatioCheck *r=context; Str f=TEXT(call,"name");
    int area=equals(f,"AREA"),geometry=r->variant==2 ? equals(f,"VALUE") :
        area || (r->variant==1 && (equals(f,"COUNT") || equals(f,"PERIMETER")));
    int math=measure_math_arity(f);
    if (!geometry && !math) {
        issue(r->d,call,"function","Function is not defined for this ratio form");
        return SVRF_VISIT_CHILDREN;
    }
    size_t arity=math ? (size_t)math : area && r->variant==3 ? 0u : 1u;
    const V *args=svrf_field(call,"args"),*arg=svrf_at(args,0);
    if (svrf_count(args)!=arity) { issue(r->d,call,"arity","Incorrect number of arguments to ratio function"); }
    else if (geometry && arity) {
        if (is_node(arg,N_LayerRef) || is_node(arg,N_StringLiteral) || is_node(arg,N_NumberLiteral)) check_input(r,arg);
        else { issue(r->d,arg,"input","Expected an input layer, not a calculation"); }
    }
    return SVRF_VISIT_CHILDREN;
}

static void check_report(RatioCheck *r,V *m,V *bounds,int split) {
    V *fields=get(m,"fields"); size_t layers=0; double x;
    for (size_t i=0;i<svrf_count(fields);i++) layers+=is_node(ITEM(fields,i),N_RatioReportLayer)!=0;
    for (size_t i=0;i<svrf_count(fields);i++) {
        V *f=ITEM(fields,i);
        if (is_node(f,N_RatioReportLayer)) {
            V *max=get(f,"maximum"); check_input(r,get(f,"layer"));
            if (max && checked_finite_scalar(r->d,max,&x,r->lookup,r->ctx) &&
                (!is_integer(x) || !integral_operand(r->d,max,r->lookup,r->ctx)))
                issue(r->d,max,"maximum","MAXIMUM requires a non-negative integer");
        } else if (equals(TEXT(f,"kind"),"MAG")) {
            V *mag=ITEM(get(f,"arguments"),0);
            if (known_scalar(r->d,mag,&x) && x<=0) issue(r->d,mag,"mag","MAG must be positive");
        } else if (!layers && !split) { issue(r->d,f,"by_layer","BY LAYER requires a report layer"); }
    }
    for (size_t i=0;i<svrf_count(bounds);i++) {
        V *bound=ITEM(bounds,i);
        if (equals(TEXT(bound,"op"),"==") && known_scalar(r->d,get(bound,"value"),&x) && x==0) {
            issue(r->d,m,"zero_report","RDB cannot be used with == 0"); break;
        }
    }
}

void validate_ratio(Doc *d,V *op,int variant,int in_macro,ScalarLookup lookup,void *ctx) {
    enum { FORMULA, RDB, INSIDE, ACC, UNIQUE, FIELDS };
    V *args=get(op,"operands"),*mods=get(op,"modifiers"),*seen[FIELDS]={0};
    size_t n=svrf_count(args); int over=0,split=0;
    RatioCheck r={d,n ? alloc_array(d,n,sizeof(LayerOperandKey)) : NULL,n,variant,in_macro,lookup,ctx};
    for (size_t i=0;i<n;i++) {
        V *a=ITEM(args,i);
        if (is_node(a,N_RatioInput)) {
            if (svrf_boolean(get(a,"over"))) {
                if (!i || over) issue(d,a,"over","OVER must follow a numerator and can appear only once");
                over=1;
            }
            a=get(a,"layer");
        }
        r.keys[i]=layer_operand_key(d,a);
        if (!r.keys[i].name.size) r.unknown=1;
    }
    if (variant!=1 && n>2) issue(d,ITEM(args,2),"input_count","This ratio requires exactly two input layers");
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *m=ITEM(mods,i);
        split|=is_node(m,N_OperationClause)||is_node(m,N_IfDef)||is_node(m,N_IfDefExp)||is_node(m,N_IfExpr);
    }
    r.unknown|=split;
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *m=ITEM(mods,i); int field;
        if (is_node(m,N_BracketExpr)) {
            field=FORMULA;
            svrf_status rc=svrf_walk(m,check_call,&r);
            if (rc!=SVRF_OK) longjmp(d->failure,rc);
        } else if (is_node(m,N_RatioReport)) {
            field=RDB; check_report(&r,m,get(op,"constraints"),split);
        } else if (is_node(m,N_GeometryOption)) {
            Str k=TEXT(m,"kind");
            if (equals(k,"ACCUMULATE")) field=ACC;
            else if (equals(k,"INSIDE OF LAYER")) field=INSIDE;
            else if (equals(k,"UNIQUE")) field=UNIQUE;
            else continue;
        } else continue;
        if (seen[field]) issue(d,m,"duplicate","Repeated ratio field");
        if (variant!=1 && field!=FORMULA && !(variant==3 && field==UNIQUE))
            issue(d,m,"option","Field is not available in this ratio form");
        seen[field]=m;
    }
    if (split) return;
    if (n && (n==1 || variant!=1) && !seen[FORMULA])
        issue(d,op,"formula","This ratio form requires a bracketed calculation");
    size_t named=svrf_count(get(seen[ACC],"arguments"));
    if (seen[INSIDE] && (named || seen[RDB]))
        issue(d,seen[INSIDE],"inside","INSIDE OF LAYER excludes RDB and named ACCUMULATE layers");
    if (named>1 && !seen[RDB])
        issue(d,seen[ACC],"accumulate","Multiple accumulation layers require RDB");
}
