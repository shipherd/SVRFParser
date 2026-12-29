#include "measurement_fields.h"

static const char *const words[]={"EXTENTS","CENTERS","SQUARES","INSIDE",NULL};
static const char *const of_word[]={"OF",NULL},*const layer_word[]={"LAYER",NULL};
enum { PRIMARY=1,CENTERS,SQUARES,INSIDE };
enum { P=1,L=2,F=4 };

static int element(const Parser *p,size_t i) {
    int k=measure_key(p,i,words);
    return k==INSIDE && !measure_key(p,nonl(p,i+1),of_word) ? 0 : k;
}
static size_t layer_end(const Parser *p,size_t i) {
    return element(p,i) || field_definition(p,i) ? SIZE_MAX : measure_atom_end(p,i);
}
static int field_ends(const Parser *p,size_t i,int key,size_t ends[2]) {
    if (key==INSIDE) {
        size_t j=nonl(p,nonl(p,i+1)+1);
        if (!measure_key(p,j,layer_word)) return 0;
        ends[0]=layer_end(p,nonl(p,j+1));
        return ends[0]!=SIZE_MAX;
    }
    ends[0]=i+1;
    if (key==CENTERS) {
        ends[1]=measure_scalar_end(p,nonl(p,i+1),element);
        if (ends[1]!=SIZE_MAX) return 2;
    }
    return 1;
}
/* At most three complete elements can belong to an independent physical row. */
static int row(const Parser *p,size_t i,unsigned seen) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_NL || p->t[i].tag==T_PP ||
        p->t[i].tag==T_AT || at(p,i,")") || at(p,i,"}")) return (seen&(P|L))==(P|L);
    int k=element(p,i);
    if (k==PRIMARY) return !(seen&P) && row(p,i+1,seen|P);
    if (k) {
        if (seen&F) return 0;
        size_t ends[2]; int count=field_ends(p,i,k,ends);
        for (int j=0;j<count;j++) if (p->t[ends[j]-1].a.line==p->t[i].a.line && row(p,ends[j],seen|F)) return 1;
        return 0;
    }
    size_t end=(seen&L) ? SIZE_MAX : layer_end(p,i);
    return end!=SIZE_MAX && p->t[end-1].a.line==p->t[i].a.line && row(p,end,seen|L);
}
int extents_separate_row(const Parser *p,size_t i) {
    return i && i<p->limit && p->t[i-1].tag==T_NL && row(p,i,0);
}
static int command(const Parser *p,size_t i) {
    size_t end=i;
    return field_starts_statement(p,i) && (op_start(p,i) || manual_at(p,i,&end));
}
static int available(const Parser *p,size_t end) {
    size_t i=nonl(p,end);
    return layer_end(p,i)!=SIZE_MAX &&
        !(p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && has(p,i,F_INFIX_BP)) &&
        !(i!=end && (command(p,i) || infix_line(p,i) || row(p,i,0)));
}
size_t extents_primary(const Parser *p,size_t start,int left) {
    Parser look; operation_lookahead(p,&look);
    if (left && extents_separate_row(&look,start)) return SIZE_MAX;
    int k=element(&look,start);
    if (k==PRIMARY) return left && available(&look,start+1) ? SIZE_MAX : start;
    if (k) {
        size_t ends[2]; int count=field_ends(&look,start,k,ends);
        for (int j=0;j<count;j++) {
            size_t i=nonl(&look,ends[j]);
            if (element(&look,i)==PRIMARY) {
                if (!left || !available(&look,i+1)) return i;
            } else if (!left) {
                size_t end=layer_end(&look,i);
                if (end!=SIZE_MAX) {
                    size_t op=nonl(&look,end);
                    if (element(&look,op)==PRIMARY && !available(&look,op+1)) return op;
                }
            }
        }
    }
    return SIZE_MAX;
}
static int with_size(const Parser *p,size_t field,size_t primary,V *layer) {
    size_t i=nonl(p,field);
    if (i>primary && i!=field && row(p,i,0)) return 0;
    if (layer) return 1;
    size_t end=measure_scalar_end(p,i,element);
    if (end==SIZE_MAX) return 0;
    size_t next=nonl(p,end);
    if (next<primary) {
        size_t layer_stop=layer_end(p,next);
        if (layer_stop!=SIZE_MAX && nonl(p,layer_stop)==primary) return 1;
    }
    return available(p,next==primary ? primary+1 : end);
}
static V *argument(Parser *p,size_t primary,const char *op,const char *label,Context ctx) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    int before=i<primary && !element(&view,i) && !field_definition(&view,i);
    if (i!=p->i && i<view.limit) {
        size_t end=ctx==LAYER ? layer_end(&view,i) : SIZE_MAX;
        int own_mode=end!=SIZE_MAX && element(&view,nonl(&view,end))>PRIMARY && !row(&view,i,0);
        if (before || own_mode || (view.t[i].tag==T_ID && !command(&view,i) &&
            !infix_line(&view,i) && !field_definition(&view,i))) {
            claim_token(p,&view,i); p->i=i;
        }
    }
    return measure_arg(p,words,ctx,ctx==LAYER ? 50 : 35,MEASURE_KEEP_NEXT,op,ctx==SCALAR && !before ? NULL : label);
}
V *extents_op(Parser *p,size_t start,size_t primary,V *layer) {
    Doc *d=p->d; V *fields=list(d);
    if (p->i>primary) p->i=primary;
    for (;;) {
        Parser view; operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (i==primary) { claim_token(p,&view,i); p->i=i+1; continue; }
        int k=element(&view,i);
        if (k>PRIMARY && i>primary && layer && extents_separate_row(&view,i)) break;
        if (k>PRIMARY) {
            if (svrf_count(fields)) measure_issue(p,lit("EXTENTS accepts only one output mode"),i);
            const char *kind=words[k-1]; V *args=list(d);
            claim_token(p,&view,i); p->i=i+1;
            if (k==INSIDE) {
                kind="INSIDE OF LAYER";
                measure_require(p,"OF",kind); measure_require(p,"LAYER",kind);
                add(d,args,argument(p,primary,kind,"a restriction layer",LAYER));
            } else if (k==CENTERS && with_size(&view,p->i,primary,layer)) {
                V *size=argument(p,primary,"CENTERS","a size",SCALAR);
                if (size) add(d,args,size);
            }
            add(d,fields,measure_option(p,kind,args,i));
        } else if (!layer) {
            measure_resume_before_field(p,1,words);
            layer=argument(p,primary,"EXTENTS","an input layer",LAYER);
        } else break;
    }
    V *n=node(d,N_DRCOp,range(p,start,p->i)),*args=list(d);
    add(d,args,layer); field(n,"op",strv(d,lit("EXTENTS"))); field(n,"operands",args);
    field(n,"constraints",list(d)); field(n,"modifiers",fields);
    measure_resume(p); return n;
}
void check_extents_tail(Parser *p) {
    measure_no_extra_field(p,"EXTENTS");
    Parser view; operation_lookahead(p,&view);
    size_t i=p->i,end=i;
    if (i && i<view.limit && view.t[i].tag==T_ID && view.t[i-1].tag!=T_NL && !field_definition(&view,i) &&
        (i+1>=view.limit || view.t[i+1].tag==T_NL || view.t[i+1].tag==T_END || at(&view,i+1,")") || at(&view,i+1,"}")) &&
        !has(&view,i,F_INFIX_BP) && !op_start(&view,i) && !manual_at(&view,i,&end))
        measure_issue(p,lit("Unexpected extra value after EXTENTS"),i);
}
