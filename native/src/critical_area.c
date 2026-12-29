#include "measurement_fields.h"

enum { CA_NONE, CA_SHORT, CA_WIRE, CA_UWIRE, CA_VIA, CA_S, CA_D, CA_OUTPUT, CA_EXCLUDE,
       CA_METRIC, CA_REGION, CA_POLYGONAL, CA_END };
static const char *const words[]={"SHORT","OPENWIRE","OPENUWIRE","OPENVIA","S","D","OUTPUT","EXCLUDE","METRIC","REGION","POLYGONAL",NULL};
static const char *const no_heads[]={NULL};
static const char *const option_names[]={NULL,"SHORT","OPENWIRE","OPENUWIRE","OPENVIA","S","D","OUTPUT",
    "EXCLUDE EDGE","METRIC SQUARE","REGION OCTAGONAL","POLYGONAL"};
static int is_mode(int k) { return k>=CA_SHORT && k<=CA_VIA; }
static const char *suffix(int k) {
    return k==CA_EXCLUDE ? "EDGE" : k==CA_METRIC ? "SQUARE" : k==CA_REGION ? "OCTAGONAL" : NULL;
}
static size_t peek(const Parser *p,Parser *v) {
    operation_lookahead(p,v); return nonl(v,p->i);
}
static int area_key(Parser *p,const Parser *v,size_t i) {
    int k=measure_key(v,i,words);
    if (!k) return CA_NONE;
    const char *tail=suffix(k);
    if (tail && at(v,nonl(v,i+1),tail)) return k;
    size_t end=i;
    if (k==CA_EXCLUDE && manual_at(v,i,&end)) return CA_NONE;
    if (i!=p->i && (infix_line(v,i) || (tail && field_starts_statement(v,i)))) return CA_NONE;
    return k;
}
static V *arg(Parser *p,const char *key,const char *label,int layer) {
    Parser v; size_t i=field_peek(p,&v); const char *const *stop=words;
    int k=measure_key(&v,i,words);
    if (k==CA_S || k==CA_D) {
        size_t j=nonl(&v,i+1);
        if (j>=v.limit || measure_key(&v,j,words) || v.t[j].tag==T_PP || v.t[j].tag==T_AT ||
            at(&v,j,")") || at(&v,j,"]") || at(&v,j,"}") || field_definition(&v,j)) stop=no_heads;
    }
    return measure_arg(p,stop,layer ? LAYER : SCALAR,layer ? 50 : 35,!layer,key,label);
}
static void mode(Parser *p,V *mods,size_t at_mode,int k) {
    Doc *d=p->d; V *args=list(d); size_t end=at_mode+1;
    if (k==CA_VIA) {
        Parser v; size_t j=peek(p,&v);
        if (j==p->i || !infix_line(&v,j)) {
            V *layer=measure_arg(p,words,LAYER,50,0,"DFM CRITICAL AREA",NULL);
            size_t end_head=j;
            if (!layer && j<v.limit && v.t[j].tag==T_ID && !measure_key(&v,j,words) &&
                !field_definition(&v,j) && !manual_at(&v,j,&end_head) && area_key(p,&v,nonl(&v,j+1))) {
                claim_token(p,&v,j); p->i=j;
                layer=arg(p,"DFM CRITICAL AREA","an enclosure layer",1);
            }
            if (layer) { add(d,args,layer); end=p->i; }
        }
    }
    V *m=node(d,N_GeometryOption,range(p,at_mode,end));
    field(m,"kind",strv(d,lit(option_names[k]))); field(m,"arguments",args); add(d,mods,m);
}

void critical_area(Parser *p,V *op) {
    Doc *d=p->d; V *mods=get(op,"modifiers");
    Parser v; size_t first=peek(p,&v);
    int first_key=measure_key(&v,first,words);
    int prefix=is_mode(first_key) && !is_mode(measure_key(&v,nonl(&v,first+1),words));
    if (prefix) { claim_token(p,&v,first); p->i=first+1; }
    add(d,get(op,"operands"),arg(p,"DFM CRITICAL AREA","an input layer",1));
    if (prefix) mode(p,mods,first,first_key);
    else {
        size_t i=peek(p,&v); int k=measure_key(&v,i,words);
        if (!is_mode(k)) measure_issue(p,lit("DFM CRITICAL AREA requires a failure mode"),i);
        claim_token(p,&v,i); p->i=i+1; mode(p,mods,i,k);
    }
    for (;;) {
        size_t i=peek(p,&v); int k=area_key(p,&v,i);
        if (!k) break;
        claim_token(p,&v,i); p->i=i+1;
        if (is_mode(k)) { mode(p,mods,i,k); continue; }
        if (k==CA_S) {
            V *value=arg(p,"S","a defect radius",0),*out=NULL;
            size_t j=peek(p,&v);
            if (area_key(p,&v,j)==CA_OUTPUT) {
                claim_token(p,&v,j); p->i=j+1; out=measure_option(p,"OUTPUT",list(d),j);
            }
            V *r=node(d,N_DefectRadius,range(p,i,p->i));
            field(r,"value",value); field(r,"output",out); add(d,mods,r); continue;
        }
        if (k==CA_OUTPUT) measure_issue(p,lit("OUTPUT must immediately follow an S radius"),i);
        const char *tail=suffix(k);
        if (tail) measure_require(p,tail,words[k-1]);
        V *args=list(d);
        if (k==CA_EXCLUDE) add(d,args,arg(p,"EXCLUDE EDGE","an exclusion layer",1));
        if (k==CA_D) add(d,args,arg(p,"D","a defect depth",0));
        add(d,mods,measure_option(p,option_names[k],args,i));
    }
    measure_resume(p);
}

#define issue(site,code,msg) diagnostic(d,"semantic.critical_area." code,lit(msg),SVRF_ERROR,svrf_value_span(site))

void validate_critical_area(Doc *d,V *op) {
    V *mods=get(op,"modifiers"),*first=NULL;
    int failure=CA_NONE,mode_count=0,has_radius=0,selected=0,known=0,seen[CA_END]={0};
    double highest=0;
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=(V *)svrf_at(mods,i); double x;
        if (is_node(f,N_DefectRadius)) {
            V *value=get(f,"value"),*out=get(f,"output"); has_radius=1;
            if (known_scalar(d,value,&x)) {
                if (x<0) issue(value,"radius","A defect radius must be nonnegative");
                else if (known && x<highest) issue(value,"order","Defect radii must be ordered from smallest to largest");
                if (!known || x>highest) highest=x;
                known=1;
            }
            if (out) {
                if (selected) issue(out,"output","Only one defect radius may select OUTPUT");
                selected=1;
            }
        } else if (is_node(f,N_GeometryOption)) {
            Str key=svrf_text(get(f,"kind")); int k;
            for (k=1;k<CA_END && !equals(key,option_names[k]);k++) {}
            if (k==CA_END) continue;
            if (is_mode(k)) {
                if (mode_count++) issue(f,"mode","Choose exactly one defect mode");
                else { first=f; failure=k; }
            } else if (seen[k]) issue(f,"duplicate","Repeated defect analysis option");
            seen[k]=1;
            V *v=(V *)svrf_at(get(f,"arguments"),0);
            if (k==CA_D && known_scalar(d,v,&x) && x<0) issue(v,"depth","Defect depth must be nonnegative");
        }
    }
    if (!has_radius) issue(first?first:op,"missing_radius","At least one S radius is required");
    if (mode_count==1) for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=(V *)svrf_at(mods,i); Str k=svrf_text(get(f,"kind"));
        if (((equals(k,"EXCLUDE EDGE")||equals(k,"POLYGONAL")) && failure!=CA_SHORT) ||
            (equals(k,"METRIC SQUARE") && failure==CA_VIA))
            diagnostic(d,"semantic.critical_area.option",join(d,join(d,k,lit(" is not available in ")),lit(option_names[failure])),
                       SVRF_ERROR,svrf_value_span(f));
    }
}
