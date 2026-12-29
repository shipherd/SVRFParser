#include "measurement_fields.h"

#define EXCLUSION "EXCLUDE FAULTS BETWEEN"
#define ITEM(v,i) ((V *)svrf_at(v,i))
static const char *const markers[]={"PRIMITIVE","COMPLEX","END",NULL};
static const char *const fields[]={"PRIMITIVE","COMPLEX","END","SHORT","OPEN","EXCLUDE","EXCLUDING",NULL};
static const char *const references[]={"PRIMITIVE","COMPLEX","END","EXCLUDING",NULL};
static const char *const modes[]={"SHORT","OPEN",NULL};

int dfm_random_head(const V *n) {
    return is_node(n,N_DfmSpec) && equals(svrf_text(svrf_field(n,"kind")),"RANDOM") &&
           equals(svrf_text(svrf_field(n,"variant")),"SPOT FAULT");
}

static void spec_error(Parser *p,Str message,size_t index) {
    /* Retain the rest of the fault list, but leave the next statement
       and enclosing definition or preprocessor boundaries untouched. */
    size_t i=nonl(p,p->i);
    while (i<p->limit && p->t[i].tag!=T_PP && p->t[i].tag!=T_AT &&
           !at(p,i,"{") && !at(p,i,"}") && !at(p,i,")") && !at(p,i,"]") && !field_definition(p,i)) {
        if (!measure_key(p,i,fields) && !at(p,i,"FAULTS") && !at(p,i,"BETWEEN") &&
            (field_starts_statement(p,i) || infix_line(p,i))) break;
        i=nonl(p,i+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=i;
    syntax_at(p,index,message);
}

static void issue(Parser *p,int spec,Str message,size_t i) {
    if (spec) spec_error(p,message,i);
    else measure_issue(p,message,i);
}

static V *fault_name(Parser *p,const char *label,const char *const reserved[],int layer,int spec) {
    Parser v;
    size_t i=field_peek(p,&v);
    if (!part(&v,i) || (v.t[i].tag==T_STR && !spelling(&v,i).size) ||
        field_definition(&v,i) || measure_key(&v,i,reserved) ||
        (v.t[i].tag==T_ID && !at(&v,i+1,":") && !at(&v,i+1,"::") &&
         (field_starts_statement(&v,i) || next_field_infix(p,reserved))))
        issue(p,spec,join(p->d,lit("Expected "),lit(label)),i);
    size_t end=name_end(&v,i);
    claim_token(p,&v,end-1);
    p->i=i;
    Str text=name(p,!layer);
    Span span=range(p,i,p->i);
    int quoted=p->t[i].tag==T_STR;
    V *n=node(p->d,layer ? N_LayerRef : quoted ? N_StringLiteral : N_TraceName,span);
    V *value=layer ? spelled_str(p->d,text,pack(p,i,p->i,0,0,0),span,quoted) : strv(p->d,text);
    field(n,quoted && !layer ? "value" : "name",value);
    return n;
}

static V *punctuation(Parser *p,const char *symbol,int spec) {
    Parser v;
    size_t i=field_peek(p,&v);
    if (!at(&v,i,symbol))
        issue(p,spec,join(p->d,join(p->d,lit("Expected '"),lit(symbol)),lit("' in fault definition")),i);
    if (*symbol==';' && i==p->i && p->t[i-1].b.byte==p->t[i].a.byte)
        spec_error(p,lit("Separate the fault terminator from the last field"),i);
    claim_token(p,&v,i);
    p->i=i+1;
    return operation_clause(p,i,p->i);
}

static void require_word(Parser *p,const char *word,int spec,const char *owner) {
    if (!field_take(p,word)) {
        Parser v;
        size_t i=field_peek(p,&v);
        Str prefix=owner ? join(p->d,lit(owner),lit(" requires ")) : lit("Expected ");
        issue(p,spec,join(p->d,prefix,lit(word)),i);
    }
}

static V *exclude(Parser *p,size_t i,int spec,const char *const reserved[]) {
    V *args=list(p->d);
    require_word(p,"EXCLUDE",spec,"Fault exclusion");
    require_word(p,"FAULTS",spec,"Fault exclusion");
    require_word(p,"BETWEEN",spec,"Fault exclusion");
    add(p->d,args,fault_name(p,"an exclusion layer",reserved,1,spec));
    add(p->d,args,punctuation(p,"&",spec));
    add(p->d,args,fault_name(p,"an exclusion layer",reserved,1,spec));
    return measure_option(p,EXCLUSION,args,i);
}

static V *clause(Parser *p,size_t start,V *args,const char *a,const char *b,const char *c) {
    Doc *d=p->d;
    V *n=node(d,N_DfmClause,range(p,start,p->i)),*keys=array_field(d,n,"keywords");
    if (a) add(d,keys,strv(d,lit(a)));
    if (b) add(d,keys,strv(d,lit(b)));
    if (c) add(d,keys,strv(d,lit(c)));
    field(n,"arguments",args);
    return n;
}

static V *entry(Parser *p,int primitive) {
    Doc *d=p->d;
    size_t start=nonl(p,p->i),i;
    V *args=list(d);
    add(d,args,fault_name(p,"a fault name",markers,0,1));
    if (primitive) {
        add(d,args,fault_name(p,"a fault input layer",fields,1,1));
        int mode;
        while (!(mode=measure_key(p,i=nonl(p,p->i),modes)))
            add(d,args,fault_name(p,"an input layer, SHORT or OPEN",fields,1,1));
        p->i=i+1;
        if (mode==2 && svrf_count(args)>2) spec_error(p,lit("OPEN takes one input layer"),i);
        add(d,args,measure_option(p,modes[mode-1],list(d),i));
        while (mode==1 && at(p,i=nonl(p,p->i),"EXCLUDE") && !field_definition(p,i))
            add(d,args,exclude(p,i,1,fields));
    } else {
        V *other=list(d);
        add(d,args,fault_name(p,"a primitive fault",references,0,1));
        i=nonl(p,p->i);
        require_word(p,"EXCLUDING",1,"Complex fault");
        add(d,other,fault_name(p,"a primitive fault",references,0,1));
        add(d,args,measure_option(p,"EXCLUDING",other,i));
    }
    add(d,args,punctuation(p,";",1));
    return clause(p,start,args,NULL,NULL,NULL);
}

static void section(Parser *p,V *body,int primitive) {
    Doc *d=p->d;
    const char *kind=primitive ? "PRIMITIVE" : "COMPLEX";
    size_t i=nonl(p,p->i);
    require_word(p,kind,1,NULL);
    require_word(p,"FAULTS",1,NULL);
    add(d,body,clause(p,i,list(d),kind,"FAULTS",NULL));
    do {
        add(d,body,entry(p,primitive));
        i=nonl(p,p->i);
    } while (!at(p,i,"END"));
    require_word(p,"END",1,NULL);
    require_word(p,kind,1,NULL);
    require_word(p,"FAULTS",1,NULL);
    add(d,body,clause(p,i,list(d),"END",kind,"FAULTS"));
}

void parse_dfm_random(Parser *p,V *n,int kind,const char *command) {
    Doc *d=p->d;
    (void)kind;
    field(n,"kind",strv(d,lit("RANDOM")));
    field(n,"variant",strv(d,lit("SPOT FAULT")));
    size_t i=nonl(p,p->i);
    V *label=fault_name(p,"a random spot fault specification name",markers,0,1);
    Str id=svrf_text(get(label,is_node(label,N_StringLiteral) ? "value" : "name"));
    field(n,"name",spelled_str(d,id,pack(p,i,p->i,0,0,0),range(p,i,p->i),p->t[i].tag==T_STR));
    array_field(d,n,"arguments");
    V *body=array_field(d,n,"body");
    section(p,body,1);
    i=nonl(p,p->i);
    if (measure_key(p,i,markers)==2 && !infix_line(p,i)) {
        section(p,body,0);
        i=nonl(p,p->i);
    }
    int next=measure_key(p,i,markers);
    if ((next==1 || next==2) && !infix_line(p,i)) spec_error(p,lit("Repeated random spot fault section"),i);
    measure_no_extra_field(p,command);
}

enum { CAF_SHORT=1, CAF_OPEN, CAF_SPEC, CAF_EXCLUDING, CAF_R, CAF_D, CAF_INSIDE, CAF_EXCLUDE,
       CAF_POLYGONAL, CAF_HIERARCHICAL, CAF_METRIC, CAF_WINDOW, CAF_NUMWIN, CAF_PORTS, CAF_GROUPED,
       CAF_RESULT, CAF_COUNT };
static const char *const caf_fields[]={"SHORT","OPEN","SPEC","EXCLUDING","R","D","INSIDE","EXCLUDE",
    "POLYGONAL","HIERARCHICAL","METRIC","WINDOW","NUMWIN","PORTSLAYER","GROUPED","RESULT",NULL};

static void caf_values(Parser *p,V *args,const char *owner,const char *label,int layer,size_t limit) {
    int flags=MEASURE_KEEP_NEXT | (layer ? 0 : MEASURE_NUMERIC);
    while (!limit || svrf_count(args)<limit) {
        if (svrf_count(args) && next_field_infix(p,caf_fields)) break;
        V *value=measure_arg(p,caf_fields,layer ? LAYER : SCALAR,layer ? 50 : 35,flags,owner,
                             svrf_count(args) ? NULL : label);
        if (!value) break;
        add(p->d,args,value);
    }
}

static int choice(Parser *p,const char *const options[],const char *message) {
    Parser v;
    size_t i=field_peek(p,&v);
    int k=measure_key(&v,i,options);
    if (!k) measure_issue(p,lit(message),i);
    claim_token(p,&v,i);
    p->i=i+1;
    return k;
}

static const char *caf_option(Parser *p,int k,V *args) {
    static const char *const metrics[]={"SQUARE","OCTAGONAL",NULL};
    static const char *const results[]={"CELLS","NETS",NULL};
    const char *key=caf_fields[k-1];
    Parser v;
    if (k==CAF_INSIDE) {
        measure_require(p,"OF",key);
        /* EXTENT may have been provisionally split as a new operation. */
        operation_lookahead(p,&v);
        size_t i=nonl(&v,p->i);
        if (at(&v,i,"EXTENT") && !field_definition(&v,i)) claim_token(p,&v,i);
        if (field_take(p,"LAYER")) {
            caf_values(p,args,"INSIDE OF LAYER","an extent layer",1,0);
            return "INSIDE OF LAYER";
        }
        if (field_take(p,"EXTENT")) return "INSIDE OF EXTENT";
        measure_window_coords(p,args,caf_fields);
        return "INSIDE OF";
    }
    if (k==CAF_METRIC)
        return choice(p,metrics,"METRIC requires OCTAGONAL or SQUARE")==1 ? "METRIC SQUARE" : "METRIC OCTAGONAL";
    if (k==CAF_RESULT) {
        int cells=choice(p,results,"RESULT requires CELLS or NETS")==1;
        measure_next_infix(p,cells ? "RESULT CELLS" : "RESULT NETS","a result list name");
        size_t i=field_peek(p,&v);
        V *id=measure_key(&v,i,caf_fields) ? NULL : field_literal(p,cells ? "WITHOUT" : NULL,0);
        int named=id && svrf_text(id).size;
        if (named) {
            V *label=node(p->d,N_StringLiteral,range(p,i,p->i));
            field(label,"value",strv(p->d,svrf_text(id)));
            add(p->d,args,label);
        }
        size_t tail=field_peek(p,&v);
        if (cells && !measure_next_infix(p,"RESULT CELLS",NULL) && field_take(p,"WITHOUT")) {
            measure_require(p,"TOPCELL","WITHOUT");
            add(p->d,args,measure_option(p,"WITHOUT TOPCELL",list(p->d),tail));
        }
        if (!named) measure_issue(p,lit("Expected a result list name"),i);
        return cells ? "RESULT CELLS" : "RESULT NETS";
    }
    if (k==CAF_R || k==CAF_D || k==CAF_WINDOW || k==CAF_NUMWIN)
        caf_values(p,args,key,"a numeric value",0,k==CAF_R ? 0 : k==CAF_D ? 1 : 2);
    if (k==CAF_PORTS) {
        caf_values(p,args,key,"a port layer",1,1);
        size_t i=field_peek(p,&v);
        /* A wrapped GROUPED BY is a port qualifier, not a BY expression. */
        if (measure_key(&v,i,caf_fields)==CAF_GROUPED &&
            (at(&v,nonl(&v,i+1),"BY") || !measure_next_infix(p,key,NULL))) {
            claim_token(p,&v,i);
            p->i=i+1;
            measure_require(p,"BY","GROUPED");
            V *group=list(p->d);
            caf_values(p,group,"GROUPED BY","a group layer",1,1);
            add(p->d,args,measure_option(p,"GROUPED BY",group,i));
        }
    }
    return key;
}

void dfm_caf(Parser *p,V *op) {
    static const char *const radius[]={"R",NULL};
    Doc *d=p->d;
    V *mods=get(op,"modifiers");
    int mode,seen[CAF_COUNT]={0},nets=0,octagonal=0;
    Parser v;
    size_t i=field_peek(p,&v);
    if (measure_key(&v,i,caf_fields)==CAF_SPEC) {
        mode=CAF_SPEC;
        claim_token(p,&v,i);
        p->i=i+1;
        V *names=list(d);
        add(d,names,fault_name(p,"a specification name",radius,0,0));
        add(d,names,fault_name(p,"a fault name",radius,0,0));
        add(d,mods,clause(p,i,names,"SPEC",NULL,NULL));
    } else {
        caf_values(p,get(op,"operands"),"DFM CAF","an input layer",1,0);
        i=field_peek(p,&v);
        mode=choice(p,modes,"DFM CAF requires OPEN or SHORT");
        const char *key=modes[mode-1];
        if (field_take(p,"EXCLUDING")) {
            measure_require(p,mode==CAF_SHORT ? "OPEN" : "SHORT","EXCLUDING");
            key=mode==CAF_SHORT ? "SHORT EXCLUDING OPEN" : "OPEN EXCLUDING SHORT";
            mode=CAF_EXCLUDING;
        }
        add(d,mods,measure_option(p,key,list(d),i));
    }
    for (;;) {
        operation_lookahead(p,&v);
        i=nonl(&v,p->i);
        int k=measure_key(&v,i,caf_fields);
        if (!k || (!seen[CAF_R] && k!=CAF_R) || (i!=p->i && infix_line(&v,i))) break;
        size_t end=i;
        if ((k==CAF_INSIDE && !at(&v,nonl(&v,i+1),"OF")) || (k==CAF_EXCLUDE && manual_at(&v,i,&end))) break;
        if (k<=CAF_EXCLUDING || k==CAF_GROUPED)
            measure_issue(p,lit("Repeated or misplaced DFM CAF option"),i);
        claim_token(p,&v,i);
        V *option;
        if (k==CAF_EXCLUDE) option=exclude(p,i,0,caf_fields);
        else {
            p->i=i+1;
            V *args=list(d);
            const char *name=caf_option(p,k,args);
            if (k==CAF_RESULT) nets=!strcmp(name,"RESULT NETS");
            if (k==CAF_METRIC) octagonal=!strcmp(name,"METRIC OCTAGONAL");
            option=measure_option(p,name,args,i);
        }
        /* Keep wrapped arguments with the option that caused the conflict. */
        if (seen[k] && k!=CAF_PORTS && k!=CAF_EXCLUDE)
            measure_issue(p,lit("Repeated or misplaced DFM CAF option"),i);
        if (((k==CAF_EXCLUDE || k==CAF_POLYGONAL) && mode!=CAF_SHORT) || (k==CAF_PORTS && mode!=CAF_OPEN))
            measure_issue(p,lit("Invalid DFM CAF option for this failure mode"),i);
        seen[k]=1;
        if (seen[CAF_WINDOW] && seen[CAF_NUMWIN])
            measure_issue(p,lit("DFM CAF WINDOW and NUMWIN are mutually exclusive"),i);
        if (nets && (mode==CAF_EXCLUDING || seen[CAF_WINDOW] || seen[CAF_NUMWIN] || seen[CAF_HIERARCHICAL]))
            measure_issue(p,lit("Incompatible DFM CAF RESULT NETS option"),i);
        if (octagonal && seen[CAF_EXCLUDE])
            measure_issue(p,lit("DFM CAF fault exclusions require the square metric"),i);
        add(d,mods,option);
    }
    if (!seen[CAF_R]) measure_issue(p,lit("DFM CAF requires R and a defect radius"),i);
    measure_resume(p);
    measure_no_extra_field(p,"DFM CAF");
}

typedef struct { Str name; int primitive; } Fault;

static Str key(Doc *d,V *item) {
    return upper(d,svrf_text(get(item,is_node(item,N_StringLiteral) ? "value" : "name")));
}

static Fault *slot(Fault *table,size_t capacity,Str id) {
    size_t i=(size_t)(str_hash(id)%capacity);
    while (table[i].name.size && !equal(table[i].name,id)) i=(i+1)%capacity;
    return &table[i];
}

#define fault_error(site,code,message) diagnostic(d,"semantic.dfm_random." code,lit(message),SVRF_ERROR,svrf_value_span(site))

void validate_dfm_random(Doc *d,V *n,int kind) {
    V *body=get(n,"body");
    size_t capacity=doubled(d,svrf_count(body),sizeof(Fault));
    Fault *table=alloc_array(d,capacity,sizeof(*table));
    memset(table,0,capacity*sizeof(*table));
    (void)kind;
    for (size_t i=0;i<svrf_count(body);i++) {
        V *args=get(ITEM(body,i),"arguments");
        if (!svrf_count(args)) continue;
        V *label=ITEM(args,0),*first=ITEM(args,1);
        Str id=key(d,label);
        Fault *entry=slot(table,capacity,id);
        if (entry->name.size) fault_error(label,"duplicate","Duplicate fault name");
        entry->name=id;
        if (!is_node(first,N_LayerRef)) {
            V *refs[]={first,ITEM(get(ITEM(args,2),"arguments"),0)};
            for (size_t j=0;j<2;j++) {
                if (!slot(table,capacity,key(d,refs[j]))->primitive)
                    fault_error(refs[j],"primitive","Unknown primitive fault");
            }
            continue;
        }
        entry->primitive=1;
        size_t end=1;
        while (is_node(ITEM(args,end),N_LayerRef)) end++;
        for (size_t j=end+1;j+1<svrf_count(args);j++) {
            V *pair=get(ITEM(args,j),"arguments");
            for (size_t k=0;k<3;k+=2) {
                V *layer=ITEM(pair,k);
                Str name=key(d,layer);
                size_t a=1;
                while (a<end && !equal(key(d,ITEM(args,a)),name)) a++;
                if (a==end) fault_error(layer,"exclusion","Exclusion requires a SHORT input layer");
            }
        }
    }
}
