cmake_minimum_required(VERSION 3.21)
project(svrfparser LANGUAGES C)
set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)
if(MSVC)
    add_compile_options(/W4 /WX)
    add_compile_definitions(_CRT_SECURE_NO_WARNINGS)
elseif(CMAKE_C_COMPILER_ID STREQUAL "GNU")
    add_compile_options(-Wall -Wextra -Wpedantic -Werror
        "$<$<CONFIG:Release,MinSizeRel>:-ffile-prefix-map=${CMAKE_CURRENT_SOURCE_DIR}=.>"
        "$<$<CONFIG:Release,MinSizeRel>:-ffile-prefix-map=${CMAKE_CURRENT_BINARY_DIR}=build>")
endif()
if(CMAKE_C_COMPILER_ID STREQUAL "MSVC")
    # Even optimized COFF objects carry their build paths in CodeView records.
    file(TO_NATIVE_PATH "${CMAKE_CURRENT_BINARY_DIR}" native_build)
    file(TO_NATIVE_PATH "${CMAKE_CURRENT_SOURCE_DIR}" native_source)
    add_compile_options("$<$<CONFIG:Release,MinSizeRel>:/experimental:deterministic>"
                        "$<$<CONFIG:Release,MinSizeRel>:/pathmap:${native_build}=build>"
                        "$<$<CONFIG:Release,MinSizeRel>:/pathmap:${native_source}=.>")
endif()
add_library(svrf_objects OBJECT
    src/interface.c src/conformance.c src/binding_index.c
    src/incremental.c src/dfm_clause_validation.c
    src/api.c src/cell_selection.c src/cursor.c src/density.c src/dfm_voltage.c src/domain.c src/expression.c src/json.c
    src/lexer.c src/model.c src/parser.c src/printer.c src/include.c src/validation.c src/numeric_expression.c src/database_units.c
    src/directives.c src/dictionary.c src/manifest.c src/policy.c src/profile.c src/pattern.c
    src/clause_fields.c src/rdb.c src/rdb_def.c src/rdb_def_check.c src/rdb_layout_check.c
    src/pp_guards.c src/dependency_graph.c src/connectivity.c src/connect_layers.c src/layer_sets.c
    src/derivations.c src/priorities.c src/pex_thickness.c src/pex_control.c src/geometry_measure.c src/transforms.c src/sizing.c src/directional_size.c src/extents.c src/layout_extents.c src/layout_cell_lists.c src/layout_windows.c src/width_selection.c src/neighbor.c src/operation_sites.c src/single_layer_selection.c src/histogram.c
    src/measurement_formula.c src/net_ratio.c src/net_ratio_check.c src/rectangles.c src/rectangle_enclosure.c
    src/edge_selection.c
    src/dfm_partition.c src/dfm_polygon_edits.c src/dfm_shift.c
    src/dfm_lefdef_limit.c src/dfm_ys_autostart.c src/tvf_procedures.c src/drc_rdb_select.c src/parasitic_variation.c
    src/drc_recon.c src/drc_check_text.c src/drc_density.c src/dfm_assert.c src/perc_property.c
    src/pex_extract_rgate.c src/pex_ign_resistance.c src/pex_ign_capacitance.c src/pex_temperature.c src/pex_exception.c
    src/pex_netlist_filter.c src/pex_reduce_modes.c src/pex_reduce_via.c src/pex_mincap.c src/pex_pin_order.c
    src/drc_print.c src/drc_limits.c src/layout_base.c src/layout_coordinates.c src/layout_shapes.c src/layout_property_text.c
    src/lvs_compare_case.c src/lvs_spice_option.c src/lvs_limits.c src/lvs_split_ratio.c src/perc_ldl_pads.c
    src/layer_fields.c src/grid_resolution.c src/input_flags.c src/input_exclusions.c
    src/directive_scalars.c
    src/drc_check_order.c src/erc_paths.c src/extraction_modes.c src/layout_input_layers.c
    src/pex_cap_parameters.c src/pex_parallel_mos.c
    src/pex_fault_reports.c src/pex_net_summary.c src/pex_point_report.c
    src/pex_netlist_flags.c src/pex_netlist_limits.c src/pex_netlist_pairs.c
    src/unit_scales.c src/drc_measure_scale.c src/drc_nar_rdb.c src/erc_tvf.c
    src/lvs_hcell_report.c src/lvs_hcells.c src/lvs_softchk.c src/lvs_spice_multiplier.c
    src/lvs_supplies.c src/lvs_unused_filters.c
    src/pex_floating.c src/pex_ticer.c src/pex_unmap.c src/pex_ignore_inductance.c src/pex_via_capacitance.c
    src/pex_cell_array.c src/pex_cgate.c src/pex_escape.c src/pex_layer_map.c src/pex_reduce_cc.c
    src/pex_sensitivity.c src/pex_solver_mode.c src/pex_xcell.c
    src/dfm_space.c src/dfm_fill.c
    src/trace_property.c src/trace_configuration.c src/configuration_macros.c src/configuration_instance.c
    src/macro_numbers.c
    src/macro_layers.c
    src/critical_area.c src/text_selection.c src/dfm_copy.c
    src/measurement_fields.c src/measurement_table.c src/measurement_check.c src/layer_map.c src/layout_inputs.c src/virtual_connect.c src/pin_reports.c src/protected.c src/dfm_select.c src/conditional_fields.c
    src/dfm_property.c src/property_fields.c src/layout_preservation.c src/result_controls.c src/result_configuration.c src/result_files.c src/map_policies.c
    src/report_warnings.c src/layout_configuration.c src/string_name_variables.c src/layout_edits.c src/text_controls.c
    src/text_print_maximum.c
    src/lvs_reduce.c src/device_layers.c src/lvs_devices.c src/device_types.c src/filter_checks.c
    src/dfm_or.c src/pattern_measure.c src/filter_context.c src/lvs_pin_checks.c
    src/dfm_circle.c src/dfm_classify.c src/dfm_density.c src/dfm_gca.c src/dfm_jogclean.c
    src/dfm_or_edge.c src/dfm_polygons.c src/dfm_segment.c src/dfm_shapes.c src/dfm_stripe.c
    src/dfm_transform.c
    src/dfm_empty.c src/dfm_extend.c src/dfm_filter.c src/dfm_rectangles.c src/dfm_random.c
    src/dfm_geometry.c
    src/pattern_controls.c src/pattern_analyze.c src/pattern_capture.c src/pattern_cluster.c
    src/typed_directives.c src/dfm_spec_extend.c
    src/dfm_spec_contour.c src/dfm_spec_optimizer.c src/dfm_spec_spacegroup.c src/layout_property_audit.c
    src/lvs_cpoint.c src/lvs_netlist_property.c src/lvs_summary_report.c src/perc_ldl_reduce.c src/perc_voltage_limit.c
    src/lvs_gate_recognition.c src/lvs_isolate_shorts.c src/lvs_short_equivalent.c src/lvs_matrix.c
    src/lvs_gate_tolerance.c src/pex_fill_model.c src/pex_filter_unused.c src/pex_net_selectors.c
    src/pex_output_report.c src/pex_slots.c src/pex_unshort.c
    src/layout_curves.c src/layout_net_list.c src/layout_optics.c src/layout_place.c
    src/lvs_box.c src/lvs_box_ports.c src/lvs_db.c src/lvs_device_selection.c src/lvs_options.c
    src/lvs_pin_controls.c src/lvs_prefer.c src/lvs_property_map.c src/lvs_short_controls.c
    src/lvs_spice_cells.c src/lvs_spice_parameters.c src/perc_groups.c src/perc_waivers.c src/perc_pattern.c
    src/drc_tolerance.c
    src/capacitance.c src/pex_corner.c src/pex_coupling.c src/pex_delimiters.c src/pex_fieldsolver.c src/pex_mapping.c
    src/pex_driver_tags.c src/pex_ideal.c src/pex_marker.c src/pex_probe_file.c src/pex_xact_noxref.c
    src/pex_bias.c src/pex_emir.c src/pex_fin.c src/pex_port_map.c src/pex_resistance_layers.c src/pex_supplies.c
    src/pex_netlist.c src/pex_netlist_comments.c src/pex_netlist_files.c src/pex_reduce.c
    src/pex_scale.c src/pex_vias.c
    src/layout_preserve_case.c src/lvs_hcell_expansion.c src/lvs_insert_text.c src/perc_current_density.c
    src/layout_fill_layers.c src/lvs_select_connects.c src/lvs_select_devices.c
    src/pex_density.c src/pex_extract_bulk.c src/pex_fracture_2d.c src/pex_frequency.c
    src/pex_inductance_freq.c src/pex_inductance_limits.c src/pex_inductance_mode.c src/pex_inductance_nets.c
    src/pex_inductance_settings.c src/pex_resistance_parameters.c
    src/via_redundancy.c src/array_region.c src/path_check.c src/dfm_database.c src/dfm_analyze.c src/dfm_pitch.c src/push.c src/offgrid.c src/directional_grid.c
    src/rule_groups.c src/rule_selection.c src/map_arrays.c src/substitute_polygon.c src/dfm_wrap.c src/dfm_read.c src/dfm_size.c src/dfm_edge_geometry.c src/dfm_transition.c src/transition_checks.c)
target_include_directories(svrf_objects PRIVATE include)
add_library(svrfparser STATIC $<TARGET_OBJECTS:svrf_objects>)
target_include_directories(svrfparser PUBLIC include)
if(UNIX AND NOT APPLE)
    target_link_libraries(svrfparser PUBLIC m)
endif()
add_executable(svrfparse cli/main.c)
target_link_libraries(svrfparse PRIVATE svrfparser)
include(GNUInstallDirs)
option(SVRF_SHARED "Build the native runtime for Python and other hosts" ON)
if(SVRF_SHARED)
    set_target_properties(svrf_objects PROPERTIES POSITION_INDEPENDENT_CODE ON)
    if(UNIX AND NOT CYGWIN AND NOT MSYS)
        set_target_properties(svrf_objects PROPERTIES C_VISIBILITY_PRESET hidden)
    endif()
    add_library(svrf_runtime SHARED $<TARGET_OBJECTS:svrf_objects>)
    target_include_directories(svrf_runtime PUBLIC include)
    if(UNIX AND NOT APPLE)
        target_link_libraries(svrf_runtime PRIVATE m)
    endif()
    if(WIN32 OR CYGWIN OR MSYS)
        # Export only public functions, never parser internals.
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS include/svrf.h)
        file(STRINGS include/svrf.h declarations REGEX "^[a-z_ ]+[ *]svrf_[a-z_]+[(]")
        set(exports "EXPORTS\n")
        foreach(line IN LISTS declarations)
            string(REGEX MATCH "svrf_[a-z_]+[(]" symbol "${line}")
            string(REPLACE "(" "" symbol "${symbol}")
            string(APPEND exports "    ${symbol}\n")
        endforeach()
        file(CONFIGURE OUTPUT svrf_runtime.def CONTENT "@exports@" @ONLY)
        target_sources(svrf_runtime PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/svrf_runtime.def")
    endif()
    install(TARGETS svrf_runtime
            LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
            ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
            RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
endif()
install(TARGETS svrfparser svrfparse
        ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES include/svrf.h DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
include(CTest)
if(BUILD_TESTING)
    add_executable(svrftest tests/native.c)
    target_link_libraries(svrftest PRIVATE svrfparser)
    add_test(NAME native COMMAND svrftest)
    add_executable(svrftest_incremental tests/incremental.c)
    target_link_libraries(svrftest_incremental PRIVATE svrfparser)
    add_test(NAME incremental COMMAND svrftest_incremental)
    add_executable(svrftest_interface tests/interface.c)
    target_link_libraries(svrftest_interface PRIVATE svrfparser)
    add_test(NAME interface COMMAND svrftest_interface)
    add_executable(svrftest_lexer tests/lexer.c)
    target_link_libraries(svrftest_lexer PRIVATE svrfparser)
    add_test(NAME lexer COMMAND svrftest_lexer)

    if(SVRF_PYTHON_REFERENCE)
        cmake_path(ABSOLUTE_PATH SVRF_PYTHON_REFERENCE BASE_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
                   NORMALIZE OUTPUT_VARIABLE reference_dir)
        if(NOT EXISTS "${reference_dir}/svrf_parser/__init__.py" OR
           NOT IS_DIRECTORY "${reference_dir}/tests/fixtures")
            message(FATAL_ERROR "SVRF_PYTHON_REFERENCE must contain the Python parser and its public tests.")
        endif()
        find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter)
    else()
        find_package(Python3 3.7 QUIET COMPONENTS Interpreter)
    endif()
    if(Python3_Interpreter_FOUND)
        if(CMAKE_C_COMPILER_ID MATCHES "^(MSVC|GNU)$")
            set(release_check "--release-library=$<$<CONFIG:Release,MinSizeRel>:$<TARGET_FILE:svrfparser>>")
        endif()
        add_test(NAME cli COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/cli.py"
                 $<TARGET_FILE:svrfparse> ${release_check})
        if(SVRF_PYTHON_REFERENCE)
            set(suite_runner "${CMAKE_CURRENT_SOURCE_DIR}/tests/run_suite.py")
            if(SVRF_SHARED AND NOT MSYS AND NOT CYGWIN)
                add_test(NAME frontend COMMAND "${Python3_EXECUTABLE}" -B "${suite_runner}"
                    tests.test_frontend tests.test_frontend_edits tests.test_frontend_workspace
                    tests.test_frontend_batch tests.test_frontend_tree tests.test_frontend_abi
                    tests.test_frontend_ownership tests.test_frontend_semantics tests.test_frontend_expansion)
                set_tests_properties(frontend PROPERTIES WORKING_DIRECTORY "${reference_dir}"
                    ENVIRONMENT "SVRF_LIBRARY=$<TARGET_FILE:svrf_runtime>;SVRF_NATIVE_EXE=$<TARGET_FILE:svrfparse>"
                    SKIP_RETURN_CODE 77)
            endif()
            add_test(NAME reference.tables COMMAND "${Python3_EXECUTABLE}" -B
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_tables.py" "${reference_dir}")
            # Input collection also runs cases gated on the native executable.
            add_test(NAME reference.parity COMMAND "${CMAKE_COMMAND}" -E env
                "SVRF_NATIVE_EXE=$<TARGET_FILE:svrfparse>" "${Python3_EXECUTABLE}" -B
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/reference.py" "${reference_dir}"
                $<TARGET_FILE:svrfparse> --extended --roundtrip --validation)
            add_test(NAME reference.corpus COMMAND "${Python3_EXECUTABLE}" -B
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/corpus_check.py" "${reference_dir}" $<TARGET_FILE:svrfparse>)
            add_test(NAME reference.worked.inventory COMMAND "${Python3_EXECUTABLE}" -B
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/manual_parity.py" "${reference_dir}" $<TARGET_FILE:svrfparse>)
            set_tests_properties(reference.worked.inventory PROPERTIES LABELS "reference;worked-controls"
                SKIP_RETURN_CODE 77)
            function(add_reference_suite suite)
                add_test(NAME "reference.${suite}" COMMAND "${Python3_EXECUTABLE}" -B "${suite_runner}" ${ARGN})
                set(labels reference)
                if(suite MATCHES "^worked[.]")
                    list(APPEND labels worked-controls)
                endif()
                set_tests_properties("reference.${suite}" PROPERTIES WORKING_DIRECTORY "${reference_dir}"
                    ENVIRONMENT "SVRF_NATIVE_EXE=$<TARGET_FILE:svrfparse>" LABELS "${labels}" SKIP_RETURN_CODE 77)
            endfunction()
            add_reference_suite(parser-contracts
                tests.test_dfm_assert_macro_bindings tests.test_depth_roundtrip tests.test_variable_scope
                tests.test_transform_depth tests.test_unknown_recovery
                tests.test_preprocessor_boundaries tests.test_parser_metamorphic tests.test_expression_depth
                tests.test_configuration_index tests.test_boolean_boundaries tests.test_macro_binding_contracts
                tests.test_dfm_clause_validation tests.test_incremental
                tests.test_decimal_contracts tests.test_source_identity tests.test_source_remap
                tests.test_grammar_compiler tests.test_statement_recovery tests.test_tvf_regions
                tests.test_conformance)
            add_reference_suite(measurements
                tests.test_numeric_expressions tests.test_dfm_size tests.test_directional_grid tests.test_reference_size_fields
                tests.test_transforms tests.test_reference_transforms tests.test_layout_extents tests.test_layout_cell_lists
                tests.test_layout_windows tests.test_stamp_direction tests.test_fill_singleton tests.test_net_property_windows
                tests.test_drawn_checks tests.test_dfm_copy tests.test_reference_dfm_copy tests.test_edge_outputs
                tests.test_layout_preservation tests.test_layout_inputs tests.test_path_multiples tests.test_dual_layout
                tests.test_top_cell_names tests.test_source_inputs tests.test_layout_edits tests.test_layout_place
                tests.test_rectangle_enclosure tests.test_external_measure_all tests.test_measure_reserved_layer)
            add_reference_suite(results tests.test_result_controls tests.test_result_routing tests.test_result_policies tests.test_map_arrays tests.test_erc_outputs tests.test_report_controls tests.test_lvs_report_warnings tests.test_pin_reports)
            add_reference_suite(selection tests.test_rule_groups tests.test_rule_selection tests.test_original_layer_declarations tests.test_layer_maps)
            add_reference_suite(precision tests.test_precision_boundaries tests.test_precision_grid_scale)
            add_reference_suite(operand-contracts
                tests.test_topology_arity
                tests.test_scoped_field_checks
                tests.test_required_tails
                tests.test_unit_boundary_values
                tests.test_dimensional_metric_order
                tests.test_boolean_intervals tests.test_dfm_histogram_boundaries
                tests.test_density_convolve_modes tests.test_drc_magnify_range
                tests.test_lvs_gate_tolerance_range tests.test_lvs_netlist_property_boundaries
                tests.test_lvs_prefer_quotes tests.test_perc_current_density_quotes
                tests.test_pex_density_range tests.test_pex_exception_aliases
                tests.test_pex_netlist_simple_mapping tests.test_pex_report_counts
                tests.test_pex_xcell_coordinates)
            add_reference_suite(output-integers
                tests.test_lvs_limits_integer_fields tests.test_result_limits_integer_fields
                tests.test_result_magnification_integer_fields tests.test_semantic_rdb_integer_fields
                tests.test_dfm_spacegroup_integer_fields tests.test_layout_exceptions_integer_fields
                tests.test_dfm_histogram_integer_fields tests.test_rdb_def_integer_fields)
            add_reference_suite(variable-precision
                tests.test_drc_limits_variable_precision tests.test_dfm_geometry_variable_precision
                tests.test_dfm_voltage_variable_precision tests.test_dfm_assert_variable_precision
                tests.test_dfm_fill_variable_precision tests.test_sizing_variable_precision
                tests.test_transition_checks_variable_precision tests.test_measurement_table_variable_precision
                tests.test_offgrid_variable_precision tests.test_lvs_softchk_variable_precision
                tests.test_text_print_maximum_variable_precision tests.test_pex_inductance_limits_variable_precision
                tests.test_pex_slots_variable_precision tests.test_pex_reduce_via_variable_precision
                tests.test_pex_coupling_variable_precision tests.test_layout_inputs_variable_precision
                tests.test_database_units_variable_precision tests.test_operation_counts_variable_precision)
            add_reference_suite(integer-controls
                tests.test_drc_limits_precision tests.test_layout_curves_precision tests.test_input_flags_precision
                tests.test_transition_checks_precision tests.test_layout_property_text_precision tests.test_layout_inputs_precision
                tests.test_layout_shapes_precision tests.test_text_print_maximum_precision tests.test_text_controls_precision
                tests.test_pex_ticer_precision tests.test_pex_inductance_limits_precision tests.test_database_units_precision
                tests.test_sizing_precision tests.test_pex_reduce_via_precision tests.test_pex_slots_precision
                tests.test_report_warnings_precision)
            add_reference_suite(integer-fields
                tests.test_geometry_integer_precision tests.test_transforms_precision tests.test_measurement_table_precision
                tests.test_dfm_analyze_precision tests.test_dfm_assert_precision tests.test_dfm_fill_precision
                tests.test_dfm_geometry_precision tests.test_dfm_rectangles_precision tests.test_dfm_size_precision
                tests.test_dfm_voltage_precision tests.test_via_redundancy_precision tests.test_net_ratio_precision
                tests.test_lvs_short_controls_precision tests.test_lvs_softchk_precision tests.test_lvs_hcell_report_precision
                tests.test_pex_fill_model_precision tests.test_perc_voltage_limit_precision)
            add_reference_suite(window-coordinates tests.test_layout_coordinates tests.test_place_boundaries)
            add_reference_suite(source-boundaries tests.test_include_syntax tests.test_include_boundaries tests.test_tvf_include_boundaries
                tests.test_filename_termination tests.test_endcrypt_bounds tests.test_property_block_recovery tests.test_tvf_split
                tests.test_tvf_procedures tests.test_segmenter tests.test_incomplete_brackets tests.test_assignment_operand)
            add_reference_suite(guarded-controls tests.test_setting_correlations tests.test_box_port_boundaries tests.test_box_pin_case
                tests.test_matrix_severity tests.test_compare_case_paths tests.test_disconnect_boundaries
                tests.test_lefdef_count_boundaries tests.test_net_selector_boundaries)
            add_reference_suite(worked.precision tests.test_reference_precision_settings)
            add_reference_suite(single-settings tests.test_single_settings tests.test_layout_prec_print
                tests.test_pex_delimiters tests.test_dfm_polygons)
            add_reference_suite(netlist-output tests.test_pex_fault_reports tests.test_pex_net_summary
                tests.test_pex_point_report tests.test_pex_netlist_flags tests.test_pex_netlist_limits
                tests.test_pex_netlist_pairs tests.test_pex_output_report tests.test_typed_directives)
            add_reference_suite(extraction-inputs tests.test_drc_check_order tests.test_erc_paths
                tests.test_extraction_modes tests.test_layout_input_layers tests.test_pex_cap_parameters
                tests.test_pex_parallel_mos tests.test_pex_output_report tests.test_drc_measure_scale
                tests.test_layout_preservation tests.test_reference_pex_inductance.PexContinuations)
            add_reference_suite(input-settings tests.test_grid_resolution tests.test_input_flags
                tests.test_input_exclusions tests.test_unit_scales tests.test_drc_measure_scale
                tests.test_drc_nar_rdb tests.test_erc_tvf)
            add_reference_suite(virtual tests.test_virtual_connect)
            add_reference_suite(trace tests.test_trace_property tests.test_trace_configuration tests.test_configuration_macros
                tests.test_device_programs tests.test_control_effects tests.test_control_convergence
                tests.test_control_literals)
            add_reference_suite(macro-numbers tests.test_macro_numbers tests.test_macro_continuations)
            add_reference_suite(density tests.test_density tests.test_density_macros tests.test_litho)
            add_reference_suite(dfm tests.test_dfm_space_fill)
            add_reference_suite(text tests.test_text_controls tests.test_text_print_maximum)
            add_reference_suite(reduction tests.test_lvs_reduce)
            add_reference_suite(device-layers tests.test_device_layers)
            add_reference_suite(lvs-devices tests.test_device_types tests.test_device_layer_sites tests.test_lvs_filter tests.test_lvs_consistency
                tests.test_lvs_pin_recovery tests.test_lvs_boundaries tests.test_filter_context tests.test_lvs_pin_checks)
            add_reference_suite(dfm-or tests.test_dfm_or)
            add_reference_suite(dfm-contracts
                tests.test_dfm_assert_contracts tests.test_dfm_copy_contracts tests.test_dfm_or_edge_contracts
                tests.test_dfm_partition_contracts tests.test_dfm_pitch_contracts tests.test_dfm_read_contracts
                tests.test_dfm_rectangles_contracts tests.test_dfm_segment_contracts tests.test_dfm_select_contracts
                tests.test_dfm_shift_contracts tests.test_dfm_size_contracts tests.test_dfm_transform_contracts
                tests.test_dfm_cluster_operand tests.test_dfm_segment_print tests.test_qualified_roundtrip)
            add_reference_suite(macro-layers tests.test_macro_export_scope tests.test_macro_layer_cycles
                tests.test_macro_extraction)
            add_reference_suite(dfm-geometry tests.test_dfm_circle tests.test_dfm_classify tests.test_dfm_density
                tests.test_dfm_gca tests.test_dfm_geometry tests.test_dfm_head_boundaries
                tests.test_dfm_jogclean tests.test_dfm_or_edge tests.test_dfm_polygons
                tests.test_dfm_segment tests.test_dfm_shapes tests.test_dfm_spec_extend
                tests.test_dfm_stripe tests.test_dfm_transform tests.test_layout_net_list tests.test_rdb_layout)
            add_reference_suite(pattern-measure tests.test_pattern_measure)
            add_reference_suite(lvs-controls tests.test_lvs_box tests.test_lvs_db tests.test_lvs_options
                tests.test_lvs_hcell_report tests.test_lvs_hcells tests.test_lvs_softchk
                tests.test_lvs_spice_multiplier tests.test_lvs_supplies tests.test_lvs_unused_filters
                tests.test_lvs_pin_controls tests.test_lvs_prefer tests.test_lvs_property_map)

            # Keep synthetic cases in mixed modules independent of the worked-controls label.
            add_reference_suite(include tests.test_reference_include.IncludeResolution tests.test_include_path_errors)
            add_reference_suite(edge-area tests.test_edge_arity tests.test_reference_edge_ops.EdgeOperationForms
                tests.test_reference_area_accumulate.NaracLabelTests)
            add_reference_suite(dfm-operations tests.test_dfm_empty tests.test_dfm_extend
                tests.test_dfm_extend_specs tests.test_dfm_filter tests.test_dfm_rectangles tests.test_dfm_random
                tests.test_reference_dfm_mat.MatGrammar tests.test_reference_dfm_mat.OptimizeGrammar)
            add_reference_suite(pattern-controls tests.test_reference_pattern_controls.PatternControlSyntax
                tests.test_pattern_analyze tests.test_pattern_capture tests.test_pattern_cluster)
            add_reference_suite(perc tests.test_reference_perc_load.PercLoadBoundaries)
            add_reference_suite(spice-boundaries
                tests.test_lvs_spice_cells_boundaries tests.test_lvs_spice_parameters_boundaries
                tests.test_lvs_spice_multiplier_boundaries
                tests.test_spice_closed_heads tests.test_incomplete_heads tests.test_spice_guarded_names
                tests.test_spice_cell_edges
                tests.test_spice_parameter_edges tests.test_spice_option_edges tests.test_spice_insert_edges
                tests.test_spice_multiplier_edges tests.test_prefer_edges tests.test_report_option_edges)
            add_reference_suite(pattern-paths tests.test_perc_pattern_paths tests.test_ldl_reduce_edges)
            add_reference_suite(lefdef-heads tests.test_lefdef_heads)
            add_reference_suite(tolerance-edges tests.test_tolerance_edges)
            add_reference_suite(command-prefixes tests.test_drc_incomplete tests.test_input_incomplete
                tests.test_prefix_boundaries tests.test_prefix_operation_edges)
            add_reference_suite(source-policy tests.test_validation_routing tests.test_directive_operation_edges
                tests.test_manifest_symbol_case)
            add_reference_suite(layer-roles tests.test_connect_layer_roles tests.test_layer_set_names
                tests.test_derivation_paths tests.test_layer_resolution_edges tests.test_device_layer_roles
                tests.test_assignment_cycles)
            add_reference_suite(perc-selections tests.test_perc_load_selection tests.test_perc_pattern_boundaries
                tests.test_perc_ldl_pads_boundaries tests.test_perc_voltage_limit_boundaries
                tests.test_perc_property_boundaries tests.test_perc_waivers_boundaries)
            add_reference_suite(cell-boundaries tests.test_layout_cell_lists_boundaries tests.test_lvs_hcells_boundaries
                tests.test_lvs_box_boundaries tests.test_lvs_box_ports_boundaries
                tests.test_pex_xcell_boundaries tests.test_pex_cell_array_boundaries)
            add_reference_suite(group-selectors tests.test_rule_group_edges tests.test_rule_selector_edges
                tests.test_perc_group_edges tests.test_device_selection_edges)
            add_reference_suite(net-selectors tests.test_pex_layer_selector_edges tests.test_pex_net_selector_edges
                tests.test_layout_net_edges tests.test_lvs_supply_edges tests.test_lvs_short_edges)
            add_reference_suite(lvs-option-edges tests.test_case_choice_edges tests.test_black_box_edges tests.test_exclude_cell_edges
                tests.test_hcell_option_edges tests.test_lvs_option_edges tests.test_prefer_net_edges)
            add_reference_suite(geometry-edges tests.test_database_unit_edges tests.test_place_cell_edges tests.test_polygon_field_edges
                tests.test_port_postfix_edges tests.test_touch_edge_boundaries)
            add_reference_suite(ratio-edges tests.test_disconnect_adjacent tests.test_accumulate_edges)
            add_reference_suite(pex-accuracy
                tests.test_pex_coupling_accuracy tests.test_pex_emir_accuracy
                tests.test_pex_exception_accuracy tests.test_pex_inductance_mode_accuracy
                tests.test_pex_net_selectors_accuracy tests.test_pex_netlist_accuracy
                tests.test_pex_netlist_comments_accuracy tests.test_pex_netlist_files_accuracy
                tests.test_pex_netlist_filter_accuracy tests.test_pex_netlist_limits_accuracy
                tests.test_pex_netlist_pairs_accuracy tests.test_pex_point_report_accuracy
                tests.test_pex_probe_file_accuracy tests.test_pex_resistance_parameters_accuracy
                tests.test_pex_solver_mode_accuracy tests.test_pex_xact_noxref_accuracy)
            add_reference_suite(pex-output-edges tests.test_delimiter_field_edges tests.test_position_file_edges
                tests.test_pex_limit_edges)
            add_reference_suite(topic-contracts tests.test_reference_topic_contracts)
            add_reference_suite(operand-edges tests.test_boolean_operand_edges tests.test_numeric_name_edges
                tests.test_unknown_recovery tests.test_dfm_edge_recovery)
            add_reference_suite(layer-fields tests.test_layout_curve_edges tests.test_window_recovery
                tests.test_layer_map_recovery tests.test_polygon_layer_roles)
            add_reference_suite(connection-fields tests.test_erc_path_edges tests.test_connect_names
                tests.test_virtual_connect_edges tests.test_select_connects_edges tests.test_trace_property_edges)
            add_reference_suite(pex-mode-edges tests.test_pin_order_edges tests.test_pex_netlist_boundaries
                tests.test_pex_marker_boundaries tests.test_pex_sensitivity_boundaries tests.test_pex_control_boundaries)
            add_reference_suite(pex-layer-edges tests.test_pex_cap_boundaries tests.test_pex_layer_map_edges
                tests.test_pex_port_edges tests.test_pex_xcell_wildcards)
            add_reference_suite(text-mask-edges tests.test_text_control_boundaries tests.test_text_selection_edges
                tests.test_svdb_edges tests.test_mask_format_edges)
            add_reference_suite(drc-selector-edges tests.test_drc_recon_edges tests.test_drc_order_edges
                tests.test_drc_print_edges tests.test_drc_limit_edges)
            add_reference_suite(drc-output-edges tests.test_check_text_edges tests.test_nar_rdb_edges
                tests.test_rdb_select_edges)
            add_reference_suite(input-edges tests.test_layout_base_edges tests.test_input_layer_edges
                tests.test_property_text_edges tests.test_property_audit_edges)
            add_reference_suite(pex tests.test_reference_pex_inductance.PexContinuations
                tests.test_reference_pex_netlist.PexNetlistFields
                tests.test_reference_pex_mapfile.PexMapfileAndModeContracts
                tests.test_reference_resistance.ResistanceBoundaryTests tests.test_resistance_fields)

            add_reference_suite(directive-fields
                tests.test_layout_curves tests.test_layout_optics tests.test_lvs_box_ports
                tests.test_lvs_device_selection tests.test_lvs_short_controls tests.test_lvs_spice_cells
                tests.test_lvs_spice_parameters tests.test_perc_groups tests.test_perc_waivers
                tests.test_typed_directives)
            add_reference_suite(pex-fields
                tests.test_pex_bias tests.test_pex_emir tests.test_pex_fin tests.test_pex_port_map
                tests.test_pex_resistance_layers tests.test_pex_supplies
                tests.test_capacitance
                tests.test_pex_process_corners tests.test_pex_marker tests.test_pex_ideal tests.test_pex_probe_file
                tests.test_pex_driver_tags tests.test_pex_xact_noxref tests.test_pex_replace
                tests.test_pex_corner tests.test_pex_coupling tests.test_pex_delimiters
                tests.test_pex_fieldsolver tests.test_pex_netlist_comments tests.test_pex_netlist_files
                tests.test_pex_reduce tests.test_pex_scale tests.test_pex_vias)

            add_reference_suite(selectors
                tests.test_layout_fill_layers tests.test_layout_preserve_case tests.test_lvs_hcell_expansion
                tests.test_lvs_insert_text tests.test_lvs_select_connects tests.test_lvs_select_devices
                tests.test_perc_current_density tests.test_quoted_directives)
            add_reference_suite(pex-parameters
                tests.test_pex_density tests.test_pex_extract_bulk tests.test_pex_fracture_2d
                tests.test_pex_frequency tests.test_pex_inductance_freq tests.test_pex_inductance_limits
                tests.test_pex_inductance_mode tests.test_pex_inductance_nets tests.test_pex_inductance_settings
                tests.test_pex_resistance_parameters)

            add_reference_suite(extraction-controls
                tests.test_pex_xact_lefdef tests.test_pex_extract_exclude tests.test_pex_output_report
                tests.test_pex_fill_model tests.test_pex_unshort tests.test_pex_slots tests.test_pex_filter_unused)
            add_reference_suite(dfm-specifications
                tests.test_dfm_fill_windows tests.test_dfm_optimize_spec
                tests.test_dfm_spec_contour tests.test_dfm_spec_spacegroup tests.test_dfm_spec_optimizer
                tests.test_layout_property_audit)
            add_reference_suite(comparison-controls
                tests.test_lvs_gate_recognition tests.test_lvs_isolate_shorts tests.test_lvs_short_equivalent
                tests.test_lvs_layout_output tests.test_lvs_netlist_property tests.test_lvs_cpoint
                tests.test_lvs_gate_tolerance tests.test_lvs_summary_report tests.test_perc_ldl_reduce
                tests.test_perc_voltage_limit)
            add_reference_suite(geometry-contracts
                tests.test_dfm_polygon_edits tests.test_dfm_partition tests.test_dfm_shift
                tests.test_dfm_ys_autostart tests.test_dfm_lefdef_limit
                tests.test_parasitic_variation tests.test_pex_xcell)
            add_reference_suite(check-settings
                tests.test_drc_recon tests.test_drc_check_text tests.test_drc_density tests.test_drc_factors
                tests.test_dfm_assert tests.test_perc_property)
            add_reference_suite(extraction-models
                tests.test_pex_extract_rgate tests.test_pex_ign_resistance tests.test_pex_ign_capacitance
                tests.test_pex_temperature tests.test_pex_exception)
            add_reference_suite(netlist-reduction
                tests.test_pex_netlist_filter tests.test_pex_reduce_modes tests.test_pex_reduce_via
                tests.test_pex_mincap tests.test_pex_pin_order)
            add_reference_suite(layout-checks
                tests.test_drc_print tests.test_drc_limits tests.test_layout_base
                tests.test_layout_clone tests.test_layout_shapes tests.test_layout_property_text)
            add_reference_suite(comparison-settings
                tests.test_lvs_compare_case tests.test_lvs_spice_option tests.test_lvs_limits
                tests.test_lvs_split_ratio tests.test_perc_ldl_pads)
            add_reference_suite(parasitic-settings
                tests.test_pex_floating tests.test_pex_ticer tests.test_pex_unmap
                tests.test_pex_ignore_inductance tests.test_pex_via_capacitance)
            add_reference_suite(extraction-contracts
                tests.test_pex_cgate tests.test_pex_layer_map tests.test_pex_reduce_cc tests.test_pex_solver_mode
                tests.test_pex_cell_array tests.test_pex_sensitivity tests.test_drc_rdb_select tests.test_pex_escape)

            set(worked_controls tests.test_reference_run_controls.ReferenceRunControls)
            add_reference_suite(worked.source ${worked_controls}.test_source_database_fields)
            add_reference_suite(worked.layout ${worked_controls}.test_layout_rename_uses_each_input_path tests.test_reference_layout_edits)
            add_reference_suite(worked.supply ${worked_controls}.test_lvs_supply_names_and_abort_switches)
            add_reference_suite(worked.virtual tests.test_reference_virtual_connect)
            add_reference_suite(worked.trace tests.test_reference_trace tests.test_reference_device)
            add_reference_suite(worked.macro-numbers tests.test_reference_macro_numbers)
            add_reference_suite(worked.density tests.test_reference_density)
            add_reference_suite(worked.enclosure tests.test_reference_rectangle_enclosure)
            add_reference_suite(worked.dfm tests.test_reference_dfm_space_fill)
            add_reference_suite(worked.text tests.test_reference_text_controls tests.test_reference_text_print_maximum)
            add_reference_suite(worked.reduction tests.test_reference_lvs_reduce)
            add_reference_suite(worked.device-layers tests.test_reference_device_layers)
            add_reference_suite(worked.lvs-devices tests.test_reference_lvs_devices tests.test_reference_lvs_device_contexts)
            add_reference_suite(worked.dfm-or tests.test_reference_dfm_or)
            add_reference_suite(worked.dfm-geometry tests.test_reference_dfm_circle tests.test_reference_dfm_classify tests.test_reference_dfm_density
                tests.test_reference_dfm_jogclean tests.test_reference_dfm_or_edge tests.test_reference_dfm_polygons
                tests.test_reference_dfm_random tests.test_reference_dfm_segment tests.test_reference_dfm_spec_extend
                tests.test_reference_dfm_stripe tests.test_reference_dfm_transform tests.test_reference_layout_net_list
                tests.test_reference_rdb_def tests.test_reference_rdb_binary_scope)
            add_reference_suite(worked.pattern-measure tests.test_reference_pattern_measure)
            add_reference_suite(worked.language tests.test_reference_language_controls
                tests.test_reference_include.ReferenceInclude)
            add_reference_suite(worked.layout-inputs tests.test_reference_layout_paths tests.test_reference_text_shapes)
            add_reference_suite(worked.input-settings tests.test_reference_input_flags
                tests.test_reference_input_exclusions tests.test_reference_unit_scales
                tests.test_reference_drc_measure_scale tests.test_reference_drc_nar_rdb tests.test_reference_erc_tvf
                tests.test_reference_size_fields)
            add_reference_suite(worked.netlist-output tests.test_reference_pex_fault_reports
                tests.test_reference_pex_net_summary tests.test_reference_pex_point_report
                tests.test_reference_pex_netlist_flags tests.test_reference_pex_netlist_limits
                tests.test_reference_pex_netlist_pairs)
            add_reference_suite(worked.setup tests.test_reference_setup_connect tests.test_reference_setup_controls
                tests.test_reference_setup_copy tests.test_reference_setup_size)
            add_reference_suite(worked.extraction-inputs tests.test_reference_drc_check_order
                tests.test_reference_extraction_modes tests.test_reference_layout_input_layers
                tests.test_reference_pex_cap_parameters tests.test_reference_pex_parallel_mos)
            add_reference_suite(worked.drc tests.test_reference_drc_controls)
            add_reference_suite(worked.connectivity tests.test_reference_connectivity_controls tests.test_reference_erc_paths)
            add_reference_suite(worked.edge-area tests.test_reference_edge_ops.ReferenceEdgeOperations
                tests.test_reference_area_accumulate.ReferenceAreaAccumulate)
            add_reference_suite(worked.dfm-operations tests.test_reference_dfm_function tests.test_reference_dfm_geometry
                tests.test_reference_dfm_mat.ReferenceDfmMat)
            add_reference_suite(worked.pattern-controls tests.test_reference_pattern_controls.ReferencePatternControls)
            add_reference_suite(worked.lvs-controls tests.test_reference_lvs_db tests.test_reference_lvs_options
                tests.test_reference_lvs_hcell_report tests.test_reference_lvs_hcells tests.test_reference_lvs_softchk
                tests.test_reference_lvs_spice_multiplier tests.test_reference_lvs_supplies tests.test_reference_lvs_unused_filters
                tests.test_reference_lvs_pin_controls tests.test_reference_lvs_prefer
                tests.test_reference_lvs_property_map tests.test_reference_lvs_spice)
            add_reference_suite(worked.perc tests.test_reference_perc_load.ReferencePercLoad)
            add_reference_suite(worked.pex tests.test_reference_pex_inductance.ReferencePexInductance
                tests.test_reference_pex_mapfile.ReferencePexMapfile tests.test_reference_pex_netlist.ReferencePexNetlist
                tests.test_reference_pex_reports tests.test_reference_resistance.ResistanceReferenceTests)
            add_reference_suite(worked.directive-fields
                tests.test_reference_layout_curves tests.test_reference_layout_optics tests.test_reference_lvs_box_ports
                tests.test_reference_lvs_device_selection tests.test_reference_lvs_short_controls tests.test_reference_lvs_spice_cells
                tests.test_reference_lvs_spice_parameters tests.test_reference_perc_groups tests.test_reference_perc_waivers
                tests.test_reference_closed_contexts)
            add_reference_suite(worked.pex-fields
                tests.test_reference_pex_bias tests.test_reference_pex_emir tests.test_reference_pex_fin
                tests.test_reference_pex_port_map tests.test_reference_pex_resistance_layers tests.test_reference_pex_supplies
                tests.test_reference_capacitance
                tests.test_reference_pex_process_corners tests.test_reference_pex_marker
                tests.test_reference_pex_ideal tests.test_reference_pex_probe_file
                tests.test_reference_pex_driver_tags tests.test_reference_pex_xact_noxref tests.test_reference_pex_replace
                tests.test_reference_pex_corner tests.test_reference_pex_coupling tests.test_reference_pex_delimiters
                tests.test_reference_pex_fieldsolver tests.test_reference_pex_netlist_comments tests.test_reference_pex_netlist_files
                tests.test_reference_pex_reduce tests.test_reference_pex_scale tests.test_reference_pex_vias)

            add_reference_suite(worked.selectors
                tests.test_reference_layout_fill_layers tests.test_reference_layout_preserve_case tests.test_reference_lvs_hcell_expansion
                tests.test_reference_lvs_insert_text tests.test_reference_lvs_select_connects tests.test_reference_lvs_select_devices
                tests.test_reference_perc_current_density tests.test_reference_quoted_directives)
            add_reference_suite(worked.pex-parameters
                tests.test_reference_pex_density tests.test_reference_pex_extract_bulk tests.test_reference_pex_fracture_2d
                tests.test_reference_pex_frequency tests.test_reference_pex_inductance_freq tests.test_reference_pex_inductance_limits
                tests.test_reference_pex_inductance_mode tests.test_reference_pex_inductance_nets tests.test_reference_pex_inductance_settings
                tests.test_reference_pex_resistance_parameters)

            add_reference_suite(worked.extraction-controls
                tests.test_reference_pex_xact_lefdef tests.test_reference_pex_extract_exclude
                tests.test_reference_pex_output_report tests.test_reference_pex_fill_model
                tests.test_reference_pex_unshort tests.test_reference_pex_slots tests.test_reference_pex_filter_unused)
            add_reference_suite(worked.dfm-specifications
                tests.test_reference_dfm_spec_contour tests.test_reference_dfm_spec_spacegroup
                tests.test_reference_dfm_spec_optimizer tests.test_reference_layout_property_audit)
            add_reference_suite(worked.comparison-controls
                tests.test_reference_lvs_gate_recognition tests.test_reference_lvs_isolate_shorts
                tests.test_reference_lvs_short_equivalent
                tests.test_reference_lvs_layout_output tests.test_reference_lvs_netlist_property
                tests.test_reference_lvs_cpoint tests.test_reference_lvs_gate_tolerance
                tests.test_reference_lvs_summary_report tests.test_reference_perc_ldl_reduce
                tests.test_reference_perc_voltage_limit tests.test_reference_lvs_verified_forms)
            add_reference_suite(worked.geometry-contracts
                tests.test_reference_dfm_ys_autostart tests.test_reference_dfm_lefdef_limit
                tests.test_reference_parasitic_variation tests.test_reference_pex_xcell)
            add_reference_suite(worked.check-settings
                tests.test_reference_drc_recon tests.test_reference_drc_check_text tests.test_reference_drc_density
                tests.test_reference_dfm_assert tests.test_reference_perc_property)
            add_reference_suite(worked.extraction-models
                tests.test_reference_pex_extract_rgate tests.test_reference_pex_ign_resistance tests.test_reference_pex_ign_capacitance
                tests.test_reference_pex_temperature tests.test_reference_pex_exception)
            add_reference_suite(worked.netlist-reduction
                tests.test_reference_pex_netlist_filter tests.test_reference_pex_reduce_modes tests.test_reference_pex_reduce_via
                tests.test_reference_pex_mincap tests.test_reference_pex_pin_order)
            add_reference_suite(worked.layout-checks
                tests.test_reference_drc_print tests.test_reference_drc_limits tests.test_reference_layout_base
                tests.test_reference_layout_clone tests.test_reference_layout_property_text)
            add_reference_suite(worked.comparison-settings
                tests.test_reference_lvs_compare_case tests.test_reference_lvs_spice_option tests.test_reference_lvs_limits
                tests.test_reference_lvs_split_ratio tests.test_reference_perc_ldl_pads)
            add_reference_suite(worked.parasitic-settings
                tests.test_reference_pex_floating tests.test_reference_pex_ticer tests.test_reference_pex_unmap
                tests.test_reference_pex_ignore_inductance tests.test_reference_pex_via_capacitance)
            add_reference_suite(worked.extraction-contracts
                tests.test_reference_pex_cgate tests.test_reference_pex_layer_map tests.test_reference_pex_reduce_cc
                tests.test_reference_pex_solver_mode tests.test_reference_pex_cell_array
                tests.test_reference_pex_sensitivity tests.test_reference_drc_rdb_select tests.test_reference_pex_escape)

            set_tests_properties(reference.tables reference.parity reference.corpus PROPERTIES LABELS reference)
        endif()
    endif()
    foreach(check native incremental interface lexer frontend cli reference.tables
                  reference.parser-contracts reference.precision reference.source-boundaries)
        if(TEST ${check})
            set_property(TEST ${check} APPEND PROPERTY LABELS smoke)
        endif()
    endforeach()
endif()
