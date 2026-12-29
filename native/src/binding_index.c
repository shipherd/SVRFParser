#include "binding_index.h"

/* The validator keeps handles, not pointers into these growable arrays.
   Only the final, immutable view is published to callers. */
struct BindingIndex {
    svrf_analysis view;
    Temp *symbols, *references;
    size_t symbol_capacity, reference_capacity;
};

void bindings_begin(Doc *d) {
    struct BindingIndex *b=alloc_mem(d,sizeof(*b));
    *b=(struct BindingIndex){0};
    b->symbols=temp_new(d);
    b->references=temp_new(d);
    d->bindings=b;
}

static void reserve(Doc *d,Temp *storage,size_t *capacity,size_t width) {
    *capacity=*capacity ? doubled(d,*capacity,width) : 64;
    temp_resize(d,storage,*capacity*width);
}

size_t bindings_define(Doc *d,Str name,const char *kind,V *declaration,V *scope,int conditional) {
    struct BindingIndex *b=d->bindings;
    if (b->view.symbol_count==b->symbol_capacity)
        reserve(d,b->symbols,&b->symbol_capacity,sizeof(svrf_symbol));
    svrf_symbol *rows=b->symbols->data;
    rows[b->view.symbol_count++]=(svrf_symbol){name,kind,declaration,scope,conditional};
    return b->view.symbol_count;
}

void bindings_use(Doc *d,Str name,const char *role,const char *status,
                  V *site,V *owner,const size_t *targets,size_t count,int conditional) {
    struct BindingIndex *b=d->bindings;
    if (b->view.reference_count==b->reference_capacity)
        reserve(d,b->references,&b->reference_capacity,sizeof(svrf_reference));
    svrf_reference *rows=b->references->data;
    rows[b->view.reference_count++]=(svrf_reference){name,role,status,site,owner,targets,count,conditional};
}

void bindings_finish(Doc *d) {
    struct BindingIndex *b=d->bindings;
    b->view.symbols=b->symbols->data;
    b->view.references=b->references->data;
    d->analysis=&b->view;
    d->bindings=NULL;
}

const svrf_analysis *svrf_semantics(const Doc *d) {
    return d ? d->analysis : NULL;
}
