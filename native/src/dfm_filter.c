#include "measurement_fields.h"

enum {
    SHAPEAREA=1, SHAPEPERIM, EDGELENGTH, SIZEX, SIZEY, EDGECOUNT, ANGLEDCOUNT, HOLECOUNT,
    ORIENTATION, POLYGONS, MULTIGONS, HORIZONTAL, VERTICAL, SQUARE, SKEW, ALSO, ONLY
};
static const char *const filter_words[]={
    "SHAPEAREA","SHAPEPERIM","EDGELENGTH","SIZEX","SIZEY","EDGECOUNT","ANGLEDCOUNT","HOLECOUNT",
    "ORIENTATION","POLYGONS","MULTIGONS","HORIZONTAL","VERTICAL","SQUARE","SKEW","ALSO","ONLY",NULL
};
enum { USER=1, ALL, DEPTH, MINAREA };
static const char *const boundary_words[]={"USER","ALL","DEPTH","MINAREA",NULL};

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}

static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i);
    p->i=i+1;
}

static void guard_argument(Parser *p,const Parser *view,size_t start,const char *const words[]) {
    size_t i=nonl(view,start);
    /* Bound recovery before an unclosed group can swallow the next definition. */
    if (at(view,i,"(") && measure_atom_end(view,i)==SIZE_MAX) {
        p->window.claimed=line_end(view,i);
        measure_issue(p,lit("Expected ) after DFM argument"),i);
    }
    int k=measure_key(view,i,words);
    if (i!=start && k && !infix_line(view,i)) {
        p->window.claimed=line_end(view,i);
        measure_issue(p,join(p->d,lit("Missing DFM argument before "),lit(words[k-1])),i);
    }
}

static int choice(Parser *p,int owner,int first,int last,const char *label) {
    Parser view; size_t i=peek(p,&view);
    int k=measure_key(&view,i,filter_words);
    const char *name=filter_words[owner-1];
    measure_next_infix(p,name,label);
    if (k<first || k>last) {
        if (i<view.limit && view.t[i].tag==T_ID && !field_definition(&view,i) && !field_starts_statement(&view,i))
            p->window.claimed=line_end(&view,i);
        measure_issue(p,join(p->d,join(p->d,lit(name),lit(" requires ")),lit(label)),i);
    }
    consume(p,&view,i);
    return k;
}

static void criterion(Parser *p,V *args,int key) {
    Doc *d=p->d;
    if (key==ORIENTATION) {
        int k=choice(p,key,HORIZONTAL,SQUARE,"HORIZONTAL or SQUARE or VERTICAL");
        add(d,args,measure_option(p,filter_words[k-1],list(d),p->i-1));
    } else if (key<=HOLECOUNT) {
        const char *name=filter_words[key-1];
        Parser view; size_t i;
        for (;;) {
            i=peek(p,&view);
            if (!has(&view,i,F_COMPARISON_SYMBOLS)) break;
            if (svrf_count(args)==2) {
                p->window.claimed=line_end(&view,i);
                measure_issue(p,join(d,lit(name),lit(" accepts at most two bounds")),i);
            }
            guard_argument(p,&view,i+1,filter_words);
            add(d,args,measure_bound(p,&view,i,filter_words,name,MEASURE_NUMERIC|MEASURE_KEEP_NEXT));
        }
        if (!svrf_count(args)) {
            guard_argument(p,&view,p->i,filter_words);
            measure_issue(p,join(d,lit(name),lit(" requires a constraint")),i);
        }
        if (key!=ANGLEDCOUNT) return;
        if (measure_key(&view,i,filter_words)==SKEW && !measure_next_infix(p,"ANGLEDCOUNT",NULL)) {
            consume(p,&view,i);
            int mode=choice(p,SKEW,ALSO,ONLY,"ALSO or ONLY");
            add(d,args,measure_option(p,mode==ALSO ? "SKEW ALSO" : "SKEW ONLY",list(d),i));
        }
    }
}

void dfm_filter(Parser *p,V *op) {
    Doc *d=p->d;
    int filtering=equals(svrf_text(get(op,"op")),"DFM FILTER");
    const char *op_name=filtering ? "DFM FILTER" : "DFM CELLBOUNDARY";
    const char *const *words=filtering ? filter_words : boundary_words;
    measure_resume_before_field(p,1,words);
    Parser view; size_t start=peek(p,&view);
    guard_argument(p,&view,p->i,words);
    if (start==p->i && part(&view,start) && !measure_key(&view,start,words)) claim_token(p,&view,start);
    V *layer=measure_arg(p,words,LAYER,50,MEASURE_KEEP_NEXT,op_name,"an input layer");
    if (filtering && at(&view,start,"(")) {
        /* FILTER inverts a parenthesized input, even a single layer name. */
        layer=measure_item(p,N_ConstrainedExpr,"expr",layer,start);
        array_field(d,layer,"constraints");
        array_field(d,layer,"modifiers");
    }
    add(d,get(op,"operands"),layer);

    V *mods=get(op,"modifiers");
    int seen[ONLY+1]={0};
    for (;;) {
        size_t i=peek(p,&view);
        int key=measure_key(&view,i,words);
        if (!key || measure_next_infix(p,op_name,NULL)) break;
        consume(p,&view,i);
        if (seen[key] || (filtering ? key>MULTIGONS : key<=ALL && (seen[USER] || seen[ALL])))
            measure_issue(p,lit("Unexpected or repeated DFM option"),i);
        seen[key]=1;
        V *args=list(d);
        if (filtering) criterion(p,args,key);
        else if (key==DEPTH || key==MINAREA) {
            operation_lookahead(p,&view);
            guard_argument(p,&view,p->i,words);
            add(d,args,measure_arg(p,words,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,words[key-1],"a numeric value"));
        }
        add(d,mods,measure_option(p,words[key-1],args,i));
    }
    if (filtering && !svrf_count(mods))
        measure_issue(p,lit("DFM FILTER requires a filter criterion"),SIZE_MAX);
    if (has(&view,p->i,F_COMPARISON_SYMBOLS))
        measure_issue(p,join(d,lit("Unexpected constraint after "),lit(op_name)),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(op_name));
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
