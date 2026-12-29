#include "measurement_fields.h"
#include "typed_directives.h"

enum { K_NUMBER, K_STRING, K_SERIES, K_PARALLEL, K_LAYOUT, K_SOURCE };
static const char *const keys[]={"STRING","SERIES","PARALLEL","LAYOUT","SOURCE",NULL};
static const char *const property_names[]={"AREA","LENGTH","PERIMETER",NULL};

#define ITEM(a,i) ((V *)svrf_at(a,i))

int lvs_gate_tolerance_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"RECOGNIZE") &&
           equals(svrf_text(svrf_at(words,2)),"GATES") &&
           equals(svrf_text(svrf_at(words,3)),"TOLERANCE");
}

static int key_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    if (!k || name_end(p,i)!=i+1) return 0;
    size_t end=i;
    return k>=K_LAYOUT && manual_at(p,i,&end) ? 0 : k;
}

static int postfix_measure(const Parser *p,size_t i) {
    return measure_key(p,i,property_names) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static size_t local_name_end(const Parser *p,size_t i) {
    /* A dangling qualifier cannot take a name from the next statement. */
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!at(p,sep,":") && !at(p,sep,"::")) return i+1;
        i=nonl(p,sep+1);
        if (!part(p,i)) return sep;
        if (i!=sep+1) {
            Parser view=*p;
            view.i=i;
            if (field_starts_statement(p,i) || next_layer_infix(&view)) return sep;
        }
    }
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && (postfix_measure(p,end) || (has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end)));
    }
    if (!part(p,i)) return 0;
    size_t tail=local_name_end(p,i);
    if (at(p,tail,":") || at(p,tail,"::")) return 0;
    if (field_definition(p,i) || postfix_measure(p,tail)) return 1;
    Parser view=*p;
    view.i=i;
    if (key_at(p,i)) return next_field_infix(&view,keys);
    if (next_layer_infix(&view)) {
        if (at(p,tail,"NOT")) {
            size_t op=nonl(p,tail+1);
            if (measure_key(p,op,property_names)) return postfix_measure(p,op);
        }
        return 1;
    }
    if (p->t[i].tag!=T_ID || tail!=i+1) return 0;
    if (measure_key(p,i,property_names)) {
        size_t j=nonl(p,i+1),end=measure_atom_end(p,j);
        return has(p,end==SIZE_MAX ? j : nonl(p,end),F_COMPARISON_SYMBOLS);
    }
    return field_starts_statement(p,i);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) end=nonl(p,end+1);
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *literal_name(Parser *p,size_t i) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
        issue(p,i,"Expected a gate tolerance name");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Expected a qualified name");
    if (field_definition(p,i)) issue(p,i,"Expected a gate tolerance name");
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

static V *parameter(Parser *p,int subtype) {
    size_t opening=nonl(p,p->i);
    if (!at(p,opening,"(") || boundary(p,opening)) return NULL;
    size_t i=nonl(p,opening+1),end=measure_atom_end(p,i);
    if (at(p,i,")")) issue(p,i,"Expected a gate tolerance name");
    size_t next=end<p->limit ? nonl(p,end) : p->limit;
    if (!at(p,next,")") && boundary(p,i)) issue(p,i,"Expected a gate tolerance name");
    /* A parenthesized property name is a SPICE argument, not a scalar. */
    if (!subtype && (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) ||
        at(p,next,"+") || at(p,next,"-") || at(p,next,"*") || at(p,next,"/") ||
        at(p,next,"%") || at(p,next,"^") || at(p,next,"("))) return NULL;
    V *name=literal_name(p,i);
    if (!field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after gate tolerance name");
    return name;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || key_at(p,i) || boundary(p,i);
}

static svrf_visit preserve_spelling(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name"));
        field((V *)n,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *tolerance(Parser *p,size_t i) {
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,"Expected a numeric gate tolerance");
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,"Expected a numeric gate tolerance");
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,"Gate tolerance","a numeric value");
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_spelling,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_lvs_gate_tolerance(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (field_definition(p,p->i-1)) {
        p->i--;
        issue(p,p->i,"Expected TOLERANCE before a device selector");
    }
    Doc *d=p->d;
    V *args=get(n,"arguments");
    for (int j=0;j<2;j++) {
        size_t i=nonl(p,p->i);
        if (boundary(p,i)) {
            p->window=outer;
            return;
        }
        if (key_at(p,i)) issue(p,i,"Expected a component type and property before tolerance options");
        V *name=literal_name(p,i);
        V *param=parameter(p,!j);
        V *item=node(d,j ? N_FilterProperty : N_DeviceSelector,range(p,i,p->i));
        field(item,j ? "property_name" : "component_type",name);
        field(item,j ? "parameter" : "component_subtype",param);
        if (j) array_field(d,item,"constraints");
        add(d,args,item);
    }
    int string=0;
    for (;;) {
        size_t i=nonl(p,p->i);
        if (boundary(p,i)) break;
        int k=key_at(p,i);
        if (!k) {
            if (svrf_count(args)!=2 && p->t[i].tag!=T_NUM)
                issue(p,i,"Unexpected field after gate tolerance");
            add(d,args,tolerance(p,i));
            continue;
        }
        p->i=i+1;
        V *values=list(d);
        if (k==K_STRING) string=1;
        else if (!string && (k==K_SERIES || k==K_PARALLEL)) {
            size_t j=nonl(p,p->i);
            if (!key_at(p,j) && !boundary(p,j)) add(d,values,tolerance(p,j));
        }
        add(d,args,measure_option(p,keys[k-1],values,i));
    }
    p->window=outer;
}

static Str text(const V *v) {
    return v ? svrf_text(svrf_field(v,is_node(v,N_StringLiteral) ? "value" : "name")) : lit("");
}

static int option(const V *v) {
    if (is_node(v,N_GeometryOption)) {
        Str key=svrf_text(svrf_field(v,"kind"));
        for (int k=K_STRING;k<=K_SOURCE;k++) if (equals(key,keys[k-1])) return k;
    }
    return K_NUMBER;
}

static int invalid(Doc *d,V *site,const char *message) {
    if (d) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
    return 1;
}

/* With no document, test eligibility for scalar and configuration checks. */
static int problem(Doc *d,V *n) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (count<3 || option(ITEM(args,2))>=K_LAYOUT) {
        if (d) diagnostic(d,"semantic.directive.argument_shape",lit("Expected a device, property and gate tolerance"),
                          SVRF_ERROR,svrf_node_span(n));
        return 1;
    }
    V *device=ITEM(args,0),*prop=ITEM(args,1);
    V *names[]={get(device,"component_type"),get(device,"component_subtype"),get(prop,"property_name")};
    for (size_t i=0;i<3;i++)
        if (names[i] && !text(names[i]).size) return invalid(d,names[i],"Expected a nonempty name");
    V *param=get(prop,"parameter");
    int first=option(ITEM(args,2));
    if (param) {
        static const char allowed[]="WLRCAPwlrcap";
        Str s=text(param);
        if (first==K_STRING || s.size!=1 || !memchr(allowed,s.data[0],sizeof(allowed)-1))
            return invalid(d,param,"Invalid SPICE parameter for this tolerance");
    }
    int last=first==K_NUMBER ? K_PARALLEL : K_NUMBER;
    for (size_t i=first==K_NUMBER ? 3 : 2;i<count;i++) {
        V *arg=ITEM(args,i);
        int k=option(arg);
        if (k<=last) return invalid(d,arg,"Unexpected or repeated gate tolerance field");
        if ((k==K_SERIES || k==K_PARALLEL) && first!=K_STRING && !svrf_count(get(arg,"arguments")))
            return invalid(d,arg,k==K_SERIES ? "Expected a numeric tolerance after SERIES" :
                                               "Expected a numeric tolerance after PARALLEL");
        last=k;
    }
    return 0;
}

void validate_lvs_gate_tolerance(Doc *d,V *n,int kind) {
    (void)kind;
    problem(d,n);
}

void validate_lvs_gate_tolerance_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    if (problem(NULL,n)) return;
    V *args=get(n,"arguments");
    for (size_t i=2;i<svrf_count(args);i++) {
        V *value=ITEM(args,i);
        if (is_node(value,N_GeometryOption)) value=ITEM(get(value,"arguments"),0);
        if (!value) continue;
        visit(ctx,value);
        double x;
        if (checked_finite_scalar(d,value,&x,lookup,ctx) && x<0) invalid(d,value,"Gate tolerance must be nonnegative");
    }
}

typedef struct Rule {
    struct Rule *next;
    Str type,subtype,type_key,subtype_key,property;
    int sides;
    PPRegion *region;
} Rule;

typedef struct {
    PPIndex *guards;
    PPPath *cases[4];
    Rule **buckets;
    size_t count;
} Rules;

static void collect_cases(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Rules *rules=ctx;
    unsigned flags=trace_case_flags(n);
    for (int i=1;i<=3;i++)
        if (((i&1) && (flags&(1u<<TRACE_TYPES_CASE))) || ((i&2) && (flags&(1u<<TRACE_SUBTYPES_CASE))))
            pp_remember(rules->guards,&rules->cases[i],region);
}

static void check_rule(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_gate_tolerance_head(n) || problem(NULL,n)) return;
    Rules *rules=ctx;
    V *args=get(n,"arguments"),*device=ITEM(args,0),*prop=ITEM(args,1);
    Str type=text(get(device,"component_type")),subtype=text(get(device,"component_subtype"));
    Str type_key=upper(d,type),subtype_key=upper(d,subtype),property=upper(d,text(get(prop,"property_name")));
    int sides=0;
    for (size_t i=2;i<svrf_count(args);i++) {
        int k=option(ITEM(args,i));
        if (k==K_LAYOUT) sides|=1;
        if (k==K_SOURCE) sides|=2;
    }
    if (!sides) sides=3;
    /* Default devices and named subtypes occupy independent slots. */
    uint64_t hash=str_hash(type_key)*31u+str_hash(subtype_key)*17u+str_hash(property);
    Rule **slot=&rules->buckets[hash%rules->count];
    PPPath *conflicts[4]={NULL};
    for (Rule *r=*slot;r;r=r->next) {
        if (!(r->sides&sides) || !equal(type_key,r->type_key) || !equal(subtype_key,r->subtype_key) ||
            !equal(property,r->property)) continue;
        int diff=rules->cases[1] && !equal(type,r->type);
        if (rules->cases[2] && !equal(subtype,r->subtype)) diff|=2;
        pp_remember(rules->guards,&conflicts[diff],r->region);
    }
    int level=0;
    for (int i=0;i<4 && level<2;i++) if (conflicts[i]) {
        int hit=pp_coverage_excluding(rules->guards,conflicts[i],rules->cases[i],region);
        if (hit>level) level=hit;
    }
    if (level) result_config_note(d,prop,"semantic.lvs_gate_tolerance.duplicate",
                                  "Repeated gate tolerance for this property",level==2);
    Rule *current=alloc_mem(d,sizeof(*current));
    *current=(Rule){*slot,type,subtype,type_key,subtype_key,property,sides,region};
    *slot=current;
}

void check_lvs_gate_tolerance(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Rules rules={.guards=guards,.count=svrf_count(statements)+64};
    rules.buckets=alloc_array(d,rules.count,sizeof(*rules.buckets));
    memset(rules.buckets,0,rules.count*sizeof(*rules.buckets));
    pp_visit_configuration(d,statements,guards,root,collect_cases,&rules);
    pp_visit_configuration(d,statements,guards,root,check_rule,&rules);
}
