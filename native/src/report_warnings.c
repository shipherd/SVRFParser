#include "directive_scalars.h"
#include "pp_guards.h"
#include <math.h>

enum { W_TYPE, W_SCOPE, W_LIST, W_SWITCH, W_ALL };
static const char *const keys[]={
#define WARNING_FIELD(head,tail,name,role,labels) head,
#include "report_warning_fields.inc"
#undef WARNING_FIELD
    NULL
};
typedef struct { const char *tail,*name; int role,labels; } WarningField;
static const WarningField fields[]={
#define WARNING_FIELD(head,tail,name,role,labels) {tail,name,role,labels},
#include "report_warning_fields.inc"
#undef WARNING_FIELD
};
static int count_boundary(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           field_starts_statement(p,i);
}
static V *count_field(Parser *p) {
    static const char *const all[]={"ALL",NULL};
    Parser v; size_t i=field_peek(p,&v);
    if (measure_key(&v,i,all)) {
        claim_token(p,&v,i); p->i=i+1;
        return measure_option(p,"ALL",list(p->d),i);
    }
    if (!can_expr(&v,i) || v.t[i].tag==T_STR || at(&v,i,"[") || measure_key(&v,i,keys) ||
        count_boundary(&v,i) || field_definition(&v,i) || measure_next_infix(p,"LVS REPORT WARNINGS",NULL)) return NULL;
    /* Keep a missing operand or broken group from claiming the next statement. */
    size_t end=measure_scalar_end(&v,i,count_boundary);
    while (end<v.limit && v.t[end].tag==T_NL) {
        size_t op=nonl(&v,end);
        if (!has(&v,op,F_ARITHMETIC_BP) || at(&v,op,"&&") || at(&v,op,"||")) break;
        end=measure_scalar_end(&v,nonl(&v,op+1),count_boundary);
    }
    if (end==SIZE_MAX) {
        size_t j=at(&v,i,"+") || at(&v,i,"-") ? nonl(&v,i+1) : i;
        p->limit=v.limit;
        scalar_issue(p,at(&v,j,"(") ? j : i,lit("Expected a numeric warning count"));
    }
    claim_token(p,&v,end-1);
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,"LVS REPORT WARNINGS",NULL);
    p->recovery_stop=previous;
    return value;
}
void parse_report_warnings(Parser *p,V *n) {
    Doc *d=p->d; V *args=get(n,"arguments");
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    for (;;) {
        Parser v; size_t i=field_peek(p,&v); int k=measure_key(&v,i,keys);
        const WarningField *f=k ? fields+k-1 : NULL;
        if (f && f->role!=W_ALL) {
            if (*f->tail && i!=p->i && !at(&v,nonl(&v,i+1),f->tail) && field_starts_statement(&v,i)) break;
            claim_token(p,&v,i); p->i=i+1;
            if (*f->tail) measure_require(p,f->tail,f->name);
            if (f->role!=W_TYPE) {
                V *values=list(d);
                if (f->role==W_LIST) {
                    V *site=cell_field(p,keys,CELL_LIST_NAME);
                    if (!site) measure_issue(p,lit("Expected a layout cell list name"),p->i-1);
                    add(d,values,site);
                }
                add(d,args,measure_option(p,f->name,values,i));
                continue;
            }
        }
        V *maximum=count_field(p);
        if (!maximum) {
            if (f && f->role==W_TYPE) scalar_issue(p,i,lit("Expected a warning count or ALL"));
            break;
        }
        V *labels=count_field(p),*limit=node(d,N_ReportWarningLimit,range(p,i,p->i));
        if (f && f->role==W_TYPE) field(limit,"warning_type",strv(d,lit(f->name)));
        field(limit,"maximum",maximum); field(limit,"max_labels",labels); add(d,args,limit);
    }
    measure_no_extra_field(p,"LVS REPORT WARNINGS");
    p->window=outer;
}
static Str option(const V *v) { return svrf_text(svrf_field(v,"kind")); }
int report_warning_toggle(const V *args) {
    if (svrf_count(args)!=2) return 0;
    Str how=option(svrf_at(args,1)),scope=option(svrf_at(args,0));
    if (!equals(how,"YES") && !equals(how,"NO")) return 0;
    return equals(scope,"HCELL ONLY") ? 1 : equals(scope,"TOP ONLY") ? 2 : 0;
}
static void invalid(Doc *d,V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}
void validate_report_warnings(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void (*list_use)(void *,V *),void *ctx) {
    V *args=get(n,"arguments"); size_t size=svrf_count(args); unsigned seen=0; int scope=0,toggle=0;
    if (report_warning_toggle(args)) return;
    for (size_t i=0;i<size;i++) {
        V *f=(V *)svrf_at(args,i); Str opt=option(f);
        if (is_node(f,N_ReportWarningLimit)) {
            Str type=svrf_text(get(f,"warning_type")); unsigned bit=1; int allow_labels=!type.size;
            for (size_t j=0;type.size && j<sizeof(fields)/sizeof(*fields);j++) if (equals(type,fields[j].name)) {
                bit=2u<<j; allow_labels=fields[j].labels; break;
            }
            if ((seen&bit) || (seen && (bit==1 || (seen&1)))) invalid(d,f,"Warning types must be distinct; an untyped limit must stand alone");
            seen|=bit;
            for (int j=0;j<2;j++) {
                V *v=get(f,j ? "max_labels" : "maximum"); double x;
                if (!v) continue;
                if (j && !allow_labels) invalid(d,v,"This warning type has no label count");
                else if (!is_node(v,N_GeometryOption)) {
                    visit(ctx,v);
                    if (checked_finite_scalar(d,v,&x,lookup,ctx) && (trunc(x)!=x || x<j || !integral_operand(d,v,lookup,ctx)))
                        invalid(d,v,"Expected a nonnegative warning count or positive label count");
                }
            }
        } else if (equals(opt,"HCELL ONLY") || equals(opt,"TOP ONLY") || equals(opt,"CELL LIST")) {
            int cell=equals(opt,"CELL LIST");
            if (scope || (i && (!cell || i!=size-1))) invalid(d,f,"Use one cell scope; CELL LIST must precede or follow all limits");
            scope=1;
            if (cell) list_use(ctx,(V *)svrf_at(get(f,"arguments"),0));
        } else { toggle=1; invalid(d,f,"YES or NO requires one HCELL ONLY or TOP ONLY scope and no counts"); }
    }
    if (!seen && !toggle) diagnostic(d,"semantic.directive.missing_argument",lit("Expected a warning count or a scoped toggle"),SVRF_ERROR,svrf_node_span(n));
}
