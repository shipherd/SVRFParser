#ifndef SVRF_CONFIGURATION_MACROS_H
#define SVRF_CONFIGURATION_MACROS_H
#include "pp_guards.h"

typedef struct MacroProjection MacroProjection;
typedef struct MacroDef MacroDef;
typedef struct { Str formal,text; V *site; double number; int known; } MacroArg;
typedef struct ConfigCall {
    struct ConfigCall *parent; MacroDef *definition; V *site; size_t serial,n; int function; MacroArg args[];
} ConfigCall;
typedef struct InstanceText InstanceText;
InstanceText *instance_text_new(Doc *d);
int projected_control(V *node);
MacroArg instance_argument(InstanceText *text,V *arg,ConfigCall *outer);
V *instance_statement(InstanceText *text,V *statement,ConfigCall *call,V **invalid,int *local_check);
MacroArg *instance_formal(ConfigCall *call,Str name);
MacroProjection *macro_projection(Doc *d,V *statements);
PPIndex *macro_guards(MacroProjection *p);
typedef void (*InstanceVisit)(Doc *,V *,PPRegion *,int certain,int instance,void *);
void macro_events(MacroProjection *p,InstanceVisit visit,void *ctx);
#endif
