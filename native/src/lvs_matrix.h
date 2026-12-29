#ifndef SVRF_LVS_MATRIX_H
#define SVRF_LVS_MATRIX_H

#include "pp_guards.h"

int lvs_matrix_severity(PPIndex *guards,PPPath *const controls[],size_t conflict,PPRegion *region);

#endif
