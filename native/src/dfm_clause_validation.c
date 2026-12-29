#include "dfm_clause_validation.h"

#define TXT(v,k) svrf_text(get(v,k))
#define ITEM(v,i) ((V *)svrf_at(v,i))

static Str clause_head(V *clause) {
    return svrf_text(svrf_at(get(clause,"keywords"),0));
}
static void clause_error(Doc *d,V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}

/* Bits 0, 1 and 2 represent paths with zero, one or multiple primitives. */
static unsigned primitives(Doc *d,V *stream,unsigned mask) {
    for (size_t i=0;i<svrf_count(stream);i++) {
        V *v=ITEM(stream,i);
        if (is_control(v)) {
            unsigned left=primitives(d,get(v,"then_body"),mask);
            unsigned right=primitives(d,get(v,"else_body"),mask);
            mask=left|right;
            continue;
        }
        if (!is_node(v,N_DfmClause)) continue;
        Str key=clause_head(v);
        V *args=get(v,"arguments");
        size_t n=svrf_count(args),min;
        if (equals(key,"RECTFILL") || equals(key,"ARRAYFILL")) min=4;
        else if (equals(key,"POLYFILL")) min=6;
        else if (equals(key,"STRETCHFILL")) min=7;
        else if (equals(key,"STRIPE")) min=1;
        else continue;
        mask=((mask<<1)&6u)|(mask&4u);
        if (n<min || (equals(key,"POLYFILL") && n%2) || (equals(key,"STRETCHFILL") && n!=7))
            clause_error(d,v,"semantic.dfm.shape_arguments","Invalid number of shape arguments");
        if (equals(key,"RECTFILL") && n>4 && !equals(TXT(ITEM(args,4),"name"),"DISCRETEWIDTH"))
            clause_error(d,ITEM(args,4),"semantic.dfm.shape_arguments","Unexpected argument after RECTFILL coordinates");
        if (equals(key,"ARRAYFILL") && n>=4 && !((n==10||n==11) && equals(TXT(ITEM(args,4),"name"),"ASTEP") &&
            equals(TXT(ITEM(args,n-4),"name"),"NCOL") && equals(TXT(ITEM(args,n-2),"name"),"NROW")))
            clause_error(d,v,"semantic.dfm.shape_arguments","Expected ASTEP, NCOL and NROW");
    }
    return mask;
}

void validate_dfm_fill_shape(Doc *d,V *spec) {
    V *args=get(spec,"arguments");
    if (svrf_count(args))
        clause_error(d,ITEM(args,0),"semantic.dfm.unexpected_shape_argument","Expected a fill primitive");
    if (primitives(d,get(spec,"body"),1)!=2)
        clause_error(d,spec,"semantic.dfm.shape_primitive","Expected exactly one primitive on every branch");
}

/* Follow the mandatory OPTIMIZE prefix on each conditional path. */
static int optimize_clauses(Doc *d,V *body,int stage,int balance) {
    for (size_t i=0;i<svrf_count(body);i++) {
        V *clause=ITEM(body,i);
        if (is_control(clause)) {
            int left=optimize_clauses(d,get(clause,"then_body"),stage,balance);
            int right=optimize_clauses(d,get(clause,"else_body"),stage,balance);
            if (left!=right || left<0) return -1;
            stage=left;
            continue;
        }
        if (!is_node(clause,N_DfmClause)) continue;
        Str key=clause_head(clause);
        int index=equals(key,"GUARDED") ? 0 : equals(key,"OPTIMIZABLE") ? 1 : equals(key,"OPTIMIZER") ? 2 : -1;
        if (index<0) continue;
        if (stage!=index) return -1;
        stage++;
        V *args=get(clause,"arguments");
        size_t n=svrf_count(args);
        if (index==2) {
            const char *code="semantic.dfm_optimize.optimizer";
            if (n<2) {
                clause_error(d,clause,code,"Expected local and global optimizer names");
                continue;
            }
            V *bad=NULL;
            for (size_t j=0;j<2;j++) {
                V *name=ITEM(args,j);
                if (!is_node(name,N_StringLiteral) || !TXT(name,"value").size) { bad=name; break; }
            }
            if (bad) clause_error(d,bad,code,"Expected a quoted optimizer name");
            else if (n>2 && is_node(ITEM(args,2),N_StringLiteral))
                clause_error(d,ITEM(args,2),code,"Unexpected third optimizer name");
        } else if (!n || (balance && index==1 && n!=2))
            clause_error(d,clause,"semantic.dfm_optimize.layers","Invalid number of optimizer layers");
    }
    return stage;
}

void validate_dfm_optimize_spec(Doc *d,V *spec) {
    V *first=ITEM(get(spec,"arguments"),0);
    int balance=is_node(first,N_LayerRef) && equals(TXT(first,"name"),"BALANCE");
    if (optimize_clauses(d,get(spec,"body"),0,balance)!=3)
        clause_error(d,spec,"semantic.dfm_optimize.clause_order",
                     "Expected GUARDED, OPTIMIZABLE and OPTIMIZER in order on each branch");
}

void validate_dfm_optimize_dimensions(Doc *d,V *spec) {
    V *body=get(spec,"body");
    for (size_t j=0;j<svrf_count(body);j++) {
        V *clause=ITEM(body,j);
        if (!is_node(clause,N_DfmClause)) continue;
        Str key=clause_head(clause);
        if (!equals(key,"WINDOW") && !equals(key,"STEP")) continue;
        V *fields=get(clause,"arguments");
        size_t count=0;
        for (;count<svrf_count(fields);count++) {
            V *field=ITEM(fields,count);
            if (is_node(field,N_LayerRef) && (equals(TXT(field,"name"),"BACKUP") ||
                equals(TXT(field,"name"),"SMOOTH"))) break;
        }
        if (!count || count>2) clause_error(d,count ? ITEM(fields,2) : clause,
            "semantic.directive.argument_shape","Expected one or two dimensions");
    }
}
