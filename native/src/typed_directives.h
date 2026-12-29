#ifndef SVRF_TYPED_DIRECTIVES_H
#define SVRF_TYPED_DIRECTIVES_H
#include "pp_guards.h"

typedef enum {
#define FAMILY(name) TF_##name,
#include "typed_families.inc"
#undef FAMILY
    TF_COUNT
} DirectiveId;

typedef struct {
    DirectiveId id;
    int (*head)(const V *n);
    void (*parse)(Parser *p,V *n,int kind,const char *command);
    void (*validate)(Doc *d,V *n,int kind);
} DirectiveFamily;

const DirectiveFamily *typed_directive(const V *n,int *kind);
void finish_typed_directives(Doc *d,V *statements,PPIndex *guards,PPRegion *root,const unsigned char *used);

size_t manual_head_index(const V *keywords);

#define FAMILY(name) \
    int name##_head(const V *n); \
    void parse_##name(Parser *p,V *n,int kind,const char *command); \
    void validate_##name(Doc *d,V *n,int kind);
#include "typed_families.inc"
#undef FAMILY

void validate_layout_place_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx);
void validate_layout_coordinates_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
int perc_voltage_enable_head(const V *n);
V *perc_cd_program(Parser *p,size_t i);
V *dfm_spec_contour_layers(Doc *d,V *n,GridLookup lookup,void *ctx);
void validate_dfm_spec_spacegroup_scalars(Doc *d,V *n,ScalarLookup lookup,GridLookup layer,
                                         void (*visit)(void *,V *),void *ctx);
void validate_dfm_spec_contour_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_dfm_spec_optimizer_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_perc_voltage_limit_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_fill_model_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_slots_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_unshort_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
#define CONFIG_CHECK(family, fn) void fn(Doc *d,V *statements,PPIndex *guards,PPRegion *root);
#include "typed_checks.inc"
#undef CONFIG_CHECK
void check_pex_vias(Doc *d,V *statements,PPIndex *guards,PPRegion *root,OutputNumber number,void *ctx);

void reject_drc_rdb_select_prefix(Parser *p);
void validate_parasitic_variation_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_cell_array_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_reduce_cc_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_xcell_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_lvs_gate_tolerance_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_reduce_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx);
void validate_pex_scale_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_density_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_inductance_freq_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_inductance_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_inductance_nets_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_resistance_parameters_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_coupling_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx);
void validate_pex_fieldsolver_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx);
void validate_pex_netlist_comments_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx);
void validate_perc_waiver_context(Doc *d,V *n,int kind,PPIndex *guards,PPRegion *region,PPPath **seen,
                                  SvrfKnownVariable known,void *ctx);
V *lvs_select_connects_layers(Doc *d,V *n);
V *pex_corner_temperatures(Parser *p);
void validate_pex_temperature_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_ideal_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_mincap_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_reduce_modes_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_reduce_via_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_exception_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_extract_rgate_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_perc_property_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_dfm_assert_scalars(Doc *d,V *n,ScalarLookup lookup,GridLookup layer,void (*visit)(void *,V *),void *ctx,const DatabaseScale *scale);
int dfm_assert_only(V *macro);
unsigned char *validate_dfm_assert_call(Doc *d,V *macro,V *call,ScalarLookup lookup,GridLookup layer,
                                        void (*scalar)(void *,V *),void (*visit)(void *,V *),void *ctx,const DatabaseScale *scale);
V *drc_density_layers(Doc *d,V *n,GridLookup lookup,void *ctx);
V *drc_print_layers(Doc *d,V *n,GridLookup lookup,void *ctx);
void validate_drc_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
enum { LS_CLONE_LAYER=1, LS_CLONE_POLYGON, LS_POLYGON, LS_LAYOUT_POLYGON, LS_TEXT, LS_LAYOUT_TEXT };
V *validate_layout_shape_fields(Doc *d,V *n,int kind,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_lvs_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
int input_flags_path_head(const V *n);
size_t validate_grid_resolution_scalars(Doc *d,V *n,SvrfKnownVariable known,ScalarLookup lookup,
                                        void (*visit)(void *,V *),void *ctx);
void validate_pex_parallel_mos_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_cap_parameters_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_output_report_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_net_summary_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_netlist_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_drc_measure_scale_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_lvs_softchk_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_lvs_split_ratio_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_floating_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
void validate_pex_ticer_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx);
V *pex_ign_capacitance_layers(Doc *d,V *n,void (*list_use)(void *,V *),void *ctx);

#endif
