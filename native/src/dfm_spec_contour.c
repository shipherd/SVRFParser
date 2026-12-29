#include "measurement_fields.h"
#include "typed_directives.h"
#include <float.h>
#include <math.h>
#include <string.h>

enum { K_PROPERTY=1, K_OUTPUT, K_GRADIENT, K_INSIDE, K_PIX, K_APERTURE, K_HALO, K_AUTO };
static const char *const keys[]={"PROPERTY","OUTPUT","GRADIENT","INSIDE","PIX","APERTURE","HALO","AUTO",NULL};
static const char *const of_word[]={"OF",NULL};
static const char *const layer_word[]={"LAYER",NULL};
static const char *const res_word[]={"RES",NULL};
static const char *const separate_inside[]={"CELL","EDGE",NULL};

int dfm_spec_contour_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"SPEC") && equals(svrf_text(svrf_at(words,2)),"CONTOUR");
}

void dfm_contour(Parser *p,V *op) {
    Doc *d=p->d;
    V *args=get(op,"operands");
    for (int output=0;output<2;output++) {
        Parser view;
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        measure_next_infix(p,"DFM CONTOUR",output ? "an output name" : "a specification name");
        if (i<view.limit && view.t[i].tag==T_STR && spelling(&view,i).size && !field_definition(&view,i)) {
            claim_token(p,&view,i);
            p->i=i+1;
            add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,spelling(&view,i)),i));
        } else if (output && i<view.limit && view.t[i].tag==T_ID && !field_definition(&view,i) &&
                   (i==p->i || at(&view,i+1,":") || at(&view,i+1,"::") || !field_starts_statement(&view,i))) {
            claim_token(p,&view,name_end(&view,i)-1);
            p->i=i;
            Str id=name(p,1);
            add(d,args,measure_item(p,N_TraceName,"name",strv(d,id),i));
        } else measure_issue(p,lit(output ? "DFM CONTOUR requires an output name" :
                                          "DFM CONTOUR requires a quoted specification name"),i);
    }
    measure_no_extra_field(p,"DFM CONTOUR");
    measure_resume(p);
}

static int infix(const Parser *p,size_t i) {
    if (at(p,i,"(")) {
        if (!infix_line(p,i)) return 0;
    } else {
        if (!part(p,i)) return 0;
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
    }
    size_t end=measure_atom_end(p,i);
    return !(end!=SIZE_MAX && measure_key(p,end,keys)==K_INSIDE && measure_key(p,nonl(p,end+1),of_word));
}

static int key_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    if (k==K_INSIDE && measure_key(p,nonl(p,i+1),separate_inside)) return 0;
    return k && !infix(p,i) ? k : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || field_definition(p,i) || infix(p,i)) return 1;
    if (p->t[i].tag!=T_ID || at(p,i+1,":") || at(p,i+1,"::") ||
        key_at(p,i) || !field_starts_statement(p,i)) return 0;
    size_t end=i;
    return manual_at(p,i,&end) || op_start(p,i) || !measure_key(p,nonl(p,i+1),keys);
}

static void issue(Parser *p,size_t i,Str message) {
    /* Keep remaining field rows together without claiming a following statement. */
    size_t end=i;
    while (!boundary(p,end)) {
        if (key_at(p,end)==K_INSIDE) {
            size_t j=nonl(p,end+1);
            if (measure_key(p,j,of_word)) {
                end=j;
                j=nonl(p,end+1);
                if (measure_key(p,j,layer_word)) end=j;
            }
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *quoted(Parser *p,const char *label) {
    size_t i=nonl(p,p->i);
    if (i>=p->limit || p->t[i].tag!=T_STR || !spelling(p,i).size || boundary(p,i))
        issue(p,i,join(p->d,lit("Expected a quoted "),lit(label)));
    p->i=i+1;
    return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
}

static svrf_visit preserve_name(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Str id=svrf_text(svrf_field(n,"name"));
        Span span=svrf_node_span(n);
        Str raw=svrf_source(ctx,span);
        if (!equal(id,raw)) field((V *)n,"name",spelled_str(ctx,id,raw,span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *spelled(Parser *p,V *value) {
    if (svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *layer_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (boundary(p,i) || key_at(p,i) || (p->t[i].tag==T_STR && !spelling(p,i).size))
        issue(p,i,lit("Expected a contour layer"));
    p->i=i;
    return spelled(p,measure_arg(p,keys,LAYER,50,0,"DFM SPEC CONTOUR","a layer"));
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || key_at(p,i) || boundary(p,i);
}

static V *numeric_field(Parser *p,const char *owner) {
    size_t i=nonl(p,p->i);
    size_t end=measure_scalar_end(p,i,reserved);
    if (end==SIZE_MAX)
        issue(p,i,join(p->d,lit(owner),lit(" requires a numeric value")));
    for (size_t j=i+1;j<end;j++)
        if (!at(p,j-1,":") && !at(p,j-1,"::") && measure_key(p,j,keys))
            issue(p,j,join(p->d,lit(owner),lit(" requires a numeric value")));
    p->i=i;
    return spelled(p,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,owner,"a numeric value"));
}

static V *output(Parser *p,size_t start,int prop) {
    Doc *d=p->d;
    V *args=list(d);
    p->i=start+1;
    add(d,args,quoted(p,"output name"));
    size_t i=nonl(p,p->i);
    char first=0;
    while (has(p,i,F_COMPARISON_SYMBOLS)) {
        Str op=spelling(p,i);
        char sign=op.data[0];
        if (first && (svrf_count(args)>2 || !((first=='<' && sign=='>') || (first=='>' && sign=='<'))))
            issue(p,i,lit("Expected one lower and one upper bound"));
        first=sign;
        p->i=i+1;
        V *value=numeric_field(p,"OUTPUT");
        V *bound=node(d,N_Constraint,range(p,i,p->i));
        field(bound,"op",strv(d,op));
        field(bound,"value",value);
        add(d,args,bound);
        i=nonl(p,p->i);
    }
    if (!first) issue(p,i,lit("OUTPUT requires a constraint"));
    if (!prop && key_at(p,i)==K_GRADIENT) {
        p->i=i+1;
        add(d,args,measure_option(p,"GRADIENT",list(d),i));
    }
    return measure_option(p,"OUTPUT",args,start);
}

static void require_word(Parser *p,const char *key,const char *const word[]) {
    size_t i=nonl(p,p->i);
    if (!measure_key(p,i,word))
        issue(p,i,join(p->d,join(p->d,lit(key),lit(" requires ")),lit(word[0])));
    p->i=i+1;
}

static V *option(Parser *p,size_t i,int k) {
    V *args=list(p->d);
    const char *key=keys[k-1];
    p->i=i+1;
    if (k==K_INSIDE) {
        require_word(p,key,of_word);
        require_word(p,key,layer_word);
        key="INSIDE OF LAYER";
        add(p->d,args,layer_field(p));
    } else {
        if (k==K_PIX) {
            require_word(p,key,res_word);
            key="PIX RES";
        }
        size_t j=nonl(p,p->i);
        if (k!=K_HALO && key_at(p,j)==K_AUTO) {
            p->i=j+1;
            add(p->d,args,measure_option(p,"AUTO",list(p->d),j));
        } else add(p->d,args,numeric_field(p,key));
    }
    return measure_option(p,key,args,i);
}

void parse_dfm_spec_contour(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow saved=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (field_definition(p,p->i-1)) {
        p->i--;
        issue(p,p->i,lit("Expected a contour specification, not a definition"));
    }
    Doc *d=p->d;
    V *args=get(n,"arguments");
    add(d,args,quoted(p,"specification name"));
    size_t i=nonl(p,p->i);
    int prop=key_at(p,i)==K_PROPERTY;
    if (prop) {
        p->i=i+1;
        V *values=list(d);
        add(d,values,layer_field(p));
        add(d,values,quoted(p,"property name"));
        add(d,args,measure_option(p,"PROPERTY",values,i));
    } else {
        do {
            add(d,args,layer_field(p));
            i=nonl(p,p->i);
        } while (!key_at(p,i) && !boundary(p,i));
    }
    i=nonl(p,p->i);
    if (key_at(p,i)!=K_OUTPUT) issue(p,i,lit("DFM SPEC CONTOUR requires OUTPUT"));
    while (key_at(p,i)==K_OUTPUT) {
        add(d,args,output(p,i,prop));
        i=nonl(p,p->i);
    }
    if (!prop) {
        for (int k=K_INSIDE;k<=K_HALO;k++) {
            if (key_at(p,i)!=k) continue;
            add(d,args,option(p,i,k));
            i=nonl(p,p->i);
        }
    }
    if (!boundary(p,i)) issue(p,i,join(d,lit("Unexpected field in "),lit(command)));
    p->window=saved;
}

static V *item(V *list_value,size_t index) {
    return (V *)svrf_at(list_value,index);
}

static int option_is(V *arg,const char *kind) {
    return is_node(arg,N_GeometryOption) && equals(svrf_text(get(arg,"kind")),kind);
}

static void report(Doc *d,V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}

/* Collect only layer expressions; quoted labels must never be resolved as layers. */
V *dfm_spec_contour_layers(Doc *d,V *n,GridLookup lookup,void *ctx) {
    V *args=get(n,"arguments"),*layers=list(d);
    for (size_t i=1;i<svrf_count(args);i++) {
        V *layer=item(args,i);
        if (is_node(layer,N_GeometryOption)) {
            if (!option_is(layer,"PROPERTY") && !option_is(layer,"INSIDE OF LAYER")) continue;
            layer=item(get(layer,"arguments"),0);
        }
        GridKind kind=lookup(ctx,layer);
        if (kind==GRID_EDGE || kind==GRID_ERROR || kind==GRID_INVALID)
            report(d,layer,"semantic.dfm_contour.polygon","Expected a polygon layer");
        add(d,layers,layer);
    }
    return layers;
}

typedef struct OutputName {
    struct OutputName *next;
    Str name;
} OutputName;

void validate_dfm_spec_contour(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    OutputName **names=alloc_array(d,count,sizeof(*names));
    memset(names,0,count*sizeof(*names));
    for (size_t i=1;i<count;i++) {
        V *arg=item(args,i);
        if (!option_is(arg,"OUTPUT")) continue;
        V *label=item(get(arg,"arguments"),0);
        Str id=upper(d,svrf_text(get(label,"value")));
        OutputName **slot=&names[str_hash(id)%count];
        while (*slot && !equal((*slot)->name,id)) slot=&(*slot)->next;
        if (*slot) report(d,label,"semantic.dfm_contour.output","Repeated contour output name");
        else {
            *slot=alloc_mem(d,sizeof(**slot));
            **slot=(OutputName){.name=id};
        }
    }
}

void validate_dfm_spec_contour_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments"),*site=NULL;
    double step=1.0,half=10.0;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *arg=item(args,i);
        if (!is_node(arg,N_GeometryOption)) continue;
        V *values=get(arg,"arguments"),*value=item(values,0);
        if (option_is(arg,"OUTPUT")) {
            double lo=NAN,hi=NAN;
            for (size_t j=1;j<svrf_count(values);j++) {
                V *bound=item(values,j);
                if (!is_node(bound,N_Constraint)) continue;
                V *operand=get(bound,"value");
                visit(ctx,operand);
                double x;
                if (!checked_scalar(d,operand,&x,lookup,ctx)) continue;
                Str op=svrf_text(get(bound,"op"));
                if (op.data[0]=='>') lo=x;
                if (op.data[0]=='<') hi=x;
            }
            /* Both angle brackets denote inclusive bounds in a contour output. */
            if (lo>hi) report(d,item(values,2),"semantic.dfm_contour.interval","Empty contour interval");
            continue;
        }
        if (option_is(arg,"PROPERTY") || option_is(arg,"INSIDE OF LAYER") || option_is(value,"AUTO")) continue;
        visit(ctx,value);
        double x;
        if (!checked_scalar(d,value,&x,lookup,ctx)) x=NAN;
        if (option_is(arg,"HALO")) {
            if (x<0) report(d,value,"semantic.dfm_contour.halo","HALO must be nonnegative");
            continue;
        }
        if (x<=0 || x>1000000) {
            report(d,value,"semantic.dfm_contour.range",option_is(arg,"PIX RES") ?
                   "PIX RES must be positive and at most 1000000" : "APERTURE must be positive and at most 1000000");
            x=NAN;
        }
        site=value;
        if (option_is(arg,"PIX RES")) step=x;
        else half=x;
    }
    double ratio=2*half/step;
    if (site && isfinite(ratio) && (ratio<0.5 || fabs(ratio-round(ratio))>8*DBL_EPSILON*ratio))
        report(d,site,"semantic.dfm_contour.grid","APERTURE diameter must be a multiple of PIX RES");
}

static int producer_ok(Doc *d,V *op) {
    if (!is_node(op,N_DRCOp)) return 0;
    Str operation=svrf_text(get(op,"op"));
    int analyze=equals(operation,"DFM ANALYZE"),centers=!analyze;
    if (!analyze && !equals(operation,"DFM DENSITY")) return 0;
    V *bounds=get(op,"constraints"),*mods=get(op,"modifiers"),*step=NULL,*window=NULL;
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *opt=item(mods,i);
        if (is_node(opt,N_AnalyzeFormula)) bounds=get(opt,"constraints");
        else if (option_is(opt,"CENTERS")) centers=1;
        else if (equals(svrf_text(get(opt,"kind")),"STEP")) step=get(opt,analyze ? "arguments" : "values");
        else if (equals(svrf_text(get(opt,"kind")),"WINDOW")) window=get(opt,analyze ? "arguments" : "values");
    }
    V *dims=step ? step : window;
    if (svrf_count(dims)==2) {
        double x,y;
        if (known_scalar(d,item(dims,0),&x) && known_scalar(d,item(dims,1),&y) && x!=y) return 0;
    }
    if (!centers) return 0;
    if (!svrf_count(bounds)) return analyze;
    V *bound=item(bounds,0);
    double x;
    return svrf_count(bounds)==1 && equals(svrf_text(get(bound,"op")),">=") &&
           (!known_scalar(d,get(bound,"value"),&x) || x==0);
}

typedef struct Producer {
    struct Producer *next;
    Str name;
    PPPath *valid,*invalid;
} Producer;
typedef struct { PPIndex *guards; Producer **buckets; size_t capacity; } SourcesByName;

static Producer **source_slot(SourcesByName *index,Str id) {
    Producer **slot=&index->buckets[str_hash(id)%index->capacity];
    while (*slot && !equal((*slot)->name,id)) slot=&(*slot)->next;
    return slot;
}

static V *property_input(V *n) {
    if (!is_node(n,N_Directive) || !dfm_spec_contour_head(n)) return NULL;
    V *opt=item(get(n,"arguments"),1);
    return option_is(opt,"PROPERTY") ? get(opt,"arguments") : NULL;
}

static void collect_input(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)region;
    V *values=certain ? property_input(n) : NULL;
    if (!values) return;
    SourcesByName *index=ctx;
    if (!index->buckets) {
        index->buckets=alloc_array(d,index->capacity,sizeof(*index->buckets));
        memset(index->buckets,0,index->capacity*sizeof(*index->buckets));
    }
    LayerOperandKey key=layer_operand_key(d,item(values,0));
    if (!key.name.size || key.number) return;
    Producer **slot=source_slot(index,key.name);
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(Producer){.name=key.name};
    }
}

static void check_source(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain) return;
    SourcesByName *index=ctx;
    if (is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment)) {
        V *op=get(n,"expression");
        if (is_node(op,N_LayerRef) || is_node(op,N_StringLiteral)) return;
        Producer *source=*source_slot(index,upper(d,svrf_text(get(n,"name"))));
        if (source) pp_remember(index->guards,producer_ok(d,op) ? &source->valid : &source->invalid,region);
    } else {
        V *values=property_input(n);
        if (!values) return;
        V *layer=item(values,0),*label=item(values,1);
        LayerOperandKey key=layer_operand_key(d,layer);
        Producer *source=key.name.size ? *source_slot(index,key.name) : NULL;
        if (is_node(layer,N_NumberLiteral) || (source && pp_coverage(index->guards,source->invalid,region)==2))
            report(d,layer,"semantic.dfm_contour.source","Expected a uniform DFM ANALYZE or DFM DENSITY property grid");
        else if (source && pp_coverage(index->guards,source->valid,region)==2 && !equals(svrf_text(get(label,"value")),"DV"))
            report(d,label,"semantic.dfm_contour.property","Expected the DV property of the contour input");
    }
}

void check_dfm_spec_contour(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    SourcesByName index={.guards=guards,.capacity=svrf_count(statements)/8+64};
    pp_visit_configuration(d,statements,guards,root,collect_input,&index);
    if (index.buckets) pp_visit_configuration(d,statements,guards,root,check_source,&index);
}
