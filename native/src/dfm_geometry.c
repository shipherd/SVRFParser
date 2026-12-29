#include "internal.h"

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define issue(v,code,msg) diagnostic(d,"semantic.dfm_" code,lit(msg),SVRF_ERROR,svrf_value_span(v))

static void check_polygon(Doc *d,Str name,V *v,GridKind k) {
    if (k==GRID_EDGE || k==GRID_ERROR)
        diagnostic(d,"semantic.dfm_geometry.layer_kind",join(d,name,lit(" requires a polygon layer")),
                   SVRF_ERROR,svrf_value_span(v));
}

void validate_dfm_geometry(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *ctx) {
    Str name=svrf_text(get(op,"op"));
    int segment=equals(name,"DFM SEGMENT"),density=equals(name,"DFM DENSITY");
    int classify=equals(name,"DFM CLASSIFY"),generate=equals(name,"DFM CIRCLE GENERATE");
    if (!segment && !density && !classify && !generate && !equals(name,"DFM CIRCLE ANALYZE") &&
        !equals(name,"DFM STADIUM ANALYZE") && !equals(name,"DFM TEARDROP ANALYZE") &&
        !equals(name,"DFM JOGCLEAN") && !equals(name,"DFM TRANSFORM") && !equals(name,"DFM STRIPE")) return;
    V *args=get(op,"operands"),*mods=get(op,"modifiers");
    double x;
    for (size_t i=0;!classify && i<svrf_count(args);i++) {
        V *v=ITEM(args,i);
        if (!i || density) {
            if (segment && is_node(v,N_ConstrainedExpr)) v=get(v,"expr");
            GridKind k=layer(ctx,v);
            if (segment) {
                if (k==GRID_POLYGON || k==GRID_ERROR)
                    issue(v,"segment.layer_kind","DFM SEGMENT requires an edge layer");
            } else check_polygon(d,name,v,k);
        } else if (generate && checked_finite_scalar(d,v,&x,number,ctx) &&
                   (x<=0 || !is_integer(x) || !integral_operand(d,v,number,ctx))) {
            issue(v,"circle.vertices","Expected a positive integer vertex count");
        } else if (segment && checked_scalar(d,v,&x,number,ctx) && x<0) {
            issue(v,"segment.range","Segment counts and lengths must be nonnegative");
        }
    }
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=ITEM(mods,i);
        if (!is_node(f,N_GeometryOption) && !is_node(f,N_DensityDimensions)) continue;
        Str key=svrf_text(get(f,"kind"));
        V *values=get(f,is_node(f,N_DensityDimensions) ? "values" : "arguments");
        if (equals(key,"DISTRIBUTE")) {
            V *v=ITEM(values,0);
            if (checked_finite_scalar(d,v,&x,number,ctx) &&
                (x<0 || x>6 || !is_integer(x) || (segment && x==1) || !integral_operand(d,v,number,ctx)))
                diagnostic(d,"semantic.dfm_geometry.distribute",join(d,lit("Invalid distribution mode for "),name),
                           SVRF_ERROR,svrf_value_span(v));
        } else if (equals(name,"DFM TRANSFORM") && equals(key,"INPLACE") && svrf_count(values)) {
            V *mode=ITEM(values,0);
            if (is_node(mode,N_GeometryOption) && equals(svrf_text(get(mode,"kind")),"CLUSTER")) {
                V *v=ITEM(get(mode,"arguments"),0);
                check_polygon(d,name,v,layer(ctx,v));
            }
        } else if (density && (equals(key,"WINDOW") || equals(key,"STEP"))) {
            for (size_t j=0;j<svrf_count(values);j++) {
                V *v=ITEM(values,j);
                if (checked_scalar(d,v,&x,number,ctx) && x<=0)
                    issue(v,"density.dimension","Window and step dimensions must be positive");
            }
        } else if (classify && equals(key,"PROPERTY")) {
            for (size_t j=0;j<svrf_count(values);j++) {
                V *child=ITEM(values,j);
                if (!is_node(child,N_GeometryOption)) continue;
                V *v=ITEM(get(child,"arguments"),0);
                if (checked_scalar(d,v,&x,number,ctx) && x<0)
                    issue(v,"classify.tolerance","A property tolerance cannot be negative");
            }
        }
    }
}
