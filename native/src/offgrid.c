#include "measurement_fields.h"
#include "pp_guards.h"
#include <math.h>

enum { INSIDE=1, OUTSIDE, RELATIVE, ABSOLUTE, CENTERS, EDGE, REGION, OFFSET, HINT };
static const char *const fields[]={"INSIDE","OUTSIDE","RELATIVE","ABSOLUTE","CENTERS","EDGE","REGION","OFFSET","HINT",NULL};
static const char *const of[]={"OF",NULL},*const by[]={"BY",NULL};

static size_t peek(const Parser *p,Parser *v) {
    operation_lookahead(p,v); return nonl(v,p->i);
}
static int follows(const Parser *v,size_t i,const char *const words[]) {
    return measure_key(v,nonl(v,i+1),words);
}
static int independent(const Parser *p,const Parser *v,size_t i) {
    if (i==p->i || !infix_line(v,i)) return 0;
    size_t j=nonl(v,i+1); int key=measure_key(v,j,fields);
    return !(key==INSIDE && follows(v,j,of)) &&
           !(at(v,i,"OFFSET") && (key==INSIDE || key==OUTSIDE) && follows(v,j,by));
}
static V *optional_number(Parser *p) {
    Parser v; size_t i=peek(p,&v);
    if (independent(p,&v,i)) return NULL;
    return measure_arg(p,fields,SCALAR,35,1,NULL,NULL);
}
static V *offset(Parser *p) {
    Doc *d=p->d; Parser v; V *args=list(d);
    size_t i=peek(p,&v);
    if (at(&v,i,"-")) measure_issue(p,lit("Negative OFFSET coordinates require parentheses"),i);
    V *x=optional_number(p);
    if (x) {
        i=peek(p,&v);
        if (at(&v,i,"-")) measure_issue(p,lit("Negative OFFSET coordinates require parentheses"),i);
        add(d,args,x); add(d,args,measure_arg(p,fields,SCALAR,35,1,"OFFSET","a y offset"));
    }
    i=peek(p,&v); int key=measure_key(&v,i,fields);
    if ((key==INSIDE || key==OUTSIDE) && follows(&v,i,by)) {
        const char *kind=key==INSIDE ? "INSIDE BY" : "OUTSIDE BY";
        claim_token(p,&v,i); p->i=i+1; measure_require(p,"BY","OFFSET");
        V *dist=list(d); add(d,dist,measure_arg(p,fields,SCALAR,35,1,kind,"a displacement"));
        add(d,args,measure_option(p,kind,dist,i));
    }
    if (!svrf_count(args)) measure_issue(p,lit("OFFSET requires two coordinates or a directional displacement"),SIZE_MAX);
    return args;
}
void offgrid(Parser *p,V *n) {
    Doc *d=p->d; Parser v;
    V *axes=get(n,"operands"),*ms=get(n,"modifiers");
    add(d,axes,measure_arg(p,fields,LAYER,50,0,"OFFGRID","an input layer"));
    add(d,axes,measure_arg(p,fields,SCALAR,35,1,"OFFGRID","a grid resolution"));
    V *y=optional_number(p); if (y) add(d,axes,y);
    for (;;) {
        size_t i=peek(p,&v); int key=measure_key(&v,i,fields);
        if (!key || independent(p,&v,i)) break;
        if ((key==INSIDE || key==OUTSIDE) && !(key==INSIDE && follows(&v,i,of))) {
            if (follows(&v,i,by)) measure_issue(p,lit("Each directional displacement requires its own OFFSET"),i);
            break;
        }
        claim_token(p,&v,i); p->i=i+1;
        V *args=key==OFFSET ? offset(p) : list(d); const char *kind=fields[key-1];
        if (key==INSIDE) {
            kind="INSIDE OF LAYER";
            measure_require(p,"OF",kind); measure_require(p,"LAYER",kind);
            add(d,args,measure_arg(p,fields,LAYER,50,0,kind,"a restriction layer"));
            size_t j=peek(p,&v); int mode=measure_key(&v,j,fields);
            if ((mode==RELATIVE || mode==ABSOLUTE) && !independent(p,&v,j)) {
                claim_token(p,&v,j); p->i=j+1; add(d,args,measure_option(p,fields[mode-1],list(d),j));
            }
        } else if (key==RELATIVE || key==ABSOLUTE) {
            measure_issue(p,join(d,lit(kind),lit(" requires INSIDE OF LAYER")),i);
        } else if (key==REGION) {
            V *value=optional_number(p); if (value) add(d,args,value);
        }
        add(d,ms,measure_option(p,kind,args,i));
    }
    measure_resume(p);
}
void check_offgrid_tail(Parser *p) {
    Parser v; size_t i=peek(p,&v);
    if (i==p->i && i<v.limit && (v.t[i].tag==T_NUM || v.t[i].tag==T_STR || at(&v,i,"(") || at(&v,i,"$")) &&
        !field_definition(&v,i)) measure_issue(p,lit("Unexpected extra OFFGRID numeric field"),i);
}

static int field_kind(const V *f) {
    Str k=svrf_text(svrf_field(f,"kind"));
    if (equals(k,"INSIDE OF LAYER")) return INSIDE;
    for (int i=CENTERS;i<=HINT;i++) if (equals(k,fields[i-1])) return i;
    return 0;
}
static unsigned flags(const V *ms) {
    unsigned result=0;
    for (size_t i=0;i<svrf_count(ms);i++) result|=1u<<field_kind(svrf_at(ms,i));
    return result;
}
GridKind grid_output_kind(V *v,V *shared,PPIndex *guards,PPRegion *owner,PPRegion *query) {
    if (is_node(v,N_ConstrainedExpr)) v=get(v,"expr");
    if (is_node(v,N_NumberLiteral)) {
        Str n=layer_digits(svrf_text(svrf_field(v,"value")));
        if (n.size && (n.size<7 || (n.size==7 && memcmp(n.data,"1048575",7)<=0))) return GRID_POLYGON;
    }
    Str op=svrf_text(svrf_field(v,"op"));
    if (drawn_check(op)) return GRID_ERROR;
    if (equals(op,"DFM EMPTY")) {
        const V *selector=svrf_at(svrf_field(v,"operands"),0);
        if (!is_node(selector,N_NumberLiteral)) return GRID_UNKNOWN;
        Str n=layer_digits(svrf_text(svrf_field(selector,"value")));
        if (equals(n,"1")) return GRID_POLYGON;
        if (equals(n,"2")) return GRID_EDGE;
        if (equals(n,"3")) return GRID_ERROR;
        return GRID_UNKNOWN;
    }
    if (dimensional_op(op)) {
        V *args=get(v,"operands"),*ms=get(v,"modifiers");
        size_t n=svrf_count(args); unsigned directed=0; int region=0,centerline=0;
        if (!svrf_count(get(v,"constraints")) || n<1 || n>2 || (equals(op,"ENC") && n!=2)) return GRID_UNKNOWN;
        for (size_t i=0;i<n;i++) directed+=(unsigned)is_node(svrf_at(args,i),N_EdgeDirectedLayer);
        if (directed) for (size_t i=0;i<n;i++) {
            const V *x=svrf_at(args,i);
            if (dimensional_implicit(is_node(x,N_EdgeDirectedLayer) ? svrf_field(x,"layer") : x)) return GRID_UNKNOWN;
        }
        for (size_t i=0;i<svrf_count(ms);i++) {
            Str m=svrf_text(svrf_at(ms,i));
            if (equals(m,"REGION") || equals(m,"REGION EXTENTS")) region=1;
            else if (equals(m,"CENTERLINE")) centerline=1;
            else if (!equals(m,"OPPOSITE") && !equals(m,"SINGULAR")) return GRID_UNKNOWN;
        }
        if (directed>1 || (directed && region) || (centerline && !region)) return GRID_UNKNOWN;
        return region ? GRID_POLYGON : directed ? GRID_EDGE : GRID_ERROR;
    }
    if (equals(op,"DFM SPACE")) {
        V *args=get(v,"operands"),*ms=get(v,"modifiers");
        for (size_t i=0;i<svrf_count(args);i++)
            if (is_node(svrf_at(args,i),N_EdgeDirectedLayer)) return GRID_EDGE;
        for (size_t i=0;i<svrf_count(ms);i++)
            if (equals(svrf_text(svrf_field(svrf_at(ms,i),"kind")),"REGION")) return GRID_POLYGON;
        return GRID_ERROR;
    }
    if (equals(op,"STAMP") || equals(op,"RECTANGLES") || equals(op,"DFM RECTANGLES") || equals(op,"RECTANGLE ENCLOSURE") || equals(op,"DFM FILL") ||
        equals(op,"DFM PROPERTY SINGLETON") || equals(op,"DFM PROPERTY NET")) return GRID_POLYGON;
    if (equals(op,"DFM DIRECTION")) return GRID_EDGE;
    if (equals(op,"DFM OR EDGE") || equals(op,"DFM SEGMENT")) return GRID_EDGE;
    if (equals(op,"DFM MERGE") || equals(op,"DFM DEANGLE") || equals(op,"DFM PARTITION") ||
        equals(op,"EXPAND EDGE") || equals(op,"DFM CONTOUR") || equals(op,"DFM CREATE LAYER POLYGONS") || equals(op,"DFM CIRCLE GENERATE") || equals(op,"DFM GCA") ||
        equals(op,"DFM JOGCLEAN") || equals(op,"DFM STRIPE") || equals(op,"DFM TRANSFORM")) return GRID_POLYGON;
    if (equals(op,"DFM SHIFT EDGE"))
        return is_node(svrf_at(get(v,"operands"),0),N_EdgeDirectedLayer) ? GRID_EDGE : GRID_ERROR;
    if (is_node(v,N_DRCOp) && length_selection(op)) return GRID_EDGE;
    if (is_node(v,N_DRCOp) && polygon_op_name(op)) return GRID_POLYGON;
    if (equals(op,"OFFGRID DIRECTIONAL")) return directional_output(v,shared,guards,owner,query);
    if (equals(op,"WITH NEIGHBOR") || equals(op,"NOT WITH NEIGHBOR")) {
        V *ms=get(v,"modifiers");
        for (size_t i=0;i<svrf_count(ms);i++) {
            const V *f=svrf_at(ms,i);
            if (!equals(svrf_text(svrf_field(f,"kind")),"CENTERS")) continue;
            const V *args=svrf_field(f,"arguments");
            for (size_t j=0;j<svrf_count(args);j++)
                if (equals(svrf_text(svrf_field(svrf_at(args,j),"kind")),"TIE")) return GRID_ERROR;
        }
        return GRID_POLYGON;
    }
    EdgePair mode=edge_pair_mode(op);
    if (mode) return mode==EDGE_PAIR_COUNT ? GRID_POLYGON : GRID_EDGE;
    if (equals(op,"ANGLE") || equals(op,"NOT ANGLE") || equals(op,"CONVEX EDGE")) return GRID_EDGE;
    if (equals(op,"MAGNIFY") || equals(op,"DEANGLE") || equals(op,"EXPAND TEXT") || equals(op,"DFM EXPAND EDGE") ||
        equals(op,"SHIFT") || equals(op,"SNAP") || equals(op,"DFM GROW") ||
        equals(op,"RECTANGLE") || equals(op,"NOT RECTANGLE") || equals(op,"SIZE") || equals(op,"GROW") ||
        equals(op,"SHRINK") || equals(op,"EXTENTS") || layout_extent_kind(op) || equals(op,"WITH WIDTH") || equals(op,"NOT WITH WIDTH") ||
        equals(op,"OR") || equals(op,"INSIDE CELL") || equals(op,"DFM ANALYZE") || equals(op,"DFM PITCH") ||
        equals(op,"DFM SIZE") || equals(op,"DFM WRAP") || equals(op,"DFM READ") || equals(op,"DFM TEXT") || equals(op,"DFM PROPERTY MERGE") || equals(op,"PUSH")) return GRID_POLYGON;
    if (equals(op,"OFFGRID")) {
        unsigned bits=flags(svrf_field(v,"modifiers"))&((1u<<EDGE)|(1u<<REGION));
        if (!bits) return GRID_ERROR;
        return bits==(1u<<EDGE) ? GRID_EDGE : bits==(1u<<REGION) ? GRID_POLYGON : GRID_UNKNOWN;
    }
    return GRID_UNKNOWN;
}
static void check(Doc *d,V *x,ScalarLookup lookup,void *ctx,const char *code,int positive,int integer) {
    double value;
    int invalid=integer && !integral_operand(d,x,lookup,ctx);
    if (checked_scalar(d,x,&value,lookup,ctx)) {
        double nearest=round(value),absval=fabs(value);
        int integral=floor(value)==value || (!is_node(x,N_NumberLiteral) && nearest!=0 &&
            fabs(value-nearest)<=fmin(1e-8,2*(nextafter(absval,INFINITY)-absval)));
        invalid|=(positive && value<=0) || (integer && !integral);
    }
    if (invalid)
        diagnostic(d,code,lit(positive ? integer ? "Expected a positive integer" : "Expected a positive value" : "Expected an integer"),
                   SVRF_ERROR,svrf_value_span(x));
}
#define issue(site,code,msg) diagnostic(d,"semantic.offgrid." code,lit(msg),SVRF_ERROR,svrf_value_span(site))
void validate_offgrid(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *ctx) {
    V *axes=get(op,"operands"),*ms=get(op,"modifiers");
    for (size_t i=1;i<svrf_count(axes);i++)
        check(d,(V *)svrf_at(axes,i),number,ctx,"semantic.offgrid.resolution",1,1);
    GridKind input=layer(ctx,(V *)svrf_at(axes,0));
    if (input==GRID_ERROR) issue(svrf_at(axes,0),"layer_kind","OFFGRID requires polygon or edge input");
    unsigned seen=0,all=flags(ms),outputs=(1u<<EDGE)|(1u<<REGION)|(1u<<HINT);
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i),*args=get(f,"arguments"); int k=field_kind(f); unsigned flag=1u<<k;
        if ((k!=OFFSET && (seen&flag)) || ((flag&outputs) && (seen&outputs)))
            issue(f,"option","Repeated or incompatible OFFGRID output or option");
        if (input==GRID_POLYGON && ((k==CENTERS && (seen&(1u<<EDGE))) || (k==EDGE && (seen&(1u<<CENTERS)))))
            issue(f,"layer_kind","EDGE and CENTERS together require edge input");
        if (k==INSIDE) {
            GridKind mask=layer(ctx,(V *)svrf_at(args,0));
            if (mask==GRID_EDGE || mask==GRID_ERROR) issue(svrf_at(args,0),"layer_kind","The restriction must be a polygon layer");
        }
        if (k==REGION) {
            if (input==GRID_EDGE && !(all&(1u<<CENTERS))) issue(f,"layer_kind","REGION on edge input requires CENTERS");
            if (svrf_count(args)) check(d,(V *)svrf_at(args,0),number,ctx,"semantic.offgrid.region",1,0);
        }
        if (k==OFFSET) for (size_t j=0;j<svrf_count(args);j++) {
            V *x=(V *)svrf_at(args,j);
            int side=is_node(x,N_GeometryOption);
            if (side && input==GRID_POLYGON) issue(x,"layer_kind","Directional displacement requires edge input");
            check(d,side ? (V *)svrf_at(get(x,"arguments"),0) : x,number,ctx,"semantic.offgrid.offset",side,1);
        }
        seen|=flag;
    }
}
