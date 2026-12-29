#ifndef SVRF_CONNECTIVITY_H
#define SVRF_CONNECTIVITY_H
#include "pp_guards.h"

struct LayerPlan;
void validate_connectivity(Doc *d,V *body,int closed,PPIndex *guards,int track_inputs,int track_sets,int track_derivations,
                           struct LayerPlan *macros);

typedef struct ConnectLayers ConnectLayers;
/* Collect declarations and orders before inputs; prepare resolves guarded aliases
   and reports orders before the soft network queries its vertices. */
ConnectLayers *connect_layers_new(Doc *d,PPIndex *guards);
void connect_layers_alias(ConnectLayers *s,V *node,PPRegion *r);
void connect_layers_copy(ConnectLayers *s,V *node,PPRegion *r);
void connect_layers_macro_copies(ConnectLayers *s,struct LayerPlan *macros);
void connect_layers_project(ConnectLayers *s);
void connect_layers_order(ConnectLayers *s,V *node,PPRegion *r);
void connect_layers_attach(ConnectLayers *s,V *node,PPRegion *r);
V *connect_layers_input_key(Doc *d,V *layer);
void connect_layers_input(ConnectLayers *s,const V *value,PPRegion *r,int soft,int upper_donor);
size_t connect_layers_prepare(ConnectLayers *s,PPPath *opaque,int closed);
size_t connect_layers_vertex(ConnectLayers *s,const V *value);
int connect_layers_upper(ConnectLayers *s,const V *value,PPRegion *r);
typedef struct PriorityNetwork PriorityNetwork;
PriorityNetwork *priority_new(Doc *d,PPIndex *guards,size_t count);
void priority_alias(PriorityNetwork *s,size_t a,size_t b,PPRegion *owner);
void connect_layers_priorities(ConnectLayers *s,PriorityNetwork *net);
void priority_row(PriorityNetwork *s,ConnectLayers *keys,V *node,PPRegion *owner);
void priority_report(PriorityNetwork *s);

typedef struct { struct SetBinding *binding; struct DerivedName *derivation; unsigned number; } SetSymbol; /* number+1, or 0 for a name */
SetSymbol *connect_layers_set_key(ConnectLayers *s,const V *value,int input);
typedef struct LayerSets LayerSets;
LayerSets *layer_sets_new(Doc *d,PPIndex *guards,ConnectLayers *keys);
void layer_sets_define(LayerSets *s,V *node,PPRegion *r);
void layer_sets_use(LayerSets *s,V *node,PPRegion *r);
void layer_sets_report(LayerSets *s);
int layer_set_status(LayerSets *s,const V *name,PPRegion *region);
typedef struct Derivations Derivations;
Derivations *derivations_new(Doc *d,PPIndex *guards,ConnectLayers *keys,int device);
void derivations_define(Derivations *s,V *node,PPRegion *region);
void derivations_project(Derivations *s,struct LayerPlan *macros);
void derivations_use(Derivations *s,V *node,PPRegion *region);
void derivations_report(Derivations *s,PPPath *enabled,PPPath *outside,PPPath *uncertain,PPPath *unknown,PPPath *opaque,int closed);
#endif
