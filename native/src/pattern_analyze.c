#include "measurement_fields.h"

static const char analyze_op[]="DFM PATTERN ANALYZE";
static const char export_op[]="DFM PATTERN EXPORT";
static const char smooth_op[]="DFM PATTERN SMOOTH";

/* Only the classification and local SVRF forms allow multiple target layers. */
enum { MARKER_ALL=1, MARKER_REP, BBOX_REP_UNMERGED, PATTERN_SVRF };
static const char *const outputs[]={
    "MARKER_ALL","MARKER_REP","BBOX_REP_UNMERGED","PATTERN_SVRF",
    "PATTERN_ALL","MARKER_AXIS_X","MARKER_AXIS_Y","MARKER_CENTER","MASK_CENTER",
    "PATTERN_ALL_180","PATTERN_ALL_90","PATTERN_ALL_X","PATTERN_ALL_Y",
    "DIFF_ALL_180","DIFF_ALL_90","DIFF_ALL_X","DIFF_ALL_Y",
    "MARKER_ALL_180","MARKER_ALL_90","MARKER_ALL_X","MARKER_ALL_Y",NULL
};
static const char *const modes[]={"MASK","MARKER",NULL};
static const char *const local_keys[]={"FILE","GUIDE","VARIABLES",NULL};
static const char *const formats[]={"PMDB","EMBEDDED",NULL};
static const char *const export_keys[]={"PMDB","EMBEDDED","SPEC_NAME","OVERWRITE",NULL};
static const char *const smooth_keys[]={"MAX_JOG","MEASURE","ALL",NULL};

static size_t peek(Parser *p,Parser *v) {
    operation_lookahead(p,v);
    return nonl(v,p->i);
}

static int take_key(Parser *p,const char *const words[],const char *op,const char *required) {
    Parser v; size_t i=peek(p,&v);
    int key=measure_key(&v,i,words);
    if (measure_next_infix(p,op,required)) return 0;
    if (key) {
        claim_token(p,&v,i); p->i=i+1;
    } else if (required) {
        measure_issue(p,join(p->d,join(p->d,lit(op),lit(" requires ")),lit(required)),i);
    }
    return key;
}

static int keyword(Parser *p,const char *word,const char *op) {
    const char *const words[]={word,NULL};
    return take_key(p,words,op,NULL);
}

static V *flag(Parser *p,const char *key) {
    return measure_option(p,key,list(p->d),p->i-1);
}

static V *clause(Parser *p,const char *key,V *args,size_t start) {
    V *v=node(p->d,N_DfmClause,range(p,start,p->i));
    V *words=array_field(p->d,v,"keywords");
    if (key) add(p->d,words,strv(p->d,lit(key)));
    field(v,"arguments",args);
    return v;
}

static V *symbol(Parser *p,const char *word) {
    if (!field_take(p,word)) {
        measure_next_infix(p,analyze_op,word);
        measure_issue(p,join(p->d,lit("DFM PATTERN ANALYZE requires "),lit(word)),SIZE_MAX);
    }
    return operation_clause(p,p->i-1,p->i);
}

/* An invalid continuation belongs to this operation, not the next statement. */
static void reject_field(Parser *p,const char *const keys[],const char *owner) {
    Parser v; size_t i=peek(p,&v);
    if (!measure_key(&v,i,keys) || measure_next_infix(p,owner,NULL)) return;
    claim_token(p,&v,i); p->i=i+1;
    size_t end=p->i;
    if (at(&v,i,"VARIABLES") && at(&v,nonl(&v,end),"[")) {
        p->i=nonl(&v,end);
        claim_token(p,&v,p->i);
        reject_bracket_field(p,lit("A repeated VARIABLES clause"));
    }
    while (end<v.limit && v.t[end].tag!=T_NL && v.t[end].tag!=T_PP && v.t[end].tag!=T_AT &&
           !at(&v,end,"}") && !field_definition(&v,end)) end++;
    p->window.claimed=end;
    measure_issue(p,join(p->d,lit("Unexpected or repeated option after "),lit(owner)),i);
}

static V *number(Parser *p,const char *const keys[],const char *owner) {
    reject_field(p,keys,owner);
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,owner,"a numeric value");
}

static V *layer(Parser *p,const char *const keys[],const char *op,const char *label) {
    Parser v; size_t i=peek(p,&v);
    reject_field(p,keys,op);
    if (i==p->i && part(&v,i) && !field_definition(&v,i))
        claim_token(p,&v,i);
    return measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,op,label);
}

static V *capture(Parser *p,int guide) {
    Doc *d=p->d; V *args=list(d);
    add(d,args,symbol(p,"("));
    size_t start=p->i-1;
    if (guide) {
        measure_require(p,"GUIDE",analyze_op);
        add(d,args,flag(p,"GUIDE"));
    } else {
        int mode=take_key(p,modes,analyze_op,"MASK or MARKER");
        size_t k=p->i-1;
        Parser v; size_t i=peek(p,&v);
        V *size=list(d);
        if (mode==2 || !at(&v,i,")")) add(d,size,number(p,modes,modes[mode-1]));
        add(d,args,measure_option(p,modes[mode-1],size,k));
    }
    add(d,args,symbol(p,")"));
    return clause(p,NULL,args,start);
}

enum { LOCAL_NAME, LOCAL_LAYER, LOCAL_VARIABLE };
static V *local_name(Parser *p,int role) {
    Parser v; size_t i=peek(p,&v);
    if (role!=LOCAL_VARIABLE) measure_next_infix(p,"PATTERN_SVRF","a local SVRF name");
    if (i>=v.limit || (v.t[i].tag!=T_ID && v.t[i].tag!=T_STR) ||
        (role!=LOCAL_VARIABLE && (field_definition(&v,i) || (i!=p->i && field_starts_statement(&v,i)))))
        measure_issue(p,lit("Expected a local SVRF name"),i);
    claim_token(p,&v,i); p->i=i+1;
    if (role==LOCAL_LAYER && v.t[i].tag==T_ID)
        return measure_item(p,N_LayerRef,"name",strv(p->d,upper(p->d,raw(&v,i))),i);
    Str id=spelling(p,i);
    if (!id.size) measure_issue(p,lit("Expected a local SVRF name"),i);
    return measure_item(p,N_StringLiteral,"value",strv(p->d,id),i);
}

static V *file_bindings(Parser *p,size_t start) {
    Doc *d=p->d; V *args=list(d); Parser v; size_t i;
    add(d,args,local_name(p,LOCAL_NAME));
    add(d,args,symbol(p,"("));
    /* A spaced colon separates the layer bindings from the local output. */
    do {
        add(d,args,local_name(p,LOCAL_LAYER));
        i=peek(p,&v);
    } while (!at(&v,i,":"));
    if (v.t[p->i-1].b.byte==v.t[i].a.byte || v.t[i].b.byte==v.t[nonl(&v,i+1)].a.byte)
        measure_issue(p,lit("Local SVRF requires whitespace around ':'"),i);
    add(d,args,symbol(p,":"));
    add(d,args,local_name(p,LOCAL_NAME));
    add(d,args,symbol(p,")"));
    return clause(p,"FILE",args,start);
}

static V *variables(Parser *p,size_t start) {
    Doc *d=p->d; Parser v;
    measure_require(p,"[","VARIABLES");
    operation_lookahead(p,&v);
    size_t opening=p->i-1,j=p->i,first_line=SIZE_MAX;
    /* Don't claim a subsequent assignment if the list is unterminated. */
    while (j<v.limit && v.t[j].tag!=T_PP && v.t[j].tag!=T_AT &&
           !at(&v,j,"[") && !at(&v,j,"]") && !at(&v,j,"{") && !at(&v,j,"}")) {
        if (first_line==SIZE_MAX && v.t[j].tag==T_NL) first_line=j;
        j++;
    }
    if (!at(&v,j,"]")) {
        p->window.claimed=p->recovery_stop=first_line==SIZE_MAX ? j : first_line;
        syntax_at(p,opening,lit("VARIABLES requires ]"));
    }
    /* Assignment-shaped bindings must stay inside the malformed bracket. */
    Handler h,*parent=p->handler;
    if (parent) {
        p->handler=&h;
        if (setjmp(h.jump)) {
            p->handler=parent;
            p->window.claimed=p->recovery_stop=j+1;
            longjmp(parent->jump,1);
        }
    }
    V *args=list(d),*bindings=list(d);
    do {
        size_t i=peek(p,&v);
        V *target=local_name(p,LOCAL_VARIABLE);
        measure_require(p,"=","VARIABLES");
        V *value=number(p,local_keys,"VARIABLES");
        V *assignment=measure_item(p,N_EquationAssignment,"target",target,i);
        field(assignment,"value",value);
        add(d,bindings,assignment);
    } while (!field_take(p,"]"));
    p->handler=parent;
    add(d,args,measure_item(p,N_BracketExpr,"items",bindings,opening));
    return clause(p,"VARIABLES",args,start);
}

static void local_svrf(Parser *p,V *operands,V *ms) {
    Parser v; size_t i=peek(p,&v);
    if (measure_key(&v,i,local_keys)!=1) {
        add(p->d,operands,local_name(p,LOCAL_LAYER));
        add(p->d,operands,capture(p,1));
    }
    measure_require(p,"FILE","PATTERN_SVRF");
    add(p->d,ms,file_bindings(p,p->i-1));
    if (keyword(p,"VARIABLES","PATTERN_SVRF")) add(p->d,ms,variables(p,p->i-1));
}

static void analyze(Parser *p,V *operands,V *ms) {
    Doc *d=p->d;
    int kind=take_key(p,outputs,analyze_op,"an output type");
    add(d,operands,flag(p,outputs[kind-1]));
    for (;;) {
        Parser v; size_t i=peek(p,&v);
        if ((svrf_count(operands)==3 && kind>PATTERN_SVRF) ||
            (at(&v,i,"(") && measure_key(&v,nonl(&v,i+1),modes))) {
            if (svrf_count(operands)<3) measure_issue(p,lit("Expected target and capture layers"),i);
            add(d,kind==PATTERN_SVRF ? operands : ms,capture(p,0));
            if (kind==PATTERN_SVRF) local_svrf(p,operands,ms);
            return;
        }
        /* Don't dispatch a capture layer followed by '(' as a function. */
        if (i<v.limit && v.t[i].tag==T_ID && !field_definition(&v,i) && !measure_key(&v,i,outputs)) {
            size_t end=name_end(&v,i),j=nonl(&v,end);
            /* A wrapped target like MASK can also start a specification. */
            if (i!=p->i && field_starts_statement(&v,i) && j<v.limit && v.t[j].tag==T_ID && !field_definition(&v,j))
                j=nonl(&v,name_end(&v,j));
            if (at(&v,j,"(")) {
                claim_token(p,&v,end-1); p->i=i;
                Str id=name(p,0);
                add(d,operands,measure_item(p,N_LayerRef,"name",strv(d,id),i));
                continue;
            }
        }
        add(d,operands,layer(p,outputs,analyze_op,"a layer"));
    }
}

static V *export_literal(Parser *p,int spec,size_t start) {
    Doc *d=p->d;
    Parser v; size_t i=peek(p,&v);
    const char *owner=spec ? "SPEC_NAME" : export_op;
    const char *label=spec ? "a specification name" : "a filename";
    measure_next_infix(p,owner,label);
    if (measure_key(&v,i,export_keys) && compact_field_end(&v,i,!spec)==i+1)
        reject_field(p,export_keys,owner);
    V *id=field_literal(p,NULL,!spec);
    if (!id) measure_issue(p,join(d,join(d,lit(owner),lit(" requires ")),lit(label)),i);
    Str text=svrf_text(id);
    if (!text.size) measure_issue(p,lit(spec ? "Invalid specification name" : "Empty filename"),i);
    if (spec) {
        for (size_t j=0;j<text.size;j++) {
            unsigned char c=(unsigned char)text.data[j];
            if (!(c>='A' && c<='Z') && !(c>='a' && c<='z') && !(c>='0' && c<='9') && c!='_')
                measure_issue(p,lit("Invalid specification name"),i);
        }
    }
    V *args=list(d);
    add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,text),i));
    return clause(p,spec ? "SPEC_NAME" : NULL,args,start);
}

static void export_library(Parser *p,V *operands,V *ms) {
    Doc *d=p->d; Parser v;
    int format=take_key(p,formats,export_op,"PMDB or EMBEDDED");
    add(d,operands,flag(p,formats[format-1]));
    add(d,operands,layer(p,export_keys,export_op,"a library layer"));
    size_t i=peek(p,&v);
    add(d,ms,export_literal(p,0,i));
    if (format==2 && keyword(p,"SPEC_NAME",export_op)) add(d,ms,export_literal(p,1,p->i-1));
    if (keyword(p,"OVERWRITE",export_op)) add(d,ms,flag(p,"OVERWRITE"));
}

static void smooth(Parser *p,V *operands,V *ms) {
    Doc *d=p->d;
    add(d,operands,layer(p,smooth_keys,smooth_op,"a library layer"));
    if (keyword(p,"MAX_JOG",smooth_op)) {
        size_t i=p->i-1;
        V *args=list(d); add(d,args,number(p,smooth_keys,"MAX_JOG"));
        add(d,ms,measure_option(p,"MAX_JOG",args,i));
    }
    if (keyword(p,"MEASURE",smooth_op)) {
        static const char *const options[]={"MEASURE","MAX_JOG",NULL};
        size_t i=p->i-1;
        reject_field(p,options,"MEASURE");
        measure_require(p,"ALL","MEASURE");
        V *args=list(d); add(d,args,flag(p,"ALL"));
        add(d,ms,measure_option(p,"MEASURE",args,i));
    }
}

void pattern_analyze(Parser *p,V *op) {
    Str name=svrf_text(get(op,"op"));
    V *operands=get(op,"operands"),*ms=get(op,"modifiers");
    const char *owner; const char *const *keys;
    if (equals(name,analyze_op)) {
        owner=analyze_op; keys=outputs;
        analyze(p,operands,ms);
    } else if (equals(name,export_op)) {
        owner=export_op; keys=export_keys;
        export_library(p,operands,ms);
    } else {
        owner=smooth_op; keys=smooth_keys;
        smooth(p,operands,ms);
    }
    reject_field(p,keys,owner);
    if (keys==outputs) reject_field(p,local_keys,owner);
    measure_no_extra_field(p,owner);
    measure_resume(p);
}
