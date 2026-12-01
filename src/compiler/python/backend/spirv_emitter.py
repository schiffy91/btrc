"""Stage 6: SPIR-V words for one entry point of an IRGpuModule.

The emitter formats and decides nothing (docs/design/gpu-native.md, section
4). Every value of the IR becomes one SPIR-V result, every reference one
``OpAccessChain``, every local slot one ``OpVariable`` and every structured
region the merge and branch instructions of the same shape, with the labels
the IR assigned.

``GpuSpirvEmitter`` in ``src/compiler/btrc/ir/gpu/Spirv.btrc`` is the same
emitter, function for function; the two must produce identical words.

Module order. The words are the header, then capabilities (in the order of
``_CAPABILITY_ORDER``), the GLSL.std.450 import, the memory model, the entry
point, its execution mode, names, decorations, then types, constants and
global variables in creation order, then functions.

Id allocation. One counter numbers ids from 1 in the order the emitter first
needs them, which is this traversal and nothing else:

1. the GLSL.std.450 import;
2. each binding of ``entry.resources`` in list order (its types, then its
   variable), the uniform block first when the entry names one that no
   resource row carries;
3. each ``SharedMemory`` of ``entry.shared`` in order;
4. each stage input of ``entry.inputs``, then each output of
   ``entry.outputs``, in order;
5. each helper of ``entry.functions`` in order, then the entry's function.
   Within a function: its type, its id, its parameters, the entry label, the
   locals in slot order, then the instructions in order. An instruction
   allocates what it needs left to right: types and constants before the
   result that uses them, a label when it is first named, a built-in input
   variable when it is first read.

A type, constant or variable is declared where it is first needed and is
shared afterwards, so two runs over one module allocate the same ids.

Types come in two families. A value in a function has a plain type: ``bool``
is ``OpTypeBool`` and structs and arrays carry no layout. Memory behind a
binding has a layout type: every struct member has its ``Offset``, every
array its ``ArrayStride``, every matrix member ``ColMajor`` and
``MatrixStride``, all from the IR, and a ``bool`` is an 8-bit unsigned
integer. A load or store through a binding converts between the two.
"""

from __future__ import annotations

from typing import ClassVar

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


class SpirvEmitter:
    """Formats one ``IRGpuEntry`` as a self-contained SPIR-V 1.5 module."""

    _MAGIC: ClassVar[int] = 0x07230203
    _VERSION: ClassVar[int] = 0x00010500

    # Instructions.
    _OP_NAME: ClassVar[int] = 5
    _OP_EXT_INST_IMPORT: ClassVar[int] = 11
    _OP_EXT_INST: ClassVar[int] = 12
    _OP_MEMORY_MODEL: ClassVar[int] = 14
    _OP_ENTRY_POINT: ClassVar[int] = 15
    _OP_EXECUTION_MODE: ClassVar[int] = 16
    _OP_CAPABILITY: ClassVar[int] = 17
    _OP_TYPE_VOID: ClassVar[int] = 19
    _OP_TYPE_BOOL: ClassVar[int] = 20
    _OP_TYPE_INT: ClassVar[int] = 21
    _OP_TYPE_FLOAT: ClassVar[int] = 22
    _OP_TYPE_VECTOR: ClassVar[int] = 23
    _OP_TYPE_MATRIX: ClassVar[int] = 24
    _OP_TYPE_IMAGE: ClassVar[int] = 25
    _OP_TYPE_SAMPLER: ClassVar[int] = 26
    _OP_TYPE_SAMPLED_IMAGE: ClassVar[int] = 27
    _OP_TYPE_ARRAY: ClassVar[int] = 28
    _OP_TYPE_RUNTIME_ARRAY: ClassVar[int] = 29
    _OP_TYPE_STRUCT: ClassVar[int] = 30
    _OP_TYPE_POINTER: ClassVar[int] = 32
    _OP_TYPE_FUNCTION: ClassVar[int] = 33
    _OP_CONSTANT_TRUE: ClassVar[int] = 41
    _OP_CONSTANT_FALSE: ClassVar[int] = 42
    _OP_SPEC_CONSTANT_FALSE: ClassVar[int] = 49
    _OP_SPEC_CONSTANT: ClassVar[int] = 50
    _OP_CONSTANT: ClassVar[int] = 43
    _OP_CONSTANT_COMPOSITE: ClassVar[int] = 44
    _OP_FUNCTION: ClassVar[int] = 54
    _OP_FUNCTION_PARAMETER: ClassVar[int] = 55
    _OP_FUNCTION_END: ClassVar[int] = 56
    _OP_FUNCTION_CALL: ClassVar[int] = 57
    _OP_VARIABLE: ClassVar[int] = 59
    _OP_LOAD: ClassVar[int] = 61
    _OP_STORE: ClassVar[int] = 62
    _OP_ACCESS_CHAIN: ClassVar[int] = 65
    _OP_DECORATE: ClassVar[int] = 71
    _OP_MEMBER_DECORATE: ClassVar[int] = 72
    _OP_VECTOR_SHUFFLE: ClassVar[int] = 79
    _OP_COMPOSITE_CONSTRUCT: ClassVar[int] = 80
    _OP_COMPOSITE_EXTRACT: ClassVar[int] = 81
    _OP_COMPOSITE_INSERT: ClassVar[int] = 82
    _OP_TRANSPOSE: ClassVar[int] = 84
    _OP_SAMPLED_IMAGE: ClassVar[int] = 86
    _OP_IMAGE_SAMPLE_IMPLICIT_LOD: ClassVar[int] = 87
    _OP_IMAGE_SAMPLE_EXPLICIT_LOD: ClassVar[int] = 88
    _OP_IMAGE_FETCH: ClassVar[int] = 95
    _OP_IMAGE_READ: ClassVar[int] = 98
    _OP_IMAGE_WRITE: ClassVar[int] = 99
    _OP_IMAGE: ClassVar[int] = 100
    _OP_IMAGE_QUERY_SIZE_LOD: ClassVar[int] = 103
    _OP_IMAGE_QUERY_SIZE: ClassVar[int] = 104
    _OP_CONVERT_F_TO_U: ClassVar[int] = 109
    _OP_CONVERT_F_TO_S: ClassVar[int] = 110
    _OP_CONVERT_S_TO_F: ClassVar[int] = 111
    _OP_CONVERT_U_TO_F: ClassVar[int] = 112
    _OP_U_CONVERT: ClassVar[int] = 113
    _OP_S_CONVERT: ClassVar[int] = 114
    _OP_F_CONVERT: ClassVar[int] = 115
    _OP_BITCAST: ClassVar[int] = 124
    _OP_S_NEGATE: ClassVar[int] = 126
    _OP_F_NEGATE: ClassVar[int] = 127
    _OP_I_ADD: ClassVar[int] = 128
    _OP_F_ADD: ClassVar[int] = 129
    _OP_I_SUB: ClassVar[int] = 130
    _OP_F_SUB: ClassVar[int] = 131
    _OP_I_MUL: ClassVar[int] = 132
    _OP_F_MUL: ClassVar[int] = 133
    _OP_U_DIV: ClassVar[int] = 134
    _OP_S_DIV: ClassVar[int] = 135
    _OP_F_DIV: ClassVar[int] = 136
    _OP_U_MOD: ClassVar[int] = 137
    _OP_S_REM: ClassVar[int] = 138
    _OP_F_REM: ClassVar[int] = 140
    _OP_MATRIX_TIMES_SCALAR: ClassVar[int] = 143
    _OP_VECTOR_TIMES_MATRIX: ClassVar[int] = 144
    _OP_MATRIX_TIMES_VECTOR: ClassVar[int] = 145
    _OP_MATRIX_TIMES_MATRIX: ClassVar[int] = 146
    _OP_DOT: ClassVar[int] = 148
    _OP_ANY: ClassVar[int] = 154
    _OP_ALL: ClassVar[int] = 155
    _OP_IS_NAN: ClassVar[int] = 156
    _OP_IS_INF: ClassVar[int] = 157
    _OP_LOGICAL_EQUAL: ClassVar[int] = 164
    _OP_LOGICAL_NOT_EQUAL: ClassVar[int] = 165
    _OP_LOGICAL_OR: ClassVar[int] = 166
    _OP_LOGICAL_AND: ClassVar[int] = 167
    _OP_LOGICAL_NOT: ClassVar[int] = 168
    _OP_SELECT: ClassVar[int] = 169
    _OP_I_EQUAL: ClassVar[int] = 170
    _OP_I_NOT_EQUAL: ClassVar[int] = 171
    _OP_U_GREATER_THAN: ClassVar[int] = 172
    _OP_S_GREATER_THAN: ClassVar[int] = 173
    _OP_U_GREATER_THAN_EQUAL: ClassVar[int] = 174
    _OP_S_GREATER_THAN_EQUAL: ClassVar[int] = 175
    _OP_U_LESS_THAN: ClassVar[int] = 176
    _OP_S_LESS_THAN: ClassVar[int] = 177
    _OP_U_LESS_THAN_EQUAL: ClassVar[int] = 178
    _OP_S_LESS_THAN_EQUAL: ClassVar[int] = 179
    _OP_F_ORD_EQUAL: ClassVar[int] = 180
    _OP_F_UNORD_NOT_EQUAL: ClassVar[int] = 183
    _OP_F_ORD_LESS_THAN: ClassVar[int] = 184
    _OP_F_ORD_GREATER_THAN: ClassVar[int] = 186
    _OP_F_ORD_LESS_THAN_EQUAL: ClassVar[int] = 188
    _OP_F_ORD_GREATER_THAN_EQUAL: ClassVar[int] = 190
    _OP_SHIFT_RIGHT_LOGICAL: ClassVar[int] = 194
    _OP_SHIFT_RIGHT_ARITHMETIC: ClassVar[int] = 195
    _OP_SHIFT_LEFT_LOGICAL: ClassVar[int] = 196
    _OP_BITWISE_OR: ClassVar[int] = 197
    _OP_BITWISE_XOR: ClassVar[int] = 198
    _OP_BITWISE_AND: ClassVar[int] = 199
    _OP_NOT: ClassVar[int] = 200
    _OP_BIT_REVERSE: ClassVar[int] = 204
    _OP_BIT_COUNT: ClassVar[int] = 205
    _OP_CONTROL_BARRIER: ClassVar[int] = 224
    _OP_ATOMIC_LOAD: ClassVar[int] = 227
    _OP_ATOMIC_STORE: ClassVar[int] = 228
    _OP_ATOMIC_EXCHANGE: ClassVar[int] = 229
    _OP_ATOMIC_I_ADD: ClassVar[int] = 234
    _OP_ATOMIC_I_SUB: ClassVar[int] = 235
    _OP_ATOMIC_S_MIN: ClassVar[int] = 236
    _OP_ATOMIC_U_MIN: ClassVar[int] = 237
    _OP_ATOMIC_S_MAX: ClassVar[int] = 238
    _OP_ATOMIC_U_MAX: ClassVar[int] = 239
    _OP_ATOMIC_AND: ClassVar[int] = 240
    _OP_ATOMIC_OR: ClassVar[int] = 241
    _OP_ATOMIC_XOR: ClassVar[int] = 242
    _OP_LOOP_MERGE: ClassVar[int] = 246
    _OP_SELECTION_MERGE: ClassVar[int] = 247
    _OP_LABEL: ClassVar[int] = 248
    _OP_BRANCH: ClassVar[int] = 249
    _OP_BRANCH_CONDITIONAL: ClassVar[int] = 250
    _OP_SWITCH: ClassVar[int] = 251
    _OP_KILL: ClassVar[int] = 252
    _OP_RETURN: ClassVar[int] = 253
    _OP_RETURN_VALUE: ClassVar[int] = 254
    _OP_UNREACHABLE: ClassVar[int] = 255
    _OP_COPY_LOGICAL: ClassVar[int] = 400

    # Decorations.
    _DECORATION_SPEC_ID: ClassVar[int] = 1
    _DECORATION_BLOCK: ClassVar[int] = 2
    _DECORATION_COL_MAJOR: ClassVar[int] = 5
    _DECORATION_ARRAY_STRIDE: ClassVar[int] = 6
    _DECORATION_MATRIX_STRIDE: ClassVar[int] = 7
    _DECORATION_BUILT_IN: ClassVar[int] = 11
    _DECORATION_FLAT: ClassVar[int] = 14
    _DECORATION_NON_WRITABLE: ClassVar[int] = 24
    _DECORATION_NON_READABLE: ClassVar[int] = 25
    _DECORATION_LOCATION: ClassVar[int] = 30
    _DECORATION_BINDING: ClassVar[int] = 33
    _DECORATION_DESCRIPTOR_SET: ClassVar[int] = 34
    _DECORATION_OFFSET: ClassVar[int] = 35
    _DECORATION_NO_CONTRACTION: ClassVar[int] = 42

    _BUILT_IN_POSITION: ClassVar[int] = 0
    _BUILT_IN_FRAG_COORD: ClassVar[int] = 15
    _BUILT_IN_WORKGROUP_ID: ClassVar[int] = 26
    _BUILT_IN_LOCAL_INVOCATION_ID: ClassVar[int] = 27
    _BUILT_IN_GLOBAL_INVOCATION_ID: ClassVar[int] = 28
    _BUILT_IN_VERTEX_INDEX: ClassVar[int] = 42
    _BUILT_IN_INSTANCE_INDEX: ClassVar[int] = 43

    _STORAGE_UNIFORM_CONSTANT: ClassVar[int] = 0
    _STORAGE_INPUT: ClassVar[int] = 1
    _STORAGE_OUTPUT: ClassVar[int] = 3
    _STORAGE_WORKGROUP: ClassVar[int] = 4
    _STORAGE_FUNCTION: ClassVar[int] = 7
    _STORAGE_STORAGE_BUFFER: ClassVar[int] = 12

    _MODEL_VERTEX: ClassVar[int] = 0
    _MODEL_FRAGMENT: ClassVar[int] = 4
    _MODEL_COMPUTE: ClassVar[int] = 5
    _MODE_ORIGIN_UPPER_LEFT: ClassVar[int] = 7
    _MODE_LOCAL_SIZE: ClassVar[int] = 17

    _CAPABILITY_SHADER: ClassVar[int] = 1
    _CAPABILITY_FLOAT16: ClassVar[int] = 9
    _CAPABILITY_INT64: ClassVar[int] = 11
    _CAPABILITY_INT16: ClassVar[int] = 22
    _CAPABILITY_INT8: ClassVar[int] = 39
    _CAPABILITY_STORAGE_IMAGE_EXTENDED_FORMATS: ClassVar[int] = 49
    _CAPABILITY_IMAGE_QUERY: ClassVar[int] = 50
    _CAPABILITY_STORAGE_IMAGE_WRITE_WITHOUT_FORMAT: ClassVar[int] = 56
    _CAPABILITY_STORAGE_BUFFER_16BIT_ACCESS: ClassVar[int] = 4433
    _CAPABILITY_STORAGE_BUFFER_8BIT_ACCESS: ClassVar[int] = 4448
    # The order capabilities are declared in, whatever order they were needed in.
    _CAPABILITY_ORDER: ClassVar[tuple[int, ...]] = (1, 9, 11, 22, 39, 49, 50, 56, 4433, 4448)

    _DIM_2D: ClassVar[int] = 1
    _DIM_3D: ClassVar[int] = 2
    _IMAGE_OPERAND_LOD: ClassVar[int] = 2
    # OpControlBarrier and atomics: Device and Workgroup scopes, and the
    # AcquireRelease | WorkgroupMemory semantics of a workgroup barrier.
    _SCOPE_DEVICE: ClassVar[int] = 1
    _SCOPE_WORKGROUP: ClassVar[int] = 2
    _SEMANTICS_NONE: ClassVar[int] = 0
    _SEMANTICS_WORKGROUP_BARRIER: ClassVar[int] = 0x108

    # Region kinds of the open-region stack.
    _REGION_IF: ClassVar[int] = 1
    _REGION_LOOP: ClassVar[int] = 2
    _REGION_SWITCH: ClassVar[int] = 3

    _MASK32: ClassVar[int] = 0xFFFFFFFF
    _MASK64: ClassVar[int] = 0xFFFFFFFFFFFFFFFF

    # GLSL.std.450 extended instructions a built-in spelling may name.
    _GLSL_INSTRUCTIONS: ClassVar[tuple[tuple[str, int], ...]] = (
        ("Round", 1),
        ("RoundEven", 2),
        ("Trunc", 3),
        ("FAbs", 4),
        ("SAbs", 5),
        ("FSign", 6),
        ("SSign", 7),
        ("Floor", 8),
        ("Ceil", 9),
        ("Fract", 10),
        ("Sin", 13),
        ("Cos", 14),
        ("Tan", 15),
        ("Asin", 16),
        ("Acos", 17),
        ("Atan", 18),
        ("Sinh", 19),
        ("Cosh", 20),
        ("Tanh", 21),
        ("Atan2", 25),
        ("Pow", 26),
        ("Exp", 27),
        ("Log", 28),
        ("Exp2", 29),
        ("Log2", 30),
        ("Sqrt", 31),
        ("InverseSqrt", 32),
        ("Determinant", 33),
        ("FMin", 37),
        ("UMin", 38),
        ("SMin", 39),
        ("FMax", 40),
        ("UMax", 41),
        ("SMax", 42),
        ("FClamp", 43),
        ("UClamp", 44),
        ("SClamp", 45),
        ("FMix", 46),
        ("Step", 48),
        ("SmoothStep", 49),
        ("Fma", 50),
        ("PackUnorm4x8", 55),
        ("UnpackUnorm4x8", 64),
        ("Length", 66),
        ("Distance", 67),
        ("Cross", 68),
        ("Normalize", 69),
        ("Reflect", 71),
    )

    # Core instructions a built-in spelling may name.
    _CORE_INSTRUCTIONS: ClassVar[tuple[tuple[str, int], ...]] = (
        ("OpFAdd", 129),
        ("OpFSub", 131),
        ("OpFMul", 133),
        ("OpFDiv", 136),
        ("OpDot", 148),
        ("OpIsNan", 156),
        ("OpIsInf", 157),
        ("OpBitCount", 205),
        ("OpBitReverse", 204),
        ("OpTranspose", 84),
    )

    # The SPIR-V column of the built-in functions of src/language/gpu.toml,
    # in that file's spelling grammar: function, operand class, spelling.
    # `GLSL.<Name>` is an extended instruction, `Op<Name>` a core one, `$n`
    # an argument, a number a constant of the result type; a bare name takes
    # the arguments in order. Operand classes: f fv i iv u uv m, or default.
    _BUILTIN_SPELLINGS: ClassVar[tuple[tuple[str, str, str], ...]] = (
        ("abs", "default", "GLSL.SAbs"),
        ("abs", "f", "GLSL.FAbs"),
        ("abs", "fv", "GLSL.FAbs"),
        ("abs", "u", "$0"),
        ("abs", "uv", "$0"),
        ("min", "default", "GLSL.SMin"),
        ("min", "f", "GLSL.FMin"),
        ("min", "fv", "GLSL.FMin"),
        ("min", "u", "GLSL.UMin"),
        ("min", "uv", "GLSL.UMin"),
        ("max", "default", "GLSL.SMax"),
        ("max", "f", "GLSL.FMax"),
        ("max", "fv", "GLSL.FMax"),
        ("max", "u", "GLSL.UMax"),
        ("max", "uv", "GLSL.UMax"),
        ("clamp", "default", "GLSL.SClamp"),
        ("clamp", "f", "GLSL.FClamp"),
        ("clamp", "fv", "GLSL.FClamp"),
        ("clamp", "u", "GLSL.UClamp"),
        ("clamp", "uv", "GLSL.UClamp"),
        ("sign", "default", "GLSL.FSign"),
        ("sign", "i", "GLSL.SSign"),
        ("sign", "iv", "GLSL.SSign"),
        ("floor", "default", "GLSL.Floor"),
        ("ceil", "default", "GLSL.Ceil"),
        ("round", "default", "OpFMul(GLSL.FSign($0), GLSL.Floor(OpFAdd(GLSL.FAbs($0), 0.5)))"),
        ("trunc", "default", "GLSL.Trunc"),
        ("fract", "default", "GLSL.Fract"),
        ("sqrt", "default", "GLSL.Sqrt"),
        ("inverseSqrt", "default", "GLSL.InverseSqrt"),
        ("exp", "default", "GLSL.Exp"),
        ("exp2", "default", "GLSL.Exp2"),
        ("log", "default", "GLSL.Log"),
        ("log2", "default", "GLSL.Log2"),
        ("pow", "default", "GLSL.Pow"),
        ("sin", "default", "GLSL.Sin"),
        ("cos", "default", "GLSL.Cos"),
        ("tan", "default", "GLSL.Tan"),
        ("asin", "default", "GLSL.Asin"),
        ("acos", "default", "GLSL.Acos"),
        ("atan", "default", "GLSL.Atan"),
        ("atan2", "default", "GLSL.Atan2"),
        ("sinh", "default", "GLSL.Sinh"),
        ("cosh", "default", "GLSL.Cosh"),
        ("tanh", "default", "GLSL.Tanh"),
        ("saturate", "default", "GLSL.FClamp($0, 0.0, 1.0)"),
        ("mix", "default", "OpFAdd($0, OpFMul(OpFSub($1, $0), $2))"),
        ("step", "default", "GLSL.Step"),
        ("smoothstep", "default", "GLSL.SmoothStep"),
        ("fma", "default", "GLSL.Fma"),
        ("dot", "default", "OpDot"),
        ("dot", "f", "OpFMul($0, $1)"),
        ("cross", "default", "GLSL.Cross"),
        ("length", "default", "GLSL.Length"),
        ("length", "f", "GLSL.FAbs"),
        ("distance", "default", "GLSL.Distance"),
        ("distance", "f", "GLSL.FAbs(OpFSub($0, $1))"),
        ("normalize", "default", "GLSL.Normalize"),
        ("normalize", "f", "GLSL.FSign"),
        ("reflect", "default", "GLSL.Reflect"),
        ("reflect", "f", "OpFSub($0, OpFMul(OpFMul(OpFMul(2.0, $1), $1), $0))"),
        ("isNan", "default", "OpIsNan"),
        ("isInf", "default", "OpIsInf"),
        ("pack4x8unorm", "default", "GLSL.PackUnorm4x8"),
        ("unpack4x8unorm", "default", "GLSL.UnpackUnorm4x8"),
        ("countOneBits", "default", "OpBitCount"),
        ("reverseBits", "default", "OpBitReverse"),
        ("transpose", "default", "OpTranspose"),
        ("determinant", "default", "GLSL.Determinant"),
    )

    # The two BFloat16 conversions of src/language/gpu.toml, one step per
    # entry: "NAME = OPERATION OPERANDS" on 32-bit unsigned words, `value`
    # the input and `result` the output.
    _BFLOAT16_TO_FLOAT: ClassVar[tuple[str, ...]] = (
        "wide = zero_extend value",
        "bits = shift_left wide 16",
        "result = bitcast_float bits",
    )
    _BFLOAT16_FROM_FLOAT: ClassVar[tuple[str, ...]] = (
        "bits = bitcast_uint value",
        "high = shift_right bits 16",
        "tie = and high 1",
        "bias = add tie 32767",
        "rounded = add bits bias",
        "nearest = shift_right rounded 16",
        "quiet = or high 64",
        "is_nan = is_nan value",
        "result = select is_nan quiet nearest",
    )

    # Storage image formats: the BtrcGpuFormat value, then the SPIR-V
    # ImageFormat (0 is Unknown), as in the `spirv` column of gpu.toml.
    _IMAGE_FORMATS: ClassVar[tuple[tuple[int, int], ...]] = (
        (1, 15),
        (2, 13),
        (3, 4),
        (5, 0),
        (7, 11),
        (8, 38),
        (9, 9),
        (10, 7),
        (11, 2),
        (12, 33),
        (13, 24),
        (14, 3),
        (15, 6),
        (16, 1),
    )
    # ImageFormat values every Vulkan device supports for storage images;
    # the others need StorageImageExtendedFormats.
    _BASE_IMAGE_FORMATS: ClassVar[tuple[int, ...]] = (1, 2, 3, 4, 5, 21, 22, 23, 24, 30, 31, 32, 33)

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> list[int]:
        return cls(module, entry)._emit()

    def __init__(self, module: IRGpuModule, entry: IRGpuEntry) -> None:
        self._module = module
        self._entry = entry
        self._next_id = 1
        self._glsl = 0
        self._capabilities: list[int] = []
        self._names: list[int] = []
        self._decorations: list[int] = []
        self._globals: list[int] = []
        self._functions: list[int] = []
        self._interface: list[int] = []
        # Every type, constant and pointer declared so far, by its key.
        self._ids: dict[str, int] = {}
        self._specializations: list[int] = []
        self._structs: dict[str, IRGpuStruct] = {}
        self._uniform_variable = 0
        self._uniform_struct = ""
        self._resource_variables: dict[int, int] = {}
        self._resources: dict[int, IRGpuResource] = {}
        self._shared_variables: list[int] = []
        self._input_variables: list[int] = []
        self._output_variables: list[int] = []
        self._built_in_variables: dict[str, int] = {}
        self._function_ids: dict[int, int] = {}
        self._entry_function_id = 0
        # The function being emitted.
        self._function: IRGpuFunction = IRGpuFunction()
        self._is_entry = False
        self._body: list[int] = []
        self._values: list[int] = []
        self._value_types: list[IRGpuType | None] = []
        self._value_storage: list[int] = []
        self._labels: list[int] = []
        self._locals: list[int] = []
        self._parameters: list[int] = []
        self._terminated = False
        self._region_kinds: list[int] = []
        self._region_merges: list[int] = []
        self._region_others: list[int] = []
        self._region_headers: list[int] = []
        self._region_reach: list[int] = []
        # The built-in spelling being interpreted and the reading position.
        self._template = ""
        self._cursor = 0

    # ------------------------------------------------------------------
    # Module assembly
    # ------------------------------------------------------------------

    def _emit(self) -> list[int]:
        for struct in self._module.structs:
            self._structs[struct.name] = struct
        self._require(self._CAPABILITY_SHADER)
        self._glsl = self._new_id()
        for index, slot in enumerate(self._entry.specializations):
            type_id = self._plain_type(slot.type)
            result = self._new_id()
            operands = [type_id, result]
            opcode = self._OP_SPEC_CONSTANT_FALSE
            if slot.type.scalar is not IRGpuScalar.BOOL:
                opcode = self._OP_SPEC_CONSTANT
                operands.extend([0, 0] if self._width(slot.type.scalar) == 64 else [0])
            self._instruction(self._globals, opcode, operands)
            self._decorate(result, self._DECORATION_SPEC_ID, [index])
            self._specializations.append(result)
        self._declare_bindings()
        self._declare_shared()
        self._declare_stage_interface()
        for index in self._entry.functions:
            if index != self._entry.function_index:
                self._emit_function(index, False)
        if self._entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            self._emit_function(self._entry.function_index, False)
            stage_fn_id = self._function_ids[self._entry.function_index]
            stage_fn = self._module.functions[self._entry.function_index]
            ret_tid = self._plain_type(stage_fn.return_type)
            arg_tid = self._plain_type(stage_fn.params[0].type)
            null_arg = self._new_id()
            self._instruction(self._globals, 46, [arg_tid, null_arg])
            void_tid = self._void_type()
            wrapper_ft = self._function_type(void_tid, [])
            wrapper_id = self._new_id()
            self._entry_function_id = wrapper_id
            self._name(wrapper_id, self._entry.symbol)
            wbody: list[int] = []
            self._instruction(wbody, self._OP_FUNCTION, [void_tid, wrapper_id, 0, wrapper_ft])
            self._instruction(wbody, self._OP_LABEL, [self._new_id()])
            call_res = self._new_id()
            self._instruction(wbody, self._OP_FUNCTION_CALL, [ret_tid, call_res, stage_fn_id, null_arg])
            self._instruction(wbody, self._OP_RETURN, [])
            self._instruction(wbody, self._OP_FUNCTION_END, [])
            self._functions.extend(wbody)
        else:
            self._emit_function(self._entry.function_index, True)
        return self._assemble()

    def _assemble(self) -> list[int]:
        words: list[int] = [self._MAGIC, self._VERSION, 0, self._next_id, 0]
        for capability in self._CAPABILITY_ORDER:
            if capability in self._capabilities:
                self._instruction(words, self._OP_CAPABILITY, [capability])
        self._instruction(words, self._OP_EXT_INST_IMPORT, [self._glsl, *self._string_words("GLSL.std.450")])
        self._instruction(words, self._OP_MEMORY_MODEL, [0, 1])
        entry_point: list[int] = [self._execution_model(), self._entry_function_id]
        entry_point.extend(self._string_words(self._entry.symbol))
        entry_point.extend(self._interface)
        self._instruction(words, self._OP_ENTRY_POINT, entry_point)
        if self._entry.stage in (IRGpuStage.COMPUTE, IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
            size = self._entry.workgroup_size
            mode = [self._entry_function_id, self._MODE_LOCAL_SIZE, size[0], size[1], size[2]]
            self._instruction(words, self._OP_EXECUTION_MODE, mode)
        if self._entry.stage == IRGpuStage.PIXEL:
            mode = [self._entry_function_id, self._MODE_ORIGIN_UPPER_LEFT]
            self._instruction(words, self._OP_EXECUTION_MODE, mode)
        words.extend(self._names)
        words.extend(self._decorations)
        words.extend(self._globals)
        words.extend(self._functions)
        return words

    def _execution_model(self) -> int:
        if self._entry.stage == IRGpuStage.VERTEX:
            return self._MODEL_VERTEX
        if self._entry.stage == IRGpuStage.PIXEL:
            return self._MODEL_FRAGMENT
        return self._MODEL_COMPUTE

    def _fail(self, message: str) -> None:
        from src.compiler.python.backend.gpu_shaders import GpuEmissionError

        raise GpuEmissionError(f"SPIR-V emitter: {self._entry.name}: {message}")

    def _new_id(self) -> int:
        result = self._next_id
        self._next_id = self._next_id + 1
        return result

    def _require(self, capability: int) -> None:
        if capability not in self._capabilities:
            self._capabilities.append(capability)

    def _instruction(self, words: list[int], opcode: int, operands: list[int]) -> None:
        words.append(((len(operands) + 1) << 16) | opcode)
        for operand in operands:
            words.append(operand & self._MASK32)

    def _string_words(self, text: str) -> list[int]:
        """The literal string encoding: UTF-8 bytes, a NUL, zero padding,
        four bytes to a word with the first byte lowest."""
        words: list[int] = []
        word = 0
        shift = 0
        for byte in text.encode("utf-8"):
            word = word | (byte << shift)
            shift = shift + 8
            if shift == 32:
                words.append(word)
                word = 0
                shift = 0
        words.append(word)
        return words

    def _name(self, target: int, text: str) -> None:
        self._instruction(self._names, self._OP_NAME, [target, *self._string_words(text)])

    def _decorate(self, target: int, decoration: int, operands: list[int]) -> None:
        self._instruction(self._decorations, self._OP_DECORATE, [target, decoration, *operands])

    def _decorate_member(self, target: int, member: int, decoration: int, operands: list[int]) -> None:
        self._instruction(self._decorations, self._OP_MEMBER_DECORATE, [target, member, decoration, *operands])

    # ------------------------------------------------------------------
    # Type model helpers
    # ------------------------------------------------------------------

    def _scalar_name(self, scalar: IRGpuScalar | None) -> str:
        if scalar is None:
            return "none"
        return scalar.value

    def _type_key(self, type: IRGpuType) -> str:
        if type.kind == IRGpuTypeKind.SCALAR:
            return self._scalar_name(type.scalar)
        if type.kind == IRGpuTypeKind.VECTOR:
            return self._scalar_name(type.scalar) + "x" + str(type.rows)
        if type.kind == IRGpuTypeKind.MATRIX:
            return self._scalar_name(type.scalar) + "x" + str(type.columns) + "x" + str(type.rows)
        if type.kind == IRGpuTypeKind.ARRAY:
            return "[" + self._type_key(self._element(type)) + ";" + str(type.length) + "]"
        if type.kind == IRGpuTypeKind.STRUCT:
            return "struct." + type.struct_name
        if type.kind == IRGpuTypeKind.ATOMIC:
            return "atomic." + self._scalar_name(type.scalar)
        return "void"

    def _scalar_of(self, scalar: IRGpuScalar | None) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=scalar)

    def _vector_of(self, scalar: IRGpuScalar | None, rows: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=scalar, rows=rows)

    def _array_of(self, element: IRGpuType, length: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.ARRAY, element=element, length=length)

    def _with_scalar(self, type: IRGpuType, scalar: IRGpuScalar) -> IRGpuType:
        """`type` with another component type: a scalar or a vector."""
        if type.kind == IRGpuTypeKind.VECTOR:
            return self._vector_of(scalar, type.rows)
        return self._scalar_of(scalar)

    def _element(self, type: IRGpuType) -> IRGpuType:
        """What one index step into `type` yields."""
        if type.kind == IRGpuTypeKind.ARRAY and type.element is not None:
            return type.element
        if type.kind == IRGpuTypeKind.VECTOR:
            return self._scalar_of(type.scalar)
        if type.kind == IRGpuTypeKind.MATRIX:
            return self._vector_of(type.scalar, type.rows)
        self._fail("type " + self._type_key(type) + " has no elements")
        return type

    def _struct(self, name: str) -> IRGpuStruct:
        if name not in self._structs:
            self._fail("struct " + name + " is not in the module")
        return self._structs[name]

    def _is_float(self, scalar: IRGpuScalar | None) -> bool:
        return scalar in (IRGpuScalar.FLOAT, IRGpuScalar.FLOAT16)

    def _is_signed(self, scalar: IRGpuScalar | None) -> bool:
        return scalar in (IRGpuScalar.INT, IRGpuScalar.INT64)

    def _is_bool(self, scalar: IRGpuScalar | None) -> bool:
        return scalar == IRGpuScalar.BOOL

    def _width(self, scalar: IRGpuScalar | None) -> int:
        if scalar in (IRGpuScalar.BOOL, IRGpuScalar.UINT8):
            return 8
        if scalar in (IRGpuScalar.FLOAT16, IRGpuScalar.BFLOAT16):
            return 16
        if scalar in (IRGpuScalar.INT64, IRGpuScalar.UINT64):
            return 64
        return 32

    def _size_of(self, type: IRGpuType) -> int:
        """The byte size section 2.6 gives `type`: its ArrayStride as an
        array element and its MatrixStride as a matrix column."""
        if type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.ATOMIC):
            return self._width(type.scalar) // 8
        if type.kind == IRGpuTypeKind.VECTOR:
            component = self._width(type.scalar) // 8
            if type.rows == 2:
                return 2 * component
            return 4 * component
        if type.kind == IRGpuTypeKind.MATRIX:
            return type.columns * self._size_of(self._vector_of(type.scalar, type.rows))
        if type.kind == IRGpuTypeKind.ARRAY:
            return type.length * self._size_of(self._element(type))
        if type.kind == IRGpuTypeKind.STRUCT:
            return self._struct(type.struct_name).size
        return 0

    def _same_representation(self, type: IRGpuType) -> bool:
        """Whether the plain and the layout type of `type` are one type."""
        if type.kind == IRGpuTypeKind.SCALAR:
            return not self._is_bool(type.scalar)
        return type.kind in (IRGpuTypeKind.VECTOR, IRGpuTypeKind.MATRIX, IRGpuTypeKind.ATOMIC)

    def _contains_bool(self, type: IRGpuType) -> bool:
        if type.kind == IRGpuTypeKind.SCALAR:
            return self._is_bool(type.scalar)
        if type.kind == IRGpuTypeKind.ARRAY:
            return self._contains_bool(self._element(type))
        if type.kind == IRGpuTypeKind.STRUCT:
            for field in self._struct(type.struct_name).fields:
                if self._contains_bool(field.type):
                    return True
        return False

    def _matrix_stride(self, type: IRGpuType) -> int:
        """The column stride of a matrix or of an array of matrices, else 0."""
        if type.kind == IRGpuTypeKind.MATRIX:
            return self._size_of(self._vector_of(type.scalar, type.rows))
        if type.kind == IRGpuTypeKind.ARRAY:
            return self._matrix_stride(self._element(type))
        return 0

    # ------------------------------------------------------------------
    # Type declarations
    # ------------------------------------------------------------------

    def _declare(self, key: str, opcode: int, operands: list[int]) -> int:
        """Declares a type whose result id is its first word."""
        result = self._new_id()
        self._instruction(self._globals, opcode, [result, *operands])
        self._ids[key] = result
        return result

    def _void_type(self) -> int:
        if "t:void" in self._ids:
            return self._ids["t:void"]
        return self._declare("t:void", self._OP_TYPE_VOID, [])

    def _bool_type(self) -> int:
        if "t:bool" in self._ids:
            return self._ids["t:bool"]
        return self._declare("t:bool", self._OP_TYPE_BOOL, [])

    def _int_type(self, width: int, signed: bool) -> int:
        key = "t:u" + str(width)
        if signed:
            key = "t:i" + str(width)
        if key in self._ids:
            return self._ids[key]
        if width == 8:
            self._require(self._CAPABILITY_INT8)
        if width == 16:
            self._require(self._CAPABILITY_INT16)
        if width == 64:
            self._require(self._CAPABILITY_INT64)
        signedness = 0
        if signed:
            signedness = 1
        return self._declare(key, self._OP_TYPE_INT, [width, signedness])

    def _float_type(self, width: int) -> int:
        key = "t:f" + str(width)
        if key in self._ids:
            return self._ids[key]
        if width == 16:
            self._require(self._CAPABILITY_FLOAT16)
        return self._declare(key, self._OP_TYPE_FLOAT, [width])

    def _scalar_type(self, scalar: IRGpuScalar | None) -> int:
        if scalar is None:
            self._fail("a type has no scalar")
        if self._is_bool(scalar):
            return self._bool_type()
        if self._is_float(scalar):
            return self._float_type(self._width(scalar))
        return self._int_type(self._width(scalar), self._is_signed(scalar))

    def _plain_type(self, type: IRGpuType) -> int:
        """The type of a value of `type` inside a function."""
        if type.kind == IRGpuTypeKind.VOID:
            return self._void_type()
        if type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.ATOMIC):
            return self._scalar_type(type.scalar)
        key = "t:" + self._type_key(type)
        if key in self._ids:
            return self._ids[key]
        if type.kind == IRGpuTypeKind.VECTOR:
            component = self._scalar_type(type.scalar)
            return self._declare(key, self._OP_TYPE_VECTOR, [component, type.rows])
        if type.kind == IRGpuTypeKind.MATRIX:
            column = self._plain_type(self._vector_of(type.scalar, type.rows))
            return self._declare(key, self._OP_TYPE_MATRIX, [column, type.columns])
        if type.kind == IRGpuTypeKind.ARRAY:
            element = self._plain_type(self._element(type))
            length = self._constant_u32(type.length)
            return self._declare(key, self._OP_TYPE_ARRAY, [element, length])
        struct = self._struct(type.struct_name)
        members: list[int] = []
        for field in struct.fields:
            members.append(self._plain_type(field.type))
        result = self._declare(key, self._OP_TYPE_STRUCT, members)
        self._name(result, struct.name)
        return result

    def _layout_type(self, type: IRGpuType) -> int:
        """The type of `type` in memory behind a binding."""
        if type.kind == IRGpuTypeKind.SCALAR:
            width = self._width(type.scalar)
            if width == 8:
                self._require(self._CAPABILITY_STORAGE_BUFFER_8BIT_ACCESS)
            if width == 16:
                self._require(self._CAPABILITY_STORAGE_BUFFER_16BIT_ACCESS)
            if self._is_bool(type.scalar):
                return self._int_type(8, False)
            return self._scalar_type(type.scalar)
        if self._same_representation(type):
            return self._plain_type(type)
        key = "l:" + self._type_key(type)
        if key in self._ids:
            return self._ids[key]
        if type.kind == IRGpuTypeKind.ARRAY:
            element = self._layout_type(self._element(type))
            length = self._constant_u32(type.length)
            result = self._declare(key, self._OP_TYPE_ARRAY, [element, length])
            self._decorate(result, self._DECORATION_ARRAY_STRIDE, [self._size_of(self._element(type))])
            return result
        struct = self._struct(type.struct_name)
        members: list[int] = []
        for field in struct.fields:
            members.append(self._layout_type(field.type))
        result = self._declare(key, self._OP_TYPE_STRUCT, members)
        self._name(result, struct.name)
        index = 0
        for field in struct.fields:
            self._decorate_member(result, index, self._DECORATION_OFFSET, [field.offset])
            self._decorate_matrix_member(result, index, field.type)
            index = index + 1
        return result

    def _decorate_matrix_member(self, struct_id: int, member: int, type: IRGpuType) -> None:
        stride = self._matrix_stride(type)
        if stride != 0:
            self._decorate_member(struct_id, member, self._DECORATION_COL_MAJOR, [])
            self._decorate_member(struct_id, member, self._DECORATION_MATRIX_STRIDE, [stride])

    def _pointer_type(self, storage: int, pointee: int) -> int:
        key = "p:" + str(storage) + ":" + str(pointee)
        if key in self._ids:
            return self._ids[key]
        return self._declare(key, self._OP_TYPE_POINTER, [storage, pointee])

    def _bool_vector_type(self, rows: int) -> int:
        key = "t:boolx" + str(rows)
        if key in self._ids:
            return self._ids[key]
        component = self._bool_type()
        return self._declare(key, self._OP_TYPE_VECTOR, [component, rows])

    def _function_type(self, return_type: int, parameters: list[int]) -> int:
        key = "f:" + str(return_type)
        for parameter in parameters:
            key = key + ":" + str(parameter)
        if key in self._ids:
            return self._ids[key]
        return self._declare(key, self._OP_TYPE_FUNCTION, [return_type, *parameters])

    # ------------------------------------------------------------------
    # Constants
    # ------------------------------------------------------------------

    def _constant_words(self, type_id: int, low: int, high: int, wide: bool) -> int:
        key = "c:" + str(type_id) + ":" + str(low) + ":" + str(high)
        if key in self._ids:
            return self._ids[key]
        result = self._new_id()
        if wide:
            self._instruction(self._globals, self._OP_CONSTANT, [type_id, result, low, high])
        else:
            self._instruction(self._globals, self._OP_CONSTANT, [type_id, result, low])
        self._ids[key] = result
        return result

    def _constant_u32(self, value: int) -> int:
        return self._constant_words(self._int_type(32, False), value & self._MASK32, 0, False)

    def _constant_i32(self, value: int) -> int:
        return self._constant_words(self._int_type(32, True), value & self._MASK32, 0, False)

    def _constant_bool(self, value: bool) -> int:
        key = "c:false"
        opcode = self._OP_CONSTANT_FALSE
        if value:
            key = "c:true"
            opcode = self._OP_CONSTANT_TRUE
        if key in self._ids:
            return self._ids[key]
        type_id = self._bool_type()
        result = self._new_id()
        self._instruction(self._globals, opcode, [type_id, result])
        self._ids[key] = result
        return result

    def _constant_bits(self, scalar: IRGpuScalar | None, bits: int) -> int:
        """A constant of a scalar type from its bit pattern."""
        type_id = self._scalar_type(scalar)
        if self._width(scalar) == 64:
            return self._constant_words(type_id, bits & self._MASK32, (bits >> 32) & self._MASK32, True)
        return self._constant_words(type_id, bits & self._MASK32, 0, False)

    def _constant_small(self, scalar: IRGpuScalar | None, value: int) -> int:
        """The constant 0 or 1 of a numeric scalar type."""
        if scalar == IRGpuScalar.FLOAT:
            return self._constant_bits(scalar, self._float_bits(False, value, 0))
        if scalar == IRGpuScalar.FLOAT16:
            return self._constant_bits(scalar, 0x3C00 * value)
        return self._constant_bits(scalar, value)

    def _constant_splat(self, type: IRGpuType, bits: int) -> int:
        """A constant of a scalar or vector type with every component `bits`."""
        component = self._constant_bits(type.scalar, bits)
        if type.kind != IRGpuTypeKind.VECTOR:
            return component
        type_id = self._plain_type(type)
        key = "cc:" + str(type_id) + ":" + str(component)
        if key in self._ids:
            return self._ids[key]
        result = self._new_id()
        operands: list[int] = [type_id, result]
        for _ in range(type.rows):
            operands.append(component)
        self._instruction(self._globals, self._OP_CONSTANT_COMPOSITE, operands)
        self._ids[key] = result
        return result

    def _constant(self, type: IRGpuType, text: str) -> int:
        """The constant a canonical literal of section 3.2 denotes."""
        if type.kind != IRGpuTypeKind.SCALAR:
            self._fail("constant of non-scalar type " + self._type_key(type))
        if self._is_bool(type.scalar):
            return self._constant_bool(text == "true")
        if type.scalar == IRGpuScalar.FLOAT:
            return self._constant_bits(type.scalar, self._parse_float(text))
        if type.scalar == IRGpuScalar.FLOAT16:
            self._fail("constant of type f16")
        value = self._parse_integer(text)
        width = self._width(type.scalar)
        if width < 64:
            value = value & ((1 << width) - 1)
        return self._constant_bits(type.scalar, value)

    def _parse_integer(self, text: str) -> int:
        """A decimal literal, with an optional sign and suffix, as a 64-bit
        two's complement word."""
        index = 0
        negative = False
        if index < len(text) and text[index] == "-":
            negative = True
            index = index + 1
        value = 0
        while index < len(text) and "0" <= text[index] <= "9":
            value = (value * 10 + (ord(text[index]) - ord("0"))) & self._MASK64
            index = index + 1
        if negative:
            value = ((value ^ self._MASK64) + 1) & self._MASK64
        return value

    def _hex_digit(self, character: str) -> int:
        if "0" <= character <= "9":
            return ord(character) - ord("0")
        if "a" <= character <= "f":
            return ord(character) - ord("a") + 10
        if "A" <= character <= "F":
            return ord(character) - ord("A") + 10
        return -1

    def _parse_float(self, text: str) -> int:
        """The binary32 bits of a C99 hexadecimal float literal, or of
        `inf`, `-inf` or `nan`."""
        if text == "nan":
            return 0x7FC00000
        if text == "inf":
            return 0x7F800000
        if text == "-inf":
            return 0xFF800000
        index = 0
        negative = False
        if index < len(text) and text[index] == "-":
            negative = True
            index = index + 1
        if index + 1 >= len(text) or text[index] != "0" or text[index + 1] not in ("x", "X"):
            self._fail("float literal " + text + " is not hexadecimal")
        index = index + 2
        mantissa = 0
        exponent = 0
        after_point = False
        while index < len(text) and text[index] not in ("p", "P"):
            if text[index] == ".":
                after_point = True
            else:
                digit = self._hex_digit(text[index])
                if digit < 0:
                    self._fail("float literal " + text + " has a bad digit")
                if mantissa < (1 << 56):
                    mantissa = mantissa * 16 + digit
                    if after_point:
                        exponent = exponent - 4
                elif not after_point:
                    exponent = exponent + 4
            index = index + 1
        if index < len(text):
            index = index + 1
            exponent_negative = False
            if index < len(text) and text[index] in ("+", "-"):
                exponent_negative = text[index] == "-"
                index = index + 1
            written = 0
            while index < len(text) and "0" <= text[index] <= "9":
                if written < 100000:
                    written = written * 10 + (ord(text[index]) - ord("0"))
                index = index + 1
            if exponent_negative:
                exponent = exponent - written
            else:
                exponent = exponent + written
        return self._float_bits(negative, mantissa, exponent)

    def _parse_decimal(self, text: str) -> int:
        """The binary32 bits of a decimal number in a built-in spelling. It
        must be exactly representable, which every spelling's is."""
        index = 0
        negative = False
        if index < len(text) and text[index] == "-":
            negative = True
            index = index + 1
        mantissa = 0
        places = 0
        after_point = False
        while index < len(text):
            if text[index] == ".":
                after_point = True
            else:
                mantissa = mantissa * 10 + (ord(text[index]) - ord("0"))
                if after_point:
                    places = places + 1
            index = index + 1
        # mantissa / 10^places is mantissa / 5^places * 2^-places.
        for _ in range(places):
            if mantissa % 5 != 0:
                self._fail("number " + text + " in a built-in spelling is not exact")
            mantissa = mantissa // 5
        return self._float_bits(negative, mantissa, 0 - places)

    def _shift_right_rounding(self, value: int, count: int) -> int:
        """`value >> count`, rounded to nearest with ties to even."""
        if count <= 0:
            return value
        if count >= 64:
            return 0
        quotient = value >> count
        remainder = value & ((1 << count) - 1)
        half = 1 << (count - 1)
        if remainder > half or (remainder == half and (quotient & 1) == 1):
            quotient = quotient + 1
        return quotient

    def _float_bits(self, negative: bool, mantissa: int, exponent: int) -> int:
        """The binary32 bits of `mantissa * 2^exponent`, rounded to nearest
        even. `mantissa` is below 2^60."""
        sign = 0
        if negative:
            sign = 0x80000000
        if mantissa == 0:
            return sign
        top = 0
        while (mantissa >> (top + 1)) != 0:
            top = top + 1
        scale = top + exponent
        if scale > 127:
            return sign | 0x7F800000
        if scale >= -126:
            significand = mantissa
            if top > 23:
                significand = self._shift_right_rounding(mantissa, top - 23)
            else:
                significand = mantissa << (23 - top)
            if significand == (1 << 24):
                significand = significand >> 1
                scale = scale + 1
                if scale > 127:
                    return sign | 0x7F800000
            return sign | ((scale + 127) << 23) | (significand & 0x7FFFFF)
        # Subnormal: the value in units of 2^-149.
        count = -149 - exponent
        if count <= 0:
            return sign | (mantissa << (0 - count))
        return sign | self._shift_right_rounding(mantissa, count)

    # ------------------------------------------------------------------
    # Global declarations
    # ------------------------------------------------------------------

    def _descriptor_set(self) -> int:
        if self._entry.stage == IRGpuStage.PIXEL:
            return 1
        return 0

    def _variable(self, pointee: int, storage: int, name: str) -> int:
        pointer = self._pointer_type(storage, pointee)
        result = self._new_id()
        self._instruction(self._globals, self._OP_VARIABLE, [pointer, result, storage])
        self._interface.append(result)
        self._name(result, name)
        return result

    def _bind(self, variable: int, slot: int) -> None:
        self._decorate(variable, self._DECORATION_DESCRIPTOR_SET, [self._descriptor_set()])
        self._decorate(variable, self._DECORATION_BINDING, [slot])

    def _declare_bindings(self) -> None:
        for resource in self._entry.resources:
            self._resources[resource.slot] = resource
            if resource.kind == IRGpuResourceKind.UNIFORM_BLOCK:
                name = self._entry.uniform_struct
                if resource.element is not None and resource.element.kind == IRGpuTypeKind.STRUCT:
                    name = resource.element.struct_name
                self._declare_uniform_block(name, resource.slot)
            elif resource.kind == IRGpuResourceKind.BUFFER:
                self._declare_buffer(resource)
            elif resource.kind == IRGpuResourceKind.SAMPLER:
                type_id = self._sampler_type()
                variable = self._variable(type_id, self._STORAGE_UNIFORM_CONSTANT, resource.name)
                self._bind(variable, resource.slot)
                self._resource_variables[resource.slot] = variable
            else:
                self._declare_texture(resource)
        if self._uniform_variable == 0 and self._entry.uniform_struct != "":
            self._declare_uniform_block(self._entry.uniform_struct, 0)

    def _declare_uniform_block(self, struct_name: str, slot: int) -> None:
        struct = self._struct(struct_name)
        type_id = self._layout_type(IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=struct_name))
        self._decorate(type_id, self._DECORATION_BLOCK, [])
        for index in range(len(struct.fields)):
            self._decorate_member(type_id, index, self._DECORATION_NON_WRITABLE, [])
        variable = self._variable(type_id, self._STORAGE_STORAGE_BUFFER, "uniforms")
        self._bind(variable, slot)
        self._uniform_variable = variable
        self._uniform_struct = struct_name

    def _declare_buffer(self, resource: IRGpuResource) -> None:
        if resource.element is None:
            self._fail("buffer " + resource.name + " has no element type")
            return
        element = resource.element
        key = "r:" + self._type_key(element)
        array = 0
        if key in self._ids:
            array = self._ids[key]
        else:
            array = self._declare(key, self._OP_TYPE_RUNTIME_ARRAY, [self._layout_type(element)])
            self._decorate(array, self._DECORATION_ARRAY_STRIDE, [self._size_of(element)])
        block = self._new_id()
        self._instruction(self._globals, self._OP_TYPE_STRUCT, [block, array])
        self._decorate(block, self._DECORATION_BLOCK, [])
        self._decorate_member(block, 0, self._DECORATION_OFFSET, [0])
        self._decorate_matrix_member(block, 0, element)
        if resource.access == IRGpuAccess.READ:
            self._decorate_member(block, 0, self._DECORATION_NON_WRITABLE, [])
        variable = self._variable(block, self._STORAGE_STORAGE_BUFFER, resource.name)
        self._bind(variable, resource.slot)
        self._resource_variables[resource.slot] = variable

    def _sampler_type(self) -> int:
        if "t:sampler" in self._ids:
            return self._ids["t:sampler"]
        return self._declare("t:sampler", self._OP_TYPE_SAMPLER, [])

    def _image_format(self, resource: IRGpuResource) -> int:
        """The ImageFormat of a storage texture; Unknown for any other."""
        if resource.kind != IRGpuResourceKind.STORAGE_TEXTURE:
            return 0
        for row in self._IMAGE_FORMATS:
            if row[0] == resource.format:
                return row[1]
        return 0

    def _sample_scalar(self, resource: IRGpuResource) -> IRGpuScalar:
        if resource.sample_type is None:
            return IRGpuScalar.FLOAT
        return resource.sample_type

    def _image_type(self, resource: IRGpuResource) -> int:
        """The OpTypeImage of a texture binding, without its sampler."""
        sampled_type = self._scalar_type(self._sample_scalar(resource))
        dimension = self._DIM_2D
        arrayed = 0
        if resource.dimension == 2:
            arrayed = 1
        if resource.dimension == 3:
            dimension = self._DIM_3D
        sampled = 1
        if resource.kind == IRGpuResourceKind.STORAGE_TEXTURE:
            sampled = 2
        image_format = self._image_format(resource)
        key = "i:" + str(sampled_type) + ":" + str(dimension) + ":" + str(arrayed)
        key = key + ":" + str(sampled) + ":" + str(image_format)
        if key in self._ids:
            return self._ids[key]
        if sampled == 2:
            if image_format == 0:
                self._require(self._CAPABILITY_STORAGE_IMAGE_WRITE_WITHOUT_FORMAT)
            elif image_format not in self._BASE_IMAGE_FORMATS:
                self._require(self._CAPABILITY_STORAGE_IMAGE_EXTENDED_FORMATS)
        operands = [sampled_type, dimension, 0, arrayed, 0, sampled, image_format]
        return self._declare(key, self._OP_TYPE_IMAGE, operands)

    def _sampled_image_type(self, image: int) -> int:
        key = "si:" + str(image)
        if key in self._ids:
            return self._ids[key]
        return self._declare(key, self._OP_TYPE_SAMPLED_IMAGE, [image])

    def _declare_texture(self, resource: IRGpuResource) -> None:
        type_id = self._image_type(resource)
        if resource.kind == IRGpuResourceKind.SAMPLED_TEXTURE:
            type_id = self._sampled_image_type(type_id)
        variable = self._variable(type_id, self._STORAGE_UNIFORM_CONSTANT, resource.name)
        self._bind(variable, resource.slot)
        if resource.kind == IRGpuResourceKind.STORAGE_TEXTURE:
            if resource.access == IRGpuAccess.WRITE:
                self._decorate(variable, self._DECORATION_NON_READABLE, [])
            if resource.access == IRGpuAccess.READ:
                self._decorate(variable, self._DECORATION_NON_WRITABLE, [])
        self._resource_variables[resource.slot] = variable

    def _declare_shared(self) -> None:
        for shared in self._entry.shared:
            type_id = self._plain_type(self._array_of(shared.element, shared.length))
            self._shared_variables.append(self._variable(type_id, self._STORAGE_WORKGROUP, shared.name))

    def _declare_stage_interface(self) -> None:
        for field in self._entry.inputs:
            self._input_variables.append(self._stage_variable(field, self._STORAGE_INPUT))
        for field in self._entry.outputs:
            self._output_variables.append(self._stage_variable(field, self._STORAGE_OUTPUT))

    def _stage_variable(self, field: IRGpuInterfaceField, storage: int) -> int:
        variable = self._variable(self._plain_type(field.type), storage, field.name)
        if field.role == IRGpuInterfaceRole.POSITION:
            built_in = self._BUILT_IN_POSITION
            if storage == self._STORAGE_INPUT:
                built_in = self._BUILT_IN_FRAG_COORD
            self._decorate(variable, self._DECORATION_BUILT_IN, [built_in])
            return variable
        self._decorate(variable, self._DECORATION_LOCATION, [field.location])
        if field.role == IRGpuInterfaceRole.FLAT:
            self._decorate(variable, self._DECORATION_FLAT, [])
        return variable

    def _built_in_variable(self, name: str, type: IRGpuType) -> int:
        """The Input variable of an `input` instruction, declared on first use."""
        if name in self._built_in_variables:
            return self._built_in_variables[name]
        built_in = -1
        if name == "global_id":
            built_in = self._BUILT_IN_GLOBAL_INVOCATION_ID
        elif name == "local_id":
            built_in = self._BUILT_IN_LOCAL_INVOCATION_ID
        elif name == "group_id":
            built_in = self._BUILT_IN_WORKGROUP_ID
        elif name == "vertex_index":
            built_in = self._BUILT_IN_VERTEX_INDEX
        elif name == "instance_index":
            built_in = self._BUILT_IN_INSTANCE_INDEX
        else:
            self._fail("unknown input " + name)
        variable = self._variable(self._plain_type(type), self._STORAGE_INPUT, name)
        self._decorate(variable, self._DECORATION_BUILT_IN, [built_in])
        self._built_in_variables[name] = variable
        return variable

    # ------------------------------------------------------------------
    # Functions
    # ------------------------------------------------------------------

    def _emit_function(self, index: int, is_entry: bool) -> None:
        function = self._module.functions[index]
        self._function = function
        self._is_entry = is_entry
        self._body = []
        self._values = [0] * (function.value_count + 1)
        self._value_types = [None] * (function.value_count + 1)
        self._value_storage = [0] * (function.value_count + 1)
        self._labels = [0] * (function.label_count + 1)
        self._locals = []
        self._parameters = []
        self._terminated = False
        self._region_kinds = []
        self._region_merges = []
        self._region_others = []
        self._region_headers = []
        self._region_reach = []
        return_type = self._void_type()
        parameter_types: list[int] = []
        if not is_entry:
            return_type = self._plain_type(function.return_type)
            for parameter in function.params:
                parameter_types.append(self._plain_type(parameter.type))
        function_type = self._function_type(return_type, parameter_types)
        function_id = self._new_id()
        self._function_ids[index] = function_id
        if is_entry:
            self._entry_function_id = function_id
        self._name(function_id, function.name)
        self._instruction(self._body, self._OP_FUNCTION, [return_type, function_id, 0, function_type])
        for parameter_type in parameter_types:
            parameter_id = self._new_id()
            self._parameters.append(parameter_id)
            self._instruction(self._body, self._OP_FUNCTION_PARAMETER, [parameter_type, parameter_id])
        self._instruction(self._body, self._OP_LABEL, [self._new_id()])
        for local in function.locals:
            pointer = self._pointer_type(self._STORAGE_FUNCTION, self._plain_type(local.type))
            variable = self._new_id()
            self._locals.append(variable)
            self._instruction(self._body, self._OP_VARIABLE, [pointer, variable, self._STORAGE_FUNCTION])
        position = 0
        while position < len(function.instructions):
            self._emit_instruction(position)
            position = position + 1
        if not self._terminated:
            if is_entry or function.return_type.kind == IRGpuTypeKind.VOID:
                self._instruction(self._body, self._OP_RETURN, [])
            else:
                self._instruction(self._body, self._OP_UNREACHABLE, [])
        self._instruction(self._body, self._OP_FUNCTION_END, [])
        self._functions.extend(self._body)

    def _put(self, opcode: int, operands: list[int]) -> None:
        self._instruction(self._body, opcode, operands)

    def _value(self, number: int) -> int:
        if number <= 0 or number >= len(self._values) or self._values[number] == 0:
            self._fail("value %" + str(number) + " is used before it is defined")
        return self._values[number]

    def _type_of(self, number: int) -> IRGpuType:
        if number <= 0 or number >= len(self._value_types):
            self._fail("value %" + str(number) + " is out of range")
        found = self._value_types[number]
        if found is None:
            self._fail("value %" + str(number) + " has no type")
            return IRGpuType()
        return found

    def _define(self, instruction: IRGpuInstruction, result: int, type: IRGpuType, storage: int) -> None:
        """Records the id, the type and, for a reference, the storage class
        of the value `instruction` defines."""
        if instruction.result <= 0 or instruction.result >= len(self._values):
            self._fail("result %" + str(instruction.result) + " is out of range")
        self._values[instruction.result] = result
        self._value_types[instruction.result] = type
        self._value_storage[instruction.result] = storage

    def _result_type(self, instruction: IRGpuInstruction) -> IRGpuType:
        if instruction.type is None:
            self._fail("an instruction has no result type")
            return IRGpuType()
        return instruction.type

    def _typed(self, opcode: int, type_id: int, operands: list[int]) -> int:
        """Puts an instruction with a result type and returns its new id."""
        result = self._new_id()
        self._put(opcode, [type_id, result, *operands])
        return result

    def _exact(self, result: int) -> int:
        """Marks an arithmetic result NoContraction: it is never fused."""
        self._decorate(result, self._DECORATION_NO_CONTRACTION, [])
        return result

    def _label(self, number: int) -> int:
        if number <= 0 or number >= len(self._labels):
            self._fail("label ^" + str(number) + " is out of range")
        if self._labels[number] == 0:
            self._labels[number] = self._new_id()
        return self._labels[number]

    def _begin_block(self, label: int) -> None:
        self._put(self._OP_LABEL, [label])
        self._terminated = False

    def _branch(self, label: int) -> None:
        """Ends the open block with a branch, unless it already ended."""
        if not self._terminated:
            self._put(self._OP_BRANCH, [label])
            self._terminated = True

    # ------------------------------------------------------------------
    # Instructions
    # ------------------------------------------------------------------

    def _emit_instruction(self, position: int) -> None:
        instruction = self._function.instructions[position]
        op = instruction.op
        if op == IRGpuOp.CONST:
            type = self._result_type(instruction)
            self._define(instruction, self._constant(type, instruction.text), type, 0)
        elif op == IRGpuOp.SPECIALIZATION:
            self._define(instruction, self._specializations[instruction.index], self._result_type(instruction), 0)
        elif op == IRGpuOp.PARAM:
            self._emit_param(instruction)
        elif op == IRGpuOp.INPUT:
            type = self._result_type(instruction)
            variable = self._built_in_variable(instruction.text, type)
            self._define(instruction, self._typed(self._OP_LOAD, self._plain_type(type), [variable]), type, 0)
        elif op in (
            IRGpuOp.REF_LOCAL,
            IRGpuOp.REF_UNIFORM,
            IRGpuOp.REF_BUFFER,
            IRGpuOp.REF_SHARED,
            IRGpuOp.REF_FIELD,
            IRGpuOp.REF_INDEX,
            IRGpuOp.REF_COMPONENT,
        ):
            self._emit_reference(instruction)
        elif op == IRGpuOp.LOAD:
            self._emit_load(instruction)
        elif op == IRGpuOp.STORE:
            self._emit_store(instruction)
        elif op in (IRGpuOp.NEG, IRGpuOp.NOT, IRGpuOp.BIT_NOT):
            self._emit_unary(instruction)
        elif op in (IRGpuOp.EQ, IRGpuOp.NE, IRGpuOp.LT, IRGpuOp.LE, IRGpuOp.GT, IRGpuOp.GE):
            self._emit_comparison(instruction)
        elif op == IRGpuOp.MAT_MUL:
            self._emit_matrix_product(instruction)
        elif op == IRGpuOp.SELECT:
            type = self._result_type(instruction)
            operands = self._operand_ids(instruction)
            self._define(instruction, self._typed(self._OP_SELECT, self._plain_type(type), operands), type, 0)
        elif op == IRGpuOp.CONVERT:
            type = self._result_type(instruction)
            source = instruction.operands[0]
            self._define(instruction, self._convert(self._value(source), self._type_of(source), type), type, 0)
        elif op == IRGpuOp.BITCAST:
            type = self._result_type(instruction)
            source = instruction.operands[0]
            result = self._value(source)
            if self._type_key(self._type_of(source)) != self._type_key(type):
                result = self._typed(self._OP_BITCAST, self._plain_type(type), [result])
            self._define(instruction, result, type, 0)
        elif op == IRGpuOp.SPLAT:
            type = self._result_type(instruction)
            component = self._value(instruction.operands[0])
            operands = []
            for _ in range(type.rows):
                operands.append(component)
            result = self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), operands)
            self._define(instruction, result, type, 0)
        elif op == IRGpuOp.CONSTRUCT:
            type = self._result_type(instruction)
            operands = self._operand_ids(instruction)
            result = self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), operands)
            self._define(instruction, result, type, 0)
        elif op == IRGpuOp.EXTRACT:
            type = self._result_type(instruction)
            operands = [self._value(instruction.operands[0]), instruction.index]
            result = self._typed(self._OP_COMPOSITE_EXTRACT, self._plain_type(type), operands)
            self._define(instruction, result, type, 0)
        elif op == IRGpuOp.SWIZZLE:
            type = self._result_type(instruction)
            vector = self._value(instruction.operands[0])
            operands = [vector, vector]
            for letter in instruction.text:
                operands.append(self._swizzle_index(letter))
            result = self._typed(self._OP_VECTOR_SHUFFLE, self._plain_type(type), operands)
            self._define(instruction, result, type, 0)
        elif op == IRGpuOp.CALL:
            self._emit_call(instruction)
        elif op == IRGpuOp.BUILTIN:
            self._emit_builtin(instruction)
        elif op in (
            IRGpuOp.TEXTURE_SIZE,
            IRGpuOp.TEXTURE_LOAD,
            IRGpuOp.TEXTURE_STORE,
            IRGpuOp.TEXTURE_SAMPLE,
            IRGpuOp.TEXTURE_SAMPLE_LEVEL,
        ):
            self._emit_texture(instruction)
        elif op in (IRGpuOp.ATOMIC_LOAD, IRGpuOp.ATOMIC_STORE, IRGpuOp.ATOMIC_UPDATE):
            self._emit_atomic(instruction)
        elif op == IRGpuOp.BARRIER:
            execution = self._constant_u32(self._SCOPE_WORKGROUP)
            semantics = self._constant_u32(self._SEMANTICS_WORKGROUP_BARRIER)
            self._put(self._OP_CONTROL_BARRIER, [execution, execution, semantics])
        elif op in (IRGpuOp.IF, IRGpuOp.ELSE, IRGpuOp.END_IF):
            self._emit_if(instruction)
        elif op in (IRGpuOp.LOOP, IRGpuOp.END_LOOP, IRGpuOp.BREAK, IRGpuOp.CONTINUE):
            self._emit_loop(instruction)
        elif op in (IRGpuOp.SWITCH, IRGpuOp.CASE, IRGpuOp.DEFAULT, IRGpuOp.END_SWITCH, IRGpuOp.SWITCH_BREAK):
            self._emit_switch(instruction, position)
        elif op == IRGpuOp.RETURN:
            self._emit_return(instruction)
        elif op == IRGpuOp.DISCARD:
            self._put(self._OP_KILL, [])
            self._terminated = True
        else:
            self._emit_binary(instruction)

    def _swizzle_index(self, letter: str) -> int:
        if letter == "x":
            return 0
        if letter == "y":
            return 1
        if letter == "z":
            return 2
        if letter == "w":
            return 3
        self._fail("a swizzle names a component that is not x, y, z or w")
        return 0

    def _operand_ids(self, instruction: IRGpuInstruction) -> list[int]:
        operands: list[int] = []
        for operand in instruction.operands:
            operands.append(self._value(operand))
        return operands

    def _stage_input(self, parameter: int, field: int) -> int:
        """The Input variable feeding one field of an entry's parameter."""
        index = 0
        for candidate in self._entry.inputs:
            matches = candidate.field_index == field
            if candidate.role == IRGpuInterfaceRole.ATTRIBUTE and candidate.buffer != parameter:
                matches = False
            if matches:
                return self._input_variables[index]
            index = index + 1
        self._fail("parameter " + str(parameter) + " field " + str(field) + " has no stage input")
        return 0

    def _emit_param(self, instruction: IRGpuInstruction) -> None:
        number = instruction.index
        if number < 0 or number >= len(self._function.params):
            self._fail("param #" + str(number) + " is out of range")
        type = self._function.params[number].type
        if not self._is_entry:
            self._define(instruction, self._parameters[number], type, 0)
            return
        # A stage input struct is assembled from its Input variables.
        struct = self._struct(type.struct_name)
        members: list[int] = []
        index = 0
        for field in struct.fields:
            variable = self._stage_input(number, index)
            members.append(self._typed(self._OP_LOAD, self._plain_type(field.type), [variable]))
            index = index + 1
        result = self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), members)
        self._define(instruction, result, type, 0)

    def _emit_reference(self, instruction: IRGpuInstruction) -> None:
        op = instruction.op
        if op == IRGpuOp.REF_LOCAL:
            if instruction.index < 0 or instruction.index >= len(self._locals):
                self._fail("ref.local #" + str(instruction.index) + " is out of range")
            type = self._function.locals[instruction.index].type
            self._define(instruction, self._locals[instruction.index], type, self._STORAGE_FUNCTION)
            return
        if op == IRGpuOp.REF_UNIFORM:
            if self._uniform_variable == 0:
                self._fail("ref.uniform in an entry without a uniform block")
            type = self._struct(self._uniform_struct).fields[instruction.index].type
            chain = [self._uniform_variable, self._constant_i32(instruction.index)]
            self._define_chain(instruction, type, self._STORAGE_STORAGE_BUFFER, chain)
            return
        if op == IRGpuOp.REF_BUFFER:
            resource = self._resource(instruction.index)
            if resource.element is None:
                self._fail("buffer " + resource.name + " has no element type")
                return
            chain = [self._resource_variables[instruction.index], self._constant_i32(0)]
            chain.append(self._value(instruction.operands[0]))
            self._define_chain(instruction, resource.element, self._STORAGE_STORAGE_BUFFER, chain)
            return
        if op == IRGpuOp.REF_SHARED:
            if instruction.index < 0 or instruction.index >= len(self._shared_variables):
                self._fail("ref.shared #" + str(instruction.index) + " is out of range")
            type = self._entry.shared[instruction.index].element
            chain = [self._shared_variables[instruction.index], self._value(instruction.operands[0])]
            self._define_chain(instruction, type, self._STORAGE_WORKGROUP, chain)
            return
        base = instruction.operands[0]
        base_type = self._type_of(base)
        storage = self._value_storage[base]
        if storage == 0:
            self._fail("a reference step starts from a value that is not a reference")
        if op == IRGpuOp.REF_FIELD:
            type = self._struct(base_type.struct_name).fields[instruction.index].type
            chain = [self._value(base), self._constant_i32(instruction.index)]
            self._define_chain(instruction, type, storage, chain)
            return
        if op == IRGpuOp.REF_INDEX:
            chain = [self._value(base), self._value(instruction.operands[1])]
            self._define_chain(instruction, self._element(base_type), storage, chain)
            return
        chain = [self._value(base), self._constant_i32(instruction.index)]
        self._define_chain(instruction, self._element(base_type), storage, chain)

    def _resource(self, slot: int) -> IRGpuResource:
        if slot not in self._resources or slot not in self._resource_variables:
            self._fail("slot " + str(slot) + " has no binding")
        return self._resources[slot]

    def _stored_type(self, type: IRGpuType, storage: int) -> int:
        """The type a reference of `storage` class points at."""
        if storage == self._STORAGE_STORAGE_BUFFER:
            return self._layout_type(type)
        return self._plain_type(type)

    def _define_chain(self, instruction: IRGpuInstruction, type: IRGpuType, storage: int, chain: list[int]) -> None:
        pointer = self._pointer_type(storage, self._stored_type(type, storage))
        self._define(instruction, self._typed(self._OP_ACCESS_CHAIN, pointer, chain), type, storage)

    def _emit_load(self, instruction: IRGpuInstruction) -> None:
        reference = instruction.operands[0]
        type = self._type_of(reference)
        storage = self._value_storage[reference]
        if storage == 0:
            self._fail("load of a value that is not a reference")
        loaded = self._typed(self._OP_LOAD, self._stored_type(type, storage), [self._value(reference)])
        if storage == self._STORAGE_STORAGE_BUFFER:
            loaded = self._from_layout(type, loaded)
        self._define(instruction, loaded, type, 0)

    def _emit_store(self, instruction: IRGpuInstruction) -> None:
        reference = instruction.operands[0]
        type = self._type_of(reference)
        storage = self._value_storage[reference]
        if storage == 0:
            self._fail("store to a value that is not a reference")
        value = self._value(instruction.operands[1])
        if storage == self._STORAGE_STORAGE_BUFFER:
            value = self._to_layout(type, value)
        self._put(self._OP_STORE, [self._value(reference), value])

    def _from_layout(self, type: IRGpuType, value: int) -> int:
        """A value loaded with its layout type, as its plain type."""
        if self._same_representation(type):
            return value
        if type.kind == IRGpuTypeKind.SCALAR:
            zero = self._constant_bits(IRGpuScalar.UINT8, 0)
            return self._typed(self._OP_I_NOT_EQUAL, self._bool_type(), [value, zero])
        if not self._contains_bool(type):
            return self._typed(self._OP_COPY_LOGICAL, self._plain_type(type), [value])
        members: list[int] = []
        if type.kind == IRGpuTypeKind.ARRAY:
            element = self._element(type)
            for index in range(type.length):
                member = self._typed(self._OP_COMPOSITE_EXTRACT, self._layout_type(element), [value, index])
                members.append(self._from_layout(element, member))
        else:
            index = 0
            for field in self._struct(type.struct_name).fields:
                member = self._typed(self._OP_COMPOSITE_EXTRACT, self._layout_type(field.type), [value, index])
                members.append(self._from_layout(field.type, member))
                index = index + 1
        return self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), members)

    def _to_layout(self, type: IRGpuType, value: int) -> int:
        """A plain value as its layout type, ready to store."""
        if self._same_representation(type):
            return value
        if type.kind == IRGpuTypeKind.SCALAR:
            one = self._constant_bits(IRGpuScalar.UINT8, 1)
            zero = self._constant_bits(IRGpuScalar.UINT8, 0)
            return self._typed(self._OP_SELECT, self._int_type(8, False), [value, one, zero])
        if not self._contains_bool(type):
            return self._typed(self._OP_COPY_LOGICAL, self._layout_type(type), [value])
        members: list[int] = []
        if type.kind == IRGpuTypeKind.ARRAY:
            element = self._element(type)
            for index in range(type.length):
                member = self._typed(self._OP_COMPOSITE_EXTRACT, self._plain_type(element), [value, index])
                members.append(self._to_layout(element, member))
        else:
            index = 0
            for field in self._struct(type.struct_name).fields:
                member = self._typed(self._OP_COMPOSITE_EXTRACT, self._plain_type(field.type), [value, index])
                members.append(self._to_layout(field.type, member))
                index = index + 1
        return self._typed(self._OP_COMPOSITE_CONSTRUCT, self._layout_type(type), members)

    def _columnwise(self, opcode: int, type: IRGpuType, left: int, right: int) -> int:
        """A component-wise operator on a matrix: one instruction a column.
        `right` is 0 for a unary operator."""
        column_type = self._plain_type(self._element(type))
        columns: list[int] = []
        for index in range(type.columns):
            operands = [self._typed(self._OP_COMPOSITE_EXTRACT, column_type, [left, index])]
            if right != 0:
                operands.append(self._typed(self._OP_COMPOSITE_EXTRACT, column_type, [right, index]))
            columns.append(self._exact(self._typed(opcode, column_type, operands)))
        return self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), columns)

    def _emit_unary(self, instruction: IRGpuInstruction) -> None:
        type = self._result_type(instruction)
        operand = self._value(instruction.operands[0])
        type_id = self._plain_type(type)
        result = 0
        if instruction.op == IRGpuOp.NOT:
            result = self._typed(self._OP_LOGICAL_NOT, type_id, [operand])
        elif instruction.op == IRGpuOp.BIT_NOT:
            result = self._typed(self._OP_NOT, type_id, [operand])
        elif type.kind == IRGpuTypeKind.MATRIX:
            result = self._columnwise(self._OP_F_NEGATE, type, operand, 0)
        elif self._is_float(type.scalar):
            result = self._exact(self._typed(self._OP_F_NEGATE, type_id, [operand]))
        else:
            result = self._typed(self._OP_S_NEGATE, type_id, [operand])
        self._define(instruction, result, type, 0)

    def _binary_opcode(self, op: IRGpuOp, scalar: IRGpuScalar | None) -> int:
        if op == IRGpuOp.LOGICAL_AND:
            return self._OP_LOGICAL_AND
        if op == IRGpuOp.LOGICAL_OR:
            return self._OP_LOGICAL_OR
        if self._is_float(scalar):
            if op == IRGpuOp.ADD:
                return self._OP_F_ADD
            if op == IRGpuOp.SUB:
                return self._OP_F_SUB
            if op == IRGpuOp.MUL:
                return self._OP_F_MUL
            if op == IRGpuOp.DIV:
                return self._OP_F_DIV
            if op == IRGpuOp.REM:
                return self._OP_F_REM
            self._fail("an operator is not defined for a floating-point type")
        signed = self._is_signed(scalar)
        if op == IRGpuOp.ADD:
            return self._OP_I_ADD
        if op == IRGpuOp.SUB:
            return self._OP_I_SUB
        if op == IRGpuOp.MUL:
            return self._OP_I_MUL
        if op == IRGpuOp.DIV:
            if signed:
                return self._OP_S_DIV
            return self._OP_U_DIV
        if op == IRGpuOp.REM:
            if signed:
                return self._OP_S_REM
            return self._OP_U_MOD
        if op == IRGpuOp.BIT_AND:
            return self._OP_BITWISE_AND
        if op == IRGpuOp.BIT_OR:
            return self._OP_BITWISE_OR
        if op == IRGpuOp.BIT_XOR:
            return self._OP_BITWISE_XOR
        if op == IRGpuOp.SHL:
            return self._OP_SHIFT_LEFT_LOGICAL
        if op == IRGpuOp.SHR:
            if signed:
                return self._OP_SHIFT_RIGHT_ARITHMETIC
            return self._OP_SHIFT_RIGHT_LOGICAL
        self._fail("an instruction is not an operator")
        return 0

    def _emit_binary(self, instruction: IRGpuInstruction) -> None:
        type = self._result_type(instruction)
        opcode = self._binary_opcode(instruction.op, type.scalar)
        left = self._value(instruction.operands[0])
        right = self._value(instruction.operands[1])
        result = 0
        if type.kind == IRGpuTypeKind.MATRIX:
            result = self._columnwise(opcode, type, left, right)
        else:
            result = self._typed(opcode, self._plain_type(type), [left, right])
            if self._is_float(type.scalar):
                self._exact(result)
        self._define(instruction, result, type, 0)

    def _comparison_opcode(self, op: IRGpuOp, scalar: IRGpuScalar | None) -> int:
        if self._is_bool(scalar):
            if op == IRGpuOp.EQ:
                return self._OP_LOGICAL_EQUAL
            if op == IRGpuOp.NE:
                return self._OP_LOGICAL_NOT_EQUAL
            self._fail("ordering comparison of bool")
        if self._is_float(scalar):
            if op == IRGpuOp.EQ:
                return self._OP_F_ORD_EQUAL
            if op == IRGpuOp.NE:
                return self._OP_F_UNORD_NOT_EQUAL
            if op == IRGpuOp.LT:
                return self._OP_F_ORD_LESS_THAN
            if op == IRGpuOp.LE:
                return self._OP_F_ORD_LESS_THAN_EQUAL
            if op == IRGpuOp.GT:
                return self._OP_F_ORD_GREATER_THAN
            return self._OP_F_ORD_GREATER_THAN_EQUAL
        signed = self._is_signed(scalar)
        if op == IRGpuOp.EQ:
            return self._OP_I_EQUAL
        if op == IRGpuOp.NE:
            return self._OP_I_NOT_EQUAL
        if op == IRGpuOp.LT:
            if signed:
                return self._OP_S_LESS_THAN
            return self._OP_U_LESS_THAN
        if op == IRGpuOp.LE:
            if signed:
                return self._OP_S_LESS_THAN_EQUAL
            return self._OP_U_LESS_THAN_EQUAL
        if op == IRGpuOp.GT:
            if signed:
                return self._OP_S_GREATER_THAN
            return self._OP_U_GREATER_THAN
        if signed:
            return self._OP_S_GREATER_THAN_EQUAL
        return self._OP_U_GREATER_THAN_EQUAL

    def _emit_comparison(self, instruction: IRGpuInstruction) -> None:
        type = self._result_type(instruction)
        operand_type = self._type_of(instruction.operands[0])
        opcode = self._comparison_opcode(instruction.op, operand_type.scalar)
        operands = self._operand_ids(instruction)
        result = 0
        if operand_type.kind == IRGpuTypeKind.VECTOR:
            # Vectors compare as wholes: equal when all components are,
            # different when any is.
            each = self._typed(opcode, self._bool_vector_type(operand_type.rows), operands)
            if instruction.op == IRGpuOp.EQ:
                result = self._typed(self._OP_ALL, self._bool_type(), [each])
            elif instruction.op == IRGpuOp.NE:
                result = self._typed(self._OP_ANY, self._bool_type(), [each])
            else:
                self._fail("ordering comparison of vectors")
        else:
            result = self._typed(opcode, self._bool_type(), operands)
        self._define(instruction, result, type, 0)

    def _emit_matrix_product(self, instruction: IRGpuInstruction) -> None:
        type = self._result_type(instruction)
        left_type = self._type_of(instruction.operands[0])
        right_type = self._type_of(instruction.operands[1])
        left = self._value(instruction.operands[0])
        right = self._value(instruction.operands[1])
        type_id = self._plain_type(type)
        result = 0
        left_matrix = left_type.kind == IRGpuTypeKind.MATRIX
        right_matrix = right_type.kind == IRGpuTypeKind.MATRIX
        if left_matrix and right_matrix:
            result = self._typed(self._OP_MATRIX_TIMES_MATRIX, type_id, [left, right])
        elif left_matrix and right_type.kind == IRGpuTypeKind.VECTOR:
            result = self._typed(self._OP_MATRIX_TIMES_VECTOR, type_id, [left, right])
        elif left_type.kind == IRGpuTypeKind.VECTOR and right_matrix:
            result = self._typed(self._OP_VECTOR_TIMES_MATRIX, type_id, [left, right])
        elif left_matrix:
            result = self._typed(self._OP_MATRIX_TIMES_SCALAR, type_id, [left, right])
        elif right_matrix:
            result = self._typed(self._OP_MATRIX_TIMES_SCALAR, type_id, [right, left])
        else:
            self._fail("matmul without a matrix operand")
        self._define(instruction, self._exact(result), type, 0)

    def _convert(self, value: int, source: IRGpuType, target: IRGpuType) -> int:
        """`value` of type `source` converted to `target`, as a C cast."""
        if self._type_key(source) == self._type_key(target):
            return value
        target_id = self._plain_type(target)
        from_scalar = source.scalar
        to_scalar = target.scalar
        if from_scalar == IRGpuScalar.BFLOAT16 and to_scalar == IRGpuScalar.FLOAT:
            return self._bfloat16_steps(self._BFLOAT16_TO_FLOAT, value)
        if from_scalar == IRGpuScalar.FLOAT and to_scalar == IRGpuScalar.BFLOAT16:
            narrow = self._bfloat16_steps(self._BFLOAT16_FROM_FLOAT, value)
            return self._typed(self._OP_U_CONVERT, target_id, [narrow])
        if from_scalar == IRGpuScalar.BFLOAT16 or to_scalar == IRGpuScalar.BFLOAT16:
            self._fail("BFloat16 converts only to and from float")
        if self._is_bool(from_scalar):
            one = self._constant_small(to_scalar, 1)
            zero = self._constant_small(to_scalar, 0)
            return self._typed(self._OP_SELECT, target_id, [value, one, zero])
        if self._is_bool(to_scalar):
            zero = self._constant_small(from_scalar, 0)
            if self._is_float(from_scalar):
                return self._typed(self._OP_F_UNORD_NOT_EQUAL, target_id, [value, zero])
            return self._typed(self._OP_I_NOT_EQUAL, target_id, [value, zero])
        if self._is_float(from_scalar):
            if self._is_float(to_scalar):
                return self._typed(self._OP_F_CONVERT, target_id, [value])
            if self._is_signed(to_scalar):
                return self._typed(self._OP_CONVERT_F_TO_S, target_id, [value])
            return self._typed(self._OP_CONVERT_F_TO_U, target_id, [value])
        if self._is_float(to_scalar):
            if self._is_signed(from_scalar):
                return self._typed(self._OP_CONVERT_S_TO_F, target_id, [value])
            return self._typed(self._OP_CONVERT_U_TO_F, target_id, [value])
        if self._width(from_scalar) == self._width(to_scalar):
            return self._typed(self._OP_BITCAST, target_id, [value])
        if self._is_signed(from_scalar):
            return self._typed(self._OP_S_CONVERT, target_id, [value])
        if not self._is_signed(to_scalar):
            return self._typed(self._OP_U_CONVERT, target_id, [value])
        # Zero extension yields an unsigned word; the signed type is a bitcast.
        unsigned = IRGpuScalar.UINT
        if self._width(to_scalar) == 64:
            unsigned = IRGpuScalar.UINT64
        widened = self._typed(self._OP_U_CONVERT, self._plain_type(self._with_scalar(target, unsigned)), [value])
        return self._typed(self._OP_BITCAST, target_id, [widened])

    def _bfloat16_steps(self, steps: tuple[str, ...], value: int) -> int:
        """Runs one BFloat16 conversion of gpu.toml and returns its result."""
        word = self._int_type(32, False)
        names: list[str] = ["value"]
        ids: list[int] = [value]
        for step in steps:
            parts = step.split(" ")
            operation = parts[2]
            operands: list[int] = []
            for part in parts[3:]:
                if "0" <= part[0] <= "9":
                    operands.append(self._constant_u32(self._parse_integer(part)))
                else:
                    operands.append(ids[names.index(part)])
            result = 0
            if operation == "zero_extend":
                result = self._typed(self._OP_U_CONVERT, word, operands)
            elif operation == "shift_left":
                result = self._typed(self._OP_SHIFT_LEFT_LOGICAL, word, operands)
            elif operation == "shift_right":
                result = self._typed(self._OP_SHIFT_RIGHT_LOGICAL, word, operands)
            elif operation == "bitcast_float":
                result = self._typed(self._OP_BITCAST, self._float_type(32), operands)
            elif operation == "bitcast_uint":
                result = self._typed(self._OP_BITCAST, word, operands)
            elif operation == "and":
                result = self._typed(self._OP_BITWISE_AND, word, operands)
            elif operation == "or":
                result = self._typed(self._OP_BITWISE_OR, word, operands)
            elif operation == "add":
                result = self._typed(self._OP_I_ADD, word, operands)
            elif operation == "is_nan":
                result = self._typed(self._OP_IS_NAN, self._bool_type(), operands)
            elif operation == "select":
                result = self._typed(self._OP_SELECT, word, operands)
            else:
                self._fail("unknown BFloat16 step " + operation)
            names.append(parts[0])
            ids.append(result)
        return ids[len(ids) - 1]

    def _emit_call(self, instruction: IRGpuInstruction) -> None:
        if instruction.index not in self._function_ids:
            self._fail("call of function " + str(instruction.index) + " before it is emitted")
        callee = self._module.functions[instruction.index]
        operands = [self._function_ids[instruction.index], *self._operand_ids(instruction)]
        result = self._typed(self._OP_FUNCTION_CALL, self._plain_type(callee.return_type), operands)
        if instruction.result != 0:
            self._define(instruction, result, callee.return_type, 0)

    # ------------------------------------------------------------------
    # Built-in functions
    # ------------------------------------------------------------------

    def _operand_class(self, type: IRGpuType) -> str:
        """The operand class of gpu.toml that selects a built-in's spelling."""
        if type.kind == IRGpuTypeKind.MATRIX:
            return "m"
        letter = "u"
        if self._is_float(type.scalar):
            letter = "f"
        elif self._is_signed(type.scalar):
            letter = "i"
        if type.kind == IRGpuTypeKind.VECTOR:
            return letter + "v"
        return letter

    def _builtin_spelling(self, name: str, operand_class: str) -> str:
        fallback = ""
        for row in self._BUILTIN_SPELLINGS:
            if row[0] == name:
                if row[1] == operand_class:
                    return row[2]
                if row[1] == "default":
                    fallback = row[2]
        return fallback

    def _emit_builtin(self, instruction: IRGpuInstruction) -> None:
        type = self._result_type(instruction)
        operands = self._operand_ids(instruction)
        operand_class = "f"
        if len(instruction.operands) > 0:
            operand_class = self._operand_class(self._type_of(instruction.operands[0]))
        spelling = self._builtin_spelling(instruction.text, operand_class)
        if spelling == "":
            self._fail("built-in " + instruction.text + " has no SPIR-V spelling")
        self._template = spelling
        self._cursor = 0
        result = self._template_node(type, operands)
        if instruction.result != 0:
            self._define(instruction, result, type, 0)

    def _template_node(self, type: IRGpuType, arguments: list[int]) -> int:
        """Reads one node of the spelling at the cursor and emits it. Every
        node has the result type of the whole call."""
        text = self._template
        while self._cursor < len(text) and text[self._cursor] == " ":
            self._cursor = self._cursor + 1
        if self._cursor >= len(text):
            self._fail("built-in spelling " + text + " ends early")
        first = text[self._cursor]
        if first == "$":
            number = ord(text[self._cursor + 1]) - ord("0")
            self._cursor = self._cursor + 2
            if number < 0 or number >= len(arguments):
                self._fail("built-in spelling " + text + " names a missing argument")
            return arguments[number]
        start = self._cursor
        if "0" <= first <= "9" or first == "-":
            while self._cursor < len(text) and text[self._cursor] not in (",", ")", " "):
                self._cursor = self._cursor + 1
            return self._constant_splat(type, self._parse_decimal(text[start : self._cursor]))
        while self._cursor < len(text) and text[self._cursor] not in ("(", ",", ")", " "):
            self._cursor = self._cursor + 1
        name = text[start : self._cursor]
        operands: list[int] = []
        if self._cursor < len(text) and text[self._cursor] == "(":
            self._cursor = self._cursor + 1
            while True:
                operands.append(self._template_node(type, arguments))
                while self._cursor < len(text) and text[self._cursor] == " ":
                    self._cursor = self._cursor + 1
                if self._cursor >= len(text):
                    self._fail("built-in spelling " + text + " is not closed")
                closing = text[self._cursor]
                self._cursor = self._cursor + 1
                if closing == ")":
                    break
        else:
            for argument in arguments:
                operands.append(argument)
        return self._template_apply(name, type, operands)

    def _template_apply(self, name: str, type: IRGpuType, operands: list[int]) -> int:
        type_id = self._plain_type(type)
        if name.startswith("GLSL."):
            short = name[5:]
            for extended in self._GLSL_INSTRUCTIONS:
                if extended[0] == short:
                    return self._typed(self._OP_EXT_INST, type_id, [self._glsl, extended[1], *operands])
            self._fail("unknown GLSL.std.450 instruction " + short)
        for core in self._CORE_INSTRUCTIONS:
            if core[0] == name:
                result = self._typed(core[1], type_id, operands)
                if core[1] in (self._OP_F_ADD, self._OP_F_SUB, self._OP_F_MUL, self._OP_F_DIV, self._OP_DOT):
                    self._exact(result)
                return result
        self._fail("unknown instruction " + name + " in a built-in spelling")
        return 0

    # ------------------------------------------------------------------
    # Textures and atomics
    # ------------------------------------------------------------------

    def _load_binding(self, resource: IRGpuResource) -> int:
        """Loads a texture or sampler binding's handle."""
        type_id = 0
        if resource.kind == IRGpuResourceKind.SAMPLER:
            type_id = self._sampler_type()
        else:
            type_id = self._image_type(resource)
            if resource.kind == IRGpuResourceKind.SAMPLED_TEXTURE:
                type_id = self._sampled_image_type(type_id)
        return self._typed(self._OP_LOAD, type_id, [self._resource_variables[resource.slot]])

    def _image_of(self, resource: IRGpuResource) -> int:
        """The image of a texture binding, without its sampler."""
        loaded = self._load_binding(resource)
        if resource.kind == IRGpuResourceKind.SAMPLED_TEXTURE:
            return self._typed(self._OP_IMAGE, self._image_type(resource), [loaded])
        return loaded

    def _coordinate(self, instruction: IRGpuInstruction, first: int, count: int) -> int:
        """`count` integer operands from `first`, as one texel coordinate."""
        components: list[int] = []
        for index in range(count):
            components.append(self._value(instruction.operands[first + index]))
        type = self._vector_of(IRGpuScalar.INT, count)
        return self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), components)

    def _sample_coordinate(self, instruction: IRGpuInstruction, resource: IRGpuResource) -> int:
        """The normalized coordinate of a sample: uv, with the layer of an
        array texture appended as a float."""
        uv = self._value(instruction.operands[0])
        if resource.dimension != 2:
            return uv
        float_type = self._float_type(32)
        layer_number = instruction.operands[1]
        layer = self._convert(
            self._value(layer_number), self._type_of(layer_number), self._scalar_of(IRGpuScalar.FLOAT)
        )
        x = self._typed(self._OP_COMPOSITE_EXTRACT, float_type, [uv, 0])
        y = self._typed(self._OP_COMPOSITE_EXTRACT, float_type, [uv, 1])
        type = self._vector_of(IRGpuScalar.FLOAT, 3)
        return self._typed(self._OP_COMPOSITE_CONSTRUCT, self._plain_type(type), [x, y, layer])

    def _sampled_image(self, instruction: IRGpuInstruction, resource: IRGpuResource) -> int:
        """The texture and sampler pair a sample reads through."""
        if resource.kind == IRGpuResourceKind.SAMPLED_TEXTURE:
            return self._load_binding(resource)
        image = self._load_binding(resource)
        sampler = self._load_binding(self._resource(self._parse_integer(instruction.text)))
        return self._typed(
            self._OP_SAMPLED_IMAGE, self._sampled_image_type(self._image_type(resource)), [image, sampler]
        )

    def _emit_texture(self, instruction: IRGpuInstruction) -> None:
        resource = self._resource(instruction.index)
        op = instruction.op
        if op == IRGpuOp.TEXTURE_STORE:
            image = self._image_of(resource)
            coordinate = self._coordinate(instruction, 0, 2)
            texel_number = instruction.operands[2]
            texel_type = self._type_of(texel_number)
            target = self._with_scalar(texel_type, self._sample_scalar(resource))
            texel = self._convert(self._value(texel_number), texel_type, target)
            self._put(self._OP_IMAGE_WRITE, [image, coordinate, texel])
            return
        type = self._result_type(instruction)
        type_id = self._plain_type(type)
        result = 0
        if op == IRGpuOp.TEXTURE_SIZE:
            self._require(self._CAPABILITY_IMAGE_QUERY)
            image = self._image_of(resource)
            if resource.kind == IRGpuResourceKind.STORAGE_TEXTURE:
                result = self._typed(self._OP_IMAGE_QUERY_SIZE, type_id, [image])
            else:
                result = self._typed(self._OP_IMAGE_QUERY_SIZE_LOD, type_id, [image, self._constant_i32(0)])
        elif op == IRGpuOp.TEXTURE_LOAD:
            image = self._image_of(resource)
            coordinate = self._coordinate(instruction, 0, len(instruction.operands))
            if resource.kind == IRGpuResourceKind.STORAGE_TEXTURE:
                result = self._typed(self._OP_IMAGE_READ, type_id, [image, coordinate])
            else:
                operands = [image, coordinate, self._IMAGE_OPERAND_LOD, self._constant_i32(0)]
                result = self._typed(self._OP_IMAGE_FETCH, type_id, operands)
        elif op == IRGpuOp.TEXTURE_SAMPLE:
            sampled = self._sampled_image(instruction, resource)
            coordinate = self._sample_coordinate(instruction, resource)
            result = self._typed(self._OP_IMAGE_SAMPLE_IMPLICIT_LOD, type_id, [sampled, coordinate])
        else:
            sampled = self._sampled_image(instruction, resource)
            coordinate = self._sample_coordinate(instruction, resource)
            level = self._value(instruction.operands[len(instruction.operands) - 1])
            operands = [sampled, coordinate, self._IMAGE_OPERAND_LOD, level]
            result = self._typed(self._OP_IMAGE_SAMPLE_EXPLICIT_LOD, type_id, operands)
        self._define(instruction, result, type, 0)

    def _atomic_opcode(self, name: str, signed: bool) -> int:
        if name == "add":
            return self._OP_ATOMIC_I_ADD
        if name == "sub":
            return self._OP_ATOMIC_I_SUB
        if name == "and":
            return self._OP_ATOMIC_AND
        if name == "or":
            return self._OP_ATOMIC_OR
        if name == "xor":
            return self._OP_ATOMIC_XOR
        if name == "exchange":
            return self._OP_ATOMIC_EXCHANGE
        if name == "min":
            if signed:
                return self._OP_ATOMIC_S_MIN
            return self._OP_ATOMIC_U_MIN
        if name == "max":
            if signed:
                return self._OP_ATOMIC_S_MAX
            return self._OP_ATOMIC_U_MAX
        self._fail("unknown atomic update " + name)
        return 0

    def _emit_atomic(self, instruction: IRGpuInstruction) -> None:
        reference = instruction.operands[0]
        if self._value_storage[reference] == 0:
            self._fail("an atomic operation on a value that is not a reference")
        pointer = self._value(reference)
        element = self._type_of(reference)
        scope = self._constant_u32(self._SCOPE_DEVICE)
        semantics = self._constant_u32(self._SEMANTICS_NONE)
        if instruction.op == IRGpuOp.ATOMIC_STORE:
            self._put(self._OP_ATOMIC_STORE, [pointer, scope, semantics, self._value(instruction.operands[1])])
            return
        type = self._result_type(instruction)
        type_id = self._plain_type(type)
        result = 0
        if instruction.op == IRGpuOp.ATOMIC_LOAD:
            result = self._typed(self._OP_ATOMIC_LOAD, type_id, [pointer, scope, semantics])
        else:
            opcode = self._atomic_opcode(instruction.text, self._is_signed(element.scalar))
            operands = [pointer, scope, semantics, self._value(instruction.operands[1])]
            result = self._typed(opcode, type_id, operands)
        self._define(instruction, result, type, 0)

    # ------------------------------------------------------------------
    # Structured control flow
    # ------------------------------------------------------------------

    def _open_region(self, kind: int, merge: int, other: int, header: int, reach: int) -> None:
        """Opens a region. `other` is an if's else label or a loop's
        continue label; `header` is a loop's header label."""
        self._region_kinds.append(kind)
        self._region_merges.append(merge)
        self._region_others.append(other)
        self._region_headers.append(header)
        self._region_reach.append(reach)

    def _close_region(self, kind: int) -> None:
        """Ends the innermost region at its merge block. A merge block that
        control cannot reach holds OpUnreachable."""
        top = len(self._region_kinds) - 1
        if top < 0 or self._region_kinds[top] != kind:
            self._fail("a region closer has no matching opener")
        merge = self._region_merges[top]
        reach = self._region_reach[top]
        self._region_kinds.pop()
        self._region_merges.pop()
        self._region_others.pop()
        self._region_headers.pop()
        self._region_reach.pop()
        self._begin_block(merge)
        if reach == 0:
            self._put(self._OP_UNREACHABLE, [])
            self._terminated = True

    def _innermost(self, kind: int) -> int:
        index = len(self._region_kinds) - 1
        while index >= 0:
            if self._region_kinds[index] == kind:
                return index
            index = index - 1
        self._fail("a branch has no enclosing region")
        return 0

    def _emit_if(self, instruction: IRGpuInstruction) -> None:
        if instruction.op == IRGpuOp.IF:
            then_label = self._label(instruction.labels[0])
            else_label = self._label(instruction.labels[1])
            merge = self._label(instruction.labels[2])
            condition = self._value(instruction.operands[0])
            self._put(self._OP_SELECTION_MERGE, [merge, 0])
            self._put(self._OP_BRANCH_CONDITIONAL, [condition, then_label, else_label])
            self._open_region(self._REGION_IF, merge, else_label, 0, instruction.index)
            self._begin_block(then_label)
            return
        top = len(self._region_kinds) - 1
        if top < 0 or self._region_kinds[top] != self._REGION_IF:
            self._fail("else or endif outside an if region")
        self._branch(self._region_merges[top])
        if instruction.op == IRGpuOp.ELSE:
            self._begin_block(self._region_others[top])
            return
        self._close_region(self._REGION_IF)

    def _emit_loop(self, instruction: IRGpuInstruction) -> None:
        if instruction.op == IRGpuOp.LOOP:
            header = self._label(instruction.labels[0])
            body = self._label(instruction.labels[1])
            continue_label = self._label(instruction.labels[2])
            merge = self._label(instruction.labels[3])
            self._branch(header)
            self._begin_block(header)
            self._put(self._OP_LOOP_MERGE, [merge, continue_label, 0])
            self._put(self._OP_BRANCH, [body])
            self._open_region(self._REGION_LOOP, merge, continue_label, header, instruction.index)
            self._begin_block(body)
            return
        top = self._innermost(self._REGION_LOOP)
        if instruction.op == IRGpuOp.BREAK:
            self._branch(self._region_merges[top])
            return
        if instruction.op == IRGpuOp.CONTINUE:
            self._branch(self._region_others[top])
            return
        # endloop: the continue block is empty and jumps back to the header.
        self._branch(self._region_others[top])
        self._begin_block(self._region_others[top])
        self._branch(self._region_headers[top])
        self._close_region(self._REGION_LOOP)

    def _emit_switch(self, instruction: IRGpuInstruction, position: int) -> None:
        if instruction.op == IRGpuOp.SWITCH:
            merge = self._label(instruction.labels[0])
            selector = self._value(instruction.operands[0])
            targets = self._switch_targets(position)
            self._put(self._OP_SELECTION_MERGE, [merge, 0])
            self._put(self._OP_SWITCH, [selector, *targets])
            self._terminated = True
            self._open_region(self._REGION_SWITCH, merge, 0, 0, instruction.index)
            return
        top = self._innermost(self._REGION_SWITCH)
        if instruction.op == IRGpuOp.SWITCH_BREAK:
            self._branch(self._region_merges[top])
            return
        self._branch(self._region_merges[top])
        if instruction.op == IRGpuOp.END_SWITCH:
            self._close_region(self._REGION_SWITCH)
            return
        self._begin_block(self._label(instruction.labels[0]))

    def _switch_targets(self, position: int) -> list[int]:
        """The operands of OpSwitch after the selector: the default label,
        then a literal and a label for each value of each case, read from
        the `case` and `default` rows of the switch that opens at `position`."""
        instructions = self._function.instructions
        default_label = 0
        pairs: list[int] = []
        depth = 0
        index = position + 1
        while index < len(instructions):
            current = instructions[index]
            if current.op in (IRGpuOp.IF, IRGpuOp.LOOP, IRGpuOp.SWITCH):
                depth = depth + 1
            elif current.op in (IRGpuOp.END_IF, IRGpuOp.END_LOOP):
                depth = depth - 1
            elif current.op == IRGpuOp.END_SWITCH:
                if depth == 0:
                    break
                depth = depth - 1
            elif depth == 0 and current.op == IRGpuOp.CASE:
                label = self._label(current.labels[0])
                for literal in current.text.split(","):
                    pairs.append(self._parse_integer(literal) & self._MASK32)
                    pairs.append(label)
            elif depth == 0 and current.op == IRGpuOp.DEFAULT:
                default_label = self._label(current.labels[0])
            index = index + 1
        if default_label == 0:
            self._fail("switch without a default region")
        return [default_label, *pairs]

    def _emit_return(self, instruction: IRGpuInstruction) -> None:
        if not self._is_entry:
            if len(instruction.operands) == 0:
                self._put(self._OP_RETURN, [])
            else:
                self._put(self._OP_RETURN_VALUE, [self._value(instruction.operands[0])])
            self._terminated = True
            return
        if len(instruction.operands) > 0:
            self._store_outputs(instruction.operands[0])
        self._put(self._OP_RETURN, [])
        self._terminated = True

    def _store_outputs(self, number: int) -> None:
        """Stores an entry's return value to its Output variables. The
        position leaves with y negated: source clip space has y up."""
        value = self._value(number)
        type = self._type_of(number)
        index = 0
        for field in self._entry.outputs:
            member = value
            if type.kind == IRGpuTypeKind.STRUCT:
                operands = [value, field.field_index]
                member = self._typed(self._OP_COMPOSITE_EXTRACT, self._plain_type(field.type), operands)
            if field.role == IRGpuInterfaceRole.POSITION:
                float_type = self._float_type(32)
                y = self._typed(self._OP_COMPOSITE_EXTRACT, float_type, [member, 1])
                negated = self._typed(self._OP_F_NEGATE, float_type, [y])
                member = self._typed(self._OP_COMPOSITE_INSERT, self._plain_type(field.type), [negated, member, 1])
            self._put(self._OP_STORE, [self._output_variables[index], member])
            index = index + 1
