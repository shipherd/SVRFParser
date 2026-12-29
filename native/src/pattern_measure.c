#include "measurement_fields.h"

enum {
    BY_POLYGON=1, SEED, AREA_PROP, DENSITY_PROP, POLYGON_CNT, VERTEX_CNT,
    DIST, INT_DIST, EXT_DIST, ENC_DIST, C2C_DIST, CTR2CTR_DIST, V2V_DIST,
    MIN_INT, MIN_EXT, MIN_ENC, MIN_C2C, MIN_CENTER_TO_CENTER, POLYGON_COUNT,
    CLASSIFY_PROPERTY, DUP_COUNT, CLASS_SORT_KEY, OUTPUT,
    STORE_PATTERNS, MEASURE_HALO, HALO_EXPRESSION, COMPARE, MIN_VALUE,
    MINIMUM, MAXIMUM, NOT_INTERACT, HALO, PROP, KEEP_ORIGINAL, INSIDE_ONLY, THRESHOLD,
    FROM_EDGES, FROM_EXTENTS, QUADRANT, RING, CUSTOM, AVG, UNMERGED, ALLOWED_SHIFT,
    EXPRESSION, OUTPUT_PROP, ASCENDING, DESCENDING, CONSISTENT, NO_HIER, ALL, REP
};
/* PROP is normalized to PROPERTY by the lexer. Keep the documented spelling in the AST. */
static const char *const keys[]={
    "BY_POLYGON","SEED","AREA_PROP","DENSITY_PROP","POLYGON_CNT","VERTEX_CNT",
    "DIST","INT_DIST","EXT_DIST","ENC_DIST","C2C_DIST","CTR2CTR_DIST","V2V_DIST",
    "MIN_INT","MIN_EXT","MIN_ENC","MIN_C2C","MIN_CENTER_TO_CENTER","POLYGON_COUNT",
    "CLASSIFY_PROPERTY","DUP_COUNT","CLASS_SORT_KEY","OUTPUT",
    "STORE_PATTERNS","MEASURE_HALO","HALO_EXPRESSION","COMPARE","MIN_VALUE",
    "MIN","MAX","NOT_INTERACT","HALO","PROPERTY","KEEP_ORIGINAL","INSIDE_ONLY","THRESHOLD",
    "FROM_EDGES","FROM_EXTENTS","QUADRANT","RING","CUSTOM","AVG","UNMERGED","ALLOWED_SHIFT",
    "EXPRESSION","OUTPUT_PROP","ASCENDING","DESCENDING","CONSISTENT","NO_HIER","ALL","REP",NULL
};
static const char *const quadrants[]={"Q1","Q2","Q3","Q4",NULL};
static const char *const sides[]={"TOP","BOTTOM","LEFT","RIGHT",NULL};
static const char *const extend[]={"EXTEND",NULL},*const by[]={"BY",NULL};
static const char op_name[]="DFM PATTERN MEASURE";
typedef struct { int polygon,unmerged,edges,shift; } ModeFlags;

int pattern_measure_layers(Str kind) {
    for (int k=BY_POLYGON;k<=POLYGON_COUNT;k++) if (equals(kind,keys[k-1])) return 1;
    return 0;
}

static size_t peek(Parser *p,Parser *v) {
    operation_lookahead(p,v);
    return nonl(v,p->i);
}
static void consume(Parser *p,const Parser *v,size_t i) {
    claim_token(p,v,i); p->i=i+1;
}
static V *flag(Parser *p,const char *key) {
    return measure_option(p,key,list(p->d),p->i-1);
}
static V *label(Parser *p,int owner,int in_call) {
    Parser v; size_t i=peek(p,&v);
    int key=measure_key(&v,i,keys);
    if (i>=v.limit || (v.t[i].tag!=T_ID && v.t[i].tag!=T_STR) || field_definition(&v,i) ||
        (!in_call && ((key && key!=owner) || (i!=p->i && field_starts_statement(&v,i)))))
        measure_issue(p,lit("Expected a pattern property name"),i);
    claim_token(p,&v,name_end(&v,i)-1); p->i=i;
    Str id=name(p,1);
    if (!id.size) measure_issue(p,lit("Expected a pattern property name"),i);
    return measure_item(p,N_DfmPropertyLabel,"name",strv(p->d,id),i);
}
static V *layer(Parser *p,int owner,const char *what) {
    Parser v; size_t i=peek(p,&v);
    int key=measure_key(&v,i,keys);
    if ((key==SEED && owner && owner!=BY_POLYGON) ||
        (!key && i<v.limit && v.t[i].tag==T_ID && !field_definition(&v,i) &&
         field_starts_statement(&v,i) && measure_key(&v,nonl(&v,i+1),keys))) {
        consume(p,&v,i);
        return measure_item(p,N_LayerRef,"name",strv(p->d,upper(p->d,raw(&v,i))),i);
    }
    if (what && !key && i==p->i && part(&v,i)) claim_token(p,&v,i);
    return measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,owner ? keys[owner-1] : op_name,what);
}
static V *number(Parser *p,const char *owner) {
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,owner,"a numeric value");
}
static void dimensions(Parser *p,V *args,int owner) {
    Doc *d=p->d; Parser v; size_t i=peek(p,&v);
    if (i<v.limit && v.t[i].tag==T_ID && at(&v,nonl(&v,i+1),"::")) {
        consume(p,&v,i);
        add(d,args,measure_item(p,N_LayerRef,"name",strv(d,spelling(&v,i)),i));
    } else add(d,args,number(p,keys[owner-1]));
    if (field_take(p,"::")) {
        add(d,args,operation_clause(p,p->i-1,p->i));
        add(d,args,number(p,keys[owner-1]));
    } else if (owner==RING) measure_issue(p,lit("RING requires two halo values separated by ::"),SIZE_MAX);
}

static V *region(Parser *p,int key,size_t start) {
    Doc *d=p->d; V *args=list(d); Parser v;
    if (key==RING) dimensions(p,args,key);
    else if (key==QUADRANT) {
        unsigned seen=0;
        for (;;) {
            size_t i=peek(p,&v);
            int q=measure_key(&v,i,quadrants);
            if (!q) break;
            if (seen&(1u<<q)) measure_issue(p,lit("Repeated quadrant"),i);
            seen|=1u<<q;
            consume(p,&v,i); add(d,args,flag(p,quadrants[q-1]));
        }
        if (!seen) measure_issue(p,lit("QUADRANT requires at least one quadrant"),SIZE_MAX);
    } else {
        size_t i=peek(p,&v);
        int side=measure_key(&v,i,sides);
        if (!side) measure_issue(p,lit("CUSTOM requires a direction"),i);
        consume(p,&v,i); add(d,args,flag(p,sides[side-1]));
        add(d,args,number(p,"CUSTOM"));
        i=peek(p,&v);
        if (measure_key(&v,i,extend) && measure_key(&v,nonl(&v,i+1),by)) {
            consume(p,&v,nonl(&v,i+1));
            V *values=list(d); add(d,values,number(p,"EXTEND BY"));
            add(d,args,measure_option(p,"EXTEND BY",values,i));
        }
    }
    return measure_option(p,keys[key-1],args,start);
}

static V *halo(Parser *p,size_t start,int owner,ModeFlags *mode,int seed) {
    Doc *d=p->d; V *args=list(d); Parser v;
    size_t i=peek(p,&v); int k=measure_key(&v,i,keys);
    if (k==QUADRANT || k==RING || k==CUSTOM) {
        if (seed || (mode->unmerged && k!=RING) || (mode->edges && k==RING))
            measure_issue(p,lit("Incompatible pattern measurement region"),i);
        consume(p,&v,i); add(d,args,region(p,k,i));
        return measure_option(p,keys[owner-1],args,start);
    }
    if (k==MINIMUM || k==MAXIMUM || k==AVG) {
        consume(p,&v,i); measure_require(p,"(",keys[k-1]);
        V *prop=label(p,k,1);
        measure_require(p,")",keys[k-1]);
        V *call=measure_item(p,N_FuncCall,"name",strv(d,lit(keys[k-1])),i);
        add(d,array_field(d,call,"args"),prop); add(d,args,call);
    } else if (k==EXPRESSION) {
        consume(p,&v,i);
        V *values=list(d); add(d,values,label(p,k,0));
        add(d,args,measure_option(p,"EXPRESSION",values,i));
    } else dimensions(p,args,owner);
    i=peek(p,&v); k=measure_key(&v,i,keys);
    if (k==FROM_EDGES || k==FROM_EXTENTS) {
        if (k==FROM_EDGES && svrf_count(args)>1) measure_issue(p,lit("FROM_EDGES requires a single halo dimension"),i);
        if (seed) mode->edges=k==FROM_EDGES;
        consume(p,&v,i); add(d,args,flag(p,keys[k-1]));
    }
    return measure_option(p,keys[owner-1],args,start);
}

static V *formula(Parser *p) {
    Doc *d=p->d; Parser v;
    size_t start=peek(p,&v);
    if (!at(&v,start,"[")) measure_issue(p,lit("HALO_EXPRESSION requires a bracketed expression"),start);
    V *value=measure_formula(p,&v,start,0);
    /* Label aggregate inputs before validation. Walk long left-associated sums iteratively. */
    List *pending=(List *)list(d);
    add(d,&pending->v,(V *)svrf_at(get(value,"items"),0));
    while (pending->n) {
        V *x=pending->items[--pending->n];
        if (is_node(x,N_FuncCall)) {
            Str k=svrf_text(get(x,"name"));
            List *args=(List *)get(x,"args");
            if (!(equals(k,"MIN") || equals(k,"MAX") || equals(k,"AVG")) || args->n!=1 ||
                !(is_node(args->items[0],N_LayerRef) || is_node(args->items[0],N_StringLiteral)))
                measure_issue(p,lit("Expected a halo property aggregate"),start);
            V *arg=args->items[0]; Span span=svrf_node_span(arg);
            Str id=is_node(arg,N_StringLiteral) ? svrf_text(get(arg,"value")) : svrf_source(d,span);
            if (!id.size) measure_issue(p,lit("Expected a halo property name"),start);
            V *prop=node(d,N_DfmPropertyLabel,span);
            field(prop,"name",strv(d,id)); args->items[0]=prop;
        } else if (is_node(x,N_BinaryOp) || is_node(x,N_UnaryOp)) {
            Str op=svrf_text(get(x,"op"));
            if (op.size!=1 || !strchr("+-*/",op.data[0])) measure_issue(p,lit("Expected halo arithmetic"),start);
            if (is_node(x,N_UnaryOp)) add(d,&pending->v,get(x,"operand"));
            else {
                add(d,&pending->v,get(x,"right"));
                add(d,&pending->v,get(x,"left"));
            }
        } else if (is_node(x,N_StringLiteral)) measure_issue(p,lit("Expected halo arithmetic"),start);
    }
    return value;
}

static V *measurement(Parser *p,int key,size_t start,ModeFlags *mode) {
    static const int aliases[]={INT_DIST,EXT_DIST,ENC_DIST,C2C_DIST,CTR2CTR_DIST,POLYGON_CNT};
    int op=key>=MIN_INT ? aliases[key-MIN_INT] : key;
    if (mode->polygon && op!=INT_DIST && op!=VERTEX_CNT && op!=AREA_PROP)
        measure_issue(p,lit("Unsupported BY_POLYGON measurement"),start);
    Doc *d=p->d; V *args=list(d);
    add(d,args,layer(p,key,"a layer"));
    if (!mode->polygon && op>=DIST) {
        V *second=layer(p,key,op==ENC_DIST ? "a second layer" : NULL);
        if (second) add(d,args,second);
    }
    int seen[THRESHOLD+1]={0};
    for (;;) {
        Parser v; size_t i=peek(p,&v); int k=measure_key(&v,i,keys);
        if (k<MINIMUM || k>THRESHOLD) break;
        if (seen[k] || ((k==MINIMUM || k==MAXIMUM) && (seen[MINIMUM] || seen[MAXIMUM])))
            measure_issue(p,lit("Repeated measurement option"),i);
        if ((mode->polygon && k!=MINIMUM && k!=MAXIMUM && k!=PROP) ||
            ((k==MINIMUM || k==MAXIMUM) && op<DIST) ||
            (k==MAXIMUM && ((op!=INT_DIST && op!=V2V_DIST) || seen[NOT_INTERACT])) ||
            (k==NOT_INTERACT && (op!=V2V_DIST || seen[MAXIMUM])) ||
            (k==KEEP_ORIGINAL && !mode->shift) || (k==THRESHOLD && op!=CTR2CTR_DIST))
            measure_issue(p,lit("Incompatible pattern measurement option"),i);
        seen[k]=1;
        consume(p,&v,i);
        if (k==HALO) {
            add(d,args,halo(p,i,k,mode,0));
            continue;
        }
        V *values=list(d);
        if (k==PROP) add(d,values,label(p,k,0));
        else if (k==THRESHOLD) {
            measure_bounds(p,values,keys,"THRESHOLD",MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
            if (!svrf_count(values) || svrf_count(values)>2)
                measure_issue(p,lit("THRESHOLD requires a constraint"),i);
        }
        add(d,args,measure_option(p,k==PROP ? "PROP" : keys[k-1],values,i));
    }
    return measure_option(p,keys[key-1],args,start);
}

static V *global_option(Parser *p,int key,size_t start,ModeFlags *mode) {
    if (key==MEASURE_HALO) return halo(p,start,key,mode,0);
    Doc *d=p->d; V *args=list(d); Parser v;
    if (key==OUTPUT) {
        size_t i=peek(p,&v); int k=measure_key(&v,i,keys);
        if (k!=ALL && k!=REP) measure_issue(p,lit("OUTPUT requires ALL or REP"),i);
        consume(p,&v,i); add(d,args,flag(p,keys[k-1]));
        if (k==REP) {
            if (field_take(p,"CONSISTENT")) add(d,args,flag(p,"CONSISTENT"));
            if (field_take(p,"NO_HIER")) add(d,args,flag(p,"NO_HIER"));
        }
    } else if (key==COMPARE || key==MIN_VALUE) {
        for (;;) {
            size_t i=peek(p,&v); int k=measure_key(&v,i,keys);
            if (!k) { add(d,args,label(p,key,0)); continue; }
            if (k!=OUTPUT_PROP || svrf_count(args)<2)
                measure_issue(p,lit("Expected two or more properties and OUTPUT_PROP"),i);
            consume(p,&v,i);
            V *values=list(d); add(d,values,label(p,k,0));
            add(d,args,measure_option(p,"OUTPUT_PROP",values,i)); break;
        }
    } else if (key!=STORE_PATTERNS) {
        add(d,args,label(p,key,0));
        if (key==HALO_EXPRESSION) add(d,args,formula(p));
        else if (key==CLASS_SORT_KEY) {
            size_t i=peek(p,&v); int k=measure_key(&v,i,keys);
            if (k==ASCENDING || k==DESCENDING) {
                consume(p,&v,i); add(d,args,flag(p,keys[k-1]));
            }
        }
    }
    return measure_option(p,keys[key-1],args,start);
}

void pattern_measure(Parser *p,V *op) {
    Doc *d=p->d; V *layers=get(op,"operands"),*ms=get(op,"modifiers");
    Parser v; size_t start=peek(p,&v);
    ModeFlags mode={0};
    if (measure_key(&v,start,keys)==BY_POLYGON) {
        mode.polygon=1; consume(p,&v,start);
        V *args=list(d); add(d,args,layer(p,BY_POLYGON,"a target layer"));
        add(d,layers,measure_option(p,"BY_POLYGON",args,start));
    } else {
        add(d,layers,layer(p,0,"a target layer"));
        V *target;
        while ((target=layer(p,0,NULL))!=NULL) add(d,layers,target);
        start=peek(p,&v);
        if (measure_key(&v,start,keys)!=SEED) measure_issue(p,lit("DFM PATTERN MEASURE requires SEED"),start);
        consume(p,&v,start);
        V *args=list(d); add(d,args,layer(p,SEED,"a layer"));
        if (field_take(p,"UNMERGED")) {
            mode.unmerged=1; add(d,args,flag(p,"UNMERGED"));
        }
        measure_require(p,"HALO","SEED");
        add(d,args,halo(p,p->i-1,HALO,&mode,1));
        if (field_take(p,"ALLOWED_SHIFT")) {
            size_t i=p->i-1;
            if (mode.edges) measure_issue(p,lit("ALLOWED_SHIFT cannot follow FROM_EDGES"),i);
            mode.shift=1;
            V *values=list(d); add(d,values,number(p,"ALLOWED_SHIFT"));
            add(d,args,measure_option(p,"ALLOWED_SHIFT",values,i));
        }
        add(d,ms,measure_option(p,"SEED",args,start));
    }
    int seen[MIN_VALUE+1]={0}, measured=0;
    for (;;) {
        size_t i=peek(p,&v); int key=measure_key(&v,i,keys);
        if (!key || measure_next_infix(p,op_name,NULL)) break;
        consume(p,&v,i);
        if (key>=AREA_PROP && key<=POLYGON_COUNT) {
            add(d,ms,measurement(p,key,i,&mode)); measured=1;
        } else if (key>=CLASSIFY_PROPERTY && key<=(mode.polygon ? OUTPUT : MIN_VALUE) && !seen[key]) {
            if (key!=HALO_EXPRESSION && key!=COMPARE && key!=MIN_VALUE) seen[key]=1;
            add(d,ms,global_option(p,key,i,&mode));
        } else measure_issue(p,lit("Unexpected or repeated pattern measure option"),i);
    }
    if (!measured) measure_issue(p,lit("DFM PATTERN MEASURE requires a measurement"),SIZE_MAX);
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
