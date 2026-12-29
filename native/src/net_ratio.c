#include "measurement_fields.h"

static const char *const keys[]={"RDB","ACCUMULATE","MAG","BY","DETAILED","MAXIMUM","INSIDE","UNIQUE",NULL};
enum { RR_RDB=1, RR_ACCUMULATE, RR_MAG, RR_BY, RR_DETAILED, RR_MAXIMUM, RR_INSIDE, RR_UNIQUE };

int ratio_variant(Str op) {
    if (equals(op,"NET AREA RATIO")) return 1;
    if (equals(op,"NET AREA RATIO ACCUMULATE")) return 2;
    return equals(op,"NET AREA RATIO COUPLED") ? 3 : 0;
}
static V *layer_name(Parser *p) {
    Parser v; size_t i=field_peek(p,&v);
    if (!part(&v,i) || measure_key(&v,i,keys) || field_definition(&v,i) ||
        (i && v.t[i-1].tag==T_NL && infix_line(&v,i)) ||
        (v.t[i].tag==T_ID && !at(&v,i+1,":") && !at(&v,i+1,"::") && field_starts_statement(&v,i))) return NULL;
    size_t end=name_end(&v,i); claim_token(p,&v,end-1); p->i=i;
    Str id=name(p,0); int quoted=v.t[i].tag==T_STR && end==i+1;
    return measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",strv(p->d,id),i);
}
static const char *const qualifiers[]={"SCALE","COUNT","PERIMETER",NULL},*const over_word[]={"OVER",NULL};
static int qualifier(const Parser *p,size_t i) {
    int k=measure_key(p,i,qualifiers);
    size_t j=nonl(p,i+1);
    return k && at(p,j,k==1 ? "BY" : "ONLY") && !field_definition(p,j) ? k : 0;
}
int ratio_input(Parser *p,V *args) {
    Doc *d=p->d; Parser v; size_t start=field_peek(p,&v),i=start;
    int over=measure_key(&v,i,over_word),k;
    if (over) i=nonl(&v,i+1);
    V *layer=NULL,*scale=NULL,*mode=NULL;
    if (!part(&v,i)) {
        if (!over) return 0;
        claim_token(p,&v,start); p->i=start+1;
        layer=measure_arg(p,keys,LAYER,50,0,"Ratio OVER","a denominator layer");
    } else {
        size_t end=name_end(&v,i);
        if (!over && !qualifier(&v,nonl(&v,end))) return 0;
        if (field_definition(&v,i) || measure_key(&v,i,keys) || measure_key(&v,i,over_word)) {
            if (over) { claim_token(p,&v,start); p->i=start+1; measure_issue(p,lit("Ratio OVER requires a denominator layer"),i); }
            return 0;
        }
        claim_token(p,&v,end-1); p->i=i; Str id=name(p,0);
        int quoted=v.t[i].tag==T_STR && end==i+1,number=v.t[i].tag==T_NUM && end==i+1;
        layer=measure_item(p,number ? N_NumberLiteral : quoted ? N_StringLiteral : N_LayerRef,
                   number || quoted ? "value" : "name",number ? numv(d,id) : strv(d,id),i);
    }
    while (i=field_peek(p,&v),(k=qualifier(&v,i))!=0) {
        claim_token(p,&v,i); p->i=i+1;
        if (k==1) {
            if (scale) measure_issue(p,lit("Repeated ratio SCALE BY"),i);
            measure_require(p,"BY","SCALE"); scale=measure_value(p);
        } else {
            if (mode) measure_issue(p,lit("Conflicting ratio measurement modes"),i);
            measure_require(p,"ONLY",qualifiers[k-1]); mode=strv(d,lit(k==2 ? "COUNT ONLY" : "PERIMETER ONLY"));
        }
    }
    V *input=measure_item(p,N_RatioInput,"layer",layer,start);
    field(input,"over",boolv(over)); field(input,"scale",scale); field(input,"mode",mode);
    add(d,args,input); return 1;
}
static V *report_maximum(Parser *p) {
    measure_guard_count(p,keys,"Ratio MAXIMUM");
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,"Ratio MAXIMUM","a numeric value");
}

static V *report(Parser *p,size_t start) {
    Doc *d=p->d; Parser v; int only=field_take(p,"ONLY");
    size_t i=field_peek(p,&v); V *fields=list(d);
    if (i<p->n && p->t[i].tag==T_PP)
        return measure_option(p,only ? "RDB ONLY" : "RDB",fields,start);
    V *file=measure_key(&v,i,keys) ? NULL : field_literal(p,NULL,1);
    if (!file) measure_issue(p,lit("Ratio RDB requires an output filename"),i);
    V *dest=measure_item(p,N_StringLiteral,"value",strv(d,svrf_text(file)),i);
    for (;;) {
        i=field_peek(p,&v); int k=measure_key(&v,i,keys);
        if (k==RR_MAG) {
            claim_token(p,&v,i); p->i=i+1; V *args=list(d);
            add(d,args,measure_arg(p,keys,SCALAR,35,1,"Ratio MAG","a numeric value"));
            add(d,fields,measure_option(p,"MAG",args,i));
        } else if (k==RR_BY && at(&v,nonl(&v,i+1),"LAYER") && !field_definition(&v,nonl(&v,i+1))) {
            claim_token(p,&v,i); p->i=i+1; measure_require(p,"LAYER","BY");
            const char *key=field_take(p,"DETAILED") ? "BY LAYER DETAILED" : "BY LAYER";
            add(d,fields,measure_option(p,key,list(d),i));
        } else {
            V *layer=layer_name(p),*maximum=NULL;
            if (!layer) break;
            if (field_take(p,"MAXIMUM")) maximum=report_maximum(p);
            V *v2=measure_item(p,N_RatioReportLayer,"layer",layer,i); field(v2,"maximum",maximum); add(d,fields,v2);
        }
    }
    V *r=measure_item(p,N_RatioReport,"destination",dest,start);
    field(r,"only",boolv(only)); field(r,"fields",fields); return r;
}

int ratio_field(Parser *p,V *mods,V *bounds,int variant) {
    Parser v; size_t i=field_peek(p,&v); Doc *d=p->d;
    if (has(&v,i,F_COMPARISON_SYMBOLS)) {
        const char *op=variant==1 ? "NET AREA RATIO" : variant==2 ? "NET AREA RATIO ACCUMULATE" : "NET AREA RATIO COUPLED";
        measure_bounds(p,bounds,keys,op,1); return 1;
    }
    if (at(&v,i,"[")) {
        add(d,mods,measure_formula(p,&v,i,0)); return 1;
    }
    int k=measure_key(&v,i,keys);
    if (k==RR_RDB) { claim_token(p,&v,i); p->i=i+1; add(d,mods,report(p,i)); }
    else if (k==RR_ACCUMULATE) {
        claim_token(p,&v,i); p->i=i+1; V *layers=list(d),*value;
        while ((value=layer_name(p))!=NULL) add(d,layers,value);
        add(d,mods,measure_option(p,"ACCUMULATE",layers,i));
    } else if (k==RR_INSIDE && at(&v,nonl(&v,i+1),"OF") && !field_definition(&v,nonl(&v,i+1))) {
        claim_token(p,&v,i); p->i=i+1; measure_require(p,"OF","INSIDE"); measure_require(p,"LAYER","INSIDE");
        V *args=list(d); add(d,args,measure_arg(p,keys,LAYER,50,0,"INSIDE OF LAYER","a layer"));
        size_t j=field_peek(p,&v), next=nonl(&v,j+1);
        if (measure_key(&v,j,keys)==RR_BY && at(&v,next,"NET") && !field_definition(&v,next)) {
            claim_token(p,&v,j); p->i=j+1; measure_require(p,"NET","BY");
            add(d,args,measure_option(p,"BY NET",list(d),j));
        }
        add(d,mods,measure_option(p,"INSIDE OF LAYER",args,i));
    } else if (k==RR_UNIQUE && variant==3) {
        claim_token(p,&v,i); p->i=i+1; add(d,mods,measure_option(p,"UNIQUE",list(d),i));
    } else return 0;
    return 1;
}
