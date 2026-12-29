#include "measurement_fields.h"
#include <math.h>

enum { H_PROPERTY=1, H_MIN, H_MAX, H_BIN, H_BINS, H_STEP, H_AVERAGE, H_BY, H_COMMENT,
       H_NOPSEUDO, H_NOEMPTY, H_ACCUMULATE };
static const char *const keys[]={"PROPERTY","MIN","MAX","BIN","BINS","STEP","AVERAGE","BY","COMMENT",
                                 "NOPSEUDO","NOEMPTY","ACCUMULATE",NULL};
static const char *const automatic[]={"AUTO",NULL};

static V *literal_field(Parser *p,const char *label,int path) {
    Parser view; size_t i=field_peek(p,&view);
    V *value=measure_key(&view,i,keys) ? NULL : field_literal(p,NULL,path);
    if (!value) measure_issue(p,join(p->d,lit("DFM HISTOGRAM requires "),lit(label)),i);
    V *v=node(p->d,N_StringLiteral,range(p,i,p->i));
    field(v,"value",strv(p->d,svrf_text(value))); return v;
}

void dfm_histogram(Parser *p,V *op) {
    Doc *d=p->d; V *inputs=get(op,"operands"),*options=get(op,"modifiers");
    Parser view; size_t i;
    add(d,inputs,literal_field(p,"an output filename",1));
    for (;;) {
        i=field_peek(p,&view);
        if (!part(&view,i) || measure_key(&view,i,keys) || field_definition(&view,i) ||
            (i!=p->i && view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::") &&
             field_starts_statement(&view,i))) break;
        size_t end=name_end(&view,i);
        claim_token(p,&view,end-1); p->i=i;
        Str id=name(p,0); int quoted=view.t[i].tag==T_STR && end==i+1;
        V *layer=node(d,quoted ? N_StringLiteral : N_LayerRef,range(p,i,end));
        field(layer,quoted ? "value" : "name",strv(d,id)); add(d,inputs,layer);
    }
    if (svrf_count(inputs)<2) measure_issue(p,lit("DFM HISTOGRAM requires an input layer"),i);
    if (!field_take(p,"PROPERTY")) measure_issue(p,lit("DFM HISTOGRAM requires PROPERTY"),i);
    V *args=list(d); add(d,args,literal_field(p,"a property name",0));
    add(d,options,measure_option(p,"PROPERTY",args,i));
    unsigned seen=1u<<H_PROPERTY;
    for (;;) {
        i=field_peek(p,&view);
        int k=measure_key(&view,i,keys);
        if (!k) break;
        const char *key=keys[k-1];
        unsigned bit=1u<<(k>=H_BIN && k<=H_AVERAGE ? H_BINS : k);
        if (k>=H_NOPSEUDO) measure_issue(p,join(d,lit(key),lit(" requires BY CELL")),i);
        if ((seen&bit) && k!=H_COMMENT)
            measure_issue(p,join(d,lit("Repeated or conflicting DFM HISTOGRAM option: "),lit(key)),i);
        seen|=bit; claim_token(p,&view,i); p->i=i+1; args=list(d);
        if (k==H_BY) {
            measure_require(p,"CELL","BY"); key="BY CELL";
            unsigned flags=0;
            for (;;) {
                size_t j=field_peek(p,&view);
                int flag=measure_key(&view,j,keys);
                if (flag<H_NOPSEUDO) break;
                if (flags&(1u<<flag)) measure_issue(p,join(d,lit("Repeated BY CELL option: "),lit(keys[flag-1])),j);
                flags|=1u<<flag; claim_token(p,&view,j); p->i=j+1;
                add(d,args,measure_option(p,keys[flag-1],list(d),j));
            }
        } else if (k==H_COMMENT) add(d,args,literal_field(p,"a comment",0));
        else {
            size_t j=field_peek(p,&view);
            if ((k==H_MIN || k==H_MAX) && measure_key(&view,j,automatic)) {
                claim_token(p,&view,j); p->i=j+1; key=k==H_MIN ? "MIN AUTO" : "MAX AUTO";
            } else {
                const char *label=k==H_MIN ? "DFM HISTOGRAM MIN" : k==H_MAX ? "DFM HISTOGRAM MAX" :
                    k==H_BIN ? "DFM HISTOGRAM BIN" : k==H_BINS ? "DFM HISTOGRAM BINS" :
                    k==H_STEP ? "DFM HISTOGRAM STEP" : "DFM HISTOGRAM AVERAGE";
                add(d,args,measure_arg(p,keys,SCALAR,35,1,label,"a numeric value"));
                if (k==H_BIN) key="BINS";
            }
        }
        add(d,options,measure_option(p,key,args,i));
    }
    measure_no_extra_field(p,"DFM HISTOGRAM");
    measure_resume(p);
}

void validate_histogram(Doc *d,V *op,ScalarLookup lookup,void *ctx) {
    V *options=get(op,"modifiers");
    for (size_t i=0;i<svrf_count(options);i++) {
        V *v=(V *)svrf_at(options,i);
        if (is_node(v,N_GeometryOption) && equals(svrf_text(get(v,"kind")),"BINS")) {
            V *count=(V *)svrf_at(get(v,"arguments"),0); double x;
            if (known_scalar_using(d,count,&x,lookup,ctx) &&
                (!is_integer(fabs(x)) || !integral_operand(d,count,lookup,ctx)))
                diagnostic(d,"semantic.histogram.bin_count",lit("The histogram bin count must be an integer"),
                           SVRF_ERROR,svrf_value_span(count));
        }
    }
}
