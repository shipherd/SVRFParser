#include "measurement_fields.h"

enum { EXACT=1, HORIZONTAL, VERTICAL, SIZEX, SIZEY, STEPX, STEPY };
static const char *const fields[]={"EXACT","HORIZONTAL","VERTICAL","SIZEX","SIZEY","STEPX","STEPY",NULL};
static const char *const kinds[]={"EXACT","HORIZONTAL ONLY","VERTICAL ONLY","SIZEX","SIZEY","STEPX","STEPY",NULL};

void array_region(Parser *p,V *op) {
    Doc *d=p->d; V *ms=get(op,"modifiers");
    add(d,get(op,"operands"),measure_arg(p,fields,LAYER,50,0,"DFM ARRAY REGION","an input layer"));
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        int key=measure_key(&view,i,fields);
        if (!key || (i!=p->i && infix_line(&view,i))) break;
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d);
        if (key==HORIZONTAL || key==VERTICAL) measure_require(p,"ONLY",fields[key-1]);
        else if (key>=SIZEX) {
            measure_bounds(p,args,fields,fields[key-1],0);
            if (!svrf_count(args)) measure_issue(p,join(d,lit(fields[key-1]),lit(" requires a constraint")),SIZE_MAX);
        }
        add(d,ms,measure_option(p,kinds[key-1],args,i));
    }
    measure_resume(p);
}

#define issue(v,code,msg) diagnostic(d,"semantic.array_region." code,lit(msg),SVRF_ERROR,svrf_value_span(v))
void validate_array_region(Doc *d,V *op) {
    V *ms=get(op,"modifiers"); unsigned seen=0;
    for (size_t j=0;j<svrf_count(ms);j++) {
        V *f=(V *)svrf_at(ms,j),*bs=get(f,"arguments");
        Str kind=svrf_text(get(f,"kind")); int k=1;
        while (k<=STEPY && !equals(kind,kinds[k-1])) k++;
        if (k>STEPY) continue;
        unsigned bit=1u<<k,group=k==VERTICAL || k==HORIZONTAL ? (1u<<VERTICAL)|(1u<<HORIZONTAL) : bit;
        if (seen&group) issue(f,"option","Repeated or conflicting array option");
        seen|=bit;
        for (size_t i=0;i<svrf_count(bs);i++) {
            V *c=(V *)svrf_at(bs,i),*value=get(c,"value"); Str cmp=svrf_text(get(c,"op")); double x;
            if (equals(cmp,"!=")) issue(c,"comparison","Array constraints do not support !=");
            if (known_scalar(d,value,&x) && (x<0 || (x==0 && equals(cmp,"<"))))
                issue(value,"value","Expected a nonnegative bound; < 0 is not permitted");
        }
        measure_interval(d,bs,"semantic.array_region.interval",NULL,NULL);
    }
    for (size_t j=0;j<svrf_count(ms);j++) {
        V *f=(V *)svrf_at(ms,j); Str kind=svrf_text(get(f,"kind"));
        if ((equals(kind,"STEPX") && (seen&(1u<<VERTICAL))) || (equals(kind,"STEPY") && (seen&(1u<<HORIZONTAL))))
            issue(f,"axis","Spacing constraint conflicts with the array direction");
    }
}
