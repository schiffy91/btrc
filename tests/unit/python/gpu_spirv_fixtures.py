"""Hand-built ``IRGpuModule`` values for the SPIR-V emitter and Vulkan driver tests.

Each module is written the way Stage 4 leaves one (docs/design/gpu-native.md,
section 3): typed single-assignment values, explicit local slots, structured
regions with their labels assigned, guards already lowered. They need no
frontend, so the emitter and the driver are tested on their own contract.

``GpuFunctionBuilder`` numbers values and labels; ``GpuStructs`` lays structs
out by the rule of section 2.6. ``fixtures()`` returns every module, and the
``*_module`` functions return one each.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuDispatchShape,
    IRGpuEntry,
    IRGpuField,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuInterfaceField,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuOp,
    IRGpuResource,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuSharedMemory,
    IRGpuSlot,
    IRGpuStage,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
    IRGpuVertexBuffer,
)

# BtrcGpuFeature bits and BtrcGpuFormat values of btrc_gpu_driver.h.
FEATURE_FLOAT16 = 1 << 0
FEATURE_BFLOAT16 = 1 << 1
FEATURE_INT64 = 1 << 2
FEATURE_STORAGE_8BIT = 1 << 3
FEATURE_STORAGE_16BIT = 1 << 4
FEATURE_FORMATLESS_STORAGE = 1 << 5
FORMAT_RGBA8_UNORM = 3
FORMAT_R32_FLOAT = 14
FORMAT_R32_UINT = 12

VOID = IRGpuType()


def scalar(kind: IRGpuScalar) -> IRGpuType:
    return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=kind)


def vector(kind: IRGpuScalar, rows: int) -> IRGpuType:
    return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=kind, rows=rows)


def matrix(columns: int, rows: int) -> IRGpuType:
    return IRGpuType(kind=IRGpuTypeKind.MATRIX, scalar=IRGpuScalar.FLOAT, rows=rows, columns=columns)


def array(element: IRGpuType, length: int) -> IRGpuType:
    return IRGpuType(kind=IRGpuTypeKind.ARRAY, element=element, length=length)


def struct(name: str) -> IRGpuType:
    return IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=name)


def atomic(kind: IRGpuScalar) -> IRGpuType:
    return IRGpuType(kind=IRGpuTypeKind.ATOMIC, scalar=kind)


BOOL = scalar(IRGpuScalar.BOOL)
U8 = scalar(IRGpuScalar.UINT8)
I32 = scalar(IRGpuScalar.INT)
U32 = scalar(IRGpuScalar.UINT)
I64 = scalar(IRGpuScalar.INT64)
U64 = scalar(IRGpuScalar.UINT64)
F32 = scalar(IRGpuScalar.FLOAT)
F16 = scalar(IRGpuScalar.FLOAT16)
BF16 = scalar(IRGpuScalar.BFLOAT16)
FLOAT2 = vector(IRGpuScalar.FLOAT, 2)
FLOAT3 = vector(IRGpuScalar.FLOAT, 3)
FLOAT4 = vector(IRGpuScalar.FLOAT, 4)
INT2 = vector(IRGpuScalar.INT, 2)
INT3 = vector(IRGpuScalar.INT, 3)
INT4 = vector(IRGpuScalar.INT, 4)
UINT3 = vector(IRGpuScalar.UINT, 3)
UINT4 = vector(IRGpuScalar.UINT, 4)
MATRIX3 = matrix(3, 3)
MATRIX4 = matrix(4, 4)

_SCALAR_SIZES = {
    IRGpuScalar.BOOL: 1,
    IRGpuScalar.UINT8: 1,
    IRGpuScalar.INT: 4,
    IRGpuScalar.UINT: 4,
    IRGpuScalar.INT64: 8,
    IRGpuScalar.UINT64: 8,
    IRGpuScalar.FLOAT: 4,
    IRGpuScalar.FLOAT16: 2,
    IRGpuScalar.BFLOAT16: 2,
}


class GpuStructs:
    """Struct declarations of one module, laid out as their C11 twins."""

    def __init__(self) -> None:
        self.structs: list[IRGpuStruct] = []

    def size_and_align(self, type: IRGpuType) -> tuple[int, int]:
        if type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.ATOMIC):
            size = _SCALAR_SIZES[type.scalar]
            return size, size
        if type.kind == IRGpuTypeKind.VECTOR:
            size = _SCALAR_SIZES[type.scalar] * (2 if type.rows == 2 else 4)
            return size, size
        if type.kind == IRGpuTypeKind.MATRIX:
            return type.columns * 16, 16
        if type.kind == IRGpuTypeKind.ARRAY:
            size, align = self.size_and_align(type.element)
            return size * type.length, align
        declared = self.find(type.struct_name)
        return declared.size, declared.align

    def find(self, name: str) -> IRGpuStruct:
        return next(declared for declared in self.structs if declared.name == name)

    def index(self, name: str) -> int:
        return next(index for index, declared in enumerate(self.structs) if declared.name == name)

    def declare(
        self, name: str, fields: list[tuple[str, IRGpuType]], *, c_name: str = "", block: bool = False
    ) -> IRGpuType:
        """Adds a struct. `block` rounds its size up to 16, as a uniform block's is."""
        offset = 0
        largest = 1
        laid_out: list[IRGpuField] = []
        for field_name, field_type in fields:
            size, align = self.size_and_align(field_type)
            offset = (offset + align - 1) // align * align
            laid_out.append(IRGpuField(name=field_name, type=field_type, offset=offset, size=size, align=align))
            offset += size
            largest = max(largest, align)
        size = (offset + largest - 1) // largest * largest
        if block:
            size = (size + 15) // 16 * 16
        self.structs.append(IRGpuStruct(name=name, fields=laid_out, size=size, align=largest, c_name=c_name or name))
        return struct(name)


class GpuFunctionBuilder:
    """Appends instructions to one function and numbers its values and labels."""

    def __init__(
        self, name: str, return_type: IRGpuType = VOID, params: tuple[tuple[str, IRGpuType], ...] = ()
    ) -> None:
        self.function = IRGpuFunction(
            name=name,
            return_type=return_type,
            params=[IRGpuSlot(name=param_name, type=param_type) for param_name, param_type in params],
        )
        self._regions: list[IRGpuInstruction] = []

    def local(self, name: str, type: IRGpuType) -> int:
        self.function.locals.append(IRGpuSlot(name=name, type=type))
        return len(self.function.locals) - 1

    def labels(self, count: int) -> list[int]:
        first = self.function.label_count + 1
        self.function.label_count += count
        return list(range(first, first + count))

    def value(self, op: IRGpuOp, type: IRGpuType | None, *operands: int, index: int = -1, text: str = "") -> int:
        self.function.value_count += 1
        self.function.instructions.append(
            IRGpuInstruction(
                op=op, result=self.function.value_count, type=type, operands=list(operands), index=index, text=text
            )
        )
        return self.function.value_count

    def effect(
        self, op: IRGpuOp, *operands: int, index: int = -1, text: str = "", labels: tuple[int, ...] = ()
    ) -> IRGpuInstruction:
        instruction = IRGpuInstruction(op=op, operands=list(operands), index=index, text=text, labels=list(labels))
        self.function.instructions.append(instruction)
        return instruction

    # Values.
    def const(self, type: IRGpuType, text: str) -> int:
        return self.value(IRGpuOp.CONST, type, text=text)

    def i32(self, value: int) -> int:
        return self.const(I32, str(value))

    def u32(self, value: int) -> int:
        return self.const(U32, f"{value}u")

    def f32(self, value: float) -> int:
        return self.const(F32, float_literal(value))

    def param(self, number: int) -> int:
        return self.value(IRGpuOp.PARAM, self.function.params[number].type, index=number)

    def input(self, name: str) -> int:
        type = U32 if name in ("vertex_index", "instance_index") else UINT3
        return self.value(IRGpuOp.INPUT, type, text=name)

    def op(self, op: IRGpuOp, type: IRGpuType, *operands: int) -> int:
        return self.value(op, type, *operands)

    def builtin(self, name: str, type: IRGpuType, *operands: int) -> int:
        return self.value(IRGpuOp.BUILTIN, type, *operands, text=name)

    def extract(self, type: IRGpuType, aggregate: int, index: int) -> int:
        return self.value(IRGpuOp.EXTRACT, type, aggregate, index=index)

    def call(self, function_index: int, type: IRGpuType, *arguments: int) -> int:
        if type.kind == IRGpuTypeKind.VOID:
            self.effect(IRGpuOp.CALL, *arguments, index=function_index)
            return 0
        return self.value(IRGpuOp.CALL, type, *arguments, index=function_index)

    # References.
    def ref_local(self, number: int) -> int:
        return self.value(IRGpuOp.REF_LOCAL, self.function.locals[number].type, index=number)

    def ref_uniform(self, type: IRGpuType, number: int) -> int:
        return self.value(IRGpuOp.REF_UNIFORM, type, index=number)

    def ref_buffer(self, type: IRGpuType, slot: int, element: int) -> int:
        return self.value(IRGpuOp.REF_BUFFER, type, element, index=slot)

    def ref_shared(self, type: IRGpuType, number: int, element: int) -> int:
        return self.value(IRGpuOp.REF_SHARED, type, element, index=number)

    def ref_field(self, type: IRGpuType, reference: int, number: int) -> int:
        return self.value(IRGpuOp.REF_FIELD, type, reference, index=number)

    def ref_index(self, type: IRGpuType, reference: int, element: int) -> int:
        return self.value(IRGpuOp.REF_INDEX, type, reference, element)

    def ref_component(self, type: IRGpuType, reference: int, number: int) -> int:
        return self.value(IRGpuOp.REF_COMPONENT, type, reference, index=number)

    def load(self, type: IRGpuType, reference: int) -> int:
        return self.value(IRGpuOp.LOAD, type, reference)

    def store(self, reference: int, value: int) -> None:
        self.effect(IRGpuOp.STORE, reference, value)

    def load_local(self, number: int) -> int:
        return self.load(self.function.locals[number].type, self.ref_local(number))

    def store_local(self, number: int, value: int) -> None:
        self.store(self.ref_local(number), value)

    # Regions.
    def begin_if(self, condition: int, *, with_else: bool = False, reach: int = 1) -> None:
        then_label, else_label, merge = self.labels(3) if with_else else (*self.labels(2), 0)
        if not with_else:
            merge = else_label
        opener = self.effect(IRGpuOp.IF, condition, index=reach, labels=(then_label, else_label, merge))
        self._regions.append(opener)

    def else_(self) -> None:
        self.effect(IRGpuOp.ELSE)

    def end_if(self) -> None:
        self._regions.pop()
        self.effect(IRGpuOp.END_IF)

    def begin_loop(self, *, reach: int = 1) -> None:
        self._regions.append(self.effect(IRGpuOp.LOOP, index=reach, labels=tuple(self.labels(4))))

    def end_loop(self) -> None:
        self._regions.pop()
        self.effect(IRGpuOp.END_LOOP)

    def begin_switch(self, selector: int, *, reach: int = 1) -> None:
        self._regions.append(self.effect(IRGpuOp.SWITCH, selector, index=reach, labels=tuple(self.labels(1))))

    def case(self, *literals: str) -> None:
        self.effect(IRGpuOp.CASE, text=",".join(literals), labels=tuple(self.labels(1)))

    def default(self) -> None:
        self.effect(IRGpuOp.DEFAULT, labels=tuple(self.labels(1)))

    def end_switch(self) -> None:
        self._regions.pop()
        self.effect(IRGpuOp.END_SWITCH)

    def ret(self, value: int = 0) -> None:
        if value:
            self.effect(IRGpuOp.RETURN, value)
        else:
            self.effect(IRGpuOp.RETURN)

    def guard_extent(self, index: int, axis: int) -> None:
        """The guard of section 2.7: an invocation outside the dispatched
        extent of `axis` returns before the first statement."""
        header = self.ref_uniform(array(U32, 4), 0)
        extent = self.load(U32, self.ref_index(U32, header, self.i32(axis)))
        self.begin_if(self.op(IRGpuOp.GE, BOOL, index, extent))
        self.ret()
        self.end_if()


def float_literal(value: float) -> str:
    """The canonical literal of section 3.2 for a binary32 value."""
    import math
    import struct as binary

    value = binary.unpack("<f", binary.pack("<f", value))[0]
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if value == 0:
        return "-0x0p+0" if math.copysign(1.0, value) < 0 else "0x0p+0"
    sign = "-" if value < 0 else ""
    mantissa, exponent = math.frexp(abs(value))
    digits = int(mantissa * (1 << 53))
    exponent -= 1
    fraction = f"{digits & ((1 << 52) - 1):013x}".rstrip("0")
    return f"{sign}0x1{'.' + fraction if fraction else ''}p{exponent:+d}"


def uniform_resource(block: IRGpuType) -> IRGpuResource:
    return IRGpuResource(name="uniforms", slot=0, kind=IRGpuResourceKind.UNIFORM_BLOCK, element=block)


def buffer_resource(
    name: str, slot: int, element: IRGpuType, access: IRGpuAccess = IRGpuAccess.READ, *, indexed: bool = False
) -> IRGpuResource:
    return IRGpuResource(
        name=name, slot=slot, kind=IRGpuResourceKind.BUFFER, access=access, element=element, element_indexed=indexed
    )


def texture_resource(
    name: str,
    slot: int,
    kind: IRGpuResourceKind,
    *,
    dimension: int = 1,
    sample: IRGpuScalar = IRGpuScalar.FLOAT,
    format: int = 0,
) -> IRGpuResource:
    access = IRGpuAccess.WRITE if kind == IRGpuResourceKind.STORAGE_TEXTURE else IRGpuAccess.READ
    return IRGpuResource(
        name=name, slot=slot, kind=kind, access=access, dimension=dimension, sample_type=sample, format=format
    )


def sampler_resource(name: str, slot: int) -> IRGpuResource:
    return IRGpuResource(name=name, slot=slot, kind=IRGpuResourceKind.SAMPLER)


def compute_entry(
    name: str,
    function_index: int,
    structs: GpuStructs,
    *,
    block: str = "",
    resources: list[IRGpuResource] | None = None,
    shared: list[IRGpuSharedMemory] | None = None,
    shape: IRGpuDispatchShape = IRGpuDispatchShape.ELEMENTS,
    workgroup: tuple[int, int, int] = (64, 1, 1),
    functions: list[int] | None = None,
    features: int = 0,
) -> IRGpuEntry:
    return IRGpuEntry(
        name=name,
        c_name=f"{name}__gpu",
        symbol=f"btrc_{name}",
        stage=IRGpuStage.COMPUTE,
        function_index=function_index,
        functions=[*(functions or []), function_index],
        structs=list(range(len(structs.structs))),
        uniform_struct=block,
        resources=resources or [],
        shared=shared or [],
        dispatch_shape=shape,
        workgroup_size=workgroup,
        required_features=features,
    )


@dataclass
class GpuFixture:
    """One hand-built module and what its tests need to know about it."""

    name: str
    module: IRGpuModule
    # Capability names `spirv-dis` must print for each entry, by entry name.
    capabilities: dict[str, tuple[str, ...]] = field(default_factory=dict)


def elementwise_module() -> GpuFixture:
    """`result[i] = values[i] * scale + offset` over an ElementIndex, with
    the uniform block bound as a read-only storage buffer."""
    structs = GpuStructs()
    block = structs.declare(
        "scaleValues_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("scale", F32), ("offset", F32)],
        c_name="scaleValues__gpu__GpuUniforms",
        block=True,
    )
    body = GpuFunctionBuilder("scaleValues")
    index = body.extract(U32, body.input("global_id"), 0)
    body.guard_extent(index, 0)
    value = body.load(F32, body.ref_buffer(F32, 1, index))
    scale = body.load(F32, body.ref_uniform(F32, 1))
    offset = body.load(F32, body.ref_uniform(F32, 2))
    scaled = body.op(IRGpuOp.ADD, F32, body.op(IRGpuOp.MUL, F32, value, scale), offset)
    body.store(body.ref_buffer(F32, 2, index), scaled)
    body.ret()
    resources = [
        uniform_resource(block),
        buffer_resource("values", 1, F32, indexed=True),
        buffer_resource("result", 2, F32, IRGpuAccess.READ_WRITE, indexed=True),
    ]
    entry = compute_entry("scaleValues", 0, structs, block=block.struct_name, resources=resources)
    return GpuFixture("elementwise", IRGpuModule(structs=structs.structs, functions=[body.function], entries=[entry]))


def texture_module() -> GpuFixture:
    """A PixelCoordinate kernel: load from one 2D texture, store to another,
    and a second entry that stores without a format."""
    structs = GpuStructs()
    block = structs.declare(
        "invert_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("strength", F32)],
        c_name="invert__gpu__GpuUniforms",
        block=True,
    )
    functions: list[IRGpuFunction] = []
    for name in ("invert", "invertAnyFormat"):
        body = GpuFunctionBuilder(name)
        identifier = body.input("global_id")
        column = body.extract(U32, identifier, 0)
        row = body.extract(U32, identifier, 1)
        body.guard_extent(column, 0)
        body.guard_extent(row, 1)
        size = body.value(IRGpuOp.TEXTURE_SIZE, INT2, index=1)
        x = body.op(IRGpuOp.CONVERT, I32, column)
        y = body.op(IRGpuOp.CONVERT, I32, row)
        inside = body.op(
            IRGpuOp.LOGICAL_AND,
            BOOL,
            body.op(IRGpuOp.LT, BOOL, x, body.extract(I32, size, 0)),
            body.op(IRGpuOp.LT, BOOL, y, body.extract(I32, size, 1)),
        )
        texel = body.local("texel", FLOAT4)
        body.store_local(texel, body.value(IRGpuOp.SPLAT, FLOAT4, body.f32(0.0)))
        body.begin_if(inside)
        body.store_local(texel, body.value(IRGpuOp.TEXTURE_LOAD, FLOAT4, x, y, index=1))
        body.end_if()
        strength = body.value(IRGpuOp.SPLAT, FLOAT4, body.load(F32, body.ref_uniform(F32, 1)))
        one = body.value(IRGpuOp.SPLAT, FLOAT4, body.f32(1.0))
        inverted = body.op(IRGpuOp.SUB, FLOAT4, one, body.op(IRGpuOp.MUL, FLOAT4, body.load_local(texel), strength))
        body.effect(IRGpuOp.TEXTURE_STORE, x, y, inverted, index=2)
        body.ret()
        functions.append(body.function)
    entries = []
    for index, (name, format, features) in enumerate(
        (("invert", FORMAT_RGBA8_UNORM, 0), ("invertAnyFormat", 0, FEATURE_FORMATLESS_STORAGE))
    ):
        resources = [
            uniform_resource(block),
            texture_resource("source", 1, IRGpuResourceKind.TEXTURE),
            texture_resource("target", 2, IRGpuResourceKind.STORAGE_TEXTURE, format=format),
        ]
        entries.append(
            compute_entry(
                name,
                index,
                structs,
                block=block.struct_name,
                resources=resources,
                shape=IRGpuDispatchShape.PIXELS,
                workgroup=(8, 8, 1),
                features=features,
            )
        )
    capabilities = {"invert": ("ImageQuery",), "invertAnyFormat": ("ImageQuery", "StorageImageWriteWithoutFormat")}
    return GpuFixture(
        "texture", IRGpuModule(structs=structs.structs, functions=functions, entries=entries), capabilities
    )


def shared_memory_module() -> GpuFixture:
    """A WorkgroupPosition kernel that fills SharedMemory, waits at a
    barrier and reads its neighbour's element back."""
    structs = GpuStructs()
    block = structs.declare(
        "rotate_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("btrc_length_values", U32)],
        c_name="rotate__gpu__GpuUniforms",
        block=True,
    )
    body = GpuFunctionBuilder("rotate")
    local_index = body.extract(U32, body.input("local_id"), 0)
    global_index = body.extract(U32, body.input("global_id"), 0)
    group_index = body.extract(U32, body.input("group_id"), 0)
    length = body.load(U32, body.ref_uniform(U32, 1))
    staged = body.local("staged", F32)
    # The padding value is a specialization constant; its default of zero keeps the result unchanged.
    body.store_local(staged, body.value(IRGpuOp.SPECIALIZATION, F32, index=0))
    body.begin_if(body.op(IRGpuOp.LT, BOOL, global_index, length))
    body.store_local(staged, body.load(F32, body.ref_buffer(F32, 1, global_index)))
    body.end_if()
    body.store(body.ref_shared(F32, 0, local_index), body.load_local(staged))
    body.effect(IRGpuOp.BARRIER)
    neighbour = body.op(IRGpuOp.REM, U32, body.op(IRGpuOp.ADD, U32, local_index, body.u32(1)), body.u32(16))
    moved = body.load(F32, body.ref_shared(F32, 0, neighbour))
    weighted = body.op(IRGpuOp.ADD, F32, moved, body.op(IRGpuOp.CONVERT, F32, group_index))
    body.begin_if(body.op(IRGpuOp.LT, BOOL, global_index, length))
    body.store(body.ref_buffer(F32, 1, global_index), weighted)
    body.end_if()
    body.ret()
    entry = compute_entry(
        "rotate",
        0,
        structs,
        block=block.struct_name,
        resources=[uniform_resource(block), buffer_resource("values", 1, F32, IRGpuAccess.READ_WRITE)],
        shared=[IRGpuSharedMemory(name="scratch", element=F32, length=16)],
        shape=IRGpuDispatchShape.GROUPS,
        workgroup=(16, 1, 1),
    )
    entry.specializations = [IRGpuSlot(name="padding", type=F32)]
    return GpuFixture("shared_memory", IRGpuModule(structs=structs.structs, functions=[body.function], entries=[entry]))


def atomic_module() -> GpuFixture:
    """A histogram over `Atomic<uint>` bins, with every atomic operation."""
    structs = GpuStructs()
    block = structs.declare(
        "histogram_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("btrc_length_bins", U32)],
        c_name="histogram__gpu__GpuUniforms",
        block=True,
    )
    counter = atomic(IRGpuScalar.UINT)
    signed_counter = atomic(IRGpuScalar.INT)
    body = GpuFunctionBuilder("histogram")
    index = body.extract(U32, body.input("global_id"), 0)
    body.guard_extent(index, 0)
    sample = body.load(U32, body.ref_buffer(U32, 1, index))
    bins = body.load(U32, body.ref_uniform(U32, 1))
    body.begin_if(body.op(IRGpuOp.LT, BOOL, sample, bins))
    body.value(IRGpuOp.ATOMIC_UPDATE, U32, body.ref_buffer(counter, 2, sample), body.u32(1), text="add")
    body.end_if()
    slot = body.ref_buffer(signed_counter, 3, body.i32(0))
    previous = body.value(IRGpuOp.ATOMIC_LOAD, I32, slot)
    for update in ("sub", "and", "or", "xor", "min", "max", "exchange"):
        body.value(IRGpuOp.ATOMIC_UPDATE, I32, body.ref_buffer(signed_counter, 3, body.i32(0)), previous, text=update)
    for update in ("min", "max"):
        body.value(IRGpuOp.ATOMIC_UPDATE, U32, body.ref_shared(counter, 0, body.i32(0)), sample, text=update)
    body.effect(IRGpuOp.ATOMIC_STORE, body.ref_buffer(signed_counter, 3, body.i32(1)), previous)
    body.ret()
    entry = compute_entry(
        "histogram",
        0,
        structs,
        block=block.struct_name,
        resources=[
            uniform_resource(block),
            buffer_resource("samples", 1, U32, indexed=True),
            buffer_resource("bins", 2, counter, IRGpuAccess.READ_WRITE),
            buffer_resource("extremes", 3, signed_counter, IRGpuAccess.READ_WRITE),
        ],
        shared=[IRGpuSharedMemory(name="seen", element=counter, length=4)],
    )
    return GpuFixture("atomic", IRGpuModule(structs=structs.structs, functions=[body.function], entries=[entry]))


def storage_types_module() -> GpuFixture:
    """Float16, BFloat16, 64-bit integers, bytes and bool in buffers and in a
    struct, with the conversions each needs."""
    structs = GpuStructs()
    record = structs.declare(
        "Sample",
        [
            ("enabled", BOOL),
            ("level", U8),
            ("weight", F16),
            ("coarse", BF16),
            ("total", I64),
            ("flags", array(BOOL, 3)),
        ],
    )
    block = structs.declare(
        "mixTypes_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("bias", I64)],
        c_name="mixTypes__gpu__GpuUniforms",
        block=True,
    )
    body = GpuFunctionBuilder("mixTypes")
    index = body.extract(U32, body.input("global_id"), 0)
    body.guard_extent(index, 0)
    half = body.op(IRGpuOp.CONVERT, F32, body.load(F16, body.ref_buffer(F16, 1, index)))
    brain = body.op(IRGpuOp.CONVERT, F32, body.load(BF16, body.ref_buffer(BF16, 2, index)))
    total = body.op(IRGpuOp.ADD, F32, half, brain)
    body.store(body.ref_buffer(F16, 1, index), body.op(IRGpuOp.CONVERT, F16, total))
    body.store(body.ref_buffer(BF16, 2, index), body.op(IRGpuOp.CONVERT, BF16, total))
    wide = body.load(I64, body.ref_buffer(I64, 3, index))
    bias = body.load(I64, body.ref_uniform(I64, 1))
    summed = body.op(IRGpuOp.ADD, I64, wide, bias)
    body.store(body.ref_buffer(I64, 3, index), summed)
    unsigned = body.op(IRGpuOp.CONVERT, U64, body.op(IRGpuOp.CONVERT, I32, index))
    body.store(body.ref_buffer(U64, 4, index), body.op(IRGpuOp.SHL, U64, unsigned, body.const(U64, "3u")))
    byte = body.load(U8, body.ref_buffer(U8, 5, index))
    body.store(body.ref_buffer(U8, 5, index), body.op(IRGpuOp.ADD, U8, byte, body.const(U8, "1u")))
    flag = body.load(BOOL, body.ref_buffer(BOOL, 6, index))
    body.store(body.ref_buffer(BOOL, 6, index), body.op(IRGpuOp.NOT, BOOL, flag))
    # A whole struct element is read, changed as a value and written back.
    copy = body.local("copy", record)
    body.store_local(copy, body.load(record, body.ref_buffer(record, 7, index)))
    enabled = body.ref_field(BOOL, body.ref_local(copy), 0)
    body.store(enabled, body.op(IRGpuOp.LOGICAL_OR, BOOL, body.load(BOOL, enabled), flag))
    level = body.ref_field(U8, body.ref_local(copy), 1)
    body.store(level, body.op(IRGpuOp.CONVERT, U8, body.op(IRGpuOp.CONVERT, U32, summed)))
    body.store(body.ref_field(F16, body.ref_local(copy), 2), body.op(IRGpuOp.CONVERT, F16, total))
    body.store(body.ref_field(BF16, body.ref_local(copy), 3), body.op(IRGpuOp.CONVERT, BF16, half))
    body.store(body.ref_field(I64, body.ref_local(copy), 4), body.op(IRGpuOp.CONVERT, I64, index))
    flags = body.ref_field(array(BOOL, 3), body.ref_local(copy), 5)
    body.store(body.ref_index(BOOL, flags, body.i32(2)), body.const(BOOL, "true"))
    body.store(body.ref_buffer(record, 7, index), body.load_local(copy))
    # One field is also written in place.
    in_place = body.ref_field(BOOL, body.ref_buffer(record, 7, index), 0)
    body.store(in_place, body.op(IRGpuOp.CONVERT, BOOL, byte))
    body.ret()
    features = FEATURE_FLOAT16 | FEATURE_BFLOAT16 | FEATURE_INT64 | FEATURE_STORAGE_8BIT | FEATURE_STORAGE_16BIT
    resources = [uniform_resource(block)]
    for slot, (name, element) in enumerate(
        (("halves", F16), ("brains", BF16), ("wides", I64), ("unsigned", U64), ("bytes", U8), ("flags", BOOL)), start=1
    ):
        resources.append(buffer_resource(name, slot, element, IRGpuAccess.READ_WRITE, indexed=True))
    resources.append(buffer_resource("records", 7, record, IRGpuAccess.READ_WRITE, indexed=True))
    entry = compute_entry("mixTypes", 0, structs, block=block.struct_name, resources=resources, features=features)
    capabilities = {
        "mixTypes": ("Float16", "Int16", "Int64", "Int8", "StorageBuffer16BitAccess", "StorageBuffer8BitAccess")
    }
    return GpuFixture(
        "storage_types", IRGpuModule(structs=structs.structs, functions=[body.function], entries=[entry]), capabilities
    )


def control_flow_module() -> GpuFixture:
    """If and else, a loop with break and continue, a switch, and a helper
    function that itself branches."""
    structs = GpuStructs()
    block = structs.declare(
        "classify_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("limit", I32)],
        c_name="classify__gpu__GpuUniforms",
        block=True,
    )
    # int collatzSteps(int start, int limit): a loop that leaves by break
    # and by return, with a continue.
    helper = GpuFunctionBuilder("collatzSteps", I32, (("start", I32), ("limit", I32)))
    current = helper.local("current", I32)
    steps = helper.local("steps", I32)
    helper.store_local(current, helper.param(0))
    helper.store_local(steps, helper.i32(0))
    helper.begin_loop()
    helper.begin_if(helper.op(IRGpuOp.LE, BOOL, helper.load_local(current), helper.i32(1)))
    helper.effect(IRGpuOp.BREAK)
    helper.end_if()
    helper.begin_if(helper.op(IRGpuOp.GE, BOOL, helper.load_local(steps), helper.param(1)))
    helper.ret(helper.i32(-1))
    helper.end_if()
    helper.store_local(steps, helper.op(IRGpuOp.ADD, I32, helper.load_local(steps), helper.i32(1)))
    odd = helper.op(IRGpuOp.BIT_AND, I32, helper.load_local(current), helper.i32(1))
    helper.begin_if(helper.op(IRGpuOp.EQ, BOOL, odd, helper.i32(0)))
    helper.store_local(current, helper.op(IRGpuOp.SHR, I32, helper.load_local(current), helper.i32(1)))
    helper.effect(IRGpuOp.CONTINUE)
    helper.end_if()
    tripled = helper.op(IRGpuOp.MUL, I32, helper.load_local(current), helper.i32(3))
    helper.store_local(current, helper.op(IRGpuOp.ADD, I32, tripled, helper.i32(1)))
    helper.end_loop()
    helper.ret(helper.load_local(steps))

    body = GpuFunctionBuilder("classify")
    index = body.extract(U32, body.input("global_id"), 0)
    body.guard_extent(index, 0)
    value = body.load(I32, body.ref_buffer(I32, 1, index))
    limit = body.load(I32, body.ref_uniform(I32, 1))
    steps_taken = body.call(0, I32, value, limit)
    kind = body.local("kind", I32)
    body.begin_switch(body.op(IRGpuOp.REM, I32, steps_taken, body.i32(4)))
    body.case("0")
    body.store_local(kind, body.i32(10))
    body.effect(IRGpuOp.SWITCH_BREAK)
    body.case("1", "2")
    body.begin_if(body.op(IRGpuOp.GT, BOOL, value, body.i32(100)), with_else=True)
    body.store_local(kind, body.i32(20))
    body.else_()
    body.store_local(kind, body.i32(21))
    body.end_if()
    body.effect(IRGpuOp.SWITCH_BREAK)
    body.case("-1")
    body.store_local(kind, body.i32(-1))
    body.effect(IRGpuOp.SWITCH_BREAK)
    body.default()
    body.store_local(kind, body.i32(30))
    body.end_switch()
    chosen = body.value(
        IRGpuOp.SELECT, I32, body.op(IRGpuOp.LT, BOOL, steps_taken, body.i32(0)), body.i32(0), body.load_local(kind)
    )
    body.store(body.ref_buffer(I32, 2, index), body.op(IRGpuOp.ADD, I32, chosen, steps_taken))
    body.ret()
    resources = [
        uniform_resource(block),
        buffer_resource("values", 1, I32, indexed=True),
        buffer_resource("kinds", 2, I32, IRGpuAccess.READ_WRITE, indexed=True),
    ]
    entry = compute_entry("classify", 1, structs, block=block.struct_name, resources=resources, functions=[0])
    module = IRGpuModule(structs=structs.structs, functions=[helper.function, body.function], entries=[entry])
    return GpuFixture("control_flow", module)


_FLOAT_BUILTINS_1 = (
    "abs", "sign", "floor", "ceil", "round", "trunc", "fract", "sqrt", "inverseSqrt", "exp", "exp2", "log", "log2",
    "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "saturate", "normalize",
)  # fmt: skip
_FLOAT_BUILTINS_2 = ("min", "max", "pow", "atan2", "step", "reflect")
_FLOAT_BUILTINS_3 = ("clamp", "mix", "smoothstep", "fma")


def math_module() -> GpuFixture:
    """Every built-in of section 2.4 on scalars and vectors, every operator,
    the matrix products, constructors, swizzles and conversions."""
    structs = GpuStructs()
    pose = structs.declare(
        "Pose", [("transform", MATRIX4), ("normalMatrix", MATRIX3), ("origin", FLOAT3), ("weights", array(F32, 4))]
    )
    block = structs.declare(
        "exercise_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("pose", pose), ("tint", FLOAT4)],
        c_name="exercise__gpu__GpuUniforms",
        block=True,
    )
    # Float3 shade(Pose pose, Float3 normal): a helper taking a struct by value.
    helper = GpuFunctionBuilder("shade", FLOAT3, (("pose", pose), ("normal", FLOAT3)))
    pose_value = helper.param(0)
    rotated = helper.op(IRGpuOp.MAT_MUL, FLOAT3, helper.extract(MATRIX3, pose_value, 1), helper.param(1))
    helper.ret(helper.builtin("normalize", FLOAT3, rotated))

    body = GpuFunctionBuilder("exercise")
    index = body.extract(U32, body.input("global_id"), 0)
    body.guard_extent(index, 0)
    accumulated = body.local("accumulated", F32)
    body.store_local(accumulated, body.f32(0.0))

    def accumulate(value: int) -> None:
        body.store_local(accumulated, body.op(IRGpuOp.ADD, F32, body.load_local(accumulated), value))

    x = body.load(F32, body.ref_buffer(F32, 1, index))
    y = body.op(IRGpuOp.ADD, F32, x, body.f32(0.5))
    z = body.op(IRGpuOp.SUB, F32, body.f32(2.0), x)
    for name in _FLOAT_BUILTINS_1:
        accumulate(body.builtin(name, F32, x))
    for name in _FLOAT_BUILTINS_2:
        accumulate(body.builtin(name, F32, x, y))
    for name in _FLOAT_BUILTINS_3:
        accumulate(body.builtin(name, F32, x, y, z))
    for name in ("dot", "distance"):
        accumulate(body.builtin(name, F32, x, y))
    accumulate(body.builtin("length", F32, x))
    for name in ("isNan", "isInf"):
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin(name, BOOL, x)))

    v = body.value(IRGpuOp.CONSTRUCT, FLOAT3, x, y, z)
    w = body.value(IRGpuOp.SPLAT, FLOAT3, y)
    for name in _FLOAT_BUILTINS_1:
        accumulate(body.extract(F32, body.builtin(name, FLOAT3, v), 0))
    for name in _FLOAT_BUILTINS_2:
        accumulate(body.extract(F32, body.builtin(name, FLOAT3, v, w), 1))
    for name in _FLOAT_BUILTINS_3:
        accumulate(body.extract(F32, body.builtin(name, FLOAT3, v, w, v), 2))
    accumulate(body.extract(F32, body.builtin("cross", FLOAT3, v, w), 0))
    for name in ("dot", "distance"):
        accumulate(body.builtin(name, F32, v, w))
    accumulate(body.builtin("length", F32, v))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.EQ, BOOL, v, w)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.NE, BOOL, v, w)))
    for op in (IRGpuOp.ADD, IRGpuOp.SUB, IRGpuOp.MUL, IRGpuOp.DIV):
        accumulate(body.extract(F32, body.op(op, FLOAT3, v, w), 0))
    accumulate(body.extract(F32, body.op(IRGpuOp.NEG, FLOAT3, v), 1))
    swizzled = body.value(IRGpuOp.SWIZZLE, FLOAT4, v, text="zyxx")
    accumulate(body.extract(F32, swizzled, 3))

    # Integers: signed, unsigned and their vectors.
    i = body.op(IRGpuOp.CONVERT, I32, index)
    j = body.op(IRGpuOp.ADD, I32, i, body.i32(3))
    u = body.op(IRGpuOp.ADD, U32, index, body.u32(7))
    for name in ("abs", "sign", "countOneBits", "reverseBits"):
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin(name, I32, i)))
    for name in ("abs", "countOneBits", "reverseBits"):
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin(name, U32, u)))
    for name in ("min", "max"):
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin(name, I32, i, j)))
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin(name, U32, u, index)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin("clamp", I32, i, j, j)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.builtin("clamp", U32, u, index, u)))
    for op in (
        IRGpuOp.ADD, IRGpuOp.SUB, IRGpuOp.MUL, IRGpuOp.DIV, IRGpuOp.REM, IRGpuOp.BIT_AND, IRGpuOp.BIT_OR,
        IRGpuOp.BIT_XOR, IRGpuOp.SHL, IRGpuOp.SHR,
    ):  # fmt: skip
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(op, I32, j, body.i32(3))))
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(op, U32, u, body.u32(3))))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.NEG, I32, i)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.BIT_NOT, U32, u)))
    for op in (IRGpuOp.EQ, IRGpuOp.NE, IRGpuOp.LT, IRGpuOp.LE, IRGpuOp.GT, IRGpuOp.GE):
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(op, BOOL, i, j)))
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(op, BOOL, u, index)))
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(op, BOOL, x, y)))
    truth = body.op(IRGpuOp.LT, BOOL, x, y)
    for op in (IRGpuOp.EQ, IRGpuOp.NE, IRGpuOp.LOGICAL_AND, IRGpuOp.LOGICAL_OR):
        accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(op, BOOL, truth, body.const(BOOL, "false"))))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.CONVERT, I32, truth)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.CONVERT, BOOL, i)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.CONVERT, U32, x)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.op(IRGpuOp.CONVERT, U32, i)))
    accumulate(body.value(IRGpuOp.BITCAST, F32, body.value(IRGpuOp.BITCAST, U32, x)))
    integers = body.value(IRGpuOp.CONSTRUCT, INT3, i, j, i)
    converted = body.op(IRGpuOp.CONVERT, FLOAT3, integers)
    accumulate(body.extract(F32, converted, 1))
    truncated = body.op(IRGpuOp.CONVERT, UINT3, body.op(IRGpuOp.CONVERT, INT3, v))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.extract(U32, body.builtin("max", UINT3, truncated, truncated), 0)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.extract(I32, body.builtin("sign", INT3, integers), 2)))
    accumulate(body.op(IRGpuOp.CONVERT, F32, body.extract(I32, body.op(IRGpuOp.SHL, INT3, integers, integers), 0)))

    # Matrices and structs.
    pose_value = body.load(pose, body.ref_uniform(pose, 1))
    transform = body.extract(MATRIX4, pose_value, 0)
    normal_matrix = body.load(MATRIX3, body.ref_field(MATRIX3, body.ref_uniform(pose, 1), 1))
    homogeneous = body.value(IRGpuOp.CONSTRUCT, FLOAT4, x, y, z, body.f32(1.0))
    accumulate(body.extract(F32, body.op(IRGpuOp.MAT_MUL, FLOAT4, transform, homogeneous), 0))
    accumulate(body.extract(F32, body.op(IRGpuOp.MAT_MUL, FLOAT4, homogeneous, transform), 1))
    squared = body.op(IRGpuOp.MAT_MUL, MATRIX4, transform, transform)
    scaled = body.op(IRGpuOp.MAT_MUL, MATRIX4, squared, x)
    scaled = body.op(IRGpuOp.MAT_MUL, MATRIX4, y, scaled)
    summed = body.op(IRGpuOp.SUB, MATRIX4, body.op(IRGpuOp.ADD, MATRIX4, scaled, transform), squared)
    summed = body.op(IRGpuOp.NEG, MATRIX4, summed)
    accumulate(body.builtin("determinant", F32, summed))
    accumulate(body.builtin("determinant", F32, body.builtin("transpose", MATRIX3, normal_matrix)))
    column = body.load(
        FLOAT4, body.ref_index(FLOAT4, body.ref_field(MATRIX4, body.ref_uniform(pose, 1), 0), body.i32(2))
    )
    accumulate(body.extract(F32, column, 3))
    rebuilt = body.value(IRGpuOp.CONSTRUCT, MATRIX3, v, w, body.extract(FLOAT3, normal_matrix, 2))
    accumulate(body.extract(F32, body.extract(FLOAT3, rebuilt, 2), 1))
    accumulate(body.extract(F32, body.call(0, FLOAT3, pose_value, v), 0))
    weight = body.load(F32, body.ref_index(F32, body.ref_field(array(F32, 4), body.ref_uniform(pose, 1), 3), i))
    accumulate(weight)
    origin_y = body.load(F32, body.ref_component(F32, body.ref_field(FLOAT3, body.ref_uniform(pose, 1), 2), 1))
    accumulate(origin_y)
    # A struct local, written field by field and through a vector component.
    held = body.local("held", pose)
    body.store_local(held, pose_value)
    body.store(body.ref_component(F32, body.ref_field(FLOAT3, body.ref_local(held), 2), 0), x)
    body.store(body.ref_index(F32, body.ref_field(array(F32, 4), body.ref_local(held), 3), body.i32(1)), y)
    accumulate(body.extract(F32, body.extract(FLOAT3, body.load_local(held), 2), 0))
    tint = body.load(FLOAT4, body.ref_uniform(FLOAT4, 2))
    accumulate(body.extract(F32, tint, 3))
    body.store(body.ref_buffer(F32, 2, index), body.load_local(accumulated))
    body.ret()
    resources = [
        uniform_resource(block),
        buffer_resource("inputs", 1, F32, indexed=True),
        buffer_resource("outputs", 2, F32, IRGpuAccess.READ_WRITE, indexed=True),
    ]
    entry = compute_entry("exercise", 1, structs, block=block.struct_name, resources=resources, functions=[0])
    module = IRGpuModule(structs=structs.structs, functions=[helper.function, body.function], entries=[entry])
    return GpuFixture("math", module)


def render_module() -> GpuFixture:
    """A vertex and pixel pair sharing an interface struct with a `@flat`
    varying and a sampled texture, a second pixel entry with two color
    targets and a discard, and a compute entry over the other texture kinds."""
    structs = GpuStructs()
    vertex_input = structs.declare("Corner", [("position", FLOAT2), ("color", FLOAT4)])
    instance_input = structs.declare("Placement", [("offset", FLOAT2), ("layer", I32)])
    interface = structs.declare("Shaded", [("position", FLOAT4), ("uv", FLOAT2), ("color", FLOAT4), ("layer", I32)])
    targets = structs.declare("Targets", [("color", FLOAT4), ("identifier", UINT4)])
    vertex_block = structs.declare(
        "placeCorner_GpuUniforms", [("transform", MATRIX4)], c_name="placeCorner__gpu__GpuUniforms", block=True
    )
    pixel_block = structs.declare(
        "shadePixel_GpuUniforms",
        [("btrc_length_palette", U32), ("gain", F32)],
        c_name="shadePixel__gpu__GpuUniforms",
        block=True,
    )
    sample_block = structs.declare(
        "sampleVolumes_GpuUniforms",
        [("btrc_dispatch", array(U32, 4))],
        c_name="sampleVolumes__gpu__GpuUniforms",
        block=True,
    )

    vertex = GpuFunctionBuilder("placeCorner", interface, (("corner", vertex_input), ("placement", instance_input)))
    corner = vertex.param(0)
    placement = vertex.param(1)
    moved = vertex.op(IRGpuOp.ADD, FLOAT2, vertex.extract(FLOAT2, corner, 0), vertex.extract(FLOAT2, placement, 0))
    lifted = vertex.value(
        IRGpuOp.CONSTRUCT, FLOAT4, vertex.extract(F32, moved, 0), vertex.extract(F32, moved, 1),
        vertex.f32(0.0), vertex.f32(1.0),
    )  # fmt: skip
    transform = vertex.load(MATRIX4, vertex.ref_uniform(MATRIX4, 0))
    clip = vertex.op(IRGpuOp.MAT_MUL, FLOAT4, transform, lifted)
    parity = vertex.op(IRGpuOp.BIT_AND, U32, vertex.input("vertex_index"), vertex.u32(1))
    instance = vertex.op(IRGpuOp.CONVERT, I32, vertex.input("instance_index"))
    uv = vertex.value(IRGpuOp.CONSTRUCT, FLOAT2, vertex.op(IRGpuOp.CONVERT, F32, parity), vertex.extract(F32, moved, 1))
    layer = vertex.op(IRGpuOp.ADD, I32, vertex.extract(I32, placement, 1), instance)
    vertex.ret(vertex.value(IRGpuOp.CONSTRUCT, interface, clip, uv, vertex.extract(FLOAT4, corner, 1), layer))

    pixel = GpuFunctionBuilder("shadePixel", FLOAT4, (("shaded", interface),))
    shaded = pixel.param(0)
    uv = pixel.extract(FLOAT2, shaded, 1)
    sampled = pixel.value(IRGpuOp.TEXTURE_SAMPLE, FLOAT4, uv, index=1, text="2")
    detail = pixel.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, FLOAT4, uv, pixel.f32(0.0), index=3, text="4")
    fetched = pixel.value(IRGpuOp.TEXTURE_LOAD, FLOAT4, pixel.i32(0), pixel.i32(0), index=3)
    explicit = pixel.value(IRGpuOp.TEXTURE_SAMPLE, FLOAT4, uv, index=3, text="4")
    gain = pixel.value(IRGpuOp.SPLAT, FLOAT4, pixel.load(F32, pixel.ref_uniform(F32, 1)))
    layer = pixel.extract(I32, shaded, 3)
    length = pixel.op(IRGpuOp.CONVERT, I32, pixel.load(U32, pixel.ref_uniform(U32, 0)))
    palette = pixel.local("palette", FLOAT4)
    pixel.store_local(palette, pixel.value(IRGpuOp.SPLAT, FLOAT4, pixel.f32(0.0)))
    in_range = pixel.op(
        IRGpuOp.LOGICAL_AND,
        BOOL,
        pixel.op(IRGpuOp.GE, BOOL, layer, pixel.i32(0)),
        pixel.op(IRGpuOp.LT, BOOL, layer, length),
    )
    pixel.begin_if(in_range)
    pixel.store_local(palette, pixel.load(FLOAT4, pixel.ref_buffer(FLOAT4, 5, layer)))
    pixel.end_if()
    position = pixel.extract(FLOAT4, shaded, 0)
    depth = pixel.value(IRGpuOp.SPLAT, FLOAT4, pixel.extract(F32, position, 2))
    total = pixel.op(IRGpuOp.ADD, FLOAT4, sampled, detail)
    total = pixel.op(IRGpuOp.ADD, FLOAT4, total, fetched)
    total = pixel.op(IRGpuOp.ADD, FLOAT4, total, explicit)
    total = pixel.op(IRGpuOp.ADD, FLOAT4, total, pixel.load_local(palette))
    total = pixel.op(IRGpuOp.ADD, FLOAT4, total, depth)
    total = pixel.op(IRGpuOp.MUL, FLOAT4, total, pixel.extract(FLOAT4, shaded, 2))
    pixel.ret(pixel.op(IRGpuOp.MUL, FLOAT4, total, gain))

    marked = GpuFunctionBuilder("markPixel", targets, (("shaded", interface),))
    shaded = marked.param(0)
    color = marked.extract(FLOAT4, shaded, 2)
    marked.begin_if(marked.op(IRGpuOp.LT, BOOL, marked.extract(F32, color, 3), marked.f32(0.5)), reach=1)
    marked.effect(IRGpuOp.DISCARD)
    marked.end_if()
    identifier = marked.value(IRGpuOp.SPLAT, UINT4, marked.op(IRGpuOp.CONVERT, U32, marked.extract(I32, shaded, 3)))
    marked.ret(marked.value(IRGpuOp.CONSTRUCT, targets, color, identifier))

    volumes = GpuFunctionBuilder("sampleVolumes")
    identifier = volumes.input("global_id")
    index = volumes.extract(U32, identifier, 0)
    volumes.guard_extent(index, 0)
    uv = volumes.value(IRGpuOp.SPLAT, FLOAT2, volumes.f32(0.5))
    uvw = volumes.value(IRGpuOp.SPLAT, FLOAT3, volumes.f32(0.5))
    layer = volumes.op(IRGpuOp.CONVERT, I32, index)
    array_size = volumes.value(IRGpuOp.TEXTURE_SIZE, INT3, index=1)
    volume_size = volumes.value(IRGpuOp.TEXTURE_SIZE, INT3, index=3)
    target_size = volumes.value(IRGpuOp.TEXTURE_SIZE, INT2, index=5)
    layered = volumes.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, FLOAT4, uv, layer, volumes.f32(0.0), index=1, text="2")
    layered_texel = volumes.value(IRGpuOp.TEXTURE_LOAD, FLOAT4, volumes.i32(0), volumes.i32(0), layer, index=1)
    volume = volumes.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, FLOAT4, uvw, volumes.f32(0.0), index=3, text="4")
    volume_texel = volumes.value(IRGpuOp.TEXTURE_LOAD, FLOAT4, volumes.i32(0), volumes.i32(0), volumes.i32(0), index=3)
    total = volumes.op(IRGpuOp.ADD, FLOAT4, layered, layered_texel)
    total = volumes.op(IRGpuOp.ADD, FLOAT4, total, volume)
    total = volumes.op(IRGpuOp.ADD, FLOAT4, total, volume_texel)
    extent = volumes.op(IRGpuOp.ADD, I32, volumes.extract(I32, array_size, 2), volumes.extract(I32, volume_size, 2))
    extent = volumes.op(IRGpuOp.ADD, I32, extent, volumes.extract(I32, target_size, 0))
    total = volumes.op(
        IRGpuOp.ADD, FLOAT4, total, volumes.value(IRGpuOp.SPLAT, FLOAT4, volumes.op(IRGpuOp.CONVERT, F32, extent))
    )
    volumes.effect(IRGpuOp.TEXTURE_STORE, layer, volumes.i32(0), total, index=5)
    volumes.ret()

    varyings = [
        IRGpuInterfaceField(name="position", type=FLOAT4, role=IRGpuInterfaceRole.POSITION, location=0, field_index=0),
        IRGpuInterfaceField(name="uv", type=FLOAT2, role=IRGpuInterfaceRole.VARYING, location=0, field_index=1),
        IRGpuInterfaceField(name="color", type=FLOAT4, role=IRGpuInterfaceRole.VARYING, location=1, field_index=2),
        IRGpuInterfaceField(name="layer", type=I32, role=IRGpuInterfaceRole.FLAT, location=2, field_index=3),
    ]
    attributes = [
        IRGpuInterfaceField(
            name="position",
            type=FLOAT2,
            role=IRGpuInterfaceRole.ATTRIBUTE,
            location=0,
            field_index=0,
            buffer=0,
            offset=0,
        ),
        IRGpuInterfaceField(
            name="color", type=FLOAT4, role=IRGpuInterfaceRole.ATTRIBUTE, location=1, field_index=1, buffer=0, offset=16
        ),
        IRGpuInterfaceField(
            name="offset", type=FLOAT2, role=IRGpuInterfaceRole.ATTRIBUTE, location=2, field_index=0, buffer=1, offset=0
        ),
        IRGpuInterfaceField(
            name="layer", type=I32, role=IRGpuInterfaceRole.ATTRIBUTE, location=3, field_index=1, buffer=1, offset=8
        ),
    ]
    every_struct = list(range(len(structs.structs)))
    vertex_entry = IRGpuEntry(
        name="placeCorner",
        c_name="placeCorner__gpu",
        symbol="btrc_placeCorner",
        stage=IRGpuStage.VERTEX,
        function_index=0,
        functions=[0],
        structs=every_struct,
        uniform_struct=vertex_block.struct_name,
        resources=[uniform_resource(vertex_block)],
        inputs=attributes,
        outputs=varyings,
        vertex_buffers=[
            IRGpuVertexBuffer(struct_name="Corner", stride=32, per_instance=False),
            IRGpuVertexBuffer(struct_name="Placement", stride=16, per_instance=True),
        ],
        interface_hash=0x9E3779B97F4A7C15,
    )
    pixel_entry = IRGpuEntry(
        name="shadePixel",
        c_name="shadePixel__gpu",
        symbol="btrc_shadePixel",
        stage=IRGpuStage.PIXEL,
        function_index=1,
        functions=[1],
        structs=every_struct,
        uniform_struct=pixel_block.struct_name,
        resources=[
            uniform_resource(pixel_block),
            texture_resource("albedo", 1, IRGpuResourceKind.SAMPLED_TEXTURE),
            texture_resource("detail", 3, IRGpuResourceKind.TEXTURE),
            sampler_resource("detailSampler", 4),
            buffer_resource("palette", 5, FLOAT4),
        ],
        inputs=varyings,
        outputs=[
            IRGpuInterfaceField(name="color", type=FLOAT4, role=IRGpuInterfaceRole.COLOR, location=0, field_index=0)
        ],
        interface_hash=0x9E3779B97F4A7C15,
    )
    marked_entry = IRGpuEntry(
        name="markPixel",
        c_name="markPixel__gpu",
        symbol="btrc_markPixel",
        stage=IRGpuStage.PIXEL,
        function_index=2,
        functions=[2],
        structs=every_struct,
        inputs=varyings,
        outputs=[
            IRGpuInterfaceField(name="color", type=FLOAT4, role=IRGpuInterfaceRole.COLOR, location=0, field_index=0),
            IRGpuInterfaceField(
                name="identifier", type=UINT4, role=IRGpuInterfaceRole.COLOR, location=1, field_index=1
            ),
        ],
        interface_hash=0x9E3779B97F4A7C15,
    )
    volumes_entry = compute_entry(
        "sampleVolumes",
        3,
        structs,
        block=sample_block.struct_name,
        resources=[
            uniform_resource(sample_block),
            texture_resource("layers", 1, IRGpuResourceKind.SAMPLED_TEXTURE, dimension=2),
            texture_resource("volume", 3, IRGpuResourceKind.SAMPLED_TEXTURE, dimension=3),
            texture_resource("target", 5, IRGpuResourceKind.STORAGE_TEXTURE, format=FORMAT_R32_FLOAT),
        ],
    )
    module = IRGpuModule(
        structs=structs.structs,
        functions=[vertex.function, pixel.function, marked.function, volumes.function],
        entries=[vertex_entry, pixel_entry, marked_entry, volumes_entry],
    )
    return GpuFixture("render", module, {"sampleVolumes": ("ImageQuery",)})


def fixtures() -> list[GpuFixture]:
    return [
        elementwise_module(),
        texture_module(),
        shared_memory_module(),
        atomic_module(),
        storage_types_module(),
        control_flow_module(),
        math_module(),
        render_module(),
    ]


def entries() -> list[tuple[str, IRGpuModule, IRGpuEntry]]:
    """Every entry of every fixture, with a test id."""
    return [
        (f"{fixture.name}.{entry.name}", fixture.module, entry)
        for fixture in fixtures()
        for entry in fixture.module.entries
    ]
