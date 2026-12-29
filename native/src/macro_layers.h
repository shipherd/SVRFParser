#ifndef SVRF_MACRO_LAYERS_H
#define SVRF_MACRO_LAYERS_H
#include "pp_guards.h"

typedef struct LayerPlan LayerPlan;
typedef struct LayerTemplate LayerTemplate;
typedef struct LayerFrame LayerFrame;
typedef struct LayerBinding {
    LayerFrame *local;
    Str name;
    V *site;
    unsigned char *reported;
} LayerBinding;
typedef struct LayerInstance {
    struct LayerInstance *next;
    LayerFrame *frame;
    struct Def *assignment;
    struct Scope *scope;
    PPRegion *region;
} LayerInstance;
typedef struct LayerOutput {
    struct LayerOutput *next;
    struct Def *source;
    V *expression;
    LayerBinding target;
    LayerInstance instance;
} LayerOutput;

LayerTemplate *layer_template(Doc *d,LayerPlan **plan,V *macro,PPRegion *region);
void layer_template_assignment(Doc *d,LayerTemplate *body,V *stmt,struct Def *source,PPRegion *region);
void layer_macro_call(Doc *d,LayerPlan **plan,LayerTemplate *body,V *call,struct Scope *scope,PPRegion *region);
LayerOutput *layer_outputs(Doc *d,LayerPlan *plan,PPIndex *guards);
LayerOutput *layer_projections(LayerPlan *plan);
int layer_assignment_only(LayerPlan *plan,V *call);
struct DerivedName **layer_derivation(LayerBinding key,int device);
LayerBinding layer_binding(LayerFrame *frame,Str name,int quoted);
struct Def **private_layer(Doc *d,LayerBinding key,int create);
#endif
