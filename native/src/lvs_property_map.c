#include "measurement_fields.h"

enum { PROPERTY_MAP=1, PROPERTY_INITIALIZE };
static const char *const sides[]={"LAYOUT","SOURCE",NULL};
static const char *const no_keys[]={NULL};
static const char *const controls[]={"PROPERTY","PROP","DEBUG","WARN",NULL};
enum { DECLARE=1, PROP_SHORT, DEBUG_KEY, WARN_KEY };

#define ITEM(a,i) ((V *)svrf_at(a,i))
#define TEXT(n,k) svrf_text(svrf_field(n,k))

int lvs_property_map_head(const V *n) {
    const V *kw=svrf_field(n,"keywords");
    if (svrf_count(kw)!=3 || !equals(svrf_text(ITEM(kw,0)),"LVS") ||
        !equals(svrf_text(ITEM(kw,1)),"PROPERTY")) return 0;
    Str action=svrf_text(ITEM(kw,2));
    return equals(action,"MAP") ? PROPERTY_MAP : equals(action,"INITIALIZE") ? PROPERTY_INITIALIZE : 0;
}

static Str name_text(const V *n) {
    return TEXT(n,is_node(n,N_StringLiteral) ? "value" : "name");
}

static int side_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,sides);
    size_t end=i;
    return k && !manual_at(p,i,&end) ? k : 0;
}

static int same(Str a,Str b);

static size_t unfinished(const Parser *p,size_t opening) {
    size_t i=nonl(p,opening+1),end;
    int key=measure_key(p,i,controls);
    if (key!=DECLARE && key!=PROP_SHORT) return opening+1;
    size_t first=nonl(p,i+1);
    do {
        i=nonl(p,i+1);
        if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || field_definition(p,i)) return i;
        end=i+1;
        i=nonl(p,end);
    } while (at(p,i,","));
    size_t last=end;
    while (i<p->limit && p->t[i].tag!=T_PP && p->t[i].tag!=T_AT && !at(p,i,"{") && !at(p,i,"}")) {
        if (field_definition(p,i)) {
            /* Only a declared output is unambiguously local to the program. */
            if (!at(p,nonl(p,i+1),"=")) break;
            size_t j=first;
            while (j<last && !same(spelling(p,j),spelling(p,i))) j=nonl(p,j+1);
            if (j>=last) break;
        } else if (i!=end && field_starts_statement(p,i)) break;
        end=i+1;
        i=nonl(p,end);
    }
    return end;
}

/* If a bad selector precedes a bracketed program, recover past its local
   assignments, without taking a bracket from an independent statement. */
static void bad_header(Parser *p,const char *message,size_t i) {
    size_t j=i;
    while (part(p,j) || at(p,j,"(") || at(p,j,")")) {
        if (field_starts_statement(p,j)) break;
        j=nonl(p,j+1);
    }
    if (at(p,j,"[")) {
        size_t close=closing_bracket(p,j);
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=close<p->limit ? close+1 : unfinished(p,j);
        syntax_at(p,i,lit(message));
    }
    measure_issue(p,lit(message),i);
}

static V *identifier(Parser *p,const char *message,const char *const reserved[]) {
    size_t i=nonl(p,p->i);
    int id=i<p->limit && p->t[i].tag==T_ID;
    int str=i<p->limit && p->t[i].tag==T_STR && spelling(p,i).size;
    if ((!id && !str) || field_definition(p,i) || measure_key(p,i,reserved) ||
        (id && reserved!=controls && i!=p->i && (field_starts_statement(p,i) || next_field_infix(p,reserved)))) {
        if (reserved==controls) measure_issue(p,lit(message),i);
        else bad_header(p,message,i);
    }
    p->i=i+1;
    V *v=node(p->d,id ? N_TraceName : N_StringLiteral,range(p,i,p->i));
    field(v,id ? "name" : "value",strv(p->d,id ? raw(p,i) : spelling(p,i)));
    return v;
}

static V *parameter(Parser *p,int model) {
    if (!field_take(p,"(")) return NULL;
    V *value=identifier(p,model ? "Expected a component subtype" : "Expected a SPICE parameter",no_keys);
    if (!field_take(p,")")) bad_header(p,"Expected ')' after parameter",nonl(p,p->i));
    return value;
}

static void mapping(Parser *p,V *args) {
    Doc *d=p->d;
    add(d,args,identifier(p,"Expected a device component type",sides));
    add(d,args,identifier(p,"Expected a target property",sides));
    size_t start=nonl(p,p->i);
    V *input=identifier(p,"Expected a database property",sides);
    V *param=parameter(p,0);
    V *prop=node(d,N_FilterProperty,range(p,start,p->i));
    field(prop,"property_name",input);
    field(prop,"parameter",param);
    array_field(d,prop,"constraints");
    add(d,args,prop);
    size_t i=nonl(p,p->i);
    int side=side_at(p,i);
    if (!side) bad_header(p,"Expected LAYOUT or SOURCE in LVS PROPERTY MAP",i);
    p->i=i+1;
    add(d,args,measure_option(p,sides[side-1],list(d),i));
}

static V *initialization(Parser *p,size_t opening,size_t close) {
    Doc *d=p->d;
    V *block=node(d,N_PropertyBlock,range(p,opening,close+1));
    V *props=array_field(d,block,"properties"),*header=array_field(d,block,"controls");
    size_t start=nonl(p,opening+1);
    int key=measure_key(p,start,controls);
    if (key!=DECLARE && key!=PROP_SHORT)
        measure_issue(p,lit("Expected PROPERTY first in LVS PROPERTY INITIALIZE"),start);
    p->i=start+1;
    V *names=list(d);
    do {
        V *prop=identifier(p,"Expected a numeric property name",controls);
        add(d,names,prop);
        add(d,props,strv(d,upper(d,name_text(prop))));
    } while (field_take(p,","));
    add(d,header,measure_option(p,"PROPERTY",names,start));
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,controls)==DEBUG_KEY) {
        p->i=i;
        add(d,header,device_debug(p,1));
        i=nonl(p,p->i);
    }
    if (measure_key(p,i,controls)==WARN_KEY) {
        p->i=i+1;
        add(d,header,measure_option(p,"WARN",list(d),i));
        i=nonl(p,p->i);
    }
    if (measure_key(p,i,controls) || at(p,i,"("))
        measure_issue(p,lit("Unexpected control or parameter in LVS PROPERTY INITIALIZE"),i);
    p->i=i;
    field(block,"body",sequence(p,PROPERTY,"]",1));
    if (p->i!=close) measure_issue(p,lit("Expected ']' after the initialization program"),p->i);
    return block;
}

void parse_lvs_property_map(Parser *p,V *n,int kind,const char *command) {
    Doc *d=p->d;
    V *args=get(n,"arguments");
    if (kind==PROPERTY_MAP) mapping(p,args);
    else {
        size_t start=nonl(p,p->i);
        V *type=identifier(p,"Expected a device component type",sides);
        V *model=parameter(p,1);
        V *selector=node(d,N_DeviceSelector,range(p,start,p->i));
        field(selector,"component_type",type);
        field(selector,"component_subtype",model);
        add(d,args,selector);
        size_t i=nonl(p,p->i);
        if (!at(p,i,"[")) bad_header(p,"Expected an LVS PROPERTY INITIALIZE program",i);
        size_t close=closing_bracket(p,i);
        if (close>=p->limit) bad_header(p,"Unclosed LVS PROPERTY INITIALIZE program",i);
        /* The outer cursor owns the whole program even on an interior error. */
        Parser view=*p;
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=p->i=close+1;
        field(n,"property_block",initialization(&view,i,close));
        p->window=view.window;
        p->recovery_stop=view.recovery_stop;
        add(d,args,strv(d,verbatim_source(d,range(p,i,close+1))));
    }
    size_t i=nonl(p,p->i);
    if (side_at(p,i) || at(p,i,"[") || at(p,i,"("))
        bad_header(p,"Unexpected LVS property option",i);
    measure_no_extra_field(p,command);
}

#define issue(d,n,k,msg) diagnostic(d,"semantic.lvs_property." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static int same(Str a,Str b) {
    if (a.size!=b.size) return 0;
    for (size_t i=0;i<a.size;i++) {
        unsigned char x=(unsigned char)a.data[i],y=(unsigned char)b.data[i];
        if (x>='a' && x<='z') x-='a'-'A';
        if (y>='a' && y<='z') y-='a'-'A';
        if (x!=y) return 0;
    }
    return 1;
}

static int assigned(V *body,Str key) {
    for (size_t i=0;i<svrf_count(body);i++) {
        V *stmt=ITEM(body,i);
        if (is_node(stmt,N_LayerAssignment) && same(TEXT(stmt,"name"),key)) return 1;
        if (is_node(stmt,N_IfExpr) && assigned(get(stmt,"then_body"),key) && assigned(get(stmt,"else_body"),key)) {
            V *arms=get(stmt,"elseifs");
            size_t j=0;
            while (j<svrf_count(arms) && assigned(ITEM(ITEM(arms,j),1),key)) j++;
            if (j==svrf_count(arms)) return 1;
        }
        if (is_node(stmt,N_MacroCall) || is_node(stmt,N_Include) || is_control(stmt)) return 1;
    }
    return 0;
}

typedef struct { Doc *d; V *names; } ProgramCheck;

static void check_statements(Doc *d,const V *body) {
    for (size_t i=0;i<svrf_count(body);i++) {
        const V *n=svrf_at(body,i);
        if (is_node(n,N_PropertyDeclaration))
            issue(d,n,"declaration","Only one PROPERTY declaration is allowed");
        else if (!is_node(n,N_LayerAssignment) && !is_node(n,N_IfExpr) && !is_node(n,N_MacroCall) &&
                 !is_node(n,N_Include) && !is_control(n))
            issue(d,n,"statement","Expected an assignment or conditional");
    }
}

static svrf_visit computation(void *context,const V *n) {
    ProgramCheck *check=context;
    if (is_node(n,N_IfExpr)) {
        check_statements(check->d,svrf_field(n,"then_body"));
        check_statements(check->d,svrf_field(n,"else_body"));
        const V *arms=svrf_field(n,"elseifs");
        for (size_t i=0;i<svrf_count(arms);i++) check_statements(check->d,svrf_at(svrf_at(arms,i),1));
    }
    if (!is_node(n,N_FuncCall)) return SVRF_VISIT_CHILDREN;
    static const char *const inputs[]={
        "INPUT_NUMERIC_VALUE","INPUT_NUMERIC_VAL","INPUT_NUM_VALUE","INPUT_NUM_VAL",
        "INP_NUMERIC_VALUE","INP_NUMERIC_VAL","INP_NUM_VALUE","INP_NUM_VAL",NULL
    };
    static const char *const numeric[]={"IS_MISSING","ABS","EXP","LOG","POW","SQRT","TRUNC",NULL};
    Str fn=TEXT(n,"name");
    int k=0;
    while (inputs[k] && !raw_word_is(fn,inputs[k])) k++;
    int input=inputs[k]!=NULL;
    k=0;
    while (numeric[k] && !raw_word_is(fn,numeric[k])) k++;
    const V *args=svrf_field(n,"args");
    if (!input && !numeric[k]) issue(check->d,n,"function","Unknown property initialization function");
    else if (svrf_count(args)!=(raw_word_is(fn,"POW") ? 2u : 1u))
        issue(check->d,n,"function_arity","Incorrect number of function arguments");
    else if (input) {
        V *arg=ITEM(args,0);
        if (is_node(arg,N_LayerRef) || is_node(arg,N_StringLiteral)) {
            for (size_t i=0;i<svrf_count(check->names);i++)
                if (same(name_text(arg),name_text(ITEM(check->names,i)))) return SVRF_VISIT_CHILDREN;
        }
        issue(check->d,arg,"input","Expected a declared input property");
    }
    return SVRF_VISIT_CHILDREN;
}

static void validate_program(Doc *d,V *block) {
    V *names=get(ITEM(get(block,"controls"),0),"arguments"),*body=get(block,"body");
    ProgramCheck check={d,names};
    check_statements(d,body);
    for (size_t i=0;i<svrf_count(names);i++) {
        V *site=ITEM(names,i);
        Str key=name_text(site);
        size_t j=0;
        while (j<i && !same(key,name_text(ITEM(names,j)))) j++;
        if (j<i) issue(d,site,"duplicate_property","Repeated initialized property");
        else if (!assigned(body,key)) issue(d,site,"unassigned","Property is not assigned on every branch");
    }
    for (size_t i=0;i<svrf_count(body);i++)
        if (svrf_walk(ITEM(body,i),computation,&check)==SVRF_NO_MEMORY) longjmp(d->failure,SVRF_NO_MEMORY);
}

typedef struct { Doc *d; V *current; int kind; } Declaration;

/* Compare declarations within their containing statement list only. Separate
   conditional arms and macro definitions do not share a declaration set. */
static int check_list(Declaration *decl,const V *rows) {
    size_t end=0;
    while (end<svrf_count(rows) && ITEM(rows,end)!=decl->current) end++;
    if (end==svrf_count(rows)) return 0;
    V *args=get(decl->current,"arguments"),*first=ITEM(args,0),*input=ITEM(args,2);
    int repeated_input=0;
    for (size_t i=0;i<end;i++) {
        V *old=ITEM(rows,i);
        if (!is_node(old,N_Directive) || lvs_property_map_head(old)!=decl->kind) continue;
        V *prev=get(old,"arguments"),*other=ITEM(prev,0);
        if (decl->kind==PROPERTY_INITIALIZE) {
            if (same(name_text(get(first,"component_type")),name_text(get(other,"component_type"))) &&
                same(name_text(get(first,"component_subtype")),name_text(get(other,"component_subtype")))) {
                issue(decl->d,first,"duplicate_initialize","Repeated property initializer");
                return 1;
            }
        } else if (same(name_text(first),name_text(other)) && equal(TEXT(ITEM(args,3),"kind"),TEXT(ITEM(prev,3),"kind"))) {
            if (same(name_text(ITEM(args,1)),name_text(ITEM(prev,1)))) {
                issue(decl->d,ITEM(args,1),"duplicate_target","Repeated target property");
                return 1;
            }
            V *prior=ITEM(prev,2);
            if (same(name_text(get(input,"property_name")),name_text(get(prior,"property_name"))) &&
                same(name_text(get(input,"parameter")),name_text(get(prior,"parameter")))) repeated_input=1;
        }
    }
    if (repeated_input) issue(decl->d,input,"duplicate_input","Repeated input property");
    return 1;
}

static svrf_visit declaration_scope(void *context,const V *n) {
    if (is_node(n,N_Program)) return SVRF_VISIT_CHILDREN;
    if (is_node(n,N_DMacro) || is_node(n,N_RuleCheckBlock))
        return check_list(context,svrf_field(n,"body")) ? SVRF_STOP : SVRF_VISIT_CHILDREN;
    if (is_control(n) || is_node(n,N_IfExpr)) {
        if (check_list(context,svrf_field(n,"then_body")) || check_list(context,svrf_field(n,"else_body")))
            return SVRF_STOP;
        return SVRF_VISIT_CHILDREN;
    }
    return SVRF_SKIP_CHILDREN;
}

void validate_lvs_property_map(Doc *d,V *n,int kind) {
    Declaration decl={d,n,kind};
    if (!check_list(&decl,get(d->root,"statements")) &&
        svrf_walk(d->root,declaration_scope,&decl)==SVRF_NO_MEMORY) longjmp(d->failure,SVRF_NO_MEMORY);
    if (kind==PROPERTY_INITIALIZE) validate_program(d,get(n,"property_block"));
    else {
        V *param=get(ITEM(get(n,"arguments"),2),"parameter");
        if (param) {
            Str key=upper(d,name_text(param));
            if (key.size!=1 || !strchr("WLRCAP",key.data[0]))
                issue(d,param,"parameter","Invalid SPICE parameter");
        }
    }
}
