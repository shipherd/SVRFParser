#include "measurement_fields.h"

static const char *const modes[]={"PARALLEL","SERIES","SPLIT",NULL};
static const char *const options[]={"YES","NO","CELL","SEMI","SAME","WITHIN","MIX","SP",NULL};
static const char *const tails[]={"ALSO","ORDER","TOLERANCE","TYPES","ALSO"};
static const char *const split_names[]={"SEMI ALSO","SAME ORDER","WITHIN TOLERANCE","MIX TYPES","SP ALSO"};
static const char *const switches[]={"YES","NO",NULL};
static const char *const device_stop[]={"YES","NO","PARALLEL","SERIES","SPLIT",NULL};
static const char *const pin_stop[]={"YES","NO","CELL",NULL};
static const char *const strings[]={"STRING","STR",NULL};

int is_lvs_reduce(const V *n) {
    const V *k=svrf_field(n,"keywords");
    return equals(svrf_text(svrf_at(k,0)),"LVS") && equals(svrf_text(svrf_at(k,1)),"REDUCE") &&
           !equals(svrf_text(svrf_at(k,2)),"SEMI");
}
static Str name_text(V *v) {
    return svrf_text(get(v,is_node(v,N_StringLiteral) ? "value" : "name"));
}
static V *identifier(Parser *p,const char *label,const char *const reserved[],int inside) {
    size_t i=nonl(p,p->i);
    Doc *d=p->d;
    int id=i<p->limit && p->t[i].tag==T_ID;
    if (i>=p->limit || !(id || p->t[i].tag==T_STR) || (!id && !spelling(p,i).size) ||
        (id && !inside && (field_definition(p,i) || (i!=p->i && field_starts_statement(p,i)))) ||
        (reserved && measure_key(p,i,reserved)))
        measure_issue(p,join(d,join(d,lit("Expected "),lit(label)),lit(" in LVS REDUCE")),i);
    p->i=i+1;
    V *n=node(d,id ? N_TraceName : N_StringLiteral,range(p,i,p->i));
    field(n,id ? "name" : "value",strv(d,id ? raw(p,i) : spelling(p,i)));
    return n;
}
static V *parameter(Parser *p,int inside) {
    if (!field_take(p,"(")) return NULL;
    V *value=identifier(p,"a parameter",NULL,inside);
    if (!field_take(p,")")) measure_issue(p,lit("Expected ')' in LVS REDUCE"),nonl(p,p->i));
    return value;
}
static const char *control(Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_ID || at(p,nonl(p,i+1),"=")) return NULL;
    if (at(p,i,"TOLERANCE")) return "TOLERANCE";
    if (at(p,i,"VALUE")) return "VALUE";
    if (at(p,i,"EFFECTIVE") || at(p,i,"EFF")) return "EFFECTIVE";
    if (at(p,i,"DEBUG")) return "DEBUG";
    if (at(p,i,"WARN")) return "WARN";
    return NULL;
}
static V *number_field(Parser *p,const char *kind) {
    size_t i=nonl(p,p->i),j=at(p,i,"-") || at(p,i,"+") ? nonl(p,i+1) : i;
    Doc *d=p->d;
    if (j>=p->limit || p->t[j].tag!=T_NUM)
        measure_issue(p,join(d,join(d,lit("Expected a numeric "),lit(kind)),lit(" in LVS REDUCE")),i);
    p->i=j+1;
    V *n=node(d,N_NumberLiteral,range(p,i,p->i));
    field(n,"value",numv(d,at(p,i,"-") ? join(d,lit("-"),raw(p,j)) : raw(p,j)));
    return n;
}
static void checks(Parser *p,V *fields,const char *kind) {
    Doc *d=p->d;
    int comparison=!strcmp(kind,"VALUE");
    for (;;) {
        size_t i=nonl(p,p->i);
        if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || control(p,i) ||
            (!comparison && at(p,nonl(p,i+1),"="))) break;
        V *prop=identifier(p,"a property",NULL,1),*param=parameter(p,1),*op=NULL,*value=NULL;
        if (comparison) {
            size_t j=nonl(p,p->i);
            if (!(at(p,j,"<") || at(p,j,"<=") || at(p,j,"==") || at(p,j,"=") ||
                  at(p,j,"!=") || at(p,j,">=") || at(p,j,">")))
                measure_issue(p,lit("Expected a comparison in LVS REDUCE VALUE"),j);
            op=strv(d,raw(p,j)); p->i=j+1;
        }
        if (strcmp(kind,"TOLERANCE STRING")) value=number_field(p,kind);
        V *n=node(d,N_ReductionCheck,range(p,i,p->i));
        field(n,"property_name",prop); field(n,"parameter",param); field(n,"operator",op); field(n,"value",value);
        add(d,fields,n);
    }
    if (!svrf_count(fields))
        measure_issue(p,join(d,lit("Expected a property after "),lit(kind)),nonl(p,p->i));
}
static V *reduction_program(Parser *p,size_t opening,size_t close) {
    Doc *d=p->d;
    V *n=node(d,N_PropertyBlock,range(p,opening,close+1));
    V *props=array_field(d,n,"properties"),*controls=array_field(d,n,"controls");
    p->i=opening+1;
    size_t i;
    while ((i=nonl(p,p->i))<close) {
        const char *kind=control(p,i);
        if (!kind) break;
        if (!strcmp(kind,"DEBUG")) {
            p->i=i; add(d,controls,device_debug(p,1)); continue;
        }
        p->i=i+1;
        int effective=!strcmp(kind,"EFFECTIVE");
        size_t j=nonl(p,p->i);
        if ((effective || !strcmp(kind,"TOLERANCE")) && measure_key(p,j,strings)) {
            p->i=j+1; kind=effective ? "EFFECTIVE STRING" : "TOLERANCE STRING";
        }
        V *fields=list(d);
        if (effective) {
            for (;;) {
                j=nonl(p,p->i);
                if (control(p,j) || field_definition(p,j))
                    measure_issue(p,lit("Expected an EFFECTIVE property name"),j);
                V *prop=identifier(p,"an EFFECTIVE property name",NULL,1);
                add(d,fields,prop); add(d,props,strv(d,upper(d,name_text(prop))));
                if (!field_take(p,",")) break;
            }
        } else if (strcmp(kind,"WARN")) checks(p,fields,kind);
        add(d,controls,measure_option(p,kind,fields,i));
    }
    if (i<close && svrf_count(props)) {
        p->i=i;
        field(n,"body",sequence(p,PROPERTY,"]",1));
        if (p->i!=close) measure_issue(p,lit("Expected ']' after LVS REDUCE program"),p->i);
    } else {
        V *body=array_field(d,n,"body");
        if (i<close) add(d,body,operation_clause(p,i,close));
        else if (!svrf_count(controls)) measure_issue(p,lit("Empty LVS REDUCE program"),close);
    }
    p->i=close+1;
    return n;
}

void parse_lvs_reduce(Parser *p,V *n,const char *command) {
    Doc *d=p->d;
    V *args=get(n,"arguments");
    int generic=!strcmp(command,"LVS REDUCE"),split=!strcmp(command,"LVS REDUCE SPLIT GATES");
    size_t i;
    if (generic) {
        i=nonl(p,p->i);
        V *component=identifier(p,"a component type",device_stop,0),*model=parameter(p,0);
        V *selector=node(d,N_DeviceSelector,range(p,i,p->i));
        field(selector,"component_type",component); field(selector,"component_subtype",model); add(d,args,selector);
        i=nonl(p,p->i);
        int mode=measure_key(p,i,modes);
        if (!mode) measure_issue(p,lit("Expected PARALLEL, SERIES or SPLIT GATES in LVS REDUCE"),i);
        p->i=i+1;
        V *pins=list(d);
        if (mode==2) for (int j=0;j<2;j++) add(d,pins,identifier(p,"a series pin",pin_stop,0));
        if (mode==3) measure_require(p,"GATES","SPLIT");
        add(d,args,measure_option(p,mode==3 ? "SPLIT GATES" : modes[mode-1],pins,i));
    }
    i=nonl(p,p->i);
    int flag=measure_key(p,i,switches);
    if (flag) {
        p->i=i+1;
        add(d,args,measure_option(p,switches[flag-1],list(d),i));
    } else if (!generic) measure_issue(p,lit("Expected YES or NO in LVS REDUCE"),i);
    for (;;) {
        i=nonl(p,p->i);
        int key=measure_key(p,i,options);
        if (!key) break;
        p->i=i+1;
        const char *kind=NULL;
        V *fields=list(d);
        if (key==3 && generic) {
            measure_require(p,"LIST","CELL");
            kind="CELL LIST";
            add(d,fields,identifier(p,"a cell list",switches,0));
        } else if (split && key>=4) {
            measure_require(p,tails[key-4],options[key-1]);
            kind=split_names[key-4];
        } else measure_issue(p,lit("Unexpected option in LVS REDUCE"),i);
        add(d,args,measure_option(p,kind,fields,i));
    }
    if (at(p,i,"[")) {
        size_t close=closing_bracket(p,i);
        if (close>=p->limit) measure_issue(p,lit("Unclosed LVS REDUCE program"),i);
        /* A malformed control owns the whole bracket, including inner assignments. */
        Parser view=*p;
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=p->i=close+1;
        field(n,"property_block",reduction_program(&view,i,close));
        p->window=view.window;
        p->recovery_stop=view.recovery_stop;
        add(d,args,strv(d,verbatim_source(d,range(p,i,p->i))));
        size_t j=nonl(p,p->i);
        if (at(p,j,"[")) measure_issue(p,lit("Repeated LVS REDUCE program"),j);
    }
    measure_no_extra_field(p,"LVS REDUCE");
}

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define TEXT(v,k) svrf_text(svrf_field(v,k))
#define issue(d,n,k,msg) diagnostic(d,"semantic.reduce." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static int index_of(Str s,const char *const keys[]) {
    for (int i=0;keys[i];i++) if (equals(s,keys[i])) return i;
    return -1;
}

static void check_pins(Doc *d,V *device,V *pins) {
    static const char *const mos[]={"M","MN","MP","ME","MD","LDD","LDDN","LDDP","LDDE","LDDD",NULL};
    static const char *const sd[]={"S","SOURCE","D","DRAIN",NULL};
    static const char *const ce[]={"C","COLLECTOR","E","EMITTER",NULL};
    static const char *const pn[]={"P","POS","N","NEG",NULL};
    Str type=upper(d,name_text(get(device,"component_type"))),names[2];
    const char *const *aliases=index_of(type,mos)>=0 ? sd : equals(type,"Q") ? ce :
        (equals(type,"R") || equals(type,"C") || equals(type,"D")) ? pn : NULL;
    for (size_t i=0;i<2;i++) {
        V *pin=ITEM(pins,i);
        names[i]=upper(d,name_text(pin));
        if (aliases) {
            int k=index_of(names[i],aliases);
            if (k<0) issue(d,pin,"pin","Invalid built-in series pin");
            else names[i]=lit(aliases[k & ~1]);
        }
    }
    if (equal(names[0],names[1]))
        issue(d,ITEM(pins,1),"duplicate_pin","Series reduction requires distinct pins");
}

typedef struct PropertyEntry {
    Str name,parameter;
    struct PropertyEntry *next;
    V *output;
    int tests,assigned;
} PropertyEntry;

typedef struct {
    Doc *d;
    PropertyEntry **bins,*entries;
    size_t slots,count;
    int dynamic;
} Reduction;

static PropertyEntry *property_entry(Reduction *r,Str name,Str parameter,int create) {
    size_t slot=(str_hash(name)^str_hash(parameter))%r->slots;
    for (PropertyEntry *e=r->bins[slot];e;e=e->next)
        if (equal(e->name,name) && equal(e->parameter,parameter)) return e;
    if (!create) return NULL;
    PropertyEntry *e=&r->entries[r->count++];
    *e=(PropertyEntry){name,parameter,r->bins[slot],NULL,0,0};
    r->bins[slot]=e;
    return e;
}

static int starts_with(Str name,const char *prefix) {
    size_t n=strlen(prefix);
    return name.size>=n && !memcmp(name.data,prefix,n);
}

static svrf_visit check_computation(void *context,const V *n) {
    Reduction *r=context;
    if (is_node(n,N_LayerAssignment)) {
        PropertyEntry *e=property_entry(r,upper(r->d,TEXT(n,"name")),lit(""),0);
        if (e) e->assigned=1;
    } else if (is_node(n,N_FuncCall)) {
        static const char *const vectors[]={"MIN","MAX","PROD","SUM","EQUAL",NULL};
        Str f=upper(r->d,TEXT(n,"name"));
        size_t arity=svrf_count(svrf_field(n,"args"));
        if (starts_with(f,"TVF_NUMERIC_FUNCTION::") || starts_with(f,"TVF_STRING_FUNCTION::"))
            r->dynamic=1;
        else if ((index_of(f,vectors)>=0 && arity!=1) || (equals(f,"COUNT") && arity))
            issue(r->d,n,"function_arity","Incorrect number of reduction function arguments");
    } else if (is_node(n,N_MacroCall) || is_node(n,N_Include)) r->dynamic=1;
    return SVRF_VISIT_CHILDREN;
}

static void validate_program(Doc *d,V *block) {
    static const char *const kinds[]={"TOLERANCE","TOLERANCE STRING","VALUE","EFFECTIVE","EFFECTIVE STRING","DEBUG","WARN",NULL};
    static const int stages[]={0,0,1,2,2,3,4};
    V *controls=get(block,"controls"),*body=get(block,"body");
    Reduction r={0};
    r.d=d;
    r.slots=1;
    for (size_t i=0;i<svrf_count(controls);i++)
        r.slots+=svrf_count(get(ITEM(controls,i),"arguments"));
    r.bins=alloc_array(d,r.slots,sizeof(*r.bins));
    memset(r.bins,0,r.slots*sizeof(*r.bins));
    r.entries=alloc_array(d,r.slots,sizeof(*r.entries));
    PropertyEntry **outputs=alloc_array(d,r.slots,sizeof(*outputs));
    size_t noutputs=0;
    int seen=0,stage=0;
    for (size_t i=0;i<svrf_count(controls);i++) {
        V *ctrl=ITEM(controls,i);
        int k=is_node(ctrl,N_DeviceDebug) ? 5 : index_of(TEXT(ctrl,"kind"),kinds);
        if (k<0) continue;
        if (seen & (1<<k)) issue(d,ctrl,"repeated","Repeated reduction control");
        else if (stages[k]<stage || (stages[k]>=3 && !noutputs))
            issue(d,ctrl,"order","Misplaced reduction control");
        seen|=1<<k;
        if (stage<stages[k]) stage=stages[k];
        if (stages[k]>=3) continue;
        V *fields=get(ctrl,"arguments");
        for (size_t j=0;j<svrf_count(fields);j++) {
            V *f=ITEM(fields,j);
            if (is_node(f,N_ReductionCheck)) {
                V *param=get(f,"parameter"),*value=get(f,"value");
                Str name=upper(d,name_text(get(f,"property_name")));
                PropertyEntry *e=property_entry(&r,name,param ? upper(d,name_text(param)) : lit(""),1);
                int test=stages[k] ? 2 : 1;
                if (e->tests & test) issue(d,f,"duplicate_test","Repeated reduction property test");
                e->tests|=test;
                double x;
                if (!k && numeric(d,value,&x) && x<0)
                    issue(d,value,"tolerance","A reduction tolerance cannot be negative");
            } else {
                PropertyEntry *e=property_entry(&r,upper(d,name_text(f)),lit(""),1);
                if (e->output) issue(d,f,"duplicate_property","Repeated effective property");
                else {
                    e->output=f;
                    outputs[noutputs++]=e;
                }
            }
        }
    }
    for (size_t i=0;i<svrf_count(body);i++) {
        V *statement=ITEM(body,i);
        if (is_node(statement,N_OperationClause))
            issue(d,statement,"program","Expected an EFFECTIVE declaration before property computations");
        if (svrf_walk(statement,check_computation,&r)==SVRF_NO_MEMORY) longjmp(d->failure,SVRF_NO_MEMORY);
    }
    if (!r.dynamic) for (size_t i=0;i<noutputs;i++) {
        PropertyEntry *e=outputs[i];
        if (!e->assigned) issue(d,e->output,"unassigned","Effective property is never assigned");
    }
}

void validate_lvs_reduce(Doc *d,V *n) {
    enum { OFF, SPLIT_GATES, SERIES, CELL_LIST };
    static const char *const keys[]={"NO","SPLIT GATES","SERIES","CELL LIST","SEMI ALSO","SAME ORDER",
                                     "WITHIN TOLERANCE","MIX TYPES","SP ALSO",NULL};
    V *args=get(n,"arguments"),*block=get(n,"property_block");
    int seen=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (!is_node(arg,N_GeometryOption)) continue;
        int k=index_of(TEXT(arg,"kind"),keys);
        if (k<0) continue;
        if (seen & (1<<k)) issue(d,arg,"repeated","Repeated reduction option");
        if (k==SERIES) check_pins(d,ITEM(args,0),get(arg,"arguments"));
        if (k==CELL_LIST && (seen & (1<<SPLIT_GATES))) issue(d,arg,"cell_scope","SPLIT GATES cannot be restricted to a cell list");
        if (seen & (1<<OFF)) issue(d,arg,"disabled","NO excludes reduction options and programs");
        seen|=1<<k;
    }
    if (block) {
        if (seen & (1<<OFF)) issue(d,block,"disabled","NO excludes reduction options and programs");
        else validate_program(d,block);
    }
}
