#ifndef SVRF_MEASUREMENT_FIELDS_H
#define SVRF_MEASUREMENT_FIELDS_H
#include "internal.h"

int measure_key(const Parser *p,size_t i,const char *const words[]);
V *measure_item(Parser *p,Kind kind,const char *key,V *value,size_t start);
V *measure_value(Parser *p);
V *measure_formula(Parser *p,const Parser *view,size_t i,int allow_empty);
int measure_math_arity(Str name);
size_t measure_atom_end(const Parser *p,size_t i);
size_t measure_scalar_end(const Parser *p,size_t i,int (*reserved)(const Parser *,size_t));
void measure_resume_before_field(Parser *p,int count,const char *const words[]);
void measure_issue(Parser *p,Str message,size_t at_index);
void measure_require(Parser *p,const char *word,const char *prefix);
void measure_window_coords(Parser *p,V *args,const char *const reserved[]);
enum { MEASURE_NUMERIC=1, MEASURE_KEEP_NEXT=2 };
int measure_next_infix(Parser *p,const char *op,const char *label);
int next_field_infix(const Parser *p,const char *const fields[]);
void measure_guard_count(Parser *p,const char *const keys[],const char *label);
int next_layer_infix(const Parser *p);
void named_layers(Parser *p,V *layers,const char *command,const char *const keys[]);
V *measure_arg(Parser *p,const char *const words[],Context ctx,int bp,int flags,const char *op,const char *label);
V *measure_bound(Parser *p,const Parser *view,size_t start,const char *const words[],const char *op,int flags);
void measure_bounds(Parser *p,V *out,const char *const words[],const char *op,int flags);
V *measure_option(Parser *p,const char *kind,V *args,size_t start);
void measure_resume(Parser *p);
void measure_no_extra(Parser *p,const char *op);
void measure_no_extra_field(Parser *p,const char *op);
void reject_bracket_field(Parser *p,Str op);
void measure_interval(Doc *d,V *bounds,const char *code,ScalarLookup lookup,void *ctx);
void measure_count_interval(Doc *d,V *bounds,const char *code,const double *values);
enum { BOUNDS_REAL, BOUNDS_COUNT, BOUNDS_WIDTH, BOUNDS_LITERAL };
void measure_nonnegative_bounds(Doc *d,V *bounds,ScalarLookup lookup,void *ctx,const char *range_code,
                                const char *message,const char *interval_code,int domain);
#endif
