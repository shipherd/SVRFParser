#include "measurement_fields.h"

enum { FILTER_PROPERTY=1, MINIMUM, MAXIMUM, PRESERVE, ALLOW_TIES };
static const char *const filter_keys[]={"PROPERTY","MIN","MAX","PRESERVE","ALLOW_TIES",NULL};
enum {
    REF_CLASSIFY_PROPERTY=1, CLUSTER_PROPERTY, CLASS_COUNT, PATTERN_COUNT, REF_DUP_COUNT,
    EDGE_TOLERANCE, EXACT_CG, LINE_ENDS, WITH_LENGTH, INSIDE_TOL, OUTSIDE_TOL,
    WINDOW_SIZE, WINDOW_MARKER, CROPPED, IGNORE_EXTENT, OUTPUT, ALL, REP, NO_HIER, STORE_PATTERNS
};
static const char *const cluster_keys[]={
    "REF_CLASSIFY_PROPERTY","CLUSTER_PROPERTY","CLASS_COUNT","PATTERN_COUNT","REF_DUP_COUNT",
    "EDGE_TOLERANCE","EXACT_CG","LINE_ENDS","WITH_LENGTH","INSIDE_TOL","OUTSIDE_TOL",
    "WINDOW_SIZE","WINDOW_MARKER","CROPPED","IGNORE_EXTENT","OUTPUT","ALL","REP","NO_HIER","STORE_PATTERNS",NULL
};
static const char filter_op[]="DFM PATTERN FILTER",cluster_op[]="DFM PATTERN CLUSTER";

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}
static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i); p->i=i+1;
}
static void option_issue(Parser *p,Str message,size_t index) {
    /* OUTPUT can split the generic statement window. Recover the rejected
       option's row, stopping before any following definition or delimiter. */
    Parser view; operation_lookahead(p,&view);
    size_t end=p->i;
    while (end<view.limit) {
        Tag tag=view.t[end].tag;
        if (tag==T_NL || tag==T_END || tag==T_PP || tag==T_AT || at(&view,end,"}") ||
            at(&view,end,")") || at(&view,end,"]") || field_definition(&view,end)) break;
        end++;
    }
    if (end>p->limit) claim_token(p,&view,end-1);
    if (p->window.claimed<end) p->window.claimed=end;
    measure_issue(p,message,index);
}
static int require_key(Parser *p,const char *const keys[],const char *owner,int first,int other) {
    Parser view; size_t i=peek(p,&view);
    int k=measure_key(&view,i,keys);
    measure_next_infix(p,owner,keys[first-1]);
    if (!k || (k!=first && k!=other)) {
        Str expected=lit(keys[first-1]);
        if (other) expected=join(p->d,join(p->d,expected,lit(" or ")),lit(keys[other-1]));
        option_issue(p,join(p->d,join(p->d,lit(owner),lit(" requires ")),expected),i);
    }
    consume(p,&view,i);
    return k;
}
static V *flag(Parser *p,const char *key) {
    return measure_option(p,key,list(p->d),p->i-1);
}
static V *literal_name(Parser *p,const char *const keys[],int owner) {
    Parser view; size_t i=peek(p,&view);
    int k=measure_key(&view,i,keys),marker=owner==WINDOW_MARKER;
    const char *what=marker ? "a marker name" : "a property name";
    measure_next_infix(p,keys[owner-1],what);
    measure_resume_before_field(p,1,keys);
    /* A property may have the same spelling as its keyword, e.g. CLASS_COUNT. */
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) ||
        field_definition(&view,i) || (k && k!=owner) || (i!=p->i && field_starts_statement(&view,i)))
        option_issue(p,join(p->d,lit("Expected "),lit(what)),i);
    claim_token(p,&view,name_end(&view,i)-1); p->i=i;
    Str id=name(p,1);
    if (!id.size) option_issue(p,join(p->d,lit("Expected "),lit(what)),i);
    return measure_item(p,marker ? N_StringLiteral : N_DfmPropertyLabel,marker ? "value" : "name",strv(p->d,id),i);
}
static V *layer(Parser *p,const char *const keys[],const char *owner,int optional,const V *inputs) {
    Parser view; size_t i=peek(p,&view);
    int k=measure_key(&view,i,keys);
    if (!k && i<view.limit && view.t[i].tag==T_ID && !field_definition(&view,i) && field_starts_statement(&view,i)) {
        /* A command word like MASK may be an input or a PRESERVE source. */
        if (measure_next_infix(p,owner,optional ? NULL : "a layer")) return NULL;
        size_t j=nonl(&view,i+1);
        if (keys==filter_keys && !optional && !measure_key(&view,j,keys) && !field_definition(&view,j)) {
            size_t end=measure_atom_end(&view,j);
            if (end!=SIZE_MAX) j=nonl(&view,end);
        }
        Str id=upper(p->d,raw(&view,i));
        int take=measure_key(&view,j,keys);
        for (size_t n=0;inputs && !take && n<svrf_count(inputs);n++) {
            const V *x=svrf_at(inputs,n);
            take=is_node(x,N_LayerRef) && equal(svrf_text(svrf_field(x,"name")),id);
        }
        if (take) {
            consume(p,&view,i);
            return measure_item(p,N_LayerRef,"name",strv(p->d,id),i);
        }
    }
    if (!optional && !k && i==p->i && part(&view,i)) claim_token(p,&view,i);
    return measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,owner,optional ? NULL : "a layer");
}

static void filter(Parser *p,V *layers,V *options) {
    Doc *d=p->d;
    add(d,layers,layer(p,filter_keys,filter_op,0,NULL));
    V *marker=layer(p,filter_keys,filter_op,1,NULL);
    if (marker) add(d,layers,marker);
    require_key(p,filter_keys,filter_op,FILTER_PROPERTY,0);
    size_t start=p->i-1;
    V *args=list(d);
    add(d,args,literal_name(p,filter_keys,FILTER_PROPERTY));
    int mode=require_key(p,filter_keys,"PROPERTY",MINIMUM,MAXIMUM);
    add(d,args,flag(p,filter_keys[mode-1]));
    add(d,options,measure_option(p,"PROPERTY",args,start));
    int seen[ALLOW_TIES+1]={0};
    for (;;) {
        Parser view; size_t i=peek(p,&view);
        int k=measure_key(&view,i,filter_keys);
        if (!k || measure_next_infix(p,filter_op,NULL)) break;
        consume(p,&view,i);
        if ((k!=PRESERVE && k!=ALLOW_TIES) || seen[k])
            option_issue(p,lit("Unexpected or repeated filter option"),i);
        seen[k]=1;
        V *values=list(d);
        if (k==PRESERVE) {
            V *source=layer(p,filter_keys,"PRESERVE",1,layers);
            if (source) add(d,values,source);
        }
        add(d,options,measure_option(p,filter_keys[k-1],values,i));
    }
}

static V *number(Parser *p,int key) {
    Parser view; size_t i=peek(p,&view);
    if (measure_key(&view,i,cluster_keys))
        option_issue(p,join(p->d,lit(cluster_keys[key-1]),lit(" requires a numeric value")),i);
    return measure_arg(p,cluster_keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,cluster_keys[key-1],"a numeric value");
}
static V *edge_tolerance(Parser *p) {
    Doc *d=p->d;
    int mode=require_key(p,cluster_keys,"EDGE_TOLERANCE",EXACT_CG,LINE_ENDS);
    size_t start=p->i-1;
    V *args=list(d);
    if (mode==EXACT_CG) add(d,args,number(p,mode));
    else {
        require_key(p,cluster_keys,"LINE_ENDS",WITH_LENGTH,0);
        size_t i=p->i-1;
        V *bounds=list(d);
        measure_bounds(p,bounds,cluster_keys,"WITH_LENGTH",MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
        if (!svrf_count(bounds) || svrf_count(bounds)>2)
            option_issue(p,lit("WITH_LENGTH requires one or two bounds"),i);
        add(d,args,measure_option(p,"WITH_LENGTH",bounds,i));
        for (int k=INSIDE_TOL;k<=OUTSIDE_TOL;k++) {
            require_key(p,cluster_keys,"LINE_ENDS",k,0);
            i=p->i-1;
            V *values=list(d);
            add(d,values,number(p,k));
            add(d,args,measure_option(p,cluster_keys[k-1],values,i));
        }
    }
    return measure_option(p,cluster_keys[mode-1],args,start);
}

static void cluster(Parser *p,V *layers,V *options) {
    Doc *d=p->d;
    add(d,layers,layer(p,cluster_keys,cluster_op,0,NULL));
    int seen[STORE_PATTERNS+1]={0},cropped=0,representative=0;
    for (;;) {
        Parser view; size_t i=peek(p,&view);
        int k=measure_key(&view,i,cluster_keys);
        if (!k || measure_next_infix(p,cluster_op,NULL)) break;
        consume(p,&view,i);
        if (seen[k] || ((k==EDGE_TOLERANCE || k==WINDOW_SIZE) && (seen[EDGE_TOLERANCE] || seen[WINDOW_SIZE])))
            option_issue(p,lit("Conflicting or repeated cluster option"),i);
        seen[k]=1;
        V *args=list(d);
        if (k<=REF_DUP_COUNT) add(d,args,literal_name(p,cluster_keys,k));
        else if (k==EDGE_TOLERANCE) add(d,args,edge_tolerance(p));
        else if (k==WINDOW_SIZE) {
            add(d,args,number(p,k));
            size_t j=peek(p,&view);
            int sub=measure_key(&view,j,cluster_keys);
            if ((sub==WINDOW_MARKER || sub==CROPPED) && !measure_next_infix(p,cluster_op,NULL)) {
                consume(p,&view,j);
                cropped=sub==CROPPED;
                V *values=list(d);
                if (!cropped) add(d,values,literal_name(p,cluster_keys,sub));
                add(d,args,measure_option(p,cluster_keys[sub-1],values,j));
            }
        } else if (k==OUTPUT) {
            int mode=require_key(p,cluster_keys,"OUTPUT",ALL,REP);
            representative=mode==REP;
            add(d,args,flag(p,cluster_keys[mode-1]));
            size_t j=peek(p,&view);
            if (representative && measure_key(&view,j,cluster_keys)==NO_HIER && !measure_next_infix(p,cluster_op,NULL)) {
                consume(p,&view,j);
                add(d,args,flag(p,"NO_HIER"));
            }
        } else if (k!=IGNORE_EXTENT && k!=STORE_PATTERNS)
            option_issue(p,lit("Unexpected cluster option"),i);
        add(d,options,measure_option(p,cluster_keys[k-1],args,i));
    }
    /* The tolerance mode can follow the global output options. */
    if (!seen[REF_CLASSIFY_PROPERTY]) measure_issue(p,lit("DFM PATTERN CLUSTER requires REF_CLASSIFY_PROPERTY"),SIZE_MAX);
    if (!seen[EDGE_TOLERANCE] && !seen[WINDOW_SIZE])
        measure_issue(p,lit("DFM PATTERN CLUSTER requires EDGE_TOLERANCE or WINDOW_SIZE"),SIZE_MAX);
    if (seen[PATTERN_COUNT]!=seen[REF_DUP_COUNT])
        measure_issue(p,lit("PATTERN_COUNT and REF_DUP_COUNT must be specified together"),SIZE_MAX);
    int stored_rep=representative && seen[STORE_PATTERNS];
    if (cropped && !stored_rep) measure_issue(p,lit("CROPPED requires STORE_PATTERNS and OUTPUT REP"),SIZE_MAX);
    if (stored_rep && seen[IGNORE_EXTENT])
        measure_issue(p,lit("IGNORE_EXTENT cannot be used with STORE_PATTERNS and OUTPUT REP"),SIZE_MAX);
}

void pattern_cluster(Parser *p,V *op) {
    V *layers=get(op,"operands"),*options=get(op,"modifiers");
    int is_filter=equals(svrf_text(get(op,"op")),filter_op);
    if (is_filter) filter(p,layers,options);
    else cluster(p,layers,options);
    measure_no_extra_field(p,is_filter ? filter_op : cluster_op);
    measure_resume(p);
}
