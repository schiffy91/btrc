"""Stage 6: Metal Shading Language text for one entry point of an IRGpuModule.

The emitter formats and decides nothing (docs/design/gpu-native.md, section
4). Every value of the IR becomes one ``const`` declaration named after its
value number, every reference becomes the lvalue text it denotes, and every
structured region becomes the C++ statement of the same shape. Names the
emitter makes itself start with ``__``, which Stage 4 never emits.

``GpuMslEmitter`` in ``src/compiler/btrc/ir/gpu/Msl.btrc`` is the same
emitter, function for function; the two must print identical text.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import ClassVar

from src.compiler.python.gpu.catalog import GpuEmissionError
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


class MetalToolchainError(Exception):
    """``--gpu-metallib`` could not run Xcode's ``metal`` or ``metallib`` tool."""


class MslEmitter:
    """Formats one ``IRGpuEntry`` as a self-contained MSL translation unit."""

    # BTRC_GPU_FEATURE_BFLOAT16 in btrc_gpu_driver.h.
    _FEATURE_BFLOAT16: ClassVar[int] = 1 << 1

    _COMPONENTS: ClassVar[str] = "xyzw"

    # The MSL spelling of each built-in of section 2.4 whose arguments are
    # passed through unchanged. `sign` of an integer and the geometric
    # functions of a scalar have no MSL overload and are spelled in
    # `_builtin`.
    _BUILTINS: ClassVar[dict[str, str]] = {
        "abs": "abs",
        "min": "min",
        "max": "max",
        "clamp": "clamp",
        "sign": "sign",
        "floor": "floor",
        "ceil": "ceil",
        "round": "round",
        "trunc": "trunc",
        "fract": "fract",
        "sqrt": "sqrt",
        "inverseSqrt": "rsqrt",
        "exp": "exp",
        "exp2": "exp2",
        "log": "log",
        "log2": "log2",
        "pow": "pow",
        "sin": "sin",
        "cos": "cos",
        "tan": "tan",
        "asin": "asin",
        "acos": "acos",
        "atan": "atan",
        "atan2": "atan2",
        "sinh": "sinh",
        "cosh": "cosh",
        "tanh": "tanh",
        "saturate": "saturate",
        "mix": "mix",
        "step": "step",
        "smoothstep": "smoothstep",
        "fma": "fma",
        "dot": "dot",
        "cross": "cross",
        "length": "length",
        "distance": "distance",
        "normalize": "normalize",
        "reflect": "reflect",
        "isNan": "isnan",
        "isInf": "isinf",
        "countOneBits": "popcount",
        "reverseBits": "reverse_bits",
        "pack4x8unorm": "pack_float_to_unorm4x8",
        "unpack4x8unorm": "unpack_unorm4x8_to_float",
        "transpose": "transpose",
        "determinant": "determinant",
    }

    _ATOMIC_UPDATES: ClassVar[dict[str, str]] = {
        "add": "atomic_fetch_add_explicit",
        "sub": "atomic_fetch_sub_explicit",
        "and": "atomic_fetch_and_explicit",
        "or": "atomic_fetch_or_explicit",
        "xor": "atomic_fetch_xor_explicit",
        "min": "atomic_fetch_min_explicit",
        "max": "atomic_fetch_max_explicit",
        "exchange": "atomic_exchange_explicit",
    }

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

    # The stage inputs an `input` instruction names, in the order their
    # parameters are declared, with the MSL attribute of each.
    _INPUTS: ClassVar[tuple[tuple[str, str, str], ...]] = (
        ("global_id", "uint3", "thread_position_in_grid"),
        ("local_id", "uint3", "thread_position_in_threadgroup"),
        ("group_id", "uint3", "threadgroup_position_in_grid"),
        ("vertex_index", "uint", "vertex_id"),
        ("instance_index", "uint", "instance_id"),
    )

    # C++14 keywords, MSL address-space/stage qualifiers, and `metal::` type
    # names that cannot appear bare as an identifier in emitted MSL. Escaped
    # with a trailing `_` to match `GpuCatalog.safe_name` and `WgslEmitter`.
    _RESERVED: ClassVar[frozenset[str]] = frozenset(
        {
            "access",
            "alignas",
            "alignof",
            "and",
            "and_eq",
            "asm",
            "atomic_bool",
            "atomic_float",
            "atomic_int",
            "atomic_uint",
            "auto",
            "bfloat",
            "bfloat2",
            "bfloat3",
            "bfloat4",
            "bitand",
            "bitor",
            "bool",
            "bool2",
            "bool3",
            "bool4",
            "break",
            "case",
            "catch",
            "char",
            "char16_t",
            "char2",
            "char3",
            "char32_t",
            "char4",
            "class",
            "compl",
            "const",
            "const_cast",
            "constant",
            "constexpr",
            "continue",
            "decltype",
            "default",
            "delete",
            "depth2d",
            "depth2d_array",
            "depthcube",
            "depthcube_array",
            "device",
            "do",
            "double",
            "dynamic_cast",
            "else",
            "enum",
            "explicit",
            "export",
            "extern",
            "false",
            "float",
            "float2",
            "float2x2",
            "float2x3",
            "float2x4",
            "float3",
            "float3x2",
            "float3x3",
            "float3x4",
            "float4",
            "float4x2",
            "float4x3",
            "float4x4",
            "for",
            "fragment",
            "friend",
            "goto",
            "half",
            "half2",
            "half2x2",
            "half2x3",
            "half2x4",
            "half3",
            "half3x2",
            "half3x3",
            "half3x4",
            "half4",
            "half4x2",
            "half4x3",
            "half4x4",
            "if",
            "inline",
            "int",
            "int16_t",
            "int2",
            "int3",
            "int32_t",
            "int4",
            "int64_t",
            "int8_t",
            "intersection",
            "intptr_t",
            "kernel",
            "long",
            "long2",
            "long3",
            "long4",
            "mem_flags",
            "memory_order",
            "mesh",
            "metal",
            "mutable",
            "namespace",
            "new",
            "noexcept",
            "not",
            "not_eq",
            "nullptr",
            "object",
            "object_data",
            "operator",
            "or",
            "or_eq",
            "private",
            "protected",
            "ptrdiff_t",
            "public",
            "ray_data",
            "register",
            "reinterpret_cast",
            "return",
            "sampler",
            "short",
            "short2",
            "short3",
            "short4",
            "signed",
            "size_t",
            "sizeof",
            "static",
            "static_assert",
            "static_cast",
            "stitchable",
            "struct",
            "switch",
            "template",
            "texture1d",
            "texture1d_array",
            "texture2d",
            "texture2d_array",
            "texture2d_ms",
            "texture2d_ms_array",
            "texture3d",
            "texturecube",
            "texturecube_array",
            "this",
            "thread",
            "thread_local",
            "threadgroup",
            "threadgroup_imageblock",
            "throw",
            "true",
            "try",
            "typedef",
            "typeid",
            "typename",
            "uchar",
            "uchar2",
            "uchar3",
            "uchar4",
            "uint",
            "uint16_t",
            "uint2",
            "uint3",
            "uint32_t",
            "uint4",
            "uint64_t",
            "uint8_t",
            "uintptr_t",
            "ulong",
            "ulong2",
            "ulong3",
            "ulong4",
            "union",
            "unsigned",
            "ushort",
            "ushort2",
            "ushort3",
            "ushort4",
            "using",
            "vertex",
            "virtual",
            "visible",
            "void",
            "volatile",
            "wchar_t",
            "while",
            "xor",
            "xor_eq",
        }
    )

    def __init__(self, module: IRGpuModule, entry: IRGpuEntry) -> None:
        self._module = module
        self._entry = entry
        self._lines: list[str] = []
        self._depth = 0
        self._function: IRGpuFunction = module.functions[entry.function_index]
        self._is_entry = False
        # Per function: the text and the type of each value and reference.
        self._names: list[str] = []
        self._types: list[IRGpuType | None] = []
        # Open regions, innermost last: "if", "loop", "switch" or "case".
        self._regions: list[str] = []
        self._previous: IRGpuOp | None = None

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> str:
        return cls(module, entry)._emit_entry()

    @classmethod
    def language_version(cls, entry: IRGpuEntry) -> str:
        """The MSL version the entry's payload is compiled as (section 4.4)."""
        if entry.required_features & cls._FEATURE_BFLOAT16:
            return "3.1"
        return "3.0"

    @classmethod
    def metal_arguments(cls, language_version: str, source: str, output: str) -> list[str]:
        """The `xcrun metal` arguments that compile one payload to AIR."""
        return ["-std=metal" + language_version, "-fno-fast-math", "-c", source, "-o", output]

    @classmethod
    def metallib_arguments(cls, air: str, output: str) -> list[str]:
        """The `xcrun metallib` arguments that link one AIR file."""
        return [air, "-o", output]

    @classmethod
    def metallib(cls, source: str, language_version: str, sdk: str = "macosx") -> bytes:
        """Compile an MSL payload to a `.metallib` with Xcode's offline tools.

        ``--gpu-metallib`` embeds the result in place of the source. Raises
        ``MetalToolchainError`` when a tool is missing or rejects the payload.
        """
        with tempfile.TemporaryDirectory(prefix="btrc-metallib-") as directory:
            source_path = Path(directory) / "payload.metal"
            air_path = Path(directory) / "payload.air"
            library_path = Path(directory) / "payload.metallib"
            source_path.write_text(source, encoding="utf-8")
            cls._run_tool(
                ["xcrun", "-sdk", sdk, "metal", *cls.metal_arguments(language_version, str(source_path), str(air_path))]
            )
            cls._run_tool(["xcrun", "-sdk", sdk, "metallib", *cls.metallib_arguments(str(air_path), str(library_path))])
            return library_path.read_bytes()

    @classmethod
    def _run_tool(cls, command: list[str]) -> None:
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise MetalToolchainError(f"--gpu-metallib: cannot run '{' '.join(command[:4])}': {error}") from error
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise MetalToolchainError(f"--gpu-metallib: '{' '.join(command[:4])}' failed: {detail}")

    # ------------------------------------------------------------------
    # Translation unit
    # ------------------------------------------------------------------

    def _emit_entry(self) -> str:
        self._line("#include <metal_stdlib>")
        self._line("")
        self._line("using namespace metal;")
        for index, slot in enumerate(self._entry.specializations):
            self._line(f"constant {self._type_name(slot.type)} __btrc_spec_{index} [[function_constant({index})]];")
        for index in self._entry.structs:
            self._line("")
            self._struct_declaration(self._module.structs[index])
        self._stage_structs()
        for index in self._entry.functions:
            if index != self._entry.function_index:
                self._line("")
                self._function_definition(self._module.functions[index], False)
        self._line("")
        self._function_definition(self._module.functions[self._entry.function_index], True)
        return "\n".join(self._lines) + "\n"

    def _line(self, text: str) -> None:
        if text == "":
            self._lines.append("")
        else:
            self._lines.append("    " * self._depth + text)

    def _fail(self, message: str) -> None:
        raise GpuEmissionError(f"MSL emitter: {self._entry.name}: {message}")

    def _ident(self, name: str) -> str:
        """Escape a C++14 or MSL reserved identifier with a trailing '_'."""
        return name + "_" if name in self._RESERVED else name

    def _struct_declaration(self, struct: IRGpuStruct) -> None:
        self._line("struct " + self._ident(struct.name) + " {")
        self._depth += 1
        for field in struct.fields:
            self._line(self._declarator(field.type, self._ident(field.name)) + ";")
        self._depth -= 1
        self._line("};")

    def _stage_structs(self) -> None:
        """The attributed structs a vertex or pixel entry receives and returns."""
        if self._entry.stage in (IRGpuStage.COMPUTE, IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            return
        if self._entry.inputs:
            self._line("")
            self._line("struct __StageIn {")
            self._depth += 1
            for field in self._entry.inputs:
                self._line(self._type_name(field.type) + " " + self._interface_member(field) + ";")
            self._depth -= 1
            self._line("};")
        self._line("")
        self._line("struct __StageOut {")
        self._depth += 1
        for field in self._entry.outputs:
            self._line(self._type_name(field.type) + " " + self._interface_member(field) + ";")
        self._depth -= 1
        self._line("};")

    def _interface_name(self, field: IRGpuInterfaceField) -> str:
        if field.role is IRGpuInterfaceRole.POSITION:
            return "position"
        if field.role is IRGpuInterfaceRole.ATTRIBUTE:
            return "a" + str(field.location)
        if field.role is IRGpuInterfaceRole.COLOR:
            return "c" + str(field.location)
        return "v" + str(field.location)

    def _interface_member(self, field: IRGpuInterfaceField) -> str:
        name = self._interface_name(field)
        location = str(field.location)
        if field.role is IRGpuInterfaceRole.POSITION:
            return name + " [[position]]"
        if field.role is IRGpuInterfaceRole.ATTRIBUTE:
            return name + " [[attribute(" + location + ")]]"
        if field.role is IRGpuInterfaceRole.COLOR:
            return name + " [[color(" + location + ")]]"
        if field.role is IRGpuInterfaceRole.FLAT:
            return name + " [[user(locn" + location + "), flat]]"
        return name + " [[user(locn" + location + ")]]"

    # ------------------------------------------------------------------
    # Types
    # ------------------------------------------------------------------

    def _scalar_name(self, scalar: IRGpuScalar | None) -> str:
        if scalar is IRGpuScalar.BOOL:
            return "bool"
        if scalar is IRGpuScalar.UINT8:
            return "uchar"
        if scalar is IRGpuScalar.INT:
            return "int"
        if scalar is IRGpuScalar.UINT:
            return "uint"
        if scalar is IRGpuScalar.INT64:
            return "long"
        if scalar is IRGpuScalar.UINT64:
            return "ulong"
        if scalar is IRGpuScalar.FLOAT:
            return "float"
        if scalar is IRGpuScalar.FLOAT16:
            return "half"
        if scalar is IRGpuScalar.BFLOAT16:
            return "bfloat"
        self._fail("a type has no scalar")
        return ""

    def _type_name(self, type: IRGpuType | None) -> str:
        """The MSL type; for an array, the type of its elements."""
        if type is None or type.kind is IRGpuTypeKind.VOID:
            return "void"
        if type.kind is IRGpuTypeKind.SCALAR:
            return self._scalar_name(type.scalar)
        if type.kind is IRGpuTypeKind.VECTOR:
            return self._scalar_name(type.scalar) + str(type.rows)
        if type.kind is IRGpuTypeKind.MATRIX:
            return self._scalar_name(type.scalar) + str(type.columns) + "x" + str(type.rows)
        if type.kind is IRGpuTypeKind.ARRAY:
            return self._type_name(type.element)
        if type.kind is IRGpuTypeKind.STRUCT:
            return self._ident(type.struct_name)
        if type.scalar is IRGpuScalar.INT:
            return "atomic_int"
        return "atomic_uint"

    def _declarator(self, type: IRGpuType | None, name: str) -> str:
        safe = self._ident(name)
        if type is not None and type.kind is IRGpuTypeKind.ARRAY:
            return self._type_name(type) + " " + safe + "[" + str(type.length) + "]"
        return self._type_name(type) + " " + safe

    def _scalar_type(self, scalar: IRGpuScalar | None) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=scalar)

    def _element_type(self, type: IRGpuType | None) -> IRGpuType | None:
        """The type one index into an array, a matrix or a vector denotes."""
        if type is None:
            return None
        if type.kind is IRGpuTypeKind.ARRAY:
            return type.element
        if type.kind is IRGpuTypeKind.MATRIX:
            return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=type.scalar, rows=type.rows)
        return self._scalar_type(type.scalar)

    def _struct_named(self, name: str) -> IRGpuStruct:
        for struct in self._module.structs:
            if struct.name == name:
                return struct
        self._fail("no struct named '" + name + "'")
        return self._module.structs[0]

    def _is_signed_integer(self, type: IRGpuType | None) -> bool:
        if type is None or (type.kind is not IRGpuTypeKind.SCALAR and type.kind is not IRGpuTypeKind.VECTOR):
            return False
        return type.scalar is IRGpuScalar.INT or type.scalar is IRGpuScalar.INT64

    def _is_float(self, type: IRGpuType | None) -> bool:
        if type is None or (type.kind is not IRGpuTypeKind.SCALAR and type.kind is not IRGpuTypeKind.VECTOR):
            return False
        return (
            type.scalar is IRGpuScalar.FLOAT
            or type.scalar is IRGpuScalar.FLOAT16
            or type.scalar is IRGpuScalar.BFLOAT16
        )

    def _unsigned_name(self, type: IRGpuType) -> str:
        """The unsigned type of the same shape as a signed integer type."""
        scalar = "ulong" if type.scalar is IRGpuScalar.INT64 else "uint"
        if type.kind is IRGpuTypeKind.VECTOR:
            return scalar + str(type.rows)
        return scalar

    # ------------------------------------------------------------------
    # Functions
    # ------------------------------------------------------------------

    def _function_definition(self, function: IRGpuFunction, is_entry: bool) -> None:
        self._function = function
        self._is_entry = is_entry
        self._names = [""] * (function.value_count + 1)
        self._types = [None] * (function.value_count + 1)
        self._regions = []
        self._previous = None
        if is_entry:
            self._entry_signature()
        else:
            parameters = [self._declarator(slot.type, self._ident(slot.name)) for slot in function.params]
            self._line(
                "static "
                + self._type_name(function.return_type)
                + " "
                + self._ident(function.name)
                + "("
                + ", ".join(parameters)
                + ") {"
            )
        self._depth += 1
        if is_entry:
            for shared in self._entry.shared:
                self._line(
                    "threadgroup "
                    + self._type_name(shared.element)
                    + " "
                    + self._ident(shared.name)
                    + "["
                    + str(shared.length)
                    + "];"
                )
        if is_entry and self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            for resource in self._entry.resources:
                if resource.kind is IRGpuResourceKind.BUFFER:
                    self._line(
                        "const device "
                        + self._type_name(resource.element)
                        + "* "
                        + self._ident(resource.name)
                        + " = (const device "
                        + self._type_name(resource.element)
                        + "*)__raw_buf_"
                        + resource.name
                        + ";"
                    )
        for slot in function.locals:
            self._line(self._declarator(slot.type, self._ident(slot.name)) + ";")
        for instruction in function.instructions:
            self._instruction(instruction)
            self._previous = instruction.op
        self._depth -= 1
        self._line("}")

    def _entry_signature(self) -> None:
        stage = self._entry.stage
        if stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            ret_type = self._type_name(self._function.return_type)
            val_slot = self._function.params[0]
            parameters: list[str] = [
                "uint3 __global_id",
                self._declarator(val_slot.type, val_slot.name),
                "constant uint8_t* __raw_uniforms",
            ]
            for resource in self._entry.resources:
                if resource.kind is IRGpuResourceKind.UNIFORM_BLOCK:
                    continue
                self._stage_resource_parameters(resource, parameters)
            self._line("static inline " + ret_type + " " + self._entry.symbol + "(")
            self._depth += 1
            for index, parameter in enumerate(parameters):
                self._line(parameter + ("," if index + 1 < len(parameters) else ") {"))
            self._depth -= 1
            if self._entry.uniform_struct:
                self._depth += 1
                uniform_type = self._ident(self._entry.uniform_struct)
                self._line(
                    "constant "
                    + uniform_type
                    + "& "
                    + self._uniform_name()
                    + " = *(constant "
                    + uniform_type
                    + "*)__raw_uniforms;"
                )
                self._depth -= 1
            return
        if stage is IRGpuStage.COMPUTE:
            head = "kernel void "
        elif stage is IRGpuStage.VERTEX:
            head = "vertex __StageOut "
        else:
            head = "fragment __StageOut "
        parameters = []
        if stage is not IRGpuStage.COMPUTE and self._entry.inputs:
            parameters.append("__StageIn __in [[stage_in]]")
        for resource in self._entry.resources:
            self._resource_parameters(resource, parameters)
        for name, type_name, attribute in self._INPUTS:
            if self._uses_input(name):
                parameters.append(type_name + " __" + name + " [[" + attribute + "]]")
        if not parameters:
            self._line(head + self._entry.symbol + "() {")
            return
        self._line(head + self._entry.symbol + "(")
        self._depth += 1
        for index, parameter in enumerate(parameters):
            self._line(parameter + ("," if index + 1 < len(parameters) else ") {"))
        self._depth -= 1

    def _uses_input(self, name: str) -> bool:
        for instruction in self._function.instructions:
            if instruction.op is IRGpuOp.INPUT and instruction.text == name:
                return True
        return False

    def _stage_resource_parameters(self, resource: IRGpuResource, parameters: list[str]) -> None:
        if resource.kind is IRGpuResourceKind.BUFFER:
            parameters.append("const device uint8_t* __raw_buf_" + resource.name)
        elif resource.kind is IRGpuResourceKind.SAMPLER:
            parameters.append("sampler " + self._ident(resource.name))
        elif resource.kind is IRGpuResourceKind.SAMPLED_TEXTURE:
            sample = self._sample_type_name(resource)
            tex = self._texture_kind(resource)
            parameters.append(tex + "<" + sample + ", access::sample> " + self._ident(resource.name))
            parameters.append("sampler " + self._own_sampler_name(resource))
        else:
            sample = self._sample_type_name(resource)
            tex = self._texture_kind(resource)
            access = "access::read" if resource.kind is IRGpuResourceKind.TEXTURE else "access::sample"
            parameters.append(tex + "<" + sample + ", " + access + "> " + self._ident(resource.name))

    def _resource_parameters(self, resource: IRGpuResource, parameters: list[str]) -> None:
        slot = str(resource.slot)
        name = self._ident(resource.name)
        if resource.kind is IRGpuResourceKind.UNIFORM_BLOCK:
            parameters.append(
                "constant " + self._ident(self._entry.uniform_struct) + "& " + name + " [[buffer(" + slot + ")]]"
            )
        elif resource.kind is IRGpuResourceKind.BUFFER:
            qualifier = "const device " if resource.access is IRGpuAccess.READ else "device "
            parameters.append(qualifier + self._type_name(resource.element) + "* " + name + " [[buffer(" + slot + ")]]")
        elif resource.kind is IRGpuResourceKind.SAMPLER:
            parameters.append("sampler " + name + " [[sampler(" + slot + ")]]")
        else:
            parameters.append(self._texture_type(resource) + " " + name + " [[texture(" + slot + ")]]")
            if resource.kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                parameters.append(
                    "sampler " + self._own_sampler_name(resource) + " [[sampler(" + str(resource.slot + 1) + ")]]"
                )

    def _texture_type(self, resource: IRGpuResource) -> str:
        if resource.dimension == 2:
            base = "texture2d_array"
        elif resource.dimension == 3:
            base = "texture3d"
        else:
            base = "texture2d"
        component = "float"
        if resource.sample_type is IRGpuScalar.INT:
            component = "int"
        elif resource.sample_type is IRGpuScalar.UINT:
            component = "uint"
        if resource.kind is not IRGpuResourceKind.STORAGE_TEXTURE:
            return base + "<" + component + ">"
        if resource.access is IRGpuAccess.WRITE:
            return base + "<" + component + ", access::write>"
        if resource.access is IRGpuAccess.READ_WRITE:
            return base + "<" + component + ", access::read_write>"
        return base + "<" + component + ", access::read>"

    def _own_sampler_name(self, resource: IRGpuResource) -> str:
        return "__" + resource.name + "_sampler"

    def _resource(self, slot: int) -> IRGpuResource:
        for resource in self._entry.resources:
            if resource.slot == slot:
                return resource
        self._fail("no resource at slot " + str(slot))
        return self._entry.resources[0]

    def _sampler_name(self, slot: str) -> str:
        """The parameter that holds the sampler bound at a slot, given in decimal."""
        for resource in self._entry.resources:
            if str(resource.slot) == slot and resource.kind is IRGpuResourceKind.SAMPLER:
                return self._ident(resource.name)
            if str(resource.slot + 1) == slot and resource.kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                return self._own_sampler_name(resource)
        self._fail("no sampler at slot " + slot)
        return ""

    def _uniform_name(self) -> str:
        for resource in self._entry.resources:
            if resource.kind is IRGpuResourceKind.UNIFORM_BLOCK:
                return self._ident(resource.name)
        self._fail("a uniform is read but the entry has no uniform block")
        return ""

    # ------------------------------------------------------------------
    # Values and references
    # ------------------------------------------------------------------

    def _bind(self, result: int, text: str, type: IRGpuType | None) -> None:
        if result <= 0 or result >= len(self._names):
            self._fail("value %" + str(result) + " is outside the function's value count")
        self._names[result] = text
        self._types[result] = type

    def _value(self, number: int) -> str:
        if number <= 0 or number >= len(self._names) or self._names[number] == "":
            self._fail("value %" + str(number) + " is used before it is defined")
        return self._names[number]

    def _type_of(self, number: int) -> IRGpuType | None:
        self._value(number)
        return self._types[number]

    def _copy_text(self, text: str, type: IRGpuType | None) -> str:
        """An initializer that copies `text`: an array is copied by element."""
        if type is None or type.kind is not IRGpuTypeKind.ARRAY:
            return text
        elements = [self._copy_text(text + "[" + str(index) + "]", type.element) for index in range(type.length)]
        return "{" + ", ".join(elements) + "}"

    def _initializer(self, number: int) -> str:
        return self._copy_text(self._value(number), self._type_of(number))

    def _arguments(self, instruction: IRGpuInstruction) -> str:
        return ", ".join([self._value(operand) for operand in instruction.operands])

    def _define(self, instruction: IRGpuInstruction, expression: str) -> None:
        name = "__v" + str(instruction.result)
        self._line("const " + self._declarator(instruction.type, name) + " = " + expression + ";")
        self._bind(instruction.result, name, instruction.type)

    def _define_or_run(self, instruction: IRGpuInstruction, expression: str) -> None:
        if instruction.result == 0:
            self._line(expression + ";")
        else:
            self._define(instruction, expression)

    def _literal(self, instruction: IRGpuInstruction) -> str:
        type = instruction.type
        text = instruction.text
        scalar = None if type is None else type.scalar
        if scalar is IRGpuScalar.INT:
            return "(-2147483647 - 1)" if text == "-2147483648" else text
        if scalar is IRGpuScalar.INT64:
            return "(-9223372036854775807L - 1L)" if text == "-9223372036854775808" else text + "L"
        if scalar is IRGpuScalar.UINT64:
            return text + "l"
        if scalar is IRGpuScalar.FLOAT:
            return self._float_literal(text)
        if scalar is IRGpuScalar.FLOAT16 or scalar is IRGpuScalar.BFLOAT16:
            return self._scalar_name(scalar) + "(" + self._float_literal(text) + ")"
        return text

    def _float_literal(self, text: str) -> str:
        if text == "inf":
            return "INFINITY"
        if text == "-inf":
            return "-INFINITY"
        if text == "nan":
            return "NAN"
        return text + "f"

    def _param(self, instruction: IRGpuInstruction) -> None:
        slot = self._function.params[instruction.index]
        if not self._is_entry or self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._bind(instruction.result, self._ident(slot.name), slot.type)
            return
        # A stage input struct, rebuilt from the attributed members of __in.
        struct = self._struct_named(slot.type.struct_name)
        members: list[str] = []
        for index in range(len(struct.fields)):
            members.append("__in." + self._interface_name(self._stage_input(instruction.index, index)))
        self._define(instruction, self._ident(struct.name) + "{" + ", ".join(members) + "}")

    def _stage_input(self, parameter: int, field_index: int) -> IRGpuInterfaceField:
        for field in self._entry.inputs:
            if field.field_index != field_index:
                continue
            if field.role is not IRGpuInterfaceRole.ATTRIBUTE or field.buffer == parameter:
                return field
        self._fail("field " + str(field_index) + " of stage input " + str(parameter) + " has no interface entry")
        return self._entry.inputs[0]

    def _reference(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.REF_LOCAL:
            slot = self._function.locals[instruction.index]
            self._bind(instruction.result, self._ident(slot.name), slot.type)
        elif op is IRGpuOp.REF_UNIFORM:
            field = self._struct_named(self._entry.uniform_struct).fields[instruction.index]
            self._bind(instruction.result, self._uniform_name() + "." + self._ident(field.name), field.type)
        elif op is IRGpuOp.REF_BUFFER:
            resource = self._resource(instruction.index)
            text = self._ident(resource.name) + "[" + self._value(instruction.operands[0]) + "]"
            self._bind(instruction.result, text, resource.element)
        elif op is IRGpuOp.REF_SHARED:
            shared = self._entry.shared[instruction.index]
            text = self._ident(shared.name) + "[" + self._value(instruction.operands[0]) + "]"
            self._bind(instruction.result, text, shared.element)
        elif op is IRGpuOp.REF_FIELD:
            base = self._type_of(instruction.operands[0])
            if base is None or base.kind is not IRGpuTypeKind.STRUCT:
                self._fail("ref.field needs a struct reference")
            field = self._struct_named(base.struct_name).fields[instruction.index]
            self._bind(
                instruction.result, self._value(instruction.operands[0]) + "." + self._ident(field.name), field.type
            )
        elif op is IRGpuOp.REF_INDEX:
            text = self._value(instruction.operands[0]) + "[" + self._value(instruction.operands[1]) + "]"
            self._bind(instruction.result, text, self._element_type(self._type_of(instruction.operands[0])))
        else:
            base = self._type_of(instruction.operands[0])
            text = self._value(instruction.operands[0]) + "." + self._COMPONENTS[instruction.index]
            self._bind(instruction.result, text, self._scalar_type(None if base is None else base.scalar))

    def _store(self, instruction: IRGpuInstruction) -> None:
        target = self._value(instruction.operands[0])
        source = self._value(instruction.operands[1])
        type = self._type_of(instruction.operands[1])
        if type is not None and type.kind is IRGpuTypeKind.ARRAY:
            for index in range(type.length):
                self._line(target + "[" + str(index) + "] = " + source + "[" + str(index) + "];")
        else:
            self._line(target + " = " + source + ";")

    # ------------------------------------------------------------------
    # Operators
    # ------------------------------------------------------------------

    def _unary(self, instruction: IRGpuInstruction) -> None:
        operand = self._value(instruction.operands[0])
        type = self._type_of(instruction.operands[0])
        if instruction.op is IRGpuOp.NOT:
            self._define(instruction, "!" + operand)
        elif instruction.op is IRGpuOp.BIT_NOT:
            self._define(instruction, "~" + operand)
        elif self._is_signed_integer(type):
            # Negation wraps: it is done on the unsigned twin.
            self._define(instruction, self._type_name(type) + "(-" + self._unsigned_name(type) + "(" + operand + "))")
        else:
            self._define(instruction, "-" + operand)

    def _binary(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        left = self._value(instruction.operands[0])
        right = self._value(instruction.operands[1])
        type = self._type_of(instruction.operands[0])
        symbol = self._BINARY_SYMBOLS[op]
        wraps = op is IRGpuOp.ADD or op is IRGpuOp.SUB or op is IRGpuOp.MUL
        if wraps and self._is_signed_integer(type):
            # Signed arithmetic wraps: it is done on the unsigned twin.
            unsigned = self._unsigned_name(type)
            text = unsigned + "(" + left + ") " + symbol + " " + unsigned + "(" + right + ")"
            self._define(instruction, self._type_name(type) + "(" + text + ")")
        elif op is IRGpuOp.REM and self._is_float(type):
            self._define(instruction, "fmod(" + left + ", " + right + ")")
        elif op is IRGpuOp.EQ and type is not None and type.kind is IRGpuTypeKind.VECTOR:
            self._define(instruction, "all(" + left + " == " + right + ")")
        elif op is IRGpuOp.NE and type is not None and type.kind is IRGpuTypeKind.VECTOR:
            self._define(instruction, "any(" + left + " != " + right + ")")
        else:
            self._define(instruction, left + " " + symbol + " " + right)

    def _convert(self, instruction: IRGpuInstruction) -> None:
        operand = self._value(instruction.operands[0])
        source = self._type_of(instruction.operands[0])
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
        columns: list[str] = []
        for column in range(target.columns):
            text = operand + "[" + str(column) + "]"
            if source.rows != target.rows:
                text = text + "." + self._COMPONENTS[: target.rows]
            columns.append(text)
        self._define(instruction, self._type_name(target) + "(" + ", ".join(columns) + ")")

    def _construct(self, instruction: IRGpuInstruction) -> None:
        type = instruction.type
        values = ", ".join([self._initializer(operand) for operand in instruction.operands])
        if type is not None and type.kind is IRGpuTypeKind.ARRAY:
            self._define(instruction, "{" + values + "}")
        elif type is not None and type.kind is IRGpuTypeKind.STRUCT:
            self._define(instruction, self._ident(type.struct_name) + "{" + values + "}")
        else:
            self._define(instruction, self._type_name(type) + "(" + values + ")")

    def _extract(self, instruction: IRGpuInstruction) -> None:
        operand = self._value(instruction.operands[0])
        source = self._type_of(instruction.operands[0])
        if source is None:
            self._fail("extract needs a typed aggregate")
        if source.kind is IRGpuTypeKind.STRUCT:
            text = operand + "." + self._ident(self._struct_named(source.struct_name).fields[instruction.index].name)
        elif source.kind is IRGpuTypeKind.VECTOR:
            text = operand + "." + self._COMPONENTS[instruction.index]
        else:
            text = operand + "[" + str(instruction.index) + "]"
        self._define(instruction, self._copy_text(text, instruction.type))

    def _builtin(self, instruction: IRGpuInstruction) -> None:
        name = instruction.text
        if name not in self._BUILTINS:
            self._fail("unknown built-in '" + name + "'")
        first = None if not instruction.operands else self._type_of(instruction.operands[0])
        scalar = first is not None and first.kind is IRGpuTypeKind.SCALAR
        if name == "sign" and first is not None and not self._is_float(first):
            # MSL has no integer sign.
            self._define(instruction, "clamp(" + self._value(instruction.operands[0]) + ", -1, 1)")
        elif scalar and name == "dot":
            left = self._value(instruction.operands[0])
            self._define(instruction, left + " * " + self._value(instruction.operands[1]))
        elif scalar and name == "length":
            self._define(instruction, "fabs(" + self._value(instruction.operands[0]) + ")")
        elif scalar and name == "distance":
            left = self._value(instruction.operands[0])
            self._define(instruction, "fabs(" + left + " - " + self._value(instruction.operands[1]) + ")")
        elif scalar and name == "normalize":
            operand = self._value(instruction.operands[0])
            self._define(instruction, operand + " / fabs(" + operand + ")")
        elif scalar and name == "reflect":
            incident = self._value(instruction.operands[0])
            normal = self._value(instruction.operands[1])
            self._define(instruction, incident + " - 2.0f * (" + normal + " * " + incident + ") * " + normal)
        else:
            self._define_or_run(instruction, self._BUILTINS[name] + "(" + self._arguments(instruction) + ")")

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------

    def _texture(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        resource = self._resource(instruction.index)
        name = self._ident(resource.name)
        operands = [self._value(operand) for operand in instruction.operands]
        if op is IRGpuOp.TEXTURE_SIZE:
            size = name + ".get_width(), " + name + ".get_height()"
            if resource.dimension == 2:
                self._define(instruction, "int3(" + size + ", " + name + ".get_array_size())")
            elif resource.dimension == 3:
                self._define(instruction, "int3(" + size + ", " + name + ".get_depth())")
            else:
                self._define(instruction, "int2(" + size + ")")
        elif op is IRGpuOp.TEXTURE_LOAD:
            if resource.dimension == 2:
                text = "uint2(" + operands[0] + ", " + operands[1] + "), uint(" + operands[2] + ")"
            elif resource.dimension == 3:
                text = "uint3(" + operands[0] + ", " + operands[1] + ", " + operands[2] + ")"
            else:
                text = "uint2(" + operands[0] + ", " + operands[1] + ")"
            self._define(instruction, name + ".read(" + text + ")")
        elif op is IRGpuOp.TEXTURE_STORE:
            self._line(name + ".write(" + operands[2] + ", uint2(" + operands[0] + ", " + operands[1] + "));")
        else:
            text = self._sampler_name(instruction.text) + ", " + operands[0]
            following = 1
            if resource.dimension == 2:
                text = text + ", uint(" + operands[1] + ")"
                following = 2
            if op is IRGpuOp.TEXTURE_SAMPLE_LEVEL:
                text = text + ", level(" + operands[following] + ")"
            self._define(instruction, name + ".sample(" + text + ")")

    def _atomic(self, instruction: IRGpuInstruction) -> None:
        target = "&" + self._value(instruction.operands[0])
        if instruction.op is IRGpuOp.ATOMIC_LOAD:
            self._define(instruction, "atomic_load_explicit(" + target + ", memory_order_relaxed)")
            return
        value = self._value(instruction.operands[1])
        if instruction.op is IRGpuOp.ATOMIC_STORE:
            self._line("atomic_store_explicit(" + target + ", " + value + ", memory_order_relaxed);")
            return
        if instruction.text not in self._ATOMIC_UPDATES:
            self._fail("unknown atomic update '" + instruction.text + "'")
        function = self._ATOMIC_UPDATES[instruction.text]
        self._define_or_run(instruction, function + "(" + target + ", " + value + ", memory_order_relaxed)")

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

    def _ends_region(self, op: IRGpuOp | None) -> bool:
        return (
            op is IRGpuOp.BREAK
            or op is IRGpuOp.CONTINUE
            or op is IRGpuOp.SWITCH_BREAK
            or op is IRGpuOp.RETURN
            or op is IRGpuOp.DISCARD
        )

    def _close_case(self) -> None:
        """Ends the open case of the innermost switch, which never falls through."""
        if self._regions and self._regions[-1] == "case":
            if not self._ends_region(self._previous):
                self._line("break;")
            self._close("case")

    def _breaks_from(self, region: str) -> bool:
        """Whether a C `break` here leaves a region of that kind."""
        for index in range(len(self._regions) - 1, -1, -1):
            if self._regions[index] == "loop" or self._regions[index] == "switch":
                return self._regions[index] == region
        return False

    def _control(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.IF:
            self._open("if", "if (" + self._value(instruction.operands[0]) + ") {")
        elif op is IRGpuOp.ELSE:
            if not self._regions or self._regions[-1] != "if":
                self._fail("an else has no open if")
            self._depth -= 1
            self._line("} else {")
            self._depth += 1
        elif op is IRGpuOp.END_IF:
            self._close("if")
        elif op is IRGpuOp.LOOP:
            self._open("loop", "while (true) {")
        elif op is IRGpuOp.END_LOOP:
            self._close("loop")
        elif op is IRGpuOp.BREAK:
            if not self._breaks_from("loop"):
                self._fail("a break does not leave its loop directly")
            self._line("break;")
        elif op is IRGpuOp.CONTINUE:
            self._line("continue;")
        elif op is IRGpuOp.SWITCH:
            self._open("switch", "switch (" + self._value(instruction.operands[0]) + ") {")
        elif op is IRGpuOp.CASE:
            self._close_case()
            labels = ["case " + label.strip() + ":" for label in instruction.text.split(",")]
            self._open("case", " ".join(labels) + " {")
        elif op is IRGpuOp.DEFAULT:
            self._close_case()
            self._open("case", "default: {")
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
            # MSL keeps running after discard_fragment(); the region ends here.
            self._line("discard_fragment();")
            self._line("return;" if self._returns_nothing() else "return {};")

    def _returns_nothing(self) -> bool:
        if self._is_entry:
            return self._entry.stage is IRGpuStage.COMPUTE
        type = self._function.return_type
        return type is None or type.kind is IRGpuTypeKind.VOID

    def _return(self, instruction: IRGpuInstruction) -> None:
        if not instruction.operands:
            self._line("return;")
            return
        value = self._value(instruction.operands[0])
        if not self._is_entry or self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._line("return " + value + ";")
            return
        # A stage result, spread over the attributed members of __StageOut.
        type = self._type_of(instruction.operands[0])
        if type is None or type.kind is not IRGpuTypeKind.STRUCT:
            self._line("return __StageOut{" + value + "};")
            return
        struct = self._struct_named(type.struct_name)
        members = [value + "." + self._ident(struct.fields[field.field_index].name) for field in self._entry.outputs]
        self._line("return __StageOut{" + ", ".join(members) + "};")

    # ------------------------------------------------------------------
    # Instructions
    # ------------------------------------------------------------------

    def _instruction(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op is IRGpuOp.CONST:
            self._define(instruction, self._literal(instruction))
        elif op is IRGpuOp.SPECIALIZATION:
            self._bind(instruction.result, f"__btrc_spec_{instruction.index}", instruction.type)
        elif op is IRGpuOp.PARAM:
            self._param(instruction)
        elif op is IRGpuOp.INPUT:
            self._bind(instruction.result, "__" + instruction.text, instruction.type)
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
            self._define(instruction, self._copy_text(self._value(instruction.operands[0]), instruction.type))
        elif op is IRGpuOp.STORE:
            self._store(instruction)
        elif op in (IRGpuOp.NEG, IRGpuOp.NOT, IRGpuOp.BIT_NOT):
            self._unary(instruction)
        elif op in self._BINARY_SYMBOLS:
            self._binary(instruction)
        elif op is IRGpuOp.SELECT:
            condition = self._value(instruction.operands[0])
            chosen = self._value(instruction.operands[1]) + " : " + self._value(instruction.operands[2])
            self._define(instruction, condition + " ? " + chosen)
        elif op is IRGpuOp.CONVERT:
            self._convert(instruction)
        elif op is IRGpuOp.BITCAST:
            operand = self._value(instruction.operands[0])
            self._define(instruction, "as_type<" + self._type_name(instruction.type) + ">(" + operand + ")")
        elif op is IRGpuOp.SPLAT:
            self._define(
                instruction, self._type_name(instruction.type) + "(" + self._value(instruction.operands[0]) + ")"
            )
        elif op is IRGpuOp.CONSTRUCT:
            self._construct(instruction)
        elif op is IRGpuOp.EXTRACT:
            self._extract(instruction)
        elif op is IRGpuOp.SWIZZLE:
            self._define(instruction, self._value(instruction.operands[0]) + "." + instruction.text)
        elif op is IRGpuOp.CALL:
            callee = self._ident(self._module.functions[instruction.index].name)
            self._define_or_run(instruction, callee + "(" + self._arguments(instruction) + ")")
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
            self._line("threadgroup_barrier(mem_flags::mem_threadgroup);")
        else:
            self._control(instruction)
