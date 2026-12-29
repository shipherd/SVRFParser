#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { K_STRING=1, K_TOLERANCE };
static const char *const keys[]={"STRING","TOLERANCE",NULL};
static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};

static int property_key(const Parser *p,size_t i) {
    /* A qualifier can start on the next line, including after a keyword. */
    int key=measure_key(p,i,keys);
    if (!key) return 0;
    size_t sep=nonl(p,i+1);
    return at(p,sep,":") || at(p,sep,"::") ? 0 : key;
}

int perc_property_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PERC") &&
           equals(svrf_text(svrf_at(words,1)),"PROPERTY");
}

static int infix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static size_t literal_end(const Parser *p,size_t i) {
    /* A dangling qualifier must not pull a definition from the next line. */
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!at(p,sep,":") && !at(p,sep,"::")) return i+1;
        i=nonl(p,sep+1);
        if (!part(p,i) || (i!=sep+1 && (field_starts_statement(p,i) || infix(p,i)))) return sep;
    }
}

static int postfix(const Parser *p,size_t i) {
    return measure_key(p,i,measures) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static int wrapped_postfix(const Parser *p,size_t end) {
    if (end>=p->limit || p->t[end].tag!=T_NL) return 0;
    size_t op=nonl(p,end);
    if (at(p,op,"NOT")) op=nonl(p,op+1);
    return postfix(p,op);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && (postfix(p,end) || wrapped_postfix(p,end) || (has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end)));
    }
    if (!part(p,i)) return 0;
    size_t tail=literal_end(p,i);
    if (at(p,tail,":") || at(p,tail,"::")) return 0;
    if (field_definition(p,i) || postfix(p,tail) || wrapped_postfix(p,tail)) return 1;
    if (infix(p,i)) {
        if (at(p,tail,"NOT")) {
            size_t op=nonl(p,tail+1);
            if (measure_key(p,op,measures)) return postfix(p,op);
        }
        return 1;
    }
    if (tail!=i+1 || p->t[i].tag!=T_ID) return 0;
    /* Measurement names are properties unless an actual bound follows. */
    if (measure_key(p,i,measures)) {
        size_t next=nonl(p,i+1),end=measure_atom_end(p,next);
        return has(p,end==SIZE_MAX ? next : nonl(p,end),F_COMPARISON_SYMBOLS);
    }
    return field_starts_statement(p,i);
}

static size_t recovery_end(Parser *p,size_t end) {
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,const char *message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,i);
    syntax_at(p,i,lit(message));
}

static V *literal_name(Parser *p,size_t i,const char *message,int enclosed) {
    if (!part(p,i)) issue(p,i,message);
    size_t end=literal_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Expected a qualified name");
    if ((end==i+1 && p->t[i].tag==T_NUM) || (enclosed && !at(p,nonl(p,end),")") && boundary(p,i)))
        issue(p,i,message);
    p->i=end;
    if (end==i+1 && p->t[i].tag==T_STR)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

static svrf_visit preserve_spelling(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name"));
        field((V *)n,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *tolerance_value(Parser *p) {
    static const char *const none[]={NULL};
    size_t start=nonl(p,p->i);
    V *value=measure_arg(p,property_key(p,start) ? keys : none,SCALAR,35,MEASURE_NUMERIC,
                         "Property tolerance","a number");
    if (!is_node(value,N_NumberLiteral)) {
        int qualified=0;
        for (size_t j=start;j<p->i;j++) {
            if (p->t[j].tag==T_NL) continue;
            if (at(p,j,"[") || (p->t[j].tag==T_STR && !qualified))
                syntax_at(p,j,lit("Expected a numeric tolerance"));
            qualified=at(p,j,":") || at(p,j,"::");
        }
        if (svrf_walk(value,preserve_spelling,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    }
    return value;
}

static V *tolerances(Parser *p,size_t opening) {
    size_t close=closing_bracket(p,opening);
    if (close>=p->limit) issue(p,opening,"Unclosed PERC PROPERTY tolerance block");
    /* On an interior error the outer cursor still owns the entire block. */
    Parser view=*p;
    p->i=close+1;
    p->window.claimed=p->recovery_stop=recovery_end(p,nonl(p,p->i));
    Doc *d=p->d;
    size_t start=nonl(&view,opening+1);
    if (property_key(&view,start)!=K_TOLERANCE)
        syntax_at(&view,start,lit("Expected TOLERANCE after '['"));
    view.i=start+1;
    V *pairs=list(d);
    for (;;) {
        size_t i=nonl(&view,view.i);
        if (i==close && svrf_count(pairs)) break;
        if (property_key(&view,i)) syntax_at(&view,i,lit("Expected a tolerance property name"));
        add(d,pairs,literal_name(&view,i,"Expected a tolerance property name",0));
        add(d,pairs,tolerance_value(&view));
    }
    V *block=node(d,N_BracketExpr,range(p,opening,p->i));
    add(d,array_field(d,block,"items"),measure_option(&view,"TOLERANCE",pairs,start));
    p->recovery_stop=view.recovery_stop;
    return block;
}

void parse_perc_property(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (property_key(p,i)==K_STRING && !boundary(p,i)) {
        p->i=i+1;
        add(d,args,measure_option(p,"STRING",list(d),i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) {
        if (property_key(p,i)) issue(p,i,"Expected a device component type");
        V *type=literal_name(p,i,"Expected a device component type",0),*model=NULL;
        size_t opening=nonl(p,p->i);
        if (at(p,opening,"(") && !boundary(p,opening)) {
            p->i=opening+1;
            model=literal_name(p,nonl(p,p->i),"Expected a component subtype",1);
            if (!field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after a component subtype");
        }
        V *selector=node(d,N_DeviceSelector,range(p,i,p->i));
        field(selector,"component_type",type);
        field(selector,"component_subtype",model);
        add(d,args,selector);
        while (!boundary(p,i=nonl(p,p->i))) {
            if (at(p,i,"[")) {
                add(d,args,tolerances(p,i));
                i=nonl(p,p->i);
                if (!boundary(p,i)) issue(p,i,"Unexpected field after PERC PROPERTY tolerances");
                break;
            }
            if (property_key(p,i)) issue(p,i,"Unexpected keyword in PERC PROPERTY");
            add(d,args,literal_name(p,i,"Expected a device property name",0));
        }
    }
    p->window=outer;
}

static Str name_text(const V *v) {
    return v ? svrf_text(svrf_field(v,is_node(v,N_StringLiteral) ? "value" : "name")) : lit("");
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void check_names(Doc *d,const V *args,size_t start,size_t end,size_t step) {
    if (start>=end) return;
    size_t count=(end-start)/step,capacity=2*count+1;
    Str *seen=NULL;
    if (count>1) {
        seen=alloc_array(d,capacity,sizeof(*seen));
        memset(seen,0,capacity*sizeof(*seen));
    }
    for (size_t i=start;i<end;i+=step) {
        const V *site=svrf_at(args,i);
        Str name=name_text(site);
        if (!name.size) invalid(d,site,"Expected a nonempty property name");
        else if (seen) {
            Str key=upper(d,name);
            size_t k=str_hash(key)%capacity;
            while (seen[k].size && !equal(seen[k],key)) k=(k+1)%capacity;
            if (seen[k].size)
                diagnostic(d,"semantic.perc.duplicate_property",lit("Repeated property name"),
                           SVRF_ERROR,svrf_value_span(site));
            else seen[k]=key;
        }
    }
}

static const V *tolerance_pairs(const V *block) {
    const V *option=svrf_at(svrf_field(block,"items"),0);
    return svrf_field(option,"arguments");
}

static void check_value(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_finite_scalar(d,value,&x,lookup,ctx) && x<=0)
        invalid(d,value,"Property tolerance must be positive");
}

void validate_perc_property(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args),first=is_node(svrf_at(args,0),N_GeometryOption) ? 1 : 0;
    if (count<first+2) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a device and at least one property"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    const V *selector=svrf_at(args,first),*last=svrf_at(args,count-1);
    const V *type=svrf_field(selector,"component_type"),*model=svrf_field(selector,"component_subtype");
    if (!name_text(type).size) invalid(d,type,"Expected a nonempty device name");
    if (model && !name_text(model).size) invalid(d,model,"Expected a nonempty device name");
    int block=is_node(last,N_BracketExpr);
    check_names(d,args,first+1,block ? count-1 : count,1);
    if (!block) return;
    if (first) {
        invalid(d,last,"STRING properties cannot have tolerances");
        return;
    }
    /* A tolerance can also name an implicit device property. */
    const V *pairs=tolerance_pairs(last);
    check_names(d,pairs,0,svrf_count(pairs),2);
    for (size_t i=1;i<svrf_count(pairs);i+=2) {
        V *value=(V *)svrf_at(pairs,i);
        if (is_node(value,N_NumberLiteral)) check_value(d,value,NULL,NULL);
    }
}

void validate_perc_property_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args);
    if (count<2 || is_node(svrf_at(args,0),N_GeometryOption)) return;
    const V *last=svrf_at(args,count-1);
    if (!is_node(last,N_BracketExpr)) return;
    const V *pairs=tolerance_pairs(last);
    for (size_t i=1;i<svrf_count(pairs);i+=2) {
        V *value=(V *)svrf_at(pairs,i);
        visit(ctx,value);
        if (!is_node(value,N_NumberLiteral)) check_value(d,value,lookup,ctx);
    }
}

typedef struct Selector {
    struct Selector *next;
    Str type_key,model_key,type,model;
    int string_mode;
    PPPath *owners;
} Selector;

typedef struct ToleranceInput {
    struct ToleranceInput *next;
    Str name;
    PPPath *invalid,*possible;
} ToleranceInput;

typedef struct {
    Doc *d;
    PPIndex *guards;
    PPPath *cases[4];
    Selector **buckets;
    ToleranceInput **inputs;
    PPRegion *query;
    size_t count;
} Selectors;

static ToleranceInput *input_for(Selectors *index,const V *n,int create) {
    Str name=upper(index->d,svrf_text(svrf_field(n,"name")));
    ToleranceInput **slot=&index->inputs[str_hash(name)%index->count];
    for (ToleranceInput *input=*slot;input;input=input->next)
        if (equal(input->name,name)) return input;
    if (!create) return NULL;
    ToleranceInput *input=alloc_mem(index->d,sizeof(*input));
    *input=(ToleranceInput){.next=*slot,.name=name};
    *slot=input;
    return input;
}

/* Collect only scalar references, then check their prior bindings in source order. */
static svrf_visit tolerance_reference(void *ctx,const V *n) {
    if (!is_node(n,N_LayerRef)) return SVRF_VISIT_CHILDREN;
    Selectors *index=ctx;
    if (!index->inputs) {
        index->inputs=alloc_array(index->d,index->count,sizeof(*index->inputs));
        memset(index->inputs,0,index->count*sizeof(*index->inputs));
    }
    ToleranceInput *input=input_for(index,n,!index->query);
    if (index->query && input && !pp_reachable(input->possible,index->query) &&
        pp_coverage(index->guards,input->invalid,index->query)==2)
        invalid(index->d,n,"Expected a numeric tolerance");
    return SVRF_SKIP_CHILDREN;
}

static void tolerance_inputs(Selectors *index,const V *block,PPRegion *query) {
    if (!is_node(block,N_BracketExpr)) return;
    index->query=query;
    svrf_status status=svrf_walk(block,tolerance_reference,index);
    if (status!=SVRF_OK) longjmp(index->d->failure,status);
}

static int numeric_input(Doc *d,V *n) {
    if (!is_node(n,N_VariableDef)) return 0;
    if (svrf_boolean(get(n,"environment"))) return 1;
    V *values=get(n,"values");
    if (svrf_count(values)!=1) return 0;
    V *value=(V *)svrf_at(values,0);
    double x;
    return !is_node(value,N_StringLiteral) && (!is_node(value,N_NumberLiteral) || known_scalar(d,value,&x));
}

static void collect_cases(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Selectors *index=ctx;
    if (perc_property_head(n)) {
        V *args=get(n,"arguments");
        size_t count=svrf_count(args);
        if (count>=2 && !is_node(svrf_at(args,0),N_GeometryOption))
            tolerance_inputs(index,svrf_at(args,count-1),NULL);
        return;
    }
    unsigned flags=trace_case_flags(n);
    for (int i=1;i<=3;i++)
        if (((i&1) && (flags&(1u<<TRACE_TYPES_CASE))) || ((i&2) && (flags&(1u<<TRACE_SUBTYPES_CASE))))
            pp_remember(index->guards,&index->cases[i],region);
}

static void check_selector(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Selectors *index=ctx;
    if (index->inputs && (is_node(n,N_VariableDef) || is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment))) {
        ToleranceInput *input=input_for(index,n,0);
        if (input) pp_remember(index->guards,!certain || numeric_input(d,n) ? &input->possible : &input->invalid,region);
        return;
    }
    if (!certain || !is_node(n,N_Directive) || !perc_property_head(n)) return;
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    int string_mode=is_node(svrf_at(args,0),N_GeometryOption);
    if (count<(string_mode ? 3u : 2u) || (string_mode && is_node(svrf_at(args,count-1),N_BracketExpr))) return;
    if (index->inputs) tolerance_inputs(index,svrf_at(args,count-1),region);
    V *device=(V *)svrf_at(args,string_mode ? 1 : 0),*subtype=get(device,"component_subtype");
    Str type=name_text(get(device,"component_type")),model=name_text(subtype);
    if (!type.size || (subtype && !model.size)) return;
    Str type_key=upper(d,type),model_key=upper(d,model);
    uint64_t hash=str_hash(type_key)*31u+str_hash(model_key);
    Selector **slot=&index->buckets[hash%index->count],*owner=NULL;
    int level=0;
    for (Selector *s=*slot;s;s=s->next) {
        if (s->string_mode!=string_mode || !equal(type_key,s->type_key) || !equal(model_key,s->model_key))
            continue;
        int diff=index->cases[1] && !equal(type,s->type);
        if (index->cases[2] && !equal(model,s->model)) diff|=2;
        if (!diff) owner=s;
        int hit=pp_coverage_excluding(index->guards,s->owners,index->cases[diff],region);
        if (hit>level) level=hit;
    }
    if (level) result_config_note(d,device,"semantic.perc.duplicate_selector",
                                  "Repeated PERC PROPERTY device selector",level==2);
    if (!owner) {
        owner=alloc_mem(d,sizeof(*owner));
        *owner=(Selector){*slot,type_key,model_key,type,model,string_mode,NULL};
        *slot=owner;
    }
    pp_remember(index->guards,&owner->owners,region);
}

void check_perc_property(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Selectors index={.d=d,.guards=guards,.count=svrf_count(statements)+64};
    index.buckets=alloc_array(d,index.count,sizeof(*index.buckets));
    memset(index.buckets,0,index.count*sizeof(*index.buckets));
    pp_visit_configuration(d,statements,guards,root,collect_cases,&index);
    pp_visit_configuration(d,statements,guards,root,check_selector,&index);
}
