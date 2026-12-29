#include "internal.h"

enum { UNKNOWN, SOURCE, LAYOUT, TOL1, TOL2, EXTRA, PROC, ABSOLUTE, STRING_FIELD, CELL, NO_CELL, SCALE, UNITS, END };
static const char *const keys[]={NULL,"SOURCE","LAYOUT","TOLERANCE1","TOLERANCE2","EXTRA","COMPUTATION",
    "ABSOLUTE","STRING","CELL LIST","NO CELL LIST","SCALE","UNITS"};

int trace_option(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_ID) return UNKNOWN;
    if (at(p,i,"CELL")) return CELL;
    if (at(p,i,"NO")) return NO_CELL;
    if (at(p,i,"STRING")) return STRING_FIELD;
    if (at(p,i,"ABSOLUTE")) return ABSOLUTE;
    if (at(p,i,"SCALE")) return SCALE;
    if (at(p,i,"UNITS")) return UNITS;
    return UNKNOWN;
}

static V *atom(Parser *p,int numeric) {
    size_t i=nonl(p,p->i); Doc *d=p->d; Kind k=N_TraceName; V *value=NULL;
    if (i>=p->limit) syntax_at(p,i,lit("Expected TRACE PROPERTY value"));
    p->i=i+1;
    if (p->t[i].tag==T_ID) { k=numeric ? N_VarRef : N_TraceName; value=strv(d,raw(p,i)); }
    else if (p->t[i].tag==T_STR) { k=N_StringLiteral; value=strv(d,spelling(p,i)); }
    else if (p->t[i].tag==T_NUM) { k=N_NumberLiteral; value=numv(d,raw(p,i)); }
    else if (numeric && (at(p,i,"-") || at(p,i,"+"))) {
        size_t j=nonl(p,p->i);
        if (j>=p->limit || p->t[j].tag!=T_NUM) syntax_at(p,i,lit("Expected TRACE PROPERTY name or value"));
        p->i=j+1; k=N_NumberLiteral;
        value=numv(d,at(p,i,"-") ? join(d,lit("-"),raw(p,j)) : raw(p,j));
    } else syntax_at(p,i,lit("Expected TRACE PROPERTY name or value"));
    V *n=node(d,k,range(p,i,p->i));
    field(n,k==N_VarRef||k==N_TraceName ? "name" : "value",value);
    return n;
}

static int trace_head(const Parser *p,size_t i) {
    return at(p,i,"TRACE") && at(p,i+1,"PROPERTY");
}

static V *clause_value(Parser *p,int numeric) {
    size_t i=nonl(p,p->i);
    if (trace_option(p,i)) syntax_at(p,i,lit("Expected TRACE PROPERTY value"));
    return atom(p,numeric);
}

static V *parameter(Parser *p) {
    size_t i=nonl(p,p->i);
    if (!at(p,i,"(")) return NULL;
    size_t name=nonl(p,i+1);
    if (trace_head(p,name)) {
        p->recovery_stop=name;
        syntax_at(p,name,lit("Expected TRACE PROPERTY value"));
    }
    p->i=i+1; V *v=atom(p,0); i=nonl(p,p->i);
    if (trace_head(p,i)) p->recovery_stop=i;
    if (!(is_node(v,N_TraceName)||is_node(v,N_StringLiteral)) || !at(p,i,")"))
        syntax_at(p,i,lit("Expected one TRACE PROPERTY name in parentheses"));
    p->i=i+1; return v;
}

static void trace_word(Parser *p,const char *s) {
    size_t i=nonl(p,p->i);
    if (i>=p->limit || p->t[i].tag!=T_ID || !at(p,i,s))
        syntax_at(p,i,join(p->d,join(p->d,lit("Expected "),lit(s)),lit(" in TRACE PROPERTY")));
    p->i=i+1;
}

V *trace_property(Parser *p,size_t start) {
    Doc *d=p->d; expect(p,"PROPERTY");
    d->semantic_features|=HAS_RESULT_CONTROLS;
    V *n=node(d,N_TraceProperty,range(p,start,p->i)),*args=array_field(d,n,"args");
    size_t i=nonl(p,p->i),count=0; Str device=lit("");
    if (i<p->limit && trace_head(p,i)) {
        field(n,"device",strv(d,device));
        return n;
    }
    if (i<p->limit) {
        V *element=atom(p,0); device=raw(p,i); size_t open=nonl(p,p->i);
        if (at(p,i,"NO") && at(p,open,"("))
            syntax_at(p,open,lit("TRACE PROPERTY NO takes no arguments"));
        V *model=parameter(p);
        if (model) device=join(d,join(d,device,lit("(")),join(d,raw(p,nonl(p,open+1)),lit(")")));
        if (!raw_word_is(device,"NO")) {
            V *selector=node(d,N_DeviceSelector,range(p,i,p->i));
            field(selector,"component_type",element); field(selector,"component_subtype",model); field(n,"selector",selector);
        }
    }
    field(n,"device",strv(d,device));
    while ((i=nonl(p,p->i))<p->limit) {
        int k=trace_option(p,i); V *value=NULL,*param=NULL;
        if (at(p,i,"[")) {
            size_t depth=1,j=i+1;
            for (;j<p->limit && depth;j++) {
                if (at(p,j,"[")) depth++; else if (at(p,j,"]")) depth--;
            }
            if (depth) {
                /* Only an unmatched computation can expose a nested statement head. */
                for (size_t next=i+1;next<p->limit;next++)
                    if (trace_head(p,next)) { p->recovery_stop=next; break; }
                syntax_at(p,i,lit("Unclosed TRACE PROPERTY computation"));
            }
            if (nonl(p,i+1)==j-1) syntax_at(p,i,lit("Expected a TRACE PROPERTY computation inside brackets"));
            p->i=j; k=PROC;
            value=strv(d,sub((Str){d->src,d->size},p->t[i].a.byte,p->t[j-1].b.byte));
        } else if (k!=UNKNOWN) {
            p->i=i+1;
            if (k==CELL || k==NO_CELL) {
                if (k==NO_CELL) trace_word(p,"CELL");
                trace_word(p,"LIST"); value=clause_value(p,0);
            } else if (k==SCALE || k==UNITS) value=clause_value(p,k==SCALE);
        } else {
            k=count<4 ? SOURCE+(int)count : EXTRA;
            value=atom(p,count>=2); param=parameter(p); count++;
        }
        V *f=node(d,N_TraceField,range(p,i,p->i));
        field(f,"kind",strv(d,lit(keys[k]))); field(f,"value",value); field(f,"parameter",param); add(d,args,f);
    }
    return n;
}

#define issue(site,code,msg) diagnostic(d,"semantic.trace_property." code,lit(msg),SVRF_ERROR,svrf_value_span(site))

void validate_trace(Doc *d,V *n) {
    V *args=get(n,"args"),*seen[END]={0};
    Str device=svrf_text(get(n,"device"));
    if (!device.size) { issue(n,"missing_device","TRACE PROPERTY requires a device"); return; }
    V *selector=get(n,"selector");
    if (selector && is_node(get(selector,"component_type"),N_NumberLiteral))
        issue(get(selector,"component_type"),"name","Expected a TRACE PROPERTY name");
    if (raw_word_is(device,"NO")) {
        if (svrf_count(args)) issue(svrf_at(args,0),"disabled_args","TRACE PROPERTY NO takes no arguments");
        return;
    }
    if (!svrf_count(args)) { issue(n,"missing_args","TRACE PROPERTY requires both properties or a computation"); return; }
    int proc=0,rank=-1;
    for (size_t i=0;i<svrf_count(args);i++)
        proc|=equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),"COMPUTATION");
    static const int ranks[END]={-1,0,1,2,3,-1,0,4,4,5,5,6,7};
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i),*a=get(f,"value"); Str key=svrf_text(get(f,"kind")); int k;
        for (k=1;k<END && !equals(key,keys[k]);k++) {}
        if (k==END) continue;
        if (seen[k] || ((k==CELL||k==NO_CELL) && (seen[CELL]||seen[NO_CELL])))
            issue(f,"duplicate","Repeated TRACE PROPERTY field");
        seen[k]=f;
        if (k==EXTRA) issue(f,"extra","Unexpected TRACE PROPERTY argument");
        else if (ranks[k]<rank) issue(f,"order","TRACE PROPERTY field is out of order");
        else rank=ranks[k];
        if (proc && k!=PROC && k!=CELL) issue(f,"computation_option","Only CELL LIST may follow a trace computation");
        if ((k==SOURCE || k==LAYOUT || k==CELL || k==NO_CELL) && !is_node(a,N_TraceName) && !is_node(a,N_StringLiteral))
            issue(a,"name","Expected a TRACE PROPERTY name");
        if (k==TOL1 || k==TOL2 || k==SCALE) {
            double x;
            if ((!is_node(a,N_NumberLiteral) && !is_node(a,N_VarRef)) ||
                (known_scalar(d,a,&x) && (x<0 || (k==SCALE && x==0))))
                issue(a,"number","Expected a nonnegative tolerance or a positive scale factor");
        }
        if (k==UNITS && !is_node(a,N_StringLiteral)) issue(a,"units","UNITS requires a quoted label");
    }
    if (!proc && !seen[LAYOUT]) issue(n,"missing_args","TRACE PROPERTY needs both source and layout properties");
    if (seen[ABSOLUTE] && !seen[TOL1]) issue(seen[ABSOLUTE],"absolute","ABSOLUTE requires a tolerance");
    if (seen[STRING_FIELD] && (seen[TOL1] || get(seen[SOURCE],"parameter") || get(seen[LAYOUT],"parameter")))
        issue(seen[STRING_FIELD],"string","STRING excludes tolerance and SPICE parameters");
    if (seen[NO_CELL] && seen[TOL1]) issue(seen[NO_CELL],"no_cell","NO CELL LIST excludes tolerances");
    if (!!seen[SCALE]!=!!seen[UNITS]) issue(seen[SCALE]?seen[SCALE]:seen[UNITS],"scale_units","SCALE and UNITS must occur together");
}
