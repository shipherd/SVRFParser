#include "pp_guards.h"
#include "database_units.h"
#include "measurement_fields.h"
#include <math.h>

int precision_head(const V *keys) {
    size_t n=svrf_count(keys);
    if (!n || !equals(svrf_text(svrf_at(keys,n-1)),"PRECISION")) return 0;
    if (n==1) return PREC_DECK;
    Str head=svrf_text(svrf_at(keys,0));
    if (n==2 && equals(head,"LAYOUT")) return PREC_LAYOUT;
    if (n==4 && equals(head,"DRC") && equals(svrf_text(svrf_at(keys,1)),"RESULTS") &&
        equals(svrf_text(svrf_at(keys,2)),"DATABASE")) return PREC_RESULTS;
    return 0;
}

int read_precision_number(Parser *p,V *args,size_t start) {
    if (start!=p->i && svrf_count(args)>=2) return 0;
    size_t i=start,group=SIZE_MAX,depth=0;
    int sign=0,number=0;
    for (;;) {
        if (i>p->i && p->t[i-1].tag==T_NL && (at(p,i,"(") || i>start) && infix_line(p,i)) break;
        if (at(p,i,"(")) {
            if (group==SIZE_MAX) group=i;
            depth++;
        } else if (!sign && (at(p,i,"+") || at(p,i,"-"))) sign=at(p,i,"-") ? -1 : 1;
        else {
            number=i<p->limit && p->t[i].tag==T_NUM && !field_definition(p,i);
            break;
        }
        i=nonl(p,i+1);
    }
    if (group==SIZE_MAX && (!number || compact_field_end(p,i,0)!=i+1)) return 0;
    size_t end=number ? i+1 : i;
    while (depth) {
        size_t j=nonl(p,end);
        if (!at(p,j,")")) break;
        depth--; end=j+1;
    }
    if (depth || !number) {
        size_t stop=measure_atom_end(p,group);
        if (stop!=SIZE_MAX && !number && svrf_count(args) && group==start && start!=p->i) return 0;
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=stop==SIZE_MAX ? end : stop;
        syntax_at(p,group,lit("Expected a grouped precision number"));
    }
    Str digits=raw(p,i);
    if (sign<0) digits=join(p->d,lit("-"),digits);
    add(p->d,args,locate_scalar(p->d,numv(p->d,digits),range(p,start,end)));
    p->i=end;
    return 1;
}

struct DatabaseScale {
    double value;
    DecimalParts numerator,denominator;
};
static const DatabaseScale default_scale={1000,{{"1",1},3},{{"1",1},0}};
static const DatabaseScale uncached={0};
typedef struct Scale { struct Scale *next; DatabaseScale grid; PPPath *possible,*certain; } Scale;
struct DatabaseUnits {
    PPIndex *guards;
    Scale *scales;
    PPPath *unknown,*invalid;
    const DatabaseScale *uniform,**cache;
    size_t cap;
};

/* The common power-of-ten grid only needs the exponent. Bound the scratch
   space for nontrivial products independently of token or exponent length. */
enum { COEFFICIENT_LIMIT=1536 };
typedef struct {
    unsigned char digits[2*COEFFICIENT_LIMIT]; /* least significant first */
    size_t n;
    int power;
} Product;

static size_t digit_count(Str s) {
    return s.size-(memchr(s.data,'.',s.size)!=NULL);
}

static DatabaseScale source_scale(V *args,double value) {
    DatabaseScale result={.value=value};
    size_t n=svrf_count(args);
    DecimalParts fields[2];
    if (n!=1 && n!=2) return result;
    for (size_t i=0;i<n;i++) {
        const V *arg=svrf_at(args,i);
        if (svrf_typeof(arg)!=SVRF_NUMBER) return result;
        fields[i]=decimal_parts(svrf_text(arg));
        if (!fields[i].digits.size || digit_count(fields[i].digits)>COEFFICIENT_LIMIT) return result;
    }
    result.numerator=fields[n-1];
    result.denominator=n==2 ? fields[0] : default_scale.denominator;
    return result;
}

/* Inputs are nonzero normalized coefficients of at most COEFFICIENT_LIMIT
   digits. Carry after each digit so no host integer can overflow. */
static void product(DecimalParts a,DecimalParts b,Product *p) {
    p->n=digit_count(a.digits)+digit_count(b.digits);
    memset(p->digits,0,p->n);
    size_t row=0;
    for (size_t i=a.digits.size;i;) {
        char left=a.digits.data[--i];
        if (left=='.') continue;
        int carry=0;
        size_t k=row++;
        for (size_t j=b.digits.size;j;) {
            char right=b.digits.data[--j];
            if (right=='.') continue;
            int x=(left-'0')*(right-'0')+p->digits[k]+carry;
            p->digits[k++]=(unsigned char)(x%10);
            carry=x/10;
        }
        p->digits[k]=(unsigned char)carry;
    }
    if (!p->digits[p->n-1]) p->n--;
    size_t zeros=0;
    while (!p->digits[zeros]) zeros++;
    p->power=a.power+b.power+(int)zeros;
    p->n-=zeros;
    if (zeros) memmove(p->digits,p->digits+zeros,p->n);
}

static int same_decimal(DecimalParts a,DecimalParts b) {
    if (a.power!=b.power || digit_count(a.digits)!=digit_count(b.digits)) return 0;
    for (size_t i=0,j=0;i<a.digits.size;i++) {
        if (a.digits.data[i]=='.') continue;
        if (b.digits.data[j]=='.') j++;
        if (a.digits.data[i]!=b.digits.data[j++]) return 0;
    }
    return 1;
}

static int same_scale(const DatabaseScale *a,const DatabaseScale *b) {
    if (!a->numerator.digits.size || !b->numerator.digits.size)
        return !a->numerator.digits.size && !b->numerator.digits.size && a->value==b->value;
    /* Rounding the two fields before division can split equal ratios. */
    if (same_decimal(a->denominator,b->denominator))
        return same_decimal(a->numerator,b->numerator);
    Product left,right;
    product(a->numerator,b->denominator,&left);
    product(b->numerator,a->denominator,&right);
    return left.power==right.power && left.n==right.n && !memcmp(left.digits,right.digits,left.n);
}

/* Long division by the integer denominator of a two-field PRECISION.
   Feed the exponent's zeros one at a time, with at most nine subtractions
   per digit. Both numerator and divisor were stripped of trailing zeros. */
static int off_ratio(const Product *p,DecimalParts denominator) {
    int shift=p->power-denominator.power;
    if (shift<0) return 1;
    if (equals(denominator.digits,"1")) return 0;
    unsigned char divisor[COEFFICIENT_LIMIT],rem[COEFFICIENT_LIMIT+1];
    size_t n=0;
    for (size_t i=0;i<denominator.digits.size;i++) {
        char c=denominator.digits.data[i];
        if (c!='.') divisor[n++]=(unsigned char)(c-'0');
    }
    memset(rem,0,n+1);
    size_t zeros=(size_t)shift;
    for (size_t i=p->n+zeros;i;) {
        i--;
        memmove(rem,rem+1,n);
        rem[n]=i<zeros ? 0 : p->digits[i-zeros];
        while (rem[0] || memcmp(rem+1,divisor,n)>=0) {
            int borrow=0;
            for (size_t j=n;j;j--) {
                int digit=rem[j]-divisor[j-1]-borrow;
                borrow=digit<0;
                rem[j]=(unsigned char)(digit+10*borrow);
            }
            rem[0]=(unsigned char)(rem[0]-borrow);
        }
    }
    for (size_t i=1;i<=n;i++) if (rem[i]) return 1;
    return 0;
}

static double positive_value(double x,int integer) {
    return isfinite(x) && x>0 && (!integer || floor(x)==x) ? x : 0;
}

static double literal_value(Doc *d,V *value,int integer) {
    double x;
    if (!numeric(d,value,&x) || !positive_value(x,integer)) return 0;
    if (integer && decimal_parts(svrf_text(value)).power<0) return 0;
    return x;
}

static double precision_value(Doc *d,const V *v,int deck,int integer,PrecisionLookup lookup,void *ctx) {
    Str value=svrf_text(v),name=value;
    int quoted=((const Atom *)v)->quoted,shell=!quoted;
    int dollar=!quoted && name.size && name.data[0]=='$';
    char *s; size_t i; double x;
    /* Rule precision is deck-wide, not a prior VARIABLE declaration. */
    if (!deck && (raw_word_is(value,"$PRECISION") || raw_word_is(value,"$PRECISION_N") ||
                  raw_word_is(value,"$PRECISION_D"))) return NAN;
    if (dollar) {
        if (name.size>=3 && name.data[1]=='{' && name.data[name.size-1]=='}') name=sub(name,2,name.size-1);
        else name=sub(name,1,name.size);
    }
    for (i=0;!quoted && i<name.size;i++) {
        unsigned char c=(unsigned char)name.data[i];
        if (alpha_(c) || (i && digit_(c))) continue;
        if (dollar || (c!='.' && !digit_(c))) return 0;
        shell=0;
    }
    if (name.size) {
        const char *env;
        int status=lookup(ctx,name,&x);
        if (integer && status && !(status & SCALAR_KNOWN)) return 0;
        if (status) return isnan(x) ? NAN : positive_value(x,integer);
        if (!deck || !shell) return 0;
        s=alloc_mem(d,name.size+1); memcpy(s,name.data,name.size); s[name.size]=0;
        env=getenv(s);
#if defined(__MSYS__) || defined(__CYGWIN__)
        /* Windows launchers can uppercase exported names before the POSIX runtime sees them. */
        if (!env) {
            for (i=0;i<name.size;i++) if (s[i]>='a' && s[i]<='z') s[i]=(char)(s[i]-'a'+'A');
            env=getenv(s);
        }
#endif
        if (!env) return 0;
        value=lit(env);
        while (value.size && strchr(" \t\r\n\v\f",value.data[0])) value=sub(value,1,value.size);
        while (value.size && strchr(" \t\r\n\v\f",value.data[value.size-1])) value.size--;
    }
    if (!value.size) return 0;
    s=alloc_mem(d,value.size+1); memcpy(s,value.data,value.size); s[value.size]=0;
    if (strspn(s,"0123456789.eE+-")!=value.size) return 0;
    return literal_value(d,numv(d,lit(s)),integer);
}

/* Positive scale, zero on malformed input, NaN for unresolved variables. */
double precision_scale(Doc *d,V *args,int deck,PrecisionLookup lookup,void *ctx) {
    double x[2]; size_t n=svrf_count(args);
    if (n!=1 && n!=2) return 0;
    for (size_t i=0;i<n;i++) {
        V *v=(V *)svrf_at(args,i);
        if (svrf_typeof(v)==SVRF_NUMBER) {
            x[i]=literal_value(d,v,n==2);
        } else if (svrf_typeof(v)==SVRF_STRING) {
            x[i]=precision_value(d,v,deck,n==2,lookup,ctx);
        } else return 0;
        if (x[i]==0) return 0;
    }
    double value=n==1 ? x[0] : x[1]/x[0];
    return isinf(value) ? 0 : value;
}
static const DatabaseScale *resolve(DatabaseUnits *u,PPRegion *r) {
    if (pp_reachable(u->unknown,r)) return NULL;
    Scale *only=NULL;
    for (Scale *s=u->scales;s;s=s->next) if (pp_reachable(s->possible,r)) {
        if (only) return NULL;
        only=s;
    }
    /* A bad setting blocks the implicit default, not a fully covered valid scale. */
    int use_default=!pp_reachable(u->invalid,r);
    if (!only) return use_default ? &default_scale : NULL;
    const DatabaseScale *grid=&only->grid;
    int same_default=grid->numerator.digits.size ? same_scale(grid,&default_scale) : grid->value==1000;
    return (use_default && same_default) || pp_coverage(u->guards,only->certain,r)==2 ? grid : NULL;
}
typedef struct { DatabaseUnits *units; ReadPrecision read; void *ctx; } PrecisionRows;
static void precision_row(Doc *d,V *v,PPRegion *r,int certain,void *ctx) {
    PrecisionRows *rows=ctx;
    DatabaseUnits *u=rows->units;
    (void)d;
    if (is_node(v,N_Include) || is_node(v,N_EncryptedBlock) || is_node(v,N_TvfScript)) {
        pp_remember(u->guards,&u->unknown,r); return;
    }
    if (!is_node(v,N_Directive)) return;
    if (precision_head(get(v,"keywords"))!=PREC_DECK) return;
    double value=rows->read(rows->ctx,v,r);
    if (!(value>0)) {
        pp_remember(u->guards,value==0 ? &u->invalid : &u->unknown,r);
        return;
    }
    DatabaseScale grid=source_scale(get(v,"arguments"),value);
    Scale *s=u->scales;
    while (s && !same_scale(&s->grid,&grid)) s=s->next;
    if (!s) { s=alloc_mem(d,sizeof(*s)); *s=(Scale){u->scales,grid,NULL,NULL}; u->scales=s; }
    pp_remember(u->guards,&s->possible,r);
    if (certain) pp_remember(u->guards,&s->certain,r);
}
DatabaseUnits *db_units_build(Doc *d,V *statements,PPIndex *guards,ReadPrecision read,void *ctx) {
    DatabaseUnits *u=alloc_mem(d,sizeof(*u)); *u=(DatabaseUnits){0}; u->guards=guards;
    PPRegion *root=pp_root(guards);
    PrecisionRows rows={u,read,ctx};
    pp_visit_configuration(d,statements,guards,root,precision_row,&rows);
    u->uniform=resolve(u,root);
    if (!u->uniform) {
        u->cap=pp_region_count(guards); u->cache=alloc_array(d,u->cap,sizeof(*u->cache));
        for (size_t i=0;i<u->cap;i++) u->cache[i]=&uncached;
        u->cache[root->id]=NULL;
    }
    return u;
}
const DatabaseScale *db_scale(DatabaseUnits *u,PPRegion *r) {
    if (!u || !r) return NULL;
    if (u->uniform) return u->uniform;
    if (r->id>=u->cap) return resolve(u,r);
    if (u->cache[r->id]==&uncached) u->cache[r->id]=resolve(u,r);
    return u->cache[r->id];
}
int off_database_grid(double value,const DatabaseScale *scale,const V *expr,const V *actual) {
    if (!scale) return 0;
    DecimalParts distance;
    if (scale->numerator.digits.size && literal_parts(expr,actual,&distance)) {
        if (!distance.digits.size) return 0;
        DecimalParts a=scale->numerator,b=scale->denominator;
        if (equals(a.digits,"1") && equals(b.digits,"1"))
            return distance.power+a.power<b.power;
        if (digit_count(distance.digits)<=COEFFICIENT_LIMIT) {
            Product p;
            product(distance,a,&p);
            return off_ratio(&p,b);
        }
        /* A normalized nonzero coefficient lacks either a 2 or a 5. With
           1027 decimal places that factor must come entirely from the scale.
           A numerator below 10^309 < 2^1027 cannot supply it, even before
           division by the integer denominator. Include any positive shift. */
        size_t digits=digit_count(a.digits);
        if (distance.power<=-1027 && b.power>=0 && digits<=309 && a.power<=309-(int)digits) return 1;
    }
    /* Computed values retain the evaluator's binary64 tolerance. */
    double dbu=value*scale->value;
    if (!isfinite(dbu)) return 0;
    if (dbu==0) return value!=0;
    double near=round(dbu),mag=fabs(dbu);
    return dbu!=near && (near==0 || fabs(dbu-near)>fmin(1e-8,2*(nextafter(mag,INFINITY)-mag)));
}
