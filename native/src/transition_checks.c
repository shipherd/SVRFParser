#include "transition_fields.h"
#include "measurement_fields.h"
#include <math.h>
#include <stdlib.h>

typedef struct { Doc *d; ScalarLookup number; GridLookup layer; void *ctx; } Checks;
typedef unsigned char Slots[K_COUNT];
static void issue(Checks *c,const char *code,const char *msg,const V *site) {
    diagnostic(c->d,code,lit(msg),SVRF_ERROR,svrf_value_span(site));
}
static int value(Checks *c,const V *x,double *out) {
    return known_scalar_using(c->d,(V *)x,out,c->number,c->ctx);
}
static void polygon(Checks *c,const V *x) {
    GridKind kind=c->layer(c->ctx,(V *)x);
    if (kind!=GRID_UNKNOWN && kind!=GRID_POLYGON)
        issue(c,"semantic.transition.layer_kind","DFM TRANSITION requires a polygon layer here",x);
}
static int same_layer(Checks *c,const V *a,const V *b) {
    LayerOperandKey x=layer_operand_key(c->d,a),y=layer_operand_key(c->d,b);
    return x.name.size && x.number==y.number && equal(x.name,y.name);
}
static void unique(Checks *c,const V *fields,Slots seen) {
    for (size_t i=0;i<svrf_count(fields);i++) {
        const V *f=svrf_at(fields,i); if (!is_node(f,N_TransitionClause)) continue;
        int k=transition_kind(f);
        if (!k || k==K_GOOD || k==K_RANGE || k==K_VIAMSPACE) continue;
        if (k==K_OUTPUT2 || k==K_OUTPUT3) k=K_OUTPUT1;
        if (k==K_FOLLOW2) k=K_FOLLOW1;
        if (k==K_COVERVIAS) k=K_DOUBLEVIAS;
        if (seen[k]) issue(c,"semantic.transition.option","Repeated or conflicting transition option",f);
        seen[k]=1;
    }
}
typedef struct { double lo,hi; size_t index; const V *site; } Interval;
static int order(const void *x,const void *y) {
    const Interval *a=x,*b=y;
    if (a->lo!=b->lo) return a->lo<b->lo ? -1 : 1;
    return a->index<b->index ? -1 : a->index>b->index;
}
static void ranges(Checks *c,const V *rows) {
    size_t n=svrf_count(rows),used=0;
    Interval *all=alloc_array(c->d,n,sizeof(*all));
    for (size_t i=0;i<n;i++) {
        const V *r=svrf_at(rows,i),*a=svrf_field(r,"arguments"),*max=svrf_at(a,1);
        double lo=0,hi=INFINITY; int bounded=!is_node(max,N_TransitionClause);
        int l=value(c,svrf_at(a,0),&lo),h=!bounded || value(c,max,&hi);
        if (!bounded && i+1<n) issue(c,"semantic.transition.range","An unbounded RANGE must be last",r);
        if ((l && lo<0) || (h && hi<0)) issue(c,"semantic.transition.range","RANGE bounds cannot be negative",r);
        else if (l && h) {
            if (hi<=lo) issue(c,"semantic.transition.range","RANGE must have positive width",r);
            else all[used++]=(Interval){lo,hi,i,r};
        }
    }
    qsort(all,used,sizeof(*all),order); double end=-INFINITY;
    for (size_t j=0;j<used;j++) {
        if (all[j].lo<end) issue(c,"semantic.transition.range","RANGE interiors cannot overlap",all[j].site);
        if (all[j].hi>end) end=all[j].hi;
    }
}
static void check_field(Checks *c,const V *f,const Slots root) {
    int k=transition_kind(f); const V *a=svrf_field(f,"arguments");
    Slots local={0}; unique(c,a,local);
    if (k==K_SPACE3) {
        int modes=!is_node(svrf_at(a,0),N_TransitionClause)+(local[K_RECT] || local[K_SQUARE])+local[K_EUCLIDIAN];
        if (modes>1) issue(c,"semantic.transition.option","Choose scalar, rectangular/square, or radial via spacing",f);
    } else if (k==K_RDB) {
        if (local[K_ONLY] && root[K_OUTPUT1]) issue(c,"semantic.transition.option","RDB ONLY cannot be combined with OUTPUT",f);
        if (local[K_BY] && (local[K_WINDOW] || local[K_INSIDE]))
            issue(c,"semantic.transition.option","BY CELL cannot be combined with a reporting region",f);
    } else if (k==K_FSPACE) {
        double x,y;
        if (value(c,svrf_at(a,0),&x) && value(c,svrf_at(a,1),&y) && x>=y)
            issue(c,"semantic.transition.range","FSPACE must have positive width",f);
    }
    int positive=k==K_SPACE1 || k==K_SPACE2 || k==K_SPACE3 || k==K_MINEDGE1 || k==K_MINEDGE2 ||
        k==K_SIZE3 || k==K_RECT || k==K_SQUARE || k==K_EUCLIDIAN || k==K_DBLSPACE;
    for (size_t i=0;i<svrf_count(a);i++) {
        const V *x=svrf_at(a,i); double n;
        if (is_node(x,N_TransitionClause)) check_field(c,x,root);
        else if (transition_layer_at(f,i)) polygon(c,x);
        else if (k==K_MAXIMUM) {
            if (!integral_operand(c->d,(V *)x,c->number,c->ctx) || (value(c,x,&n) && (n<0 || !is_integer(n))))
                issue(c,"semantic.transition.maximum","RDB MAXIMUM requires a nonnegative integer or ALL",x);
        } else if ((positive || k==K_ENC1 || k==K_ENC2) && value(c,x,&n)) {
            if (positive && n<=0) issue(c,"semantic.transition.dimension","Transition spacing or size must be positive",x);
            else if ((k==K_ENC1 || k==K_ENC2) && n<0) issue(c,"semantic.transition.dimension","Via enclosure cannot be negative",x);
        }
    }
}
void validate_transition(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *ctx) {
    Checks c={d,number,layer,ctx}; Slots root={0}; int regions=0;
    V *ms=get(op,"modifiers"),*inputs=get(op,"operands"); unique(&c,ms,root);
    for (size_t j=0;j<svrf_count(inputs);j++) polygon(&c,svrf_at(inputs,j));
    if (same_layer(&c,svrf_at(inputs,0),svrf_at(inputs,1)))
        issue(&c,"semantic.transition.layer","The two interconnect layers must differ",svrf_at(inputs,1));
    for (size_t i=0;i<svrf_count(ms);i++) {
        const V *f=svrf_at(ms,i),*a=svrf_field(f,"arguments"); int k=transition_kind(f);
        if ((k==K_ENC1 || k==K_ENC2 || k==K_SIZE3) && root[K_USEVIAS])
            issue(&c,"semantic.transition.variant","Legacy dimensions cannot be combined with USEVIAS",f);
        if (k==K_VIAMSPACE && ++regions>3) issue(&c,"semantic.transition.option","At most three VIAMSPACE regions are allowed",f);
        if ((k==K_VIAENC1 || k==K_VIAENC2) && same_layer(&c,svrf_at(inputs,2),svrf_at(a,0)))
            issue(&c,"semantic.transition.layer","VIAENC requires a cut layer other than the insertion layer",svrf_at(a,0));
        if (k==K_START) measure_interval(d,(V *)a,"semantic.transition.interval",number,ctx);
        if (k==K_WIDTHENC1 || k==K_WIDTHENC2) ranges(&c,a);
        check_field(&c,f,root);
    }
}
