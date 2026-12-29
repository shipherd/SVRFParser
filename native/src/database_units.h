#ifndef SVRF_DATABASE_UNITS_H
#define SVRF_DATABASE_UNITS_H
#include "internal.h"

/* Magnitude = digits (ignoring the decimal point) times 10^power.
   The span borrows the source atom and excludes leading and trailing zeros. */
typedef struct { Str digits; int power; } DecimalParts;
DecimalParts decimal_parts(Str raw);
int literal_parts(const V *expr,const V *actual,DecimalParts *out);

#endif
