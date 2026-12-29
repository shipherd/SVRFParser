#include "measurement_fields.h"

static const char *const fields[]={"BY","MEASURE","ASPECT","ORTHOGONAL","FIXED","CENTERLINE","ABUT","CORNER",NULL};
enum { BY=1, MEASURE, ASPECT, ORTHOGONAL, FIXED, CENTERLINE, ABUT, CORNER, END };

static const char *const fill_words[]={"OFFSET","INSIDE","MAINTAIN","OF","LAYER","SPACING",NULL};
enum { R_OFFSET=1, R_INSIDE, R_MAINTAIN, R_OF, R_LAYER };
static V *fill_number(Parser *p,const char *key,const char *label) {
    return measure_arg(p,fill_words,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,key,label);
}
void rectangle_fill(Parser *p,V *op) {
    Doc *d=p->d; V *values=get(op,"operands"),*fields_out=get(op,"modifiers");
    const char *const required[]={"an x length","a y length","a spacing"};
    for (size_t j=0;j<3;j++) add(d,values,fill_number(p,"RECTANGLES",required[j]));
    V *y=fill_number(p,"RECTANGLES",NULL);
    if (y) add(d,values,y);
    unsigned seen=0;
    for (;;) {
        Parser v; size_t i=field_peek(p,&v);
        int k=measure_key(&v,i,fill_words);
        if (k<R_OFFSET || k>R_MAINTAIN || (k==R_INSIDE && measure_key(&v,nonl(&v,i+1),fill_words)!=R_OF)) break;
        const char *key=fill_words[k-1];
        claim_token(p,&v,i); p->i=i+1; V *args=list(d);
        if (k==R_OFFSET) {
            add(d,args,fill_number(p,key,"an offset"));
            y=fill_number(p,key,NULL); if (y) add(d,args,y);
        } else if (k==R_INSIDE) {
            measure_require(p,"OF",key); size_t j=field_peek(p,&v);
            if (measure_key(&v,j,fill_words)==R_LAYER) {
                claim_token(p,&v,j); p->i=j+1; key="INSIDE OF LAYER";
                d->semantic_features|=NEED_SELECTION_LAYER_KIND;
                add(d,args,measure_arg(p,fill_words,LAYER,50,MEASURE_KEEP_NEXT,key,"a polygon layer"));
            } else { key="INSIDE OF"; measure_window_coords(p,args,fill_words); }
        } else { measure_require(p,"SPACING",key); key="MAINTAIN SPACING"; }
        if (seen&(1u<<k)) measure_issue(p,join(d,lit("Repeated RECTANGLES "),lit(fill_words[k-1])),i);
        seen|=1u<<k;
        add(d,fields_out,measure_option(p,key,args,i));
    }
    measure_resume(p);
}

int rectangle_postfix(const Parser *p,size_t end) {
    Parser v; statement_lookahead(p,&v); size_t i=nonl(&v,end);
    if (at(&v,i,":") || at(&v,i,"::") || at(&v,i,"ENCLOSURE")) return 0;
    return i>=v.limit || v.t[i].tag==T_PP || v.t[i].tag==T_AT ||
        measure_key(&v,i,fields) || has(&v,i,F_COMPARISON_SYMBOLS|F_INFIX_BP) ||
        at(&v,i,")") || at(&v,i,"]") || at(&v,i,"}") || at(&v,i,",") || at(&v,i,"?") ||
        (i!=end && (field_definition(&v,i) || field_starts_statement(&v,i)));
}

void rectangle_geometry(Parser *p,V *op) {
    Doc *d=p->d; V *layers=get(op,"operands"),*cs=get(op,"constraints"),*mods=get(op,"modifiers");
    const char *name=equals(svrf_text(get(op,"op")),"RECTANGLE") ? "RECTANGLE" : "NOT RECTANGLE";
    Parser v; size_t i=field_peek(p,&v);
    Str head=svrf_text(get(op,"op"));
    if (equals(head,"ENCLOSE RECTANGLE") || equals(head,"NOT ENCLOSE RECTANGLE")) {
        name=equals(head,"ENCLOSE RECTANGLE") ? "ENCLOSE RECTANGLE" : "NOT ENCLOSE RECTANGLE";
        if (!svrf_count(layers)) add(d,layers,measure_arg(p,fields,LAYER,50,0,name,"an input layer"));
        add(d,layers,measure_arg(p,fields,SCALAR,35,1,name,"a width"));
        add(d,layers,measure_arg(p,fields,SCALAR,35,1,name,"a length"));
        for (;;) {
            i=field_peek(p,&v); int k=measure_key(&v,i,fields);
            if (k!=FIXED && k!=ORTHOGONAL) break;
            claim_token(p,&v,i); p->i=i+1;
            if (k==ORTHOGONAL) measure_require(p,"ONLY","ORTHOGONAL");
            add(d,mods,measure_option(p,k==FIXED ? "FIXED" : "ORTHOGONAL ONLY",list(d),i));
        }
        measure_resume(p); return;
    }
    if (!svrf_count(layers) && !measure_key(&v,i,fields) && !has(&v,i,F_COMPARISON_SYMBOLS))
        add(d,layers,measure_arg(p,fields,LAYER,50,0,name,"an input layer"));
    measure_bounds(p,cs,fields,name,1);
    for (;;) {
        i=field_peek(p,&v); int k=measure_key(&v,i,fields);
        if (!k || (k==BY && !has(&v,nonl(&v,i+1),F_COMPARISON_SYMBOLS))) break;
        claim_token(p,&v,i); p->i=i+1;
        const char *key=fields[k-1]; V *args=list(d);
        if (k==BY || k==ASPECT || k==ABUT) {
            measure_bounds(p,args,fields,key,1);
            if (!svrf_count(args)) measure_issue(p,join(d,lit(key),lit(" requires a constraint")),SIZE_MAX);
        } else if (k==MEASURE || k==ORTHOGONAL) {
            measure_require(p,k==MEASURE ? "EXTENTS" : "ONLY",key);
            key=k==MEASURE ? "MEASURE EXTENTS" : "ORTHOGONAL ONLY";
        } else if (k==CORNER) add(d,args,measure_arg(p,fields,SCALAR,35,1,key,"a length"));
        else if (k==CENTERLINE) {
            size_t j=field_peek(p,&v);
            V *width=j!=p->i && infix_line(&v,j) ? NULL : measure_arg(p,fields,SCALAR,35,1,key,NULL);
            if (width) add(d,args,width);
        }
        add(d,mods,measure_option(p,key,args,i));
    }
    measure_resume(p);
}

void reject_rectangle_by(Parser *p,size_t i) {
    p->i=i+1;
    measure_arg(p,fields,SCALAR,35,1,"BY",NULL);
    measure_issue(p,lit("Rectangle BY requires a side constraint"),i);
}

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define issue(d,n,k,msg) diagnostic(d,"semantic.rectangle." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

void validate_rectangle_fill(Doc *d,V *op,ScalarLookup numeric,GridLookup layer,void *ctx) {
    V *values=get(op,"operands"),*fields_out=get(op,"modifiers");
    for (size_t i=0;i<svrf_count(values);i++) {
        V *x=ITEM(values,i); double val;
        if (checked_scalar(d,x,&val,numeric,ctx) && val<=0)
            diagnostic(d,"semantic.rectangles.dimension",lit("Rectangle lengths and spacing must be positive"),SVRF_ERROR,svrf_value_span(x));
    }
    for (size_t i=0;i<svrf_count(fields_out);i++) {
        V *f=ITEM(fields_out,i),*args=get(f,"arguments"); Str k=svrf_text(get(f,"kind"));
        if (equals(k,"INSIDE OF LAYER")) {
            V *x=ITEM(args,0); GridKind kind=layer(ctx,x);
            if (kind==GRID_EDGE || kind==GRID_ERROR)
                diagnostic(d,"semantic.rectangles.layer_kind",lit("The fill restriction must be a polygon layer"),SVRF_ERROR,svrf_value_span(x));
        } else if (equals(k,"INSIDE OF")) {
            double coords[4]; int known[4];
            for (size_t j=0;j<4;j++) known[j]=checked_scalar(d,ITEM(args,j),coords+j,numeric,ctx);
            for (size_t j=0;j<2;j++) if (known[j] && known[j+2] && coords[j+2]<=coords[j])
                diagnostic(d,"semantic.rectangles.window",lit("The upper coordinate must exceed the lower coordinate"),SVRF_ERROR,svrf_value_span(ITEM(args,j+2)));
        } else if (equals(k,"OFFSET")) for (size_t j=0;j<svrf_count(args);j++) {
            V *x=ITEM(args,j); double val;
            if (checked_scalar(d,x,&val,numeric,ctx) && val<0)
                diagnostic(d,"semantic.rectangles.offset",lit("A rectangle offset cannot be negative"),SVRF_ERROR,svrf_value_span(x));
        }
    }
}

static void check_bounds(Doc *d,V *cs) {
    Str first={0}; double a=0; int known=0;
    for (size_t i=0;i<svrf_count(cs);i++) {
        V *c=ITEM(cs,i); Str op=svrf_text(get(c,"op")); double x=0;
        int numeric=known_scalar(d,get(c,"value"),&x);
        if (numeric && (x<0 || (x==0 && equals(op,"<"))))
            issue(d,c,"bound","A rectangle constraint cannot be negative or < 0");
        if (!i) { first=op; a=x; known=numeric; continue; }
        if (i>1 || !((first.data[0]=='<' && op.data[0]=='>') || (first.data[0]=='>' && op.data[0]=='<'))) {
            issue(d,c,"interval","Expected one lower and one upper bound"); break;
        }
        if (known && numeric && ((first.data[0]=='>' ? a>x : a<x) || (a==x && (first.size==1 || op.size==1))))
            issue(d,c,"interval","Empty rectangle constraint interval");
    }
}

static int trivial(Doc *d,V *cs) {
    V *c=ITEM(cs,0); Str op=svrf_text(get(c,"op")); double x;
    if (svrf_count(cs)!=1 || !(equals(op,">") || equals(op,">="))) return 0;
    return known_scalar(d,get(c,"value"),&x) ? x==0 : -1;
}

void validate_rectangle(Doc *d,V *op) {
    V *seen[END]={0},*cs=get(op,"constraints"),*mods=get(op,"modifiers");
    int first=svrf_count(cs)!=0,negative=equals(svrf_text(get(op,"op")),"NOT RECTANGLE");
    check_bounds(d,cs);
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *m=ITEM(mods,i),*args=get(m,"arguments"),*v=ITEM(args,0); Str key=svrf_text(get(m,"kind")); int k;
        if (equals(key,"ORTHOGONAL ONLY")) k=ORTHOGONAL;
        else if (equals(key,"MEASURE EXTENTS")) k=MEASURE;
        else { for (k=1;k<END && !equals(key,fields[k-1]);k++) {} if (k==END) continue; }
        if (seen[k]) issue(d,m,"duplicate","Repeated rectangle option");
        seen[k]=m; double x;
        if (k==BY || k==ASPECT) check_bounds(d,args);
        if ((k==CENTERLINE || k==CORNER) && known_scalar(d,v,&x) && x<=0)
            issue(d,v,"length","A rectangle output length must be positive");
        if (k==ABUT && (svrf_count(args)!=1 || !equals(svrf_text(get(v,"op")),"==") ||
            (known_scalar(d,get(v,"value"),&x) && x!=0 && x!=90)))
            issue(d,m,"abut","ABUT requires == 0 or == 90");
    }
    Str name=svrf_text(get(op,"op"));
    if (equals(name,"ENCLOSE RECTANGLE") || equals(name,"NOT ENCLOSE RECTANGLE")) {
        V *args=get(op,"operands"); double x;
        for (size_t i=1;i<svrf_count(args);i++)
            if (known_scalar(d,ITEM(args,i),&x) && x<=0)
                issue(d,ITEM(args,i),"dimension","Enclosed rectangle dimensions must be positive");
        if (seen[FIXED] && !seen[ORTHOGONAL]) issue(d,seen[FIXED],"fixed","FIXED requires ORTHOGONAL ONLY");
        return;
    }
    if (!first && seen[BY]) issue(d,seen[BY],"side","BY requires a first side constraint");
    if (!first && seen[MEASURE]) issue(d,seen[MEASURE],"side","MEASURE EXTENTS requires a first side constraint");
    if (seen[MEASURE] && seen[ORTHOGONAL]) issue(d,seen[MEASURE],"extents","MEASURE EXTENTS excludes ORTHOGONAL ONLY");
    if (seen[FIXED] && !(first && seen[BY] && seen[ORTHOGONAL]))
        issue(d,seen[FIXED],"fixed","FIXED requires ORTHOGONAL ONLY and both side constraints");
    for (int k=CENTERLINE;k<=CORNER;k++)
        if (seen[k] && (negative || !seen[FIXED])) issue(d,seen[k],"output","This output requires positive RECTANGLE with FIXED");
    if (seen[CENTERLINE] && (seen[ABUT] || seen[CORNER]))
        issue(d,seen[CENTERLINE],"centerline_conflict","CENTERLINE excludes ABUT and CORNER");
    if (seen[CENTERLINE] && seen[FIXED] && first && seen[BY]) {
        int a=trivial(d,cs),b=trivial(d,get(seen[BY],"arguments"));
        if (a>=0 && a==b) issue(d,seen[CENTERLINE],"centerline_axis","Exactly one side must have a trivial > 0 or >= 0 constraint");
    }
}
