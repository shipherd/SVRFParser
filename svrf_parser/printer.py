"""AST Pretty-Printer: converts AST nodes back to SVRF text.

Used for round-trip testing: parse -> print -> re-parse -> compare.
Not intended to reproduce original formatting exactly, only semantic equivalence.
"""

import re
from decimal import Decimal

from . import ast_nodes as ast
from . import dfm_or, dfm_or_edge
from .command_dictionary import NAMED_DIRECTIVES, PRECISION_HEADS
from .database_units import PrecisionArguments
from .dfm_spec_parser import _VARIANTS as DFM_SPEC_VARIANTS
from .layout_cell_lists import HEADS as CELL_LIST_HEADS
from .layout_edits import HEADS as LAYOUT_EDIT_HEADS
from . import device_layers, typed_directives
from .text_controls import LAYERS as TEXT_LAYER_HEADS, DEPTHS as TEXT_DEPTH_HEADS
from .layout_preservation import HEADS as PRESERVATION_HEADS
from .layout_exceptions import HEADS as EXCEPTION_HEADS
from .result_magnification import HEADS as RESULT_CONTROL_HEADS
from .layout_inputs import HEADS as LAYOUT_INPUT_HEADS, SOURCE_PATH
from .result_limits import HEADS as RESULT_LIMIT_HEADS
from .virtual_connect import HEADS as VIRTUAL_HEADS
from .result_reporting import HEADS as RESULT_REPORTING_HEADS
from .rule_selection import HEADS as RULE_SELECTION_HEADS
from .results_database import HEADS as RESULTS_DATABASE_HEADS
from .layout_windows import HEADS as WINDOW_HEADS, LAYER_HEADS as LAYER_WINDOW_HEADS
from .dimensional_operands import OPS as DIMENSIONAL_OPS, implicit_layer
from .keywords import _CONNECT_RESERVED_NAMES
from .modifiers import NamedModifier, QuotedScalar, as_modifier
from .name_syntax import SpelledName, decimal_layer
from .operation_schema import SELECTION_CONTRACTS, SCALAR_SELECTION_MEASURES
from .pattern_match import PATTERN_OPTIONS
from .svrf_spec import PARSER_SPEC

_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _size_with_distance(node):
    if (not isinstance(node, ast.DRCOp) or node.op != "SIZE" or len(node.operands) != 1
            or node.constraints or not node.modifiers):
        return False
    by = node.modifiers[0]
    if not isinstance(by, tuple) or len(by) != 2 or by[0] != "BY":
        return False
    distance = by[1]
    return isinstance(distance, ast.NumberLiteral) or (
        isinstance(distance, ast.LayerRef) and distance.name != "POLYGON")


class SvrfPrinter:
    """Emit SVRF text from AST nodes."""

    def emit(self, node):
        """Dispatch to the appropriate emit method."""
        method = '_emit_' + type(node).__name__
        fn = getattr(self, method, None)
        if fn:
            return fn(node)
        return f"/* unknown {type(node).__name__} */"

    @staticmethod
    def _quote(value):
        escaped = str(value).replace('\\', '\\\\').replace('"', '\\"')
        escaped = escaped.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
        return '"' + escaped + '"'

    def _name(self, name):
        if isinstance(name, SpelledName):
            return name.spelling
        if name == name.upper() and re.fullmatch(r"[A-Z_][A-Z0-9_.]*", name):
            return name
        return self._quote(name)

    def _statement(self, node):
        # A bare MASK at statement start is read as a directive, not a layer.
        if isinstance(node, ast.LayerRef) and node.name == "MASK":
            return "(" + self.emit(node) + ")"
        if isinstance(node, ast.BinaryOp):
            # A bare '=' at statement level would reparse as a layer definition.
            if node.op == "=":
                return "[" + self.emit(node) + "]"
            return self._emit_BinaryOp(node, statement=True)
        if isinstance(node, ast.ConstrainedExpr):
            return self._emit_ConstrainedExpr(node, statement=True)
        return self.emit(node)

    def _operand(self, node, *, statement=False):
        if isinstance(node, ast.LayerRef):
            # Quoting a whole qualified operand would make it a StringLiteral.
            if ":" in node.name and not isinstance(node.name, SpelledName):
                parts = re.split(r"(::?)", node.name)
                for i in range(2, len(parts), 2):
                    parts[i] = self._connect_name(parts[i], node)
                return "".join(parts)
            if statement:
                return self._statement(node)
        text = self.emit(node)
        if isinstance(node, (ast.BinaryOp, ast.ConstrainedExpr, ast.DRCOp)):
            return f"({text})"
        return text

    def _scalar_field(self, node):
        text = self._operand(node)
        return f"({text})" if text.startswith(("+", "-")) else text

    # ---- Program ----

    def _emit_Program(self, node):
        lines = []
        for stmt in node.statements:
            lines.append(self._statement(stmt))
        return '\n'.join(lines)

    def _emit_DeviceAuxLayers(self, node):
        return " ".join(f"<{self._name(name)}>" for name in node.layers)

    def _emit_PexThickness(self, node):
        head = f"PEX THICKNESS {self.emit(node.layer)} {node.kind}"
        if node.kind == "NOMINAL":
            return head + " " + self._operand(node.value)
        if node.ronly:
            head += " RONLY"
        return "\n".join([head + " [", *("  " + self.emit(s) for s in node.body), "]"])

    def _emit_EquationName(self, node):
        return node.name

    def _emit_DfmSizeName(self, node):
        return getattr(node.name, "spelling", node.name)

    def _emit_DfmPropertyLabel(self, node):
        return self._quote(node.name)

    def _emit_EquationAssignment(self, node):
        return self.emit(node.target) + " = " + self.emit(node.value)

    def _emit_EquationProperty(self, node):
        return "PROPERTY " + ", ".join(map(self.emit, node.names))

    def _emit_PropertyDeclaration(self, node):
        return node.keyword + " " + ", ".join(map(self._name, node.properties))

    def _emit_OperationClause(self, node):
        return node.text

    def _emit_TvfScript(self, node):
        return node.content

    # ---- Preprocessor ----

    def _emit_Define(self, node):
        if node.value is not None:
            return f"#DEFINE {self._control_name(node.name)} {node.value}"
        return f"#DEFINE {self._control_name(node.name)}"

    def _control_name(self, value):
        if value.startswith("$"):
            env = value[1:]
            return "$" + (env if not env or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env) else self._quote(env))
        return self._name(value)

    def _emit_IfDef(self, node):
        parts, stack = [], [node]
        while stack:
            item = stack.pop()
            if isinstance(item, ast.IfDef):
                header = item.directive+" "+self._control_name(item.name)
                parts.append(header+" "+item.value if item.value else header)
                if isinstance(item, ast.GridDirectionChoice):
                    stack.extend(reversed(item.rows))
                stack.append("#ENDIF")
                if item.else_body:
                    stack.extend(reversed(item.else_body))
                    stack.append("#ELSE")
                stack.extend(reversed(item.then_body))
            else:
                parts.append(item if isinstance(item, str) else self._statement(item))
        return '\n'.join(parts)

    _emit_IfDefExp = _emit_IfDef
    _emit_GridDirectionChoice = _emit_IfDef

    def _emit_DfmFormulaChoice(self, node):
        return "\n"+self._emit_IfDef(node)+"\n"

    def _emit_Include(self, node):
        keyword = "#INCLUDE" if getattr(node, "preprocessor", False) else "INCLUDE"
        return f'{keyword} {self._quote(node.path)}'

    def _emit_EncryptedBlock(self, node):
        return f"{node.directive}\n{node.content}\n#ENDCRYPT"

    # ---- Layer Definitions ----

    def _emit_LayerDef(self, node):
        nums = ' '.join(self._quote(n) if isinstance(n, QuotedScalar) else self._name(n) if isinstance(n, str)
                        else str(n) for n in node.numbers)
        name = self._quote(node.name) if isinstance(node.name, QuotedScalar) or node.name in {"MAP", "RESOLUTION", "DIRECTORY"} else self._name(node.name)
        return f"LAYER {name} {nums}"

    def _emit_LayerMap(self, node):
        def selector(value):
            return ' '.join(self.emit(c) for c in value) if isinstance(value, list) else str(value)
        text = f"LAYER MAP {selector(node.gds_num)} {node.map_type} {selector(node.type_num)} {node.internal_num}"
        return text if node.target_texttype is None else f"{text} {node.target_texttype}"

    def _emit_VariableDef(self, node):
        values = "ENVIRONMENT" if node.environment else ' '.join(self.emit(value) for value in node.values)
        return f"VARIABLE {self._name(node.name)} {values}".rstrip()

    # ---- Directive ----

    def _emit_DfmSpec(self, node):
        parts = ["DFM SPEC " + node.kind]
        if node.variant:
            parts.append(node.variant)
        quote = node.kind == "OPTIMIZE" or (node.kind, node.variant) == ("VIA", "REDUNDANCY COUNT") or (
            not node.variant and node.name in DFM_SPEC_VARIANTS)
        if node.kind == "FILL" and (node.variant == "GUIDE" or not node.variant and node.name == "GUIDE"):
            quote = True
        parts.append(self._quote(node.name) if quote else self._name(node.name))
        parts.extend(self.emit(argument) for argument in node.arguments)
        return '\n'.join([' '.join(parts)] + [self.emit(clause) for clause in node.body])

    def _emit_LocalSvrf(self, node):
        inputs = ' '.join(self._name(name) + ("(NODAL)" if nodal else "") for name, nodal in node.inputs)
        outputs = ' '.join(map(self._name, node.outputs))
        header = f"DFM SPEC SVRF {self._name(node.name)} ({inputs} : {outputs})"
        if node.variables:
            defaults = (self._name(key) + (" = " + self.emit(v) if v is not None else "") for key, v in node.variables)
            header += " VARIABLES [" + " ".join(defaults) + "]"
        return '\n'.join([header + (" [/*" if node.wrapped else " ["), *map(self._statement, node.body),
                          ("*/]" if node.wrapped else "]") + (" CENTER" if node.center else "")])

    def _emit_DfmClause(self, node):
        head = node.keywords[0] if node.keywords else ""
        if node.arguments and (head in {"XOR_MARKER", "PUZZLE_BOX_MARKER"}
                               or PATTERN_OPTIONS.get(head) in {"marker_layer", "optional_layer"}):
            return node.keywords[0] + "(" + self.emit(node.arguments[0]) + ")"
        emit = self._scalar_field if head in {"POLYFILL", "RECTFILL", "ARRAYFILL", "STRETCHFILL", "OUTPUT"} else self.emit
        return ' '.join([*node.keywords, *map(emit, node.arguments)])

    def _emit_PatternMapEntry(self, node):
        pattern = self.emit(node.pattern)
        return pattern if node.layout is None else pattern + " (" + self.emit(node.layout) + ")"

    def _emit_RdbDestination(self, node):
        return node.kind if node.value is None else self._quote(node.value)

    def _emit_RdbDefLayerMap(self, node):
        obj = node.object_type + (":" + self.emit(node.mask) if node.mask is not None else "")
        return " ".join(["LAYERMAP", self.emit(node.output), obj, self.emit(node.layer)])

    def _emit_RdbDefPoint(self, node):
        return "(" + self.emit(node.x) + " " + self.emit(node.y) + ")"

    def _emit_RdbAsciiTemplate(self, node):
        return "FILE " + self._quote(node.value) if node.kind == "FILE" else node.value

    def _emit_RdbAsciiSpec(self, node):
        parts = ["PRIORITY", *node.priority] if node.priority else []
        if node.dbu:
            parts.append("DBU")
        return " ".join([*parts, "FORMAT", self.emit(node.template), *map(self._grouped_layer, node.layers), ";"])

    def _emit_RdbLayoutHeader(self, node):
        return "DFM RDB " + node.format + " " + self.emit(node.destination)

    def _emit_RdbLayoutChoice(self, node):
        return self.emit(node.selector)

    def _grouped_layer(self, node, *, group_signed=False):
        text = self.emit(node)
        if isinstance(node, (ast.LayerRef, ast.StringLiteral, ast.NumberLiteral)) and not (group_signed and text.startswith(("+", "-"))):
            return text
        return "(" + text + ")"

    def _emit_RdbLayerMapping(self, node):
        return " ".join([self._grouped_layer(node.layer), *(self.emit(n) for n in (node.number, node.datatype) if n is not None)])

    def _emit_BracketExpr(self, node):
        return '[' + ' '.join(self.emit(item) for item in node.items) + ']'

    def _emit_RatioReport(self, node):
        return " ".join(["RDB ONLY" if node.only else "RDB", self.emit(node.destination), *map(self.emit, node.fields)])

    def _emit_RatioInput(self, node):
        parts = ["OVER"] if node.over else []
        parts.append(self._operand(node.layer))
        if node.scale is not None:
            parts.extend(("SCALE BY", self._operand(node.scale)))
        if node.mode:
            parts.append(node.mode)
        return " ".join(parts)

    def _emit_RatioReportLayer(self, node):
        text = self.emit(node.layer)
        return text if node.maximum is None else text + " MAXIMUM " + self._operand(node.maximum)

    def _emit_PercLoad(self, node):
        return '\n'.join(['PERC LOAD ' + self._name(node.function)] + [self.emit(item) for item in node.body])

    def _emit_PercGroup(self, node):
        return '(' + ' '.join(self.emit(item) for item in node.items) + ')'

    def _emit_DatabaseSelection(self, node):
        return "[" + " ".join(map(self.emit, node.options)) + "]"

    def _emit_DatabaseAnnotation(self, node):
        return f"ANNOTATE [{self.emit(node.name)} = {self.emit(node.value)}]"

    def _emit_Directive(self, node):
        parts = list(node.keywords)
        if tuple(parts) in typed_directives.drc_recon.HEADS and parts[-1] == "CHECK":
            return " ".join([*parts, *(arg.value if typed_directives.drc_recon.bare_check_set(arg)
                                       else self.emit(arg) for arg in node.arguments)])
        if tuple(parts) == typed_directives.erc_paths.PATHCHK and node.arguments:
            condition, *options = node.arguments
            return " ".join([*parts, self._path_condition(condition), *map(self.emit, options)])
        if tuple(parts) in typed_directives.pex_temperature.HEADS:
            return " ".join([*parts, *(self._scalar_field(arg) for arg in node.arguments)])
        if tuple(parts) in typed_directives.pex_fill_model.HEADS:
            return " ".join([*parts, *(self._operand(arg) for arg in node.arguments)])
        if tuple(parts) in typed_directives.dfm_spec_contour.HEADS:
            return " ".join([*parts, *(self.emit(arg) if isinstance(arg, ast.GeometryOption) else self._grouped_layer(arg)
                                       for arg in node.arguments)])
        if typed_directives.typed(tuple(parts), node.arguments):
            return " ".join([*parts, *(a if isinstance(a, str) else self.emit(a) for a in node.arguments)])
        if parts == ["LITHO", "FILE"]:
            name, body = node.arguments
            spelling = name.value if name.source_text == name.value else self.emit(name)
            return "LITHO FILE " + spelling + " " + self.emit(body)
        if tuple(parts) == SOURCE_PATH:
            return " ".join(parts) + "".join(
                "\n" + self.emit(f) if isinstance(f, ast.Include) else
                " " + (self._quote(f) if isinstance(f, QuotedScalar) else f) for f in node.arguments)
        if tuple(parts) in LAYOUT_INPUT_HEADS:
            return " ".join(parts) + "".join(("\n" if isinstance(f, ast.Include) else " ") + self._operand(f) for f in node.arguments)
        if parts == ["MASK", "SVDB", "DIRECTORY"]:
            return self._geometry_arguments(" ".join(parts), node.arguments)
        if tuple(parts) in RULE_SELECTION_HEADS:
            text = " ".join(parts)
            for f in node.arguments:
                raw = f.source_text
                preserve = ((isinstance(f, ast.StringLiteral) and raw == f.value) or
                            (isinstance(f, ast.LayerRef) and raw and raw.upper() == f.name))
                spelling = raw if preserve else self.emit(f)
                option = parts[0] == "ERC" and isinstance(f, ast.GeometryOption)
                if option and f.line == node.line and f.end_line != node.line:
                    spelling = spelling.replace(" ", "\n", 1)
                text += ("\n" if option and f.line != node.line else " ") + spelling
            return text
        if tuple(parts) in RESULTS_DATABASE_HEADS or tuple(parts) in RESULT_REPORTING_HEADS:
            return " ".join(parts) + "".join(("\n" if isinstance(arg, ast.Include) else " ") + self.emit(arg) for arg in node.arguments)
        if tuple(parts) in EXCEPTION_HEADS or tuple(parts) in RESULT_CONTROL_HEADS or tuple(parts) in RESULT_LIMIT_HEADS:
            return " ".join([*parts, *(self._operand(arg) for arg in node.arguments)])
        if tuple(parts) in TEXT_DEPTH_HEADS:
            return " ".join([*parts, *(self._operand(arg) for arg in node.arguments)])
        if tuple(parts) in LAYER_WINDOW_HEADS or tuple(parts) in TEXT_LAYER_HEADS:
            return " ".join([*parts, *(self.emit(arg) if isinstance(arg, ast.GeometryOption) else self._grouped_layer(arg)
                                       for arg in node.arguments)])
        if (tuple(parts) in VIRTUAL_HEADS or tuple(parts) in CELL_LIST_HEADS or tuple(parts) in WINDOW_HEADS
                or tuple(parts) in PRESERVATION_HEADS or tuple(parts) in LAYOUT_EDIT_HEADS):
            return " ".join([*parts, *(self.emit(arg) for arg in node.arguments)])
        named = " ".join(parts) in NAMED_DIRECTIVES
        if parts == ["TVF", "FUNCTION"] and node.arguments:
            name = node.arguments[-2]
            return " ".join([*parts, *node.arguments[:-2], self._quote(name) if name in {"EDGE", "ERROR"} else self._name(name),
                             node.arguments[-1]])
        if parts[:1] == ["#PRAGMA"]:
            return " ".join([*parts, *(self._quote(arg) for arg in node.arguments)])
        is_description = (node.keywords == ['@'])
        precision = tuple(parts) in PRECISION_HEADS
        for i, a in enumerate(node.arguments):
            if precision and isinstance(node.arguments, PrecisionArguments):
                field = node.arguments.field(i)
                if isinstance(field, ast.NumberLiteral):
                    parts.append(self.emit(field))
                    continue
            if isinstance(a, ast.Include) and a.embedded:
                parts.append('\n' + self.emit(a))
                continue
            if isinstance(a, ast.AstNode):
                value = self.emit(a)
                parts.append("(" + value + ")" if isinstance(a, ast.Expression) and
                             not isinstance(a, (ast.UnaryOp, ast.StringLiteral)) else value)
            elif isinstance(a, str):
                if node.keywords == ["#UNDEFINE"] and len(parts) == 1:
                    parts.append(self._control_name(a))
                elif (precision or named and a and not any(c.isspace() for c in a)) and not isinstance(a, QuotedScalar):
                    parts.append(a)
                elif is_description:
                    # Description text is not quoted
                    parts.append(a)
                elif not isinstance(a, QuotedScalar) and a.startswith("[") and a.endswith("]"):
                    parts.append(a)
                elif isinstance(a, QuotedScalar) or a != a.upper() or ' ' in a or '.' in a or '/' in a or '\\' in a:
                    parts.append(self._quote(a))
                else:
                    parts.append(a)
            else:
                parts.append(str(a))
        result = ' '.join(parts)
        if node.property_block:
            result += '\n' + self.emit(node.property_block)
        return result

    # ---- Layer Assignment ----

    def _emit_LayerAssignment(self, node):
        expr_str = self.emit(node.expression) if node.expression else ''
        return f"{self._name(node.name)} = {expr_str}"

    # ---- Rule Check Block ----

    def _emit_RuleCheckBlock(self, node):
        spelling = node.name.spelling if isinstance(node.name, SpelledName) else self._name(node.name)
        parts = [f"{spelling} {{"]
        if node.description:
            for line_segs in node.description:
                parts.append(f"  @ {self._emit_desc_line(line_segs)}")
        for s in node.body:
            parts.append(f"  {self._statement(s)}")
        parts.append("}")
        return '\n'.join(parts)

    def _emit_desc_line(self, segments):
        """Emit a description line from a list of str/VarRef segments."""
        parts = []
        for seg in segments:
            if isinstance(seg, ast.VarRef):
                parts.append(f"^{seg.name}")
            else:
                parts.append(seg)
        return ' '.join(parts)

    # ---- Connectivity ----

    def _connect_name(self, name, site):
        if decimal_layer(name, site) is not None:
            return name
        if name in _CONNECT_RESERVED_NAMES:
            return self._quote(name)
        return self._name(name)

    def _emit_Connect(self, node):
        keyword = "SCONNECT" if node.soft else "CONNECT"
        parts = [keyword] + [self._connect_name(layer, node.layer_site(i)) for i, layer in enumerate(node.layers)]
        if node.via_layer is not None:
            parts.extend(["BY", self._connect_name(node.via_layer, node.via_site())])
        if node.link_name is not None:
            parts.extend(["LINK", self._quote(node.link_name)])
        if node.abut_also:
            parts.extend(["ABUT", "ALSO"])
        return ' '.join(parts)

    # ---- Device ----

    def _emit_Device(self, node):
        parts = ["DEVICE"]
        element = node.device_type or node.device_name
        if element:
            name = self._quote(element) if element == "LAYER" else self._name(element)
            if node.device_type and node.device_name:
                name += f"({self._name(node.device_name)})"
            parts.append(name)
        if node.seed_layer:
            parts.append(self._name(node.seed_layer))
        for pin in node.pins:
            if isinstance(pin, tuple) and len(pin) == 2:
                name = self._name(pin[0])
                parts.append(f"{name}({self._name(pin[1])})" if pin[1] is not None else name)
            else:
                parts.append(str(pin))
        for layer in node.aux_layers:
            parts.append(f"<{self._name(layer)}>")
        for group in node.swap_lists:
            pins = ("[" + " ".join(map(self._name, g)) + "]" for g in group) if isinstance(group[0], list) else map(self._name, group)
            parts.append("(" + " ".join(pins) + ")")
        if node.connection_mode:
            parts.extend(("BY", node.connection_mode))
        if node.cmacro:
            parts.append("CMACRO")
            parts.append(self._name(node.cmacro))
            for a in node.cmacro_args:
                parts.append(self._operand(a) if isinstance(a, ast.AstNode) else getattr(a, "spelling", str(a)))
        for kind, name in node.netlist_options:
            parts.extend(("NETLIST", kind, self._name(name)))
        if node.text_model_layer:
            parts.extend(("TEXT MODEL LAYER", self._name(node.text_model_layer)))
        if node.text_property_layers:
            parts.append("TEXT PROPERTY LAYER")
            parts.extend(map(self._name, node.text_property_layers))
        if node.signature:
            key, layers = node.signature
            parts.extend(("SIGNATURE", "?" if key is None else self._quote(key), *map(self._name, layers)))
        if node.template:
            parts.extend(("TEMPLATE", self._name(node.template)))
        if node.property_specification is not None:
            parts.append(self.emit(node.property_specification))
        parts.extend(f"<{self._name(layer.name)}>" for layer in node.annotation_layers)
        annotation = node.annotation_program
        if annotation is not None:
            parts.append(self.emit(annotation) if annotation.properties or annotation.body or annotation.controls else "[]")
        return ' '.join(parts)

    def _emit_DeviceParameters(self, node):
        return "[" + " ".join(self.emit(v) for v in node.values) + "]"

    # ---- DMacro ----

    def _emit_DMacro(self, node):
        params = ' '.join(self._name(param) for param in node.params)
        if params:
            header = f"DMACRO {self._name(node.name)} {params} {{"
        else:
            header = f"DMACRO {self._name(node.name)} {{"
        parts = [header]
        for s in node.body:
            parts.append(f"  {self._statement(s)}")
        parts.append("}")
        return '\n'.join(parts)

    def _emit_MacroCall(self, node):
        args = ' '.join(self._operand(a) if isinstance(a, ast.AstNode) else str(a) for a in node.arguments)
        if node.kind == "FMACRO":
            return f"FMACRO {self._name(node.name)}({args})"
        return f"{node.kind} {self._name(node.name)} {args}".rstrip()

    def _emit_MacroNumericArgument(self, node):
        return "(" + self.emit(node.expression) + ")"

    # ---- Property Block ----

    def _emit_DeviceDebug(self, node):
        cell = f"CELL={self._quote(node.cell.value)} " if node.cell else ""
        ranges = [self.emit(low) + ("-" + self.emit(high) if high else "") for low, high in node.ranges]
        return "DEBUG " + cell + ", ".join(ranges)

    def _emit_DeviceSelect(self, node):
        return "SELECT " + ", ".join(self._name(layer.name) for layer in node.layers)

    def _emit_PropertyBlock(self, node):
        props = ', '.join(map(self._name, node.properties))
        controls = "".join(self.emit(control) + "\n" for control in node.controls)
        parts = [f"[{controls}PROPERTY {props}"]
        for s in node.body:
            parts.append(f"  {self.emit(s)}")
        parts.append("]")
        return '\n'.join(parts)

    # ---- Misc Statements ----

    def _emit_Group(self, node):
        from .rule_groups import field_spelling

        def spell(value, site):
            if site is not node and site.source_text:
                return field_spelling(site.source_text)
            if not isinstance(value, QuotedScalar) and re.fullmatch(r"[A-Z0-9_.:*?$+-]+", value):
                return value
            return self._quote(value)
        return " ".join(["GROUP", spell(node.name, node.name_site()),
                         *(spell(m, node.member_site(i)) for i, m in enumerate(node.members))])

    def _emit_Attach(self, node):
        return "ATTACH " + " ".join(self._connect_name(v, node.layer_site(i))
                                   for i, v in enumerate((node.layer, node.net)) if v)

    def _emit_TraceProperty(self, node):
        args = ' '.join(self.emit(a) if isinstance(a, ast.AstNode) else
                        self._quote(a) if isinstance(a, QuotedScalar) else str(a) for a in node.args)
        return f"TRACE PROPERTY {node.device} {args}".rstrip()

    def _emit_DevicePinMapping(self, node):
        return self.emit(node.builtin_pin) + "=" + self.emit(node.user_pin)

    def _emit_FilterProperty(self, node):
        text = self.emit(node.property_name)
        if node.parameter:
            text += "(" + self.emit(node.parameter) + ")"
        return " ".join([text, *map(self.emit, node.constraints)])

    def _emit_ReductionCheck(self, node):
        text = self.emit(node.property_name)
        if node.parameter:
            text += "(" + self.emit(node.parameter) + ")"
        if node.operator:
            text += " " + node.operator
        return text + " " + self.emit(node.value) if node.value else text

    def _emit_TraceName(self, node):
        return node.name

    def _emit_DeviceSelector(self, node):
        text = self.emit(node.component_type)
        return text if node.component_subtype is None else text + "(" + self.emit(node.component_subtype) + ")"

    def _emit_TraceField(self, node):
        if node.kind == "COMPUTATION":
            return node.value
        key = "" if node.kind in {"SOURCE", "LAYOUT", "TOLERANCE1", "TOLERANCE2", "EXTRA"} else node.kind
        value = (node.value.name if isinstance(node.value, ast.VarRef) else self.emit(node.value)) if node.value else ""
        if node.parameter is not None:
            value += "(" + self.emit(node.parameter) + ")"
        return " ".join(x for x in (key, value) if x)

    # ---- Expressions ----

    def _emit_BinaryOp(self, node, *, statement=False):
        if node.op == "?:" and isinstance(node.right, ast.BinaryOp) and node.right.op == ":":
            parts = []
            while isinstance(node,ast.BinaryOp) and node.op=="?:" and isinstance(node.right,ast.BinaryOp) and node.right.op==":":
                parts.extend((self._operand(node.left, statement=statement)," ? ",self.emit(node.right.left)," : "))
                statement = False
                node = node.right.right
            parts.append(self._operand(node))
            return "".join(parts)
        if node.op in _ARITHMETIC and isinstance(node.left,ast.BinaryOp) and node.left.op==node.op:
            # Pratt already groups a left-associative chain this way. Keep right operands grouped.
            op, tail = node.op, []
            while isinstance(node,ast.BinaryOp) and node.op==op:
                tail.append(node.right)
                node=node.left
            return (" "+op+" ").join([self._operand(node, statement=statement), *map(self._operand, reversed(tail))])
        left = self._operand(node.left, statement=statement and node.op != "STAMP") if node.left else ''
        right = self._operand(node.right) if node.right else ''
        if node.op == "STAMP":
            return "STAMP " + left + (" BY " + right if node.right else "")
        return f"{left} {node.op} {right}"

    def _emit_UnaryOp(self, node):
        if node.op in SCALAR_SELECTION_MEASURES:
            return node.op + "(" + self.emit(node.operand) + ")"
        if node.op == "NOT" and (getattr(node.operand, "op", None) in SCALAR_SELECTION_MEASURES or
                                 isinstance(node.operand, ast.FuncCall) and node.operand.name in SCALAR_SELECTION_MEASURES):
            return "NOT (" + self.emit(node.operand) + ")"
        operand = self._operand(node.operand) if node.operand else ''
        return f"{node.op} {operand}"

    def _emit_LayerRef(self, node):
        return getattr(node.name, "spelling", node.name)

    def _emit_NumberLiteral(self, node):
        value = node.value
        text = str(value)
        raw = node._number_text
        # A rounded spelling can turn an invalid fractional count into a
        # legal integer. Never restore a stale token after an AST edit.
        if (type(value) is float and value and raw and raw != text
                and float(raw) == abs(value) and Decimal(raw) != Decimal(text).copy_abs()):
            return ("-" if value < 0 else "") + raw
        return text

    def _emit_StringLiteral(self, node):
        return self._quote(node.value)

    def _emit_CellFilter(self, node):
        return " ".join([node.kind, *map(self._operand, node.arguments)])

    def _emit_DensityDimensions(self, node):
        return self._geometry_arguments(node.kind, node.values)

    def _emit_DensityOptions(self, node):
        return " ".join(map(self._emit_modifier, node.modifiers))

    def _emit_GeometryOption(self, node):
        if node.kind in {"INSTANCE_SUFFIX", "NET_PREFIX", "MAXIMUM WARNINGS", "INSIDE OF CELL"}:
            return " ".join([node.kind, *map(self.emit, node.arguments)])
        if node.kind in {"LOCATE","IGNORE"}:
            return " ".join([node.kind, *map(self._grouped_layer, node.arguments)])
        if (node.kind in {"SPACE", "SPACEX", "SPACEY", "SPACEXY"} and node.arguments
                and isinstance(node.arguments[-1], ast.UnaryOp)):
            return self._geometry_arguments(node.kind, node.arguments[:-1]) + " " + self._grouped_layer(node.arguments[-1])
        return self._geometry_arguments(node.kind, node.arguments)

    def _emit_EnclosureSide(self, node):
        spacing = self._scalar_field(node.spacing)
        return spacing + " " + self.emit(node.metric) if node.metric else spacing

    def _emit_LayoutTextEdit(self, node):
        return self._quote(node.delimiter.join(("", node.search, node.replacement, node.flags)))

    def _emit_LayoutInputFile(self, node):
        parts = [self.emit(node.path)]
        for option in node.options:
            if option.kind != "PREC":
                parts.append(self.emit(option))
                continue
            # Bare names can start another option or the next filename.
            parts.append(option.kind)
            for value in option.arguments:
                parts.append(self._scalar_field(value) if isinstance(value, ast.NumberLiteral)
                             else f"({self.emit(value)})")
        return " ".join(parts)

    def _emit_ReportWarningLimit(self, node):
        return " ".join(([node.warning_type] if node.warning_type else []) +
                        [self._scalar_field(v) for v in (node.maximum, node.max_labels) if v is not None])

    def _emit_TransitionClause(self, node):
        return " ".join(([node.kind] if node.kind else []) + [self._scalar_field(x) for x in node.arguments])

    def _emit_PathBreakCell(self, node):
        return self.emit(node.cell) + "(" + " ".join(map(self.emit, node.nets)) + ")"

    def _path_condition(self, node):
        if isinstance(node, ast.BinaryOp) and node.op in {"&&", "||"}:
            return " ".join((self._path_condition(node.left), node.op, self._path_condition(node.right)))
        if isinstance(node, ast.UnaryOp) and node.op == "NOT":
            return "!" + self._operand(node.operand)
        return self._operand(node)

    def _emit_DefectRadius(self, node):
        return self._geometry_arguments("S", [node.value]) + (" OUTPUT" if node.output is not None else "")

    def _emit_SizeRestriction(self, node):
        text = node.kind + " " + self._operand(node.layer)
        if node.step is not None:
            text += " STEP " + self._operand(node.step)
        return text

    def _emit_EdgeDirectedLayer(self, node):
        opening, closing = ("[", "]") if node.mode == "positive" else ("(", ")")
        return opening + self.emit(node.layer) + closing

    def _dimension_input(self, node):
        text = self.emit(node)
        return "(" + text + ")" if implicit_layer(node) else text

    def _emit_DfmLayerDerivation(self, node):
        return self.emit(node.layer) + ":" + node.kind

    def _emit_DfmPropertyDefinition(self, node):
        text = "[" + self.emit(node.name) + " = " + self.emit(node.expression) + "]"
        if node.negated:
            text += " !"
        for bound in node.constraints:
            text += " " + self.emit(bound)
        if node.absolute:
            text += " ABSOLUTE"
            if node.tolerance is not None:
                text += " " + self._operand(node.tolerance)
        return text

    def _emit_DfmSelectClause(self, node):
        return " ".join(["SELECT", self.emit(node.target), *(["NOMULTI"] if node.nomulti else []),
                         *map(self.emit, node.properties)])

    def _emit_AnalyzeFormula(self, node):
        return " ".join(["["+self.emit(node.expression)+"]", *map(self.emit,node.constraints)])

    def _geometry_arguments(self, kind, arguments):
        pieces, after_control = [kind], False
        for value in arguments:
            control = isinstance(value, ast.IfDef)
            pieces.extend(("\n" if control or after_control else " ", self._scalar_field(value)))
            after_control = control
        if after_control:
            pieces.append("\n")
        return "".join(pieces)

    def _emit_DensityReport(self, node):
        filename = self._quote(node.destination) if isinstance(node.destination, QuotedScalar) else node.destination
        return node.kind + (" ONLY " if node.only else " ") + filename

    def _emit_DensityFile(self, node):
        name = node.parameter_block
        return "FILE " + (node.inline_text if name is None else self._quote(name) if isinstance(name, QuotedScalar) else name)

    def _emit_VoltageLayer(self, node):
        parts = [self._operand(node.layer)]
        if node.mode:
            parts.extend([node.mode, *map(self.emit, node.properties)])
        return ("> " if node.lower_priority else "") + " ".join(parts)

    def _emit_VoltageParameters(self, node):
        args = (node.net_layer, node.min_property, node.min_default, node.max_property, node.max_default, node.sync_property)
        return " ".join(["DVPARAMS", *map(self._operand, args), *map(self.emit, node.constraints)])

    def _emit_VoltageOption(self, node):
        return " ".join([node.kind, *map(self._operand, node.arguments)])

    def _emit_FuncCall(self, node):
        if node.name == "WINDOWS" and node.args:
            if isinstance(node.args[0], ast.GeometryOption) and node.args[0].kind == "WINDOW_ROW":
                rows = ("<" + " ".join(map(self.emit, row.arguments)) + ">" for row in node.args)
                return "WINDOWS(" + " ".join(rows) + ")"
            if len(node.args) == 2 and isinstance(node.args[1], ast.GeometryOption) and node.args[1].kind == "DEFAULT":
                return f"WINDOWS({self.emit(node.args[0])} DEFAULT::{self.emit(node.args[1].arguments[0])})"
        args = ', '.join(self.emit(a) for a in node.args)
        return f"{node.name}({args})"

    # ---- Constraints ----

    def _emit_Constraint(self, node):
        val = self._operand(node.value) if isinstance(node.value, ast.AstNode) else str(node.value)
        return f"{node.op} {val}"

    def _emit_ConstrainedExpr(self, node, *, statement=False):
        emit = self._statement if statement else self.emit
        expr_str = emit(node.expr) if node.expr else ''
        parts = [expr_str]
        for c in node.constraints:
            parts.append(self.emit(c))
        for m in node.modifier_nodes:
            parts.append(self._emit_modifier(m))
        return ' '.join(parts)

    # ---- DRC Op ----

    def _emit_DRCOp(self, node):
        if node.op == "DFM SEGMENT":
            def scalar(value, *, group_signed=True):
                # Scalar lookahead checks for the option keyword after unary signs.
                head = value
                while isinstance(head, ast.UnaryOp):
                    head = head.operand
                if isinstance(head, (ast.LayerRef, ast.FuncCall)) and head.name == "DISTRIBUTE":
                    return f"({self._operand(value)})"
                return self._scalar_field(value) if group_signed else self._operand(value)

            parts = [node.op]
            for i, value in enumerate(node.operands):
                parts.append(scalar(value, group_signed=i == 2) if i else self._operand(value))
            for option in node.modifiers:
                parts.extend([option.kind, *map(scalar, option.arguments)])
            return " ".join(parts)
        if node.op in {dfm_or.OP, dfm_or_edge.OP}:
            reserved = dfm_or.FIELDS if node.op == dfm_or.OP else dfm_or_edge.FIELDS

            def layer(value):
                if isinstance(value, ast.LayerRef) and value.name in reserved:
                    return "(" + self.emit(value) + ")"
                return self._grouped_layer(value, group_signed=True)
            fields = node.modifiers
            prefix = int(bool(fields) and fields[0].kind == "ONTO")
            return " ".join([node.op, *map(self.emit, fields[:prefix]),
                             *map(layer, node.operands), *map(self.emit, fields[prefix:])])
        if node.op == device_layers.OP:
            def field(m):
                if isinstance(m, ast.PropertyBlock) and not m.properties:
                    return "[]"
                return m if isinstance(m, str) else self.emit(m)
            return " ".join([node.op, *map(field, node.modifiers)])
        if node.op == "PATHCHK":
            fields = [node.op]
            if node.operands:
                fields.extend([self._path_condition(node.operands[0]), *map(self._operand, node.operands[1:])])
            return " ".join([*fields, *map(self.emit, node.modifiers)])
        if node.op == "DFM RDB DEF" and node.modifiers and isinstance(node.modifiers[0], ast.RdbDestination):
            header = " ".join([node.op, self.emit(node.modifiers[0]), *map(self.emit, node.operands)])
            return "\n".join([header, *map(self.emit, node.modifiers[1:])])
        if node.op == "DFM RDB ASCII" and node.modifiers and isinstance(node.modifiers[0], ast.RdbDestination):
            head = " ".join([node.op, "OUTPUT FILE", *map(self.emit, node.modifiers)])
            return "\n".join([head, "FORMAT SPECS", *map(self.emit, node.operands), "END FORMAT SPECS"])
        if node.modifiers and isinstance(node.modifiers[0], (ast.RdbDestination, ast.RdbLayoutChoice)):
            dest, *clauses = node.modifiers
            if isinstance(dest, ast.RdbLayoutChoice) or node.op in {"DFM RDB GDS", "DFM RDB OASIS"}:
                head = self.emit(dest) if isinstance(dest, ast.RdbLayoutChoice) else node.op + " " + self.emit(dest)
                sep = "\n" if isinstance(dest, ast.RdbLayoutChoice) or any(isinstance(s, ast.IfDef) for s in node.operands) else " "
                return sep.join([head, *map(self.emit, node.operands), *map(self.emit, clauses)])
            else:
                parts = ["DFM RDB", self._grouped_layer(node.operands[0])]
                if dest.kind != "INHERITED":
                    parts.append(self.emit(dest))
                if node.op == "DFM RDB CSG":
                    parts.append("CSG")
                parts.extend(map(self._grouped_layer, node.operands[1:]))
            return " ".join([*parts, *map(self.emit, clauses)])
        parts = [node.op]
        if node.op == "DFM PATTERN MATCH":
            parts.append("UNMERGED")
        for i, op in enumerate(node.operands):
            if node.op == "OFFGRID DIRECTIONAL" and i == 1:
                parts.append("INSIDE OF LAYER")
            if isinstance(op, str):
                parts.append(op)
            elif node.op == "SIZE" and _size_with_distance(node) and _size_with_distance(op):
                # The next distance BY closes the inner SIZE, even after
                # options. Grouping every level would double the parse depth.
                parts.append(self.emit(op))
            elif node.op == "RECTANGLES" or (i == 2 and node.op == "DFM STRIPE"):
                parts.append(self._scalar_field(op))
            elif node.op in {"PUSH","EXTENT DRAWN"}:
                parts.append(self._grouped_layer(op))
            elif node.op in SELECTION_CONTRACTS:
                parts.append(self._grouped_layer(op, group_signed=True))
            elif node.op in DIMENSIONAL_OPS:
                parts.append(self._dimension_input(op))
            elif node.op in {"OFFGRID", "SNAP"} and i:
                value = self._operand(op)
                parts.append(f"({value})" if value.startswith(("+", "-")) else value)
            else:
                parts.append(self._operand(op))
        for c in node.constraints:
            parts.append(self.emit(c))
        text = ' '.join(parts)
        after_control = False
        for m in node.modifier_nodes:
            if ((node.op == "DFM PROPERTY" or node.op.startswith("DFM PROPERTY "))
                    and not isinstance(m, NamedModifier) and isinstance(m.value, ast.Expression)
                    and not isinstance(m.value, ast.Constraint)):
                v = m.value
                if isinstance(v, ast.ConstrainedExpr):
                    text += " [" + self.emit(v.expr) + "]"
                    for c in v.constraints:
                        text += " " + self.emit(c)
                    for tail in v.modifier_nodes:
                        text += " " + self._emit_modifier(tail)
                else:
                    text += " [" + self.emit(v) + "]"
                continue
            sep = '\n' if after_control or isinstance(m.value, (ast.IfDef, ast.OperationClause)) else ' '
            text += sep + self._emit_modifier(m)
            after_control = isinstance(m.value, ast.IfDef) and (node.op.startswith("DFM DV") or node.op in {"DFM MEASURE", "TDDRC", "OFFGRID DIRECTIONAL"})
        return text + ('\n' if after_control else '')

    def _emit_modifier(self, m):
        """Render modifiers through the shared compatibility adapter."""
        modifier = as_modifier(m)
        value = modifier.value
        if isinstance(value, ast.AstNode):
            rendered = self._operand(value) if isinstance(modifier, NamedModifier) else self.emit(value)
        elif isinstance(value, QuotedScalar):
            rendered = self._quote(value)
        else:
            rendered = str(value)
        return f"{modifier.name} {rendered}" if isinstance(modifier, NamedModifier) else rendered

    # ---- IfExpr (inside DMACRO / PropertyBlock) ----

    def _emit_IfExpr(self, node):
        cond = self.emit(node.condition) if node.condition else ''
        parts = [f"IF ({cond}) {{"]
        for s in node.then_body:
            parts.append(f"  {self._statement(s)}")
        parts.append("}")
        for elseif_cond, elseif_body in (node.elseifs or []):
            ec = self.emit(elseif_cond) if elseif_cond else ''
            parts.append(f"ELSE IF ({ec}) {{")
            for s in elseif_body:
                parts.append(f"  {self._statement(s)}")
            parts.append("}")
        if node.else_body:
            parts.append("ELSE {")
            for s in node.else_body:
                parts.append(f"  {self._statement(s)}")
            parts.append("}")
        return '\n'.join(parts)

    # ---- VarRef ----

    def _emit_VarRef(self, node):
        return f"^{node.name}"

    def _emit_ErrorNode(self, node):
        return node.skipped_text or f"/* {node.message} */"
