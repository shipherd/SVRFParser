#ifndef SVRF_BINDING_INDEX_H
#define SVRF_BINDING_INDEX_H
#include "internal.h"

void bindings_begin(Doc *d);
void bindings_finish(Doc *d);
/* Internal handles are one-based so a zero-initialized Def is unindexed. */
size_t bindings_define(Doc *d, Str name, const char *kind, V *declaration, V *scope, int conditional);
void bindings_use(Doc *d, Str name, const char *role, const char *status,
                  V *site, V *owner, const size_t *targets, size_t count, int conditional);

#endif
