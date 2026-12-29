#include "measurement_fields.h"

static const char *const heads[]={"INTERSECTING","OVERLAP","ABUT","SINGULAR","EXACT","MULTI","NOMULTI",
    "NOPUSH","REGION","UNMERGED","FULLMATCH","PRESERVE","GLOBALXY","CORNER","NODAL","SELECT","ABSOLUTE",NULL};
static const char *const operation_name="DFM PROPERTY SELECT SECONDARY";

static int wrapped_statement(const Parser *p,const Parser *view,size_t i) {
    return i!=p->i && !at(view,i+1,":") && !at(view,i+1,"::") && field_starts_statement(view,i);
}

static void properties(Parser *p,V *out) {
    Parser view; size_t i;
    while (i=field_peek(p,&view), at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i; add(p->d,out,property_definition(p,heads));
    }
}

void dfm_select(Parser *p,V *op) {
    Doc *d=p->d; Parser view;
    V *layers=get(op,"operands"),*ms=get(op,"modifiers");
    for (;;) {
        size_t i=field_peek(p,&view);
        if (measure_key(&view,i,heads) || (!part(&view,i) && !at(&view,i,"(") && !at(&view,i,"$")) ||
            field_definition(&view,i) || wrapped_statement(p,&view,i)) break;
        add(d,layers,measure_arg(p,heads,LAYER,50,0,operation_name,"an input layer"));
    }
    if (!svrf_count(layers)) measure_issue(p,lit("DFM PROPERTY SELECT SECONDARY requires an input layer"),SIZE_MAX);
    for (;;) {
        size_t i=field_peek(p,&view); int k=measure_key(&view,i,heads);
        if (!k || at(&view,i,"SELECT") || at(&view,i,"ABSOLUTE")) break;
        const char *key=heads[k-1]; claim_token(p,&view,i); p->i=i+1;
        if (!strcmp(key,"ABUT")) { measure_require(p,"ALSO","ABUT"); key="ABUT ALSO"; }
        add(d,ms,measure_option(p,key,list(d),i));
    }
    properties(p,ms);
    size_t s=field_peek(p,&view);
    if (!field_take(p,"SELECT")) measure_issue(p,lit("DFM PROPERTY SELECT SECONDARY requires a SELECT clause"),s);
    size_t i=field_peek(p,&view);
    measure_next_infix(p,"SELECT","an input layer name");
    if (!part(&view,i) || measure_key(&view,i,heads) || field_definition(&view,i) ||
        wrapped_statement(p,&view,i)) measure_issue(p,lit("SELECT requires an input layer name"),i);
    size_t end=name_end(&view,i);
    claim_token(p,&view,end-1); p->i=i;
    V *target=property_layer_name(p);
    i=field_peek(p,&view);
    int nomulti=at(&view,i,"NOMULTI") && measure_key(&view,i,heads) &&
        !measure_next_infix(p,operation_name,NULL) && field_take(p,"NOMULTI");
    V *ps=list(d); properties(p,ps);
    V *clause=node(d,N_DfmSelectClause,range(p,s,p->i)); field(clause,"target",target);
    field(clause,"nomulti",boolv(nomulti)); field(clause,"properties",ps); add(d,ms,clause);
    i=field_peek(p,&view);
    if (measure_key(&view,i,heads) && !measure_next_infix(p,operation_name,NULL))
        measure_issue(p,lit("Unexpected or repeated DFM selection clause or option"),i);
    measure_no_extra_field(p,operation_name);
    measure_resume(p);
}

static void issue(Doc *d,V *n,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(n));
}

enum { INTERSECT=1u,OVER=2u,ABUT=4u,SINGULAR=8u,EXACT=16u,MULTI=32u,NOMULTI=64u,NOPUSH=128u,
       REGION=256u,UNMERGED=512u,FULLMATCH=1024u,PRESERVE=2048u,GLOBALXY=4096u,CORNER=8192u,NODAL=16384u };
static unsigned option_flag(const V *n) {
    Str k=svrf_text(svrf_field(n,"kind"));
    if (equals(k,"ABUT ALSO")) return ABUT;
    for (unsigned i=0;heads[i];i++) if (equals(k,heads[i])) return 1u<<i;
    return 0;
}
void validate_dfm_select(Doc *d,V *op,V *macro) {
    V *layers=get(op,"operands"),*clauses=get(op,"modifiers"),*select=NULL;
    size_t count=svrf_count(layers),nc=svrf_count(clauses); unsigned all=0,seen=0;
    for (size_t i=0;i<nc;i++) {
        V *v=(V *)svrf_at(clauses,i);
        if (is_node(v,N_DfmSelectClause)) select=v;
        else if (is_node(v,N_GeometryOption)) all|=option_flag(v);
    }
    if (!select || !count) { issue(d,op,"semantic.select.incomplete","Expected an input layer and a SELECT clause"); return; }
    V *target=get(select,"target"); int derived=is_node(target,N_DfmLayerDerivation);
    V *base=derived ? get(target,"layer") : target;
    LayerOperandKey key=layer_operand_key(d,base);
    if (key.name.size) {
        int found=0,dynamic=0,primary=0,formal=0;
        for (size_t i=0;i<count;i++) {
            LayerOperandKey input=layer_operand_key(d,svrf_at(layers,i));
            if (!input.name.size) dynamic=1;
            else if (input.number==key.number && equal(input.name,key.name)) { found=1; if (!i) primary=1; }
        }
        V *params=get(macro,"params");
        for (size_t i=0;i<svrf_count(params);i++) if (equal(svrf_text(svrf_at(params,i)),key.name)) formal=1;
        if (primary && !derived) issue(d,base,"semantic.select.derivation","Selecting the primary layer requires a derivation");
        else if (!formal && !dynamic && !found) issue(d,base,"semantic.select.target","SELECT must name an input layer");
    }
    const unsigned overlap_only=ABUT|SINGULAR|EXACT|MULTI|NOMULTI|NOPUSH|REGION|UNMERGED|FULLMATCH;
    for (size_t i=0;i<nc;i++) {
        V *v=(V *)svrf_at(clauses,i);
        if (!is_node(v,N_GeometryOption)) continue;
        unsigned k=option_flag(v); const char *problem=NULL;
        if (seen&k) problem="Repeated clustering option";
        else if (k==NODAL) problem="NODAL is not supported by this operation";
        else if (k==PRESERVE && (count==1 || derived)) problem="PRESERVE requires multiple layers and selection without derivation";
        else if (count==1 && !(k&(UNMERGED|GLOBALXY|CORNER))) problem="Invalid single-layer clustering option";
        else if (count!=1 && k==CORNER) problem="CORNER requires a single input layer";
        else if (count!=1 && (k&overlap_only) && !(all&OVER)) problem="This clustering option requires OVERLAP";
        else if (k==SINGULAR && !(all&ABUT)) problem="SINGULAR requires ABUT ALSO";
        else if (((k&(OVER|INTERSECT)) && (seen&(OVER|INTERSECT))) || ((k&(MULTI|NOMULTI)) && (seen&(MULTI|NOMULTI))) ||
                 (k==REGION && (seen&(EXACT|FULLMATCH))) || ((k&(EXACT|FULLMATCH)) && (seen&REGION)))
            problem="Incompatible clustering options";
        if (problem) issue(d,v,"semantic.select.option",problem);
        seen|=k;
    }
}
