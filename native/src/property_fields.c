#include "measurement_fields.h"
#include "pp_guards.h"

static void push_field(Doc *d,PropertyStack *s,V *v,Str parent,int in_string,PPRegion *r) {
    if (!v || !r) return;
    if (s->used==s->cap) {
        s->cap=s->cap ? doubled(d,s->cap,sizeof(PropertyVisit)) : 8;
        temp_resize(d,s->mem,s->cap*sizeof(PropertyVisit));
    }
    ((PropertyVisit *)s->mem->data)[s->used++]=(PropertyVisit){v,parent,in_string,r};
}

/* Both formula checks must see the same reachable calls and the same argument context. */
int next_formula_call(Doc *d,PropertyStack *s,PPIndex *guards,PropertyVisit *call) {
    Str none={0};
    while (s->used) {
        PropertyVisit t=((PropertyVisit *)s->mem->data)[--s->used];
        V *v=t.value,*children=NULL; Str parent=none; int in_string=t.in_string;
        if (is_node(v,N_FuncCall)) {
            children=get(v,"args"); parent=svrf_text(get(v,"name")); in_string|=equals(parent,"VSTRING");
        } else if (v->type==SVRF_ARRAY) children=v;
        else if (is_node(v,N_DfmPropertyDefinition)) push_field(d,s,get(v,"expression"),none,in_string,t.region);
        else if (is_node(v,N_DfmSelectClause)) children=get(v,"properties");
        else if (is_node(v,N_DfmFormulaChoice)) {
            push_field(d,s,(V *)svrf_at(get(v,"else_body"),0),t.parent,in_string,pp_arm(guards,t.region,v,0));
            push_field(d,s,(V *)svrf_at(get(v,"then_body"),0),t.parent,in_string,pp_arm(guards,t.region,v,1));
        } else if (is_node(v,N_BracketExpr)) children=get(v,"items");
        else if (is_node(v,N_ConstrainedExpr)) push_field(d,s,get(v,"expr"),none,in_string,t.region);
        else if (is_node(v,N_BinaryOp)) {
            push_field(d,s,get(v,"right"),none,in_string,t.region); push_field(d,s,get(v,"left"),none,in_string,t.region);
        } else if (is_node(v,N_UnaryOp)) push_field(d,s,get(v,"operand"),none,in_string,t.region);
        for (size_t j=svrf_count(children);j;j--) push_field(d,s,(V *)svrf_at(children,j-1),parent,in_string,t.region);
        if (is_node(v,N_FuncCall)) { *call=t; return 1; }
    }
    return 0;
}
void begin_formula(Doc *d,PropertyStack *stack,V *root,PPRegion *region) {
    if (!stack->mem) stack->mem=temp_new(d);
    push_field(d,stack,root,(Str){0},0,region);
}

static const PropertyFunction functions[]={
#include "property_functions.inc"
};
const PropertyFunction *property_function(Str name) {
    size_t lo=0,hi=sizeof(functions)/sizeof(*functions);
    while (lo<hi) {
        size_t m=lo+(hi-lo)/2;
        Str key=lit(functions[m].name);
        int c=memcmp(name.data,key.data,name.size<key.size ? name.size : key.size);
        if (!c && key.size==name.size) return &functions[m];
        if (c<0 || (!c && name.size<key.size)) hi=m;
        else lo=m+1;
    }
    return NULL;
}

V *property_layer_name(Parser *p) {
    size_t a=p->i,end=name_end(p,a),last=end-1,sep=last;
    while (sep>a && p->t[sep-1].tag==T_NL) sep--;
    int derived=sep>a && at(p,sep-1,":") && p->t[last].tag==T_ID &&
        (at(p,last,"EDGE") || at(p,last,"EXTENT") || at(p,last,"EXTENT_EDGE"));
    size_t base_end=derived ? sep-1 : end;
    while (base_end>a+1 && p->t[base_end-1].tag==T_NL) base_end--;
    int literal=p->t[a].tag==T_STR && base_end==a+1;
    V *base=node(p->d,literal ? N_StringLiteral : N_LayerRef,range(p,a,base_end));
    field(base,literal ? "value" : "name",strv(p->d,pack(p,a,base_end,0,1,1)));
    p->i=end;
    if (!derived) return base;
    V *v=node(p->d,N_DfmLayerDerivation,range(p,a,end));
    field(v,"layer",base); field(v,"kind",strv(p->d,spelling(p,last))); return v;
}

int property_control(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_PP && (at(p,i,"#IFDEF") || at(p,i,"#IFNDEF") || at(p,i,"#IFDEF_EXP"));
}
V *property_choice(Parser *p) {
    Doc *d=p->d; size_t a=p->i++;
    V *header=pp_named_header(p,a,line_end(p,p->i),0);
    if (!svrf_text(get(header,"name")).size) measure_issue(p,lit("A property expression conditional requires a symbol"),a);
    V *n=node(d,N_DfmFormulaChoice,range(p,a,p->i));
    field(n,"name",get(header,"name")); field(n,"value",get(header,"value"));
    field(n,"negated",get(header,"negated")); field(n,"expression_test",boolv(at(p,a,"#IFDEF_EXP")));
    for (int i=0;i<2;i++) {
        const char *close=i ? "#ENDIF" : "#ELSE";
        V *arm=array_field(d,n,i ? "else_body" : "then_body");
        add(d,arm,expr(p,0,PROPERTY_VALUE)); p->i=nonl(p,p->i);
        if (!take(p,close)) measure_issue(p,join(d,join(d,lit("Expected "),lit(close)),lit(" after property expression")),p->i);
        if (p->i<p->limit && p->t[p->i].tag!=T_NL)
            measure_issue(p,join(d,lit("Unexpected text after "),lit(close)),p->i);
    }
    ((Node *)n)->span=range(p,a,p->i); return n;
}

V *property_atom(Parser *p) {
    Doc *d=p->d; size_t a=p->i;
    V *v=property_layer_name(p);
    if (!is_node(v,N_LayerRef) || !field_take(p,"(")) return v;
    V *name=get(v,"name"),*args=list(d);
    if (equals(svrf_text(name),"NIPROPERTY")) d->semantic_features|=NEED_VIRTUAL_PROPERTY_LAYER;
    const PropertyFunction *fn=property_function(svrf_text(name));
    while (!field_take(p,")")) {
        p->i=nonl(p,p->i);
        size_t end=p->i;
        if (fn && fn->label_index>=0 && (size_t)fn->label_index==svrf_count(args) &&
            end<p->limit && (p->t[end].tag==T_ID || p->t[end].tag==T_NUM || at(p,end,"+") || at(p,end,"-"))) {
            end++;
            while (end<p->limit && p->t[end-1].b.byte==p->t[end].a.byte &&
                   (p->t[end].tag==T_ID || p->t[end].tag==T_NUM || at(p,end,":") || at(p,end,"::") ||
                    at(p,end,".") || at(p,end,"-") || at(p,end,"+"))) end++;
        }
        size_t next=nonl(p,end);
        if (end!=p->i && (at(p,next,",") || at(p,next,")"))) {
            V *arg=node(d,N_StringLiteral,range(p,p->i,end));
            field(arg,"value",strv(d,pack(p,p->i,end,0,0,0))); add(d,args,arg); p->i=end;
        } else add(d,args,expr(p,0,PROPERTY_VALUE));
        if (!field_take(p,",")) {
            if (!field_take(p,")")) measure_issue(p,lit("Expected comma or ) in DFM property function"),SIZE_MAX);
            break;
        }
        Parser view; size_t i=field_peek(p,&view);
        if (at(&view,i,")")) measure_issue(p,lit("Expected a DFM function argument after comma"),i);
    }
    v=node(d,N_FuncCall,range(p,a,p->i)); field(v,"name",name); field(v,"args",args); return v;
}

V *property_definition(Parser *p,const char *const heads[]) {
    Doc *d=p->d; Parser view;
    size_t start=p->i++,a=field_peek(p,&view),end=a+1;
    if (!part(&view,a) && !at(&view,a,"+") && !at(&view,a,"-"))
        measure_issue(p,lit("Expected a DFM property name"),a);
    if (view.t[a].tag!=T_STR) {
        while (end<view.limit && view.t[end].tag!=T_NL && view.t[end].tag!=T_PP && view.t[end].tag!=T_AT &&
               !at(&view,end,"=") && !at(&view,end,"[") && !at(&view,end,"]") && !at(&view,end,"{") &&
               !at(&view,end,"}") && view.t[end-1].b.byte==view.t[end].a.byte) end++;
    }
    claim_token(p,&view,end-1); p->i=end;
    V *name=node(d,N_StringLiteral,range(p,a,end));
    field(name,"value",strv(d,p->t[a].tag==T_STR ? spelling(p,a) : pack(p,a,end,0,0,0)));
    if (!field_take(p,"=")) measure_issue(p,lit("DFM property name requires ="),SIZE_MAX);
    size_t rhs=field_peek(p,&view);
    if (rhs>=view.limit || at(&view,rhs,"]") || at(&view,rhs,"}") || (view.t[rhs].tag==T_PP && !property_control(&view,rhs)))
        measure_issue(p,lit("DFM property requires an expression"),rhs);
    V *value=expr(p,0,PROPERTY_VALUE);
    if (!field_take(p,"]")) measure_issue(p,lit("DFM property expression requires ]"),SIZE_MAX);
    int negated=field_take(p,"!");
    V *cs=list(d); measure_bounds(p,cs,heads,"DFM property",MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
    int absolute=field_take(p,"ABSOLUTE");
    if ((negated || absolute) && !svrf_count(cs)) measure_issue(p,lit("DFM property requires a constraint"),SIZE_MAX);
    V *tol=absolute ? measure_arg(p,heads,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,NULL,NULL) : NULL;
    V *v=node(d,N_DfmPropertyDefinition,range(p,start,p->i));
    field(v,"name",name); field(v,"expression",value); field(v,"negated",boolv(negated));
    field(v,"constraints",cs); field(v,"absolute",boolv(absolute)); field(v,"tolerance",tol); return v;
}
