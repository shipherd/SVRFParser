#include "result_files.h"
#include <float.h>
#include <math.h>

#define ITEM(a,i) ((V *)svrf_at(a,i))
typedef struct Polygon { struct Polygon *next; size_t n; double *xy; } Polygon;
typedef struct { double base[4]; Polygon *polygons; } Shape;
typedef struct VariantCell { struct VariantCell *next; PolicySpec name; Shape *shape; PPPath *paths; } VariantCell;
struct ArrayCell { ArrayCell *next; Str key; VariantCell *variants; };
typedef struct { size_t n; ArrayCell **slots; } Index;
typedef struct { ResultFiles *files; PolicySpec name; Index index; Shape *shape; Output *output; int cell; } Check;
typedef struct Size { struct Size *next; double w,h; } Size;

static void *table(Doc *d,size_t n,size_t size) {
    void *entries=alloc_array(d,n,size); memset(entries,0,n*size); return entries;
}
static double value(ResultFiles *c,PPRegion *r,V *f) {
    double x; return c->number(c->ctx,r,f,&x) && isfinite(x) ? x : NAN;
}
static int different(const double *a,const double *b,size_t n,int exact) {
    for (size_t i=0;i<n;i++) {
        if (isnan(a[i]) || isnan(b[i])) { if (exact && !(isnan(a[i]) && isnan(b[i]))) return 1; }
        else if (exact ? a[i]!=b[i] : fabs(a[i]-b[i])>8*DBL_EPSILON*fmax(fabs(a[i]),fabs(b[i]))) return 1;
    }
    return 0;
}
static int different_shape(Shape *a,Shape *b,int exact) {
    if (!a || !b) return a!=b;
    if (different(a->base,b->base,4,exact)) return 1;
    Polygon *p=a->polygons,*q=b->polygons;
    for (;p && q;p=p->next,q=q->next) if (p->n!=q->n || different(p->xy,q->xy,p->n,exact)) return 1;
    return p!=q;
}
static ArrayCell **slot(Index index,Str key) {
    ArrayCell **ptr=index.slots+str_hash(key)%index.n;
    while (*ptr && !equal((*ptr)->key,key)) ptr=&(*ptr)->next;
    return ptr;
}
static void insert(ResultFiles *c,Index index,PolicySpec name,Shape *shape,PolicyValue key,PPRegion *r) {
    if (key.kind!=P_STRING || !key.text.size) return;
    ArrayCell **ptr=slot(index,key.text);
    if (!*ptr) { *ptr=alloc_mem(c->d,sizeof(**ptr)); **ptr=(ArrayCell){.key=key.text}; }
    VariantCell **next=&(*ptr)->variants;
    while (*next && (!file_spec_equal((*next)->name,name) || different_shape((*next)->shape,shape,1))) next=&(*next)->next;
    if (!*next) { *next=alloc_mem(c->d,sizeof(**next)); **next=(VariantCell){.name=name,.shape=shape}; }
    pp_remember(c->guards,&(*next)->paths,r);
}
static void remember(ResultFiles *c,Index index,PolicySpec name,Shape *shape,PPRegion *r) {
    insert(c,index,name,shape,name.value,r);
    for (Binding *b=name.facts;b;b=b->next) if (b->end<=name.before) insert(c,index,name,shape,b->value,r);
}
static int matching(void *ctx,PPRegion *q,Global *g,PPRegion **pivot) {
    (void)g; Check *p=ctx; ResultFiles *c=p->files;
    PolicyValue current=file_resolve(c,p->name,q,pivot);
    if (current.kind!=P_STRING || !current.text.size) return 0;
    ArrayCell *cell=*slot(p->index,current.text); PPPath *wrong=NULL;
    for (VariantCell *v=cell ? cell->variants : NULL;v;v=v->next) {
        if (p->shape && !different_shape(p->shape,v->shape,0)) continue;
        PolicyValue old=file_resolve(c,v->name,q,pivot);
        if (old.kind==P_STRING && equal(old.text,current.text)) wrong=file_union(c,wrong,v->paths);
    }
    return pp_coverage(c->guards,wrong,q);
}
static int bad_name(void *ctx,PPRegion *q,Global *g,PPRegion **pivot) {
    (void)g; Check *p=ctx; PolicyValue v=file_resolve(p->files,p->name,q,pivot);
    return v.kind==P_NOT_STRING || (p->cell && v.kind==P_STRING && !v.text.size) ? 2 : 0;
}
static int prefix(void *ctx,PPRegion *q,Global *g,PPRegion **pivot) {
    Check *p=ctx; ResultFiles *c=p->files; Output *sources[2]; PPPath *wrong=NULL;
    file_sources(c,p->output,g,sources);
    PolicyValue a=file_resolve(c,p->name,q,pivot);
    for (int i=0;i<2;i++) if (sources[i]) for (History *h=sources[i]->autoref;h;h=h->next) {
        PolicyValue b=file_resolve(c,h->spec,q,pivot);
        if ((p->name.value.kind==P_MISSING)!=(h->spec.value.kind==P_MISSING) ||
            (a.kind==P_STRING && b.kind==P_STRING && !equal(a.text,b.text))) wrong=file_union(c,wrong,h->paths);
    }
    return file_level_within(c,wrong,q,g);
}
static void note(ResultFiles *c,int level,V *site,const char *code,const char *msg) {
    if (level) result_config_note(c->d,site,code,msg,level==2);
}
static int seen_size(Doc *d,Size **sizes,size_t slots,double a,double b) {
    if (!(a>0 && b>0)) return 0;
    double w=fmin(a,b),h=fmax(a,b);
    uint64_t hash=str_hash((Str){(const char *)&w,sizeof(w)})+str_hash((Str){(const char *)&h,sizeof(h)});
    Size **s=sizes+hash%slots;
    for (Size *x=*s;x;x=x->next) if (x->w==w && x->h==h) return 1;
    Size *x=alloc_mem(d,sizeof(*x)); *x=(Size){*s,w,h}; *s=x; return 0;
}
void file_arrays(ResultFiles *c,V *args,Output *output,Format format,PPRegion *r) {
    size_t count=0; int automatic=0; Doc *d=c->d;
    for (size_t i=1;i<svrf_count(args);i++) {
        Str k=svrf_text(svrf_field(ITEM(args,i),"kind")); count+=equals(k,"AREF"); automatic|=equals(k,"AUTOREF");
    }
    if (!count && !automatic) return;
    if (count && !c->cells) c->cells=table(d,c->slots,sizeof(*c->cells));
    Index local={count,count>1 ? table(d,count,sizeof(*local.slots)) : NULL},global={c->slots,c->cells};
    Size **sizes=count>1 ? table(d,count,sizeof(*sizes)) : NULL;
    Shape *shapes=count ? alloc_array(d,count,sizeof(*shapes)) : NULL;
    PolicySpec *names=count ? alloc_array(d,count,sizeof(*names)) : NULL;
    double layers[2]={0,0}; unsigned nlayer=0; size_t used=0;
    double layer_limit=format==RF_GDS ? 65535.0 : 4294967295.0;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *f=ITEM(args,i); Str k=svrf_text(svrf_field(f,"kind")); int cell=equals(k,"AREF");
        if (!is_node(f,N_GeometryOption) && !is_node(f,N_StringLiteral) && nlayer<2) {
            double x;
            layers[nlayer++]=c->number(c->ctx,r,f,&x)==SCALAR_KNOWN && is_integer(x) && x<=layer_limit ? x : NAN;
        }
        if (!cell && !equals(k,"AUTOREF")) continue;
        V *values=get(f,"arguments"),*site=ITEM(values,0);
        PolicySpec name=site ? file_string_spec(c,site) : (PolicySpec){.value.kind=P_MISSING};
        Check check={.files=c,.name=name,.output=output,.cell=cell};
        if (site && (name.facts || (cell && !name.value.text.size)))
            note(c,file_prove(c,r,0,bad_name,&check),site,"semantic.check_map.array_name","Expected a single string array name or prefix");
        if (!cell) {
            if (!output) continue;
            note(c,file_prove(c,r,1,prefix,&check),site ? site : f,"semantic.check_map.autoref_prefix",
                 "AUTOREFs for one file must specify the same prefix or all omit it");
            History **h=&output->autoref;
            while (*h && !file_spec_equal((*h)->spec,name)) h=&(*h)->next;
            if (!*h) { *h=alloc_mem(d,sizeof(**h)); **h=(History){.spec=name}; }
            pp_remember(c->guards,&(*h)->paths,r); continue;
        }
        double w=value(c,r,ITEM(values,1)),h=value(c,r,ITEM(values,2));
        Shape *shape=&shapes[used]; *shape=(Shape){.base={layers[0],layers[1],w,h}}; names[used]=name;
        Polygon **tail=&shape->polygons;
        for (size_t j=i+1;j<svrf_count(args);j++) {
            V *child=ITEM(args,j); Str option=svrf_text(svrf_field(child,"kind"));
            if (equals(option,"MAXIMUM PITCH")) continue;
            if (!equals(option,"SUBSTITUTE")) break;
            V *points=get(child,"arguments"); size_t n=svrf_count(points);
            *tail=alloc_mem(d,sizeof(**tail)); **tail=(Polygon){.n=n,.xy=alloc_array(d,n,sizeof(double))};
            double *xy=(*tail)->xy; tail=&(*tail)->next;
            for (size_t m=0;m<n;m++) xy[m]=value(c,r,ITEM(points,m));
            if (n==4 && (xy[0]>=xy[2] || xy[1]>=xy[3])) note(c,2,child,"semantic.check_map.substitute_rectangle",
                "Two coordinate pairs must give the lower-left then upper-right corners");
            else if (n>=6 && invalid_substitute_ring(d,xy,n)) note(c,2,child,"semantic.check_map.substitute_polygon",
                "Substitute points must form a simple, orientable polygon");
        }
        if (sizes && seen_size(d,sizes,count,w,h))
            note(c,2,f,"semantic.check_map.aref_dimensions","Two AREFs in one map cannot select the same rectangle size");
        if (used) {
            check.index=local;
            note(c,file_prove(c,r,0,matching,&check),site,"semantic.check_map.aref_name_duplicate","An AREF cell name cannot repeat in one map");
        }
        check.index=global; check.shape=shape;
        note(c,file_prove(c,r,0,matching,&check),site,"semantic.check_map.aref_definition",
             "A reused AREF cell must have matching layer, datatype, dimensions and substitute points");
        if (local.slots) remember(c,local,name,NULL,r);
        used++;
    }
    for (size_t i=0;i<used;i++) remember(c,global,names[i],&shapes[i],r);
}
