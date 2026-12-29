#ifndef SVRF_MACRO_NUMBERS_H
#define SVRF_MACRO_NUMBERS_H
#include "pp_guards.h"

typedef struct MacroNumbers MacroNumbers;
typedef struct NumericCall NumericCall;
typedef struct MacroGuard { struct MacroGuard *parent; V *key; int yes; PPRegion *logical; } MacroGuard;
int macro_control_change(const V *v);
MacroNumbers *macro_numbers_new(Doc *d,PPIndex *guards);
NumericCall *macro_numbers_record(MacroNumbers *m,V *node,V *args,V *owner,MacroGuard *path,PPRegion *region,int dependent);
void macro_numbers_target(MacroNumbers *m,NumericCall *call,V *definition,MacroGuard *path,PPRegion *region);
void macro_numbers_external(MacroNumbers *m);
void macro_numbers_enable(MacroNumbers *m,MacroGuard *path,PPRegion *region);
void macro_numbers_finish(MacroNumbers *m,V *statements);
int signed_macro_literal(Doc *d,V *arg);
int distinct_macro_params(V *macro);

/* Direct calls with an unambiguous signature. Actuals remain in caller scope. */
typedef struct {
    Doc *d;
    V *params,*args,*call;
    unsigned char *checked;
} MacroBindings;
typedef void (*MacroInput)(void *ctx,V *actual,size_t index);
MacroBindings macro_bindings(Doc *d,V *macro,V *call);
V *macro_actual(const MacroBindings *b,const V *ref);
V *macro_numeric_argument(Doc *d,V *arg);
V *macro_inputs(MacroBindings *b,V *expr,MacroInput visit,void *ctx);

typedef struct { double x; int status; } MacroValue;
typedef struct MacroScalars {
    MacroBindings inputs;
    ScalarLookup caller;
    void (*visit)(void *,V *);
    int (*read)(struct MacroScalars *,V *,double *);
    void *ctx;
    MacroValue *values,local[8];
} MacroScalars;
int macro_bound_scalar(void *ctx,V *ref,double *x);
V *macro_bound_number(MacroScalars *b,V *expr,double *x);
#endif
