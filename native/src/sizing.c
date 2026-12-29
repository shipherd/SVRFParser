#include "measurement_fields.h"

enum { BY=1, OVERLAP, OVERUNDER, UNDEROVER, INSIDE, OUTSIDE, STEP, TRUNCATE, MAXANGLE, BEVEL, ALLOW };
static const char *const words[]={"BY","OVERLAP","OVERUNDER","UNDEROVER","INSIDE","OUTSIDE","STEP","TRUNCATE","MAXANGLE","BEVEL","ALLOW",NULL};
static const char *const of_word[]={"OF",NULL},*const only[]={"ONLY",NULL},*const polygon[]={"POLYGON",NULL},*const by_word[]={"BY",NULL};

static V *number(Parser *p,const char *op,const char *label) {
    return measure_arg(p,words,SCALAR,35,1,op,label);
}
static int bevel_stop(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    /* A directive after a sign or dangling qualifier is not a count operand. */
    size_t end=name_end(p,i);
    /* The expression window can stop before the next operation, leaving :: unpaired. */
    if (at(p,end,"::")) return 1;
    if (starts_line(p,end-1) || op_start(p,end-1)) {
        int separated=end==i+1 || p->t[end-2].tag==T_NL || p->t[end-2].b.byte<p->t[end-1].a.byte;
        if (separated && part(p,end) && !starts_line(p,end) &&
            !measure_key(p,end,words) && !has(p,end,F_INFIX_BP)) return 1;
    }
    return measure_key(p,i,words);
}
static void bevel_error(Parser *p,const Parser *view,size_t i,size_t end,const char *message) {
    /* Keep the malformed field together, but leave even a same-line directive. */
    while (end<view->limit && view->t[end].tag!=T_NL && view->t[end].tag!=T_PP && view->t[end].tag!=T_AT &&
           !at(view,end,"{") && !at(view,end,"}") && !starts_line(view,end) && !op_start(view,end) &&
           !field_definition(view,end)) end++;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}
static V *bevel_count(Parser *p) {
    Parser view; size_t i=field_peek(p,&view);
    if (i!=p->i && i<view.limit && view.t[i].tag==T_ID && !measure_key(&view,name_end(&view,i),words))
        measure_next_infix(p,"SIZE BEVEL","a numeric value");
    size_t end=measure_scalar_end(&view,i,bevel_stop);
    if (can_expr(&view,i) && !field_definition(&view,i) && (end==SIZE_MAX || view.t[i].tag==T_STR)) {
        size_t j=i;
        while (at(&view,j,"+") || at(&view,j,"-") || at(&view,j,"!") || at(&view,j,"~")) j=nonl(&view,j+1);
        if (at(&view,j,"(")) { i=j; j=nonl(&view,j+1); }
        bevel_error(p,&view,i,j,"SIZE BEVEL requires a numeric value");
    }
    size_t previous=p->recovery_stop;
    if (end!=SIZE_MAX) p->recovery_stop=end;
    V *count=number(p,"SIZE BEVEL","a numeric value");
    p->recovery_stop=previous;
    return count;
}
static void size_parts(Parser *p,V *layers,V *mods) {
    Doc *d=p->d; V *distance=NULL,*by=list(d);
    add(d,by,strv(d,lit("BY"))); add(d,mods,by);
    unsigned seen=0; int previous=0,mode=0;
    for (;;) {
        Parser look; size_t i=field_peek(p,&look);
        int k=measure_key(&look,i,words);
        if (!k) {
            if (svrf_count(layers)) break;
            add(d,layers,measure_arg(p,words,LAYER,50,0,"SIZE","an input layer"));
            previous=0; continue;
        }
        if ((k==BEVEL || k==ALLOW) && measure_next_infix(p,"SIZE",NULL)) break;
        size_t j=nonl(&look,i+1);
        if ((k==INSIDE || k==OUTSIDE) && !measure_key(&look,j,of_word)) break;
        if (k==BY && !measure_key(&look,j,polygon)) {
            if (distance) break;
            claim_token(p,&look,i); p->i=i+1;
            distance=number(p,"SIZE BY","a distance");
            previous=0; continue;
        }
        if (k==OVERLAP && !measure_key(&look,j,only) && i!=p->i) break;
        const char *name=words[k-1];
        if ((k==BEVEL || k==ALLOW) && (seen&(1u<<k)))
            bevel_error(p,&look,i,i+1,k==BEVEL ? "Repeated SIZE option: BEVEL" : "Repeated SIZE option: ALLOW");
        if ((seen&(1u<<k)) || (mode && k>=OVERLAP && k<=OUTSIDE))
            measure_issue(p,join(d,lit("Repeated or conflicting SIZE option: "),lit(name)),i);
        seen|=1u<<k;
        if (k>=OVERLAP && k<=OUTSIDE) mode=k;
        claim_token(p,&look,i); p->i=i+1;
        if (k==INSIDE || k==OUTSIDE) {
            measure_require(p,"OF",name);
            const char *kind=k==INSIDE ? "INSIDE OF" : "OUTSIDE OF";
            V *layer=measure_arg(p,words,LAYER,50,0,kind,"a restriction layer"),*step=NULL;
            if (field_take(p,"STEP")) step=number(p,"SIZE STEP","a step value");
            V *r=node(d,N_SizeRestriction,range(p,i,p->i));
            field(r,"kind",strv(d,lit(kind))); field(r,"layer",layer); field(r,"step",step); add(d,mods,r);
        } else if (k==STEP) measure_issue(p,lit("SIZE STEP requires an INSIDE OF or OUTSIDE OF layer"),i);
        else if (k==UNDEROVER || k==OVERUNDER) add(d,mods,strv(d,lit(name)));
        else {
            V *args=list(d);
            if (k==OVERLAP) { measure_require(p,"ONLY","OVERLAP"); name="OVERLAP ONLY"; }
            else if (k==BY) { measure_require(p,"POLYGON","BY"); name="BY POLYGON"; }
            else if (k==ALLOW) {
                size_t a=field_peek(p,&look);
                int numeric=a<look.limit && look.t[a].tag==T_NUM && !field_definition(&look,a);
                if (previous!=BEVEL || !numeric || !equals(raw(&look,a),"45"))
                    bevel_error(p,&look,i,numeric ? a+1 : i+1,"Expected ALLOW 45 after SIZE BEVEL");
                claim_token(p,&look,a); p->i=a+1; name="ALLOW 45";
            } else if (k==BEVEL) add(d,args,bevel_count(p));
            else {
                if (k==MAXANGLE && previous!=TRUNCATE) measure_issue(p,lit("SIZE MAXANGLE requires TRUNCATE"),i);
                add(d,args,number(p,k==TRUNCATE ? "SIZE TRUNCATE" : "SIZE MAXANGLE","a numeric value"));
            }
            add(d,mods,measure_option(p,name,args,i));
        }
        previous=k;
    }
    if (!svrf_count(layers)) measure_issue(p,lit("SIZE requires an input layer"),SIZE_MAX);
    if (!distance) measure_issue(p,lit("SIZE requires BY"),SIZE_MAX);
    add(d,by,distance);
    measure_resume(p);
}

void size_geometry(Parser *p,V *op) { size_parts(p,get(op,"operands"),get(op,"modifiers")); }

int postfix_size_line(Parser *p,V *left) {
    size_t next=p->i;
    while (next<p->window.ceiling && p->t[next].tag==T_NL) next++;
    if (p->size_probe || next>=p->window.ceiling || !p->t[next].word || strcmp(p->t[next].word->text,"SIZE")) return 0;
    Parser look; size_t i=field_peek(p,&look);
    if (!at(&look,i,"SIZE") || !measure_key(&look,nonl(&look,i+1),by_word)) return 0;
    /* Read the same fields in isolation. A following free layer belongs to a new prefix SIZE. */
    Parser trial=*p; Handler h; Doc *d=p->d;
    Mark mark=arena_mark(d); size_t nd=d->nd;
    int postfix=0;
    if (setjmp(h.jump)==0) {
        trial.handler=&h; trial.probe=trial.size_probe=1;
        claim_token(&trial,&look,i); trial.i=i+1;
        V *layers=list(d); add(d,layers,left); size_parts(&trial,layers,list(d));
        Parser tail; size_t j=field_peek(&trial,&tail);
        postfix=!(part(&tail,j) || at(&tail,j,"(") || at(&tail,j,"$")) || field_definition(&tail,j) ||
                (j!=trial.i && j<tail.limit && tail.t[j].tag==T_ID && field_starts_statement(&tail,j));
    }
    d->nd=nd; arena_reset(d,mark);
    if (postfix) { claim_token(p,&look,i); p->i=i; }
    return postfix;
}

void reject_size_by(Parser *p,size_t i) {
    p->i=i+1;
    measure_arg(p,words,SCALAR,35,1,"SIZE BY",NULL);
    measure_issue(p,lit("A second SIZE BY must be BY POLYGON"),i);
}

static void size_error(Doc *d,V *v,const char *code,const char *msg) {
    diagnostic(d,code,lit(msg),SVRF_ERROR,svrf_value_span(v));
}
void validate_directional_size(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *ctx) {
    V *mods=get(op,"modifiers"),*input=(V *)svrf_at(get(op,"operands"),0);
    int sequential=0;
    if (equals(svrf_text(get(op,"op")),"GROW")) {
        for (size_t i=0;i<svrf_count(mods);i++)
            if (equals(svrf_text(svrf_at(mods,i)),"SEQUENTIAL")) { sequential=1; break; }
    }
    if (input) {
        GridKind kind=layer(ctx,input);
        if (kind==GRID_ERROR || (sequential && kind==GRID_EDGE))
            size_error(d,input,"semantic.directional_size.layer_kind",sequential ?
                       "SEQUENTIAL requires a polygon layer" : "Directional sizing requires a polygon or derived edge layer");
    }
    for (size_t i=0;i<svrf_count(mods);i++) {
        const V *field=svrf_at(mods,i);
        if (svrf_typeof(field)!=SVRF_ARRAY || !equals(svrf_text(svrf_at(field,0)),"BY")) continue;
        V *value=(V *)svrf_at(field,1); double x;
        if (checked_named_scalar(d,value,&x,number,ctx) && !sequential && x<0)
            size_error(d,value,"semantic.directional_size.distance",
                       "Directional distance must be nonnegative without GROW SEQUENTIAL");
    }
}
static void size_layer(Doc *d,V *v,GridLookup layer,PreservationLookup preserving,void *ctx) {
    GridKind k=layer(ctx,v);
    if (k==GRID_EDGE || k==GRID_ERROR) size_error(d,v,"semantic.size.layer_kind","SIZE requires a polygon layer");
    else if (k==GRID_POLYGON && preserving && preserving(ctx,v))
        size_error(d,v,"semantic.size.preserving_input","SIZE requires ordinary polygons; convert the preserving layer with REGION");
}
void validate_size(Doc *d,V *op,ScalarLookup number_lookup,GridLookup layer,PreservationLookup preserving,void *ctx,const DatabaseScale *scale) {
    V *mods=get(op,"modifiers"),*distance=NULL,*bevel=NULL,*polygon_opt=NULL;
    int mode=0,angle=0; double x=0;
    size_layer(d,(V *)svrf_at(get(op,"operands"),0),layer,preserving,ctx);
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *m=(V *)svrf_at(mods,i),*val=(V *)svrf_at(get(m,"arguments"),0);
        Str k=svrf_text(get(m,"kind"));
        if (svrf_typeof(m)==SVRF_ARRAY && equals(svrf_text(svrf_at(m,0)),"BY")) distance=(V *)svrf_at(m,1);
        else if (is_node(m,N_SizeRestriction)) {
            mode=equals(k,"INSIDE OF") ? INSIDE : OUTSIDE;
            size_layer(d,get(m,"layer"),layer,preserving,ctx);
            val=get(m,"step");
            if (val && checked_scalar(d,val,&x,number_lookup,ctx)) {
                if (x<=0) size_error(d,val,"semantic.size.step","SIZE STEP must be positive");
                else if (off_database_grid(x,scale,val,NULL)) size_error(d,val,"semantic.size.precision","Distance must be integral in database units");
            }
        } else if (svrf_typeof(m)==SVRF_STRING) {
            if (equals(svrf_text(m),"OVERUNDER")) mode=OVERUNDER;
            if (equals(svrf_text(m),"UNDEROVER")) mode=UNDEROVER;
        } else if (is_node(m,N_GeometryOption)) {
            int known=val && (equals(k,"BEVEL") ? checked_finite_scalar(d,val,&x,number_lookup,ctx) :
                              checked_scalar(d,val,&x,number_lookup,ctx));
            if (equals(k,"TRUNCATE") && known && x<0)
                size_error(d,val,"semantic.size.truncate","SIZE TRUNCATE must be nonnegative");
            else if (equals(k,"MAXANGLE")) {
                angle=1;
                if (known && (x<90 || x>135))
                    size_error(d,val,"semantic.size.maxangle","SIZE MAXANGLE must be between 90 and 135");
            } else if (equals(k,"BEVEL")) {
                bevel=m;
                if (known && (x<1 || !is_integer(x) || !integral_operand(d,val,number_lookup,ctx)))
                    size_error(d,val,"semantic.size.bevel","SIZE BEVEL must be a positive integer");
            } else if (equals(k,"OVERLAP ONLY")) mode=OVERLAP;
            else if (equals(k,"BY POLYGON")) polygon_opt=m;
        }
    }
    if (distance && checked_scalar(d,distance,&x,number_lookup,ctx)) {
        if ((mode || bevel) && x<=0) size_error(d,distance,"semantic.size.distance","This SIZE option requires a positive BY distance");
        else if (off_database_grid(x,scale,distance,NULL)) size_error(d,distance,"semantic.size.precision","Distance must be integral in database units");
    }
    if (bevel && (angle || mode==OVERLAP || mode==OVERUNDER || mode==UNDEROVER))
        size_error(d,bevel,"semantic.size.bevel_conflict","SIZE BEVEL conflicts with the selected mode or MAXANGLE");
    if (polygon_opt && (mode==OVERLAP || mode==INSIDE || mode==OUTSIDE))
        size_error(d,polygon_opt,"semantic.size.polygon_conflict","SIZE BY POLYGON conflicts with the selected mode");
}
