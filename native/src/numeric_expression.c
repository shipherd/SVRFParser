#include "ast_fields.h"
#include "database_units.h"
#include <math.h>

typedef enum { INVALID, POS, NEG, IS_ZERO, NONPOSITIVE, CEILING, FLOORING, TRUNCATE, ROOT,
               ABSOLUTE, EXPONENT, LOGARITHM, SINE, COSINE, TANGENT,
               PLUS, MINUS, TIMES, DIVIDE, POWER, MODULUS, MINIMUM, MAXIMUM } Op;
typedef struct { Op op; V *right,*site; double left; } Frame;

static DecimalParts split_decimal(Str raw,int scientific);

/* Some strtod implementations cap the written exponent before cancelling
   the mantissa's decimal point. Reuse the long token's scratch buffer for
   a scientific spelling with the cancellation already applied. */
static double normalized_decimal(Str raw,char *buffer) {
    DecimalParts parts=split_decimal(raw,1);
    if (!parts.digits.size) return raw.data[0]=='-' ? -0.0 : 0.0;
    char *p=buffer;
    if (raw.data[0]=='-') *p++='-';
    *p++=parts.digits.data[0];
    *p++='.';
    for (size_t i=1;i<parts.digits.size;i++) {
        char digit=parts.digits.data[i];
        if (digit=='.') continue;
        /* Binary64 rounding boundaries have at most 768 significant digits.
           The normalized coefficient always ends in a nonzero digit. */
        if (p-buffer>=800) { *p++='1'; break; }
        *p++=digit;
    }
    snprintf(p,16,"e%d",parts.power);
    return strtod(buffer,NULL);
}

int numeric(Doc *d,const V *v,double *value) {
    char buffer[96],*p,*end;
    Str s=svrf_text(is_node(v,N_NumberLiteral) ? NumberLiteral_value(v) : v);
    if (!s.size) return 0;
    Temp *scratch=NULL;
    if (s.size<sizeof(buffer)) p=buffer;
    else {
        scratch=temp_new(d);
        temp_resize(d,scratch,s.size+1);
        p=scratch->data;
    }
    memcpy(p,s.data,s.size); p[s.size]=0;
    *value=strtod(p,&end);
    int valid=end==p+s.size;
    if (valid && s.size>4096 && (*value==0 || !isfinite(*value)) &&
        strspn(p,"0123456789.eE+-")==s.size)
        *value=normalized_decimal(s,p);
    if (scratch) temp_drop(d,scratch);
    return valid;
}

static DecimalParts split_decimal(Str raw,int scientific) {
    size_t i=0,first=SIZE_MAX,end=0,fraction=0,zeros=0,exponent=0;
    int point=0;
    for (;i<raw.size && raw.data[i]!='e' && raw.data[i]!='E';i++) {
        char c=raw.data[i];
        if (c=='.') { point=1; continue; }
        if (c=='+' || c=='-') continue;
        if (point) fraction++;
        if (c=='0') zeros++;
        else {
            if (first==SIZE_MAX) first=i;
            end=i+1;
            zeros=0;
        }
    }
    if (first==SIZE_MAX) return (DecimalParts){0};
    if (scientific) zeros+=end-first-1-(memchr(raw.data+first,'.',end-first)!=NULL);
    if (i<raw.size) i++;
    int negative=i<raw.size && raw.data[i]=='-';
    if (negative || (i<raw.size && raw.data[i]=='+')) i++;
    for (;i<raw.size;i++) {
        size_t digit=(size_t)(raw.data[i]-'0');
        if (exponent>(SIZE_MAX-digit)/10) { exponent=SIZE_MAX; break; }
        exponent=10*exponent+digit;
    }
    /* Saturate only after cancellation, so a long zero run and exponent
       can still leave an ordinary decimal. Never allocate by exponent. */
    size_t *shift=negative ? &fraction : &zeros;
    *shift=exponent>SIZE_MAX-*shift ? SIZE_MAX : *shift+exponent;
    size_t magnitude=zeros>=fraction ? zeros-fraction : fraction-zeros;
    int power=magnitude>4096 ? 4096 : (int)magnitude;
    return (DecimalParts){sub(raw,first,end),zeros>=fraction ? power : -power};
}

DecimalParts decimal_parts(Str raw) { return split_decimal(raw,0); }

static const V *unsigned_operand(const V *value) {
    while (is_node(value,N_UnaryOp)) {
        Str op=svrf_text(UnaryOp_op(value));
        if (!equals(op,"+") && !equals(op,"-")) break;
        value=UnaryOp_operand(value);
    }
    return value;
}

int literal_parts(const V *expr,const V *actual,DecimalParts *out) {
    expr=unsigned_operand(expr);
    if (is_node(expr,N_LayerRef) && actual) {
        if (is_node(actual,N_MacroNumericArgument)) actual=svrf_field(actual,"expression");
        expr=unsigned_operand(actual);
    }
    if (!is_node(expr,N_NumberLiteral)) return 0;
    *out=decimal_parts(svrf_text(NumberLiteral_value(expr)));
    return 1;
}

int integral_literal(Doc *d,V *value) {
    const V *literal=unsigned_operand(value);
    if (!is_node(literal,N_NumberLiteral)) return 1;
    double x;
    return known_scalar(d,(V *)literal,&x) && decimal_parts(svrf_text(NumberLiteral_value(literal))).power>=0;
}

/* Called only when the magnitude rounds to one. The first significant
   digit is 9 below one, or 1 at/above one, regardless of the exponent. */
int unit_sides(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    while (is_node(value,N_UnaryOp)) {
        Str op=svrf_text(UnaryOp_op(value));
        if (!equals(op,"+") && !equals(op,"-")) return SCALAR_KNOWN;
        value=UnaryOp_operand(value);
    }
    if (lookup && is_node(value,N_LayerRef)) {
        double x;
        int status=lookup(ctx,value,&x);
        return status ? status : SCALAR_KNOWN;
    }
    if (!is_node(value,N_NumberLiteral) || integral_literal(d,value)) return SCALAR_KNOWN;
    Str raw=svrf_text(NumberLiteral_value(value));
    for (size_t i=0;i<raw.size;i++)
        if (raw.data[i]>='1' && raw.data[i]<='9')
            return raw.data[i]=='9' ? SCALAR_BELOW_ONE : SCALAR_ABOVE_ONE;
    return SCALAR_KNOWN;
}

static int integral_field(Doc *d,V *value,ScalarLookup lookup,void *ctx,int named) {
    while (is_node(value,N_UnaryOp)) {
        Str op=svrf_text(UnaryOp_op(value));
        if (!equals(op,"+") && !equals(op,"-")) return 1;
        value=UnaryOp_operand(value);
    }
    if (lookup && (is_node(value,N_LayerRef) || (named && is_node(value,N_StringLiteral)))) {
        double x;
        int status=lookup(ctx,value,&x);
        return !status || (status & SCALAR_KNOWN);
    }
    return integral_literal(d,value);
}

int integral_operand(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    return integral_field(d,value,lookup,ctx,0);
}
int integral_named_operand(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    return integral_field(d,value,lookup,ctx,1);
}

/* A number used as a physical layer ID must be exact before indexing it. */
int original_layer_number(Doc *d,V *literal) {
    double x;
    if (!numeric(d,literal,&x) || !(x>=0 && x<=1048575) || !is_integer(x) ||
        !integral_literal(d,literal)) return -1;
    return (int)x;
}

static Op function_op(Str name) {
    static const struct { const char *name; Op op; } functions[]={
        {"CEIL",CEILING},{"FLOOR",FLOORING},{"TRUNC",TRUNCATE},{"SQRT",ROOT},{"ABS",ABSOLUTE},
        {"EXP",EXPONENT},{"LOG",LOGARITHM},{"SIN",SINE},{"COS",COSINE},{"TAN",TANGENT},
        {"MIN",MINIMUM},{"MAX",MAXIMUM}};
    for (size_t i=0;i<sizeof(functions)/sizeof(*functions);i++)
        if (raw_word_is(name,functions[i].name)) return functions[i].op;
    return INVALID;
}
static int lost_magnitude(Str raw) {
    for (size_t i=0;i<raw.size && raw.data[i]!='e' && raw.data[i]!='E';i++)
        if (raw.data[i]>='1' && raw.data[i]<='9') return 1;
    return 0;
}
int numeric_function(Str name) { return function_op(name)!=INVALID; }
static Op symbol_op(Str text,int unary) {
    if (text.size!=1) return INVALID;
    switch (text.data[0]) {
    case '+': return unary ? POS : PLUS;
    case '-': return unary ? NEG : MINUS;
    case '!': return unary ? IS_ZERO : INVALID;
    case '~': return unary ? NONPOSITIVE : INVALID;
    case '*': return unary ? INVALID : TIMES;
    case '/': return unary ? INVALID : DIVIDE;
    case '^': return unary ? INVALID : POWER;
    case '%': return unary ? INVALID : MODULUS;
    default: return INVALID;
    }
}
static double apply(Op op,double a,double b) {
    if (!isfinite(b) || (op>=PLUS && !isfinite(a))) return NAN;
    switch (op) {
    case POS: return b;
    case NEG: return -b;
    case IS_ZERO: return b==0;
    case NONPOSITIVE: return b<=0;
    case CEILING: return ceil(b);
    case FLOORING: return floor(b);
    case TRUNCATE: return trunc(b);
    case ROOT: return b<0 ? NAN : sqrt(b);
    case ABSOLUTE: return fabs(b);
    case EXPONENT: { double x=exp(b); return x==0 ? NAN : x; }
    case LOGARITHM: return b<=0 ? NAN : log(b);
    case SINE: return sin(b);
    case COSINE: return cos(b);
    case TANGENT: return tan(b);
    case PLUS: return a+b;
    case MINUS: return a-b;
    case TIMES: { double x=a*b; return x==0 && a!=0 && b!=0 ? NAN : x; }
    case DIVIDE: {
        if (b==0) return NAN;
        double x=a/b; return x==0 && a!=0 ? NAN : x;
    }
    case POWER: {
        if ((a==0 && b<0) || (a<0 && trunc(b)!=b)) return NAN;
        double x=pow(a,b); return x==0 && a!=0 ? NAN : x;
    }
    case MODULUS: {
        if (b==0) return NAN;
        double r=fmod(a,b);
        return r!=0 && (a<0 || b<0) ? NAN : r;
    }
    case MINIMUM: return fmin(a,b);
    case MAXIMUM: return fmax(a,b);
    default: return NAN;
    }
}

static int domain_error(Op op,double a,double b) {
    return ((op==DIVIDE || op==MODULUS) && b==0) || (op==ROOT && b<0) || (op==LOGARITHM && b<=0) ||
           (op==POWER && isfinite(a) && isfinite(b) && ((a==0 && b<0) || (a<0 && trunc(b)!=b)));
}
typedef enum { FOLD_ONLY, CHECK_NUMERIC, CHECK_NAMED, CHECK_MACRO, CHECK_FINITE, CHECK_FINITE_NAMED } NumericMode;
static void fault(Doc *d,NumericIssue issue,void *ctx,const char *code,const char *msg,V *v) {
    if (issue) issue(ctx,code,msg,v);
    else diagnostic(d,code,lit(msg),SVRF_ERROR,svrf_value_span(v));
}
static int fold(Doc *d,V *v,double *out,ScalarLookup lookup,void *ctx,NumericMode check,NumericIssue issue) {
    V *root=v;
    Frame local[16],*stack=local;
    size_t n=0,cap=sizeof(local)/sizeof(*local);
    Temp *scratch=NULL;
    double x=NAN;
    int finite_only=check==CHECK_FINITE || check==CHECK_FINITE_NAMED;
    int named=check==FOLD_ONLY || check==CHECK_NAMED || check==CHECK_FINITE_NAMED;
    for (;;) {
        const char *code=NULL,*msg=NULL;
        if (is_node(v,N_NumberLiteral) || svrf_typeof(v)==SVRF_NUMBER) {
            Str raw=svrf_text(is_node(v,N_NumberLiteral) ? NumberLiteral_value(v) : v);
            if (!numeric(d,v,&x) || (x==0 && lost_magnitude(raw))) x=NAN;
            if (finite_only && !isfinite(x)) goto range_error;
        } else if (is_node(v,N_LayerRef) || (named && is_node(v,N_StringLiteral))) {
            int known=lookup ? lookup(ctx,v,&x) : 0;
            if (check==CHECK_MACRO && !known)
                fault(d,issue,ctx,"semantic.macro.numeric_variable","A macro numeric expression cannot use a variable",v);
            if (known<=0) x=NAN;
        } else {
            V *left=NULL,*right=NULL;
            Op op=INVALID;
            if (is_node(v,N_FuncCall)) {
                V *args=FuncCall_args(v);
                op=function_op(svrf_text(FuncCall_name(v)));
                if (!op) {
                    code="semantic.numeric.function"; msg="Unknown function in ordinary numeric expression";
                } else if (svrf_count(args)!=(op>=PLUS ? 2u : 1u)) {
                    code="semantic.numeric.arity"; msg="Wrong number of arguments for numeric function";
                } else {
                    left=(V *)svrf_at(args,0);
                    if (op>=PLUS) right=(V *)svrf_at(args,1);
                }
            } else if (is_node(v,N_UnaryOp) || is_node(v,N_BinaryOp)) {
                int unary=is_node(v,N_UnaryOp);
                op=symbol_op(svrf_text(unary ? UnaryOp_op(v) : BinaryOp_op(v)),unary);
                left=unary ? UnaryOp_operand(v) : BinaryOp_left(v);
                if (!unary) right=BinaryOp_right(v);
            }
            if (op && left && !code) {
                if (n==cap) {
                    cap=doubled(d,cap,sizeof(Frame));
                    if (!scratch) {
                        scratch=temp_new(d);
                        temp_resize(d,scratch,cap*sizeof(Frame));
                        memcpy(scratch->data,local,sizeof(local));
                    } else temp_resize(d,scratch,cap*sizeof(Frame));
                    stack=scratch->data;
                }
                stack[n++]=(Frame){op,right,v,NAN}; v=left; continue;
            }
            if (check) fault(d,issue,ctx,code ? code : "semantic.numeric.expression",msg ? msg : "Expected an ordinary numeric expression",v);
            x=NAN; break;
        }
        while (n && (check || isfinite(x))) {
            Frame *f=&stack[n-1];
            if (f->right) { v=f->right; f->right=NULL; f->left=x; break; }
            if (check && domain_error(f->op,f->left,x)) {
                fault(d,issue,ctx,"semantic.numeric.domain","Numeric operation is undefined for these operands",f->site);
                if (scratch) temp_drop(d,scratch);
                return 0;
            }
            /* NAN also represents an unknown variable. Only flag arithmetic
               that started with known operands. */
            int known=finite_only && isfinite(x) && (f->op<PLUS || isfinite(f->left));
            x=apply(f->op,f->left,x); n--;
            if (known && !isfinite(x)) goto range_error;
        }
        if (!n || (!check && !isfinite(x))) break;
    }
    if (scratch) temp_drop(d,scratch);
    if (!isfinite(x)) return 0;
    *out=x; return 1;
range_error:
    if (scratch) temp_drop(d,scratch);
    fault(d,issue,ctx,"semantic.directive.invalid_value","Numeric value is outside the supported range",root);
    return 0;
}
int checked_scalar(Doc *d,V *v,double *x,ScalarLookup lookup,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_NUMERIC,NULL); }
int checked_finite_scalar(Doc *d,V *v,double *x,ScalarLookup lookup,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_FINITE,NULL); }
int probe_finite_scalar(Doc *d,V *v,double *x,ScalarLookup lookup,NumericIssue issue,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_FINITE,issue); }
int checked_named_scalar(Doc *d,V *v,double *x,ScalarLookup lookup,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_NAMED,NULL); }
int checked_finite_named_scalar(Doc *d,V *v,double *x,ScalarLookup lookup,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_FINITE_NAMED,NULL); }
int checked_macro_number(Doc *d,V *v,double *x,ScalarLookup lookup,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_MACRO,NULL); }
int probe_macro_number(Doc *d,V *v,double *x,ScalarLookup lookup,NumericIssue issue,void *ctx) { return fold(d,v,x,lookup,ctx,CHECK_MACRO,issue); }
int known_scalar_using(Doc *d,V *v,double *x,ScalarLookup lookup,void *ctx) { return fold(d,v,x,lookup,ctx,FOLD_ONLY,NULL); }
int known_scalar(Doc *d,V *v,double *x) { return fold(d,v,x,NULL,NULL,FOLD_ONLY,NULL); }
