#include "measurement_fields.h"

enum { CENTER=1, RING, BY };
static const char *const options[]={"CENTER","RING","BY",NULL};
static const char *const vertex[]={"VERTEX",NULL};

static int option_key(Parser *p,const Parser *view,size_t i,const char *name) {
    int key=measure_key(view,i,options);
    if (!key) return 0;
    /* A wrapped CENTER BY or BY VERTEX is not a new infix operation. */
    int tail=key==BY ? measure_key(view,i+1,vertex) : measure_key(view,i+1,options)==BY;
    return !tail && measure_next_infix(p,name,NULL) ? 0 : key;
}

void dfm_shapes(Parser *p,V *op) {
    Doc *d=p->d;
    const char *name=equals(svrf_text(get(op,"op")),"DFM STADIUM ANALYZE")
                     ? "DFM STADIUM ANALYZE" : "DFM TEARDROP ANALYZE";
    measure_resume_before_field(p,1,options);
    Parser view;
    operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i),end=measure_atom_end(&view,i);
    if (at(&view,i,"(") && end==SIZE_MAX) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Expected ) after input layer"),i);
    }
    size_t bad=SIZE_MAX;
    Str message={0};
    if (option_key(p,&view,i,name)) {
        bad=i;
        message=join(d,lit(name),lit(" requires an input layer"));
    } else {
        if (i==p->i && part(&view,i)) claim_token(p,&view,i);
        int flags=end!=SIZE_MAX && measure_key(&view,end,options)==BY ? 0 : MEASURE_KEEP_NEXT;
        add(d,get(op,"operands"),measure_arg(p,options,LAYER,50,flags,name,"an input layer"));
    }

    /* Finish wrapped option phrases before reporting the first invalid one. */
    V *mods=get(op,"modifiers");
    int by_vertex=0;
    for (;;) {
        operation_lookahead(p,&view);
        i=nonl(&view,p->i);
        int key=option_key(p,&view,i,name);
        if (!key) break;
        claim_token(p,&view,i); p->i=i+1;
        if (key==BY) {
            size_t last=nonl(&view,p->i);
            if (!measure_key(&view,last,vertex)) {
                if (part(&view,last) && !field_starts_statement(&view,last)
                    && !measure_next_infix(p,name,NULL)) p->window.claimed=line_end(&view,last);
                if (bad==SIZE_MAX) { bad=last; message=lit("BY requires VERTEX"); }
                continue;
            }
            claim_token(p,&view,last); p->i=last+1;
        }
        if (bad!=SIZE_MAX) continue;
        if (by_vertex || (svrf_count(mods) && key!=BY)) {
            bad=i;
            message=lit("Unexpected or repeated shape analysis option");
            continue;
        }
        by_vertex=key==BY;
        add(d,mods,measure_option(p,by_vertex ? "BY VERTEX" : options[key-1],list(d),i));
    }
    if (bad!=SIZE_MAX) measure_issue(p,message,bad);
    if (has(&view,p->i,F_COMPARISON_SYMBOLS))
        measure_issue(p,join(d,lit("Unexpected constraint after "),lit(name)),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(name));
    measure_no_extra_field(p,name);
    measure_resume(p);
}
