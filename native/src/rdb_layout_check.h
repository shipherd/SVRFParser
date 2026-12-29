#ifndef SVRF_RDB_LAYOUT_CHECK_H
#define SVRF_RDB_LAYOUT_CHECK_H
#include "def_validation.h"
#include "pp_guards.h"

typedef struct RdbLayouts RdbLayouts;
typedef struct RdbDefaults RdbDefaults;
void rdb_defaults(DefCheck *ctx,Doc *d,RdbDefaults **state,V *args,PPRegion *region);
int rdb_file_state(Doc *d,RdbDefaults *state,int target,PPIndex *guards,PPRegion *query);
void validate_rdb_layout(DefCheck *ctx,Doc *d,RdbLayouts **state,RdbDefaults *settings,V *node,PPIndex *guards,PPRegion *query);
#endif
