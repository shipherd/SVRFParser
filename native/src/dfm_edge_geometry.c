#include "measurement_fields.h"

enum { INSIDE=1, OUTSIDE, EXTEND, OFFSET, SINGLE, FLIP, CONFLICTS, BOTH, ENDSONLY, LEFT, RIGHT, ALL,
       PRODUCED, BY, CORNER, UNMERGED, FILL, FACTOR };
static const char *const keys[]={"INSIDE","OUTSIDE","EXTEND","OFFSET","SINGLE","FLIP","CONFLICTS","BOTH",
    "ENDSONLY","LEFT","RIGHT","ALL","PRODUCED","BY",NULL};
static const char *const directions[]={"INSIDE","OUTSIDE",NULL},*const by[]={"BY",NULL};
static const char *const expansion[]={"INSIDE","OUTSIDE","EXTEND","OFFSET","CORNER","UNMERGED","BY","FILL","FACTOR",NULL};
static const int expand_id[]={0,INSIDE,OUTSIDE,EXTEND,OFFSET,CORNER,UNMERGED,BY,FILL,FACTOR};
static const char *const facing[]={"LEFT","RIGHT","UP","DOWN","HORIZONTAL","VERTICAL","ORTHOGONAL",
    "A45","A135","A225","A315","POS45","NEG45","EXTEND","INPLACE","BY",NULL};
enum { LAST_MANHATTAN=7, LAST_FACING=13, D_EXTEND, D_INPLACE, D_BY };
static void consume(Parser *p,const Parser *view,size_t i) { claim_token(p,view,i); p->i=i+1; }
static V *property(Parser *p,const Parser *view,size_t i) {
    consume(p,view,i);
    V *v=node(p->d,N_DfmPropertyLabel,range(p,i,p->i));
    field(v,"name",strv(p->d,spelling(p,i))); return v;
}
static V *distance(Parser *p,const char *key,const char *const reserved[]) {
    Parser view; size_t i=field_peek(p,&view);
    if (i<view.limit && view.t[i].tag==T_STR && !field_definition(&view,i)) return property(p,&view,i);
    return measure_arg(p,reserved,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,key,"a distance or quoted property");
}
static void parse_facing(Parser *p,V *n) {
    Doc *d=p->d; V *mods=get(n,"modifiers"); Parser view;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    measure_resume_before_field(p,1,facing);
    add(d,get(n,"operands"),measure_arg(p,facing,LAYER,50,MEASURE_KEEP_NEXT,"DFM DIRECTION","a polygon or edge layer"));
    size_t i=field_peek(p,&view); int k=measure_key(&view,i,facing);
    if (!k || k>LAST_FACING) measure_issue(p,lit("DFM DIRECTION requires a direction"),i);
    consume(p,&view,i); add(d,mods,measure_option(p,facing[k-1],list(d),i));
    unsigned seen=0;
    for (;;) {
        operation_lookahead(p,&view); i=nonl(&view,p->i); k=measure_key(&view,i,facing);
        if (!k) break;
        const char *key=facing[k-1]; V *args=list(d);
        if ((k!=D_EXTEND && k!=D_INPLACE) || (seen&(1u<<k)))
            measure_issue(p,join(d,join(d,lit("Unexpected "),lit(key)),lit(" after DFM DIRECTION direction")),i);
        seen|=1u<<k; consume(p,&view,i);
        if (k==D_EXTEND) {
            size_t j=field_peek(p,&view);
            if (measure_key(&view,j,facing)!=D_BY) measure_issue(p,lit("EXTEND requires BY"),j);
            consume(p,&view,j); key="EXTEND BY"; add(d,args,distance(p,key,facing));
        }
        add(d,mods,measure_option(p,key,args,i));
    }
    measure_resume(p);
}
void dfm_edge_geometry(Parser *p,V *n) {
    if (equals(svrf_text(get(n,"op")),"DFM DIRECTION")) { parse_facing(p,n); return; }
    Doc *d=p->d; Parser view; V *input,*mods=get(n,"modifiers");
    int expand=equals(svrf_text(get(n,"op")),"DFM EXPAND EDGE");
    const char *name=expand ? "DFM EXPAND EDGE" : "DFM SHIFT EDGE";
    const char *const *reserved=expand ? expansion : keys;
    measure_resume_before_field(p,1,directions);
    size_t i=field_peek(p,&view);
    if (!expand && at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i; input=edge_directed_layer(p,0);
    } else input=measure_arg(p,reserved,LAYER,50,MEASURE_KEEP_NEXT,name,"an input layer");
    add(d,get(n,"operands"),input);
    i=field_peek(p,&view);
    if (!measure_key(&view,i,directions)) measure_issue(p,join(d,lit(name),lit(" requires INSIDE BY or OUTSIDE BY")),i);
    unsigned seen=0;
    for (;;) {
        int id=measure_key(&view,i,reserved),k=expand ? expand_id[id] : id;
        if (!k || (k>ENDSONLY && k!=CORNER && k!=UNMERGED)) break;
        const char *key=reserved[id-1]; V *args;
        if (k<=OUTSIDE && seen) {
            size_t j=nonl(&view,i+1);
            if (!measure_key(&view,j,by)) {
                if (j>=view.limit || view.t[j].tag==T_PP || view.t[j].tag==T_AT ||
                    at(&view,j,")") || at(&view,j,"}") || field_definition(&view,j))
                    measure_issue(p,join(d,join(d,lit(name),lit(" requires BY after ")),lit(key)),i);
                break;
            }
        }
        int slot=!expand && k==OUTSIDE ? INSIDE : k;
        if (seen&(1u<<slot)) measure_issue(p,join(d,join(d,lit(name),lit(" repeats ")),lit(!expand && slot==INSIDE ? "direction" : key)),i);
        seen|=1u<<slot; consume(p,&view,i); args=list(d);
        if (k<=EXTEND) {
            int produced=!expand && k==EXTEND && field_take(p,"PRODUCED");
            measure_require(p,"BY",produced ? "EXTEND PRODUCED" : key);
            key=k==INSIDE ? "INSIDE BY" : k==OUTSIDE ? "OUTSIDE BY" : produced ? "EXTEND PRODUCED BY" : "EXTEND BY";
            add(d,args,distance(p,key,reserved));
        } else if (k==CORNER) {
            measure_require(p,"FILL",key); key="CORNER FILL";
        } else if (k==OFFSET || k==ENDSONLY) {
            add(d,args,distance(p,key,reserved));
            if (k==ENDSONLY) {
                size_t j=field_peek(p,&view); int sel=measure_key(&view,j,keys);
                if (sel>=LEFT && sel<=ALL) {
                    consume(p,&view,j);
                    add(d,args,measure_option(p,keys[sel-1],list(d),j));
                } else if (j<view.limit && view.t[j].tag==T_STR && !field_definition(&view,j)) add(d,args,property(p,&view,j));
                else measure_issue(p,lit("ENDSONLY requires LEFT, RIGHT, ALL or a quoted property"),j);
            }
        }
        add(d,mods,measure_option(p,key,args,i));
        operation_lookahead(p,&view); i=nonl(&view,p->i);
    }
    measure_resume(p);
}

void validate_dfm_edge_geometry(Doc *d,V *n,ScalarLookup number,GridLookup layer,void *ctx) {
    V *input=(V *)svrf_at(get(n,"operands"),0),*mods=get(n,"modifiers");
    Str op=svrf_text(get(n,"op")); int expand=equals(op,"DFM EXPAND EDGE");
    if (equals(op,"DFM DIRECTION")) {
        if (layer(ctx,input)==GRID_ERROR)
            diagnostic(d,"semantic.dfm_direction.layer_kind",lit("DFM DIRECTION requires a polygon or edge layer"),SVRF_ERROR,svrf_value_span(input));
        Str mode=svrf_text(svrf_field(svrf_at(mods,0),"kind")); int manhattan=0;
        for (size_t j=0;j<LAST_MANHATTAN;j++) if (equals(mode,facing[j])) manhattan=1;
        for (size_t j=1;j<svrf_count(mods);j++) {
            V *f=(V *)svrf_at(mods,j);
            if (!equals(svrf_text(get(f,"kind")),"EXTEND BY")) continue;
            if (!manhattan)
                diagnostic(d,"semantic.dfm_direction.extend",lit("EXTEND BY requires a Manhattan direction"),SVRF_ERROR,svrf_value_span(f));
            V *v=(V *)svrf_at(get(f,"arguments"),0);
            if (is_node(v,N_DfmPropertyLabel)) {
                if (!svrf_text(get(v,"name")).size)
                    diagnostic(d,"semantic.dfm_direction.property",lit("Expected a nonempty DFM property name"),SVRF_ERROR,svrf_value_span(v));
            } else { double x; checked_scalar(d,v,&x,number,ctx); }
        }
        return;
    }
    int directed=is_node(input,N_EdgeDirectedLayer);
    if (directed) input=get(input,"layer");
    GridKind kind=layer(ctx,input);
    if (kind==GRID_POLYGON)
        diagnostic(d,expand ? "semantic.expand_edge.layer_kind" : "semantic.shift_edge.layer_kind",
                   join(d,op,lit(" requires a derived edge or error layer")),SVRF_ERROR,svrf_value_span(input));
    int single=0,pair=0,coincident=0;
    int corner=0,extension=0,offset=0,directions_seen=0;
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=(V *)svrf_at(mods,i),*args=get(f,"arguments"); Str k=svrf_text(get(f,"kind"));
        int s=equals(k,"SINGLE"),p=equals(k,"OFFSET") || equals(k,"EXTEND PRODUCED BY");
        int c=equals(k,"BOTH") || equals(k,"CONFLICTS"),ends=equals(k,"ENDSONLY");
        int dir=equals(k,"INSIDE BY") || equals(k,"OUTSIDE BY");
        if (expand) {
            int cf=equals(k,"CORNER FILL"),off=equals(k,"OFFSET"),ext=equals(k,"EXTEND BY");
            if ((cf && (extension || offset)) || (corner && (ext || off)))
                diagnostic(d,"semantic.expand_edge.corner",lit("CORNER FILL cannot be combined with EXTEND BY or OFFSET"),SVRF_ERROR,svrf_value_span(f));
            if ((off && directions_seen==2) || (dir && offset && directions_seen))
                diagnostic(d,"semantic.expand_edge.offset_direction",lit("OFFSET allows only one expansion direction"),SVRF_ERROR,svrf_value_span(f));
            corner|=cf; offset|=off; extension|=ext; directions_seen+=dir;
        } else if ((directed && (s || p)) || (!directed && (c || ends)))
            diagnostic(d,"semantic.shift_edge.output",join(d,k,lit(" is not available in this output mode")),SVRF_ERROR,svrf_value_span(f));
        else if ((s && pair) || (p && single) || (c && coincident))
            diagnostic(d,"semantic.shift_edge.conflict",join(d,k,lit(" conflicts with an earlier output option")),SVRF_ERROR,svrf_value_span(f));
        else if (ends && kind==GRID_ERROR)
            diagnostic(d,"semantic.shift_edge.ends_input",lit("ENDSONLY requires derived edge input"),SVRF_ERROR,svrf_value_span(input));
        single|=s; pair|=p; coincident|=c;
        for (size_t j=0;j<svrf_count(args);j++) {
            V *v=(V *)svrf_at(args,j); double x;
            if (is_node(v,N_DfmPropertyLabel)) {
                if (!svrf_text(get(v,"name")).size)
                    diagnostic(d,expand ? "semantic.expand_edge.property" : "semantic.shift_edge.property",
                               lit("Expected a nonempty edge property name"),SVRF_ERROR,svrf_value_span(v));
            } else if (!is_node(v,N_GeometryOption) && checked_scalar(d,v,&x,number,ctx) && expand && dir && x<0)
                diagnostic(d,"semantic.expand_edge.distance",lit("Expansion distance cannot be negative"),SVRF_ERROR,svrf_value_span(v));
        }
    }
}
