#ifndef SVRF_INCREMENTAL_H
#define SVRF_INCREMENTAL_H

#include "internal.h"

int incremental_source(const Parser *p);
void incremental_build_profile(Doc *d);
void incremental_release(Doc *d);

/* A nonzero count commits the complete, independently usable tree. Otherwise
   discard the speculative document and validate the original buffer in full. */
size_t validate_rule_edit(Doc *d,const Doc *previous);

#endif
