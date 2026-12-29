#include "measurement_fields.h"
#include <float.h>
#include <math.h>

size_t measure_atom_end(const Parser *p,size_t i) {
    if (at(p,i,"$")) i++;
    if (part(p,i)) return name_end(p,i);
    if (!at(p,i,"(")) return SIZE_MAX;
    size_t depth=1;
    for (i++;i<p->limit;i++) {
        if (at(p,i,"(")) depth++;
        else if (at(p,i,")") && !--depth) return i+1;
        else if (p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"{") || at(p,i,"}")) break;
    }
    return SIZE_MAX;
}

size_t measure_scalar_end(const Parser *p,size_t i,int (*reserved)(const Parser *,size_t)) {
    for (;;) {
        while (at(p,i,"+") || at(p,i,"-") || at(p,i,"!") || at(p,i,"~")) i=nonl(p,i+1);
        if (reserved(p,i) || field_definition(p,i)) return SIZE_MAX;
        size_t end=measure_atom_end(p,i);
        if (end==SIZE_MAX) return end;
        if (p->t[i].tag==T_ID && at(p,end,"(") &&
            (p->t[end-1].b.byte==p->t[end].a.byte || has(p,i,F_FUNCTION_LIKE_NAMES))) {
            end=measure_atom_end(p,end);
            if (end==SIZE_MAX) return end;
        }
        if (!has(p,end,F_ARITHMETIC_BP)) return end;
        i=nonl(p,end+1);
    }
}

int measure_key(const Parser *p,size_t i,const char *const words[]) {
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    for (int k=0;words[k];k++) if (at(p,i,words[k]))
        return !at(p,i+1,":") && !at(p,i+1,"::") && !field_definition(p,i) ? k+1 : 0;
    return 0;
}
V *measure_option(Parser *p,const char *kind,V *args,size_t a) {
    V *v=node(p->d,N_GeometryOption,range(p,a,p->i));
    field(v,"kind",strv(p->d,lit(kind))); field(v,"arguments",args); return v;
}
void measure_resume_before_field(Parser *p,int count,const char *const words[]) {
    Parser view; size_t i=field_peek(p,&view),j=i;
    if (i==p->i || i>=view.limit || !field_starts_statement(&view,i)) return;
    for (int n=0;n<count;n++) {
        if (!part(&view,j) || field_definition(&view,j)) return;
        j=nonl(&view,name_end(&view,j));
    }
    if (measure_key(&view,j,words)) { claim_token(p,&view,i); p->i=i; }
}
void measure_issue(Parser *p,Str message,size_t i) {
    if (p->window.claimed<p->i) p->window.claimed=p->i;
    field_fail(p,message,i);
}
static void missing(Parser *p,const char *op,const char *label,size_t i) {
    measure_issue(p,join(p->d,join(p->d,lit(op),lit(" requires ")),lit(label)),i);
}
void measure_require(Parser *p,const char *word,const char *prefix) {
    if (!field_take(p,word)) missing(p,prefix,word,SIZE_MAX);
}
/* An optional name must not take the left operand from the next statement. */
int next_field_infix(const Parser *p,const char *const fields[]) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (!part(&view,i)) return 0;
    size_t end=name_end(&view,i);
    /* BY binds inside an expression, but cannot start a new infix statement. */
    if (end>=view.limit || view.t[end].tag!=T_ID || at(&view,end,"BY") ||
        !(has(&view,end,F_INFIX_BP) || at(&view,end,"NOT")) ||
        measure_key(&view,end,fields) || at(&view,end+1,":") || at(&view,end+1,"::")) return 0;
    size_t rhs=nonl(&view,end+1);
    return can_expr(&view,rhs) && !measure_key(&view,rhs,fields) && !field_definition(&view,rhs);
}
int next_layer_infix(const Parser *p) {
    static const char *const none[]={NULL};
    return next_field_infix(p,none);
}
static void bad_layer_field(Parser *p,const char *command,size_t i) {
    p->i=i;
    p->window.ceiling=p->limit;
    p->window.claimed=line_end(p,i);
    measure_issue(p,join(p->d,lit("Expected a layer name in "),lit(command)),i);
}

void named_layers(Parser *p,V *layers,const char *command,const char *const keys[]) {
    size_t i;
    while ((i=nonl(p,p->i))<p->limit) {
        /* Check the qualifier before definition lookahead can cross a line. */
        size_t end=i+1;
        while ((p->t[i].tag==T_ID || p->t[i].tag==T_STR) && (at(p,end,":") || at(p,end,"::"))) {
            if (!part(p,end+1)) bad_layer_field(p,command,end);
            end+=2;
        }
        if (field_definition(p,i) || (keys ? next_field_infix(p,keys) : next_layer_infix(p))) break;
        if (at(p,i,"[")) {
            p->i=i;
            p->window.ceiling=p->limit;
            reject_bracket_field(p,join(p->d,lit("A layer name in "),lit(command)));
        }
        if (p->t[i].tag==T_NUM || (p->t[i].tag==T_SYM && !at(p,i,"}"))) bad_layer_field(p,command,i);
        if (p->t[i].tag!=T_STR && p->t[i].tag!=T_ID) break;
        if (p->t[i].tag==T_ID && end==i+1 && (field_starts_statement(p,i) || has(p,i,F_INFIX_BP))) break;
        p->i=end;
        int quoted=p->t[i].tag==T_STR && end==i+1;
        Str id=pack(p,i,end,0,1,1);
        V *value=end==i+1 ? strv(p->d,id) : spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
        V *layer=measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",value,i);
        add(p->d,layers,layer);
    }
    if (!svrf_count(layers)) {
        measure_next_infix(p,command,"a layer name");
        measure_issue(p,join(p->d,lit(command),lit(" requires a layer name")),i);
    }
}

int measure_next_infix(Parser *p,const char *op,const char *label) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (i==p->i || !infix_line(&view,i)) return 0;
    if (label) {
        p->recovery_stop=i;
        syntax_at(p,i,join(p->d,join(p->d,lit(op),lit(" requires ")),lit(label)));
    }
    return 1;
}
void measure_guard_count(Parser *p,const char *const keys[],const char *label) {
    /* Keep dangling signs with the count, not the following statement. */
    Parser view; operation_lookahead(p,&view);
    size_t end=p->i,i=nonl(&view,end);
    while (at(&view,i,"+") || at(&view,i,"-")) {
        end=i+1;
        i=nonl(&view,end);
    }
    view.i=i;
    if (i<view.limit && (field_definition(&view,i) ||
        (view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::") && field_starts_statement(&view,i)) ||
        (i!=end && next_field_infix(&view,keys)))) {
        p->window.claimed=p->recovery_stop=end;
        syntax_at(p,i,join(p->d,lit(label),lit(" requires a numeric value")));
    }
}

static void guard_numeric_group(Parser *p,const Parser *view,size_t i) {
    while (at(view,i,"+") || at(view,i,"-") || at(view,i,"!") || at(view,i,"~"))
        i=nonl(view,i+1);
    if (!at(view,i,"(") || measure_atom_end(view,i)!=SIZE_MAX) return;
    /* An unmatched group must not absorb the next line's directive. */
    for (size_t j=i+1;j<view->limit;j++) {
        if (view->t[j].tag==T_PP || view->t[j].tag==T_AT || at(view,j,"{") || at(view,j,"}")) return;
        if (view->t[j].tag!=T_NL) continue;
        /* The statement scanner can stop exactly at the following directive.
           Inspect its head without extending the numeric expression itself. */
        Parser look;
        operation_lookahead(view,&look);
        size_t end=nonl(&look,j);
        if (end<look.limit && (field_definition(&look,end) || field_starts_statement(&look,end))) {
            p->window.claimed=p->recovery_stop=end;
            syntax_at(p,i,lit("Unclosed numeric group"));
        }
        return;
    }
}

V *measure_arg(Parser *p,const char *const words[],Context ctx,int bp,int flags,const char *op,const char *label) {
    if ((flags&MEASURE_KEEP_NEXT) && measure_next_infix(p,op,label)) return NULL;
    int numeric=flags&MEASURE_NUMERIC;
    Parser view; size_t i=field_peek(p,&view);
    if (i>=view.limit || !(part(&view,i) || at(&view,i,"(") || at(&view,i,"$") ||
            (ctx==SCALAR && (at(&view,i,"-") || at(&view,i,"+") || at(&view,i,"!") || at(&view,i,"~")))) || (numeric && view.t[i].tag==T_STR) ||
            measure_key(&view,i,words) || field_definition(&view,i) ||
            ((!label || i!=p->i) && view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::") &&
             (field_starts_statement(&view,i) || (!label && has(&view,i,F_INFIX_BP))))) {
        if (label) missing(p,op,label,i);
        return NULL;
    }
    claim_token(p,&view,i); p->i=i;
    if (numeric) guard_numeric_group(p,&view,i);
    V *value=expr(p,bp,ctx);
    if (numeric && is_node(value,N_StringLiteral)) measure_issue(p,lit("Expected a numeric measurement value"),i);
    return value;
}
V *measure_bound(Parser *p,const Parser *view,size_t a,const char *const words[],const char *op,int flags) {
    claim_token(p,view,a); p->i=a+1;
    V *val=measure_arg(p,words,SCALAR,35,flags,op,"a constraint value");
    V *b=node(p->d,N_Constraint,range(p,a,p->i)); field(b,"op",strv(p->d,spelling(p,a)));
    field(b,"value",val); return b;
}
void measure_window_coords(Parser *p,V *args,const char *const reserved[]) {
    for (size_t j=0;j<4;j++) {
        Parser view; size_t i=field_peek(p,&view);
        if (at(&view,i,"-")) measure_issue(p,lit("Enclose a negative window coordinate in parentheses"),i);
        add(p->d,args,measure_arg(p,reserved,SCALAR,50,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,"INSIDE OF","four coordinates"));
    }
}
void measure_bounds(Parser *p,V *out,const char *const words[],const char *op,int flags) {
    for (;;) {
        Parser view; size_t a=field_peek(p,&view);
        if (!has(&view,a,F_COMPARISON_SYMBOLS)) return;
        add(p->d,out,measure_bound(p,&view,a,words,op,flags));
    }
}
void measure_resume(Parser *p) {
    if (p->i!=p->limit || p->i>=p->window.ceiling || p->t[p->i].tag!=T_ID) return;
    Parser look; operation_lookahead(p,&look);
    if (has(&look,p->i,F_INFIX_BP) && !field_definition(&look,p->i)) claim_token(p,&look,p->i);
}
void measure_no_extra(Parser *p,const char *op) {
    Parser view; operation_lookahead(p,&view);
    size_t i=p->i;
    if (i<view.limit && (view.t[i].tag==T_NUM || view.t[i].tag==T_STR || at(&view,i,"(") || at(&view,i,"$")) &&
        !field_definition(&view,i)) measure_issue(p,join(p->d,lit("Unexpected extra value after "),lit(op)),i);
}

void measure_no_extra_field(Parser *p,const char *op) {
    measure_no_extra(p,op);
    Parser view; size_t i=field_peek(p,&view);
    if (i==p->i && i<view.limit && view.t[i].tag==T_ID && !field_definition(&view,i) &&
        !has(&view,i,F_INFIX_BP) && !field_starts_statement(&view,i) && !infix_line(&view,i))
        measure_issue(p,join(p->d,lit("Unexpected extra value after "),lit(op)),i);
}

void reject_bracket_field(Parser *p,Str op) {
    Parser view; operation_lookahead(p,&view);
    size_t start=p->i,i=start+1,depth=1,first_line=SIZE_MAX;
    for (;i<view.limit;i++) {
        Tag t=view.t[i].tag;
        if (t==T_END || t==T_PP || t==T_AT || at(&view,i,"{") || at(&view,i,"}")) break;
        if (t==T_NL && first_line==SIZE_MAX) first_line=i;
        if (at(&view,i,"[")) depth++;
        else if (at(&view,i,"]") && !--depth) { i++; break; }
    }
    p->recovery_stop=depth && first_line!=SIZE_MAX ? first_line : i;
    p->window.claimed=p->recovery_stop;
    syntax_at(p,start,join(p->d,op,lit(" takes no arguments")));
}

static int bound_kind(V *c) {
    Str k=svrf_text(get(c,"op"));
    if (equals(k,">") || equals(k,">=")) return 1;
    if (equals(k,"<") || equals(k,"<=")) return -1;
    return 0;
}
static void interval(Doc *d,V *cs,const char *code,ScalarLookup lookup,void *ctx,const double *values) {
    if (svrf_count(cs)<2) return;
    V *a=(V *)svrf_at(cs,0),*b=(V *)svrf_at(cs,1);
    V *low=bound_kind(a)<0 ? b : a,*high=low==a ? b : a;
    double x,y; const char *msg=NULL;
    if (bound_kind(low)!=1 || bound_kind(high)!=-1) msg="Expected one lower and one upper bound";
    else {
        if (values) { x=values[low!=a]; y=values[low==a]; }
        else {
            if (!known_scalar_using(d,get(low,"value"),&x,lookup,ctx)) x=NAN;
            if (!known_scalar_using(d,get(high,"value"),&y,lookup,ctx)) y=NAN;
        }
        if (x>y || (x==y && (equals(svrf_text(get(low,"op")),">") || equals(svrf_text(get(high,"op")),"<"))))
            msg="Empty constraint interval";
    }
    if (msg) diagnostic(d,code,lit(msg),SVRF_ERROR,svrf_value_span(b));
    if (svrf_count(cs)>2) diagnostic(d,code,lit("An interval accepts at most two bounds"),SVRF_ERROR,svrf_value_span(svrf_at(cs,2)));
}
void measure_interval(Doc *d,V *cs,const char *code,ScalarLookup lookup,void *ctx) {
    interval(d,cs,code,lookup,ctx,NULL);
}
/* Only used for tied, finite, positive integer bounds. Digits past the
   largest finite decimal position can only be trailing zeros. */
typedef struct { unsigned char digits[DBL_MAX_10_EXP+1]; size_t length; } CountDigits;
static int count_digits(V *value,CountDigits *out) {
    while (is_node(value,N_UnaryOp)) {
        Str op=svrf_text(get(value,"op"));
        if (!equals(op,"+") && !equals(op,"-")) return 0;
        value=get(value,"operand");
    }
    if (!is_node(value,N_NumberLiteral)) return 0;
    Str raw=svrf_text(get(value,"value"));
    size_t i=0,n=0,fraction=0,exponent=0;
    int point=0,negative=0;
    for (;i<raw.size && raw.data[i]!='e' && raw.data[i]!='E';i++) {
        char c=raw.data[i];
        if (c=='-' || c=='+') continue;
        if (c=='.') { point=1; continue; }
        if (point) fraction++;
        if (!n && c=='0') continue;
        if (n<sizeof(out->digits)) out->digits[n]=(unsigned char)(c-'0');
        n++;
    }
    if (i<raw.size) {
        i++;
        negative=i<raw.size && raw.data[i]=='-';
        if (negative || (i<raw.size && raw.data[i]=='+')) i++;
        for (;i<raw.size;i++) exponent=10*exponent+(size_t)(raw.data[i]-'0');
    }
    out->length=negative ? n-fraction-exponent : n+exponent-fraction;
    return 1;
}
static int literal_order(V *first,V *second) {
    CountDigits a={0},b={0};
    if (!count_digits(get(first,"value"),&a) || !count_digits(get(second,"value"),&b)) return 0;
    if (a.length!=b.length) return a.length>b.length ? 1 : -1;
    return memcmp(a.digits,b.digits,sizeof(a.digits));
}
void measure_count_interval(Doc *d,V *cs,const char *code,const double *values) {
    if (svrf_count(cs)<2) return;
    if (values[0]==values[1] && values[0]>=0x1p53) {
        int cmp=literal_order((V *)svrf_at(cs,0),(V *)svrf_at(cs,1));
        double order[2]={(double)cmp,0};
        interval(d,cs,code,NULL,NULL,order);
    } else interval(d,cs,code,NULL,NULL,values);
}

/* Literal integer selectors are not arithmetic. Compare their magnitudes
   exactly even when two distinct endpoints round to the same double. */
static int literal_integers(Doc *d,V *cs,const char *range_code,const char *message,const char *interval_code) {
    Str first[2]={{0},{0}};
    int sign[2]={0,0};
    for (size_t i=0;i<svrf_count(cs);i++) {
        const V *operand=svrf_field(svrf_at(cs,i),"value");
        Str s=svrf_text(svrf_field(operand,"value"));
        int neg=s.size && s.data[0]=='-';
        Str digits=layer_digits(neg ? sub(s,1,s.size) : s);
        if (!digits.size) return 0;
        if (i<2) { first[i]=digits; sign[i]=neg ? -1 : equals(digits,"0") ? 0 : 1; }
    }
    for (size_t i=0;i<svrf_count(cs);i++) {
        const V *c=svrf_at(cs,i);
        Str s=svrf_text(svrf_field(svrf_field(c,"value"),"value"));
        if (s.data[0]=='-' || (equals(layer_digits(s),"0") && equals(svrf_text(svrf_field(c,"op")),"<")))
            diagnostic(d,range_code,lit(message),SVRF_ERROR,svrf_value_span(c));
    }
    if (svrf_count(cs)>=2) {
        int cmp=sign[0]-sign[1];
        if (!cmp && sign[0]) cmp=sign[0]*(first[0].size!=first[1].size ? (first[0].size>first[1].size ? 1 : -1) :
                memcmp(first[0].data,first[1].data,first[0].size));
        double order[2]={(double)cmp,0};
        interval(d,cs,interval_code,NULL,NULL,order);
    }
    return 1;
}
void measure_nonnegative_bounds(Doc *d,V *cs,ScalarLookup lookup,void *ctx,const char *range_code,
                                const char *message,const char *interval_code,int domain) {
    if (domain==BOUNDS_LITERAL && literal_integers(d,cs,range_code,message,interval_code)) return;
    double first[2]={NAN,NAN}; int open_upper=0;
    if (domain==BOUNDS_WIDTH) for (size_t i=0;i<svrf_count(cs);i++)
        if (equals(svrf_text(svrf_field(svrf_at(cs,i),"op")),"<")) open_upper=1;
    for (size_t i=0;i<svrf_count(cs);i++) {
        V *c=(V *)svrf_at(cs,i); double x; Str op=svrf_text(get(c,"op"));
        V *value=get(c,"value");
        int known=checked_scalar(d,value,&x,lookup,ctx);
        int inexact=domain==BOUNDS_COUNT && !integral_operand(d,value,lookup,ctx);
        if (!inexact && known && i<2) first[i]=x;
        if (inexact ||
            (known && (x<0 || (x==0 && equals(op,"<")) || (domain==BOUNDS_COUNT && !is_integer(x)))))
            diagnostic(d,range_code,lit(message),SVRF_ERROR,svrf_value_span(c));
        else if (known && open_upper && x==0 && equals(op,">="))
            diagnostic(d,"semantic.width.lower_bound",lit("A >= a < b width interval cannot start at zero"),SVRF_ERROR,svrf_value_span(c));
    }
    if (domain==BOUNDS_COUNT) measure_count_interval(d,cs,interval_code,first);
    else interval(d,cs,interval_code,lookup,ctx,first);
}
