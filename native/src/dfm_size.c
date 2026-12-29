#include "measurement_fields.h"

enum { BY=1, STEP, OVERLAP, INSIDE, OUTSIDE, UNDEROVER, OVERUNDER, BEVEL, ALLOW, TRUNCATE };
static const char *const keys[]={"BY","STEP","OVERLAP","INSIDE","OUTSIDE","UNDEROVER","OVERUNDER","BEVEL","ALLOW","TRUNCATE",NULL};
static const char *const merge[]={"MIN","MAX","AVG",NULL};
static const char *const by[]={"BY",NULL},*const of[]={"OF",NULL},*const allow[]={"ALLOW",NULL};

static void resume_operand(Parser *p,int layer) {
    static const char *const mask[]={"INSIDE","OUTSIDE",NULL};
    measure_resume_before_field(p,1,layer ? by : keys);
    Parser view; size_t i=field_peek(p,&view);
    if (i==p->i) return;
    /* BY and the two mask phrases can look like a new infix operation. */
    size_t end=measure_atom_end(&view,i);
    if (end!=SIZE_MAX && (layer ? measure_key(&view,end,by) :
            measure_key(&view,end,mask) && measure_key(&view,nonl(&view,end+1),of))) {
        claim_token(p,&view,i); p->i=i;
    }
}

static int bevel_stop(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    /* A sign or dangling qualifier cannot take the next directive as its operand. */
    size_t end=name_end(p,i);
    if (starts_line(p,end-1) && ((end>=2 && p->t[end-2].tag==T_NL) ||
        (end==i+1 && end<p->limit && (p->t[end].tag==T_NUM || p->t[end].tag==T_STR)))) return 1;
    return measure_key(p,i,keys);
}
static void bevel_error(Parser *p,const Parser *view,size_t i,size_t end,const char *message) {
    /* Keep a wrapped, malformed field together without consuming an adjacent directive. */
    while (end<view->limit && view->t[end].tag!=T_NL && view->t[end].tag!=T_PP && view->t[end].tag!=T_AT &&
           !at(view,end,"{") && !at(view,end,"}") && !starts_line(view,end) && !field_definition(view,end)) end++;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}
static V *value(Parser *p,int key) {
    int named=key==BY || key==STEP;
    resume_operand(p,0);
    Parser view; size_t i=field_peek(p,&view);
    const char *owner=key==BY ? "DFM SIZE BY" : key==STEP ? "DFM SIZE STEP" :
                      key==BEVEL ? "DFM SIZE BEVEL" : "DFM SIZE TRUNCATE";
    /* Bound an unfinished count before a group can absorb the following directive. */
    if (key==BEVEL && can_expr(&view,i) && !field_definition(&view,i) &&
        measure_scalar_end(&view,i,bevel_stop)==SIZE_MAX && !measure_next_infix(p,owner,NULL))
        bevel_error(p,&view,i,i,"DFM SIZE BEVEL requires a numeric value");
    V *v=measure_arg(p,keys,SCALAR,35,MEASURE_KEEP_NEXT|(named ? 0 : MEASURE_NUMERIC),
                     owner,named ? "a size or property" : "a numeric value");
    if (named && (is_node(v,N_LayerRef) || is_node(v,N_StringLiteral))) {
        size_t a=i,b=p->i;
        while (b>a && p->t[b-1].tag==T_NL) b--;
        size_t end=b;
        while (at(p,a,"(") && at(p,b-1,")")) {
            a=nonl(p,a+1); b--;
            while (b>a && p->t[b-1].tag==T_NL) b--;
        }
        V *n=node(p->d,N_DfmSizeName,range(p,i,end));
        Str name=pack(p,a,b,0,1,0),source=pack(p,a,b,0,0,0);
        field(n,"name",spelled_str(p->d,name,source,range(p,a,b),!equal(name,source)));
        return n;
    }
    return v;
}
void dfm_size(Parser *p,V *op) {
    Doc *d=p->d; const char *owner="DFM SIZE"; unsigned seen=0;
    resume_operand(p,1);
    add(d,get(op,"operands"),measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,owner,"an input layer"));
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,keys),missing=!(seen&(1u<<BY));
        if (measure_next_infix(p,owner,missing ? "BY" : NULL)) break;
        if (missing && k!=BY) measure_issue(p,lit("DFM SIZE requires BY"),i);
        if (!k || (k==BY && !missing)) break;
        if ((k==INSIDE || k==OUTSIDE) && !measure_key(&view,nonl(&view,i+1),of)) break;
        int slot=k>=OVERLAP && k<=OVERUNDER ? OVERLAP : k;
        if (seen&(1u<<slot)) measure_issue(p,join(d,lit("DFM SIZE repeats "),lit(slot==OVERLAP ? "mode" : keys[k-1])),i);
        seen|=1u<<slot;
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d); const char *kind=keys[k-1];
        if (k==BY || k==STEP || k==BEVEL || k==TRUNCATE) {
            add(d,args,value(p,k));
            if (k==BEVEL) {
                size_t j=field_peek(p,&view);
                if (measure_key(&view,j,allow) && !measure_next_infix(p,owner,NULL)) {
                    size_t n=nonl(&view,j+1);
                    /* Claim the wrapped option even on error, but not a following definition. */
                    int number=n<view.limit && view.t[n].tag==T_NUM && !field_definition(&view,n);
                    size_t last=number ? n : j;
                    claim_token(p,&view,last); p->i=last+1;
                    if (!number || !equals(raw(&view,n),"45"))
                        bevel_error(p,&view,j,p->i,"DFM SIZE BEVEL requires ALLOW 45");
                    add(d,args,measure_option(p,"ALLOW 45",list(d),j));
                }
            }
        } else if (k==ALLOW) measure_issue(p,lit("ALLOW 45 requires DFM SIZE BEVEL"),i);
        else if (k==INSIDE || k==OUTSIDE) {
            measure_require(p,"OF",kind); kind=k==INSIDE ? "INSIDE OF" : "OUTSIDE OF";
            add(d,args,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,kind,"a bounding layer"));
        } else if (k==OVERLAP) {
            measure_require(p,"ONLY",kind); kind="OVERLAP ONLY";
        } else if (k==OVERUNDER) {
            size_t j=field_peek(p,&view); int m=measure_key(&view,j,merge);
            if (m && !measure_next_infix(p,owner,NULL)) {
                claim_token(p,&view,j); p->i=j+1;
                add(d,args,measure_option(p,merge[m-1],list(d),j));
            }
        }
        add(d,get(op,"modifiers"),measure_option(p,kind,args,i));
    }
    measure_resume(p);
}
void dfm_size_tail(Parser *p) {
    Parser view; operation_lookahead(p,&view);
    if (measure_key(&view,p->i,by)) measure_issue(p,lit("DFM SIZE repeats BY"),p->i);
    if (measure_key(&view,p->i,merge) && !field_starts_statement(&view,p->i))
        measure_issue(p,lit("MIN, MAX or AVG requires OVERUNDER"),p->i);
    measure_no_extra_field(p,"DFM SIZE");
}

#define issue(n,code,msg) diagnostic(d,"semantic.dfm_size." code,lit(msg),SVRF_ERROR,svrf_value_span(n))
static void polygon(Doc *d,V *v,GridLookup layer,void *context) {
    GridKind k=layer(context,v);
    if (k==GRID_EDGE || k==GRID_ERROR) issue(v,"layer_kind","DFM SIZE requires a polygon layer");
}
static int scalar_operand(Doc *d,V *v,double *x,ScalarLookup number,void *context) {
    if (!is_node(v,N_DfmSizeName)) return checked_scalar(d,v,x,number,context);
    V *name=get(v,"name");
    if (((const Atom *)name)->quoted) return 0;
    V *ref=node(d,N_LayerRef,svrf_value_span(v));
    field(ref,"name",name);
    return number(context,ref,x);
}
void validate_dfm_size(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *context) {
    V *mods=get(op,"modifiers"),*distance=NULL,*bevel=NULL;
    int num_by=0,num_step=1,mode=0; double by_value=0;
    polygon(d,(V *)svrf_at(get(op,"operands"),0),layer,context);
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *f=(V *)svrf_at(mods,i),*v=(V *)svrf_at(get(f,"arguments"),0);
        Str key=svrf_text(get(f,"kind"));
        if (equals(key,"INSIDE OF") || equals(key,"OUTSIDE OF")) polygon(d,v,layer,context);
        else if (equals(key,"UNDEROVER") || equals(key,"OVERUNDER")) mode=UNDEROVER;
        else if (equals(key,"OVERLAP ONLY")) mode=OVERLAP;
        else if (equals(key,"BEVEL")) {
            double x;
            bevel=f;
            if (checked_finite_scalar(d,v,&x,number,context) &&
                (x<=0 || !is_integer(x) || !integral_operand(d,v,number,context)))
                issue(v,"bevel","DFM SIZE BEVEL must be a positive integer");
        } else {
            double x=0; int known=scalar_operand(d,v,&x,number,context);
            if (equals(key,"BY")) { distance=v; num_by=known; by_value=x; }
            else if (equals(key,"STEP")) {
                num_step=known;
                if (known && x<0) issue(v,"step","DFM SIZE STEP must be nonnegative");
            } else if (equals(key,"TRUNCATE") && known && x<0) issue(v,"truncate","DFM SIZE TRUNCATE must be nonnegative");
        }
    }
    if (num_by && num_step) issue(distance,"property","DFM SIZE requires a property for BY or STEP");
    if (num_by && by_value<0 && mode==UNDEROVER) issue(distance,"distance","This DFM SIZE mode requires a nonnegative BY value");
    if (bevel && mode) issue(bevel,"bevel_conflict","DFM SIZE BEVEL conflicts with the selected mode");
}
