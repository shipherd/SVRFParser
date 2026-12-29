#include "measurement_fields.h"

enum { K_OPEN=1, K_SHORT, K_SPEC, K_EXCLUDING, K_R, K_D, K_INSIDE, K_METRIC,
       K_EXCLUDE, K_POLYGONAL, K_PORTS, K_GROUPED };
/* Stop variadic layer lists before CAF-only options too. */
static const char *const keys[]={
    "OPEN","SHORT","SPEC","EXCLUDING","R","D","INSIDE","METRIC",
    "EXCLUDE","POLYGONAL","PORTSLAYER","GROUPED","WINDOW","NUMWIN","RESULT","HIERARCHICAL",NULL
};
static const char op_name[]="DFM GCA";

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}

static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i);
    p->i=i+1;
}

static void layers(Parser *p,V *args,const char *owner,const char *label) {
    add(p->d,args,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,owner,label));
    while (!next_field_infix(p,keys)) {
        V *layer=measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,owner,NULL);
        if (!layer) break;
        add(p->d,args,layer);
    }
}

/* Match the name and quoting conventions of random spot fault declarations. */
static V *fault_name(Parser *p,int layer,const char *message) {
    static const char *const radius[]={"R",NULL};
    const char *const *reserved=layer ? keys : radius;
    Parser v; size_t i=field_peek(p,&v);
    if (!part(&v,i) || (v.t[i].tag==T_STR && !spelling(&v,i).size) ||
        field_definition(&v,i) || measure_key(&v,i,reserved) ||
        (v.t[i].tag==T_ID && !at(&v,i+1,":") && !at(&v,i+1,"::") &&
         (field_starts_statement(&v,i) || next_field_infix(p,reserved))))
        measure_issue(p,lit(message),i);
    claim_token(p,&v,name_end(&v,i)-1);
    p->i=i;
    Str text=name(p,!layer);
    int quoted=v.t[i].tag==T_STR;
    if (layer) {
        V *id=spelled_str(p->d,text,pack(p,i,p->i,0,0,0),range(p,i,p->i),quoted);
        return measure_item(p,N_LayerRef,"name",id,i);
    }
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",strv(p->d,text),i);
}

static int mode(Parser *p,V *op,V *mods) {
    Doc *d=p->d;
    Parser v; size_t i=peek(p,&v);
    if (measure_key(&v,i,keys)==K_SPEC) {
        consume(p,&v,i);
        V *args=list(d);
        add(d,args,fault_name(p,0,"Expected a specification name"));
        add(d,args,fault_name(p,0,"Expected a fault name"));
        V *spec=node(d,N_DfmClause,range(p,i,p->i));
        add(d,array_field(d,spec,"keywords"),strv(d,lit("SPEC")));
        field(spec,"arguments",args);
        add(d,mods,spec);
        return K_SPEC;
    }
    layers(p,get(op,"operands"),op_name,"an input layer");
    i=peek(p,&v);
    int k=measure_key(&v,i,keys);
    if ((k!=K_OPEN && k!=K_SHORT) || measure_next_infix(p,op_name,NULL))
        measure_issue(p,lit("DFM GCA requires OPEN or SHORT"),i);
    consume(p,&v,i);
    const char *kind=keys[k-1];
    if (field_take(p,"EXCLUDING")) {
        measure_require(p,k==K_OPEN ? "SHORT" : "OPEN","EXCLUDING");
        kind=k==K_OPEN ? "OPEN EXCLUDING SHORT" : "SHORT EXCLUDING OPEN";
        k=K_EXCLUDING;
    }
    add(d,mods,measure_option(p,kind,list(d),i));
    return k;
}

static V *option(Parser *p,int k,size_t start) {
    static const char *const metrics[]={"SQUARE","OCTAGONAL",NULL};
    static const char *const regions[]={"EXTENT","LAYER",NULL};
    Doc *d=p->d;
    const char *kind=keys[k-1];
    V *args=list(d);
    if (k==K_R || k==K_D) {
        add(d,args,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,kind,"a numeric value"));
    } else if (k==K_INSIDE) {
        measure_require(p,"OF",kind);
        /* EXTENT can look like the start of a separate same-line operation. */
        Parser v; size_t i=peek(p,&v);
        int region=measure_key(&v,i,regions);
        if (region) consume(p,&v,i);
        if (region==1) kind="INSIDE OF EXTENT";
        else if (region==2) {
            kind="INSIDE OF LAYER";
            layers(p,args,kind,"an extent layer");
        } else {
            kind="INSIDE OF";
            measure_window_coords(p,args,keys);
        }
    } else if (k==K_METRIC) {
        Parser v; size_t i=field_peek(p,&v);
        int metric=measure_key(&v,i,metrics);
        if (!metric) measure_issue(p,lit("METRIC requires OCTAGONAL or SQUARE"),i);
        consume(p,&v,i);
        kind=metric==1 ? "METRIC SQUARE" : "METRIC OCTAGONAL";
    } else if (k==K_EXCLUDE) {
        measure_require(p,"FAULTS",kind);
        measure_require(p,"BETWEEN",kind);
        kind="EXCLUDE FAULTS BETWEEN";
        add(d,args,fault_name(p,1,"Expected an exclusion layer"));
        if (!field_take(p,"&")) measure_issue(p,lit("Expected '&' in fault definition"),SIZE_MAX);
        add(d,args,operation_clause(p,p->i-1,p->i));
        add(d,args,fault_name(p,1,"Expected an exclusion layer"));
    } else if (k==K_PORTS) {
        add(d,args,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,kind,"a port layer"));
        Parser v; size_t i=peek(p,&v);
        if (measure_key(&v,i,keys)==K_GROUPED && !measure_next_infix(p,kind,NULL)) {
            consume(p,&v,i);
            measure_require(p,"BY","GROUPED");
            V *group=list(d);
            add(d,group,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,"GROUPED BY","a group layer"));
            add(d,args,measure_option(p,"GROUPED BY",group,i));
        }
    }
    return measure_option(p,kind,args,start);
}

static void invalid_option(Parser *p,const Parser *view,size_t i,int k) {
    /* A rejected option can straddle the generic window, e.g. INSIDE OF LAYER. */
    size_t end=i+1;
    while (end<view->limit) {
        Tag tag=view->t[end].tag;
        if (tag==T_NL || tag==T_END || tag==T_PP || tag==T_AT || field_definition(view,end) ||
            at(view,end,"}") || at(view,end,")") || at(view,end,"]")) break;
        end++;
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,join(p->d,lit("Unexpected or repeated DFM GCA option "),lit(keys[k-1])));
}

void dfm_gca(Parser *p,V *op) {
    V *mods=get(op,"modifiers");
    int failure=mode(p,op,mods);
    Parser v; size_t i=peek(p,&v);
    if (measure_key(&v,i,keys)!=K_R || measure_next_infix(p,op_name,NULL))
        measure_issue(p,lit("DFM GCA requires R and a defect radius"),i);
    consume(p,&v,i);
    add(p->d,mods,option(p,K_R,i));
    int allowed[K_GROUPED+1]={0};
    allowed[K_D]=allowed[K_INSIDE]=allowed[K_METRIC]=1;
    allowed[K_EXCLUDE]=allowed[K_POLYGONAL]=failure==K_SHORT;
    allowed[K_PORTS]=failure==K_OPEN;
    for (;;) {
        i=peek(p,&v);
        int k=measure_key(&v,i,keys);
        if (!k || measure_next_infix(p,op_name,NULL)) break;
        size_t end=i;
        if ((k==K_INSIDE && !at(&v,nonl(&v,i+1),"OF")) || (k==K_EXCLUDE && manual_at(&v,i,&end))) break;
        if (k>=K_GROUPED || !allowed[k]) invalid_option(p,&v,i,k);
        consume(p,&v,i);
        add(p->d,mods,option(p,k,i));
        if (k!=K_EXCLUDE && k!=K_PORTS) allowed[k]=0;
    }
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
