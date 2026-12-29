#include "measurement_fields.h"
#include "pp_guards.h"

enum { WINDOW=1, CENTERS, NUMWIN, OVERLAP, STEP, ANNOTATE, COMMENT, INSIDE, RDB, BY, BACKUP,
       ALLDEPTH, NOHIER, NOPSEUDO, RESULT, COORD, DV, DX, ONLY, CENTERED, FORMULA };
static const char *const heads[]={"WINDOW","CENTERS","NUMWIN","OVERLAP","STEP","ANNOTATE","COMMENT","INSIDE",
    "RDB","BY","BACKUP","ALLDEPTH","NOHIER","NOPSEUDO","RESULT","COORD","DV","DX","ONLY","CENTERED",NULL};
static const char *const of[]={"OF",NULL};
static size_t peek(Parser *p,Parser *v) { operation_lookahead(p,v); return nonl(v,p->i); }
static int word(const Parser *p,const Parser *v,size_t i) {
    int k=measure_key(v,i,heads);
    if (k==INSIDE && !measure_key(v,nonl(v,i+1),of)) return 0;
    return k && (i==p->i || !infix_line(v,i)) ? k : 0;
}
static V *number(Parser *p,int k,int optional) {
    return measure_arg(p,heads,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,heads[k-1],optional ? NULL : "a value");
}
static V *literal(Parser *p,const char *label,int path) {
    Parser v; size_t i=peek(p,&v);
    measure_next_infix(p,label,"a literal value");
    if (p->limit==p->window.end && v.limit<p->window.ceiling) v.limit=p->window.ceiling;
    int reserved=measure_key(&v,i,heads) && compact_field_end(&v,i,path)==i+1;
    V *a=reserved ? NULL : field_literal(p,NULL,path);
    if (!a) measure_issue(p,join(p->d,lit(label),lit(" requires a literal value")),i);
    V *x=node(p->d,N_StringLiteral,range(p,i,p->i)); field(x,"value",strv(p->d,svrf_text(a))); return x;
}
static V *formula(Parser *p,size_t start) {
    Parser v; size_t i=field_peek(p,&v);
    if (i>=v.limit || at(&v,i,"]") || at(&v,i,"}") || field_definition(&v,i) || (v.t[i].tag==T_PP && !property_control(&v,i)))
        measure_issue(p,lit("DFM ANALYZE requires a bracketed expression"),i);
    claim_token(p,&v,i); p->i=i;
    V *value=expr(p,0,PROPERTY_VALUE);
    if (!field_take(p,"]")) measure_issue(p,lit("DFM ANALYZE expression requires ]"),SIZE_MAX);
    V *cs=list(p->d); measure_bounds(p,cs,heads,"DFM ANALYZE",MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
    V *out=node(p->d,N_AnalyzeFormula,range(p,start,p->i));
    field(out,"expression",value); field(out,"constraints",cs); return out;
}
static V *read_field(Parser *p,size_t start,int k) {
    Doc *d=p->d; Parser v; const char *name=heads[k-1]; V *args=list(d);
    if (k==ANNOTATE) return annotation_field(p,start);
    if (k==COMMENT) add(d,args,literal(p,name,0));
    else if (k<=STEP) {
        V *x=number(p,k,k==CENTERS);
        if (x) { add(d,args,x); x=number(p,k,1); if (x) add(d,args,x); }
    } else if (k==INSIDE) {
        measure_require(p,"OF",name); name="INSIDE OF";
        if (field_take(p,"EXTENT")) name="INSIDE OF EXTENT";
        else if (field_take(p,"LAYER")) {
            name="INSIDE OF LAYER"; add(d,args,measure_arg(p,heads,LAYER,50,MEASURE_KEEP_NEXT,name,"a boundary layer"));
            size_t j=peek(p,&v);
            if (word(p,&v,j)==CENTERED) {
                claim_token(p,&v,j); p->i=j+1;
                V *values=list(d); add(d,values,number(p,CENTERED,0));
                add(d,args,measure_option(p,"CENTERED",values,j));
            }
        } else for (size_t j=0;j<4;j++) {
            size_t i=peek(p,&v);
            Str token=i<v.limit ? raw(&v,i) : (Str){0};
            if (token.size && token.data[0]=='-')
                measure_issue(p,lit("Parenthesize negative boundary coordinates"),i);
            add(d,args,measure_arg(p,heads,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,name,"a value"));
        }
    } else if (k==RDB || k==BY) {
        if (k==BY) { measure_require(p,"CELL",name); name="BY CELL"; }
        for (;;) {
            size_t j=peek(p,&v); int flag=word(p,&v,j);
            if (k==RDB ? flag<COORD || flag>ONLY : flag<ALLDEPTH || flag>RESULT) break;
            if (k==RDB && compact_field_end(&v,j,1)!=j+1) break;
            claim_token(p,&v,j); p->i=j+1;
            const char *label=heads[flag-1]; V *values=list(d);
            if (flag==RESULT) {
                measure_require(p,"CELLS",label); label="RESULT CELLS"; add(d,values,literal(p,label,0));
            }
            add(d,args,measure_option(p,label,values,j));
        }
        if (k==RDB) add(d,args,literal(p,name,1));
    } else if (k!=BACKUP) measure_issue(p,join(d,lit(name),lit(" requires its owning clause")),start);
    return measure_option(p,name,args,start);
}
void dfm_analyze(Parser *p,V *op) {
    Doc *d=p->d; Parser v; size_t i; V *layers=get(op,"operands"),*ms=get(op,"modifiers");
    for (;;) {
        i=peek(p,&v);
        if (word(p,&v,i) || (!part(&v,i) && !at(&v,i,"(") && !at(&v,i,"$")) || field_definition(&v,i) ||
            (i!=p->i && (field_starts_statement(&v,i) || infix_line(&v,i))) ||
            (svrf_count(layers) && has(&v,i,F_INFIX_BP))) break;
        claim_token(p,&v,i);
        add(d,layers,measure_arg(p,heads,LAYER,50,0,"DFM ANALYZE","an input layer"));
    }
    if (!svrf_count(layers)) measure_issue(p,lit("DFM ANALYZE requires an input layer"),i);
    for (;;) {
        i=peek(p,&v); int k=word(p,&v,i);
        if (at(&v,i,"[")) { claim_token(p,&v,i); p->i=i+1; add(d,ms,formula(p,i)); }
        else if (k) { claim_token(p,&v,i); p->i=i+1; add(d,ms,read_field(p,i,k)); }
        else {
            if (has(&v,i,F_COMPARISON_SYMBOLS))
                measure_issue(p,lit("A DFM ANALYZE constraint must immediately follow its bracketed expression"),i);
            if (i==p->i && i<v.limit && !field_definition(&v,i) &&
                (v.t[i].tag==T_NUM || v.t[i].tag==T_STR || at(&v,i,"(") || at(&v,i,"$") ||
                 (v.t[i].tag==T_ID && !has(&v,i,F_INFIX_BP) && !field_starts_statement(&v,i))))
                measure_issue(p,lit("Unexpected DFM ANALYZE field"),i);
            break;
        }
    }
    measure_resume(p);
}

typedef struct { const char *name; size_t minimum; unsigned kinds; } Measure;
static const Measure measures[]={
#include "dfm_measurements.inc"
};
static const Measure *measurement(Str name) {
    for (size_t i=0;i<sizeof(measures)/sizeof(*measures);i++) if (equals(name,measures[i].name)) return &measures[i];
    return NULL;
}
int geometric_measurement(Str name) {
    return !equals(name,"COUNT") && (measurement(name) || equals(name,"PERIM") || equals(name,"PERIMX") ||
           equals(name,"PERIMY") || equals(name,"PERIMXP") || equals(name,"PERIMYP"));
}
static int kind(V *f) {
    Str k=svrf_text(get(f,"kind"));
    if (equals(k,"BY CELL")) return BY;
    if (equals(k,"RESULT CELLS")) return RESULT;
    if (equals(k,"INSIDE OF") || equals(k,"INSIDE OF EXTENT") || equals(k,"INSIDE OF LAYER")) return INSIDE;
    for (int j=1;j<=CENTERED;j++) if (equals(k,heads[j-1])) return j;
    return 0;
}
#define issue(x,k,msg) diagnostic(d,"semantic.analyze." k,lit(msg),SVRF_ERROR,svrf_value_span(x))
#define flag(k) (1u<<(k))
static void duplicate(Doc *d,V *x,int k,unsigned *seen) {
    if (*seen&flag(k)) issue(x,"duplicate","Repeated analysis field");
    *seen|=flag(k);
}
static int contains_layer(Doc *d,V *items,LayerOperandKey target,int allow_dynamic) {
    for (size_t i=0;i<svrf_count(items);i++) {
        LayerOperandKey k=layer_operand_key(d,svrf_at(items,i));
        if ((!k.name.size && allow_dynamic) || (k.number==target.number && equal(k.name,target.name))) return 1;
    }
    return 0;
}
static void check_calls(Doc *d,V *root,V *layers,V *referenced,GridLookup layer,void *ctx,PPIndex *guards,PPRegion *region) {
    PropertyStack work={0}; PropertyVisit call; begin_formula(d,&work,root,region);
    while (next_formula_call(d,&work,guards,&call)) {
        V *v=call.value;
        V *args=get(v,"args"); Str name=svrf_text(get(v,"name")); size_t n=svrf_count(args);
        const Measure *m=measurement(name);
        if (m) {
            if (!m->kinds) issue(v,"measurement","Measurement is only available in DFM Property");
            else if (n<m->minimum || n>1)
                issue(v,"measurement","Invalid number of measurement layers");
            else if (n) {
                V *x=(V *)svrf_at(args,0); LayerOperandKey k=layer_operand_key(d,x);
                if (k.name.size && contains_layer(d,layers,k,0)) add(d,referenced,x);
                if ((!is_node(x,N_LayerRef) && !is_node(x,N_StringLiteral) && !is_node(x,N_NumberLiteral)) ||
                    (k.name.size && !contains_layer(d,layers,k,1)))
                    issue(x,"measurement_layer","Measurement requires a named analysis input layer");
                else {
                    GridKind g=layer(ctx,x);
                    if (g!=GRID_UNKNOWN && !(m->kinds&flag(g)))
                        issue(x,"measurement_kind","Incompatible layer kind for this measurement");
                }
            }
        }
    }
    temp_drop(d,work.mem);
}
static int invalid_dimension(Doc *d,int k,V *x,ScalarLookup lookup,void *ctx) {
    double val;
    if (!known_scalar_using(d,x,&val,lookup,ctx))
        /* Only out-of-range literals are conclusive here, not unknown scalars. */
        return !integral_literal(d,x);
    if (k==NUMWIN) return val<1 || !is_integer(val) || !integral_operand(d,x,lookup,ctx);
    if (k==WINDOW || k==OVERLAP) {
        if (val==1) {
            int sides=unit_sides(d,x,lookup,ctx);
            return k==WINDOW ? sides==SCALAR_BELOW_ONE : !(sides & SCALAR_BELOW_ONE);
        }
        return k==WINDOW ? val<1 : val<0 || val>1;
    }
    return val<=0; /* STEP or CENTERS */
}
void validate_analyze(Doc *d,V *op,ScalarLookup number_lookup,GridLookup layer,void *ctx,PPIndex *guards,PPRegion *region) {
    V *ms=get(op,"modifiers"),*layers=get(op,"operands"),*refs=list(d); unsigned all=0,seen=0;
    for (size_t i=0;i<svrf_count(ms);i++) all|=flag(kind((V *)svrf_at(ms,i)));
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i); int k=kind(f);
        if (is_node(f,N_AnalyzeFormula)) {
            duplicate(d,f,FORMULA,&seen);
            measure_interval(d,get(f,"constraints"),"semantic.analyze.interval",number_lookup,ctx);
            check_calls(d,get(f,"expression"),layers,refs,layer,ctx,guards,region); continue;
        }
        if (!k) continue;
        if (k!=COMMENT) duplicate(d,f,k,&seen);
        if (((k==CENTERS || k==STEP || k==BACKUP) && !(all&flag(WINDOW))) || (k==OVERLAP && !(all&flag(NUMWIN))))
            issue(f,"requires","Missing parent capture option");
        if ((k==BY && (seen&(flag(WINDOW)|flag(NUMWIN)))) || ((k==WINDOW || k==NUMWIN) && (seen&flag(BY))) ||
            (k==NUMWIN && (seen&(flag(STEP)|flag(BACKUP)))) || ((k==STEP || k==BACKUP) && (seen&flag(NUMWIN))))
            issue(f,"partition","Incompatible capture partition options");
        V *args=get(f,"arguments"); unsigned local=0;
        for (size_t j=0;j<svrf_count(args);j++) {
            V *x=(V *)svrf_at(args,j);
            if ((k==BY || k==RDB) && is_node(x,N_GeometryOption)) duplicate(d,x,kind(x),&local);
            if (k<=STEP && invalid_dimension(d,k,x,number_lookup,ctx))
                issue(x,"dimension","Invalid capture dimension or window count");
        }
    }
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i);
        if (!equals(svrf_text(get(f,"kind")),"INSIDE OF LAYER")) continue;
        V *args=get(f,"arguments"),*x=(V *)svrf_at(args,0); GridKind k=layer(ctx,x);
        if (k==GRID_EDGE || k==GRID_ERROR) issue(x,"boundary_layer","The capture boundary requires a polygon layer");
        if (contains_layer(d,refs,layer_operand_key(d,x),0)) issue(x,"boundary_input","A measured input cannot also be the boundary layer");
        V *size=(V *)svrf_at(get((V *)svrf_at(args,1),"arguments"),0); double val;
        if (size && known_scalar_using(d,size,&val,number_lookup,ctx) && val<=0)
            issue(size,"dimension","Expected a positive centered boundary size");
    }
}
