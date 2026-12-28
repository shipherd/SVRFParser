"""Simple netlist output choices participate in mapping checks."""

from tests.parser_checks import CrossParserChecks


class PexSimpleMappingTests(CrossParserChecks):
    def test_simple_output_compatibility(self):
        supported = "PEX NETLIST SIMPLE ok.net DSPF SOURCENAMES"
        for row, options, code in (
            ("PEX NETLIST VIA DEVICE 7 CutA", "CALIBREVIEW SOURCENAMES", "semantic.pex.via_device_format"),
            ("PEX NETLIST MOSFET PROPERTY DrainX SourceX", "DSPF LAYOUTNAMES", "semantic.pex.mosfet_names"),
        ):
            with self.subTest(row=row):
                request = "PEX NETLIST SIMPLE sample.net " + options
                self.trees(row + "\n" + request)
                self.check(row + "\n" + request, code, row)
                self.check(request + "\n" + row, code, row, strict=False)
                self.check(f"#IFDEF Variant\n{request}\n#ELSE\n{row}\n#ENDIF")
                self.check(f"#IFDEF Variant\n{request}\n#ENDIF\n{row}", code, row,
                           strict=False, severity="warning")
                self.check(f"{row}\nPEX NETLIST other.net {options}\n{supported}")
