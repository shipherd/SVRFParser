#include "pp_guards.h"

typedef struct {
    PPIndex *guards;
    PPPath *geometric,*other;
} FilterContext;

static void collect_system(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    FilterContext *c=ctx;
    (void)d;
    if (!is_node(node,N_Directive) || result_control(node)!=RC_LAYOUT_SYSTEM) return;
    LayoutFormat fmt=layout_system_setting(NULL,node);
    if (fmt==LF_MASK || fmt==LF_OPENACCESS) {
        if (certain) pp_remember(c->guards,&c->geometric,region);
    } else pp_remember(c->guards,&c->other,region);
}

static V *layout_property(V *node) {
    V *args=get(node,"arguments"),*prop=NULL;
    int layout=0,source=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (is_node(arg,N_FilterProperty)) prop=arg;
        else if (is_node(arg,N_GeometryOption)) {
            Str kind=svrf_text(get(arg,"kind"));
            if (equals(kind,"PROPERTY")) prop=(V *)svrf_at(get(arg,"arguments"),0);
            else if (equals(kind,"LAYOUT")) layout=1;
            else if (equals(kind,"SOURCE")) source=1;
        }
    }
    return layout || !source ? prop : NULL;
}

static void check_filter(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    FilterContext *c=ctx;
    if (!certain || !is_node(node,N_Directive) || lvs_device_head(node)!=LVS_FILTER) return;
    V *prop=layout_property(node);
    if (!prop) return;
    int level=pp_coverage_excluding(c->guards,c->geometric,c->other,region);
    if (!level) return;
    V *parameter=get(prop,"parameter"),*bounds=get(prop,"constraints");
    if (parameter) {
        result_config_note(d,parameter,"semantic.lvs_filter.mask_spice",
                           "Geometric layout filters cannot use a SPICE parameter",level==2);
        return; /* String bounds with a parameter are already invalid in every format. */
    }
    for (size_t i=0;i<svrf_count(bounds);i++) {
        V *value=get((V *)svrf_at(bounds,i),"value");
        if (is_node(value,N_StringLiteral)) {
            result_config_note(d,value,"semantic.lvs_filter.mask_string",
                               "Geometric layout filters cannot use string bounds",level==2);
            break;
        }
    }
}

void check_filter_context(Doc *d,V *statements,PPIndex *guards,PPRegion *base) {
    FilterContext c={guards,NULL,NULL};
    pp_visit_configuration(d,statements,guards,base,collect_system,&c);
    if (c.geometric) pp_visit_configuration(d,statements,guards,base,check_filter,&c);
}
