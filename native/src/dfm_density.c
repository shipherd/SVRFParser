#include "measurement_fields.h"

enum { INSIDE=1, WINDOW, BACKUP, CENTERS, GRADIENT, CENTERED, BY, STEP, MAXIMUM, ONLY, HALODEN, SAME };
static const char *const keys[]={
    "INSIDE","WINDOW","BACKUP","CENTERS","GRADIENT","CENTERED","BY","STEP","MAX","ONLY","HALODEN","SAME",NULL
};
static const char op_name[]="DFM DENSITY";

/* A wrapped value before INSIDE OF or BY POLYGON is not a new infix operation. */
static int keep_next(const Parser *p,size_t pos) {
    Parser v; operation_lookahead(p,&v);
    size_t i=nonl(&v,pos);
    if (i!=pos) {
        size_t end=measure_atom_end(&v,i);
        if (end!=SIZE_MAX && (at(&v,end,"INSIDE") || at(&v,end,"BY"))) {
            const char *const tail[]={at(&v,end,"INSIDE") ? "OF" : "POLYGON",NULL};
            if (measure_key(&v,nonl(&v,end+1),tail)) return 0;
        }
    }
    return MEASURE_KEEP_NEXT;
}

static int take_word(Parser *p,const char *word) {
    Parser v; operation_lookahead(p,&v);
    size_t i=nonl(&v,p->i);
    const char *const choice[]={word,NULL};
    if (!measure_key(&v,i,choice) || (keep_next(p,p->i) && measure_next_infix(p,op_name,NULL))) return 0;
    claim_token(p,&v,i); p->i=i+1;
    return 1;
}

static void flag(Parser *p,V *options,size_t start,const char *kind) {
    add(p->d,options,measure_option(p,kind,list(p->d),start));
}

static V *number(Parser *p,const char *kind) {
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|keep_next(p,p->i),kind,"a numeric value");
}

static void scalar_option(Parser *p,V *options,size_t start,const char *kind) {
    V *args=list(p->d);
    add(p->d,args,number(p,kind));
    add(p->d,options,measure_option(p,kind,args,start));
}

static void grid(Parser *p,V *options,size_t start,const char *kind) {
    Doc *d=p->d; V *values=list(d);
    add(d,values,number(p,kind));
    V *other=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|keep_next(p,p->i),kind,NULL);
    if (other) add(d,values,other);
    V *grid=measure_item(p,N_DensityDimensions,"values",values,start);
    field(grid,"kind",strv(d,lit(kind))); add(d,options,grid);
}

enum { NO_LAYER, LAYER_EXTENT, BY_POLYGON };
static int inside(Parser *p,V *options,size_t start) {
    Doc *d=p->d;
    measure_require(p,"OF","INSIDE");
    if (take_word(p,"EXTENT")) flag(p,options,start,"INSIDE OF EXTENT");
    else if (take_word(p,"LAYER")) {
        const char *kind="INSIDE OF LAYER";
        V *args=list(d);
        add(d,args,measure_arg(p,keys,LAYER,50,keep_next(p,p->i),kind,"a layer"));
        add(d,options,measure_option(p,kind,args,start));
        if (take_word(p,"CENTERED")) scalar_option(p,options,p->i-1,"CENTERED");
        else if (take_word(p,"BY")) {
            size_t i=p->i-1;
            measure_require(p,"POLYGON","BY");
            flag(p,options,i,"BY POLYGON");
            return BY_POLYGON;
        }
        return LAYER_EXTENT;
    } else {
        V *args=list(d);
        measure_window_coords(p,args,keys);
        add(d,options,measure_option(p,"INSIDE OF",args,start));
    }
    return NO_LAYER;
}

static void gradient(Parser *p,V *options,size_t start) {
    flag(p,options,start,"GRADIENT");
    if (take_word(p,"MAX")) {
        size_t i=p->i-1;
        measure_require(p,"ONLY","MAX");
        flag(p,options,i,"MAX ONLY");
    }
    if (take_word(p,"HALODEN")) {
        size_t i=p->i-1;
        if (take_word(p,"SAME")) flag(p,options,i,"HALODEN SAME");
        else scalar_option(p,options,i,"HALODEN");
    }
}

static void interval_bounds(Parser *p,V *bounds) {
    char first=0;
    for (;;) {
        Parser v; size_t i=field_peek(p,&v);
        if (!has(&v,i,F_COMPARISON_SYMBOLS)) return;
        char op=raw(&v,i).data[0];
        if (first && (svrf_count(bounds)>1 || !((first=='<' && op=='>') || (first=='>' && op=='<'))))
            measure_issue(p,lit("Expected one lower and one upper bound"),i);
        first=op;
        add(p->d,bounds,measure_bound(p,&v,i,keys,op_name,MEASURE_NUMERIC|keep_next(p,i+1)));
    }
}

static V *formula_value(Parser *p,const Parser *v,size_t start) {
    /* Protect a following infix statement even if the closing bracket is missing. */
    for (size_t i=start+1;i<v->limit;i++) {
        Tag t=v->t[i].tag;
        if (at(v,i,"]") || at(v,i,"{") || at(v,i,"}") || t==T_END || t==T_PP || t==T_AT) break;
        if (t==T_NL) {
            size_t j=nonl(v,i);
            if (field_definition(v,j)) break;
            if (infix_line(v,j)) {
                p->recovery_stop=j;
                syntax_at(p,j,lit("DFM DENSITY requires a complete formula"));
            }
            i=j-1;
        }
    }
    return measure_formula(p,v,start,0);
}

void dfm_density(Parser *p,V *op) {
    Doc *d=p->d;
    V *layers=get(op,"operands"),*bounds=get(op,"constraints"),*options=get(op,"modifiers");
    add(d,layers,measure_arg(p,keys,LAYER,50,keep_next(p,p->i),op_name,"a layer"));
    V *layer;
    while ((layer=measure_arg(p,keys,LAYER,50,keep_next(p,p->i),op_name,NULL))!=NULL)
        add(d,layers,layer);

    int seen[GRADIENT+1]={0},formula=0,region=NO_LAYER,centers_max=0;
    static const char *const of[]={"OF",NULL};
    static const char *const reports[]={"RDB","PRINT",NULL};
    for (;;) {
        Parser v; operation_lookahead(p,&v);
        size_t i=nonl(&v,p->i);
        if (at(&v,i,"[")) {
            if (formula) measure_issue(p,lit("Repeated DFM DENSITY formula"),i);
            formula=1;
            add(d,options,formula_value(p,&v,i));
            continue;
        }
        if (has(&v,i,F_COMPARISON_SYMBOLS)) {
            if (svrf_count(bounds) || seen[GRADIENT])
                measure_issue(p,lit("Unexpected DFM DENSITY constraint"),i);
            interval_bounds(p,bounds);
            continue;
        }
        if (i==p->i && measure_key(&v,i,reports))
            measure_issue(p,lit("Report options are not available for DFM DENSITY"),i);
        int key=measure_key(&v,i,keys);
        if (!key || (keep_next(p,p->i) && measure_next_infix(p,op_name,NULL))) break;
        /* A plain INSIDE belongs to the enclosing layer expression. */
        if (key==INSIDE && !measure_key(&v,nonl(&v,i+1),of)) break;
        claim_token(p,&v,i); p->i=i+1;
        if (key>GRADIENT || seen[key])
            measure_issue(p,lit("Unexpected or repeated DFM DENSITY option"),i);
        seen[key]=1;
        if (key==INSIDE) region=inside(p,options,i);
        else if (key==WINDOW) {
            grid(p,options,i,"WINDOW");
            if (take_word(p,"STEP")) grid(p,options,p->i-1,"STEP");
        } else if (key==CENTERS) {
            centers_max=take_word(p,"MAX");
            if (centers_max) flag(p,options,i,"CENTERS MAX");
            else scalar_option(p,options,i,"CENTERS");
        } else if (key==GRADIENT) {
            if (svrf_count(bounds)) measure_issue(p,lit("GRADIENT excludes a constraint"),i);
            gradient(p,options,i);
        } else flag(p,options,i,"BACKUP");
        if ((region && centers_max) || (region==BY_POLYGON && seen[GRADIENT]))
            measure_issue(p,lit("Incompatible DFM DENSITY options"),i);
    }
    if (!svrf_count(bounds) && !seen[GRADIENT])
        measure_issue(p,lit("DFM DENSITY requires a constraint or GRADIENT"),SIZE_MAX);
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
