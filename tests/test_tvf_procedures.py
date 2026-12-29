"""TVF references with statically decidable procedure declarations."""

import json
import os

from svrf_parser import validate_svrf
from tests.parser_checks import CrossParserChecks


LIB = "TVF FUNCTION FunQ [/* proc StartQ {} {}; proc ::FinishQ {} { return 1 } */]"
DFM = "DFM YS AUTOSTART FunQ "
ERC = "MASK SVDB DIRECTORY OutQ CCI\nERC TVF TestQ FunQ "
UNKNOWN = "semantic.tvf.undefined_procedure"
LIMITED = "validation.support.limited_feature"


class StaticProcedures(CrossParserChecks):
    def test_case_and_global_reference(self):
        for use in (DFM, ERC):
            with self.subTest(use=use):
                self.check(use + "::StartQ\n" + LIB)
                self.check(LIB + "\n" + use + "FinishQ")
                self.check(LIB + "\n" + use + "startq", UNKNOWN, "startq")
                self.check(LIB + "\n" + use + '"MissQ"', UNKNOWN, '"MissQ"')
        src = LIB + "\n" + DFM + "StartQ ::FinishQ StartQ"
        self.trees(src)
        self.check(src)
        self.check(src + " MissingQ", UNKNOWN, "MissingQ")

    def test_library_scope_and_comments(self):
        other = "TVF FUNCTION OtherQ [/*\r\n# proc FakeQ {} {}\r\nproc RealQ {} {return}\r\n*/]"
        src = LIB + "\n" + other + "\n"
        self.check(src + DFM + "RealQ", UNKNOWN, "RealQ")
        self.check(src + "DFM YS AUTOSTART OtherQ FakeQ", UNKNOWN, "FakeQ")
        self.check(src + "DFM YS AUTOSTART OtherQ RealQ")

    def test_opaque_libraries_do_not_imply_an_absent_procedure(self):
        for body in ("proc UserQ {} {return $x}", "proc NameQ {a} {}", "source code",
                     "proc NameQ {} {}; eval $code", "proc FakeQ {} {", "proc $name {} {}",
                     "proc UserQ {} {return [query]}", "proc FakeQ {} {} extra"):
            with self.subTest(body=body):
                decl = "TVF FUNCTION OtherQ [/* " + body + " */]"
                self.check(LIB + "\n" + decl + "\nDFM YS AUTOSTART OtherQ UnknownQ",
                           LIMITED, decl, severity="warning")

    def test_guarded_procedures(self):
        prefix = "#IFDEF ModeQ\n" + LIB + "\n#ELSE\n" + LIB.replace("StartQ", "AltQ") + "\n#ENDIF\n"
        self.check(prefix + DFM + "FinishQ")
        self.check(prefix + DFM + "StartQ", UNKNOWN, "StartQ", strict=False, severity="warning")
        self.check(prefix + DFM + "StartQ", UNKNOWN, "StartQ")
        self.check(prefix + "#IFDEF ModeQ\n" + DFM + "StartQ\n#ENDIF")
        self.check(prefix + ERC + "OtherQ", UNKNOWN, "OtherQ")

    def test_first_opaque_occurrence_preserves_feature_counts(self):
        for src, count, limited in ((LIB, 1, []),
                                    (LIB + "\nTVF FUNCTION OtherQ [/* puts Q */]", 2, ["tvf_directive"])):
            profile = validate_svrf(src, follow_includes=False).profile
            self.assertEqual(list(profile.limited_support_features), limited)
            self.assertEqual(profile.feature_counts["tvf_directive"], count)
            if os.getenv("SVRF_NATIVE_EXE"):
                native = json.loads(self.native(src, "--profile"))
                self.assertEqual(native["limited_support_features"], limited)
                self.assertEqual(native["feature_counts"]["tvf_directive"], count)
