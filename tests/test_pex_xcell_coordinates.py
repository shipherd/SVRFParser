"""Finite translation coordinates for PEX XCELL layout imports."""

from tests.parser_checks import CrossParserChecks, check_matrix


class XcellCoordinateTests(CrossParserChecks):
    def test_translation_range(self):
        cases = []
        for mode, coordinates, invalid in (
            ("FILL", "DX 1e308 DY -0.5", ()),
            ("MARKER", "DX 0 DY (2.5 * 4)", ()),
            ("FILL", "DX 1e999 DY 0", ("1e999",)),
            ("MARKER", "DX 0 DY -1e999", ("-1e999",)),
            ("FILL", "DX (1e300 * 1e300) DY 1e999", ("(1e300 * 1e300)", "1e999")),
        ):
            src = f"PEX XCELL Tile {mode} GDS a MAP b {coordinates}"
            want = []
            for site in invalid:
                start = src.index(site)
                want.append(("semantic.directive.invalid_value", "error", start, start + len(site)))
            cases.append((src, want))
        check_matrix(self, cases, strict=True)
