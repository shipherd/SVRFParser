#include "incremental.h"
#include <assert.h>

typedef union { void *ptr; long double number; size_t size; uint64_t bits; } ArenaAlignment;
struct Page { Page *next; size_t used, cap; ArenaAlignment alignment; unsigned char data[]; };
#define NODE(id, ...) static const char *const fields_##id[] = {__VA_ARGS__};
#include "nodes.inc"
#undef NODE
#define NODE(id, ...) #id,
const char *const kind_names[] = {
#include "nodes.inc"
};
#undef NODE
#define NODE(id, ...) fields_##id,
const char *const *const field_names[] = {
#include "nodes.inc"
};
#undef NODE
#define NODE(id, ...) sizeof(fields_##id)/sizeof(*fields_##id),
const size_t field_counts[] = {
#include "nodes.inc"
};
#undef NODE

void *alloc_mem(Doc *d, size_t size) {
    const size_t align = _Alignof(ArenaAlignment);
    size_t cap;
    Page *page = d->pages;
    if (size > SIZE_MAX - align) longjmp(d->failure, SVRF_NO_MEMORY);
    size = ((size ? size : 1) + align - 1) / align * align;
    if (!page || size > page->cap - page->used) {
        cap = d->arena_page_size ? d->arena_page_size : 32768;
        if (size > cap) cap = size;
        if (cap > SIZE_MAX - sizeof(*page)) longjmp(d->failure, SVRF_NO_MEMORY);
        page = malloc(sizeof(*page) + cap);
        if (!page) longjmp(d->failure, SVRF_NO_MEMORY);
        page->next = d->pages;
        page->used = 0;
        page->cap = cap;
        d->pages = page;
    }
    page->used += size;
    return page->data + (page->used - size);
}
void *alloc_array(Doc *d, size_t n, size_t elem) {
    if (n > SIZE_MAX / elem) longjmp(d->failure, SVRF_NO_MEMORY);
    return alloc_mem(d, n * elem);
}
size_t doubled(Doc *d, size_t cap, size_t elem) {
    if (cap > SIZE_MAX / elem / 2) longjmp(d->failure, SVRF_NO_MEMORY);
    return cap ? cap * 2 : 8;
}
/* Accepted probe trees keep their validation requirements; discarded trees roll them back. */
Mark arena_mark(Doc *d) { Mark m = {d->pages, d->pages ? d->pages->used : 0, d->semantic_features}; return m; }
static void free_until(Page *page,Page *stop) {
    while (page!=stop) {
        Page *next=page->next;
        free(page);
        page=next;
    }
}
void arena_free_pages(Page *pages) { free_until(pages,NULL); }
void arena_reset(Doc *d, Mark m) {
    d->semantic_features=m.semantic_features;
    free_until(d->pages,m.page);
    d->pages=m.page;
    if (d->pages) d->pages->used = m.used;
}
Temp *temp_new(Doc *d) {
    Temp *t = calloc(1, sizeof(*t));
    if (!t) longjmp(d->failure, SVRF_NO_MEMORY);
    t->next = d->temps;
    return d->temps = t;
}
void temp_resize(Doc *d, Temp *t, size_t bytes) {
    void *newdata = realloc(t->data, bytes);
    if (!newdata) longjmp(d->failure, SVRF_NO_MEMORY);
    t->data = newdata;
}
void temp_drop(Doc *d, Temp *t) {
    Temp **slot = &d->temps;
    while (*slot != t) slot = &(*slot)->next;
    *slot = t->next;
    if (t->document) svrf_free(t->document);
    free(t->data);
    free(t);
}
Str lit(const char *s) { Str r = {s, strlen(s)}; return r; }
Str sub(Str s, size_t a, size_t b) { assert(a <= b && b <= s.size); s.data += a; s.size = b-a; return s; }
int equal(Str a, Str b) { return a.size == b.size && (!a.size || !memcmp(a.data,b.data,a.size)); }
int matches_name(Str pattern,Str name,char wildcard) {
    size_t p=0,n=0,star=SIZE_MAX,after=0;
    while (n<name.size) {
        if (p<pattern.size && pattern.data[p]==wildcard) { star=p++; after=n; }
        else if (p<pattern.size && pattern.data[p]==name.data[n]) { p++; n++; }
        else if (star!=SIZE_MAX) { p=star+1; n=++after; }
        else return 0;
    }
    while (p<pattern.size && pattern.data[p]==wildcard) p++;
    return p==pattern.size;
}
uint64_t str_hash(Str key) {
    uint64_t h=UINT64_C(14695981039346656037);
    for (size_t i=0;i<key.size;i++) { h^=(unsigned char)key.data[i]; h*=UINT64_C(1099511628211); }
    return h;
}
int equals(Str a, const char *b) { return equal(a,lit(b)); }
Str upper(Doc *d, Str s) {
    size_t i;
    for (i=0;i<s.size;i++) if (s.data[i]>='a' && s.data[i]<='z') break;
    if (i<s.size) {
        char *v = alloc_mem(d,s.size);
        memcpy(v,s.data,s.size);
        for (;i<s.size;i++) if (v[i]>='a' && v[i]<='z') v[i]=(char)(v[i]-'a'+'A');
        s.data=v;
    }
    return s;
}
Str join(Doc *d, Str a, Str b) {
    Str s;
    char *p;
    if (!a.size) return b;
    if (!b.size) return a;
    if (a.size > SIZE_MAX-b.size) longjmp(d->failure,SVRF_NO_MEMORY);
    s.size=a.size+b.size;
    s.data=p=alloc_mem(d,s.size);
    memcpy(p,a.data,a.size);
    memcpy(p+a.size,b.data,b.size);
    return s;
}
static V *atom(Doc *d, svrf_type type, Str s,int quoted) {
    Atom *v=alloc_mem(d,sizeof(*v)); v->v.type=type; v->s=s; v->quoted=quoted!=0; v->located=0; v->spelled=0; return &v->v;
}
V *strv(Doc *d, Str s) { return atom(d,SVRF_STRING,s,0); }
V *located_str(Doc *d,Str s,Span span) {
    LocatedAtom *v=alloc_mem(d,sizeof(*v));
    *v=(LocatedAtom){{{SVRF_STRING},0,1,0,s},span}; return &v->atom.v;
}
V *spelled_str(Doc *d,Str value,Str spelling,Span span,int quoted) {
    SpelledAtom *v=alloc_mem(d,sizeof(*v));
    *v=(SpelledAtom){{{{SVRF_STRING},quoted!=0,1,1,value},span},spelling}; return &v->site.atom.v;
}
V *locate_scalar(Doc *d,V *v,Span span) {
    if (svrf_typeof(v)!=SVRF_STRING && svrf_typeof(v)!=SVRF_NUMBER) return v;
    if (((const Atom *)v)->spelled)
        return spelled_str(d,svrf_text(v),((const SpelledAtom *)v)->spelling,span,((const Atom *)v)->quoted);
    LocatedAtom *a=alloc_mem(d,sizeof(*a)); a->atom=*(const Atom *)v;
    a->atom.located=1; a->span=span; return &a->atom.v;
}
V *quotedv(Doc *d, Str s) { return atom(d,SVRF_STRING,s,1); }
Str layer_digits(Str v) {
    for (size_t i=0;i<v.size;i++) if (v.data[i]<'0'||v.data[i]>'9') return lit("");
    while (v.size>1 && v.data[0]=='0') { v.data++; v.size--; }
    return v;
}
Str connect_number(const V *v) {
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted ? layer_digits(svrf_text(v)) : lit("");
}
LayerOperandKey layer_operand_key(Doc *d,const V *n) {
    int literal=is_node(n,N_StringLiteral);
    if (!literal && !is_node(n,N_LayerRef) && !is_node(n,N_NumberLiteral)) return (LayerOperandKey){0};
    Str name=svrf_text(svrf_field(n,is_node(n,N_LayerRef) ? "name" : "value"));
    for (size_t i=0;i<name.size;i++) if (strchr("$*?",name.data[i])) return (LayerOperandKey){0};
    Str digits=literal ? lit("") : layer_digits(name);
    return (LayerOperandKey){digits.size ? digits : upper(d,name),digits.size!=0};
}
int in_layer_range(Str digits) {
    return digits.size<7 || (digits.size==7 && memcmp(digits.data,"1048575",7)<=0);
}
V *numv(Doc *d, Str s) { return atom(d,SVRF_NUMBER,s,0); }
static V bools[]={ {SVRF_BOOL}, {SVRF_BOOL} };
V *boolv(int value) { return &bools[!!value]; }
V *list(Doc *d) {
    List *v=alloc_mem(d,sizeof(*v)); memset(v,0,sizeof(*v)); v->v.type=SVRF_ARRAY; return &v->v;
}
void add(Doc *d, V *array, V *item) {
    List *v=(List *)array;
    assert(array && array->type==SVRF_ARRAY);
    if (v->n==v->cap) {
        size_t cap=v->cap ? doubled(d,v->cap,sizeof(V *)) : 2;
        V **items=alloc_array(d,cap,sizeof(*items));
        if (v->n) memcpy(items,v->items,v->n*sizeof(*items));
        v->items=items; v->cap=cap;
    }
    v->items[v->n++]=item;
}
V *node(Doc *d, Kind kind, Span span) {
    size_t size=sizeof(Node)+field_counts[kind]*sizeof(V *);
    Node *v=alloc_mem(d,size);
    memset(v,0,size); v->v.type=SVRF_NODE; v->kind=kind; v->span=span; return &v->v;
}
static size_t index_of(Kind k,const char *key) {
    size_t i;
    for (i=0;i<field_counts[k];i++) if (!strcmp(key,field_names[k][i])) break;
    return i;
}
void field(V *n,const char *key,V *val) {
    Node *v=(Node *)n;
    size_t i=index_of(v->kind,key);
    assert(i<field_counts[v->kind]); v->fields[i]=val;
}
V *get(V *n,const char *key) { return (V *)svrf_field(n,key); }
V *array_field(Doc *d,V *n,const char *key) { V *a=list(d); field(n,key,a); return a; }
int is_node(const V *v,Kind k) {
    const Node *n=as_node(v);
    return n && n->kind==k;
}
void diagnostic(Doc *d,const char *code,Str msg,svrf_severity level,Span span) {
    svrf_diagnostic *out;
    if (d->nd==d->dc) {
        size_t cap=doubled(d,d->dc,sizeof(*out));
        out=realloc(d->diag,cap*sizeof(*out));
        if (!out) longjmp(d->failure,SVRF_NO_MEMORY);
        d->diag=out; d->dc=cap;
    }
    out=&d->diag[d->nd++];
    memset(out,0,sizeof(*out)); out->occurrences=1;
    out->code=code; out->message=msg; out->severity=level; out->span=span;
    out->origin=svrf_locate(d,span);
}
/* File-level failures describe the root input, not the first included fragment. */
void input_error(Doc *d,const char *code,Str msg,Span aggregate) {
    Span physical=aggregate;
    if (aggregate.end.byte && d->input!=d->src) {
        physical.end=physical.begin;
        advance_position((const unsigned char *)d->input,&physical.end,d->input_size);
    }
    diagnostic(d,code,msg,SVRF_ERROR,aggregate);
    d->diag[d->nd-1].origin=(svrf_location){d->filename,{d->input,physical.end.byte},physical,NULL,0};
}
void svrf_free(Doc *d) {
    Mark m={0};
    if (!d) return;
    while (d->temps) temp_drop(d,d->temps);
    if (d->snapshot) incremental_release(d);
    arena_reset(d,m); free(d->diag); if (d->src!=d->input) free(d->input); free(d->src); free(d);
}
const V *svrf_root(const Doc *d) { return d ? d->root : NULL; }
int svrf_valid(const Doc *d) { return d && d->validating && d->valid; }
svrf_policy_counts svrf_policy(const Doc *d) { svrf_policy_counts zero={0}; return d ? d->policy : zero; }
const V *svrf_resolved_symbols(const Doc *d) { return d ? d->resolved : NULL; }
Str svrf_input(const Doc *d) { return d && d->input ? (Str){d->input,d->input_size} : lit(""); }
size_t svrf_diagnostic_count(const Doc *d) { return d ? d->nd : 0; }
const svrf_diagnostic *svrf_diagnostic_at(const Doc *d,size_t i) { return d && i<d->nd ? d->diag+i : NULL; }
svrf_type svrf_typeof(const V *v) { return v ? v->type : SVRF_NULL; }
const char *svrf_node_kind(const V *v) {
    const Node *n=as_node(v);
    return n ? kind_names[n->kind] : NULL;
}
Span svrf_node_span(const V *v) {
    const Node *n=as_node(v);
    Span zero={0};
    return n ? n->span : zero;
}
Span svrf_value_span(const V *v) {
    if ((svrf_typeof(v)==SVRF_STRING || svrf_typeof(v)==SVRF_NUMBER) && ((const Atom *)v)->located)
        return ((const LocatedAtom *)v)->span;
    return svrf_node_span(v);
}
size_t svrf_count(const V *v) {
    if (svrf_typeof(v)==SVRF_ARRAY) return ((const List *)v)->n;
    const Node *n=as_node(v);
    return n ? field_counts[n->kind] : 0;
}
const char *svrf_field_name(const V *v,size_t i) {
    const Node *n=as_node(v);
    return n && i<field_counts[n->kind] ? field_names[n->kind][i] : NULL;
}
const V *svrf_at(const V *v,size_t i) {
    if (i>=svrf_count(v)) return NULL;
    return v->type==SVRF_ARRAY ? ((const List *)v)->items[i] : ((const Node *)v)->fields[i];
}
const V *svrf_field(const V *v,const char *key) {
    const Node *n=as_node(v);
    return n && key ? svrf_at(v,index_of(n->kind,key)) : NULL;
}
Str svrf_text(const V *v) {
    return svrf_typeof(v)==SVRF_STRING || svrf_typeof(v)==SVRF_NUMBER ? ((const Atom *)v)->s : lit("");
}
int svrf_boolean(const V *v) { return v==bools+1; }
Str svrf_source(const Doc *d,Span span) {
    if (!d || !d->src || span.end.byte>d->size || span.begin.byte>span.end.byte) return lit("");
    { Str s={d->src+span.begin.byte,span.end.byte-span.begin.byte}; return s; }
}
size_t literal_join_index(const Doc *d,size_t start) {
    size_t a=0,b=d->njoin;
    while (a<b) {
        size_t m=a+(b-a)/2;
        if (d->literal_joins[m].stop<start) a=m+1; else b=m;
    }
    return a;
}
const LiteralJoin *literal_join_at(const Doc *d,size_t stop) {
    size_t i=literal_join_index(d,stop);
    return i<d->njoin && d->literal_joins[i].stop==stop ? d->literal_joins+i : NULL;
}
Str verbatim_source(Doc *d,Span span) {
    Str physical=svrf_source(d,span);
    size_t start=span.begin.byte,end=span.end.byte,i=literal_join_index(d,start),n=0;
    if (i==d->njoin || d->literal_joins[i].resume.byte>end) return physical;
    char *buf=alloc_mem(d,physical.size);
    for (;i<d->njoin && d->literal_joins[i].resume.byte<=end;i++) {
        LiteralJoin j=d->literal_joins[i];
        size_t len=j.stop-start;
        memcpy(buf+n,d->src+start,len); n+=len;
        buf[n++]='\n'; start=j.resume.byte;
    }
    memcpy(buf+n,d->src+start,end-start);
    return (Str){buf,n+end-start};
}
