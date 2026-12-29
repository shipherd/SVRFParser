#include "measurement_fields.h"

enum { NONE, OBTUSE, CENTERLINE, TOLERANCE, RECTDEN, ELLIPSEDEN, EDGE, INSIDE, WINDOW, STEP, BACKUP, CENTERS, ERROR_ONLY, RDB };
static const char *const angle_words[]={"OBTUSE","PATH_CENTERLINE","TOLERANCE",NULL};
static const char *const cog_words[]={"RECTDEN","ELLIPSEDEN","EDGE","INSIDE","WINDOW","STEP","BACKUP","CENTERS","ERROR","RDB",NULL};
static const char *const of_word[]={"OF",NULL};
static const char *const convex_words[]={"ANGLE1","LENGTH1","ANGLE2","LENGTH2","WITH","ANGLE",NULL};
enum { A_INSIDE=1, A_OUTSIDE, A_EXTEND, A_OVERLAP, A_MAXLENGTH, A_MINLENGTH,
       A_OFFSET_ONLY, A_FILL_IN, A_FILL_OUT, A_FILL_EXT, A_FILL_OVL, A_HORIZONTAL, A_VERTICAL };
static const char *const align_words[]={"INSIDE","OUTSIDE","EXTEND","OVERLAP","MAXLENGTH","MINLENGTH",
    "OFFSET_ONLY","FILL_IN","FILL_OUT","FILL_EXT","FILL_OVL","HORIZONTAL","VERTICAL",NULL};
static const char *const align_by[]={"INSIDE BY","OUTSIDE BY","EXTEND BY","OVERLAP BY"};
static int align_field_at(const Parser *p,size_t i) {
    static const char *const by[]={"BY",NULL};
    int k=measure_key(p,i,align_words);
    return k && (k>A_OVERLAP || measure_key(p,nonl(p,i+1),by)) ? k : 0;
}
typedef struct { Str message; size_t at; } AlignFault;
static void align_fault(AlignFault *fault,Str message,size_t at_index) {
    if (!fault->message.size) { fault->message=message; fault->at=at_index; }
}
void dfm_align(Parser *p,V *n) {
    Doc *d=p->d;
    V *layers=get(n,"operands"),*options=get(n,"modifiers");
    Parser view;
    AlignFault fault={0};
    while (svrf_count(layers)<2) {
        const char *label=svrf_count(layers) ? "a reference layer" : "a primary layer";
        size_t j=field_peek(p,&view);
        if (measure_key(&view,j,align_words)) {
            align_fault(&fault,join(d,lit("DFM ALIGN requires "),lit(label)),j); break;
        }
        add(d,layers,measure_arg(p,align_words,LAYER,50,0,"DFM ALIGN",label));
    }
    size_t i=field_peek(p,&view);
    int k=measure_key(&view,i,align_words);
    if (k==A_HORIZONTAL || k==A_VERTICAL) {
        claim_token(p,&view,i); p->i=i+1;
        add(d,options,measure_option(p,align_words[k-1],list(d),i));
    } else if (k) align_fault(&fault,lit("DFM ALIGN requires HORIZONTAL or VERTICAL"),i);
    else if (part(&view,i) && !field_definition(&view,i) && !field_starts_statement(&view,i) &&
             align_field_at(&view,nonl(&view,i+1))) {
        align_fault(&fault,lit("DFM ALIGN requires HORIZONTAL or VERTICAL"),i);
        claim_token(p,&view,i); p->i=i+1;
    }
    else measure_issue(p,lit("DFM ALIGN requires HORIZONTAL or VERTICAL"),i);
    unsigned seen=0;
    for (;;) {
        i=field_peek(p,&view); k=align_field_at(&view,i);
        if (!k) break;
        if (k==A_HORIZONTAL || k==A_VERTICAL) {
            align_fault(&fault,lit("DFM ALIGN accepts one orientation"),i);
            claim_token(p,&view,i); p->i=i+1; continue;
        }
        const char *name=k<=A_OVERLAP ? align_by[k-1] : align_words[k-1];
        if (seen & (1u<<k)) align_fault(&fault,join(d,lit("Repeated DFM ALIGN option: "),lit(align_words[k-1])),i);
        seen |= 1u<<k;
        claim_token(p,&view,i); p->i=i+1;
        if (k<=A_OVERLAP) measure_require(p,"BY",align_words[k-1]);
        V *args=list(d);
        if (k!=A_OFFSET_ONLY) {
            size_t j=field_peek(p,&view);
            if (j<view.limit && view.t[j].tag==T_STR && !field_definition(&view,j)) {
                align_fault(&fault,join(d,lit(name),lit(" requires a distance")),j);
                claim_token(p,&view,j); p->i=j+1;
            } else if (measure_key(&view,j,align_words)) align_fault(&fault,join(d,lit(name),lit(" requires a distance")),j);
            else add(d,args,measure_arg(p,align_words,SCALAR,35,1,name,"a distance"));
        }
        add(d,options,measure_option(p,name,args,i));
    }
    if (fault.message.size) measure_issue(p,fault.message,fault.at);
    for (k=A_INSIDE;k<=A_EXTEND;k++) if (!(seen & (1u<<k)))
        measure_issue(p,join(d,lit("DFM ALIGN requires "),lit(align_by[k-1])),SIZE_MAX);
    measure_resume(p);
}
void convex_edge(Parser *p,V *n) {
    V *ops=get(n,"operands");
    if (!svrf_count(ops)) add(p->d,ops,measure_arg(p,convex_words,LAYER,50,0,"CONVEX EDGE","a layer"));
    measure_bounds(p,get(n,"constraints"),convex_words,"CONVEX EDGE",1);
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,convex_words);
        if (!k) break;
        size_t next=nonl(&view,i+1);
        const char *key=convex_words[k-1];
        if (!strcmp(key,"WITH") && (!at(&view,next,"LENGTH") || field_definition(&view,next))) break;
        if (!strcmp(key,"ANGLE") && !has(&view,next,F_COMPARISON_SYMBOLS)) break;
        claim_token(p,&view,i); p->i=i+1;
        if (!strcmp(key,"WITH")) { measure_require(p,"LENGTH","WITH"); key="WITH LENGTH"; }
        V *args=list(p->d); measure_bounds(p,args,convex_words,key,1);
        if (!svrf_count(args)) measure_issue(p,join(p->d,lit(key),lit(" requires a constraint")),SIZE_MAX);
        add(p->d,get(n,"modifiers"),measure_option(p,key,args,i));
    }
    measure_resume(p);
}
static int option(const Parser *p,size_t i,int cog) {
    int k=measure_key(p,i,cog ? cog_words : angle_words);
    return k && cog ? k+RECTDEN-1 : k;
}
V *finish_angle(Parser *p,size_t a,V *v,V *cs) {
    Doc *d=p->d; V *ms=list(d);
    if (!svrf_count(cs)) measure_bounds(p,cs,angle_words,"ANGLE",0);
    for (;;) {
        Parser view; size_t i=field_peek(p,&view); int k=option(&view,i,0);
        if (!k) break;
        claim_token(p,&view,i); p->i=i+1;
        const char *name="OBTUSE"; V *args=list(d);
        if (k==CENTERLINE) { measure_require(p,"ONLY","PATH_CENTERLINE"); name="PATH_CENTERLINE ONLY"; }
        if (k==TOLERANCE) { add(d,args,measure_arg(p,angle_words,SCALAR,35,0,"ANGLE TOLERANCE","a deviation")); name="TOLERANCE"; }
        add(d,ms,measure_option(p,name,args,i));
    }
    measure_resume(p);
    if (!svrf_count(cs) && !svrf_count(ms)) return v;
    V *n=node(d,N_ConstrainedExpr,range(p,a,p->i)); field(n,"expr",v); field(n,"constraints",cs); field(n,"modifiers",ms); return n;
}
V *angle_geometry(Parser *p,size_t a,V *left) {
    Doc *d=p->d; V *cs=list(d);
    if (!left) { measure_bounds(p,cs,angle_words,"ANGLE",0); left=measure_arg(p,angle_words,LAYER,50,0,"ANGLE","a layer"); }
    V *v=node(d,N_UnaryOp,range(p,a,p->i)); field(v,"op",strv(d,lit("ANGLE"))); field(v,"operand",left);
    return finish_angle(p,a,v,cs);
}
void cog_geometry(Parser *p,V *op) {
    Doc *d=p->d; V *cs=get(op,"constraints"),*ms=get(op,"modifiers");
    if (!svrf_count(get(op,"operands"))) add(d,get(op,"operands"),measure_arg(p,cog_words,LAYER,50,0,"DFM COG","a layer"));
    Parser view; size_t a=field_peek(p,&view);
    int mode=option(&view,a,1);
    V *bs=cs;
    if (mode==RECTDEN || mode==ELLIPSEDEN) { claim_token(p,&view,a); p->i=a+1; bs=list(d); }
    measure_bounds(p,bs,cog_words,"DFM COG",0);
    if (!svrf_count(bs)) measure_issue(p,lit("DFM COG requires a constraint"),SIZE_MAX);
    if (bs!=cs) add(d,cs,measure_option(p,mode==RECTDEN ? "RECTDEN" : "ELLIPSEDEN",bs,a));
    for (;;) {
        size_t i=field_peek(p,&view); int k=option(&view,i,1);
        if (!k) break;
        if (k==RECTDEN || k==ELLIPSEDEN) measure_issue(p,lit("DFM COG accepts one constraint mode"),i);
        if (k==INSIDE) {
            size_t j=nonl(&view,i+1);
            if (!at(&view,j,"OF") || !measure_key(&view,j,of_word)) break;
        }
        claim_token(p,&view,i); p->i=i+1; V *args=list(d);
        const char *name="BACKUP";
        if (k==WINDOW || k==STEP) {
            add(d,args,measure_arg(p,cog_words,SCALAR,35,0,k==WINDOW ? "DFM COG WINDOW" : "DFM COG STEP","a dimension"));
            V *second=measure_arg(p,cog_words,SCALAR,35,0,NULL,NULL); if (second) add(d,args,second);
            V *m=node(d,N_DensityDimensions,range(p,i,p->i)); field(m,"kind",strv(d,spelling(p,i)));
            field(m,"values",args); add(d,ms,m); continue;
        }
        if (k==INSIDE) {
            measure_require(p,"OF","INSIDE"); name="INSIDE OF";
            if (field_take(p,"EXTENT")) name="INSIDE OF EXTENT";
            else if (field_take(p,"LAYER")) {
                name="INSIDE OF LAYER"; add(d,args,measure_arg(p,cog_words,LAYER,50,0,"INSIDE OF LAYER","a layer"));
                size_t j=field_peek(p,&view);
                if (field_take(p,"BY")) {
                    measure_require(p,"POLYGON","BY"); V *v=node(d,N_OperationClause,range(p,j,p->i));
                    field(v,"text",strv(d,lit("BY POLYGON"))); add(d,args,v);
                }
            } else for (int n=0;n<4;n++) {
                size_t j=field_peek(p,&view);
                if (at(&view,j,"-")) measure_issue(p,lit("Negative INSIDE OF coordinates require parentheses"),j);
                add(d,args,measure_arg(p,cog_words,SCALAR,35,0,"INSIDE OF","four coordinates"));
            }
        } else if (k==CENTERS) {
            if (field_take(p,"MAX")) name="CENTERS MAX";
            else { name="CENTERS"; add(d,args,measure_arg(p,cog_words,SCALAR,35,0,"CENTERS","a size or MAX")); }
        } else if (k==EDGE) {
            name="EDGE COUNT"; measure_require(p,"COUNT","EDGE"); add(d,args,measure_arg(p,cog_words,SCALAR,35,0,"EDGE COUNT","an edge count"));
        } else if (k==ERROR_ONLY) { measure_require(p,"ONLY","ERROR"); name="ERROR ONLY"; }
        else if (k==RDB) {
            size_t j=field_peek(p,&view);
            V *dest=option(&view,j,1) ? NULL : field_literal(p,NULL,1);
            if (!dest) measure_issue(p,lit("DFM COG RDB requires a filename"),j);
            V *v=node(d,N_StringLiteral,range(p,j,p->i)); field(v,"value",strv(d,svrf_text(dest))); add(d,args,v); name="RDB";
        }
        add(d,ms,measure_option(p,name,args,i));
    }
    measure_resume(p);
}
