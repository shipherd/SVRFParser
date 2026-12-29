"""Public semantic queries for navigation and change impact in SVRF decks."""

import os
import unittest

import svrf


@unittest.skipUnless(os.getenv("SVRF_LIBRARY"), "Requires the shared SVRF runtime")
class FrontendSemanticsTests(unittest.TestCase):
    def assertRules(self, model, symbol, *names):
        rules = model.affected_rules(symbol)
        self.assertIsInstance(rules, tuple)
        self.assertCountEqual([(r.kind, r.name) for r in rules], [("rule", n) for n in names])

    def test_analysis_is_opt_in_even_for_a_cached_workspace_root(self):
        source = "LAYER WireQ 1\nProbeQ { COPY WireQ }\nGROUP BundleQ ProbeQ\n"
        workspace = svrf.Workspace({"root": source})
        model = workspace.validate("root", analyze=True).semantics
        for plain in (svrf.validate(source), workspace.validate("root")):
            with self.assertRaises(ValueError):
                _ = plain.semantics

        self.assertIsInstance(model.symbols, tuple)
        self.assertIsInstance(model.references, tuple)
        self.assertEqual(len({s.index for s in model.symbols}), len(model.symbols))
        self.assertCountEqual([(s.name, s.kind) for s in model.symbols],
                              [("WIREQ", "layer"), ("PROBEQ", "rule"), ("BUNDLEQ", "group")])
        self.assertEqual(model.find("WIREQ", kind="variable"), ())
        self.assertEqual(model.find("AbsentQ"), ())
        found = model.find("wireQ")
        self.assertIsInstance(found, tuple)
        wire, = found
        self.assertEqual(wire.name, "WIREQ")
        self.assertIsNone(wire.scope)
        self.assertFalse(wire.conditional)

    def test_transitive_impact_and_jump_to_source_across_includes(self):
        route = "INCLUDE base\r\n// \u4e2d\r\nTraceQ = COPY feedQ\r\n"
        workspace = svrf.Workspace({
            "base": "LAYER FeedQ 1\nLAYER SpareQ 2\n",
            "route": route,
            "root": ("INCLUDE route\nGapQ { COPY TraceQ }\n"
                     "EdgeQ { INT TraceQ < 2 }\nOtherQ { COPY SpareQ }\n"),
        })
        doc = workspace.validate("root", analyze=True)
        self.assertTrue(doc.valid, doc.diagnostics)
        model = doc.semantics
        feed, = model.find("FEEDQ", kind="layer")
        trace, = model.find("TRACEQ", kind="layer")
        self.assertEqual(feed.declaration.kind, "LayerDef")
        self.assertEqual(feed.declaration.origin.filename, "base")
        self.assertEqual(feed.declaration.origin.include_stack, ("root", "route"))
        self.assertEqual(model.dependencies(trace), (feed,))
        self.assertEqual(model.dependents(feed), (trace,))
        self.assertRules(model, feed, "GAPQ", "EDGEQ")

        uses = model.uses(feed)
        self.assertIsInstance(uses, tuple)
        use, = uses
        self.assertEqual((use.name, use.role, use.status), ("FEEDQ", "layer", "bound"))
        self.assertEqual(use.targets, (feed,))
        self.assertEqual(use.owner.span, trace.declaration.span)
        self.assertEqual(use.site.span, use.span)
        self.assertEqual(use.site.source, "feedQ")
        self.assertEqual((use.origin.filename, use.origin.include_stack), ("route", ("root",)))
        start, end = use.origin.span.begin, use.origin.span.end
        self.assertEqual((start.line, start.column), (3, 15))
        self.assertEqual(route[start.offset:end.offset], "feedQ")
        self.assertEqual(route.encode()[start.byte:end.byte], b"feedQ")
        self.assertEqual(model.definitions_at(start.offset, filename="route"), (feed,))
        self.assertEqual(model.definitions_at(end.offset, filename="route"), ())
        self.assertEqual(model.definitions_at(start.offset, filename="unknown"), ())
        self.assertEqual(model.definitions_at(use.span.begin.offset), (feed,))

    def test_invalidating_an_include_keeps_the_old_graph_readable(self):
        workspace = svrf.Workspace({
            "root": "INCLUDE defs\nProbeQ { COPY TraceQ }\n",
            "defs": "LAYER FirstQ 1\nTraceQ = COPY FirstQ\n",
        })
        old = workspace.validate("root", analyze=True).semantics
        first, = old.find("FIRSTQ")
        self.assertEqual(workspace.update("defs", "LAYER NextQ 2\nTraceQ = COPY NextQ\n"), {"root"})
        new = workspace.validate("root", analyze=True).semantics
        self.assertEqual(new.find("FIRSTQ"), ())
        next_layer, = new.find("NEXTQ")
        self.assertRules(new, next_layer, "PROBEQ")
        with self.assertRaises(ValueError):
            new.uses(first)
        self.assertEqual(old.find("NEXTQ"), ())
        self.assertRules(old, first, "PROBEQ")
        old_use, = old.uses(first)
        self.assertEqual(old_use.site.source, "FirstQ")
        self.assertEqual(first.declaration.source, "LAYER FirstQ 1")

    def test_exclusive_and_joined_branches_have_distinct_availability(self):
        source = ("#IFDEF OptionQ\nLAYER MaybeQ 1\nVisibleQ { COPY MaybeQ }\n"
                  "#ELSE\nExcludedQ { COPY MaybeQ }\n#ENDIF\nJoinedQ { COPY MaybeQ }\n")
        model = svrf.validate(source, analyze=True).semantics
        layer, = model.find("MAYBEQ")
        self.assertTrue(layer.conditional)
        refs = {r.span.begin.line: r for r in model.references if r.name == "MAYBEQ"}
        self.assertEqual({line: r.status for line, r in refs.items()},
                         {3: "bound", 5: "unavailable_branch", 7: "conditional"})
        self.assertEqual(refs[3].targets, (layer,))
        self.assertEqual(refs[5].targets, ())
        self.assertEqual(refs[7].targets, (layer,))
        self.assertRules(model, layer, "VISIBLEQ", "JOINEDQ")

    def test_known_inactive_branch_does_not_add_uses_or_rule_impact(self):
        source = ("#DEFINE EnabledQ\nLAYER InputQ 1\n#IFNDEF EnabledQ\n"
                  "DeadQ { COPY MissingQ }\nDeadReadQ { COPY InputQ }\n"
                  "#ELSE\nLiveQ { COPY InputQ }\n#ENDIF\n")
        doc = svrf.validate(source, analyze=True)
        self.assertTrue(doc.valid, doc.diagnostics)
        model = doc.semantics
        layer, = model.find("INPUTQ")
        self.assertNotIn("MISSINGQ", [r.name for r in model.references])
        use, = model.uses(layer)
        self.assertEqual(use.span.begin.line, 7)
        self.assertRules(model, layer, "LIVEQ")

    def test_variable_is_only_available_after_its_declaration(self):
        source = ("LAYER WireQ 1\nGrowQ = SIZE WireQ BY pitchQ\n"
                  "VARIABLE PitchQ 2\nAfterQ = SIZE WireQ BY PITCHQ\n")
        doc = svrf.validate(source, analyze=True)
        self.assertFalse(doc.valid)
        model = doc.semantics
        pitch, = model.find("PITCHQ", kind="variable")
        early, late = sorted((r for r in model.references if r.name == "PITCHQ"),
                             key=lambda r: r.span.begin.offset)
        self.assertEqual((early.role, early.status), ("scalar", "before_definition"))
        self.assertEqual(source[early.span.begin.offset:early.span.end.offset], "pitchQ")
        self.assertEqual((late.role, late.status, late.targets), ("scalar", "bound", (pitch,)))

    def test_cycle_keeps_direct_edges_and_reports_each_impacted_rule_once(self):
        source = "LeftQ = COPY RightQ\nRightQ = COPY LeftQ\nProbeQ { COPY LeftQ }\n"
        doc = svrf.validate(source, analyze=True)
        self.assertIn("semantic.assignment.cycle", [d.code for d in doc.diagnostics])
        model = doc.semantics
        left, = model.find("LEFTQ")
        right, = model.find("RIGHTQ")
        self.assertEqual(model.dependencies(left), (right,))
        self.assertEqual(model.dependencies(right), (left,))
        self.assertRules(model, left, "PROBEQ")
        self.assertRules(model, right, "PROBEQ")

    def test_rule_local_layer_shadows_only_inside_its_rule(self):
        source = ("LAYER MaskQ 1\nLAYER SeedQ 2\nInsideQ {\nMaskQ = COPY SeedQ\n"
                  "COPY maskQ\n}\nOutsideQ { COPY MaskQ }\n")
        model = svrf.validate(source, analyze=True).semantics
        masks = model.find("MASKQ", kind="layer")
        outer, = (s for s in masks if s.scope is None)
        inner, = (s for s in masks if s.scope is not None)
        self.assertEqual(inner.scope["name"], "INSIDEQ")
        for symbol, line, rule in ((inner, 5, "INSIDEQ"), (outer, 7, "OUTSIDEQ")):
            use, = model.uses(symbol)
            self.assertEqual(use.span.begin.line, line)
            self.assertEqual(use.targets, (symbol,))
            self.assertRules(model, symbol, rule)

    def test_private_and_unknown_layers_are_distinguished(self):
        source = ("LAYER SeedQ 2\nFirstQ {\nPrivateQ = COPY SeedQ\nCOPY PrivateQ\n}\n"
                  "OtherQ { COPY PrivateQ }\nUnknownQ { COPY MissingQ }\n")
        model = svrf.validate(source, analyze=True).semantics
        errors = [(r.name, r.status, r.targets) for r in model.references if r.status != "bound"]
        self.assertCountEqual(errors, [("PRIVATEQ", "out_of_scope", ()), ("MISSINGQ", "unresolved", ())])

    def test_macro_calls_and_formal_uses_navigate_to_distinct_symbols(self):
        source = ("LAYER FeedQ 1\nDMACRO InspectQ ArgQ { COPY ArgQ }\n"
                  "ProbeQ { CMACRO inspectQ FeedQ }\n")
        model = svrf.validate(source, analyze=True).semantics
        macro, = model.find("INSPECTQ", kind="macro")
        formal, = model.find("ARGQ", kind="parameter")
        self.assertEqual(formal.scope.span, macro.declaration.span)
        call, = model.uses(macro)
        self.assertEqual((call.name, call.role, call.status), ("INSPECTQ", "macro", "bound"))
        self.assertEqual(call.targets, (macro,))
        self.assertRules(model, macro, "PROBEQ")
        operand, = model.uses(formal)
        self.assertEqual((operand.role, operand.status, operand.targets), ("layer", "bound", (formal,)))
        self.assertEqual(operand.site.source, "ArgQ")
        feed, = model.find("FeedQ")
        self.assertRules(model, feed, "PROBEQ")
        self.assertEqual(model.definitions_at(source.index("inspectQ")), (macro,))
        self.assertEqual(model.definitions_at(source.rindex("FeedQ")), (feed,))
        self.assertEqual(model.definitions_at(len(source)), ())

    def test_forwarded_macro_inputs_keep_roles_and_ignore_unused_arguments(self):
        source = ("LAYER FeedQ 1\nLAYER SpareQ 2\nVARIABLE StepQ 3\n"
                  "DMACRO WrapQ InQ ByQ { CMACRO GrowQ InQ ByQ SpareQ }\n"
                  "DMACRO GrowQ SourceQ DistQ UnusedQ { SIZE SourceQ BY DistQ }\n"
                  "ProbeQ { CMACRO WrapQ FeedQ StepQ }\n")
        doc = svrf.validate(source, analyze=True)
        self.assertTrue(doc.valid, doc.diagnostics)
        model = doc.semantics
        for name, role in (("FeedQ", "layer"), ("StepQ", "scalar")):
            symbol, = model.find(name)
            use, = model.uses(symbol)
            self.assertEqual((use.role, use.owner["name"]), (role, "PROBEQ"))
            self.assertEqual(model.definitions_at(source.rindex(name)), (symbol,))
            self.assertRules(model, symbol, "PROBEQ")
        self.assertEqual(model.uses(model.find("SpareQ")[0]), ())

    def test_recursive_parameter_flow_stops_and_keeps_the_caller(self):
        source = ("LAYER FeedQ 1\nDMACRO LoopQ ArgQ { COPY ArgQ\nCMACRO LoopQ ArgQ }\n"
                  "ProbeQ { CMACRO LoopQ FeedQ }\n")
        doc = svrf.validate(source, analyze=True)
        self.assertIn("semantic.macro.recursive", [d.code for d in doc.diagnostics])
        model = doc.semantics
        self.assertEqual(len(model.uses(model.find("ArgQ")[0])), 2)
        self.assertRules(model, model.find("FeedQ")[0], "PROBEQ")

    def test_large_dependency_chain_is_iterative_and_positions_are_half_open(self):
        source = ("LAYER Wire0 1\n"
                  + "".join(f"Wire{i} = COPY Wire{i-1}\n" for i in range(1, 1201))
                  + "ProbeQ { COPY Wire1200 }\n")
        model = svrf.validate(source, analyze=True).semantics
        self.assertRules(model, model.find("Wire0")[0], "PROBEQ")
        for i in range(0, 1201, 137):
            name = f"Wire{i}"
            start = source.index("COPY " + name + ("\n" if i < 1200 else " ")) + 5
            self.assertEqual(model.definitions_at(start), model.find(name))
            self.assertEqual(model.definitions_at(start + len(name)), ())
