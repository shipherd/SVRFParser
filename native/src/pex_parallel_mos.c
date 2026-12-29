#include "layer_fields.h"
#include "typed_directives.h"

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define TEXT(v,k) svrf_text(svrf_field(v,k))
#define issue(d,n,k,msg) diagnostic(d,"semantic.pex.parallel_mos." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

enum { K_ALL=1, K_YES, K_NO, K_SAMEWL, K_R };
static const char *const keys[]={"ALL","YES","NO","SAMEWL","R",NULL};
static const char *const controls[]={"EFF","EFFECTIVE","DEBUG","WARN",NULL};
static const char *const strings[]={"STR","STRING",NULL};
static const char resistance[]="R requires a numeric resistance threshold";

int pex_parallel_mos_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"REDUCE") &&
           equals(svrf_text(svrf_at(words,2)),"PARALLEL") && equals(svrf_text(svrf_at(words,3)),"MOS");
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || layer_field_boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Str id=TEXT(n,"name");
        Span span=svrf_node_span(n);
        if (memchr(id.data,':',id.size))
            field((V *)n,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *threshold(Parser *p,size_t i) {
    if (part(p,i)) {
        size_t j=layer_field_end(p,i);
        if (at(p,j,":") || at(p,j,"::")) layer_field_issue(p,j,"Incomplete qualified name");
    }
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) layer_field_issue(p,i,resistance);
    size_t first=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (first<p->limit && p->t[first].tag==T_NUM && end==first+1)
        return layer_field_signed(p,i,resistance);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j)) layer_field_issue(p,i,resistance);
    }
    V *v=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,"R","a numeric resistance threshold");
    if (quoted && svrf_walk(v,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return v;
}

static void require_space(Parser *p,size_t i) {
    if (i<p->limit && p->t[i-1].tag!=T_NL && p->t[i-1].b.byte==p->t[i].a.byte)
        layer_field_issue(p,i,"Separate PEX REDUCE PARALLEL MOS fields with whitespace");
}

static V *option(Parser *p,size_t i,int key) {
    require_space(p,i);
    p->i=i+1;
    V *values=list(p->d);
    if (key==K_R) {
        size_t j=nonl(p,p->i);
        require_space(p,j);
        add(p->d,values,threshold(p,j));
    }
    return measure_option(p,keys[key-1],values,i);
}

static V *declaration(Parser *p,V *props,size_t start) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    int string=measure_key(p,i,strings);
    if (string) p->i=i+1;
    V *names=list(d);
    for (;;) {
        i=nonl(p,p->i);
        int id=i<p->limit && p->t[i].tag==T_ID;
        Str value=id ? raw(p,i) : i<p->limit && p->t[i].tag==T_STR ? spelling(p,i) : lit("");
        if (!value.size || field_definition(p,i) ||
            (id && (measure_key(p,i,controls) || at(p,i,"IF") || at(p,i,"ELSE"))) ||
            (!id && (!closed_quoted_field(raw(p,i)) || memchr(value.data,'(',value.size) ||
                     memchr(value.data,')',value.size))) ||
            at(p,i+1,"(") || at(p,i+1,":") || at(p,i+1,"::"))
            measure_issue(p,lit("Expected a simple EFFECTIVE property name"),i);
        p->i=i+1;
        add(d,names,measure_item(p,id ? N_TraceName : N_StringLiteral,id ? "name" : "value",strv(d,value),i));
        add(d,props,strv(d,upper(d,value)));
        if (!field_take(p,",")) break;
    }
    return measure_option(p,string ? "EFFECTIVE STRING" : "EFFECTIVE",names,start);
}

static V *instance_number(Parser *p) {
    size_t i=nonl(p,p->i);
    Str digits=i<p->limit && p->t[i].tag==T_NUM ? layer_digits(raw(p,i)) : lit("");
    if (!digits.size) measure_issue(p,lit("Expected a nonnegative DEBUG instance number"),i);
    p->i=i+1;
    return measure_item(p,N_NumberLiteral,"value",numv(p->d,digits),i);
}

static V *debug_ranges(Parser *p,size_t start) {
    Doc *d=p->d;
    V *ranges=list(d);
    for (;;) {
        V *low=instance_number(p),*high=NULL;
        if (field_take(p,"-")) {
            high=instance_number(p);
            Str x=TEXT(low,"value"),y=TEXT(high,"value");
            if (x.size>y.size || (x.size==y.size && memcmp(x.data,y.data,x.size)>=0))
                measure_issue(p,lit("DEBUG instance ranges must increase"),p->i-1);
        }
        add(d,ranges,pair(d,low,high));
        if (!field_take(p,",")) break;
        if (p->i<p->limit && p->t[p->i].tag!=T_NL && p->t[p->i-1].b.byte==p->t[p->i].a.byte)
            measure_issue(p,lit("Expected whitespace after DEBUG comma"),p->i);
    }
    return measure_item(p,N_DeviceDebug,"ranges",ranges,start);
}

static void unclosed(Parser *p,size_t opening) {
    size_t i=opening+1,depth=0;
    for (;i<p->limit;i++) {
        Tag tag=p->t[i].tag;
        if (tag==T_END || tag==T_PP || tag==T_AT || (!depth && at(p,i,"}"))) break;
        if (at(p,i,"{")) depth++;
        else if (at(p,i,"}")) depth--;
        else if ((tag==T_ID || tag==T_STR) && !measure_key(p,i,controls) && !at(p,i,"IF") && !at(p,i,"ELSE")) {
            size_t j=nonl(p,i+1);
            if (at(p,j,"=")) {
                size_t rhs=nonl(p,j+1);
                if (rhs==j+1 && rhs<p->limit && p->t[rhs].tag==T_ID && field_starts_statement(p,rhs) &&
                    !at(p,rhs+1,"(")) break;
            } else if (!at(p,j,"(") && (field_definition(p,i) || field_starts_statement(p,i))) break;
        }
    }
    p->window.claimed=p->recovery_stop=i;
    syntax_at(p,opening,lit("Unclosed MOS property program"));
}

static V *mos_program(Parser *p,size_t opening,size_t close) {
    Doc *d=p->d;
    V *block=node(d,N_PropertyBlock,range(p,opening,close+1));
    V *props=array_field(d,block,"properties"),*options=array_field(d,block,"controls");
    p->i=opening+1;
    size_t i;
    while ((i=nonl(p,p->i))<close && measure_key(p,i,controls)) {
        p->i=i+1;
        if (at(p,i,"DEBUG")) add(d,options,debug_ranges(p,i));
        else if (at(p,i,"WARN")) add(d,options,measure_option(p,"WARN",list(d),i));
        else add(d,options,declaration(p,props,i));
    }
    if (svrf_count(props)) {
        int first=1;
        for (size_t j=opening+1;j<close;j++) {
            Tag tag=p->t[j].tag;
            if (tag==T_NL || p->t[j-1].b.line<p->t[j].a.line) first=1;
            if (at(p,j,"{")) {
                size_t k=nonl(p,j+1);
                if (at(p,k,"}")) measure_issue(p,lit("Expected a nonempty conditional branch"),k);
            }
            if (tag!=T_ID && tag!=T_STR) continue;
            if (at(p,j,"IF") || at(p,j,"ELSE") || at(p,j,"EFF") || at(p,j,"EFFECTIVE") ||
                at(p,j,"DEBUG") || at(p,j,"WARN")) {
                if (!first && !(at(p,j,"IF") && at(p,j-1,"ELSE")))
                    measure_issue(p,lit("Expected a program keyword at the start of a line"),j);
                if (field_definition(p,j) && !at(p,j,"IF") && !at(p,j,"ELSE"))
                    measure_issue(p,lit("Quote reserved property names"),j);
            }
            first=0;
        }
    }
    if (i<close && svrf_count(props)) {
        p->i=i;
        field(block,"body",sequence(p,PROPERTY,"]",1));
        if (p->i!=close) measure_issue(p,lit("Expected ']' after MOS property program"),p->i);
    } else {
        V *body=array_field(d,block,"body");
        if (i<close) add(d,body,operation_clause(p,i,close));
        else if (!svrf_count(options)) measure_issue(p,lit("Empty MOS property program"),close);
    }
    p->i=close+1;
    return block;
}

void parse_pex_parallel_mos(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,keys)==K_ALL && !layer_field_boundary(p,i,1)) {
        add(d,args,option(p,i,K_ALL));
        i=nonl(p,p->i);
    } else {
        while (!measure_key(p,i,keys) && !layer_field_boundary(p,i,1)) {
            if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
                layer_field_issue(p,i,"Expected a MOS type or YES or NO");
            require_space(p,i);
            add(d,args,layer_field_operand(p,i,1));
            i=nonl(p,p->i);
        }
    }
    int flag=measure_key(p,i,keys);
    if ((flag!=K_YES && flag!=K_NO) || layer_field_boundary(p,i,1))
        layer_field_issue(p,i,"Expected YES or NO in PEX REDUCE PARALLEL MOS");
    add(d,args,option(p,i,flag));
    i=nonl(p,p->i);
    for (int key=K_SAMEWL;key<=K_R;key++) {
        if (measure_key(p,i,keys)!=key || layer_field_boundary(p,i,1)) continue;
        add(d,args,option(p,i,key));
        i=nonl(p,p->i);
    }
    if (at(p,i,"[")) {
        size_t close=closing_bracket(p,i);
        if (close>=p->limit) unclosed(p,i);
        /* Claim the bracket before parsing so failures cannot leak assignments. */
        Parser view=*p;
        p->window.claimed=p->recovery_stop=p->i=close+1;
        field(n,"property_block",mos_program(&view,i,close));
        p->recovery_stop=view.recovery_stop;
        add(d,args,strv(d,verbatim_source(d,range(p,i,p->i))));
        i=nonl(p,p->i);
    }
    if (!layer_field_boundary(p,i,0)) layer_field_issue(p,i,"Unexpected field after PEX REDUCE PARALLEL MOS");
    p->window=outer;
}

typedef struct Output {
    struct Output *next;
    Str name;
    V *site;
    int string,assigned;
} Output;

typedef enum { STMT, CONDITION, NUMBER, STRING, VECTOR } Role;
typedef struct { V *n; Role role; } Task;
typedef struct {
    Doc *d;
    Output **bins,*outputs;
    size_t slots,count;
    Task *work;
    size_t size,capacity;
    int dynamic;
} Computation;

static Output *output(Computation *c,Str name,V *site,int string) {
    Str key=upper(c->d,name);
    size_t index=str_hash(key)%c->slots;
    for (Output *o=c->bins[index];o;o=o->next)
        if (equal(o->name,key)) return o;
    if (!site) return NULL;
    Output *o=&c->outputs[c->count++];
    *o=(Output){c->bins[index],key,site,string,0};
    c->bins[index]=o;
    return o;
}

static Output *reference(Computation *c,V *n) {
    if (is_node(n,N_LayerRef)) return output(c,TEXT(n,"name"),NULL,0);
    if (is_node(n,N_StringLiteral)) return output(c,TEXT(n,"value"),NULL,0);
    return NULL;
}

static void push(Computation *c,V *n,Role role) {
    if (c->size==c->capacity) {
        c->capacity=doubled(c->d,c->capacity,sizeof(Task));
        Task *work=alloc_array(c->d,c->capacity,sizeof(Task));
        if (c->size) memcpy(work,c->work,c->size*sizeof(Task));
        c->work=work;
    }
    c->work[c->size++]=(Task){n,role};
}

static void enqueue(Computation *c,V *nodes,Role role) {
    for (size_t i=svrf_count(nodes);i;i--) push(c,ITEM(nodes,i-1),role);
}

static int tvf_type(Str name) {
    const char *numeric="TVF_NUMERIC_FUNCTION::",*string="TVF_STRING_FUNCTION::";
    if (name.size>=strlen(numeric) && !memcmp(name.data,numeric,strlen(numeric))) return 1;
    if (name.size>=strlen(string) && !memcmp(name.data,string,strlen(string))) return 2;
    return 0;
}

static void check_statement(Computation *c,V *n) {
    if (is_node(n,N_LayerAssignment)) {
        Output *o=output(c,TEXT(n,"name"),NULL,0);
        if (o) o->assigned=1;
        push(c,get(n,"expression"),o && o->string ? STRING : NUMBER);
    } else if (is_node(n,N_IfExpr)) {
        V *arms=get(n,"elseifs");
        enqueue(c,get(n,"else_body"),STMT);
        for (size_t i=svrf_count(arms);;i--) {
            V *condition=i ? ITEM(ITEM(arms,i-1),0) : get(n,"condition");
            V *body=i ? ITEM(ITEM(arms,i-1),1) : get(n,"then_body");
            if (!svrf_count(body)) issue(c->d,condition,"statement","Expected a nonempty conditional branch");
            enqueue(c,body,STMT);
            push(c,condition,CONDITION);
            if (!i) break;
        }
    } else if (is_control(n)) {
        enqueue(c,get(n,"else_body"),STMT);
        enqueue(c,get(n,"then_body"),STMT);
    } else if (is_node(n,N_MacroCall) || is_node(n,N_Include) ||
               (is_node(n,N_FuncCall) && tvf_type(upper(c->d,TEXT(n,"name"))))) c->dynamic=1;
    else if (!is_node(n,N_ErrorNode)) issue(c->d,n,"statement","Expected an assignment or conditional");
}

static void check_condition(Computation *c,V *n) {
    if (is_node(n,N_BinaryOp) && (equals(TEXT(n,"op"),"&&") || equals(TEXT(n,"op"),"||"))) {
        push(c,get(n,"right"),CONDITION);
        push(c,get(n,"left"),CONDITION);
    } else if (is_node(n,N_UnaryOp) && equals(TEXT(n,"op"),"!")) push(c,get(n,"operand"),CONDITION);
    else {
        if (is_node(n,N_ConstrainedExpr) && !svrf_count(get(n,"modifiers")) && svrf_count(get(n,"constraints"))==1) {
            V *test=ITEM(get(n,"constraints"),0);
            Str op=TEXT(test,"op");
            if (equals(op,"<") || equals(op,"<=") || equals(op,"==") || equals(op,"!=") ||
                equals(op,">=") || equals(op,">")) {
                push(c,get(test,"value"),NUMBER);
                push(c,get(n,"expr"),NUMBER);
                return;
            }
        }
        issue(c->d,n,"condition","Expected a logical comparison in IF");
    }
}

static void check_function(Computation *c,V *n,Role role) {
    Str name=upper(c->d,TEXT(n,"name"));
    int tvf=tvf_type(name);
    if (tvf) {
        if ((tvf==2)!=(role==STRING)) issue(c->d,n,"type","Incorrect TVF return type");
        return;
    }
    int equal_fn=equals(name,"EQUAL"),string_arg=equal_fn || equals(name,"MIN") || equals(name,"MAX");
    int vector=string_arg || equals(name,"PROD") || equals(name,"SUM");
    int power=equals(name,"POW"),count=equals(name,"COUNT");
    if (!vector && !power && !count && !equals(name,"ABS") && !equals(name,"EXP") &&
        !equals(name,"LOG") && !equals(name,"SQRT") && !equals(name,"TRUNC")) {
        issue(c->d,n,"function","Unknown effective property function");
        return;
    }
    V *args=get(n,"args");
    if (svrf_count(args)!=(count ? 0u : power ? 2u : 1u)) {
        issue(c->d,n,"function_arity","Incorrect number of function arguments");
        return;
    }
    Output *o=reference(c,ITEM(args,0));
    if (o && o->string && string_arg) {
        if ((!equal_fn)!=(role==STRING)) issue(c->d,n,"type","Incorrect vector function return type");
    } else if (role==STRING) issue(c->d,n,"type","Expected a string-valued function");
    else enqueue(c,args,vector ? VECTOR : NUMBER);
}

static void computations(Computation *c,V *body) {
    enqueue(c,body,STMT);
    while (c->size) {
        Task task=c->work[--c->size];
        V *n=task.n;
        Role role=task.role;
        if (role==STMT) check_statement(c,n);
        else if (role==CONDITION) check_condition(c,n);
        else if (role!=VECTOR && is_node(n,N_FuncCall)) check_function(c,n,role);
        else if (role==STRING) issue(c->d,n,"type","Expected a string-valued function");
        else if (is_node(n,N_LayerRef) || reference(c,n)) {
            Output *o=reference(c,n);
            if (role==VECTOR && !o) issue(c->d,n,"vector","Expected an input property in vector expression");
            else if (o && o->string) issue(c->d,n,"type","Expected a numeric property");
        } else if (is_node(n,N_BinaryOp) && (equals(TEXT(n,"op"),"+") || equals(TEXT(n,"op"),"-") ||
                   equals(TEXT(n,"op"),"*") || equals(TEXT(n,"op"),"/"))) {
            push(c,get(n,"right"),role);
            push(c,get(n,"left"),role);
        } else if (is_node(n,N_UnaryOp) && (equals(TEXT(n,"op"),"+") || equals(TEXT(n,"op"),"-")))
            push(c,get(n,"operand"),role);
        else if (!is_node(n,N_NumberLiteral)) {
            if (role==VECTOR) issue(c->d,n,"vector","Invalid vector expression");
            else issue(c->d,n,"expression","Expected a numeric computation");
        }
    }
    if (!c->dynamic) for (size_t i=0;i<c->count;i++)
        if (!c->outputs[i].assigned) issue(c->d,c->outputs[i].site,"unassigned","Effective property is never assigned");
}

static void validate_program(Doc *d,V *block) {
    V *options=get(block,"controls"),*body=get(block,"body");
    size_t slots=svrf_count(get(block,"properties"));
    if (!slots) {
        issue(d,ITEM(svrf_count(options) ? options : body,0),"program","Expected an EFFECTIVE declaration");
        return;
    }
    Computation c={.d=d,.slots=slots};
    c.bins=alloc_array(d,slots,sizeof(*c.bins));
    memset(c.bins,0,slots*sizeof(*c.bins));
    c.outputs=alloc_array(d,slots,sizeof(*c.outputs));
    int seen=0,stage=0;
    for (size_t i=0;i<svrf_count(options);i++) {
        V *control=ITEM(options,i);
        int key=is_node(control,N_DeviceDebug) ? 2 : equals(TEXT(control,"kind"),"WARN") ? 3 :
                equals(TEXT(control,"kind"),"EFFECTIVE STRING") ? 1 : 0;
        int order=key<2 ? 0 : key-1;
        if (seen & (1<<key)) issue(d,control,"repeated","Repeated effective property control");
        else if (order<stage || (order && !c.count)) issue(d,control,"order","Misplaced effective property control");
        seen|=1<<key;
        if (stage<order) stage=order;
        if (order) continue;
        V *names=get(control,"arguments");
        for (size_t j=0;j<svrf_count(names);j++) {
            V *site=ITEM(names,j);
            Str name=is_node(site,N_StringLiteral) ? TEXT(site,"value") : TEXT(site,"name");
            if (output(&c,name,site,key)->site!=site)
                issue(d,site,"duplicate_property","Repeated effective property");
        }
    }
    computations(&c,body);
}

static void check_values(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (is_node(arg,N_GeometryOption) && equals(TEXT(arg,"kind"),"NO")) {
            if (!visit && get(n,"property_block"))
                issue(d,get(n,"property_block"),"disabled","A MOS property program requires YES");
            return;
        }
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (!visit && is_node(arg,N_StringLiteral) && !TEXT(arg,"value").size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty MOS type"),SVRF_ERROR,svrf_value_span(arg));
        if (!is_node(arg,N_GeometryOption) || !equals(TEXT(arg,"kind"),"R")) continue;
        V *value=ITEM(get(arg,"arguments"),0);
        if (visit) visit(ctx,value);
        if (is_node(value,N_NumberLiteral)!=(visit==NULL)) continue;
        double x;
        if (checked_scalar(d,value,&x,lookup,ctx) && x<=0)
            diagnostic(d,"semantic.directive.invalid_value",lit("R requires a positive resistance threshold"),
                       SVRF_ERROR,svrf_value_span(value));
    }
    if (!visit && get(n,"property_block")) validate_program(d,get(n,"property_block"));
}

void validate_pex_parallel_mos(Doc *d,V *n,int kind) {
    (void)kind;
    check_values(d,n,NULL,NULL,NULL);
}

void validate_pex_parallel_mos_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    check_values(d,n,lookup,visit,ctx);
}
