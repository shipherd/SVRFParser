#ifndef SVRF_DEF_VALIDATION_H
#define SVRF_DEF_VALIDATION_H
#include "internal.h"

typedef struct DefCheck DefCheck;
Str rdb_tuple(Doc *d,const Str *parts,size_t n);
void validate_rdb_def(DefCheck *ctx,Doc *d,V *op,V *layers,V *modifiers);
void def_value(DefCheck *ctx,V *value,int scalar);
int def_variable(DefCheck *ctx,Str id);
int def_prior_scalar(void *ctx,V *ref,double *result);
int def_number(Doc *d,V *value,double *out);
V *def_slot(DefCheck *ctx,const char *space,Str key,V *set);
void def_setting(DefCheck *ctx,const char *space,Str key,Str setting,V *where,const char *code,const char *message);
#endif
