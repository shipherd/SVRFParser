#include "measurement_fields.h"
#include "conditional_fields.h"
#include "directive_scalars.h"

static const char *const grow_keys[]={"TARGETAREA","MINWIDTH","SPACE","STEP","ITERATIONS",NULL};
static const char *const heads[]={"SPACE","WIDTH","WIDTH1","WIDTH2","OPPOSITE","SQUARE","PROJECTING","EXCLUDE",
    "MAXIMUM","NOEMPTY","WINDOW","STEP","INSIDE","BY","NOPSEUDO","REGION","MEASURE","RDB","ONLY",NULL};
static const char *const rows[]={"SPACE","WIDTH",NULL};
enum { ROW_SPACE=1, ROW_WIDTH };
static const char *const details[]={"WIDTH1","WIDTH2","OPPOSITE","SQUARE","PROJECTING","EXCLUDE",NULL};
enum { WIDTH1=1, WIDTH2, OPPOSITE, SQUARE, PROJECTING, EXCLUDE };
static const char *const reports[]={"MAXIMUM","NOEMPTY","WINDOW","STEP","INSIDE","BY","NOPSEUDO",NULL};
enum { MAXIMUM=1, NOEMPTY, WINDOW, STEP, INSIDE, BY, NOPSEUDO };
static const char *const of_word[]={"OF",NULL};
static const char *const end_fields[]={"SPACE","WIDTH","RDB",NULL};
static const char *const header_tail[]={"REGION","MEASURE","BY",NULL};
static const char *const polygon[]={"POLYGON",NULL};

static int peek(Parser *p,Parser *v,size_t *i,const char *const words[]) {
    operation_lookahead(p,v); *i=nonl(v,p->i); return measure_key(v,*i,words);
}
static void consume(Parser *p,const Parser *v,size_t i) { claim_token(p,v,i); p->i=i+1; }
static void fail2(Parser *p,const char *prefix,const char *suffix,size_t index) {
    measure_issue(p,join(p->d,lit(prefix),lit(suffix)),index);
}
void dfm_grow(Parser *p,V *op) {
    Doc *d=p->d; V *ms=get(op,"modifiers"),*args=get(op,"operands");
    size_t start=p->i,begin=svrf_value_span(op).begin.byte;
    while (start && p->t[start-1].a.byte>=begin) start--;
    if (!svrf_count(args)) add(d,args,measure_arg(p,grow_keys,LAYER,50,0,"DFM GROW","a layer"));
    Parser v; size_t i;
    for (int k=0;grow_keys[k];k++) {
        if (peek(p,&v,&i,grow_keys)!=k+1) fail2(p,"DFM GROW requires ",grow_keys[k],i);
        consume(p,&v,i);
        size_t j=field_peek(p,&v); V *value=NULL,*values=list(d);
        if (strcmp(grow_keys[k],"SPACE") && j<v.limit && v.t[j].tag==T_STR && !field_definition(&v,j)) {
            consume(p,&v,j); value=node(d,N_StringLiteral,range(p,j,p->i)); field(value,"value",strv(d,spelling(p,j)));
        } else {
            static const char *const labels[]={"DFM GROW TARGETAREA","DFM GROW MINWIDTH","DFM GROW SPACE","DFM GROW STEP","DFM GROW ITERATIONS"};
            value=measure_arg(p,grow_keys,SCALAR,35,1,labels[k],"a numeric value");
        }
        add(d,values,value); add(d,ms,measure_option(p,grow_keys[k],values,i));
    }
    if (peek(p,&v,&i,grow_keys) && !measure_next_infix(p,"DFM GROW",NULL)) {
        claim_token(p,&v,i);
        scalar_issue(p,i,lit("Repeated DFM GROW field"));
    }
    /* A nested GROW may still be followed by another operand of its parent. */
    if (!start || p->t[start-1].tag==T_NL || at(p,start-1,"=") || at(p,start-1,"{")) {
        if (i==p->i && (part(&v,i) || at(&v,i,"(") || at(&v,i,"$")) &&
                !has(&v,i,F_INFIX_BP) && !scalar_boundary(&v,i,0)) {
            claim_token(p,&v,i);
            scalar_issue(p,i,lit("Unexpected extra value after DFM GROW"));
        }
    }
    measure_resume(p);
}
static V *required_bounds(Parser *p,const char *key) {
    V *args=list(p->d);
    measure_bounds(p,args,heads,key,1);
    if (!svrf_count(args)) fail2(p,key," requires a constraint",SIZE_MAX);
    return args;
}
typedef struct { int row,td; const char *const *keys; } OptionGrammar;
static V *row_option(Parser *p,size_t i,int k,const OptionGrammar *g,int guarded) {
    Doc *d=p->d; const char *key=details[k-1]; V *args;
    if (k==WIDTH1 || k==WIDTH2 || k==PROJECTING) {
        if (!guarded && k!=PROJECTING && g->row!=ROW_SPACE) fail2(p,key," requires a SPACE row",i);
        args=required_bounds(p,key);
    } else {
        args=list(d);
        if (k==OPPOSITE && field_take(p,"EXTENDED")) {
            key="OPPOSITE EXTENDED"; add(d,args,measure_arg(p,heads,SCALAR,35,1,key,"a distance"));
        } else if (k==EXCLUDE) {
            if (!guarded && (!g->td || g->row!=ROW_SPACE)) measure_issue(p,lit("EXCLUDE SHIELDED requires a TDDRC SPACE row"),i);
            measure_require(p,"SHIELDED","EXCLUDE"); key="EXCLUDE SHIELDED";
            V *level=measure_arg(p,heads,SCALAR,35,1,NULL,NULL); if (level) add(d,args,level);
        }
    }
    return measure_option(p,key,args,i);
}
static V *report_option(Parser *p,size_t i,int key) {
    Doc *d=p->d; V *values=list(d); const char *name=reports[key-1];
    if (key==WINDOW || key==STEP) {
        add(d,values,measure_arg(p,heads,SCALAR,35,1,name,"a dimension"));
        V *v2=measure_arg(p,heads,SCALAR,35,1,NULL,NULL); if (v2) add(d,values,v2);
        V *dim=node(d,N_DensityDimensions,range(p,i,p->i)); field(dim,"kind",strv(d,lit(name)));
        field(dim,"values",values); return dim;
    }
    if (key==MAXIMUM) {
        if (field_take(p,"ALL")) name="MAXIMUM ALL";
        else add(d,values,measure_arg(p,heads,SCALAR,35,1,"MAXIMUM","a value or ALL"));
    } else if (key==INSIDE) {
        measure_require(p,"OF","INSIDE"); name="INSIDE OF";
        if (field_take(p,"EXTENT")) name="INSIDE OF EXTENT";
        else if (field_take(p,"LAYER")) {
            name="INSIDE OF LAYER"; add(d,values,measure_arg(p,heads,LAYER,50,0,name,"a layer"));
        } else for (int j=0;j<4;j++) add(d,values,measure_arg(p,heads,SCALAR,50,1,name,"four coordinates"));
    } else if (key==BY) {
        measure_require(p,"CELL","BY"); name=field_take(p,"NOPSEUDO") ? "BY CELL NOPSEUDO" : "BY CELL";
    } else if (key==NOPSEUDO) measure_issue(p,lit("NOPSEUDO requires BY CELL"),i);
    return measure_option(p,name,values,i);
}
static V *read_option(Parser *p,const Parser *v,size_t i,int key,const OptionGrammar *g,int guarded) {
    if (!key || (!g->row && key==INSIDE && !measure_key(v,nonl(v,i+1),of_word))) return NULL;
    consume(p,v,i);
    return g->row ? row_option(p,i,key,g,guarded) : report_option(p,i,key);
}
static V *guarded_option(Parser *p,size_t i,void *context) {
    OptionGrammar *g=context;
    return read_option(p,p,i,measure_key(p,i,g->keys),g,1);
}
static int owns_detail(const Parser *p,size_t i) {
    size_t j=nonl(p,i+1);
    if (at(p,i,"WIDTH1") || at(p,i,"WIDTH2") || at(p,i,"PROJECTING")) return has(p,j,F_COMPARISON_SYMBOLS);
    return !at(p,i,"EXCLUDE") || at(p,j,"SHIELDED");
}
static int owns_report_option(const Parser *p,size_t i) {
    return !at(p,i,"BY") || at(p,nonl(p,i+1),"CELL");
}
static void table_options(Parser *p,V *out,OptionGrammar g) {
    unsigned seen=0;
    for (;;) {
        Parser v; size_t i=choice_peek(p,&v); V *m;
        if (condition_open(&v,i)) m=field_choice(p,&v,i,guarded_option,&g,g.row ? owns_detail : owns_report_option);
        else {
            int key=measure_key(&v,i,g.keys);
            m=read_option(p,&v,i,key,&g,0);
            if (m) {
                int metric=g.row && (key==SQUARE || key==OPPOSITE);
                unsigned flag=1u<<(metric ? OPPOSITE : key);
                if (seen&flag) fail2(p,g.row ? "Repeated measurement row " : "Repeated measurement RDB ",
                                     metric ? "metric" : g.keys[key-1],i);
                seen|=flag;
            }
        }
        if (!m) break;
        add(p->d,out,m);
    }
}
static V *table_row(Parser *p,size_t start,int row,int td) {
    const char *name=rows[row-1]; V *fields=required_bounds(p,name);
    table_options(p,fields,(OptionGrammar){row,td,details});
    return measure_option(p,name,fields,start);
}
static V *measurement_report(Parser *p,size_t start) {
    Doc *d=p->d; int only=field_take(p,"ONLY"); Parser v; size_t i;
    int key=peek(p,&v,&i,heads);
    V *dest=key ? NULL : field_literal(p,NULL,1);
    if (!dest) measure_issue(p,lit("Measurement RDB requires a filename"),i);
    V *args=list(d),*path=node(d,N_StringLiteral,range(p,i,p->i)); field(path,"value",strv(d,svrf_text(dest))); add(d,args,path);
    table_options(p,args,(OptionGrammar){0,0,reports});
    return measure_option(p,only ? "RDB ONLY" : "RDB",args,start);
}
static V *read_table_field(Parser *p,const Parser *view,size_t i,int key,int td) {
    consume(p,view,i);
    return key<=ROW_WIDTH ? table_row(p,i,key,td) : measurement_report(p,i);
}
static V *guarded_table_field(Parser *p,size_t i,void *ctx) {
    int key=measure_key(p,i,end_fields);
    return key ? read_table_field(p,p,i,key,*(int *)ctx) : NULL;
}
static int owns_error(const Parser *p,size_t i) {
    int key=measure_key(p,i,end_fields);
    return key>ROW_WIDTH || (key && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS));
}
void measurement_table(Parser *p,V *op,int td) {
    Doc *d=p->d; Parser v; size_t i=field_peek(p,&v); const char *name=td ? "TDDRC" : "DFM MEASURE";
    V *args=get(op,"operands"),*ms=get(op,"modifiers");
    if (!svrf_count(args)) {
        int edge=field_take(p,"["); V *layer=measure_arg(p,heads,LAYER,50,0,name,"a layer");
        if (edge) {
            if (!field_take(p,"]")) measure_issue(p,lit("Expected ] after measurement input layer"),SIZE_MAX);
            V *b=node(d,N_BracketExpr,range(p,i,p->i)),*items=list(d); add(d,items,layer); field(b,"items",items); layer=b;
        }
        add(d,args,layer);
    }
    i=field_peek(p,&v);
    if (field_take(p,"REGION")) add(d,ms,measure_option(p,"REGION",list(d),i));
    i=field_peek(p,&v);
    if (field_take(p,"BY")) {
        measure_require(p,"POLYGON","BY"); add(d,ms,measure_option(p,"BY POLYGON",list(d),i));
        i=field_peek(p,&v);
        if (field_take(p,"MEASURE")) {
            measure_require(p,"ALL","MEASURE"); add(d,ms,measure_option(p,"MEASURE ALL",list(d),i));
        }
    }
    int started=0,direct_report=0;
    for (;;) {
        i=choice_peek(p,&v); V *field;
        if (condition_open(&v,i)) field=field_choice(p,&v,i,guarded_table_field,&td,owns_error);
        else {
            int key=measure_key(&v,i,end_fields);
            if (!key || (!started && key>ROW_WIDTH)) break;
            field=read_table_field(p,&v,i,key,td);
            if (direct_report) measure_issue(p,lit("Measurement RDB must follow all rows"),i);
            if (key>ROW_WIDTH) {
                if (td) measure_issue(p,lit("TDDRC does not accept a measurement RDB"),i);
                direct_report=1;
            }
        }
        if (!field) break;
        add(d,ms,field); started=1;
    }
    if (!started) fail2(p,name," requires a SPACE or WIDTH row",i);
    int misplaced=measure_key(&v,i,header_tail);
    if (misplaced==1 || misplaced==2 || (misplaced==3 && measure_key(&v,nonl(&v,i+1),polygon)))
        measure_issue(p,lit("Measurement header options must precede all rows"),i);
    measure_resume(p);
}
