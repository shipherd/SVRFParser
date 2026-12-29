#ifndef SVRF_TRANSITION_FIELDS_H
#define SVRF_TRANSITION_FIELDS_H
#include "internal.h"

enum { K_NONE,
#define TR(k,s,r,m) K_##k,
#include "transition_fields.inc"
#undef TR
    K_COUNT };
int transition_kind(const V *field);
int transition_layer_at(const V *field,size_t index);
void validate_transition(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *ctx);
#endif
