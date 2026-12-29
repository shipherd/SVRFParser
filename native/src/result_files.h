#ifndef SVRF_RESULT_FILES_H
#define SVRF_RESULT_FILES_H
#include "pp_guards.h"

typedef enum { RF_DEFAULT, RF_ASCII, RF_GDS, RF_OASIS, RF_UNKNOWN, RF_EITHER } Format;
typedef enum { P_MISSING, P_UNKNOWN, P_ALL, P_COUNT, P_TWO64, P_STRING, P_NOT_STRING } PolicyKind;
typedef struct { PolicyKind kind; uint64_t count; Str text; } PolicyValue;
typedef struct Binding { struct Binding *next; PPRegion *region; size_t end; PolicyValue value; } Binding;
typedef struct Watch { struct Watch *next; Str name; Binding *facts; size_t latest; } Watch;
typedef struct { PolicyValue value; Binding *facts; size_t before; } PolicySpec;
typedef struct History { struct History *next; PolicySpec spec; Format format; PPPath *paths; } History;
typedef struct { unsigned present,known; double values[3]; } Factors;
typedef struct Variant { struct Variant *next; Factors factors; PPPath *paths; } Variant;
typedef struct ArrayCell ArrayCell;
typedef struct Output {
    struct Output *next; Str name; PPPath *globals,*formats[RF_UNKNOWN]; Variant *variants[2]; History *labels[2],*autoref;
} Output;
typedef struct Global { struct Global *next; Output *target; Format format; PPRegion *region; PolicySpec labels[2]; } Global;
typedef struct Selector { struct Selector *next; Output *target; Str name; PPPath *paths; History *limits[2]; } Selector;
struct ResultFiles {
    Doc *d; PPIndex *guards; size_t slots; Output **files,implicit; Selector **selectors;
    Global *configurations; PPPath *declared; OutputNumber number; void *ctx;
    unsigned policies; int arrays; Watch **watches; Binding *defaults[2]; ArrayCell **cells;
};

Format file_effective(Format fmt,Format global);
Selector *file_selector(ResultFiles *c,Output *target,Str name,uint64_t hash,int create);
int file_level_within(ResultFiles *c,PPPath *owners,PPRegion *query,const Global *g);
PPPath *file_union(ResultFiles *c,PPPath *a,PPPath *b);
int file_sources(ResultFiles *c,Output *target,const Global *g,Output *sources[2]);
void file_labels(ResultFiles *c,V *args,PolicySpec labels[2],int unknown);
void file_policies(ResultFiles *c,V *args,Output *target,Str name,uint64_t hash,Format fmt,PPRegion *region);
typedef int (*PolicyEval)(void *ctx,PPRegion *query,Global *world,PPRegion **pivot);
int file_prove(ResultFiles *c,PPRegion *query,int worlds,PolicyEval evaluate,void *ctx);
PolicySpec file_string_spec(ResultFiles *c,V *field);
PolicyValue file_resolve(ResultFiles *c,PolicySpec s,PPRegion *query,PPRegion **pivot);
int file_spec_equal(PolicySpec a,PolicySpec b);
void file_arrays(ResultFiles *c,V *args,Output *target,Format format,PPRegion *region);
int invalid_substitute_ring(Doc *d,const double *xy,size_t n);
#endif
