#include "internal.h"

svrf_status svrf_walk(const V *root,svrf_visitor visit,void *ctx) {
    typedef struct { const V *n; size_t i; } Frame;
    Frame local[32],*stack=local;
    size_t n=0,cap=sizeof(local)/sizeof(*local);
    const V *v=root;
    svrf_status rc=SVRF_OK;
    if (!visit) return SVRF_BAD_ARGUMENT;
    for (;;) {
        svrf_type type=svrf_typeof(v); svrf_visit action=SVRF_VISIT_CHILDREN;
        if (type==SVRF_NODE) action=visit(ctx,v);
        if (action==SVRF_STOP) break;
        if (action==SVRF_VISIT_CHILDREN && (type==SVRF_NODE||type==SVRF_ARRAY)) {
            if (n==cap) {
                Frame *p;
                if (cap>SIZE_MAX/2/sizeof(*p)) { rc=SVRF_NO_MEMORY; break; }
                cap*=2; p=malloc(cap*sizeof(*p)); if (!p) { rc=SVRF_NO_MEMORY; break; }
                memcpy(p,stack,n*sizeof(*p)); if (stack!=local) free(stack); stack=p;
            }
            stack[n++]=(Frame){v,0};
        }
        while (n && stack[n-1].i==svrf_count(stack[n-1].n)) n--;
        if (!n) break;
        v=svrf_at(stack[n-1].n,stack[n-1].i++);
    }
    if (stack!=local) free(stack);
    return rc;
}

#include "profile_groups.inc"
typedef struct {
    const char *name; Kind kind; const char *words[6]; size_t n;
    uint64_t dialects; size_t family; uint64_t tags; int limited; const char *notice;
} Feature;
static const Feature features[]={
#include "profile.inc"
};
#define LENGTH(a) (sizeof(a)/sizeof((a)[0]))
typedef struct {
    size_t *counts; const V *first[LENGTH(features)];
    size_t by_kind[N_COUNT]; size_t order[LENGTH(features)],n;
} Inventory;
static int same_word(Str s,const char *word) {
    size_t i;
    if (strlen(word)!=s.size) return 0;
    for (i=0;i<s.size;i++) {
        char c=s.data[i]; if (c>='a' && c<='z') c=(char)(c-32);
        if (c!=word[i]) return 0;
    }
    return 1;
}
static size_t split(Str op,Str *ws,size_t size) {
    size_t i=0,n=0;
    while (i<op.size && n<size) {
        size_t a;
        while (i<op.size && op.data[i]==' ') i++;
        a=i;
        while (i<op.size && op.data[i]!=' ') i++;
        if (i>a) ws[n++]=sub(op,a,i);
    }
    return n;
}
static svrf_visit count_feature(void *ctx,const V *v) {
    Inventory *p=ctx; Kind kind=((const Node *)v)->kind; Str words[6];
    size_t index,i,n=0,best=0;
    if (kind==N_IfDefExp || kind==N_GridDirectionChoice || kind==N_DfmFormulaChoice) kind=N_IfDef;
    index=p->by_kind[kind];
    if (kind==N_Directive) {
        const V *keys=svrf_field(v,"keywords"),*args=svrf_field(v,"arguments");
        for (i=0;i<svrf_count(keys) && n<LENGTH(words);i++) words[n++]=svrf_text(svrf_at(keys,i));
        for (i=0;i<svrf_count(args) && n<LENGTH(words);i++) {
            const V *a=svrf_at(args,i);
            if (is_node(a,N_LayerRef)) a=svrf_field(a,"name");
            else if (is_node(a,N_StringLiteral)) a=svrf_field(a,"value");
            if (svrf_typeof(a)!=SVRF_STRING) break;
            words[n++]=svrf_text(a);
        }
    } else if (kind==N_PexThickness) {
        kind=N_Directive; words[0]=lit("PEX"); words[1]=lit("THICKNESS"); n=2;
    } else if (kind==N_DRCOp) n=split(svrf_text(svrf_field(v,"op")),words,LENGTH(words));
    else if (kind==N_DfmSpec) {
        kind=N_DRCOp; words[0]=lit("DFM"); words[1]=lit("SPEC"); words[2]=svrf_text(svrf_field(v,"kind")); n=3;
    }
    if (n) for (i=0;i<LENGTH(features);i++) {
        const Feature *f=features+i; size_t j;
        if (f->kind!=kind || f->n<=best || f->n>n) continue;
        for (j=0;j<f->n && same_word(words[j],f->words[j]);j++) {}
        if (j==f->n) { index=i; best=j; }
    }
    if (index==SIZE_MAX) return SVRF_VISIT_CHILDREN;
    p->counts[index]++;
    if (!p->first[index] && features[index].notice &&
        (strcmp(features[index].name,"tvf_directive") || !tvf_literal_library(v))) {
        p->first[index]=v; p->order[p->n++]=index;
    }
    return SVRF_VISIT_CHILDREN;
}
void build_profile(Doc *d) {
    Inventory p={0}; size_t i; svrf_status rc;
    d->limited_tvf=0;
    d->feature_counts=alloc_array(d,LENGTH(features),sizeof(size_t)); memset(d->feature_counts,0,LENGTH(features)*sizeof(size_t));
    p.counts=d->feature_counts;
    for (i=0;i<N_COUNT;i++) p.by_kind[i]=SIZE_MAX;
    for (i=0;i<LENGTH(features);i++) if (!features[i].n) p.by_kind[features[i].kind]=i;
    rc=svrf_walk(d->root,count_feature,&p); if (rc!=SVRF_OK) longjmp(d->failure,rc);
    for (i=0;i<LENGTH(features);i++) if (p.counts[i]) d->matched_features++;
    for (i=0;i<p.n;i++) {
        size_t k=p.order[i];
        if (!strcmp(features[k].name,"tvf_directive")) d->limited_tvf=1;
        diagnostic(d,"validation.support.limited_feature",lit(features[k].notice),SVRF_WARNING,svrf_node_span(p.first[k]));
    }
}
size_t svrf_feature_count(const Doc *d,const char *name) {
    size_t i;
    if (d && d->feature_counts && name) for (i=0;i<LENGTH(features);i++) if (!strcmp(name,features[i].name)) return d->feature_counts[i];
    return 0;
}
size_t svrf_profile_size(const Doc *d) { return d ? d->matched_features : 0; }
static int write_set(FILE *f,const char *const *names,size_t n,uint64_t mask) {
    size_t i; int comma=0;
    if (fputc('[',f)==EOF) return -1;
    for (i=0;i<n;i++) if (mask&(UINT64_C(1)<<i)) {
        if (fprintf(f,"%s\"%s\"",comma ? "," : "",names[i])<0) return -1;
        comma=1;
    }
    return fputc(']',f)==EOF ? -1 : 0;
}
int svrf_write_profile(FILE *f,const Doc *d) {
    uint64_t ds=0,fs=0,ts=0;
    size_t dc[LENGTH(dialects)]={0},i,j; int comma;
    if (!f) return -1;
    for (i=0;d && d->feature_counts && i<LENGTH(features);i++) if (d->feature_counts[i]) {
        ds|=features[i].dialects; fs|=UINT64_C(1)<<features[i].family; ts|=features[i].tags;
        for (j=0;j<LENGTH(dialects);j++) if (features[i].dialects&(UINT64_C(1)<<j)) dc[j]+=d->feature_counts[i];
    }
    if (fputs("{\"dialects\":",f)<0 || write_set(f,dialects,LENGTH(dialects),ds) || fputs(",\"families\":",f)<0 ||
        write_set(f,families,LENGTH(families),fs) || fputs(",\"tags\":",f)<0 || write_set(f,tags,LENGTH(tags),ts)) return -1;
    if (fputs(",\"limited_support_features\":[",f)<0) return -1;
    comma=0;
    for (i=0;d && d->feature_counts && i<LENGTH(features);i++) if (d->feature_counts[i] && features[i].limited) {
        if (!d->limited_tvf && !strcmp(features[i].name,"tvf_directive")) continue;
        if (fprintf(f,"%s\"%s\"",comma ? "," : "",features[i].name)<0) return -1;
        comma=1;
    }
    if (fputs("],\"feature_counts\":{",f)<0) return -1;
    comma=0;
    for (i=0;d && d->feature_counts && i<LENGTH(features);i++) if (d->feature_counts[i]) {
        if (fprintf(f,"%s\"%s\":%zu",comma ? "," : "",features[i].name,d->feature_counts[i])<0) return -1;
        comma=1;
    }
    if (fputs("},\"dialect_counts\":{",f)<0) return -1;
    comma=0;
    for (i=0;i<LENGTH(dc);i++) if (dc[i]) {
        if (fprintf(f,"%s\"%s\":%zu",comma ? "," : "",dialects[i],dc[i])<0) return -1;
        comma=1;
    }
    return fputs("}}",f)<0 ? -1 : 0;
}
