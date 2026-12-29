#include "internal.h"

typedef struct Rule { struct Rule *next; V *items[4]; } Rule;
struct svrf_manifest { Doc *pool; Rule *rules; };
typedef struct { Doc *d; const unsigned char *s; size_t i,n; svrf_manifest *m; } Json;
static void bad(Json *j) { longjmp(j->d->failure,SVRF_BAD_ARGUMENT); }
static void space(Json *j) { while (j->i<j->n && (j->s[j->i]==' '||j->s[j->i]=='\r'||j->s[j->i]=='\n'||j->s[j->i]=='\t')) j->i++; }
static int accept(Json *j,int c) { space(j); if (j->i>=j->n || j->s[j->i]!=c) return 0; j->i++; return 1; }
static void require(Json *j,int c) { if (!accept(j,c)) bad(j); }
static unsigned hex4(Json *j) {
    unsigned v=0,k;
    for (k=0;k<4;k++) {
        unsigned c=j->i<j->n ? j->s[j->i++] : 0;
        if (c>='0'&&c<='9') v=v*16+c-'0';
        else if ((c|32)>='a'&&(c|32)<='f') v=v*16+(c|32)-'a'+10;
        else bad(j);
    }
    return v;
}
static Str string(Json *j) {
    size_t a,b,n=0; char *buf; int escaped=0;
    require(j,'"'); a=b=j->i;
    while (b<j->n && j->s[b]!='"') {
        unsigned c=j->s[b++];
        if (c<32) bad(j);
        if (c=='\\') { escaped=1; if (b>=j->n) bad(j); b++; }
        else if (c>=128) {
            int valid; size_t w=utf8_width(j->s+b-1,j->n-b+1,&valid); if (!valid) bad(j); b+=w-1;
        }
    }
    if (b==j->n) bad(j);
    if (!escaped) { j->i=b+1; return (Str){(const char *)j->s+a,b-a}; }
    buf=alloc_mem(j->d,b-a);
    while (j->i<b) {
        unsigned c=j->s[j->i++];
        if (c!='\\') { buf[n++]=(char)c; continue; }
        switch (c=j->s[j->i++]) {
        case 'b': c=8; break; case 'f': c=12; break; case 'n': c=10; break;
        case 'r': c=13; break; case 't': c=9; break;
        case '"': case '/': case '\\': break;
        case 'u':
            c=hex4(j);
            if (c>=0xd800 && c<=0xdbff) {
                unsigned low;
                if (b-j->i<6 || j->s[j->i++]!='\\'||j->s[j->i++]!='u') bad(j);
                low=hex4(j); if (low<0xdc00||low>0xdfff) bad(j);
                c=0x10000+((c-0xd800)<<10)+(low-0xdc00);
            } else if (c>=0xdc00&&c<=0xdfff) bad(j);
            if (c>=0x10000) buf[n++]=(char)(0xf0|(c>>18));
            if (c>=0x800) buf[n++]=(char)((c>=0x10000 ? 0x80 : 0xe0)|((c>>12)&(c>=0x10000 ? 63 : 15)));
            if (c>=128) { buf[n++]=(char)((c>=0x800 ? 0x80 : 0xc0)|((c>>6)&(c>=0x800 ? 63 : 31))); c=0x80|(c&63); }
            break;
        default: bad(j);
        }
        buf[n++]=(char)c;
    }
    j->i=b+1; return (Str){buf,n};
}
static int literal(Json *j,const char *p) {
    size_t n=strlen(p); space(j);
    if (j->n-j->i<n||memcmp(j->s+j->i,p,n)) return 0;
    j->i+=n; return 1;
}
static void skip_json(Json *j,size_t depth) {
    int object;
    space(j); if (j->i==j->n || depth>=128) bad(j);
    if (j->s[j->i]=='"') { string(j); return; }
    object=j->s[j->i]=='{';
    if (object||j->s[j->i]=='[') {
        char end=object ? '}' : ']'; j->i++;
        if (accept(j,end)) return;
        do { if (object) { string(j); require(j,':'); } skip_json(j,depth+1); } while (accept(j,','));
        require(j,end); return;
    }
    if (literal(j,"false")||literal(j,"true")||literal(j,"null")) return;
    if (j->s[j->i]=='-') j->i++;
    if (j->i==j->n||!digit_(j->s[j->i])) bad(j);
    if (j->s[j->i++]!='0') while (j->i<j->n&&digit_(j->s[j->i])) j->i++;
    if (j->i<j->n&&j->s[j->i]=='.') {
        if (++j->i==j->n||!digit_(j->s[j->i])) bad(j);
        while (j->i<j->n&&digit_(j->s[j->i])) j->i++;
    }
    if (j->i<j->n&&(j->s[j->i]|32)=='e') {
        j->i++; if (j->i<j->n&&(j->s[j->i]=='+'||j->s[j->i]=='-')) j->i++;
        if (j->i==j->n||!digit_(j->s[j->i])) bad(j);
        while (j->i<j->n&&digit_(j->s[j->i])) j->i++;
    }
}
static void rule(Json *j,int root) {
    static const char *const names[]={"file_globs","external_symbols","scalar_parameters","layer_like_symbols"};
    Rule *r=alloc_mem(j->d,sizeof(*r));
    memset(r,0,sizeof(*r)); r->next=j->m->rules; j->m->rules=r;
    require(j,'{'); if (accept(j,'}')) return;
    do {
        Str key=string(j); size_t k; require(j,':');
        for (k=0;k<4 && !equals(key,names[k]);k++) {}
        if (k<4) {
            V *v=r->items[k]=list(j->d);
            require(j,'['); if (accept(j,']')) continue;
            do { Str s=string(j); add(j->d,v,strv(j->d,k ? upper(j->d,s) : s)); } while (accept(j,','));
            require(j,']');
        } else if (root && equals(key,"rules")) {
            require(j,'['); if (accept(j,']')) continue;
            do { space(j); if (j->i<j->n && j->s[j->i]=='{') rule(j,0); else skip_json(j,1); } while (accept(j,','));
            require(j,']');
        } else skip_json(j,1);
    } while (accept(j,','));
    require(j,'}');
}
void svrf_manifest_free(svrf_manifest *m) { if (m) { svrf_free(m->pool); free(m); } }
static svrf_status parse_manifest(svrf_manifest *m,char *json,size_t n) {
    Doc *d=m->pool; Json j={d,(const unsigned char *)json,0,n,m};
    switch (setjmp(d->failure)) {
    case 0: rule(&j,1); space(&j); return j.i==n ? SVRF_OK : SVRF_BAD_ARGUMENT;
    case SVRF_NO_MEMORY: return SVRF_NO_MEMORY;
    default: return SVRF_BAD_ARGUMENT;
    }
}
svrf_status svrf_manifest_parse(const char *json,size_t n,svrf_manifest **out) {
    svrf_manifest *m; svrf_status status;
    if (!out) return SVRF_BAD_ARGUMENT;
    *out=NULL; if (!json||!n) return SVRF_BAD_ARGUMENT;
    m=calloc(1,sizeof(*m)); if (!m) return SVRF_NO_MEMORY;
    m->pool=calloc(1,sizeof(*m->pool));
    if (!m->pool || !(m->pool->src=malloc(n))) { svrf_manifest_free(m); return SVRF_NO_MEMORY; }
    memcpy(m->pool->src,json,n);
    status=parse_manifest(m,m->pool->src,n);
    if (status==SVRF_OK) *out=m; else svrf_manifest_free(m);
    return status;
}
svrf_status svrf_manifest_read(const char *path,svrf_manifest **out) {
    char *buf; size_t n; svrf_status rc;
    if (!out) return SVRF_BAD_ARGUMENT;
    *out=NULL; if (!path) return SVRF_BAD_ARGUMENT;
    rc=read_bytes(path,&buf,&n); if (rc!=SVRF_OK) return rc;
    rc=svrf_manifest_parse(buf,n,out); free(buf); return rc;
}
static unsigned unit(Str s,size_t *i) {
    unsigned char c=(unsigned char)s.data[(*i)++]; unsigned u=c;
    if (c>=0xc0) {
        unsigned count=c>=0xf0 ? 3 : c>=0xe0 ? 2 : 1;
        u=c&(127u>>(count+1));
        while (count-- && *i<s.size && ((unsigned char)s.data[*i]&0xc0)==0x80)
            u=(u<<6)|((unsigned char)s.data[(*i)++]&63);
    }
    if (u=='\\') u='/';
#ifdef _WIN32
    if (u>='a'&&u<='z') u-=32;
#endif
    return u;
}
static int atom(Str pattern,size_t *p,unsigned c) {
    unsigned x=unit(pattern,p); size_t i=*p,j;
    int have=0,ok=0,neg;
    if (x!='[') return x=='?' || x==c;
    neg=i<pattern.size&&pattern.data[i]=='!'; i+=neg;
    j=i;
    if (j<pattern.size&&pattern.data[j]==']') j++;
    while (j<pattern.size&&pattern.data[j]!=']') j++;
    if (j==pattern.size) return c=='[';
    while (i<j) {
        unsigned lo=unit(pattern,&i),hi=lo;
        if (i+1<j && pattern.data[i]=='-') { i++; hi=unit(pattern,&i); }
        have=1; if (c>=lo&&c<=hi) ok=1;
    }
    *p=j+1; return have && (neg ? !ok : ok);
}
static int glob(Str pattern,Str s) {
    size_t p=0,i=0,star=SIZE_MAX,next=0;
    while (i<s.size) {
        size_t pi=p,si=i; unsigned c=unit(s,&si);
        if (p<pattern.size && pattern.data[p]=='*') { star=++p; next=i; continue; }
        if (p<pattern.size && atom(pattern,&pi,c)) { i=si; p=pi; continue; }
        if (star==SIZE_MAX || next==s.size) return 0;
        unit(s,&next); i=next; p=star;
    }
    while (p<pattern.size && pattern.data[p]=='*') p++;
    return p==pattern.size;
}
int manifest_matches(const svrf_manifest *m,Str file,Str symbol) {
    Rule *r; size_t i,k,b=file.size;
    if (!m) return 0;
    while (b && file.data[b-1]!='/' && file.data[b-1]!='\\') b--;
    for (r=m->rules;r;r=r->next) {
        size_t n=svrf_count(r->items[0]);
        for (i=0;i<n;i++) {
            Str pattern=svrf_text(svrf_at(r->items[0],i));
            if (glob(pattern,file)||glob(pattern,sub(file,b,file.size))) break;
        }
        if (n&&i==n) continue;
        for (k=1;k<4;k++) for (i=0;i<svrf_count(r->items[k]);i++)
            if (equal(symbol,svrf_text(svrf_at(r->items[k],i)))) return 1;
    }
    return 0;
}
