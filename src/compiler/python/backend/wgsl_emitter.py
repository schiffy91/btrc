"""Stage 6: WGSL text for one entry point of an IRGpuModule.

The emitter formats and decides nothing (docs/design/gpu-native.md, section
4). Every value of the IR becomes one ``let`` declaration named after its
value number, every reference becomes the reference expression it denotes,
and every structured region becomes the WGSL statement of the same shape.

WGSL declares resources at module scope, resolves its address spaces, access
modes and texel formats by name, and forbids identifiers that start with
``__``. So every name the emitter prints, a source name or one of its own,
comes from one allocator that appends ``_`` until the name is free in its
scope; the entry symbol is claimed first and never changes.

``GpuWgslEmitter`` in ``src/compiler/btrc/ir/gpu/Wgsl.btrc`` is the same
emitter, function for function; the two must print identical text.
"""

from __future__ import annotations

from typing import ClassVar

from src.compiler.python.gpu.catalog import GpuCatalog, GpuType
from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuEntry,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuInterfaceField,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuOp,
    IRGpuResource,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuStage,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)


class WgslEmitter:
    """Formats one ``IRGpuEntry`` as a self-contained WGSL module."""

    _COMPONENTS: ClassVar[str] = "xyzw"

    # The stage inputs an `input` instruction names, in the order the entry
    # function declares them: the WGSL built-in value and the stage that has it.
    _INPUTS: ClassVar[tuple[tuple[str, str, IRGpuStage], ...]] = (
        ("global_id", "global_invocation_id", IRGpuStage.COMPUTE),
        ("local_id", "local_invocation_id", IRGpuStage.COMPUTE),
        ("group_id", "workgroup_id", IRGpuStage.COMPUTE),
        ("vertex_index", "vertex_index", IRGpuStage.VERTEX),
        ("instance_index", "instance_index", IRGpuStage.VERTEX),
    )

    # Names WGSL resolves by scope where this emitter writes them: the address
    # spaces and access modes of `var<...>`. A module-scope declaration of one
    # would shadow it. The texel formats join them from the catalog.
    _PREDECLARED: ClassVar[tuple[str, ...]] = (
        "function",
        "private",
        "workgroup",
        "uniform",
        "storage",
        "read",
        "write",
        "read_write",
    )

    _BINARY_SYMBOLS: ClassVar[dict[IRGpuOp, str]] = {
        IRGpuOp.ADD: "+",
        IRGpuOp.SUB: "-",
        IRGpuOp.MUL: "*",
        IRGpuOp.DIV: "/",
        IRGpuOp.REM: "%",
        IRGpuOp.BIT_AND: "&",
        IRGpuOp.BIT_OR: "|",
        IRGpuOp.BIT_XOR: "^",
        IRGpuOp.SHL: "<<",
        IRGpuOp.SHR: ">>",
        IRGpuOp.LOGICAL_AND: "&&",
        IRGpuOp.LOGICAL_OR: "||",
        IRGpuOp.EQ: "==",
        IRGpuOp.NE: "!=",
        IRGpuOp.LT: "<",
        IRGpuOp.LE: "<=",
        IRGpuOp.GT: ">",
        IRGpuOp.GE: ">=",
        IRGpuOp.MAT_MUL: "*",
    }

    _ATOMIC_UPDATES: ClassVar[dict[str, str]] = {
        "add": "atomicAdd",
        "sub": "atomicSub",
        "and": "atomicAnd",
        "or": "atomicOr",
        "xor": "atomicXor",
        "min": "atomicMin",
        "max": "atomicMax",
        "exchange": "atomicExchange",
    }

    # The bit patterns of the floats WGSL has no literal for.
    _FLOAT_BITS: ClassVar[dict[str, str]] = {"inf": "0x7f800000u", "-inf": "0xff800000u", "nan": "0x7fc00000u"}

    def __init__(self, module: IRGpuModule, entry: IRGpuEntry) -> None:
        self._module = module
        self._entry = entry
        self._catalog = GpuCatalog.shared()
        self._lines: list[str] = []
        self._depth = 0
        self._avoided = set(self._PREDECLARED)
        for name in sorted(self._catalog.builtin_type_names()):
            row = self._catalog.format(name)
            if row is not None and row.wgsl:
                self._avoided.add(row.wgsl)
        # Module scope: every name taken there, and the WGSL name of each
        # struct, helper, resource slot, sampler slot and workgroup array.
        self._module_taken: set[str] = set()
        self._struct_names: dict[str, str] = {}
        self._function_names: dict[int, str] = {}
        self._resource_names: dict[int, str] = {}
        self._sampler_names: dict[str, str] = {}
        self._shared_names: list[str] = []
        self._specialization_names: list[str] = []
        self._stage_in = ""
        self._stage_out = ""
        # Per function: the names taken in it, the text and the type of each
        # value and reference, and the open regions, innermost last: "if",
        # "loop", "switch" or "case".
        self._function: IRGpuFunction = module.functions[entry.function_index]
        self._is_entry = False
        self._taken: set[str] = set()
        self._params: list[str] = []
        self._locals: list[str] = []
        self._inputs: dict[str, str] = {}
        self._stage_value = ""
        self._names: list[str] = []
        self._types: list[IRGpuType | None] = []
        self._regions: list[str] = []

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> str:
        return cls(module, entry)._emit_entry()

    # ------------------------------------------------------------------
    # Module
    # ------------------------------------------------------------------

    def _emit_entry(self) -> str:
        self._module_names()
        for index, slot in enumerate(self._entry.specializations):
            name = self._claim(self._module_taken, f"btrc_spec_{index}")
            # WebGPU transports overrides as doubles. A u32 override keeps
            # every f32 NaN payload and the sign of zero through that API.
            floating = slot.type.scalar is IRGpuScalar.FLOAT
            self._specialization_names.append(f"bitcast<f32>({name})" if floating else name)
            type_name = "u32" if floating else self._type_name(slot.type)
            self._line(f"@id({index}) override {name}: {type_name} = {type_name}();")
        for index in self._entry.structs:
            self._block()
            self._struct_declaration(self._module.structs[index])
        self._stage_structs()
        if self._entry.resources:
            self._block()
            for resource in self._entry.resources:
                self._resource_declaration(resource)
        if self._entry.shared:
            self._block()
            for number, shared in enumerate(self._entry.shared):
                array = "array<" + self._type_name(shared.element) + ", " + str(shared.length) + ">"
                self._line("var<workgroup> " + self._shared_names[number] + ": " + array + ";")
        for index in self._entry.functions:
            if index != self._entry.function_index:
                self._block()
                self._function_definition(index, False)
        self._block()
        self._function_definition(self._entry.function_index, True)
        return "\n".join(self._lines) + "\n"

    def _line(self, text: str) -> None:
        self._lines.append("    " * self._depth + text)

    def _block(self) -> None:
        """Separates one module-scope declaration from the one before."""
        if self._lines:
            self._lines.append("")

    def _fail(self, message: str) -> None:
        # Imported here: the registry module imports this one.
        from src.compiler.python.backend.gpu_shaders import GpuEmissionError

        raise GpuEmissionError(f"WGSL emitter: {self._entry.name}: {message}")

    def _claim(self, taken: set[str], name: str) -> str:
        """`name`, or the first of `name_`, `name__`, ... that is free in `taken`."""
        while name in taken or name in self._avoided or self._catalog.is_reserved(name):
            name += "_"
        taken.add(name)
        return name

    def _module_names(self) -> None:
        entry = self._entry
        if self._claim(self._module_taken, entry.symbol) != entry.symbol:
            self._fail("the entry symbol '" + entry.symbol + "' is not a free WGSL name")
        for index in entry.structs:
            struct = self._module.structs[index]
            self._struct_names[struct.name] = self._claim(self._module_taken, struct.name)
        for index in entry.functions:
            if index != entry.function_index:
                self._function_names[index] = self._claim(self._module_taken, self._module.functions[index].name)
        for resource in entry.resources:
            name = self._claim(self._module_taken, resource.name)
            self._resource_names[resource.slot] = name
            if resource.kind is IRGpuResourceKind.SAMPLER:
                self._sampler_names[str(resource.slot)] = name
            elif resource.kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                self._sampler_names[str(resource.slot + 1)] = self._claim(
                    self._module_taken, resource.name + "_sampler"
                )
        for shared in entry.shared:
            self._shared_names.append(self._claim(self._module_taken, shared.name))
        if entry.stage not in (IRGpuStage.COMPUTE, IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            if entry.inputs:
                self._stage_in = self._claim(self._module_taken, "StageIn")
            self._stage_out = self._claim(self._module_taken, "StageOut")

    # ------------------------------------------------------------------
    # Types and layout
    # ------------------------------------------------------------------

    def _scalar_name(self, scalar: IRGpuScalar | None) -> str:
        if scalar is None:
            self._fail("a type has no scalar")
            return ""
        spelling = self._catalog.scalar_row(scalar.value).wgsl
        if not spelling:
            self._fail("WGSL has no type for '" + scalar.value + "'")
        return spelling

    def _type_name(self, type: IRGpuType | None) -> str:
        if type is None or type.kind is IRGpuTypeKind.VOID:
            self._fail("a value has no type")
            return ""
        if type.kind is IRGpuTypeKind.SCALAR:
            return self._scalar_name(type.scalar)
        if type.kind is IRGpuTypeKind.VECTOR:
            return "vec" + str(type.rows) + "<" + self._scalar_name(type.scalar) + ">"
        if type.kind is IRGpuTypeKind.MATRIX:
            return "mat" + str(type.columns) + "x" + str(type.rows) + "<" + self._scalar_name(type.scalar) + ">"
        if type.kind is IRGpuTypeKind.ARRAY:
            return "array<" + self._type_name(type.element) + ", " + str(type.length) + ">"
        if type.kind is IRGpuTypeKind.STRUCT:
            if type.struct_name not in self._struct_names:
                self._fail("struct '" + type.struct_name + "' is not among the entry's structs")
            return self._struct_names[type.struct_name]
        return "atomic<" + self._scalar_name(type.scalar) + ">"

    def _struct_named(self, name: str) -> IRGpuStruct:
        for struct in self._module.structs:
            if struct.name == name:
                return struct
        self._fail("no struct named '" + name + "'")
        return self._module.structs[0]

    def _is_three_vector(self, type: IRGpuType) -> bool:
        return type.kind is IRGpuTypeKind.VECTOR and type.rows == 3

    def _layout(self, type: IRGpuType | None) -> tuple[int, int]:
        """(size, align) of a host-shareable type in WGSL's own layout rules."""
        if type is None:
            self._fail("a struct member has no type")
            return 0, 1
        if type.kind is IRGpuTypeKind.SCALAR or type.kind is IRGpuTypeKind.ATOMIC:
            if type.scalar not in (IRGpuScalar.INT, IRGpuScalar.UINT, IRGpuScalar.FLOAT):
                self._fail("WGSL cannot store '" + ("-" if type.scalar is None else type.scalar.value) + "'")
            return 4, 4
        if type.kind is IRGpuTypeKind.VECTOR:
            if type.rows == 2:
                return 8, 8
            return (12 if type.rows == 3 else 16), 16
        if type.kind is IRGpuTypeKind.MATRIX:
            return 16 * type.columns, 16
        if type.kind is IRGpuTypeKind.ARRAY:
            size, align = self._layout(type.element)
            return self._round_up(size, align) * type.length, align
        if type.kind is IRGpuTypeKind.STRUCT:
            return self._struct_layout(self._struct_named(type.struct_name))
        self._fail("WGSL cannot store a value of no type")
        return 0, 1

    def _round_up(self, value: int, align: int) -> int:
        return (value + align - 1) // align * align

    def _struct_layout(self, struct: IRGpuStruct) -> tuple[int, int]:
        """The WGSL size and alignment of a struct as declared, checking each member's offset."""
        offset = 0
        align = 1
        for field in struct.fields:
            size, field_align = self._layout(field.type)
            if self._is_three_vector(field.type):
                size = 16
            offset = self._round_up(offset, field_align)
            if offset != field.offset:
                self._fail(
                    "member '"
                    + struct.name
                    + "."
                    + field.name
                    + "' lies at offset "
                    + str(offset)
                    + " in WGSL but at "
                    + str(field.offset)
                    + " in the IR"
                )
            offset += size
            align = max(align, field_align)
        return self._round_up(offset, align), align

    def _struct_declaration(self, struct: IRGpuStruct) -> None:
        if not struct.fields:
            self._fail("struct '" + struct.name + "' has no members, which WGSL cannot declare")
        size, _ = self._struct_layout(struct)
        # A uniform block's size is its layout rounded up to 16 (section 2.8).
        if struct.name == self._entry.uniform_struct:
            size = self._round_up(size, 16)
        if size != struct.size:
            self._fail(
                "struct '" + struct.name + "' has size " + str(size) + " in WGSL but " + str(struct.size) + " in the IR"
            )
        self._line("struct " + self._struct_names[struct.name] + " {")
        self._depth += 1
        for field in struct.fields:
            prefix = "@size(16) " if self._is_three_vector(field.type) else ""
            self._line(prefix + field.name + ": " + self._type_name(field.type) + ",")
        self._depth -= 1
        self._line("}")

    # ------------------------------------------------------------------
    # Stage interface and resources
    # ------------------------------------------------------------------

    def _interface_name(self, field: IRGpuInterfaceField) -> str:
        if field.role is IRGpuInterfaceRole.POSITION:
            return "position"
        if field.role is IRGpuInterfaceRole.ATTRIBUTE:
            return "a" + str(field.location)
        if field.role is IRGpuInterfaceRole.COLOR:
            return "c" + str(field.location)
        return "v" + str(field.location)

    def _interface_member(self, field: IRGpuInterfaceField) -> str:
        name = self._interface_name(field) + ": " + self._type_name(field.type) + ","
        if field.role is IRGpuInterfaceRole.POSITION:
            return "@builtin(position) " + name
        location = "@location(" + str(field.location) + ") "
        if field.role is IRGpuInterfaceRole.FLAT:
            return location + "@interpolate(flat) " + name
        return location + name

    def _stage_structs(self) -> None:
        """The structs a vertex or pixel entry receives and returns, with their IO attributes."""
        if self._entry.stage in (IRGpuStage.COMPUTE, IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            return
        if self._entry.inputs:
            self._block()
            self._line("struct " + self._stage_in + " {")
            self._depth += 1
            for field in self._entry.inputs:
                self._line(self._interface_member(field))
            self._depth -= 1
            self._line("}")
        if not self._entry.outputs:
            self._fail("a " + self._entry.stage.value + " entry has no outputs")
        self._block()
        self._line("struct " + self._stage_out + " {")
        self._depth += 1
        for field in self._entry.outputs:
            self._line(self._interface_member(field))
        self._depth -= 1
        self._line("}")

    def _group(self) -> str:
        return "1" if self._entry.stage is IRGpuStage.PIXEL else "0"

    def _binding(self, slot: int) -> str:
        return "@group(" + self._group() + ") @binding(" + str(slot) + ") "

    def _resource_declaration(self, resource: IRGpuResource) -> None:
        name = self._resource_names[resource.slot]
        kind = resource.kind
        if kind is IRGpuResourceKind.UNIFORM_BLOCK:
            element = resource.element
            if element is None or element.kind is not IRGpuTypeKind.STRUCT:
                self._fail("the uniform block '" + resource.name + "' is not a struct")
            self._line(
                self._binding(resource.slot) + "var<storage, read> " + name + ": " + self._type_name(element) + ";"
            )
        elif kind is IRGpuResourceKind.BUFFER:
            if resource.element is None:
                self._fail("buffer '" + resource.name + "' has no element type")
            access = "read" if resource.access is IRGpuAccess.READ else "read_write"
            element = "array<" + self._type_name(resource.element) + ">"
            self._line(self._binding(resource.slot) + "var<storage, " + access + "> " + name + ": " + element + ";")
        elif kind is IRGpuResourceKind.SAMPLER:
            self._line(self._binding(resource.slot) + "var " + name + ": sampler;")
        else:
            self._line(self._binding(resource.slot) + "var " + name + ": " + self._texture_type(resource) + ";")
            if kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                sampler = self._sampler_names[str(resource.slot + 1)]
                self._line(self._binding(resource.slot + 1) + "var " + sampler + ": sampler;")

    def _texel_scalar(self, resource: IRGpuResource) -> IRGpuScalar:
        return IRGpuScalar.FLOAT if resource.sample_type is None else resource.sample_type

    def _texture_type(self, resource: IRGpuResource) -> str:
        if resource.dimension == 1:
            shape = "2d"
        elif resource.dimension == 2:
            shape = "2d_array"
        elif resource.dimension == 3:
            shape = "3d"
        else:
            self._fail("texture '" + resource.name + "' has dimension " + str(resource.dimension))
            shape = ""
        if resource.kind is not IRGpuResourceKind.STORAGE_TEXTURE:
            return "texture_" + shape + "<" + self._scalar_name(self._texel_scalar(resource)) + ">"
        if resource.access is IRGpuAccess.WRITE:
            access = "write"
        elif resource.access is IRGpuAccess.READ_WRITE:
            access = "read_write"
        else:
            access = "read"
        return "texture_storage_" + shape + "<" + self._format_name(resource) + ", " + access + ">"

    def _format_name(self, resource: IRGpuResource) -> str:
        """The WGSL texel format of a storage texture, from the catalog's format rows."""
        for name in sorted(self._catalog.builtin_type_names()):
            row = self._catalog.format(name)
            if row is not None and row.value == resource.format:
                if not row.wgsl:
                    self._fail("WGSL has no texel format '" + row.name + "'")
                return row.wgsl
        self._fail("storage texture '" + resource.name + "' has no format WGSL can name")
        return ""

    def _resource(self, slot: int) -> IRGpuResource:
        for resource in self._entry.resources:
            if resource.slot == slot:
                return resource
        self._fail("no resource at slot " + str(slot))
        return self._entry.resources[0]

    def _uniform_name(self) -> str:
        for resource in self._entry.resources:
            if resource.kind is IRGpuResourceKind.UNIFORM_BLOCK:
                return self._resource_names[resource.slot]
        self._fail("a uniform is read but the entry has no uniform block")
        return ""

    # ------------------------------------------------------------------
    # Functions
    # ------------------------------------------------------------------

    def _function_definition(self, index: int, is_entry: bool) -> None:
        function = self._module.functions[index]
        self._function = function
        self._is_entry = is_entry
        self._taken = set(self._module_taken)
        self._names = [""] * (function.value_count + 1)
        self._types = [None] * (function.value_count + 1)
        self._regions = []
        self._params = []
        self._inputs = {}
        self._stage_value = ""
        if not is_entry:
            self._params = [self._claim(self._taken, slot.name) for slot in function.params]
        self._locals = [self._claim(self._taken, slot.name) for slot in function.locals]
        if is_entry:
            self._entry_signature()
        else:
            parameters = [name + ": " + self._type_name(slot.type) for name, slot in zip(self._params, function.params)]
            head = "fn " + self._function_names[index] + "(" + ", ".join(parameters) + ")"
            if function.return_type is not None and function.return_type.kind is not IRGpuTypeKind.VOID:
                head += " -> " + self._type_name(function.return_type)
            self._line(head + " {")
        self._depth += 1
        for name, slot in zip(self._locals, function.locals):
            self._line("var " + name + ": " + self._type_name(slot.type) + ";")
        for instruction in function.instructions:
            self._instruction(instruction)
        if self._regions:
            self._fail("a region is still open at the end of '" + function.name + "'")
        self._depth -= 1
        self._line("}")

    def _entry_signature(self) -> None:
        entry = self._entry
        if entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            gid_name = self._claim(self._taken, "global_id")
            self._inputs["global_id"] = gid_name
            parameters: list[str] = [gid_name + ": vec3<u32>"]
            for slot in self._function.params:
                pname = self._claim(self._taken, slot.name)
                self._params.append(pname)
                parameters.append(pname + ": " + self._type_name(slot.type))
            head = "fn " + entry.symbol + "(" + ", ".join(parameters) + ") -> " + self._type_name(self._function.return_type)
            self._line(head + " {")
            return
        if entry.stage is IRGpuStage.COMPUTE:
            x, y, z = entry.workgroup_size
            self._line("@compute @workgroup_size(" + str(x) + ", " + str(y) + ", " + str(z) + ")")
        elif entry.stage is IRGpuStage.VERTEX:
            self._line("@vertex")
        else:
            self._line("@fragment")
        parameters: list[str] = []
        if self._stage_in:
            self._stage_value = self._claim(self._taken, "stage_in")
            parameters.append(self._stage_value + ": " + self._stage_in)
        for name, builtin, stage in self._INPUTS:
            instruction = self._input_use(name)
            if instruction is None:
                continue
            if stage is not entry.stage:
                self._fail("input '" + name + "' is not available in a " + entry.stage.value + " entry")
            self._inputs[name] = self._claim(self._taken, name)
            parameters.append(
                "@builtin(" + builtin + ") " + self._inputs[name] + ": " + self._type_name(instruction.type)
            )
        head = "fn " + entry.symbol + "(" + ", ".join(parameters) + ")"
        if self._stage_out:
            head += " -> " + self._stage_out
        self._line(head + " {")

    def _input_use(self, name: str) -> IRGpuInstruction | None:
        for instruction in self._function.instructions:
            if instruction.op is IRGpuOp.INPUT and instruction.text == name:
                return instruction
        return None

    # ------------------------------------------------------------------
    # Values and references
    # ------------------------------------------------------------------

    def _bind(self, result: int, text: str, type: IRGpuType | None) -> None:
        if result <= 0 or result >= len(self._names):
            self._fail("value %" + str(result) + " is outside the function's value count")
        if self._names[result] != "":
            self._fail("value %" + str(result) + " is defined twice")
        self._names[result] = text
        self._types[result] = type

    def _value(self, number: int) -> str:
        if number <= 0 or number >= len(self._names) or self._names[number] == "":
            self._fail("value %" + str(number) + " is used before it is defined")
        return self._names[number]

    def _type_of(self, number: int) -> IRGpuType | None:
        self._value(number)
        return self._types[number]

    def _operand(self, instruction: IRGpuInstruction, position: int) -> str:
        if position >= len(instruction.operands):
            self._fail(instruction.op.value + " has no operand " + str(position))
        return self._value(instruction.operands[position])

    def _operand_type(self, instruction: IRGpuInstruction, position: int) -> IRGpuType | None:
        self._operand(instruction, position)
        return self._types[instruction.operands[position]]

    def _arguments(self, instruction: IRGpuInstruction) -> list[str]:
        return [self._value(operand) for operand in instruction.operands]

    def _define(self, instruction: IRGpuInstruction, expression: str) -> None:
        name = self._claim(self._taken, "v" + str(instruction.result))
        self._line("let " + name + ": " + self._type_name(instruction.type) + " = " + expression + ";")
        self._bind(instruction.result, name, instruction.type)

    def _define_or_run(self, instruction: IRGpuInstruction, expression: str) -> None:
        if instruction.result == 0:
            self._line(expression + ";")
        else:
            self._define(instruction, expression)

    def _literal(self, instruction: IRGpuInstruction) -> str:
        type = instruction.type
        if type is None or type.kind is not IRGpuTypeKind.SCALAR:
            self._fail("a constant is not a scalar")
            return ""
        text = instruction.text
        if type.scalar is IRGpuScalar.FLOAT:
            if text in self._FLOAT_BITS:
                return "bitcast<f32>(" + self._FLOAT_BITS[text] + ")"
            return text + "f"
        if type.scalar in (IRGpuScalar.BOOL, IRGpuScalar.INT, IRGpuScalar.UINT):
            return text
        self._fail("WGSL has no literal of type '" + self._scalar_name(type.scalar) + "'")
        return ""

    def _param(self, instruction: IRGpuInstruction) -> None:
        if instruction.index < 0 or instruction.index >= len(self._function.params):
            self._fail("param #" + str(instruction.index) + " is not a parameter")
        slot = self._function.params[instruction.index]
        if not self._is_entry or self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._bind(instruction.result, self._params[instruction.index], slot.type)
            return
        # A stage input struct, rebuilt from the attributed members of the stage input.
        if slot.type is None or slot.type.kind is not IRGpuTypeKind.STRUCT or not self._stage_value:
            self._fail("stage input " + str(instruction.index) + " is not an interface struct")
        struct = self._struct_named(slot.type.struct_name)
        members = [
            self._stage_value + "." + self._interface_name(self._stage_input(instruction.index, index))
            for index in range(len(struct.fields))
        ]
        self._define(instruction, self._type_name(slot.type) + "(" + ", ".join(members) + ")")

    def _stage_input(self, parameter: int, field_index: int) -> IRGpuInterfaceField:
        for field in self._entry.inputs:
            if field.field_index != field_index:
                continue
            if field.role is not IRGpuInterfaceRole.ATTRIBUTE or field.buffer == parameter:
                return field
        self._fail("field " + str(field_index) + " of stage input " + str(parameter) + " has no interface entry")
        return self._entry.inputs[0]

    def _element_type(self, type: IRGpuType | None) -> IRGpuType | None:
        """The type one index into an array, a matrix or a vector denotes."""
        if type is None:
            return None
        if type.kind is IRGpuTypeKind.ARRAY:
            return type.element
        if type.kind is IRGpuTypeKind.MATRIX:
            return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=type.scalar, rows=type.rows)
        return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=type.scalar)

    def _reference(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.REF_LOCAL:
            if instruction.index < 0 or instruction.index >= len(self._locals):
                self._fail("ref.local #" + str(instruction.index) + " is not a local")
            slot = self._function.locals[instruction.index]
            self._bind(instruction.result, self._locals[instruction.index], slot.type)
        elif op is IRGpuOp.REF_UNIFORM:
            fields = self._struct_named(self._entry.uniform_struct).fields
            if instruction.index < 0 or instruction.index >= len(fields):
                self._fail("ref.uniform #" + str(instruction.index) + " is not a uniform field")
            field = fields[instruction.index]
            self._bind(instruction.result, self._uniform_name() + "." + field.name, field.type)
        elif op is IRGpuOp.REF_BUFFER:
            resource = self._resource(instruction.index)
            if resource.kind is not IRGpuResourceKind.BUFFER:
                self._fail("ref.buffer #" + str(instruction.index) + " is not a buffer")
            text = self._resource_names[resource.slot] + "[" + self._operand(instruction, 0) + "]"
            self._bind(instruction.result, text, resource.element)
        elif op is IRGpuOp.REF_SHARED:
            if instruction.index < 0 or instruction.index >= len(self._entry.shared):
                self._fail("ref.shared #" + str(instruction.index) + " is not a workgroup array")
            shared = self._entry.shared[instruction.index]
            text = self._shared_names[instruction.index] + "[" + self._operand(instruction, 0) + "]"
            self._bind(instruction.result, text, shared.element)
        elif op is IRGpuOp.REF_FIELD:
            base = self._operand_type(instruction, 0)
            if base is None or base.kind is not IRGpuTypeKind.STRUCT:
                self._fail("ref.field needs a struct reference")
            field = self._struct_named(base.struct_name).fields[instruction.index]
            self._bind(instruction.result, self._operand(instruction, 0) + "." + field.name, field.type)
        elif op is IRGpuOp.REF_INDEX:
            text = self._operand(instruction, 0) + "[" + self._operand(instruction, 1) + "]"
            self._bind(instruction.result, text, self._element_type(self._operand_type(instruction, 0)))
        else:
            base = self._operand_type(instruction, 0)
            text = self._operand(instruction, 0) + "." + self._COMPONENTS[instruction.index]
            self._bind(instruction.result, text, IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=base.scalar))

    def _load(self, instruction: IRGpuInstruction) -> None:
        type = self._operand_type(instruction, 0)
        if type is not None and type.kind is IRGpuTypeKind.ATOMIC:
            self._fail("an atomic is read without atomic.load")
        self._define(instruction, self._operand(instruction, 0))

    def _store(self, instruction: IRGpuInstruction) -> None:
        type = self._operand_type(instruction, 0)
        if type is not None and type.kind is IRGpuTypeKind.ATOMIC:
            self._fail("an atomic is written without atomic.store")
        self._line(self._operand(instruction, 0) + " = " + self._operand(instruction, 1) + ";")

    # ------------------------------------------------------------------
    # Operators
    # ------------------------------------------------------------------

    def _is_signed(self, type: IRGpuType | None) -> bool:
        if type is None or (type.kind is not IRGpuTypeKind.SCALAR and type.kind is not IRGpuTypeKind.VECTOR):
            return False
        return type.scalar is IRGpuScalar.INT

    def _unsigned_name(self, type: IRGpuType) -> str:
        """The unsigned type of the same shape as a signed integer type."""
        if type.kind is IRGpuTypeKind.VECTOR:
            return "vec" + str(type.rows) + "<u32>"
        return "u32"

    def _wrapping(self, op: str, type: IRGpuType | None, left: str, symbol: str, right: str) -> str:
        """`left symbol right` for a signed `add`, `sub`, `mul` or `neg` (whose left is "").

        Where the catalog says WGSL's own signed arithmetic does not wrap, it
        runs on the unsigned twin of the same shape.
        """
        if not self._is_signed(type) or self._catalog.signed_wraps_natively("wgsl", op):
            return left + (" " if left else "") + symbol + (" " if left else "") + right
        twin = self._unsigned_name(type)
        unsigned_left = twin + "()" if not left else "bitcast<" + twin + ">(" + left + ")"
        text = unsigned_left + " " + symbol + " bitcast<" + twin + ">(" + right + ")"
        return "bitcast<" + self._type_name(type) + ">(" + text + ")"

    def _unary(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        if instruction.op is IRGpuOp.NOT:
            self._define(instruction, "!" + operand)
        elif instruction.op is IRGpuOp.BIT_NOT:
            self._define(instruction, "~" + operand)
        else:
            type = self._operand_type(instruction, 0)
            self._define(instruction, self._wrapping("neg", type, "", "-", operand))

    def _binary(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        left = self._operand(instruction, 0)
        right = self._operand(instruction, 1)
        type = self._operand_type(instruction, 0)
        symbol = self._BINARY_SYMBOLS[op]
        vector = type is not None and type.kind is IRGpuTypeKind.VECTOR
        if op is IRGpuOp.EQ and vector:
            self._define(instruction, "all(" + left + " == " + right + ")")
        elif op is IRGpuOp.NE and vector:
            self._define(instruction, "any(" + left + " != " + right + ")")
        elif op is IRGpuOp.SHL or op is IRGpuOp.SHR:
            # WGSL takes the shift count as an unsigned value of the same shape.
            count = self._operand_type(instruction, 1)
            if self._is_signed(count):
                right = "bitcast<" + self._unsigned_name(count) + ">(" + right + ")"
            self._define(instruction, left + " " + symbol + " " + right)
        elif op is IRGpuOp.ADD or op is IRGpuOp.SUB or op is IRGpuOp.MUL:
            self._define(instruction, self._wrapping(op.value, type, left, symbol, right))
        else:
            self._define(instruction, left + " " + symbol + " " + right)

    def _select(self, instruction: IRGpuInstruction) -> None:
        condition = self._operand(instruction, 0)
        chosen = self._operand(instruction, 1)
        otherwise = self._operand(instruction, 2)
        type = instruction.type
        if type is not None and (type.kind is IRGpuTypeKind.SCALAR or type.kind is IRGpuTypeKind.VECTOR):
            self._define(instruction, "select(" + otherwise + ", " + chosen + ", " + condition + ")")
            return
        # WGSL's select takes scalars and vectors only.
        name = self._claim(self._taken, "v" + str(instruction.result))
        self._line("var " + name + ": " + self._type_name(type) + " = " + otherwise + ";")
        self._line("if (" + condition + ") {")
        self._line("    " + name + " = " + chosen + ";")
        self._line("}")
        self._bind(instruction.result, name, type)

    def _convert(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        source = self._operand_type(instruction, 0)
        target = instruction.type
        resized = (
            source is not None
            and target is not None
            and source.kind is IRGpuTypeKind.MATRIX
            and target.kind is IRGpuTypeKind.MATRIX
            and (source.columns != target.columns or source.rows != target.rows)
        )
        if not resized:
            self._define(instruction, self._type_name(target) + "(" + operand + ")")
            return
        # A smaller matrix is the upper-left block, column by column.
        columns = []
        for column in range(target.columns):
            text = operand + "[" + str(column) + "]"
            if source.rows != target.rows:
                text = text + "." + self._COMPONENTS[: target.rows]
            columns.append(text)
        self._define(instruction, self._type_name(target) + "(" + ", ".join(columns) + ")")

    def _extract(self, instruction: IRGpuInstruction) -> None:
        operand = self._operand(instruction, 0)
        source = self._operand_type(instruction, 0)
        if source is None:
            self._fail("extract needs a typed aggregate")
            return
        if source.kind is IRGpuTypeKind.STRUCT:
            text = operand + "." + self._struct_named(source.struct_name).fields[instruction.index].name
        elif source.kind is IRGpuTypeKind.VECTOR:
            text = operand + "." + self._COMPONENTS[instruction.index]
        else:
            text = operand + "[" + str(instruction.index) + "]"
        self._define(instruction, text)

    def _gpu_type(self, type: IRGpuType | None) -> GpuType | None:
        """The catalog's view of an operand type, which keys a spelling table."""
        if type is None:
            return None
        scalar = "" if type.scalar is None else type.scalar.value
        return GpuType(type.kind.value, scalar, type.rows, type.columns)

    def _builtin(self, instruction: IRGpuInstruction) -> None:
        row = self._catalog.function(instruction.text)
        if row is None or row.op != "builtin":
            self._fail("unknown built-in '" + instruction.text + "'")
            return
        first = self._operand_type(instruction, 0) if instruction.operands else None
        spelling = self._catalog.spelling(row, "wgsl", self._gpu_type(first))
        if not spelling:
            self._fail("WGSL has no spelling of '" + instruction.text + "'")
        arguments = self._arguments(instruction)
        if self._is_identifier(spelling):
            self._define_or_run(instruction, spelling + "(" + ", ".join(arguments) + ")")
            return
        # A template: $0, $1, ... are the arguments in order.
        text = ""
        position = 0
        while position < len(spelling):
            character = spelling[position]
            if character == "$" and position + 1 < len(spelling) and spelling[position + 1].isdigit():
                argument = int(spelling[position + 1])
                if argument >= len(arguments):
                    self._fail("the spelling of '" + instruction.text + "' needs argument " + str(argument))
                text += arguments[argument]
                position += 2
            else:
                text += character
                position += 1
        self._define_or_run(instruction, text)

    def _is_identifier(self, text: str) -> bool:
        return all(character.isascii() and (character.isalnum() or character == "_") for character in text)

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------

    def _coordinates(self, instruction: IRGpuInstruction, count: int) -> str:
        """`count` integer operands as one coordinate vector of their scalar type."""
        scalar = self._operand_type(instruction, 0)
        parts = [self._operand(instruction, position) for position in range(count)]
        return (
            "vec"
            + str(count)
            + "<"
            + self._scalar_name(None if scalar is None else scalar.scalar)
            + ">("
            + ", ".join(parts)
            + ")"
        )

    def _texture(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        resource = self._resource(instruction.index)
        name = self._resource_names[resource.slot]
        if resource.kind not in (
            IRGpuResourceKind.TEXTURE,
            IRGpuResourceKind.STORAGE_TEXTURE,
            IRGpuResourceKind.SAMPLED_TEXTURE,
        ):
            self._fail(op.value + " #" + str(instruction.index) + " is not a texture")
        storage = resource.kind is IRGpuResourceKind.STORAGE_TEXTURE
        layered = resource.dimension == 2
        if op is IRGpuOp.TEXTURE_SIZE:
            size = "textureDimensions(" + name + ")"
            if layered:
                type = instruction.type
                scalar = self._scalar_name(None if type is None else type.scalar)
                size = "vec2<" + scalar + ">(" + size + "), " + scalar + "(textureNumLayers(" + name + "))"
            self._define(instruction, self._type_name(instruction.type) + "(" + size + ")")
        elif op is IRGpuOp.TEXTURE_LOAD:
            self._check_texel(resource, instruction.type)
            if resource.dimension == 3:
                arguments = [name, self._coordinates(instruction, 3)]
            else:
                arguments = [name, self._coordinates(instruction, 2)]
                if layered:
                    arguments.append(self._operand(instruction, 2))
            if not storage:
                arguments.append("0")
            self._define(instruction, "textureLoad(" + ", ".join(arguments) + ")")
        elif op is IRGpuOp.TEXTURE_STORE:
            if not storage or resource.dimension != 1:
                self._fail("texture.store #" + str(instruction.index) + " is not a 2D storage texture")
            self._check_texel(resource, self._operand_type(instruction, 2))
            coordinates = self._coordinates(instruction, 2)
            self._line("textureStore(" + name + ", " + coordinates + ", " + self._operand(instruction, 2) + ");")
        else:
            if storage:
                self._fail(op.value + " #" + str(instruction.index) + " samples a storage texture")
            if instruction.text not in self._sampler_names:
                self._fail("no sampler at slot " + instruction.text)
            arguments = [name, self._sampler_names[instruction.text], self._operand(instruction, 0)]
            following = 1
            if layered:
                arguments.append(self._operand(instruction, 1))
                following = 2
            if op is IRGpuOp.TEXTURE_SAMPLE_LEVEL:
                arguments.append(self._operand(instruction, following))
                self._define(instruction, "textureSampleLevel(" + ", ".join(arguments) + ")")
            else:
                self._define(instruction, "textureSample(" + ", ".join(arguments) + ")")

    def _check_texel(self, resource: IRGpuResource, type: IRGpuType | None) -> None:
        """A texel read or written has the component type of the texture's format."""
        if type is None or type.kind is not IRGpuTypeKind.VECTOR or type.rows != 4:
            self._fail("a texel of '" + resource.name + "' is not a four-component vector")
            return
        if type.scalar is not self._texel_scalar(resource):
            self._fail(
                "texture '"
                + resource.name
                + "' holds "
                + self._texel_scalar(resource).value
                + " texels but the IR moves "
                + ("-" if type.scalar is None else type.scalar.value)
            )

    def _atomic(self, instruction: IRGpuInstruction) -> None:
        type = self._operand_type(instruction, 0)
        if type is None or type.kind is not IRGpuTypeKind.ATOMIC:
            self._fail(instruction.op.value + " needs an atomic reference")
        target = "&" + self._operand(instruction, 0)
        if instruction.op is IRGpuOp.ATOMIC_LOAD:
            self._define(instruction, "atomicLoad(" + target + ")")
            return
        value = self._operand(instruction, 1)
        if instruction.op is IRGpuOp.ATOMIC_STORE:
            self._line("atomicStore(" + target + ", " + value + ");")
            return
        if instruction.text not in self._ATOMIC_UPDATES:
            self._fail("unknown atomic update '" + instruction.text + "'")
        self._define_or_run(instruction, self._ATOMIC_UPDATES[instruction.text] + "(" + target + ", " + value + ")")

    # ------------------------------------------------------------------
    # Control flow
    # ------------------------------------------------------------------

    def _open(self, region: str, text: str) -> None:
        self._line(text)
        self._regions.append(region)
        self._depth += 1

    def _close(self, region: str) -> None:
        if not self._regions or self._regions[-1] != region:
            self._fail("a region closes that is not the innermost open one")
        self._regions.pop()
        self._depth -= 1
        self._line("}")

    def _close_case(self) -> None:
        """Ends the open case of the innermost switch; WGSL cases never fall through."""
        if self._regions and self._regions[-1] == "case":
            self._close("case")

    def _breaks_from(self, region: str) -> bool:
        """Whether a WGSL `break` here leaves a region of that kind."""
        for index in range(len(self._regions) - 1, -1, -1):
            if self._regions[index] == "loop" or self._regions[index] == "switch":
                return self._regions[index] == region
        return False

    def _inside(self, region: str) -> bool:
        return region in self._regions

    def _control(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.IF:
            self._open("if", "if (" + self._operand(instruction, 0) + ") {")
        elif op is IRGpuOp.ELSE:
            if not self._regions or self._regions[-1] != "if":
                self._fail("an else has no open if")
            self._depth -= 1
            self._line("} else {")
            self._depth += 1
        elif op is IRGpuOp.END_IF:
            self._close("if")
        elif op is IRGpuOp.LOOP:
            self._open("loop", "loop {")
        elif op is IRGpuOp.END_LOOP:
            self._close("loop")
        elif op is IRGpuOp.BREAK:
            if not self._breaks_from("loop"):
                self._fail("a break does not leave its loop directly")
            self._line("break;")
        elif op is IRGpuOp.CONTINUE:
            if not self._inside("loop"):
                self._fail("a continue lies outside every loop")
            self._line("continue;")
        elif op is IRGpuOp.SWITCH:
            self._open("switch", "switch (" + self._operand(instruction, 0) + ") {")
        elif op is IRGpuOp.CASE or op is IRGpuOp.DEFAULT:
            self._close_case()
            if not self._regions or self._regions[-1] != "switch":
                self._fail("a case has no open switch")
            if op is IRGpuOp.DEFAULT:
                self._open("case", "default: {")
            else:
                labels = [label.strip() for label in instruction.text.split(",")]
                self._open("case", "case " + ", ".join(labels) + ": {")
        elif op is IRGpuOp.END_SWITCH:
            self._close_case()
            self._close("switch")
        elif op is IRGpuOp.SWITCH_BREAK:
            if not self._breaks_from("switch"):
                self._fail("a switchbreak lies inside a loop nested in its switch")
            self._line("break;")
        elif op is IRGpuOp.RETURN:
            self._return(instruction)
        else:
            # WGSL demotes the invocation and runs on; the region ends here.
            self._line("discard;")
            self._line(self._empty_return())

    def _empty_return(self) -> str:
        """The `return` that ends a region after `discard`: of a zero value when one is due."""
        if self._is_entry:
            if self._entry.stage is IRGpuStage.COMPUTE:
                return "return;"
            return "return " + self._stage_out + "();"
        type = self._function.return_type
        if type is None or type.kind is IRGpuTypeKind.VOID:
            return "return;"
        return "return " + self._type_name(type) + "();"

    def _return(self, instruction: IRGpuInstruction) -> None:
        if not instruction.operands:
            self._line("return;")
            return
        value = self._operand(instruction, 0)
        if not self._is_entry or self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._line("return " + value + ";")
            return
        if not self._stage_out:
            self._fail("a compute entry returns a value")
        # A stage result, spread over the attributed members of the stage output.
        type = self._operand_type(instruction, 0)
        if type is None or type.kind is not IRGpuTypeKind.STRUCT:
            self._line("return " + self._stage_out + "(" + value + ");")
            return
        struct = self._struct_named(type.struct_name)
        members = [value + "." + struct.fields[field.field_index].name for field in self._entry.outputs]
        self._line("return " + self._stage_out + "(" + ", ".join(members) + ");")

    # ------------------------------------------------------------------
    # Instructions
    # ------------------------------------------------------------------

    def _instruction(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.CONST:
            self._define(instruction, self._literal(instruction))
        elif op is IRGpuOp.SPECIALIZATION:
            self._bind(instruction.result, self._specialization_names[instruction.index], instruction.type)
        elif op is IRGpuOp.PARAM:
            self._param(instruction)
        elif op is IRGpuOp.INPUT:
            if not self._is_entry or instruction.text not in self._inputs:
                self._fail("input '" + instruction.text + "' is read outside the entry function")
            self._bind(instruction.result, self._inputs[instruction.text], instruction.type)
        elif op in (
            IRGpuOp.REF_LOCAL,
            IRGpuOp.REF_UNIFORM,
            IRGpuOp.REF_BUFFER,
            IRGpuOp.REF_SHARED,
            IRGpuOp.REF_FIELD,
            IRGpuOp.REF_INDEX,
            IRGpuOp.REF_COMPONENT,
        ):
            self._reference(instruction)
        elif op is IRGpuOp.LOAD:
            self._load(instruction)
        elif op is IRGpuOp.STORE:
            self._store(instruction)
        elif op in (IRGpuOp.NEG, IRGpuOp.NOT, IRGpuOp.BIT_NOT):
            self._unary(instruction)
        elif op in self._BINARY_SYMBOLS:
            self._binary(instruction)
        elif op is IRGpuOp.SELECT:
            self._select(instruction)
        elif op is IRGpuOp.CONVERT:
            self._convert(instruction)
        elif op is IRGpuOp.BITCAST:
            operand = self._operand(instruction, 0)
            self._define(instruction, "bitcast<" + self._type_name(instruction.type) + ">(" + operand + ")")
        elif op is IRGpuOp.SPLAT or op is IRGpuOp.CONSTRUCT:
            arguments = ", ".join(self._arguments(instruction))
            self._define(instruction, self._type_name(instruction.type) + "(" + arguments + ")")
        elif op is IRGpuOp.EXTRACT:
            self._extract(instruction)
        elif op is IRGpuOp.SWIZZLE:
            self._define(instruction, self._operand(instruction, 0) + "." + instruction.text)
        elif op is IRGpuOp.CALL:
            if instruction.index not in self._function_names:
                self._fail("call #" + str(instruction.index) + " is not one of the entry's helpers")
            callee = self._function_names[instruction.index]
            self._define_or_run(instruction, callee + "(" + ", ".join(self._arguments(instruction)) + ")")
        elif op is IRGpuOp.BUILTIN:
            self._builtin(instruction)
        elif op in (
            IRGpuOp.TEXTURE_SIZE,
            IRGpuOp.TEXTURE_LOAD,
            IRGpuOp.TEXTURE_STORE,
            IRGpuOp.TEXTURE_SAMPLE,
            IRGpuOp.TEXTURE_SAMPLE_LEVEL,
        ):
            self._texture(instruction)
        elif op in (IRGpuOp.ATOMIC_LOAD, IRGpuOp.ATOMIC_STORE, IRGpuOp.ATOMIC_UPDATE):
            self._atomic(instruction)
        elif op is IRGpuOp.BARRIER:
            self._line("workgroupBarrier();")
        else:
            self._control(instruction)
