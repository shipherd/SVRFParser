"""AST node classes for the reconstructed SVRF parser.

The module keeps the historic node names used by this repository while also
providing the clearer names proposed in ``instruct.md``.
"""


from functools import lru_cache


_POSITION_FIELDS = (
    "line",
    "col",
    "end_line",
    "end_col",
    "start_offset",
    "end_offset",
    "source_text",
    "filename",
    "include_stack",
)


class _SourceFragment:
    """Keep long nested spans from retaining a separate copy of every prefix."""
    __slots__ = ("source", "begin", "end")

    def __init__(self, source, begin, end):
        self.source, self.begin, self.end = source, begin, end

    def text(self):
        return self.source[self.begin:self.end]

    def __reduce__(self):
        # A detached node must not serialize unrelated text from the same file.
        return str, (self.text(),)


def _span_text(source, begin, end):
    if not source:
        return None
    if end - begin < 256:
        return source[begin:end]
    return _SourceFragment(source, begin, end)


@lru_cache(maxsize=None)
def _slot_names_for(cls):
    names = []
    for base in reversed(cls.__mro__):
        if base is object:
            continue
        for slot in (_POSITION_FIELDS if base is AstNode else getattr(base, "__slots__", ())):
            if isinstance(slot, str) and not slot.startswith("_"):
                names.append(slot)
    return tuple(names)


def _iter_slot_names(cls):
    return _slot_names_for(cls)


@lru_cache(maxsize=None)
def _walk_slots(cls):
    return tuple(slot for slot in reversed(_iter_slot_names(cls)) if slot not in _POSITION_FIELDS)


def _walk_nodes(root, seen=None):
    """Preorder walk. A shared seen set can prune overlapping subtree queries."""
    stack = [root]
    while stack:
        node = stack.pop()
        if not isinstance(node, AstNode):
            if isinstance(node, (list, tuple)):
                stack.extend(reversed(node))
            continue
        if seen is not None:
            key = id(node)
            if key in seen:
                continue
            seen.add(key)
        yield node
        if type(node).iter_fields is AstNode.iter_fields:
            for slot in _walk_slots(type(node)):
                stack.append(getattr(node, slot, None))
        else:
            # Extension nodes may compute their fields in an instance-specific order.
            for _, child in reversed(list(node.iter_fields(include_position=False))):
                stack.append(child)


def _field_pairs(left, right, include_position):
    fields = left.iter_fields(include_position=include_position)
    if type(left).iter_fields is AstNode.iter_fields:
        return ((value, getattr(right, name, None)) for name, value in fields)
    # An extension node can expose computed fields in an instance-specific order.
    a = dict(fields)
    b = dict(right.iter_fields(include_position=include_position))
    if a.keys() != b.keys():
        return None
    return ((value, b[name]) for name, value in a.items())


class AstNode:
    """Base class for all AST nodes."""

    __slots__ = tuple("_text" if s == "source_text" else s for s in _POSITION_FIELDS)

    def __init__(
        self,
        line=0,
        col=0,
        end_line=0,
        end_col=0,
        start_offset=0,
        end_offset=0,
        source_text=None,
        filename=None,
        include_stack=(),
    ):
        self.line = line
        self.col = col
        self.end_line = end_line or line
        self.end_col = end_col or col
        self.start_offset = start_offset
        self.end_offset = end_offset
        self.source_text = source_text
        self.filename = filename
        self.include_stack = tuple(include_stack)

    def accept(self, visitor):
        method_name = "visit_" + type(self).__name__
        method = getattr(visitor, method_name, visitor.generic_visit)
        return method(self)

    @property
    def source_text(self):
        text = self._text
        return text.text() if isinstance(text, _SourceFragment) else text

    @source_text.setter
    def source_text(self, text):
        self._text = text

    @property
    def span(self):
        return ((self.line, self.col), (self.end_line, self.end_col))

    @property
    def has_span(self):
        return self.end_offset > self.start_offset or (
            self.line > 0 and self.col > 0 and self.end_line > 0 and self.end_col > 0
        )

    def set_span(
        self,
        line,
        col,
        end_line,
        end_col,
        start_offset=0,
        end_offset=0,
        source_text=None,
    ):
        self.line = line
        self.col = col
        self.end_line = end_line
        self.end_col = end_col
        self.start_offset = start_offset
        self.end_offset = end_offset
        self.source_text = source_text
        return self

    def iter_fields(self, include_position=False):
        for slot in _iter_slot_names(type(self)):
            if not include_position and slot in _POSITION_FIELDS:
                continue
            yield slot, getattr(self, slot, None)

    def to_dict(self, include_position=True, *, redact_source=False):
        """Serialize the AST, optionally retaining only node types and shape."""
        include_position = include_position and not redact_source
        result = {"type": type(self).__name__}
        frames = [(self.iter_fields(include_position=include_position), result, None)]
        while frames:
            items, out, freeze = frames[-1]
            for key, value in items:
                if isinstance(value, AstNode):
                    out[key] = child = {"type": type(value).__name__}
                    frames.append((value.iter_fields(include_position=include_position), child, None))
                elif isinstance(value, (list, tuple)):
                    if not value:
                        out[key] = () if isinstance(value, tuple) else []
                        continue
                    out[key] = child = [None] * len(value)
                    frames.append((enumerate(value), child, (out, key) if isinstance(value, tuple) else None))
                else:
                    out[key] = None if redact_source else value
                    continue
                break
            else:
                frames.pop()
                if freeze is not None:
                    parent, key = freeze
                    parent[key] = tuple(out)
        return result

    def structurally_equal(self, other, include_position=False):
        frames = [iter(((self, other),))]
        while frames:
            for left, right in frames[-1]:
                if left is right:
                    continue
                if isinstance(left, AstNode) or isinstance(right, AstNode):
                    if type(left) is not type(right):
                        return False
                    fields = _field_pairs(left, right, include_position)
                    if fields is None:
                        return False
                    frames.append(fields)
                elif isinstance(left, (list, tuple)):
                    if not isinstance(right, list if isinstance(left, list) else tuple) or len(left) != len(right):
                        return False
                    frames.append(zip(left, right))
                elif left != right:
                    return False
                else:
                    continue
                break
            else:
                frames.pop()
        return True

    def walk(self):
        return _walk_nodes(self)

    def __repr__(self):
        fields = []
        for name, value in self.iter_fields(include_position=False):
            fields.append(f"{name}={value!r}")
        joined = ", ".join(fields)
        return f"{type(self).__name__}({joined})"


class Program(AstNode):
    __slots__ = ("statements",)

    def __init__(self, statements=None, **kw):
        super().__init__(**kw)
        self.statements = statements or []


class Define(AstNode):
    __slots__ = ("name", "value")

    def __init__(self, name="", value=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.value = value


class IfDef(AstNode):
    __slots__ = ("name", "value", "negated", "then_body", "else_body")

    def __init__(self, name="", value=None, negated=False,
                 then_body=None, else_body=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.value = value
        self.negated = negated
        self.then_body = then_body or []
        self.else_body = else_body or []

    @property
    def directive(self):
        return "#IFNDEF" if self.negated else "#IFDEF"


class IfDefExp(IfDef):
    __slots__ = ()
    directive = "#IFDEF_EXP"


class DfmFormulaChoice(IfDef):
    """A preprocessor choice between two complete property expression values."""
    __slots__ = ("expression_test",)

    def __init__(self, expression_test=False, **kw):
        super().__init__(**kw)
        self.expression_test = expression_test

    @property
    def directive(self):
        return "#IFDEF_EXP" if self.expression_test else super().directive


class GridDirectionChoice(IfDef):
    """Alternative operation headers followed by a single physical list of grid fields."""
    __slots__ = ("rows", "expression_test")

    def __init__(self, rows=None, expression_test=False, **kw):
        super().__init__(**kw)
        self.rows = rows or []
        self.expression_test = expression_test

    @property
    def directive(self):
        return "#IFDEF_EXP" if self.expression_test else super().directive


class Include(AstNode):
    __slots__ = ("path", "embedded", "preprocessor")

    def __init__(self, path="", embedded=False, preprocessor=False, **kw):
        super().__init__(**kw)
        self.path = path
        self.embedded = embedded
        self.preprocessor = preprocessor


class TvfScript(AstNode):
    __slots__ = ("content", "body", "parse_status", "_tail_site")

    def __init__(self, content="", body=None, parse_status="literal", **kw):
        super().__init__(**kw)
        self.content = content
        self.body = [] if body is None else body
        self.parse_status = parse_status
        self._tail_site = None


class EncryptedBlock(AstNode):
    __slots__ = ("content", "body", "parse_status", "directive")

    def __init__(self, content="", body=None, parse_status="opaque", directive="#ENCRYPT", **kw):
        super().__init__(**kw)
        self.content = content
        self.body = body or []
        self.parse_status = parse_status
        self.directive = directive


class LayerDef(AstNode):
    __slots__ = ("name", "numbers", "_member_sites")

    def __init__(self, name="", numbers=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.numbers = numbers or []
        self._member_sites = None

    def member_site(self, index):
        return self._member_sites.get(index, self) if self._member_sites else self

    @property
    def originals(self):
        return self.numbers


class LayerMap(AstNode):
    __slots__ = ("gds_num", "map_type", "type_num", "internal_num", "target_texttype", "_invalid_targets")

    def __init__(self, gds_num=0, map_type="DATATYPE",
                 type_num=0, internal_num=0, target_texttype=None, **kw):
        super().__init__(**kw)
        self.gds_num = gds_num
        self.map_type = map_type
        self.type_num = type_num
        self.internal_num = internal_num
        self.target_texttype = target_texttype
        self._invalid_targets = None


class ReportWarningLimit(AstNode):
    __slots__ = ("warning_type", "maximum", "max_labels")

    def __init__(self, warning_type=None, maximum=None, max_labels=None, **kw):
        super().__init__(**kw)
        self.warning_type, self.maximum, self.max_labels = warning_type, maximum, max_labels


class VariableDef(AstNode):
    __slots__ = ("name", "values", "environment")

    def __init__(self, name="", values=None, environment=False, **kw):
        super().__init__(**kw)
        self.name = name
        self.values = values or []
        self.environment = environment

    @property
    def expr(self):
        if not self.values:
            return None
        if len(self.values) == 1:
            return self.values[0]
        if all(isinstance(value, StringLiteral) for value in self.values):
            joined = " ".join(value.value for value in self.values)
            return StringLiteral(value=joined, line=self.line, col=self.col)
        return self.values[0]


class Directive(AstNode):
    __slots__ = ("keywords", "arguments", "property_block", "_argument_sites")

    def __init__(self, keywords=None, arguments=None,
                 property_block=None, **kw):
        super().__init__(**kw)
        self.keywords = keywords or []
        self.arguments = arguments or []
        self.property_block = property_block
        self._argument_sites = ()

    def argument_site(self, index):
        """Located layer-order or pathname argument; otherwise the containing directive."""
        value = self.arguments[index]
        if index < 0:
            index += len(self.arguments)
        site = self._argument_sites[index] if index < len(self._argument_sites) else None
        return site if site is not None and site.name == value else self


class DatabaseSelection(AstNode):
    __slots__ = ("options",)

    def __init__(self, options, **kw):
        super().__init__(**kw)
        self.options = options


class DatabaseAnnotation(AstNode):
    __slots__ = ("name", "value")

    def __init__(self, name, value, **kw):
        super().__init__(**kw)
        self.name, self.value = name, value


class PexThickness(AstNode):
    __slots__ = ("layer", "kind", "ronly", "value", "body")

    def __init__(self, layer, kind, ronly=None, value=None, body=None, **kw):
        super().__init__(**kw)
        self.layer, self.kind, self.ronly = layer, kind, ronly
        self.value, self.body = value, body or []


class EquationName(AstNode):
    __slots__ = ("name",)

    def __init__(self, name, **kw):
        super().__init__(**kw)
        self.name = name


class DfmSizeName(AstNode):
    """A per-polygon property or numeric variable, not a layer reference."""
    __slots__ = ("name",)

    def __init__(self, name, **kw):
        super().__init__(**kw)
        self.name = name


class DfmPropertyLabel(AstNode):
    """A literal DFM property key, never a variable or geometry operator."""
    __slots__ = ("name",)

    def __init__(self, name, **kw):
        super().__init__(**kw)
        self.name = name


class EquationAssignment(AstNode):
    __slots__ = ("target", "value")

    def __init__(self, target, value, **kw):
        super().__init__(**kw)
        self.target, self.value = target, value


class EquationProperty(AstNode):
    __slots__ = ("names",)

    def __init__(self, names, **kw):
        super().__init__(**kw)
        self.names = names


class LayerAssignment(AstNode):
    __slots__ = ("name", "expression")

    def __init__(self, name="", expression=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.expression = expression


class DfmSpec(AstNode):
    __slots__ = ("kind", "name", "variant", "arguments", "body")

    def __init__(self, kind="FILL", name="", variant="", arguments=None, body=None, **kw):
        super().__init__(**kw)
        self.kind = kind
        self.name = name
        self.variant = variant
        self.arguments = arguments or []
        self.body = body or []


class LocalSvrf(AstNode):
    __slots__ = ("name", "inputs", "outputs", "variables", "body", "wrapped", "center")

    def __init__(self, name="", inputs=None, outputs=None, variables=None, body=None,
                 wrapped=False, center=False, **kw):
        super().__init__(**kw)
        self.name = name
        self.inputs = inputs or []
        self.outputs = outputs or []
        self.variables = variables or []
        self.body = body or []
        self.wrapped = wrapped
        self.center = center


class DfmClause(AstNode):
    __slots__ = ("keywords", "arguments")

    def __init__(self, keywords=None, arguments=None, **kw):
        super().__init__(**kw)
        self.keywords = keywords or []
        self.arguments = arguments or []


class PatternMapEntry(AstNode):
    """A library layer and its optional explicit layout-layer binding."""

    __slots__ = ("pattern", "layout")

    def __init__(self, pattern, layout=None, **kw):
        super().__init__(**kw)
        self.pattern = pattern
        self.layout = layout


class CellFilter(AstNode):
    """One occurrence of a name- or value-bearing cell selection clause."""

    __slots__ = ("kind", "arguments")

    def __init__(self, kind, arguments, **kw):
        super().__init__(**kw)
        self.kind, self.arguments = kind, arguments


class DensityDimensions(AstNode):
    """One shared dimension or two independently supplied axes."""

    __slots__ = ("kind", "values")

    def __init__(self, kind, values, **kw):
        super().__init__(**kw)
        self.kind, self.values = kind, values


class DfmPropertyDefinition(AstNode):
    __slots__ = ("name", "expression", "negated", "constraints", "absolute", "tolerance")

    def __init__(self, name, expression, negated, constraints, absolute, tolerance, **kw):
        super().__init__(**kw)
        self.name, self.expression, self.negated = name, expression, negated
        self.constraints, self.absolute, self.tolerance = constraints, absolute, tolerance


class AnalyzeFormula(AstNode):
    """The statistic in brackets and the optional comparison on its result."""
    __slots__ = ("expression", "constraints")

    def __init__(self, expression, constraints, **kw):
        super().__init__(**kw)
        self.expression, self.constraints = expression, constraints


class DfmSelectClause(AstNode):
    __slots__ = ("target", "nomulti", "properties")

    def __init__(self, target, nomulti, properties, **kw):
        super().__init__(**kw)
        self.target, self.nomulti, self.properties = target, nomulti, properties


class TransitionClause(AstNode):
    """A named transition field or an unnamed row of its numeric table."""
    __slots__ = ("kind", "arguments")

    def __init__(self, kind, arguments, **kw):
        super().__init__(**kw)
        self.kind, self.arguments = kind, arguments


class GeometryOption(AstNode):
    """One source-located measurement option, with its arguments in source order."""
    __slots__ = ("kind", "arguments")

    def __init__(self, kind, arguments, **kw):
        super().__init__(**kw)
        self.kind, self.arguments = kind, arguments


class EnclosureSide(AstNode):
    """One RECTANGLE ENCLOSURE spacing and its optional measurement metric."""
    __slots__ = ("spacing", "metric")

    def __init__(self, spacing, metric=None, **kw):
        super().__init__(**kw)
        self.spacing, self.metric = spacing, metric


class LayoutTextEdit(AstNode):
    """One ordered substitution. Search and replacement are data, never executed."""
    __slots__ = ("delimiter", "search", "replacement", "flags")

    def __init__(self, delimiter, search, replacement, flags, **kw):
        super().__init__(**kw)
        self.delimiter, self.search = delimiter, search
        self.replacement, self.flags = replacement, flags


class LayoutInputFile(AstNode):
    """A layout pathname and only the options applying to that input."""
    __slots__ = ("path", "options")

    def __init__(self, path, options, **kw):
        super().__init__(**kw)
        self.path, self.options = path, options


class PathBreakCell(AstNode):
    """A cell and the break nets scoped to that cell in PATHCHK."""
    __slots__ = ("cell", "nets")

    def __init__(self, cell, nets, **kw):
        super().__init__(**kw)
        self.cell, self.nets = cell, nets


class DefectRadius(AstNode):
    """One S radius and its optional, source-located OUTPUT selection."""
    __slots__ = ("value", "output")

    def __init__(self, value, output=None, **kw):
        super().__init__(**kw)
        self.value, self.output = value, output


class SizeRestriction(AstNode):
    """The region limiting a SIZE expansion and its optional scalar increment."""
    __slots__ = ("kind", "layer", "step")

    def __init__(self, kind, layer, step=None, **kw):
        super().__init__(**kw)
        self.kind, self.layer, self.step = kind, layer, step


class RatioReport(AstNode):
    __slots__ = ("destination", "only", "fields")

    def __init__(self, destination, only, fields, **kw):
        super().__init__(**kw)
        self.destination, self.only, self.fields = destination, only, fields


class RatioInput(AstNode):
    __slots__ = ("layer", "over", "scale", "mode")

    def __init__(self, layer, over, scale, mode, **kw):
        super().__init__(**kw)
        self.layer, self.over, self.scale, self.mode = layer, over, scale, mode


class RatioReportLayer(AstNode):
    __slots__ = ("layer", "maximum")

    def __init__(self, layer, maximum=None, **kw):
        super().__init__(**kw)
        self.layer, self.maximum = layer, maximum


class DensityOptions(AstNode):
    """A density option fragment in a macro definition."""

    __slots__ = ("modifiers",)

    def __init__(self, modifiers, **loc):
        super().__init__(**loc)
        self.modifiers = modifiers


class DensityReport(AstNode):
    __slots__ = ("kind", "only", "destination")

    def __init__(self, kind, only, destination, **kw):
        super().__init__(**kw)
        self.kind, self.only, self.destination = kind, only, destination


class DensityFile(AstNode):
    """A LITHO FILE block name or an inline convolution parameter block."""
    __slots__ = ("parameter_block", "inline_text")

    def __init__(self, parameter_block=None, inline_text=None, **kw):
        super().__init__(**kw)
        self.parameter_block, self.inline_text = parameter_block, inline_text


class VoltageLayer(AstNode):
    """A layer with its own voltage source or a lower override priority."""
    __slots__ = ("layer", "mode", "properties", "lower_priority")

    def __init__(self, layer, mode, properties, lower_priority=False, **kw):
        super().__init__(**kw)
        self.layer, self.mode, self.properties, self.lower_priority = layer, mode, properties, lower_priority


class VoltageParameters(AstNode):
    __slots__ = ("net_layer", "min_property", "min_default", "max_property", "max_default", "sync_property", "constraints")

    def __init__(self, net_layer, min_property, min_default, max_property, max_default, sync_property, constraints, **kw):
        super().__init__(**kw)
        self.net_layer, self.min_property, self.min_default = net_layer, min_property, min_default
        self.max_property, self.max_default, self.sync_property = max_property, max_default, sync_property
        self.constraints = constraints


class VoltageOption(AstNode):
    __slots__ = ("kind", "arguments")

    def __init__(self, kind, arguments, **kw):
        super().__init__(**kw)
        self.kind, self.arguments = kind, arguments


class RdbDestination(AstNode):
    __slots__ = ("kind", "value")

    def __init__(self, kind, value=None, **kw):
        super().__init__(**kw)
        self.kind = kind
        self.value = value


class RdbDefLayerMap(AstNode):
    __slots__ = ("output", "object_type", "mask", "layer")

    def __init__(self, output, object_type, mask, layer, **kw):
        super().__init__(**kw)
        self.output, self.object_type, self.mask, self.layer = output, object_type, mask, layer


class RdbDefPoint(AstNode):
    __slots__ = ("x", "y")

    def __init__(self, x, y, **kw):
        super().__init__(**kw)
        self.x, self.y = x, y


class RdbAsciiTemplate(AstNode):
    __slots__ = ("kind", "value")

    def __init__(self, kind, value, **kw):
        super().__init__(**kw)
        self.kind, self.value = kind, value


class RdbAsciiSpec(AstNode):
    __slots__ = ("priority", "dbu", "template", "layers")

    def __init__(self, priority, dbu, template, layers, **kw):
        super().__init__(**kw)
        self.priority, self.dbu, self.template, self.layers = priority, dbu, template, layers


class RdbLayerMapping(AstNode):
    __slots__ = ("layer", "number", "datatype")

    def __init__(self, layer, number=None, datatype=None, **kw):
        super().__init__(**kw)
        self.layer = layer
        self.number = number
        self.datatype = datatype


class RdbLayoutHeader(AstNode):
    __slots__ = ("format", "destination")

    def __init__(self, format, destination, **kw):
        super().__init__(**kw)
        self.format = format
        self.destination = destination


class RdbLayoutChoice(AstNode):
    __slots__ = ("selector",)

    def __init__(self, selector, **kw):
        super().__init__(**kw)
        self.selector = selector


class RuleCheckBlock(AstNode):
    __slots__ = ("name", "comments", "body")

    def __init__(self, name="", comments=None, body=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.comments = comments
        self.body = body or []

    @property
    def description(self):
        return self.comments


class PercLoad(AstNode):
    __slots__ = ("function", "body")

    def __init__(self, function="", body=None, **kw):
        super().__init__(**kw)
        self.function = function
        self.body = body or []


class PercGroup(AstNode):
    __slots__ = ("items",)

    def __init__(self, items=None, **kw):
        super().__init__(**kw)
        self.items = items or []


class Connect(AstNode):
    __slots__ = ("soft", "layers", "via_layer", "link_name", "abut_also", "_layer_sites", "_via_site", "_via_index")

    def __init__(self, soft=False, layers=None, via_layer=None,
                 link_name=None, abut_also=False, **kw):
        super().__init__(**kw)
        self.soft = soft
        self.layers = layers or []
        self.via_layer = via_layer
        self.link_name = link_name
        self.abut_also = abut_also
        self._layer_sites = ()
        self._via_site = None
        self._via_index = None

    def layer_site(self, index):
        """Origin of this input name, or the statement for a hand-built/edited tree."""
        name = self.layers[index]
        if index < 0:
            index += len(self.layers)
        site = self._layer_sites[index] if index < len(self._layer_sites) else None
        return site if site is not None and site.name == name else self

    def via_site(self):
        return self._via_site if self._via_site is not None and self._via_site.name == self.via_layer else self

    @property
    def by_layer(self):
        return self.via_layer


class Device(AstNode):
    __slots__ = ("device_type", "device_name", "seed_layer",
                 "pins", "aux_layers", "cmacro", "cmacro_args", "netlist_options",
                 "connection_mode", "text_model_layer", "text_property_layers", "swap_lists", "signature", "template",
                 "property_specification", "annotation_layers", "annotation_program", "_cmacro_sites", "_layer_sites")

    def __init__(self, device_type=None, device_name=None,
                 seed_layer="", pins=None, aux_layers=None,
                 cmacro=None, cmacro_args=None, netlist_options=None, connection_mode=None,
                 text_model_layer=None, text_property_layers=None, swap_lists=None, signature=None, template=None,
                 property_specification=None, annotation_layers=None, annotation_program=None, **kw):
        super().__init__(**kw)
        self.device_type = device_type
        self.device_name = device_name
        self.seed_layer = seed_layer
        self.pins = pins or []
        self.aux_layers = aux_layers or []
        self.cmacro = cmacro
        self.cmacro_args = cmacro_args or []
        self.netlist_options = netlist_options or []
        self.connection_mode = connection_mode
        self.text_model_layer = text_model_layer
        self.text_property_layers = text_property_layers or []
        self.swap_lists = swap_lists or []
        self.signature = signature
        self.template = template
        self.property_specification = property_specification
        self.annotation_layers = annotation_layers or []
        self.annotation_program = annotation_program
        self._cmacro_sites = ()
        self._layer_sites = {}

    @property
    def _recognition_sites(self):
        return tuple(site for (field, _), site in self._layer_sites.items()
                     if field in {"seed_layer", "pins", "aux_layers"})

    def layer_site(self, field, index=0):
        """Return the original layer reference, or the device for a new or edited field."""
        site = self._layer_sites.get((field, index))
        if site is None:
            return self
        value = getattr(self, field)
        if field not in {"seed_layer", "text_model_layer"}:
            if field == "signature" and value:
                value = value[1]
            if not value or index >= len(value):
                return self
            value = value[index]
            if field == "pins":
                value = value[0]
        return site if site.name == value else self

    @property
    def programs(self):
        first = self.property_specification
        blocks = (first,) if isinstance(first, PropertyBlock) else ()
        return blocks + (self.annotation_program,) if self.annotation_program is not None else blocks

    def cmacro_argument_site(self, index):
        return self._cmacro_sites[index] if self._cmacro_sites else self


class DeviceParameters(AstNode):
    """Separate default property values, not a bracketed expression."""
    __slots__ = ("values",)

    def __init__(self, values, **kw):
        super().__init__(**kw)
        self.values = values


class DeviceAuxLayers(AstNode):
    __slots__ = ("layers",)

    def __init__(self, layers, **kw):
        super().__init__(**kw)
        self.layers = layers


class PropertyDeclaration(AstNode):
    __slots__ = ("keyword", "properties")

    def __init__(self, keyword, properties, **kw):
        super().__init__(**kw)
        self.keyword = keyword
        self.properties = properties


class OperationClause(AstNode):
    """An ordered syntax fragment, not a layer or an evaluated expression."""

    __slots__ = ("text",)

    def __init__(self, text, **kw):
        super().__init__(**kw)
        self.text = text


class DMacro(AstNode):
    __slots__ = ("name", "params", "body")

    def __init__(self, name="", params=None, body=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.params = params or []
        self.body = body or []

    @property
    def parameters(self):
        return self.params


class MacroNumericArgument(AstNode):
    """One explicitly parenthesized macro argument, not an FMACRO argument list."""
    __slots__ = ("expression",)

    def __init__(self, expression, **kw):
        super().__init__(**kw)
        self.expression = expression


class MacroCall(AstNode):
    __slots__ = ("kind", "name", "arguments")

    def __init__(self, kind="CMACRO", name="", arguments=None, **kw):
        super().__init__(**kw)
        self.kind = kind
        self.name = name
        self.arguments = arguments or []


class DeviceDebug(AstNode):
    __slots__ = ("cell", "ranges")

    def __init__(self, cell, ranges, **kw):
        super().__init__(**kw)
        self.cell = cell
        self.ranges = ranges


class DeviceSelect(AstNode):
    __slots__ = ("layers",)

    def __init__(self, layers, **kw):
        super().__init__(**kw)
        self.layers = layers


class PropertyBlock(AstNode):
    __slots__ = ("properties", "body", "controls")

    def __init__(self, properties=None, body=None, controls=None, **kw):
        super().__init__(**kw)
        self.properties = properties or []
        self.body = body or []
        self.controls = controls or []


class Group(AstNode):
    __slots__ = ("name", "members", "_field_sites")

    def __init__(self, name="", members=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.members = members or []
        self._field_sites = ()

    def _site(self, index, value):
        if index < len(self._field_sites):
            site = self._field_sites[index]
            if type(site.value) is type(value) and site.value == value:
                return site
        return self

    def name_site(self):
        return self._site(0, self.name)

    def member_site(self, index):
        value = self.members[index]
        return self._site(1 + index % len(self.members), value)

    @property
    def pattern(self):
        return " ".join(str(member) for member in self.members)


class Attach(AstNode):
    __slots__ = ("layer", "net", "_layer_sites")

    def __init__(self, layer="", net="", **kw):
        super().__init__(**kw)
        self.layer = layer
        self.net = net
        self._layer_sites = ()

    def layer_site(self, index):
        """Located text layer (0) or target layer (1); net is the legacy target field."""
        value = (self.layer, self.net)[index]
        site = self._layer_sites[index % 2] if index % 2 < len(self._layer_sites) else None
        return site if site is not None and site.name == value else self


class TraceProperty(AstNode):
    __slots__ = ("device", "args", "selector")

    def __init__(self, device="", args=None, selector=None, **kw):
        super().__init__(**kw)
        self.device = device
        self.args = args or []
        self.selector = selector


class DeviceSelector(AstNode):
    __slots__ = ("component_type", "component_subtype")

    def __init__(self, component_type, component_subtype=None, **kw):
        super().__init__(**kw)
        self.component_type = component_type
        self.component_subtype = component_subtype


class DevicePinMapping(AstNode):
    __slots__ = ("builtin_pin", "user_pin")

    def __init__(self, builtin_pin, user_pin, **kw):
        super().__init__(**kw)
        self.builtin_pin, self.user_pin = builtin_pin, user_pin


class FilterProperty(AstNode):
    __slots__ = ("property_name", "parameter", "constraints")

    def __init__(self, property_name, parameter, constraints, **kw):
        super().__init__(**kw)
        self.property_name, self.parameter, self.constraints = property_name, parameter, constraints


class ReductionCheck(AstNode):
    """A property (optionally qualified by a SPICE parameter) and its reduction test."""

    __slots__ = ("property_name", "parameter", "operator", "value")

    def __init__(self, property_name, parameter=None, operator=None, value=None, **kw):
        super().__init__(**kw)
        self.property_name, self.parameter = property_name, parameter
        self.operator, self.value = operator, value


class TraceName(AstNode):
    """A literal device property or SPICE name, not a layer reference."""

    __slots__ = ("name",)

    def __init__(self, name, **kw):
        super().__init__(**kw)
        self.name = name


class TraceField(AstNode):
    __slots__ = ("kind", "value", "parameter")

    def __init__(self, kind, value=None, parameter=None, **kw):
        super().__init__(**kw)
        self.kind, self.value, self.parameter = kind, value, parameter


class Expression(AstNode):
    """Base class for expression nodes."""


class DfmLayerDerivation(Expression):
    __slots__ = ("layer", "kind")

    def __init__(self, layer, kind, **kw):
        super().__init__(**kw)
        self.layer, self.kind = layer, kind


class BinaryOp(Expression):
    __slots__ = ("op", "left", "right")

    def __init__(self, op="", left=None, right=None, **kw):
        super().__init__(**kw)
        self.op = op
        self.left = left
        self.right = right


class UnaryOp(Expression):
    __slots__ = ("op", "operand")

    def __init__(self, op="", operand=None, **kw):
        super().__init__(**kw)
        self.op = op
        self.operand = operand


class LayerRef(Expression):
    __slots__ = ("name",)

    def __init__(self, name="", **kw):
        super().__init__(**kw)
        self.name = name


class NumberLiteral(Expression):
    __slots__ = ("value", "_number_text")

    def __init__(self, value=0, **kw):
        super().__init__(**kw)
        self.value = value
        self._number_text = None


class StringLiteral(Expression):
    __slots__ = ("value",)

    def __init__(self, value="", **kw):
        super().__init__(**kw)
        self.value = value


class FuncCall(Expression):
    __slots__ = ("name", "args")

    def __init__(self, name="", args=None, **kw):
        super().__init__(**kw)
        self.name = name
        self.args = args or []


class EdgeDirectedLayer(Expression):
    """One explicitly selected input of an INTERNAL, EXTERNAL or ENCLOSURE check."""

    __slots__ = ("mode", "layer")

    def __init__(self, mode, layer, **kw):
        super().__init__(**kw)
        self.mode = mode
        self.layer = layer


class BracketExpr(Expression):
    __slots__ = ("items",)

    def __init__(self, items=None, **kw):
        super().__init__(**kw)
        self.items = items or []


class Constraint(AstNode):
    __slots__ = ("op", "value")

    def __init__(self, op="", value=None, **kw):
        super().__init__(**kw)
        self.op = op
        self.value = value


class ConstrainedExpr(Expression):
    __slots__ = ("expr", "constraints", "modifiers")

    def __init__(self, expr=None, constraints=None, modifiers=None, **kw):
        from .modifiers import legacy_modifiers
        super().__init__(**kw)
        self.expr = expr
        self.constraints = constraints or []
        self.modifiers = legacy_modifiers(modifiers or ())

    @property
    def modifier_nodes(self):
        from .modifiers import modifier_nodes
        return modifier_nodes(self.modifiers or ())


class DRCOp(Expression):
    __slots__ = ("op", "operands", "constraints", "modifiers", "_modifier_sites")

    def __init__(self, op="", operands=None,
                 constraints=None, modifiers=None, **kw):
        from .modifiers import legacy_modifiers
        super().__init__(**kw)
        self.op = op
        self.operands = operands or []
        self.constraints = constraints or []
        self.modifiers = legacy_modifiers(modifiers or ())
        self._modifier_sites = ()

    def modifier_site(self, index):
        return self._modifier_sites[index] if 0 <= index < len(self._modifier_sites) else self

    @property
    def modifier_nodes(self):
        from .modifiers import modifier_nodes
        return modifier_nodes(self.modifiers or ())


class VarRef(AstNode):
    __slots__ = ("name",)

    def __init__(self, name="", **kw):
        super().__init__(**kw)
        self.name = name


class ErrorNode(AstNode):
    __slots__ = ("message", "skipped_text")

    def __init__(self, message="", skipped_text="", **kw):
        super().__init__(**kw)
        self.message = message
        self.skipped_text = skipped_text


class IfExpr(AstNode):
    __slots__ = ("condition", "then_body", "elseifs", "else_body")

    def __init__(self, condition=None, then_body=None,
                 elseifs=None, else_body=None, **kw):
        super().__init__(**kw)
        self.condition = condition
        self.then_body = then_body or []
        self.elseifs = elseifs or []
        self.else_body = else_body or []


# Canonical aliases requested in instruct.md.
SVRFDocument = Program
LayerDefinitionNode = LayerDef
LayerAssignmentNode = LayerAssignment
RuleCheckNode = RuleCheckBlock
VariableNode = VariableDef
IncludeNode = Include
DirectiveNode = Directive
ConnectNode = Connect
MacroDefinitionNode = DMacro
MacroCallNode = MacroCall
OperationNode = DRCOp
IdentifierNode = LayerRef
NumberNode = NumberLiteral
StringNode = StringLiteral
FunctionCallNode = FuncCall
UnaryOpNode = UnaryOp
BinaryOpNode = BinaryOp
ConstraintNode = Constraint
