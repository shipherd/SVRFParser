#include "measurement_fields.h"

enum { OR_SUM=1, OR_MINIMUM, OR_MAXIMUM, OR_AVERAGE, OR_REPRESENT, OR_VECTOR,
       OR_ONTO, OR_EDGE, OR_CLUSTER, OR_CONFLICTS, OR_BOTH, OR_FULLMATCH, OR_STRICT };
static const char *const words[]={"SUM","MINIMUM","MAXIMUM","AVERAGE","REPRESENT","VECTOR",
    "ONTO","EDGE","CLUSTER","CONFLICTS","BOTH","FULLMATCH","STRICT",NULL};

static int peek(Parser *p,Parser *view,size_t *i) {
    operation_lookahead(p,view);
    *i=nonl(view,p->i);
    int key=measure_key(view,*i,words);
    return key && *i!=p->i && infix_line(view,*i) ? 0 : key;
}

static V *option(Parser *p,Parser *view,size_t i,int key) {
    claim_token(p,view,i); p->i=i+1;
    V *args=list(p->d);
    if (key==OR_EDGE) {
        size_t j; int child;
        while ((child=peek(p,view,&j))==OR_CONFLICTS || child==OR_BOTH)
            add(p->d,args,option(p,view,j,child));
    }
    return measure_option(p,words[key-1],args,i);
}

void dfm_or(Parser *p,V *op) {
    Doc *d=p->d; V *inputs=get(op,"operands"),*fields=get(op,"modifiers");
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    Parser view; size_t i; int key;
    if (peek(p,&view,&i)==OR_ONTO) add(d,fields,option(p,&view,i,OR_ONTO));
    add(d,inputs,measure_arg(p,words,LAYER,35,MEASURE_KEEP_NEXT,"DFM OR","an input layer"));
    V *layer;
    while ((layer=measure_arg(p,words,LAYER,35,MEASURE_KEEP_NEXT,"DFM OR",NULL))) add(d,inputs,layer);
    while ((key=peek(p,&view,&i))) {
        if (key==OR_ONTO) measure_issue(p,lit("ONTO must precede the DFM OR inputs"),i);
        if (key==OR_CONFLICTS || key==OR_BOTH)
            measure_issue(p,join(d,lit(words[key-1]),lit(" requires EDGE")),i);
        add(d,fields,option(p,&view,i,key));
    }
    measure_no_extra_field(p,"DFM OR");
    measure_resume(p);
}

int dfm_or_keyword(Str key) {
    for (int i=0;words[i];i++) if (equals(key,words[i])) return i+1;
    return 0;
}

enum { UNKNOWN_TYPE, NUMBER_TYPE, STRING_TYPE, NET_TYPE, VECTOR_TYPE, VNET_TYPE, VSTRING_TYPE };
static int property_type(V *value) {
    if (is_node(value,N_NumberLiteral)) return NUMBER_TYPE;
    if (is_node(value,N_StringLiteral)) return STRING_TYPE;
    if (!is_node(value,N_FuncCall)) return UNKNOWN_TYPE;
    Str name=svrf_text(get(value,"name"));
    if (equals(name,"VECTOR")) return VECTOR_TYPE;
    if (equals(name,"VNETID")) return VNET_TYPE;
    if (equals(name,"VSTRING")) return VSTRING_TYPE;
    if (equals(name,"NETID") || equals(name,"GLOBALNETID") || equals(name,"NONETID")) return NET_TYPE;
    if (equals(name,"EMPTYSTRING") || equals(name,"SPROPERTY") || equals(name,"PSPROPERTY")) return STRING_TYPE;
    if (equals(name,"AREA") || equals(name,"PERIMETER") || equals(name,"LENGTH") ||
        equals(name,"COUNT") || equals(name,"PROPERTY")) return NUMBER_TYPE;
    return UNKNOWN_TYPE;
}

typedef struct { Str name; int type; } OrProperty;
typedef struct { OrProperty *items; size_t count; } OrSignature;

static int by_name(const void *a,const void *b) {
    Str x=((const OrProperty *)a)->name,y=((const OrProperty *)b)->name;
    if (x.size!=y.size) return x.size<y.size ? -1 : 1;
    return x.size ? memcmp(x.data,y.data,x.size) : 0;
}

/* Compare only closed property sets. Unknown types do not imply a mismatch. */
static int mismatch(Doc *d,OrSignature *known,V *source) {
    V *ms=get(source,"modifiers");
    size_t n=0;
    OrProperty *items=alloc_array(d,svrf_count(ms)+1,sizeof(*items));
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i);
        if (!is_node(f,N_DfmPropertyDefinition)) {
            Str key=svrf_text(get(f,"kind"));
            if (equals(key,"PRESERVE") || equals(key,"BY NET") || equals(key,"BY CELL") ||
                equals(key,"ACCUMULATE")) return 0;
            continue;
        }
        Str name=svrf_text(get(get(f,"name"),"value"));
        if (equals(name,"-") || (name.size && name.data[0]=='+')) continue;
        if (name.size && memchr(name.data,'$',name.size)) return 0;
        items[n++]=(OrProperty){name,property_type(get(f,"expression"))};
    }
    qsort(items,n,sizeof(*items),by_name);
    for (size_t i=1;i<n;i++) if (equal(items[i-1].name,items[i].name)) return 0;
    if (!known->items) { *known=(OrSignature){items,n}; return 0; }
    if (known->count!=n) return 1;
    for (size_t i=0;i<n;i++) {
        OrProperty *p=known->items+i;
        if (!equal(p->name,items[i].name) || (p->type && items[i].type && p->type!=items[i].type)) return 1;
        if (items[i].type) p->type=items[i].type;
    }
    return 0;
}

#define BIT(k) (1u<<(k))
#define issue(site,code,message) do { valid=0; if (report) diagnostic(d,"semantic.dfm_or." code,lit(message),SVRF_ERROR,svrf_value_span(site)); } while (0)
GridKind dfm_or_result(Doc *d,V *op,DfmOrInput input,void *ctx,int report) {
    V *inputs=get(op,"operands"),*fields=get(op,"modifiers");
    const V *strict=NULL;
    unsigned flags=0,seen=0;
    int valid=1,method=0,mode=0;
    for (size_t i=0;i<svrf_count(fields);i++)
        flags|=BIT(dfm_or_keyword(svrf_text(svrf_field(svrf_at(fields,i),"kind"))));
    for (size_t i=0;i<svrf_count(fields);i++) {
        const V *f=svrf_at(fields,i);
        int key=dfm_or_keyword(svrf_text(svrf_field(f,"kind")));
        if (key==OR_STRICT && report && svrf_count(inputs)>1) strict=f;
        if (seen&BIT(key)) issue(f,"duplicate","Repeated DFM OR option");
        else if (key>=OR_SUM && key<=OR_VECTOR) {
            if (method) issue(f,"merge","Choose one DFM OR merge method");
            method=key;
        } else if (key>=OR_ONTO && key<=OR_CLUSTER) {
            if (mode) issue(f,"mode","Choose one of ONTO, EDGE or CLUSTER");
            else if (key==OR_ONTO && svrf_count(inputs)<2)
                issue(f,"layers","DFM OR ONTO requires at least two input layers");
            mode=key;
        } else if (key==OR_FULLMATCH && !(flags&(BIT(OR_ONTO)|BIT(OR_CLUSTER))))
            issue(f,"fullmatch","FULLMATCH requires ONTO or CLUSTER");
        if (key==OR_EDGE) {
            const V *args=svrf_field(f,"arguments");
            for (size_t j=1;j<svrf_count(args);j++)
                issue(svrf_at(args,j),"edge","Choose only one EDGE qualifier");
        }
        seen|=BIT(key);
    }
    if (!valid) return GRID_UNKNOWN;
    OrSignature known={0};
    int different=0;
    GridKind result=mode==OR_EDGE ? GRID_EDGE : mode==OR_CLUSTER ? GRID_ERROR : GRID_POLYGON;
    for (size_t i=0;i<svrf_count(inputs);i++) {
        V *layer=(V *)svrf_at(inputs,i);
        GridKind kind;
        V *source=input(ctx,layer,&kind,strict!=NULL);
        if (strict && source && !different) different=mismatch(d,&known,source);
        if (kind==GRID_ORIGINAL) kind=GRID_POLYGON;
        if (kind==GRID_INVALID) issue(layer,"layer_kind","Invalid original layer number");
        else if (mode==OR_ONTO) {
            if (!i) result=kind;
        } else if (kind!=GRID_UNKNOWN && result!=GRID_EDGE && kind!=result)
            issue(layer,"layer_kind",result==GRID_ERROR ? "CLUSTER requires derived error layers" :
                  "DFM OR requires polygon layers without ONTO, EDGE or CLUSTER");
    }
    if (valid && different)
        diagnostic(d,"semantic.dfm_or.strict",lit("DFM OR STRICT inputs have different properties"),
                   d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(strict));
    return valid ? result : GRID_UNKNOWN;
}
