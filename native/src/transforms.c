#include "measurement_fields.h"

static void shift_geometry(Parser *p,V *n) {
    static const char *const by[]={"BY",NULL};
    static const char *const labels[]={"an x offset","a y offset"};
    V *axes=list(p->d);
    add(p->d,get(n,"operands"),measure_arg(p,by,LAYER,50,0,"SHIFT","a layer"));
    Parser view; size_t i=field_peek(p,&view);
    if (!measure_key(&view,i,by)) measure_issue(p,lit("SHIFT requires BY"),i);
    claim_token(p,&view,i); p->i=i+1;
    for (size_t k=0;k<2;k++) {
        size_t j=field_peek(p,&view);
        if (at(&view,j,"-")) measure_issue(p,lit("Negative SHIFT offsets require parentheses"),j);
        add(p->d,axes,measure_arg(p,by,SCALAR,35,1,"SHIFT BY",labels[k]));
    }
    add(p->d,get(n,"modifiers"),measure_option(p,"BY",axes,i));
    measure_resume(p);
}

const char *transform_name(Str op) {
    if (equals(op,"SHIFT")) return "SHIFT";
    if (equals(op,"SNAP")) return "SNAP";
    if (equals(op,"ROTATE")) return "ROTATE";
    if (equals(op,"MAGNIFY")) return "MAGNIFY";
    if (equals(op,"DEANGLE")) return "DEANGLE";
    if (equals(op,"EXPAND TEXT")) return "EXPAND TEXT";
    return NULL;
}
static const char *const by[]={"BY",NULL};
static const char *const modes[]={"ALL","SKEW","ORTHOGONAL","ONLY",NULL};
static const char *const text_keys[]={"PRIMARY","CASE","BY",NULL};
static void consume(Parser *p,const Parser *view,size_t j) { claim_token(p,view,j); p->i=j+1; }
static void expand_text(Parser *p,V *n) {
    const char *name="EXPAND TEXT"; V *args=get(n,"operands"),*ms=get(n,"modifiers"); Parser view;
    measure_resume_before_field(p,2,by); measure_resume_before_field(p,1,by);
    size_t i=field_peek(p,&view);
    if (i>=view.limit || measure_key(&view,i,by) || field_definition(&view,i) ||
        !(part(&view,i) || at(&view,i,"?") || at(&view,i,"$")) ||
        (i!=p->i && (infix_line(&view,i) || field_starts_statement(&view,i))))
        measure_issue(p,lit("EXPAND TEXT requires a text name or pattern"),i);
    claim_token(p,&view,i); p->i=i;
    add(p->d,args,filter_name(p,1));
    i=field_peek(p,&view);
    if (!measure_key(&view,i,by)) {
        int signed_layer=at(&view,i,"+") || at(&view,i,"-");
        measure_resume_before_field(p,1,by);
        add(p->d,args,measure_arg(p,by,signed_layer ? SCALAR : LAYER,50,MEASURE_KEEP_NEXT,name,"an original text layer or BY"));
    }
    measure_require(p,"BY",name);
    V *size=measure_arg(p,text_keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,"EXPAND TEXT BY","a marker size");
    add(p->d,ms,pair(p->d,strv(p->d,lit("BY")),size));
    int order=0;
    for (;;) {
        i=field_peek(p,&view); int key=measure_key(&view,i,text_keys);
        if (key!=1 && key!=2) break;
        if (order>=key) measure_issue(p,join(p->d,join(p->d,lit("Repeated or out-of-order "),lit(text_keys[key-1])),lit(" option after EXPAND TEXT")),i);
        consume(p,&view,i); measure_require(p,key==1 ? "ONLY" : "SENSITIVE",text_keys[key-1]);
        add(p->d,ms,strv(p->d,lit(key==1 ? "PRIMARY ONLY" : "CASE SENSITIVE"))); order=key;
    }
    measure_resume(p);
}
static V *snap_grid(Parser *p,const char *label) {
    /* Don't let a dangling sign pull the next directive into the scalar. */
    static const char *const offgrid[]={"OFFGRID",NULL};
    Parser view; operation_lookahead(p,&view);
    size_t start=nonl(&view,p->i),i=start;
    for (;;) {
        while (at(&view,i,"+") || at(&view,i,"-")) i=nonl(&view,i+1);
        if (i<view.limit && view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::")) {
            if (i==start && !label && field_starts_statement(&view,i)) return NULL;
            int directive=at(&view,i,"SNAP") && measure_key(&view,nonl(&view,i+1),offgrid);
            if (directive || (i!=start && view.t[i-1].tag==T_NL && starts_line(&view,i))) {
                p->window.claimed=p->recovery_stop=i;
                syntax_at(p,i,lit("SNAP requires a grid"));
            }
        }
        size_t end=measure_atom_end(&view,i);
        if (end==SIZE_MAX) {
            if (at(&view,i,"(")) {
                p->i=i;
                measure_issue(p,lit("Expected ) after SNAP grid"),i);
            }
            break;
        }
        i=nonl(&view,end);
        if (!at(&view,i,"+") && !at(&view,i,"-")) break;
    }
    return measure_arg(p,by,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,"SNAP",label);
}
void transform_geometry(Parser *p,V *n) {
    V *args=get(n,"operands"),*mods=get(n,"modifiers"); Str op=svrf_text(get(n,"op"));
    if (equals(op,"SHIFT")) { shift_geometry(p,n); return; }
    if (equals(op,"EXPAND TEXT")) { expand_text(p,n); return; }
    int rotate=equals(op,"ROTATE"),magnify=equals(op,"MAGNIFY"),flags=MEASURE_NUMERIC|MEASURE_KEEP_NEXT;
    if (rotate) p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    const char *name=transform_name(op);
    if (rotate || magnify) measure_resume_before_field(p,1,by);
    add(p->d,args,measure_arg(p,by,LAYER,50,0,name,"an input layer"));
    if (rotate || magnify) {
        measure_require(p,"BY",name);
        V *value=measure_arg(p,by,SCALAR,35,flags,rotate ? "ROTATE BY" : "MAGNIFY BY",rotate ? "an angle" : "a magnification factor");
        add(p->d,mods,pair(p->d,strv(p->d,lit("BY")),value));
    } else if (equals(op,"DEANGLE")) {
        add(p->d,args,measure_arg(p,modes,SCALAR,35,flags,name,"a maximum deviation"));
        Parser view; size_t i=field_peek(p,&view); int key=measure_key(&view,i,modes);
        if (key==1 || key==2) {
            consume(p,&view,i); add(p->d,mods,strv(p->d,lit(modes[key-1])));
            i=field_peek(p,&view);
            if (key==2 && measure_key(&view,i,modes)==3) {
                consume(p,&view,i); measure_require(p,"ONLY","SKEW ORTHOGONAL");
                add(p->d,mods,strv(p->d,lit("ORTHOGONAL"))); add(p->d,mods,strv(p->d,lit("ONLY")));
            }
        }
        i=field_peek(p,&view);
        if (measure_key(&view,i,modes)) measure_issue(p,lit("DEANGLE accepts only one edge mode"),i);
    } else {
        add(p->d,args,snap_grid(p,"a grid"));
        V *y=snap_grid(p,NULL);
        if (y) add(p->d,args,y);
    }
    measure_resume(p);
}

void check_transform_tail(Parser *p,Str op) {
    Parser view; size_t j=field_peek(p,&view);
    if (j!=p->i || j>=view.limit || view.t[j-1].tag==T_NL || field_definition(&view,j)) return;
    if (view.t[j].tag==T_NUM || view.t[j].tag==T_STR || at(&view,j,"(") || at(&view,j,"$") ||
        (view.t[j].tag==T_ID && (at(&view,j,"BY") || (!has(&view,j,F_INFIX_BP) && !field_starts_statement(&view,j))))) {
        if (equals(op,"SNAP")) {
            size_t end=measure_atom_end(&view,j);
            if (end!=SIZE_MAX && end<view.limit && field_starts_statement(&view,end)) {
                p->window.claimed=p->recovery_stop=end;
                syntax_at(p,j,lit("Unexpected extra value after SNAP"));
            }
        }
        measure_issue(p,equals(op,"SHIFT") ? lit("SHIFT BY accepts exactly two offsets") :
                      join(p->d,lit("Unexpected extra value after "),op),j);
    }
}

void validate_transform(Doc *d,V *n,ScalarLookup scalar,GridLookup layer,void *ctx,const DatabaseScale *scale) {
    Str op=svrf_text(get(n,"op")); V *args=get(n,"operands");
    V *input=(V *)svrf_at(args,0),*m=(V *)svrf_at(get(n,"modifiers"),0);
    int rotate=equals(op,"ROTATE"),snap=equals(op,"SNAP"),shift=equals(op,"SHIFT"),deangle=equals(op,"DEANGLE");
    GridKind k=equals(op,"EXPAND TEXT") ? GRID_UNKNOWN : layer(ctx,input);
    if (k==GRID_ERROR || (k==GRID_EDGE && !rotate))
        diagnostic(d,"semantic.transform.layer_kind",join(d,op,lit(rotate ? " requires a polygon or edge layer" :
                   " requires a polygon layer")),SVRF_ERROR,svrf_value_span(input));
    V *values=snap || deangle ? args : shift ? get(m,"arguments") : m;
    for (size_t i=shift ? 0u : 1u;i<svrf_count(values);i++) {
        V *v=(V *)svrf_at(values,i); double x;
        if (!(snap ? checked_finite_scalar : checked_scalar)(d,v,&x,scalar,ctx)) continue;
        if (snap && (x<=0 || !is_integer(x) || !integral_operand(d,v,scalar,ctx)))
            diagnostic(d,"semantic.drc.geometry_value",lit("SNAP grid must be a positive integer"),SVRF_ERROR,svrf_value_span(v));
        else if (!snap && !shift && !rotate && x<=0)
            diagnostic(d,"semantic.drc.geometry_value",join(d,op,lit(" requires a positive value")),SVRF_ERROR,svrf_value_span(v));
        else if (deangle && off_database_grid(x,scale,v,NULL))
            diagnostic(d,"semantic.deangle.precision",lit("Maximum deviation must be integral in database units"),SVRF_ERROR,svrf_value_span(v));
    }
}
