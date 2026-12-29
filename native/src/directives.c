#include "internal.h"

NamedFields named_fields(const V *keys) {
    Str a=svrf_text(svrf_at(keys,0)),b=svrf_text(svrf_at(keys,1)),c=svrf_text(svrf_at(keys,2));
    size_t n=svrf_count(keys);
    if (n==2 && equals(a,"SVRF") && equals(b,"PROPERTY")) return NF_PROPERTY;
    if (n==3 && equals(a,"EXPAND") && equals(b,"CELL") && equals(c,"TEXT")) return NF_CELL_TEXT;
    if ((n==2 && equals(b,"CELL") && (equals(a,"PUSH")||equals(a,"FLATTEN")||equals(a,"EXPAND"))) ||
        (n==3 && equals(a,"FLATTEN") && equals(b,"INSIDE") && equals(c,"CELL"))) return NF_CELLS;
    return NF_NONE;
}
int named_option(NamedFields fields,size_t i,Str s) {
    if (fields==NF_PROPERTY && i==1) return equals(s,"EXACT")||equals(s,"SUB")||equals(s,"SUPER");
    return fields==NF_CELL_TEXT && ((i==1 && equals(s,"PRIMARY")) || ((i==1||i==2) && equals(s,"LVS_SUPPLY")));
}
size_t property_name_count(const V *args) {
    const V *v=svrf_at(args,1);
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted && named_option(NF_PROPERTY,1,svrf_text(v)) ? 3 : 2;
}
static int raw_word(const V *v,const char *s) {
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted && equals(svrf_text(v),s);
}
void validate_named_fields(Doc *d,V *node,NamedFields fields) {
    const V *args=get(node,"arguments"); size_t n=svrf_count(args);
    const char *code=NULL,*message=NULL;
    if (fields==NF_PROPERTY) {
        size_t count=property_name_count(args);
        if (n<count) { code="semantic.directive.missing_argument"; message="SVRF PROPERTY needs an SVRF name and an OASIS name"; }
        else if (!svrf_text(svrf_at(args,0)).size || !svrf_text(svrf_at(args,count-1)).size) {
            code="semantic.directive.invalid_value"; message="Property names cannot be empty";
        }
    } else {
        for (size_t i=0;i<n;i++) {
            const V *v=svrf_at(args,i); Str s=svrf_text(v);
            if (svrf_typeof(v)!=SVRF_STRING || !s.size || (!((const Atom *)v)->quoted && memchr(s.data,'*',s.size))) {
                code="semantic.directive.invalid_value"; message="Cell names must be nonempty and wildcard names must be quoted"; break;
            }
        }
        if (!code && fields==NF_CELL_TEXT && (n>3 || raw_word(svrf_at(args,1),"LVS_SUPPLY") ||
                                             (n==3 && !raw_word(svrf_at(args,2),"LVS_SUPPLY")))) {
            code="semantic.directive.argument_shape"; message="LVS_SUPPLY may follow a target cell or PRIMARY";
        }
    }
    if (code) diagnostic(d,code,lit(message),SVRF_ERROR,svrf_node_span(node));
}

LayoutFormat layout_format(Str s) {
    if (equals(s,"OA")||equals(s,"OPENACCESS")) return LF_OPENACCESS;
    if (equals(s,"GDS")||equals(s,"GDS2")||equals(s,"GDSII")||equals(s,"OASIS")||equals(s,"AUTO")||
        equals(s,"LEFDEF")||equals(s,"ASCII")) return LF_MASK;
    if (equals(s,"SPICE")||equals(s,"CNET")||equals(s,"MFG")) return LF_NON_DRC;
    return LF_UNKNOWN;
}

static const V *system_field(const V *keys,const V *args,size_t nk,size_t i) {
    return i<nk ? svrf_at(keys,i+2) : svrf_at(args,i-nk);
}
LayoutFormat layout_system_setting(Doc *d,const V *directive) {
    const V *keys=svrf_field(directive,"keywords"),*args=svrf_field(directive,"arguments");
    size_t nk=svrf_count(keys)-2, count=nk+svrf_count(args), i=0;
    const V *value=system_field(keys,args,nk,0);
    LayoutFormat fmt=svrf_typeof(value)==SVRF_STRING && !((const Atom *)value)->quoted ?
        layout_format(svrf_text(value)) : LF_UNKNOWN;
    if (equals(svrf_text(svrf_at(keys,1)),"SYSTEM2") &&
        (raw_word(value,"ASCII") || raw_word(value,"CNET") || raw_word(value,"SPICE"))) fmt=LF_UNKNOWN;
    const char *code=NULL;
    if (!count) code="semantic.directive.missing_argument";
    else if (fmt==LF_UNKNOWN) code="semantic.directive.invalid_value";
    else if (count>1) {
        i=1;
        if (fmt==LF_OPENACCESS) {
            const V *version=system_field(keys,args,nk,1); Str s=svrf_text(version);
            if (svrf_typeof(version)!=SVRF_STRING || !((const Atom *)version)->quoted ||
                !(equals(s,"22.43") || equals(s,"22.50") || equals(s,"22.60"))) code="semantic.directive.invalid_value";
            else i++;
        }
        if (!code && i<count) code="semantic.directive.argument_shape";
    }
    if (d && code) {
        const V *site=i>=nk && i<count ? svrf_at(args,i-nk) : directive;
        diagnostic(d,code,lit("Expected a layout format with an optional supported, quoted OpenAccess version"),SVRF_ERROR,svrf_value_span(site));
    }
    return code ? LF_UNKNOWN : fmt;
}

typedef struct {
    Doc *d; V *node; Str key,*args; size_t n;
    SvrfKnownVariable known; void *ctx;
} Args;
static int word(const Args *a,size_t i,const char *s) {
    return i<a->n && equals(a->args[i],s);
}
/* The vocabulary lists below are space-delimited words, never patterns. */
static int among(const Args *a,size_t i,const char *set) {
    const char *p=set,*q;
    if (i>=a->n) return 0;
    while (*p) {
        q=strchr(p,' '); if (!q) q=p+strlen(p);
        if (equal(a->args[i],(Str){p,(size_t)(q-p)})) return 1;
        p=q+(*q!=0);
    }
    return 0;
}
static int phrase(const Args *a,size_t *i,const char *first,const char *second) {
    if (!word(a,*i,first)||!word(a,*i+1,second)) return 0;
    *i+=2; return 1;
}
enum { POS=1, NONNEG=2, INT_ONLY=4 };
static int number(Args *a,size_t i,int flags) {
    char small[96],*p,*end;
    Str s;
    double x,absval;
    if (i>=a->n || !a->args[i].size) return 0;
    s=a->args[i]; p=s.size<sizeof(small) ? small : alloc_mem(a->d,s.size+1);
    memcpy(p,s.data,s.size); p[s.size]=0; x=strtod(p,&end);
    if (end!=p+s.size) return a->known(a->ctx,s);
    absval=x<0 ? -x : x;
    return (!(flags&POS)||x>0) && (!(flags&NONNEG)||x>=0) &&
        (!(flags&INT_ONLY)||absval>=9007199254740992.0||(absval>=0 && absval==(double)(uint64_t)absval));
}
static void report(Args *a,const char *code,const char *why) {
    diagnostic(a->d,code,join(a->d,join(a->d,a->key,lit(": ")),lit(why)),SVRF_ERROR,svrf_node_span(a->node));
}
static void shape(Args *a,const char *why) { report(a,"semantic.directive.argument_shape",why); }
static void invalid(Args *a,const char *why) { report(a,"semantic.directive.invalid_value",why); }

static void gates(Args *a) {
    size_t i=1,n=a->n,end=n,scope_count; unsigned seen=0;
    if (!n) { report(a,"semantic.directive.missing_argument","expected ALL, SIMPLE or NONE"); return; }
    if (word(a,0,"TOLERANCE")) {
        int string;
        if (n<4) { shape(a,"expected component, property and tolerance"); return; }
        while (end && among(a,end-1,"LAYOUT SOURCE")) end--;
        scope_count=n-end;
        if (scope_count>2 || (scope_count==2 && !word(a,end,"LAYOUT")) ||
            (scope_count==2 && !word(a,end+1,"SOURCE"))) { invalid(a,"expected LAYOUT then SOURCE"); return; }
        i=3;
        while (i<end && !among(a,i,"STRING SERIES PARALLEL") && !number(a,i,NONNEG)) i++;
        if (i==end) { shape(a,"missing numeric tolerance or STRING clause"); return; }
        if (number(a,i,NONNEG)) { if (i+1!=end) invalid(a,"unexpected arguments after tolerance"); return; }
        string=word(a,i,"STRING"); if (string) i++;
        while (i<end) {
            unsigned bit=word(a,i,"SERIES") ? 1u : word(a,i,"PARALLEL") ? 2u : 0u;
            if (!bit || (seen&bit)) { invalid(a,"expected distinct SERIES or PARALLEL clauses"); return; }
            seen|=bit; i++;
            if (!string && (i>=end||!number(a,i++,NONNEG))) { invalid(a,"expected a non-negative tolerance"); return; }
        }
    } else {
        if (!among(a,0,"ALL SIMPLE NONE")) { invalid(a,"expected ALL, SIMPLE or NONE"); return; }
        phrase(a,&i,"MIX","SUBTYPES"); if (word(a,i,"XALSO")) i++;
        phrase(a,&i,"WITHIN","TOLERANCE"); phrase(a,&i,"WITH","SUBSTRATE");
        if (phrase(a,&i,"CELL","LIST")) { if (i==n) { shape(a,"CELL LIST requires a name"); return; } i++; }
        if (i!=n) invalid(a,"invalid gate recognition option or option order");
    }
}
static void simple_values(Args *a) {
    Str k=a->key; size_t n=a->n,i=0;
    if (equals(k,"LVS IGNORE PORTS")) { if (n && (n!=1||!among(a,0,"YES NO"))) invalid(a,"expected YES or NO"); }
    else if (equals(k,"LVS REPORT OPTION NONE")) { if (n) invalid(a,"NONE must appear alone"); }
    else if (equals(k,"LVS REPORT OPTION")) {
        for (i=0;i<n;i++) {
            if (word(a,i,"NONE") && n==1) return;
            if (!among(a,i,"A AV B BPE BPW BV BX C CV D E E1 EB EC EERC EO ES F FX G H I IM LPE LPW MC N NCA NE NOK NP NSC O P PG PMV R RA RD S SP SPE UP V W X XC XR Y")) {
                invalid(a,"unknown report option or NONE combined with other options"); return;
            }
        }
    } else if (n && equals(k,"DRC INCREMENTAL CONNECT")) {
        if (n!=2 || !word(a,0,"WARNING") || !among(a,1,"ENABLE DISABLE")) invalid(a,"expected YES/NO or WARNING ENABLE/DISABLE");
    }
}
void directive_values(Doc *d,V *node,Str key,SvrfKnownVariable known,void *ctx) {
    Args a={d,node,key,NULL,0,known,ctx};
    V *args=get(node,"arguments"),*keys=get(node,"keywords");
    size_t i,n=svrf_count(args),nk=svrf_count(keys);
    int recognize=nk>=3 && equals(svrf_text(svrf_at(keys,0)),"LVS") &&
        equals(svrf_text(svrf_at(keys,1)),"RECOGNIZE") && equals(svrf_text(svrf_at(keys,2)),"GATES");
    size_t head=recognize ? nk-3 : 0;
    if (head>SIZE_MAX-n) longjmp(d->failure,SVRF_NO_MEMORY);
    a.n=head+n; a.args=alloc_array(d,a.n,sizeof(*a.args));
    for (i=0;i<head;i++) a.args[i]=svrf_text(svrf_at(keys,i+3));
    for (i=0;i<n;i++) {
        const V *v=svrf_at(args,i);
        if (is_node(v,N_NumberLiteral)||is_node(v,N_StringLiteral)) v=svrf_field(v,"value");
        else if (is_node(v,N_LayerRef)) v=svrf_field(v,"name");
        if (svrf_typeof(v)!=SVRF_NUMBER && svrf_typeof(v)!=SVRF_STRING) return;
        a.args[head+i]=upper(d,svrf_text(v));
    }
    if (recognize) gates(&a);
    else simple_values(&a);
}
