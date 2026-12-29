#include "measurement_fields.h"

/* Common, capture-only and classify-only clauses precede the nested fields. */
enum {
    NONE,
    LAYER_TARGET,DUP_COUNT,OUTPUT_LAYER,MATCH_ORIENTATIONS,CAPTURE_ORIENT,
    MAX_LENGTH,OUTFILE,PATTERN_ATTR,STORE_PATTERNS,LAYER_PATTERN_MARKER,SELECT_BY_PROP,PATTERN_NAME_PREFIX,
    LAYER_HOTSPOT,PATTERN_HALO,MAX_SEARCH,LAYER_PATTERN_MASK,LAYER_EMPTY,LAYER_REGION,MERGE_MARKERS,
    EXTENT_TRACING,PATTERN_NAME_PROP,PATTERN_CGLOBAL,LAYER_CGLOBAL,MATCH_ORIENT,MATCH_ROTATION,MATCH_TYPE,
    PATTERN_ORIENT,PATTERN_PROP,OUTPUT_PROP,INDEX_PROP,PATTERN_KEY,COMMENT,
    CLASSIFY_PROPERTY,OUTPUT,ADD_PROPERTY,
    SEED,HALO,ALLOWED_SHIFT,CLASSIFY_SEED,LAYER_MASK,PATTERN_NAME,ADD_ATTRIBUTE,PATTERN_SYMMETRY,REFERENCE_LIB,
    BY_POLYGON,LAYER_NUMBER,DONT_CARE,DENSITY_PROP,VERTEX_PROP,PROP_NAME,FROM_EXTENTS,FROM_EDGES,
    KEEP_ORIGINAL_DENSITY,KEEP_ORIGINAL_VERTEX,SEARCH_LEVEL,EXACT,ONLY,APPEND,OVERWRITE,KEEP_ORIGINAL,
    NUM_START,CLASS_SORT_KEY,ASCENDING,DESCENDING,CONSISTENT,NO_HIER,UNIQUE,ALL,NUM,STRING,FLOAT,INTEGER,
    DIM_MIN_WIDTH,DIM_MIN_SPACE,DIM_MIN_C2C,MIN,MAX,AVG,OUTREF_ALL,NEW_PAT_PROP,OUTFILE_NEW,OUTFILE_COMMON,
    FIELD_COUNT
};
static const char *const keys[]={
    "LAYER_TARGET","DUP_COUNT","OUTPUT_LAYER","MATCH_ORIENTATIONS","CAPTURE_ORIENT",
    "MAX_LENGTH","OUTFILE","PATTERN_ATTR","STORE_PATTERNS","LAYER_PATTERN_MARKER","SELECT_BY_PROP","PATTERN_NAME_PREFIX",
    "LAYER_HOTSPOT","PATTERN_HALO","MAX_SEARCH","LAYER_PATTERN_MASK","LAYER_EMPTY","LAYER_REGION","MERGE_MARKERS",
    "EXTENT_TRACING","PATTERN_NAME_PROP","PATTERN_CGLOBAL","LAYER_CGLOBAL","MATCH_ORIENT","MATCH_ROTATION","MATCH_TYPE",
    "PATTERN_ORIENT","PATTERN_PROP","OUTPUT_PROP","INDEX_PROP","PATTERN_KEY","COMMENT",
    "CLASSIFY_PROPERTY","OUTPUT","ADD_PROPERTY",
    "SEED","HALO","ALLOWED_SHIFT","CLASSIFY_SEED","LAYER_MASK","PATTERN_NAME","ADD_ATTRIBUTE","PATTERN_SYMMETRY","REFERENCE_LIB",
    "BY_POLYGON","LAYER_NUMBER","DONT_CARE","DENSITY_PROP","VERTEX_PROP","PROP_NAME","FROM_EXTENTS","FROM_EDGES",
    "KEEP_ORIGINAL_DENSITY","KEEP_ORIGINAL_VERTEX","SEARCH_LEVEL","EXACT","ONLY","APPEND","OVERWRITE","KEEP_ORIGINAL",
    "NUM_START","CLASS_SORT_KEY","ASCENDING","DESCENDING","CONSISTENT","NO_HIER","UNIQUE","ALL","NUM","STRING","FLOAT","INTEGER",
    "DIM_MIN_WIDTH","DIM_MIN_SPACE","DIM_MIN_C2C","MIN","MAX","AVG","OUTREF_ALL","NEW_PAT_PROP","OUTFILE_NEW","OUTFILE_COMMON",
    NULL
};
static const char *const origins[]={"FROM_EXTENTS","FROM_EDGES",NULL};
static const char *const markers[]={"BBOX","BBOX10","HOTSPOT","MASK","DRAWN_LAYER","MATCHED_LAYER",NULL};
static const char *const orientations[]={"YES","NO","X_AXIS","Y_AXIS","ROTATION","REFLECTION",NULL};

typedef struct {
    int capture,polygon,needs_halo,original_seed,original_all;
    int seen[FIELD_COUNT];
} Pattern;

static size_t peek(Parser *p,Parser *v) {
    operation_lookahead(p,v);
    return nonl(v,p->i);
}
static void consume(Parser *p,const Parser *v,size_t i) {
    claim_token(p,v,i); p->i=i+1;
}
static void consume_option(Parser *p,const Parser *v,size_t i) {
    consume(p,v,i);
    /* OUTPUT can split the generic statement window. Keep rejected
       options on this row in one error node, bounded by field_fail. */
    if (p->window.claimed<=i+1) p->window.claimed=line_end(p,i);
}
static void missing(Parser *p,const Parser *v,size_t i,int owner,const char *what) {
    const char *kind=keys[owner-1];
    measure_next_infix(p,kind,what);
    if (i!=p->i && part(v,i) && !field_definition(v,i) &&
        (measure_key(v,i,keys) || !field_starts_statement(v,i)))
        consume_option(p,v,i);
    measure_issue(p,join(p->d,join(p->d,lit(kind),lit(" requires ")),lit(what)),i);
}
static int take_key(Parser *p,int key) {
    Parser v; size_t i=peek(p,&v);
    if (measure_key(&v,i,keys)!=key || measure_next_infix(p,keys[key-1],NULL)) return 0;
    consume(p,&v,i);
    return 1;
}
static void option(Parser *p,V *args,int key,V *value,size_t start) {
    V *values=list(p->d);
    if (value) add(p->d,values,value);
    add(p->d,args,measure_option(p,keys[key-1],values,start));
}
static int flag(Parser *p,V *args,const char *const choices[],int required) {
    Parser v; size_t i=peek(p,&v);
    int k=measure_key(&v,i,choices);
    if (!k || measure_next_infix(p,"DFM PATTERN",NULL)) {
        if (required) missing(p,&v,i,required,"a mode");
        return 0;
    }
    consume(p,&v,i);
    add(p->d,args,measure_option(p,choices[k-1],list(p->d),i));
    return k;
}
static V *label(Parser *p,int owner,int in_call) {
    Parser v; size_t i=peek(p,&v);
    int key=measure_key(&v,i,keys);
    measure_next_infix(p,keys[owner-1],"a property name");
    int reserved=key && key!=owner && !(owner==CLASS_SORT_KEY && key==DUP_COUNT);
    if (i>=v.limit || (v.t[i].tag!=T_ID && v.t[i].tag!=T_STR) || field_definition(&v,i) ||
        (!in_call && (reserved || (i!=p->i && field_starts_statement(&v,i)))))
        missing(p,&v,i,owner,"a property name");
    claim_token(p,&v,name_end(&v,i)-1); p->i=i;
    Str id=name(p,1);
    if (!id.size) measure_issue(p,lit("Expected a pattern property name"),i);
    return measure_item(p,N_DfmPropertyLabel,"name",strv(p->d,id),i);
}
static V *literal(Parser *p,int owner,int path) {
    Parser v; size_t i=peek(p,&v);
    measure_next_infix(p,keys[owner-1],"a literal value");
    if (p->limit==p->window.end && v.limit<p->window.ceiling) v.limit=p->window.ceiling;
    int reserved=measure_key(&v,i,keys) && compact_field_end(&v,i,path)==i+1;
    V *value=reserved ? NULL : field_literal(p,NULL,path);
    if (!value) missing(p,&v,i,owner,"a literal value");
    return measure_item(p,N_StringLiteral,"value",strv(p->d,svrf_text(value)),i);
}
static V *layer(Parser *p,int owner) {
    Parser v; size_t i=peek(p,&v);
    int key=measure_key(&v,i,keys);
    if (key==SEED || (!key && i<v.limit && v.t[i].tag==T_ID && !field_definition(&v,i) &&
                      field_starts_statement(&v,i) && measure_key(&v,nonl(&v,i+1),keys))) {
        measure_next_infix(p,keys[owner-1],"a layer");
        consume(p,&v,i);
        return measure_item(p,N_LayerRef,"name",strv(p->d,upper(p->d,raw(&v,i))),i);
    }
    if (key) missing(p,&v,i,owner,"a layer");
    if (i==p->i && part(&v,i)) claim_token(p,&v,i);
    return measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,keys[owner-1],"a layer");
}
static V *number(Parser *p,int owner,int optional) {
    if (!optional) {
        Parser v; size_t i=peek(p,&v);
        if (measure_key(&v,i,keys)) missing(p,&v,i,owner,"a numeric value");
    }
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,keys[owner-1],
                       optional ? NULL : "a numeric value");
}

static void halo(Parser *p,int key,V *args,Pattern *mode) {
    Doc *d=p->d; Parser v; size_t i=peek(p,&v);
    int k=measure_key(&v,i,keys);
    if (k==MIN || k==MAX || k==AVG) {
        consume(p,&v,i); measure_require(p,"(",keys[k-1]);
        V *prop=label(p,k,1);
        measure_require(p,")",keys[k-1]);
        V *call=measure_item(p,N_FuncCall,"name",strv(d,lit(keys[k-1])),i);
        add(d,array_field(d,call,"args"),prop);
        add(d,args,call);
    } else {
        /* In a dimension pair :: is a separator, not a namespace qualifier. */
        if (i<v.limit && (v.t[i].tag==T_ID || v.t[i].tag==T_NUM) && at(&v,nonl(&v,i+1),"::")) {
            consume(p,&v,i);
            if (v.t[i].tag==T_NUM) add(d,args,measure_item(p,N_NumberLiteral,"value",numv(d,raw(&v,i)),i));
            else add(d,args,measure_item(p,N_LayerRef,"name",strv(d,spelling(&v,i)),i));
        } else add(d,args,number(p,key,0));
        if (field_take(p,"::")) {
            add(d,args,operation_clause(p,p->i-1,p->i));
            add(d,args,number(p,key,0));
        }
    }
    if (flag(p,args,origins,NONE)==2) {
        if (svrf_count(args)>2) measure_issue(p,lit("FROM_EDGES requires a single halo dimension"),i);
        mode->seen[FROM_EDGES]=1;
    }
}
static void prop_name(Parser *p,V *args) {
    if (take_key(p,PROP_NAME)) {
        size_t i=p->i-1;
        option(p,args,PROP_NAME,label(p,PROP_NAME,0),i);
    }
}
static void target(Parser *p,V *args,Pattern *mode) {
    Doc *d=p->d;
    add(d,args,layer(p,LAYER_TARGET));
    if (!mode->polygon) {
        if (take_key(p,LAYER_NUMBER)) {
            size_t i=p->i-1;
            option(p,args,LAYER_NUMBER,number(p,LAYER_NUMBER,0),i);
        }
        if (mode->capture && take_key(p,DONT_CARE)) option(p,args,DONT_CARE,NULL,p->i-1);
        V *value=number(p,LAYER_TARGET,1);
        if (value) add(d,args,value);
        else mode->needs_halo=1;
        int origin=flag(p,args,origins,NONE);
        if (origin) mode->seen[origin==1 ? FROM_EXTENTS : FROM_EDGES]=1;
    }
    for (int prop=mode->polygon ? VERTEX_PROP : DENSITY_PROP;prop<=VERTEX_PROP;prop++) {
        if (!take_key(p,prop)) continue;
        size_t i=p->i-1;
        V *values=list(d); prop_name(p,values);
        int keep=prop==VERTEX_PROP ? KEEP_ORIGINAL_VERTEX : KEEP_ORIGINAL_DENSITY;
        if (!mode->polygon && (!mode->capture || prop==VERTEX_PROP) && take_key(p,keep)) {
            mode->seen[keep]=1;
            option(p,values,keep,NULL,p->i-1);
        }
        add(d,args,measure_option(p,keys[prop-1],values,i));
    }
}
static void reference(Parser *p,V *args) {
    Parser v; size_t i=peek(p,&v);
    int has_input=measure_key(&v,i,keys)!=OUTREF_ALL;
    if (has_input) add(p->d,args,literal(p,REFERENCE_LIB,1));
    int seen[FIELD_COUNT]={0};
    for (;;) {
        i=peek(p,&v); int key=measure_key(&v,i,keys);
        if (key<OUTREF_ALL || measure_next_infix(p,"REFERENCE_LIB",NULL)) break;
        consume_option(p,&v,i);
        if (seen[key] || (!has_input && (key==OUTFILE_NEW || key==OUTFILE_COMMON)))
            measure_issue(p,lit("Unexpected or repeated reference library option"),i);
        seen[key]=1;
        option(p,args,key,key==NEW_PAT_PROP ? label(p,key,0) : literal(p,key,1),i);
    }
}

static V *clause(Parser *p,int key,size_t start,Pattern *mode) {
    static const char *const regions[]={"DONTCARE","CRITICAL","KEEPOUT",NULL};
    static const char *const writes[]={"OVERWRITE","APPEND",NULL},*const keep[]={"SEED","ALL",NULL};
    static const char *const select[]={"MIN","MAX",NULL},*const types[]={"FLOAT","INTEGER",NULL};
    static const char *const order[]={"ASCENDING","DESCENDING",NULL},*const attrs[]={"NUM","STRING",NULL};
    static const char *const shapes[]={"AUTO","BBOX","BBOX10",NULL},*const outputs[]={"ALL","UNIQUE",NULL};
    static const char *const naming[]={"COUNTER","CLASSIFY_PROPERTY",NULL},*const location[]={"PATTERN_LOCATION",NULL};
    static const char *const dims[]={"DIM_MIN_WIDTH","DIM_MIN_SPACE","DIM_MIN_C2C",NULL};
    static const char *const width[]={"DIM_MIN_WIDTH",NULL};
    Doc *d=p->d; V *args=list(d); Parser v; size_t i;
    const char *kind=keys[key-1];
    switch (key) {
    case LAYER_HOTSPOT: case LAYER_PATTERN_MASK: case SEED: case LAYER_MASK:
        add(d,args,layer(p,key));
        break;
    case LAYER_TARGET:
        target(p,args,mode);
        break;
    case PATTERN_HALO: case HALO:
        halo(p,key,args,mode);
        break;
    case MAX_SEARCH: case ALLOWED_SHIFT:
        add(d,args,number(p,key,0));
        if (take_key(p,SEARCH_LEVEL)) {
            i=p->i-1;
            measure_require(p,"EXACT","SEARCH_LEVEL");
            add(d,args,measure_option(p,"SEARCH_LEVEL EXACT",list(d),i));
            mode->seen[EXACT]=1;
        }
        break;
    case MAX_LENGTH: case PATTERN_CGLOBAL: case PATTERN_ORIENT: case LAYER_CGLOBAL:
        add(d,args,number(p,key,0));
        if (key==LAYER_CGLOBAL) add(d,args,layer(p,key));
        break;
    case LAYER_REGION:
        add(d,args,layer(p,key));
        flag(p,args,regions,key);
        add(d,args,layer(p,key));
        break;
    case LAYER_PATTERN_MARKER: {
        int marker=flag(p,args,markers,NONE);
        if (!marker || marker>=5) add(d,args,layer(p,key));
        add(d,args,literal(p,key,0));
        break;
    }
    case OUTFILE:
        add(d,args,literal(p,key,1));
        if (mode->capture) {
            if (flag(p,args,writes,NONE)==2) mode->seen[APPEND]=1;
        } else if (take_key(p,KEEP_ORIGINAL)) {
            i=p->i-1;
            V *values=list(d);
            int which=flag(p,values,keep,KEEP_ORIGINAL);
            mode->original_seed=which==1;
            mode->original_all=which==2;
            add(d,args,measure_option(p,"KEEP_ORIGINAL",values,i));
        }
        break;
    case REFERENCE_LIB:
        reference(p,args);
        break;
    case PATTERN_NAME_PROP: case CAPTURE_ORIENT: case INDEX_PROP: case DUP_COUNT:
    case CLASSIFY_PROPERTY: case SELECT_BY_PROP: case PATTERN_PROP:
        add(d,args,label(p,key,0));
        if (key==SELECT_BY_PROP) flag(p,args,select,NONE);
        else if (key==PATTERN_PROP) {
            add(d,args,number(p,key,0));
            flag(p,args,types,NONE);
        } else if (key==DUP_COUNT && !mode->capture && take_key(p,CLASS_SORT_KEY)) {
            i=p->i-1;
            V *values=list(d);
            add(d,values,label(p,CLASS_SORT_KEY,0));
            flag(p,values,order,NONE);
            if (take_key(p,CONSISTENT)) option(p,values,CONSISTENT,NULL,p->i-1);
            add(d,args,measure_option(p,"CLASS_SORT_KEY",values,i));
        }
        break;
    case OUTPUT_LAYER: flag(p,args,shapes,key); break;
    case MATCH_ORIENTATIONS: flag(p,args,orientations,key); break;
    case PATTERN_NAME: flag(p,args,naming,key); break;
    case ADD_ATTRIBUTE: flag(p,args,location,key); break;
    case OUTPUT:
        if (flag(p,args,outputs,key)==2) {
            mode->seen[UNIQUE]=1;
            if (take_key(p,CONSISTENT)) option(p,args,CONSISTENT,NULL,p->i-1);
            if (take_key(p,NO_HIER)) option(p,args,NO_HIER,NULL,p->i-1);
        }
        break;
    case STORE_PATTERNS:
        if (take_key(p,ONLY)) {
            option(p,args,ONLY,NULL,p->i-1);
            mode->seen[ONLY]=1;
        }
        break;
    case ADD_PROPERTY:
        flag(p,args,mode->polygon ? width : dims,key);
        measure_require(p,"LAYER_TARGET",kind);
        i=p->i-1;
        option(p,args,LAYER_TARGET,layer(p,LAYER_TARGET),i);
        break;
    case PATTERN_SYMMETRY: prop_name(p,args); break;
    case LAYER_EMPTY: case PATTERN_KEY: case PATTERN_NAME_PREFIX: case PATTERN_ATTR: case COMMENT:
        i=peek(p,&v);
        if (key==COMMENT && (i>=v.limit || v.t[i].tag!=T_STR))
            measure_issue(p,lit("COMMENT requires a quoted string"),i);
        add(d,args,literal(p,key,0));
        if (key==LAYER_EMPTY && take_key(p,DONT_CARE)) option(p,args,DONT_CARE,NULL,p->i-1);
        else if (key==PATTERN_NAME_PREFIX && mode->capture && take_key(p,NUM_START)) {
            i=p->i-1;
            option(p,args,NUM_START,number(p,NUM_START,0),i);
        } else if (key==PATTERN_ATTR) {
            i=peek(p,&v);
            add(d,args,i<v.limit && v.t[i].tag==T_STR ? literal(p,key,0) : number(p,key,0));
            flag(p,args,attrs,NONE);
        }
        break;
    }
    return measure_option(p,kind,args,start);
}

static int allowed(const Pattern *mode,int key) {
    if (mode->polygon) return key<=CAPTURE_ORIENT || (key>=CLASSIFY_PROPERTY && key<=ADD_PROPERTY);
    if (key<=PATTERN_NAME_PREFIX) return 1;
    return mode->capture ? key<=COMMENT : key>=CLASSIFY_PROPERTY && key<=REFERENCE_LIB;
}
static int repeatable(int key) {
    return key==LAYER_TARGET || key==LAYER_EMPTY || key==LAYER_REGION || key==LAYER_CGLOBAL ||
           key==LAYER_PATTERN_MARKER || key==PATTERN_ATTR || key==PATTERN_PROP || key==PATTERN_KEY ||
           key==ADD_PROPERTY;
}
static void check_options(Parser *p,const Pattern *mode) {
    const int *has=mode->seen;
    if (!has[LAYER_TARGET]) measure_issue(p,lit("DFM PATTERN requires LAYER_TARGET"),SIZE_MAX);
    if (mode->polygon) return;
    int source=mode->capture ? LAYER_HOTSPOT : SEED;
    int mask=mode->capture ? LAYER_PATTERN_MASK : LAYER_MASK;
    int region=mode->capture ? PATTERN_HALO : HALO;
    int shift=mode->capture ? MAX_SEARCH : ALLOWED_SHIFT;
    if (has[mask]) {
        if (has[region] || has[shift] || has[MAX_LENGTH] || has[FROM_EDGES] || has[FROM_EXTENTS] || has[CLASSIFY_SEED])
            measure_issue(p,lit("Incompatible mask and seed options"),SIZE_MAX);
    } else if (!has[source] || (!has[region] && mode->needs_halo))
        measure_issue(p,lit("Expected a pattern mask or a seed with a halo"),SIZE_MAX);
    if ((has[shift] && has[FROM_EDGES]) || (has[EXACT] && has[MAX_LENGTH]) ||
        (!has[shift] && (has[KEEP_ORIGINAL_VERTEX] || has[KEEP_ORIGINAL_DENSITY])) ||
        (has[CLASSIFY_SEED] && (has[FROM_EDGES] || has[shift])))
        measure_issue(p,lit("Incompatible pattern search options"),SIZE_MAX);
    if ((has[APPEND] && has[STORE_PATTERNS]) || (has[ONLY] && (has[OUTPUT] || has[OUTPUT_LAYER])) ||
        (has[MATCH_ORIENT] && has[MATCH_ROTATION]) || (has[REFERENCE_LIB] && (has[OUTFILE] || has[ALLOWED_SHIFT])) ||
        ((mode->original_all || mode->original_seed) && !has[EXACT]) || (mode->original_all && has[UNIQUE]))
        measure_issue(p,lit("Incompatible pattern output options"),SIZE_MAX);
}

void pattern_capture(Parser *p,V *op) {
    Doc *d=p->d; V *ms=get(op,"modifiers");
    Pattern mode={0};
    mode.capture=equals(svrf_text(get(op,"op")),"DFM PATTERN CAPTURE");
    const char *op_name=mode.capture ? "DFM PATTERN CAPTURE" : "DFM PATTERN CLASSIFY";
    if (!mode.capture && take_key(p,BY_POLYGON)) {
        mode.polygon=1;
        option(p,ms,BY_POLYGON,NULL,p->i-1);
    }
    for (;;) {
        Parser v; size_t i=peek(p,&v);
        int key=measure_key(&v,i,keys);
        if (!key || measure_next_infix(p,op_name,NULL)) break;
        consume_option(p,&v,i);
        if (!allowed(&mode,key) || (mode.seen[key] && (mode.polygon || !repeatable(key))))
            measure_issue(p,lit("Unexpected or repeated pattern option"),i);
        mode.seen[key]=1;
        add(d,ms,clause(p,key,i,&mode));
    }
    check_options(p,&mode);
    measure_no_extra_field(p,op_name);
    if (p->window.claimed>p->i) p->window.claimed=p->i;
    measure_resume(p);
}
