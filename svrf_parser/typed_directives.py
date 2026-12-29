"""Typed statement families shared by parsing, normalization and validation."""

from .configuration_index import ConfigurationIndex
from . import (
    pex_fault_reports, pex_net_summary, pex_netlist_flags, pex_netlist_limits, pex_netlist_pairs, pex_point_report,
    drc_check_order, erc_paths, extraction_modes, layout_input_layers, pex_cap_parameters, pex_parallel_mos,
    grid_resolution, input_flags, input_exclusions, unit_scales, drc_measure_scale, drc_nar_rdb, erc_tvf,
    capacitance, text_print_maximum,
    lvs_hcell_report, lvs_hcells, lvs_softchk, lvs_spice_multiplier, lvs_supplies, lvs_unused_filters,
    pex_bias, pex_emir, pex_fin, pex_port_map, pex_resistance_layers, pex_supplies,
    pex_driver_tags, pex_ideal, pex_marker, pex_probe_file, pex_xact_noxref,
    drc_print, drc_limits, layout_base, layout_coordinates, layout_shapes, layout_property_text,
    lvs_compare_case, lvs_spice_option, lvs_limits, lvs_split_ratio, perc_ldl_pads,
    pex_floating, pex_ticer, pex_unmap, pex_ignore_inductance, pex_via_capacitance,
    dfm_assert, drc_check_text, drc_density, drc_recon, perc_property,
    pex_exception, pex_extract_rgate, pex_ign_capacitance, pex_ign_resistance, pex_mincap, pex_netlist_filter,
    pex_pin_order, pex_reduce_modes, pex_reduce_via, pex_temperature,
    dfm_spec_contour, dfm_spec_optimizer, dfm_spec_spacegroup, layout_property_audit, lvs_cpoint,
    lvs_netlist_property, lvs_summary_report, perc_ldl_reduce, perc_voltage_limit,
    dfm_lefdef_limit, dfm_ys_autostart, drc_rdb_select, parasitic_variation,
    pex_cell_array, pex_cgate, pex_escape, pex_layer_map, pex_reduce_cc, pex_sensitivity, pex_solver_mode, pex_xcell,
    lvs_gate_recognition, lvs_gate_tolerance, lvs_isolate_shorts, lvs_short_equivalent,
    pex_fill_model, pex_filter_unused, pex_net_selectors, pex_output_report, pex_slots, pex_unshort,
    ast, device_layers, dfm_spec_extend, layout_curves, layout_fill_layers, layout_net_list, layout_optics, layout_place,
    layout_preserve_case, lvs_box, lvs_box_ports, lvs_db, lvs_device_selection, lvs_devices,
    lvs_hcell_expansion, lvs_insert_text, lvs_options, lvs_pin_controls, lvs_prefer, lvs_property_map,
    lvs_reduce, lvs_select_connects, lvs_select_devices, lvs_short_controls, lvs_spice_cells, lvs_spice_parameters, perc_current_density,
    perc_groups, perc_waivers, pex_corner, pex_coupling, pex_delimiters, pex_density, pex_extract_bulk,
    pex_fieldsolver, pex_fracture_2d, pex_frequency, pex_inductance_freq, pex_inductance_limits,
    pex_inductance_mode, pex_inductance_nets, pex_inductance_settings, pex_mapping, pex_netlist, pex_netlist_comments,
    pex_netlist_files, pex_reduce, pex_resistance_parameters, pex_scale, pex_vias,
)

# Registry order also controls the order of cross-statement diagnostics in both parsers.
MODULES = (
    pex_fault_reports, pex_net_summary, pex_netlist_flags, pex_netlist_limits, pex_netlist_pairs, pex_point_report,
    drc_check_order, erc_paths, extraction_modes, layout_input_layers, pex_cap_parameters, pex_parallel_mos,
    grid_resolution, input_flags, input_exclusions, unit_scales, drc_measure_scale, drc_nar_rdb, erc_tvf,
    capacitance, text_print_maximum,
    lvs_hcell_report, lvs_hcells, lvs_softchk, lvs_spice_multiplier, lvs_supplies, lvs_unused_filters,
    pex_bias, pex_emir, pex_fin, pex_port_map, pex_resistance_layers, pex_supplies, pex_corner,
    pex_driver_tags, pex_ideal, pex_marker, pex_probe_file, pex_xact_noxref,
    drc_print, drc_limits, layout_base, layout_coordinates, layout_shapes, layout_property_text,
    lvs_compare_case, lvs_limits, lvs_spice_option, lvs_split_ratio, perc_ldl_pads,
    pex_floating, pex_ignore_inductance, pex_unmap, pex_ticer, pex_via_capacitance,
    dfm_assert, drc_check_text, drc_density, drc_recon, perc_property,
    pex_exception, pex_extract_rgate, pex_ign_capacitance, pex_ign_resistance, pex_mincap, pex_netlist_filter,
    pex_pin_order, pex_reduce_modes, pex_reduce_via, pex_temperature,
    dfm_spec_contour, dfm_spec_optimizer, dfm_spec_spacegroup, layout_property_audit, lvs_cpoint,
    lvs_netlist_property, lvs_summary_report, perc_ldl_reduce, perc_voltage_limit,
    pex_output_report, lvs_gate_recognition,
    dfm_lefdef_limit, dfm_ys_autostart, drc_rdb_select, parasitic_variation,
    pex_cell_array, pex_cgate, pex_escape, pex_layer_map, pex_reduce_cc, pex_sensitivity, pex_solver_mode, pex_xcell,
    lvs_gate_tolerance, lvs_isolate_shorts, lvs_short_equivalent,
    pex_fill_model, pex_filter_unused, pex_net_selectors, pex_slots, pex_unshort,
    dfm_spec_extend, layout_fill_layers, layout_net_list, layout_optics, layout_place, layout_preserve_case,
    lvs_box, lvs_db, lvs_device_selection, lvs_hcell_expansion, lvs_insert_text,
    lvs_options, lvs_pin_controls, lvs_prefer, lvs_property_map, lvs_select_connects, lvs_select_devices,
    lvs_spice_cells,
    perc_current_density, perc_groups, perc_waivers,
    pex_delimiters, pex_density, pex_extract_bulk, pex_fracture_2d, pex_frequency,
    pex_inductance_freq, pex_inductance_limits, pex_inductance_mode, pex_inductance_nets, pex_inductance_settings,
    pex_mapping, pex_netlist, pex_reduce, pex_resistance_parameters,
    layout_curves, lvs_box_ports, lvs_short_controls, lvs_spice_parameters,
    pex_coupling, pex_fieldsolver, pex_netlist_comments, pex_netlist_files, pex_scale, pex_vias,
)
FAMILIES = {head: module for module in MODULES for head in module.HEADS}
# These validators need layer kinds recorded from earlier assignments, before
# validation reaches the consuming statement. Other literal lists don't.
LAYER_KIND_HEADS = frozenset({
    lvs_db.CONNECTIVITY, lvs_box_ports.BLACK, lvs_softchk.SOFTCHK, pex_cap_parameters.FRINGE,
    *(head for module in (
        capacitance, dfm_assert, dfm_spec_contour, dfm_spec_spacegroup, drc_density, drc_print,
        parasitic_variation, pex_extract_rgate, pex_fill_model, pex_fracture_2d, pex_ign_capacitance,
        pex_reduce_via, pex_resistance_parameters, pex_slots, pex_supplies,
    ) for head in module.HEADS),
})


def _configuration_checks():
    overrides = {
        layout_curves: layout_curves.check_circles,
        lvs_box_ports: lvs_box_ports.check_lvs_box_ports,
        lvs_short_controls: lvs_short_controls.check_once,
        lvs_spice_parameters: lvs_spice_parameters.check_renames,
        pex_fieldsolver: pex_fieldsolver.check_boundaries,
        pex_netlist_comments: pex_netlist_comments.check_comments,
        pex_scale: pex_scale.check_magnify,
    }
    for module in MODULES:
        if module is layout_net_list:
            # Its validator uses scoped rows accumulated by semantic.py.
            continue
        check = overrides.get(module) or getattr(module, "finish", None)
        if check is not None:
            yield module, check


CONFIGURATION_CHECKS = dict(_configuration_checks())
# These checks read only directives with their own heads. Other checks may
# depend on variables, opaque statements, or the order of unrelated settings.
_HEAD_ONLY = frozenset({drc_measure_scale, drc_check_text, layout_preserve_case})


def finish(validator, statements):
    views = {}
    if isinstance(statements, ConfigurationIndex):
        views = statements.directive_views(_HEAD_ONLY & validator.typed_families)
    for module, check in CONFIGURATION_CHECKS.items():
        if module in validator.typed_families:
            check(validator, views.get(module, statements))


def argument_roles(module, words, node):
    """Separate reference-bearing fields from filenames, selectors and labels."""
    args = node.arguments
    if callable(fields := getattr(module, "fields", None)):
        yield from fields(node)
        return
    for i, arg in enumerate(args):
        role = "literal"
        if (module in (lvs_device_selection, lvs_db) or words == ("LVS", "BOX", "PEEK", "LAYER")
                or words == lvs_box_ports.BLACK):
            role = "layer"
        elif module in (layout_optics, layout_fill_layers):
            if not isinstance(arg, ast.StringLiteral) or "*" not in arg.value:
                role = "layer"
        elif (module is pex_extract_bulk and not isinstance(arg, ast.GeometryOption)
              or module is pex_fracture_2d and (words == pex_fracture_2d.FRACTURE or i == len(args) - 1)
              or words == pex_inductance_settings.EXTRACT
              or words == perc_current_density.CD and i == 0):
            role = "layer"
        elif module in (pex_reduce, layout_place, pex_inductance_nets) and not isinstance(
                arg, (ast.StringLiteral, ast.TraceName, ast.GeometryOption)):
            role = "scalar"
        elif (words == pex_fieldsolver.SPACING or module is pex_inductance_limits
              or module is pex_inductance_freq and i == len(args) - 1):
            role = "scalar"
        elif isinstance(arg, ast.GeometryOption) and (
                module is pex_coupling or words == pex_fieldsolver.BOUNDARY
                or words == pex_netlist_comments.SIMPLE and i == 1):
            for child in arg.arguments:
                yield "scalar", child
            continue
        yield role, arg


_RAW_HEADS = pex_supplies.HEADS | {pex_netlist.NETLIST, pex_output_report.REPORT,
                                  layout_shapes.TEXT, layout_shapes.POLYGON}


def family_for(words, arguments):
    # Legacy subcommands can share a short head but retain raw positional fields.
    if words in _RAW_HEADS and arguments and not isinstance(arguments[0], ast.AstNode):
        return None
    return FAMILIES.get(words)


def typed(words, arguments=()):
    return (family_for(words, arguments) is not None or words in device_layers.HEADS or words in lvs_devices.HEADS
            or lvs_reduce.applies(words))
