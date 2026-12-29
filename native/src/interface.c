#include "internal.h"

int svrf_abi_compatible(unsigned version,size_t options_size,size_t validation_size,
                        size_t diagnostic_size,size_t location_size) {
    return version==SVRF_ABI_VERSION && sizeof(svrf_status)==sizeof(int) &&
           sizeof(svrf_severity)==sizeof(int) && sizeof(svrf_type)==sizeof(int) &&
           options_size==sizeof(svrf_options) &&
           validation_size==sizeof(svrf_validation_options) &&
           diagnostic_size==sizeof(svrf_diagnostic) && location_size==sizeof(svrf_location);
}

int svrf_abi_layout(const size_t *layout,size_t count) {
    /* Compare scalar entries, never a caller-defined structure or its padding. */
    static const size_t expected[]={
        SVRF_ABI_VERSION,sizeof(size_t),sizeof(void *),sizeof(int),
        sizeof(svrf_status),sizeof(svrf_type),sizeof(svrf_severity),
        sizeof(svrf_visit),sizeof(svrf_include_reader),

        sizeof(svrf_options),_Alignof(svrf_options),
        offsetof(svrf_options,strict),offsetof(svrf_options,max_nesting),
        sizeof(svrf_validation_options),_Alignof(svrf_validation_options),
        offsetof(svrf_validation_options,parser),offsetof(svrf_validation_options,run_directory),
        offsetof(svrf_validation_options,filename),offsetof(svrf_validation_options,skip_includes),
        offsetof(svrf_validation_options,ignore_commented_includes),offsetof(svrf_validation_options,reader),
        offsetof(svrf_validation_options,reader_context),offsetof(svrf_validation_options,practical),
        offsetof(svrf_validation_options,keep_unclassified),offsetof(svrf_validation_options,manifest),
        offsetof(svrf_validation_options,companion_paths),offsetof(svrf_validation_options,companion_count),
        sizeof(svrf_diagnostic),_Alignof(svrf_diagnostic),
        offsetof(svrf_diagnostic,code),offsetof(svrf_diagnostic,message),
        offsetof(svrf_diagnostic,severity),offsetof(svrf_diagnostic,span),
        offsetof(svrf_diagnostic,origin),offsetof(svrf_diagnostic,symbol),
        offsetof(svrf_diagnostic,reference_context),offsetof(svrf_diagnostic,occurrences),
        sizeof(svrf_location),_Alignof(svrf_location),
        offsetof(svrf_location,filename),offsetof(svrf_location,source),offsetof(svrf_location,span),
        offsetof(svrf_location,include_stack),offsetof(svrf_location,include_depth),
        sizeof(svrf_span),_Alignof(svrf_span),
        offsetof(svrf_span,begin),offsetof(svrf_span,end),
        sizeof(svrf_string),_Alignof(svrf_string),
        offsetof(svrf_string,data),offsetof(svrf_string,size),
        sizeof(svrf_position),_Alignof(svrf_position),
        offsetof(svrf_position,byte),offsetof(svrf_position,offset),
        offsetof(svrf_position,line),offsetof(svrf_position,column),
        sizeof(svrf_nodes),_Alignof(svrf_nodes),
        offsetof(svrf_nodes,items),offsetof(svrf_nodes,size),
        sizeof(svrf_symbol),_Alignof(svrf_symbol),
        offsetof(svrf_symbol,name),offsetof(svrf_symbol,kind),offsetof(svrf_symbol,declaration),
        offsetof(svrf_symbol,scope),offsetof(svrf_symbol,conditional),
        sizeof(svrf_reference),_Alignof(svrf_reference),
        offsetof(svrf_reference,name),offsetof(svrf_reference,role),offsetof(svrf_reference,status),
        offsetof(svrf_reference,site),offsetof(svrf_reference,owner),
        offsetof(svrf_reference,targets),offsetof(svrf_reference,target_count),
        offsetof(svrf_reference,conditional),
        sizeof(svrf_analysis),_Alignof(svrf_analysis),
        offsetof(svrf_analysis,symbols),offsetof(svrf_analysis,symbol_count),
        offsetof(svrf_analysis,references),offsetof(svrf_analysis,reference_count)
    };
    if (!layout || count!=sizeof(expected)/sizeof(*expected)) return 0;
    for (size_t i=0;i<count;i++) if (layout[i]!=expected[i]) return 0;
    return 1;
}

typedef struct {
    const V **items;
    size_t size,capacity;
} Bucket;

struct svrf_index {
    Bucket kinds[N_COUNT];
    svrf_status status;
};

static svrf_visit collect(void *ctx,const V *value) {
    svrf_index *index=ctx;
    Bucket *bucket=&index->kinds[as_node(value)->kind];
    if (bucket->size==bucket->capacity) {
        if (bucket->capacity>SIZE_MAX/sizeof(*bucket->items)/2) {
            index->status=SVRF_NO_MEMORY;
            return SVRF_STOP;
        }
        size_t next=bucket->capacity ? bucket->capacity*2 : 8;
        const V **items=realloc(bucket->items,next*sizeof(*items));
        if (!items) {
            index->status=SVRF_NO_MEMORY;
            return SVRF_STOP;
        }
        bucket->items=items;
        bucket->capacity=next;
    }
    bucket->items[bucket->size++]=value;
    return SVRF_VISIT_CHILDREN;
}

svrf_status svrf_index_create(const Doc *result,svrf_index **out) {
    if (!out) return SVRF_BAD_ARGUMENT;
    *out=NULL;
    if (!result) return SVRF_BAD_ARGUMENT;
    svrf_index *index=calloc(1,sizeof(*index));
    if (!index) return SVRF_NO_MEMORY;
    svrf_status status=svrf_walk(svrf_root(result),collect,index);
    if (status==SVRF_OK) status=index->status;
    if (status!=SVRF_OK) {
        svrf_index_free(index);
        return status;
    }
    *out=index;
    return SVRF_OK;
}

int svrf_index_get(const svrf_index *index,const char *kind,svrf_nodes *out) {
    if (!out) return 0;
    *out=(svrf_nodes){NULL,0};
    if (!index || !kind) return 0;
    for (size_t i=0;i<N_COUNT;i++) {
        if (strcmp(kind_names[i],kind)) continue;
        out->items=index->kinds[i].items;
        out->size=index->kinds[i].size;
        return 1;
    }
    return 0;
}

void svrf_index_free(svrf_index *index) {
    if (!index) return;
    for (size_t i=0;i<N_COUNT;i++) free(index->kinds[i].items);
    free(index);
}
