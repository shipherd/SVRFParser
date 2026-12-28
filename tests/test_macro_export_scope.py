from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER A 1\nLAYER B 2\n"
EMIT = LAYERS + "DMACRO emit dst src { dst = COPY src }\n"
LOCAL_ONLY = "semantic.reference.local_scope_only"


class MacroExportScopeTests(CrossParserChecks):
    def test_assigned_argument_defines_a_global_layer(self):
        for use in ("probe { COPY made }", "CONNECT made B"):
            with self.subTest(use=use):
                self.check(EMIT + "CMACRO emit made A\n" + use)

    def test_forward_reference_to_call_result(self):
        self.check(EMIT + "seen = COPY made\nCMACRO emit made A")

    def test_call_result_feeds_another_call(self):
        self.check(EMIT + "CMACRO emit firstOut A\n"
                          "CMACRO emit lastOut firstOut\n"
                          "seen = COPY firstOut\n"
                          "probe { COPY lastOut }")

    def test_nested_call_forwards_reordered_arguments(self):
        src = EMIT + "DMACRO wrap inp outp { CMACRO emit outp inp }\nCMACRO wrap A made\n"
        self.check(src + "probe { COPY outp }", LOCAL_ONLY, "outp")
        self.check(src + "probe { COPY made }")

    def test_same_named_intermediates_are_private_to_each_call(self):
        src = (LAYERS + "DMACRO stage src dst {\n"
                        "    tmp = COPY src\n"
                        "    dst = COPY tmp\n"
                        "}\n"
                        "CMACRO stage A firstOut\n"
                        "CMACRO stage B lastOut\n")
        self.check(src + "probe { COPY tmp }", LOCAL_ONLY, "tmp")
        self.check(src + "tmp = COPY A\nCONNECT firstOut lastOut")

    def test_call_does_not_publish_the_formal_name(self):
        self.check(EMIT + "CMACRO emit made A\nprobe { COPY dst }", LOCAL_ONLY, "dst")

    def test_unassigned_argument_does_not_define_a_layer(self):
        src = LAYERS + "DMACRO keep hint { tmp = COPY A }\nCMACRO keep spare\n"
        self.check(src + "probe { COPY spare }", "semantic.reference.undefined", "spare")

    def test_rule_can_use_its_own_call_result(self):
        self.check(EMIT + "r1 { CMACRO emit here A\n    COPY here\n}")

    def test_rule_call_result_is_not_visible_outside_the_rule(self):
        src = EMIT + "r1 { CMACRO emit here A\n    COPY A\n}\n"
        for use in ("seen = COPY here", "r2 { COPY here }"):
            with self.subTest(use=use):
                self.check(src + use, LOCAL_ONLY, "here")

    def test_short_call_does_not_define_its_supplied_output(self):
        call = "CMACRO emit made"
        self.check(EMIT + call, "semantic.macro.argument_count", call)
        src = EMIT + call + "\nprobe { COPY made }"
        start = src.rindex("made")
        self.check_diagnostics(src, [
            ("semantic.macro.argument_count", "error", len(EMIT), len(EMIT + call)),
            ("semantic.reference.undefined", "error", start, start + len("made")),
        ])
