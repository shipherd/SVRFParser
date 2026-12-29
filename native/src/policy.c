#include "internal.h"

struct Hidden { Hidden *next; Str file; Span span; int unresolved; };
void record_opaque(Doc *d,V *n) {
    Span span=svrf_node_span(n); Str file=svrf_locate(d,span).filename;
    Hidden *h;
    for (h=d->hidden;h;h=h->next) if (equal(h->file,file)) return;
    h=alloc_mem(d,sizeof(*h)); *h=(Hidden){d->hidden,file,span,0}; d->hidden=h;
}
typedef struct Seen { struct Seen *next; Str symbol,file; const char *code; svrf_location path; const char *role; size_t index; } Seen;
typedef struct { Str path,dir,bytes; int state; } Companion;
typedef struct {
    Doc *d;
    Seen **table,**classes;
    size_t cap;
    Companion *files;
    size_t count;
    Str last_file,last_dir;
} Policy;
static uint64_t hash(uint64_t h,Str s) {
    size_t i;
    for (i=0;i<s.size;i++) { h^=(unsigned char)s.data[i]; h*=UINT64_C(1099511628211); }
    return h;
}
static int same_stack(svrf_location a,svrf_location b) {
    size_t i;
    if (a.include_depth!=b.include_depth) return 0;
    for (i=0;i<a.include_depth;i++) if (!equal(a.include_stack[i],b.include_stack[i])) return 0;
    return 1;
}
static Seen *entry(Policy *p,Seen **table,Str sym,svrf_location loc,const char *code,const char *role,int *existed) {
    size_t b=(size_t)hash(hash(UINT64_C(14695981039346656037),sym),loc.filename)&(p->cap-1);
    Seen *s;
    for (s=table[b];s;s=s->next)
        if (equal(s->symbol,sym)&&equal(s->file,loc.filename)&&!strcmp(code,s->code)&&
            (!role|| (s->role && !strcmp(role,s->role)&&same_stack(loc,s->path)))) { *existed=1; return s; }
    s=alloc_mem(p->d,sizeof(*s)); *s=(Seen){table[b],sym,loc.filename,code,loc,role,0}; table[b]=s; *existed=0; return s;
}
static Str directory(Str s) {
    size_t n=s.size; while (n && s.data[n-1]!='/' && s.data[n-1]!='\\') n--;
    return sub(s,0,n);
}
static unsigned fold(unsigned c) { return c>='a' && c<='z' ? c-32 : c; }
static int boundary(unsigned char c) { return !alpha_(c) && !digit_(c) && c!='_'; }
static int hits(Str text,Str symbol) {
    size_t i,j;
    if (!symbol.size || symbol.size>text.size) return 0;
    for (i=0;i<=text.size-symbol.size;i++) {
        if ((i && !boundary((unsigned char)text.data[i-1]))||fold((unsigned char)text.data[i])!=(unsigned char)symbol.data[0]) continue;
        for (j=1;j<symbol.size && fold((unsigned char)text.data[i+j])==(unsigned char)symbol.data[j];j++) {}
        if (j==symbol.size && (i+j==text.size || boundary((unsigned char)text.data[i+j]))) return 1;
    }
    return 0;
}
static int companion(Policy *p,Str sym,svrf_location loc) {
    int existed; size_t i; Seen *stored;
    if (!p->count) return 0;
    /* Included files share sibling evidence, not per-file policy decisions. */
    if (!equal(p->last_file,loc.filename)) {
        p->last_file=loc.filename;
        p->last_dir=directory(normalized_path(p->d,loc.filename));
    }
    loc.filename=p->last_dir;
    stored=entry(p,p->classes,sym,loc,"",NULL,&existed);
    if (existed) return stored->index!=0;
    for (i=0;i<p->count;i++) {
        Companion *f=p->files+i;
        if (f->state<0 || !same_file(p->last_dir,f->dir)) continue;
        if (!f->state) {
            Temp *buf=temp_new(p->d); size_t n; char *data;
            svrf_status rc=read_bytes(f->path.data,&data,&n);
            if (rc==SVRF_NO_MEMORY) longjmp(p->d->failure,rc);
            if (rc!=SVRF_OK) { f->state=-1; temp_drop(p->d,buf); continue; }
            buf->data=data; f->bytes=(Str){data,n}; f->state=1;
        }
        if (hits(f->bytes,sym)) { stored->index=1; return 1; }
    }
    return 0;
}
static int unresolved(const char *code) {
    return !strcmp(code,"semantic.reference.undefined") || !strcmp(code,"semantic.reference.external_candidate") ||
           !strcmp(code,"semantic.reference.companion_candidate") || !strcmp(code,"semantic.reference.scalar_undefined") ||
           !strcmp(code,"semantic.reference.local_scope_only") || !strcmp(code,"semantic.varref.undefined");
}
static int cmp_atom(const void *pa,const void *pb) {
    Str a=svrf_text(*(V *const *)pa),b=svrf_text(*(V *const *)pb); int cmp=memcmp(a.data,b.data,a.size<b.size ? a.size : b.size);
    return cmp ? cmp : a.size<b.size ? -1 : a.size!=b.size;
}
void apply_policy(Doc *d,const svrf_validation_options *opts) {
    Policy p={0}; size_t i,n=0; Hidden *h; int practical=opts->practical&&!d->options.strict;
    Temp *prior=d->temps;
    p.d=d; p.cap=8;
    while (p.cap<d->nd) p.cap=doubled(d,p.cap,sizeof(Seen *));
    if (practical) {
        p.table=alloc_array(d,p.cap,sizeof(*p.table));
        memset(p.table,0,p.cap*sizeof(*p.table));
    }
    if (opts->companion_count && !opts->keep_unclassified) {
        Str root=normalized_path(d,d->filename);
        p.classes=alloc_array(d,p.cap,sizeof(*p.classes)); memset(p.classes,0,p.cap*sizeof(*p.classes));
        p.files=alloc_array(d,opts->companion_count,sizeof(*p.files));
        for (i=0;i<opts->companion_count;i++) {
            Str path=normalized_path(d,lit(opts->companion_paths[i]));
            if (!same_file(path,root) && !is_document(d,path)) p.files[p.count++]=(Companion){path,directory(path),{NULL,0},0};
        }
    }
    d->resolved=list(d);
    for (i=0;i<d->nd;i++) {
        svrf_diagnostic v=d->diag[i]; int existed;
        if (unresolved(v.code)) {
            Str file=v.origin.filename;
            Str sym=practical || p.count ? upper(d,v.symbol) : v.symbol;
            if (!opts->keep_unclassified && !strcmp(v.code,"semantic.reference.undefined") && pathlike(file)) {
                int hit=companion(&p,sym,v.origin);
                v.code=hit ? "semantic.reference.companion_candidate" : "semantic.reference.external_candidate";
                v.message=join(d,join(d,lit("Reference "),v.symbol),lit(hit ? " appears in a sibling input but has no visible definition" :
                                                                           " has no visible definition in the supplied inputs"));
            }
            d->policy.raw_unresolved++;
            if (practical) {
                entry(&p,p.table,sym,v.origin,v.code,NULL,&existed); if (existed) continue;
            }
            d->policy.deduped_unresolved++;
            if (practical && strcmp(v.code,"semantic.reference.local_scope_only") && strcmp(v.code,"semantic.varref.undefined") &&
                manifest_matches(opts->manifest,file,sym)) {
                svrf_location global={0};
                entry(&p,p.table,sym,global,"manifest",NULL,&existed);
                if (!existed) add(d,d->resolved,strv(d,sym));
                d->policy.manifest_resolved++; continue;
            }
            d->policy.remaining_unresolved++;
            for (h=d->hidden;h;h=h->next) if (equal(file,h->file)) h->unresolved=1;
        } else if (practical && v.symbol.size && (!strcmp(v.code,"semantic.reference.conditional")||
                                                 !strcmp(v.code,"semantic.reference.unavailable_branch"))) {
            Seen *s=entry(&p,p.table,upper(d,v.symbol),v.origin,v.code,v.reference_context,&existed);
            if (existed) { d->diag[s->index].occurrences+=v.occurrences; continue; }
            s->index=n;
        }
        d->diag[n++]=v;
    }
    d->nd=n;
    for (h=d->hidden;h;h=h->next) if (h->unresolved)
        diagnostic(d,"validation.encrypted_blocks.possible_hidden_definitions",
            lit("Some unresolved symbols may be defined in an opaque protected block"),SVRF_WARNING,h->span);
    if (svrf_count(d->resolved)>1) {
        List *resolved=(List *)d->resolved; qsort(resolved->items,resolved->n,sizeof(*resolved->items),cmp_atom);
    }
    while (d->temps!=prior) temp_drop(d,d->temps);
}
