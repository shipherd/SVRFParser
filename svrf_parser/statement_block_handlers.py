"""Rule-check and property-block statement shell handlers."""

from __future__ import annotations

from . import ast
from .tokens import TokenType

TT = TokenType


class StatementBlockParserMixin:
    """Parse statement shells whose bodies are delegated to the active parser."""

    def _parse_statement_shape_rule_check(self, shape):
        del shape
        start, name = self._parse_rule_check_header()
        comments = self._parse_rule_check_comments()
        body = self._parse_rule_check_body()
        self._expect(TT.SYMBOL, "}")
        return ast.RuleCheckBlock(name=name, comments=comments or None, body=body, **self._loc(start))

    def _parse_statement_shape_property_block(self, shape):
        del shape
        start, properties = self._parse_property_block_header()
        body = self._parse_property_block_body()
        return self._finish_property_block(start, properties, body)

    def _device_layer_name(self):
        self._expect(TT.SYMBOL, "<")
        self._skip_newlines()
        if self._field_definition(self.pos):
            self._field_error("Expected a device auxiliary layer")
        name = self._parse_name()
        self._skip_newlines()
        if not self._match(TT.SYMBOL, ">"):
            self._field_error("Expected '>' after device auxiliary layer")
        return name

    def _device_property_tail(self, device):
        # Once a specification has been read, angle brackets denote annotation
        # inputs, not the auxiliary layers used for device recognition.
        i = self._next_non_newline_index()
        if self.tokens[i].raw != "[":
            return
        self.pos = i
        device.property_specification = self._device_specification(annotation=False)
        while self.tokens[i := self._next_non_newline_index()].raw == "<":
            self.pos = i
            name = self._device_layer_name()
            device.annotation_layers.append(self._finish_node(ast.LayerRef(name=name), i))
        if self.tokens[i].raw == "[":
            if not device.annotation_layers:
                self._field_error("Expected annotation layers before device annotation program", i)
            self.pos = i
            device.annotation_program = self._device_specification(annotation=True)

    def _device_specification(self, *, annotation):
        a = self.pos
        start = self._advance()
        self._skip_newlines()
        if annotation and self._match(TT.SYMBOL, "]"):
            return self._finish_node(ast.PropertyBlock(), a)
        if annotation or self._cur().value in {"DEBUG", "SELECT", "PROPERTY"}:
            controls = []
            while self._at_ident("DEBUG"):
                controls.append(self._device_debug(annotation))
                self._skip_newlines()
            while annotation and self._at_ident("SELECT"):
                i = self.pos
                self._advance()
                layers = []
                while True:
                    self._skip_newlines()
                    j = self.pos
                    if self._field_definition(j) or self._at_ident("PROPERTY"):
                        self._field_error("Expected a device selection layer")
                    layers.append(self._finish_node(ast.LayerRef(name=self._parse_name()), j))
                    if not self._match(TT.SYMBOL, ","):
                        break
                controls.append(self._finish_node(ast.DeviceSelect(layers), i))
                self._skip_newlines()
            if not self._match(TT.IDENT, "PROPERTY"):
                self._field_error("Expected PROPERTY at the start of a device program")
            names = []
            while True:
                self._skip_newlines()
                if self._cur().type not in (TT.IDENT, TT.STRING) or self._field_definition(self.pos):
                    self._field_error("Expected a property name")
                names.append(self._parse_name())
                if not self._match(TT.SYMBOL, ","):
                    break
            body = self._parse_property_block_body()
            block = self._finish_property_block(start, names, body)
            block.controls = controls
            return self._finish_node(block, a)
        values = []
        while True:
            self._skip_newlines()
            i = self.pos
            if values and self._match(TT.SYMBOL, "]"):
                return self._finish_node(ast.DeviceParameters(values), a)
            if self._field_definition(i):
                self._field_error("Expected ']' after device parameters")
            if self._at(TT.IDENT) and not self._field_starts_statement(i):
                value = ast.LayerRef(name=self._parse_name())
            else:
                negative = self._match(TT.SYMBOL, "-")
                if not negative:
                    self._match(TT.SYMBOL, "+")
                if not self._at(TT.NUMBER):
                    self._field_error("Expected a numeric device parameter")
                number = self._advance().value
                value = ast.NumberLiteral(-number if negative else number)
            values.append(self._finish_node(value, i))

    def _device_debug(self, annotation):
        a = self.pos
        self._advance()
        cell = None
        if not annotation and self._match(TT.IDENT, "CELL"):
            self._expect(TT.SYMBOL, "=")
            i = self.pos
            name = self._parse_name(preserve_case=True)
            cell = self._finish_node(ast.StringLiteral(value=name), i)

        def instance():
            i = self.pos
            if not self._at(TT.NUMBER) or not self._cur().raw.isdecimal():
                self._field_error("Expected a nonnegative DEBUG instance number")
            return self._finish_node(ast.NumberLiteral(self._advance().value), i)

        ranges = []
        while True:
            low = instance()
            high = instance() if self._match(TT.SYMBOL, "-") else None
            if high is not None and low.value >= high.value:
                self._field_error("DEBUG instance ranges must increase", self.pos - 1)
            ranges.append((low, high))
            if not self._match(TT.SYMBOL, ","):
                break
            self._skip_newlines()
        return self._finish_node(ast.DeviceDebug(cell, ranges), a)

