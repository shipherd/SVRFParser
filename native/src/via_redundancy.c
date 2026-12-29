#include "directive_scalars.h"
#include <math.h>

enum { FLAT_MODE=1, HIER, QUANTIFY, RGID, RGFS, RGLS, PRGID, PRGFS };
static const char *const options[]={"FLAT","HIERARCHICAL","QUANTIFY","RGID","RGFS","RGLS","PRGID","PRGFS",NULL};
static const char *const report[]={"RDB",NULL},*const count_word[]={"COUNT",NULL};

static int peek(Parser *p,Parser *v,size_t *i,const char *const choices[]) {
    operation_lookahead(p,v); *i=nonl(v,p->i);
    int k=measure_key(v,*i,choices);
    return k && (*i==p->i || !infix_line(v,*i)) ? k : 0;
}
static int next_directive(const Parser *p,size_t i) {
    /* A keyword on its own can still name a variable or a report. */
    return part(p,i+1) && p->t[i].tag==T_ID && !measure_key(p,i+1,report) && field_starts_statement(p,i);
}
static V *literal_name(Parser *p,const char *const stop[],const char *message,int path) {
    Parser v; size_t i=field_peek(p,&v);
    if (path && next_directive(&v,i)) {
        p->limit=v.limit;
        scalar_issue(p,i,lit(message));
    }
    V *text=measure_key(&v,i,stop) ? NULL : field_literal(p,NULL,path);
    if (!text || !svrf_text(text).size) measure_issue(p,lit(message),i);
    V *name=node(p->d,N_StringLiteral,range(p,i,p->i));
    field(name,"value",strv(p->d,svrf_text(text))); return name;
}
static void count_bounds(Parser *p,V *cs) {
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        if (!has(&view,i,F_COMPARISON_SYMBOLS)) return;
        /* A dangling sign or open group must not absorb the next directive. */
        size_t j=nonl(&view,i+1);
        while (at(&view,j,"+") || at(&view,j,"-") || at(&view,j,"!") || at(&view,j,"~")) j=nonl(&view,j+1);
        if (next_directive(&view,j) || (at(&view,j,"(") && measure_atom_end(&view,j)==SIZE_MAX)) {
            p->limit=view.limit;
            scalar_issue(p,j,lit("DFM REDUNDANT VIAS COUNT requires a constraint value"));
        }
        add(p->d,cs,measure_bound(p,&view,i,report,"DFM REDUNDANT VIAS COUNT",MEASURE_KEEP_NEXT));
    }
}
void via_redundancy(Parser *p,V *op) {
    Doc *d=p->d; Parser look; size_t i;
    V *args=get(op,"operands"),*cs=get(op,"constraints"),*ms=get(op,"modifiers");
    int positive=equals(svrf_text(get(op,"op")),"DFM REDUNDANT VIAS");
    operation_lookahead(p,&look); i=nonl(&look,p->i);
    if (positive && measure_key(&look,i,count_word)) {
        claim_token(p,&look,i); p->i=i+1; field(op,"op",strv(d,lit("DFM REDUNDANT VIAS COUNT")));
        add(d,args,literal_name(p,report,"Expected a via count specification name",0));
        count_bounds(p,cs);
        if (!svrf_count(cs)) measure_issue(p,lit("DFM REDUNDANT VIAS COUNT requires a count constraint"),SIZE_MAX);
        while (peek(p,&look,&i,report)) {
            claim_token(p,&look,i); p->i=i+1;
            V *values=list(d); add(d,values,literal_name(p,report,"RDB requires a filename",1));
            add(d,ms,measure_option(p,"RDB",values,i));
        }
        operation_lookahead(p,&look);
        if (p->i<look.limit && look.t[p->i].tag==T_NUM && !at(&look,p->i+1,"COPY") &&
            !scalar_boundary(&look,p->i,0)) {
            p->limit=look.limit;
            scalar_issue(p,p->i,lit("Unexpected extra value after DFM REDUNDANT VIAS COUNT"));
        }
    } else {
        add(d,args,measure_arg(p,options,LAYER,50,0,positive ? "DFM REDUNDANT VIAS" : "DFM NON REDUNDANT VIAS","an input layer"));
        add(d,args,literal_name(p,options,"Expected a via redundancy specification name",0));
        int k;
        while ((k=peek(p,&look,&i,options))!=0) {
            if (k>QUANTIFY) measure_issue(p,join(d,lit(options[k-1]),lit(" requires QUANTIFY")),i);
            claim_token(p,&look,i); p->i=i+1;
            V *flags=list(d);
            if (k==QUANTIFY) {
                int flag; size_t j;
                while ((flag=peek(p,&look,&j,options))>QUANTIFY) {
                    claim_token(p,&look,j); p->i=j+1;
                    add(d,flags,measure_option(p,options[flag-1],list(d),j));
                }
            }
            add(d,ms,measure_option(p,options[k-1],flags,i));
        }
    }
    measure_resume(p);
}

#define issue(site,code,msg) diagnostic(d,"semantic.via." code,lit(msg),SVRF_ERROR,svrf_value_span(site))

static double count_value(Doc *d,V *c,ScalarLookup lookup,void *ctx) {
    V *value=get(c,"value");
    if (integral_named_operand(d,value,lookup,ctx)) {
        double x;
        if (!checked_finite_named_scalar(d,value,&x,lookup,ctx)) return NAN;
        if (x>=0 && is_integer(x) && !(x==0 && equals(svrf_text(get(c,"op")),"<"))) return x;
    }
    issue(value,"count","Expected a nonnegative integer count; < 0 is not permitted");
    return NAN;
}

void validate_via_fields(Doc *d,V *op,ScalarLookup lookup,void *ctx) {
    V *cs=get(op,"constraints"),*ms=get(op,"modifiers"); unsigned seen=0;
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i); Str k=svrf_text(get(f,"kind"));
        unsigned group=equals(k,"RDB") ? 1u : equals(k,"QUANTIFY") ? 2u : 4u;
        if (seen&group) issue(f,"option","Repeated or conflicting via redundancy option");
        seen|=group;
        if (group==2) {
            V *children=get(f,"arguments"); unsigned flags=0;
            for (size_t j=0;j<svrf_count(children);j++) {
                V *child=(V *)svrf_at(children,j);
                for (int n=RGID;n<=PRGFS;n++) if (equals(svrf_text(get(child,"kind")),options[n-1])) {
                    if (flags&(1u<<n)) issue(child,"option","Repeated QUANTIFY property");
                    flags|=1u<<n; break;
                }
            }
        }
    }
    double first[2]={NAN,NAN};
    for (size_t i=0;i<svrf_count(cs);i++) {
        double x=count_value(d,(V *)svrf_at(cs,i),lookup,ctx);
        if (i<2) first[i]=x;
    }
    measure_count_interval(d,cs,"semantic.via.interval",first);
}
