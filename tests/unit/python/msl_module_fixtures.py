"""Hand-built ``IRGpuModule`` values for the MSL emitter and Metal driver tests.

The frontend that lowers ``@gpu`` functions is another slice's, so these
modules are written instruction by instruction with ``GpuFunctionBuilder``.
They are the shared test data of slice 3C: the emitter tests print them as
MSL, the parity test rebuilds them in btrc (``BtrcModuleSource``), and the
driver tests embed their MSL and descriptors in C (``MetalPayloadHeader``)
and run them on a Metal device.
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from src.compiler.python.backend.msl_emitter import MslEmitter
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

FEATURE_FLOAT16 = 1 << 0
FEATURE_BFLOAT16 = 1 << 1
FEATURE_INT64 = 1 << 2
FEATURE_STORAGE_8BIT = 1 << 3
FEATURE_STORAGE_16BIT = 1 << 4

FORMAT_RGBA8_UNORM = 3


class GpuTypes:
    """The IR types the fixtures use, by their dump spelling."""

    VOID = IRGpuType()
    BOOL = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.BOOL)
    U8 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.UINT8)
    I32 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.INT)
    U32 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.UINT)
    I64 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.INT64)
    U64 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.UINT64)
    F32 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.FLOAT)
    F16 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.FLOAT16)
    BF16 = IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.BFLOAT16)

    @classmethod
    def vector(cls, scalar: IRGpuType, width: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=scalar.scalar, rows=width)

    @classmethod
    def matrix(cls, size: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.MATRIX, scalar=IRGpuScalar.FLOAT, rows=size, columns=size)

    @classmethod
    def array(cls, element: IRGpuType, length: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.ARRAY, element=element, length=length)

    @classmethod
    def struct(cls, name: str) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=name)

    @classmethod
    def atomic(cls, scalar: IRGpuType) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.ATOMIC, scalar=scalar.scalar)

    @classmethod
    def hex_float(cls, value: float) -> str:
        """The canonical `const` text of a float: C99 hexadecimal, shortest form."""
        mantissa, exponent = float(value).hex().split("p")
        if "." in mantissa:
            mantissa = mantissa.rstrip("0").rstrip(".")
        return mantissa + "p" + exponent

    F32X2 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.FLOAT, rows=2)
    F32X3 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.FLOAT, rows=3)
    F32X4 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.FLOAT, rows=4)
    I32X2 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.INT, rows=2)
    I32X3 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.INT, rows=3)
    U32X3 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.UINT, rows=3)
    U32X4 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.UINT, rows=4)
    F32X3X3 = IRGpuType(kind=IRGpuTypeKind.MATRIX, scalar=IRGpuScalar.FLOAT, rows=3, columns=3)
    F32X4X4 = IRGpuType(kind=IRGpuTypeKind.MATRIX, scalar=IRGpuScalar.FLOAT, rows=4, columns=4)


class GpuLayout:
    """The canonical layout of section 2.6: the C11 layout of each type's twin."""

    _SCALAR_SIZES: ClassVar[dict[IRGpuScalar, int]] = {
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

    def __init__(self) -> None:
        self.structs: dict[str, IRGpuStruct] = {}

    def size_align(self, type: IRGpuType) -> tuple[int, int]:
        if type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.ATOMIC):
            size = self._SCALAR_SIZES[type.scalar]
            return size, size
        if type.kind is IRGpuTypeKind.VECTOR:
            return (8, 8) if type.rows == 2 else (16, 16)
        if type.kind is IRGpuTypeKind.MATRIX:
            return 16 * type.columns, 16
        if type.kind is IRGpuTypeKind.ARRAY:
            size, align = self.size_align(type.element)
            return size * type.length, align
        struct = self.structs[type.struct_name]
        return struct.size, struct.align

    def struct(
        self, name: str, fields: list[tuple[str, IRGpuType]], c_name: str = "", round_to: int = 1
    ) -> IRGpuStruct:
        offset = 0
        largest = 1
        laid_out = []
        for field_name, field_type in fields:
            size, align = self.size_align(field_type)
            offset = (offset + align - 1) // align * align
            laid_out.append(IRGpuField(name=field_name, type=field_type, offset=offset, size=size, align=align))
            offset += size
            largest = max(largest, align)
        size = (offset + largest - 1) // largest * largest
        size = (size + round_to - 1) // round_to * round_to
        struct = IRGpuStruct(name=name, fields=laid_out, size=size, align=largest, c_name=c_name or name)
        self.structs[name] = struct
        return struct


class GpuFunctionBuilder:
    """Appends instructions to one function, numbering values and labels."""

    def __init__(self, name: str, return_type: IRGpuType = GpuTypes.VOID, params=()) -> None:
        self.function = IRGpuFunction(
            name=name, return_type=return_type, params=[IRGpuSlot(name=n, type=t) for n, t in params]
        )
        self._open_ifs: list[IRGpuInstruction] = []

    def local(self, name: str, type: IRGpuType) -> int:
        self.function.locals.append(IRGpuSlot(name=name, type=type))
        return len(self.function.locals) - 1

    def value(self, op: IRGpuOp, type: IRGpuType, *operands: int, index: int = -1, text: str = "") -> int:
        self.function.value_count += 1
        self.function.instructions.append(
            IRGpuInstruction(
                op=op, result=self.function.value_count, type=type, operands=list(operands), index=index, text=text
            )
        )
        return self.function.value_count

    def run(self, op: IRGpuOp, *operands: int, index: int = -1, text: str = "", labels: int = 0) -> IRGpuInstruction:
        owned = []
        for _ in range(labels):
            self.function.label_count += 1
            owned.append(self.function.label_count)
        instruction = IRGpuInstruction(op=op, operands=list(operands), index=index, text=text, labels=owned)
        self.function.instructions.append(instruction)
        return instruction

    # Values.
    def const(self, type: IRGpuType, text: str) -> int:
        return self.value(IRGpuOp.CONST, type, text=text)

    def uint(self, number: int) -> int:
        return self.const(GpuTypes.U32, f"{number}u")

    def int(self, number: int) -> int:
        return self.const(GpuTypes.I32, str(number))

    def float(self, text: str) -> int:
        return self.const(GpuTypes.F32, text)

    def param(self, index: int) -> int:
        return self.value(IRGpuOp.PARAM, self.function.params[index].type, index=index)

    def input(self, name: str) -> int:
        type = GpuTypes.U32 if name in ("vertex_index", "instance_index") else GpuTypes.U32X3
        return self.value(IRGpuOp.INPUT, type, text=name)

    def op(self, op: IRGpuOp, type: IRGpuType, *operands: int) -> int:
        return self.value(op, type, *operands)

    def extract(self, type: IRGpuType, aggregate: int, index: int) -> int:
        return self.value(IRGpuOp.EXTRACT, type, aggregate, index=index)

    def builtin(self, name: str, type: IRGpuType, *operands: int) -> int:
        return self.value(IRGpuOp.BUILTIN, type, *operands, text=name)

    def call(self, function: int, type: IRGpuType, *operands: int) -> int:
        return self.value(IRGpuOp.CALL, type, *operands, index=function)

    # References.
    def local_ref(self, index: int) -> int:
        return self.value(IRGpuOp.REF_LOCAL, self.function.locals[index].type, index=index)

    def uniform_ref(self, field: int, type: IRGpuType) -> int:
        return self.value(IRGpuOp.REF_UNIFORM, type, index=field)

    def buffer_ref(self, slot: int, type: IRGpuType, element: int) -> int:
        return self.value(IRGpuOp.REF_BUFFER, type, element, index=slot)

    def shared_ref(self, number: int, type: IRGpuType, element: int) -> int:
        return self.value(IRGpuOp.REF_SHARED, type, element, index=number)

    def field_ref(self, type: IRGpuType, base: int, field: int) -> int:
        return self.value(IRGpuOp.REF_FIELD, type, base, index=field)

    def index_ref(self, type: IRGpuType, base: int, element: int) -> int:
        return self.value(IRGpuOp.REF_INDEX, type, base, element)

    def component_ref(self, type: IRGpuType, base: int, component: int) -> int:
        return self.value(IRGpuOp.REF_COMPONENT, type, base, index=component)

    def load(self, type: IRGpuType, reference: int) -> int:
        return self.value(IRGpuOp.LOAD, type, reference)

    def store(self, reference: int, value: int) -> None:
        self.run(IRGpuOp.STORE, reference, value)

    def load_local(self, index: int) -> int:
        return self.load(self.function.locals[index].type, self.local_ref(index))

    def store_local(self, index: int, value: int) -> None:
        self.store(self.local_ref(index), value)

    # Regions.
    def if_(self, condition: int) -> None:
        self._open_ifs.append(self.run(IRGpuOp.IF, condition, index=1, labels=3))

    def else_(self) -> None:
        self._open_ifs[-1].text = "else"
        self.run(IRGpuOp.ELSE)

    def end_if(self) -> None:
        opener = self._open_ifs.pop()
        if opener.text == "else":
            opener.text = ""
        else:
            # Without an else region the else label is the merge label.
            opener.labels[1] = opener.labels[2]
        self.run(IRGpuOp.END_IF)

    def loop(self) -> None:
        self.run(IRGpuOp.LOOP, index=1, labels=4)

    def end_loop(self) -> None:
        self.run(IRGpuOp.END_LOOP)

    def break_(self) -> None:
        self.run(IRGpuOp.BREAK)

    def continue_(self) -> None:
        self.run(IRGpuOp.CONTINUE)

    def switch(self, selector: int) -> None:
        self.run(IRGpuOp.SWITCH, selector, index=1, labels=1)

    def case(self, text: str) -> None:
        self.run(IRGpuOp.CASE, text=text, labels=1)

    def default(self) -> None:
        self.run(IRGpuOp.DEFAULT, labels=1)

    def switch_break(self) -> None:
        self.run(IRGpuOp.SWITCH_BREAK)

    def end_switch(self) -> None:
        self.run(IRGpuOp.END_SWITCH)

    def ret(self, value: int | None = None) -> None:
        if value is None:
            self.run(IRGpuOp.RETURN)
        else:
            self.run(IRGpuOp.RETURN, value)

    # The guard Stage 4 lowers for ElementIndex and PixelCoordinate kernels:
    # an invocation outside the dispatched extent returns at once.
    def element_guard(self) -> int:
        position = self.input("global_id")
        element = self.extract(GpuTypes.U32, position, 0)
        header = self.uniform_ref(0, GpuTypes.array(GpuTypes.U32, 4))
        count = self.load(GpuTypes.U32, self.index_ref(GpuTypes.U32, header, self.int(0)))
        self.if_(self.op(IRGpuOp.GE, GpuTypes.BOOL, element, count))
        self.ret()
        self.end_if()
        return element


class MslFixtures:
    """The hand-built modules, by name. Each call builds fresh records."""

    DISPATCH = ("btrc_dispatch", GpuTypes.array(GpuTypes.U32, 4))

    @classmethod
    def names(cls) -> list[str]:
        return [
            "saxpy",
            "textures",
            "shared",
            "histogram",
            "halves",
            "control",
            "helpers",
            "contraction",
            "lookup",
            "render",
            "layout",
            "coverage",
        ]

    @classmethod
    def module(cls, name: str) -> IRGpuModule:
        return getattr(cls, "_" + name)()

    @classmethod
    def all(cls) -> dict[str, IRGpuModule]:
        return {name: cls.module(name) for name in cls.names()}

    # The committed MSL of every fixture entry, `<module>.<entry>.metal`.
    GOLDEN_DIRECTORY = Path(__file__).resolve().parents[2] / "fixtures/gpu/msl"

    @classmethod
    def golden(cls, key: str) -> str:
        return (cls.GOLDEN_DIRECTORY / f"{key}.metal").read_text(encoding="utf-8")

    @classmethod
    def entries(cls) -> list[str]:
        """Every `module.entry` key, in fixture order."""
        return [name + "." + entry.name for name, module in cls.all().items() for entry in module.entries]

    @classmethod
    def language_versions(cls) -> dict[str, str]:
        versions = {}
        for name, module in cls.all().items():
            for entry in module.entries:
                versions[name + "." + entry.name] = MslEmitter.language_version(entry)
        return versions

    @classmethod
    def write_goldens(cls) -> None:
        """Regenerate the committed MSL after an intended change to the emitter or a fixture."""
        cls.GOLDEN_DIRECTORY.mkdir(parents=True, exist_ok=True)
        for stale in cls.GOLDEN_DIRECTORY.glob("*.metal"):
            stale.unlink()
        for key, text in cls.emitted().items():
            (cls.GOLDEN_DIRECTORY / f"{key}.metal").write_text(text, encoding="utf-8")

    @classmethod
    def emitted(cls) -> dict[str, str]:
        """The MSL of every entry of every fixture, keyed by `module.entry`."""
        texts = {}
        for name, module in cls.all().items():
            for entry in module.entries:
                texts[name + "." + entry.name] = MslEmitter.emit(module, entry)
        return texts

    @classmethod
    def _compute_entry(
        cls,
        module: IRGpuModule,
        name: str,
        function: IRGpuFunction,
        uniforms: IRGpuStruct | None,
        resources: list[IRGpuResource],
        shape: IRGpuDispatchShape,
        workgroup: tuple[int, int, int],
        features: int = 0,
        helpers: tuple[int, ...] = (),
    ) -> IRGpuEntry:
        module.functions.append(function)
        index = len(module.functions) - 1
        bound = list(resources)
        if uniforms is not None:
            block = IRGpuResource(
                name="uniforms",
                slot=0,
                kind=IRGpuResourceKind.UNIFORM_BLOCK,
                access=IRGpuAccess.READ,
                element=GpuTypes.struct(uniforms.name),
            )
            bound.insert(0, block)
        entry = IRGpuEntry(
            name=name,
            c_name=name + "__gpu",
            symbol="btrc_" + name,
            stage=IRGpuStage.COMPUTE,
            function_index=index,
            functions=[*helpers, index],
            structs=list(range(len(module.structs))),
            uniform_struct="" if uniforms is None else uniforms.name,
            resources=bound,
            dispatch_shape=shape,
            workgroup_size=workgroup,
            required_features=features,
        )
        module.entries.append(entry)
        return entry

    @classmethod
    def _buffer(
        cls, name: str, slot: int, access: IRGpuAccess, element: IRGpuType, indexed: bool = True
    ) -> IRGpuResource:
        return IRGpuResource(
            name=name, slot=slot, kind=IRGpuResourceKind.BUFFER, access=access, element=element, element_indexed=indexed
        )

    @classmethod
    def _texture(
        cls,
        name: str,
        slot: int,
        kind: IRGpuResourceKind,
        access: IRGpuAccess = IRGpuAccess.READ,
        dimension: int = 1,
        sample: IRGpuScalar = IRGpuScalar.FLOAT,
        format: int = 0,
    ) -> IRGpuResource:
        return IRGpuResource(
            name=name, slot=slot, kind=kind, access=access, dimension=dimension, sample_type=sample, format=format
        )

    # ------------------------------------------------------------------
    # Element-wise compute over a read and a read-write buffer, with a
    # uniform struct: y[i] = scale.factor * x[i] + y[i] + scale.offset.z.
    # ------------------------------------------------------------------
    @classmethod
    def _saxpy(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        scale = layout.struct("Scale", [("factor", t.F32), ("offset", t.F32X3)])
        uniforms = layout.struct(
            "saxpy_GpuUniforms",
            [cls.DISPATCH, ("btrc_length_y", t.U32), ("scale", t.struct("Scale"))],
            c_name="saxpy__gpu__GpuUniforms",
            round_to=16,
        )
        module = IRGpuModule(structs=[scale, uniforms])
        f = GpuFunctionBuilder("saxpy")
        element = f.element_guard()
        x = f.load(t.F32, f.buffer_ref(1, t.F32, element))
        target = f.buffer_ref(2, t.F32, element)
        y = f.load(t.F32, target)
        block = f.uniform_ref(2, t.struct("Scale"))
        factor = f.load(t.F32, f.field_ref(t.F32, block, 0))
        scaled = f.op(IRGpuOp.MUL, t.F32, factor, x)
        summed = f.op(IRGpuOp.ADD, t.F32, scaled, y)
        offset = f.load(t.F32, f.component_ref(t.F32, f.field_ref(t.F32X3, block, 1), 2))
        f.store(target, f.op(IRGpuOp.ADD, t.F32, summed, offset))
        f.ret()
        cls._compute_entry(
            module,
            "saxpy",
            f.function,
            uniforms,
            [cls._buffer("x", 1, IRGpuAccess.READ, t.F32), cls._buffer("y", 2, IRGpuAccess.READ_WRITE, t.F32)],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # A 2D texture kernel: target = (1 - source.rgb) * gain, with the alpha
    # of a sampled texture read at the texel centre.
    # ------------------------------------------------------------------
    @classmethod
    def _textures(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.struct(
            "invert_GpuUniforms", [cls.DISPATCH, ("gain", t.F32)], c_name="invert__gpu__GpuUniforms", round_to=16
        )
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("invert")
        position = f.input("global_id")
        column = f.extract(t.U32, position, 0)
        row = f.extract(t.U32, position, 1)
        header = f.uniform_ref(0, t.array(t.U32, 4))
        width = f.load(t.U32, f.index_ref(t.U32, header, f.int(0)))
        height = f.load(t.U32, f.index_ref(t.U32, header, f.int(1)))
        outside = f.op(
            IRGpuOp.LOGICAL_OR,
            t.BOOL,
            f.op(IRGpuOp.GE, t.BOOL, column, width),
            f.op(IRGpuOp.GE, t.BOOL, row, height),
        )
        f.if_(outside)
        f.ret()
        f.end_if()
        signed_column = f.op(IRGpuOp.CONVERT, t.I32, column)
        signed_row = f.op(IRGpuOp.CONVERT, t.I32, row)
        texel = f.value(IRGpuOp.TEXTURE_LOAD, t.F32X4, signed_column, signed_row, index=1)
        size = f.value(IRGpuOp.TEXTURE_SIZE, t.I32X2, index=1)
        half = f.float("0x1p-1")
        u = f.op(
            IRGpuOp.DIV,
            t.F32,
            f.op(IRGpuOp.ADD, t.F32, f.op(IRGpuOp.CONVERT, t.F32, column), half),
            f.op(IRGpuOp.CONVERT, t.F32, f.extract(t.I32, size, 0)),
        )
        v = f.op(
            IRGpuOp.DIV,
            t.F32,
            f.op(IRGpuOp.ADD, t.F32, f.op(IRGpuOp.CONVERT, t.F32, row), half),
            f.op(IRGpuOp.CONVERT, t.F32, f.extract(t.I32, size, 1)),
        )
        uv = f.op(IRGpuOp.CONSTRUCT, t.F32X2, u, v)
        sampled = f.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uv, f.float("0x0p+0"), index=3, text="4")
        ones = f.op(IRGpuOp.SPLAT, t.F32X4, f.float("0x1p+0"))
        inverted = f.op(IRGpuOp.SUB, t.F32X4, ones, texel)
        gain = f.load(t.F32, f.uniform_ref(1, t.F32))
        scaled = f.op(IRGpuOp.MUL, t.F32X4, inverted, f.op(IRGpuOp.SPLAT, t.F32X4, gain))
        color = f.value(IRGpuOp.SWIZZLE, t.F32X3, scaled, text="xyz")
        result = f.op(
            IRGpuOp.CONSTRUCT,
            t.F32X4,
            f.extract(t.F32, color, 0),
            f.extract(t.F32, color, 1),
            f.extract(t.F32, color, 2),
            f.extract(t.F32, sampled, 3),
        )
        f.run(IRGpuOp.TEXTURE_STORE, signed_column, signed_row, result, index=2)
        f.ret()
        cls._compute_entry(
            module,
            "invert",
            f.function,
            uniforms,
            [
                cls._texture("source", 1, IRGpuResourceKind.TEXTURE),
                cls._texture(
                    "target", 2, IRGpuResourceKind.STORAGE_TEXTURE, IRGpuAccess.WRITE, format=FORMAT_RGBA8_UNORM
                ),
                cls._texture("overlay", 3, IRGpuResourceKind.SAMPLED_TEXTURE),
            ],
            IRGpuDispatchShape.PIXELS,
            (8, 8, 1),
        )
        return module

    # ------------------------------------------------------------------
    # SharedMemory with a workgroup barrier: every workgroup of 64 reverses
    # its slice of the buffer through the shared tile.
    # ------------------------------------------------------------------
    @classmethod
    def _shared(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.struct(
            "reverseTiles_GpuUniforms",
            [cls.DISPATCH, ("btrc_length_values", t.U32)],
            c_name="reverseTiles__gpu__GpuUniforms",
            round_to=16,
        )
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("reverseTiles")
        element = f.extract(t.U32, f.input("global_id"), 0)
        local = f.extract(t.U32, f.input("local_id"), 0)
        length = f.load(t.U32, f.uniform_ref(1, t.U32))
        inside = f.op(IRGpuOp.LT, t.BOOL, element, length)
        f.if_(inside)
        f.store(f.shared_ref(0, t.F32, local), f.load(t.F32, f.buffer_ref(1, t.F32, element)))
        f.else_()
        f.store(f.shared_ref(0, t.F32, local), f.float("0x0p+0"))
        f.end_if()
        f.run(IRGpuOp.BARRIER)
        mirrored = f.op(IRGpuOp.SUB, t.U32, f.uint(63), local)
        value = f.load(t.F32, f.shared_ref(0, t.F32, mirrored))
        f.if_(inside)
        f.store(f.buffer_ref(1, t.F32, element), value)
        f.end_if()
        f.ret()
        entry = cls._compute_entry(
            module,
            "reverseTiles",
            f.function,
            uniforms,
            [cls._buffer("values", 1, IRGpuAccess.READ_WRITE, t.F32, indexed=False)],
            IRGpuDispatchShape.GROUPS,
            (64, 1, 1),
        )
        entry.shared.append(IRGpuSharedMemory(name="tile", element=t.F32, length=64))
        return module

    # ------------------------------------------------------------------
    # Atomic<uint> histogram: bins[samples[i] % bins.length] += 1.
    # ------------------------------------------------------------------
    @classmethod
    def _histogram(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.struct(
            "histogram_GpuUniforms",
            [cls.DISPATCH, ("btrc_length_bins", t.U32)],
            c_name="histogram__gpu__GpuUniforms",
            round_to=16,
        )
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("histogram")
        element = f.element_guard()
        sample = f.load(t.U32, f.buffer_ref(1, t.U32, element))
        count = f.load(t.U32, f.uniform_ref(1, t.U32))
        zero = f.uint(0)
        empty = f.op(IRGpuOp.EQ, t.BOOL, count, zero)
        divisor = f.op(IRGpuOp.SELECT, t.U32, empty, f.uint(1), count)
        bucket = f.op(IRGpuOp.SELECT, t.U32, empty, zero, f.op(IRGpuOp.REM, t.U32, sample, divisor))
        f.if_(f.op(IRGpuOp.LT, t.BOOL, bucket, count))
        f.value(IRGpuOp.ATOMIC_UPDATE, t.U32, f.buffer_ref(2, t.atomic(t.U32), bucket), f.uint(1), text="add")
        f.end_if()
        f.ret()
        cls._compute_entry(
            module,
            "histogram",
            f.function,
            uniforms,
            [
                cls._buffer("samples", 1, IRGpuAccess.READ, t.U32),
                cls._buffer("bins", 2, IRGpuAccess.READ_WRITE, t.atomic(t.U32), indexed=False),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # Float16 and BFloat16 storage: one kernel stores floats into both, the
    # other reads both back and adds them.
    # ------------------------------------------------------------------
    @classmethod
    def _halves(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        pack_uniforms = layout.struct(
            "packHalves_GpuUniforms", [cls.DISPATCH], c_name="packHalves__gpu__GpuUniforms", round_to=16
        )
        unpack_uniforms = layout.struct(
            "unpackHalves_GpuUniforms", [cls.DISPATCH], c_name="unpackHalves__gpu__GpuUniforms", round_to=16
        )
        module = IRGpuModule(structs=[pack_uniforms, unpack_uniforms])
        features = FEATURE_FLOAT16 | FEATURE_BFLOAT16 | FEATURE_STORAGE_16BIT

        pack = GpuFunctionBuilder("packHalves")
        element = pack.element_guard()
        source = pack.load(t.F32, pack.buffer_ref(1, t.F32, element))
        pack.store(pack.buffer_ref(2, t.F16, element), pack.op(IRGpuOp.CONVERT, t.F16, source))
        pack.store(pack.buffer_ref(3, t.BF16, element), pack.op(IRGpuOp.CONVERT, t.BF16, source))
        pack.ret()
        packed = cls._compute_entry(
            module,
            "packHalves",
            pack.function,
            pack_uniforms,
            [
                cls._buffer("source", 1, IRGpuAccess.READ, t.F32),
                cls._buffer("halves", 2, IRGpuAccess.READ_WRITE, t.F16),
                cls._buffer("brains", 3, IRGpuAccess.READ_WRITE, t.BF16),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
            features,
        )
        packed.structs = [0]

        unpack = GpuFunctionBuilder("unpackHalves")
        element = unpack.element_guard()
        half = unpack.op(IRGpuOp.CONVERT, t.F32, unpack.load(t.F16, unpack.buffer_ref(1, t.F16, element)))
        brain = unpack.op(IRGpuOp.CONVERT, t.F32, unpack.load(t.BF16, unpack.buffer_ref(2, t.BF16, element)))
        unpack.store(unpack.buffer_ref(3, t.F32, element), unpack.op(IRGpuOp.ADD, t.F32, half, brain))
        unpack.ret()
        unpacked = cls._compute_entry(
            module,
            "unpackHalves",
            unpack.function,
            unpack_uniforms,
            [
                cls._buffer("halves", 1, IRGpuAccess.READ, t.F16),
                cls._buffer("brains", 2, IRGpuAccess.READ, t.BF16),
                cls._buffer("wide", 3, IRGpuAccess.READ_WRITE, t.F32),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
            features,
        )
        unpacked.structs = [1]
        return module

    # ------------------------------------------------------------------
    # Structured if, loop and switch: Collatz step counts, then a bonus by
    # the element's index modulo four.
    # ------------------------------------------------------------------
    @classmethod
    def _control(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.struct("collatz_GpuUniforms", [cls.DISPATCH], c_name="collatz__gpu__GpuUniforms", round_to=16)
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("collatz")
        number = f.local("number", t.U32)
        steps = f.local("steps", t.U32)
        element = f.element_guard()
        f.store_local(number, f.load(t.U32, f.buffer_ref(1, t.U32, element)))
        f.store_local(steps, f.uint(0))
        f.loop()
        current = f.load_local(number)
        f.if_(f.op(IRGpuOp.LE, t.BOOL, current, f.uint(1)))
        f.break_()
        f.end_if()
        taken = f.op(IRGpuOp.ADD, t.U32, f.load_local(steps), f.uint(1))
        f.store_local(steps, taken)
        f.if_(f.op(IRGpuOp.GE, t.BOOL, taken, f.uint(1000)))
        f.break_()
        f.end_if()
        even = f.op(IRGpuOp.EQ, t.BOOL, f.op(IRGpuOp.BIT_AND, t.U32, current, f.uint(1)), f.uint(0))
        f.if_(even)
        f.store_local(number, f.op(IRGpuOp.SHR, t.U32, current, f.uint(1)))
        f.continue_()
        f.end_if()
        tripled = f.op(IRGpuOp.MUL, t.U32, current, f.uint(3))
        f.store_local(number, f.op(IRGpuOp.ADD, t.U32, tripled, f.uint(1)))
        f.end_loop()
        f.switch(f.op(IRGpuOp.REM, t.U32, element, f.uint(4)))
        f.case("0")
        f.switch_break()
        f.case("1,2")
        f.store_local(steps, f.op(IRGpuOp.ADD, t.U32, f.load_local(steps), f.uint(100)))
        f.case("3")
        f.if_(f.op(IRGpuOp.GT, t.BOOL, f.load_local(steps), f.uint(50)))
        f.store_local(steps, f.uint(7))
        f.else_()
        f.store_local(steps, f.op(IRGpuOp.ADD, t.U32, f.load_local(steps), f.uint(1000)))
        f.end_if()
        f.default()
        f.end_switch()
        f.store(f.buffer_ref(1, t.U32, element), f.load_local(steps))
        f.ret()
        cls._compute_entry(
            module,
            "collatz",
            f.function,
            uniforms,
            [cls._buffer("values", 1, IRGpuAccess.READ_WRITE, t.U32)],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # Helper functions: values[i] = square(values[i]) + float(hash(i) & 255),
    # where the hash is signed arithmetic that wraps.
    # ------------------------------------------------------------------
    @classmethod
    def _helpers(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.struct(
            "applyPoly_GpuUniforms", [cls.DISPATCH], c_name="applyPoly__gpu__GpuUniforms", round_to=16
        )
        module = IRGpuModule(structs=[uniforms])

        square = GpuFunctionBuilder("square", t.F32, [("x", t.F32)])
        x = square.param(0)
        square.ret(square.op(IRGpuOp.MUL, t.F32, x, x))
        module.functions.append(square.function)

        poly = GpuFunctionBuilder("poly", t.F32, [("x", t.F32), ("seed", t.I32)])
        mixed = poly.local("mixed", t.I32)
        seed = poly.param(1)
        scaled = poly.op(IRGpuOp.MUL, t.I32, seed, poly.int(1664525))
        poly.store_local(mixed, poly.op(IRGpuOp.ADD, t.I32, scaled, poly.int(1013904223)))
        low = poly.op(IRGpuOp.BIT_AND, t.I32, poly.load_local(mixed), poly.int(255))
        squared = poly.call(0, t.F32, poly.param(0))
        poly.ret(poly.op(IRGpuOp.ADD, t.F32, squared, poly.op(IRGpuOp.CONVERT, t.F32, low)))
        module.functions.append(poly.function)

        f = GpuFunctionBuilder("applyPoly")
        element = f.element_guard()
        target = f.buffer_ref(1, t.F32, element)
        f.store(target, f.call(1, t.F32, f.load(t.F32, target), f.op(IRGpuOp.CONVERT, t.I32, element)))
        f.ret()
        cls._compute_entry(
            module,
            "applyPoly",
            f.function,
            uniforms,
            [cls._buffer("values", 1, IRGpuAccess.READ_WRITE, t.F32)],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
            helpers=(0, 1),
        )
        return module

    # ------------------------------------------------------------------
    # Contraction: `a * b + c` must be two rounded operations and only `fma`
    # fuses (section 4.4).
    # ------------------------------------------------------------------
    @classmethod
    def _contraction(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.struct("mulAdd_GpuUniforms", [cls.DISPATCH], c_name="mulAdd__gpu__GpuUniforms", round_to=16)
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("mulAdd")
        element = f.element_guard()
        a = f.load(t.F32, f.buffer_ref(1, t.F32, element))
        b = f.load(t.F32, f.buffer_ref(2, t.F32, element))
        c = f.load(t.F32, f.buffer_ref(3, t.F32, element))
        product = f.op(IRGpuOp.MUL, t.F32, a, b)
        f.store(f.buffer_ref(4, t.F32, element), f.op(IRGpuOp.ADD, t.F32, product, c))
        f.store(f.buffer_ref(5, t.F32, element), f.builtin("fma", t.F32, a, b, c))
        f.ret()
        cls._compute_entry(
            module,
            "mulAdd",
            f.function,
            uniforms,
            [
                cls._buffer("a", 1, IRGpuAccess.READ, t.F32),
                cls._buffer("b", 2, IRGpuAccess.READ, t.F32),
                cls._buffer("c", 3, IRGpuAccess.READ, t.F32),
                cls._buffer("separate", 4, IRGpuAccess.READ_WRITE, t.F32),
                cls._buffer("fused", 5, IRGpuAccess.READ_WRITE, t.F32),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # A uniform block larger than Metal copies inline (8 KiB of table):
    # values[i] = table[i % 2048].
    # ------------------------------------------------------------------
    @classmethod
    def _lookup(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        table = t.array(t.F32, 2048)
        uniforms = layout.struct(
            "tableLookup_GpuUniforms",
            [cls.DISPATCH, ("table", table)],
            c_name="tableLookup__gpu__GpuUniforms",
            round_to=16,
        )
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("tableLookup")
        element = f.element_guard()
        wrapped = f.op(IRGpuOp.REM, t.U32, element, f.uint(2048))
        value = f.load(t.F32, f.index_ref(t.F32, f.uniform_ref(1, table), wrapped))
        f.store(f.buffer_ref(1, t.F32, element), value)
        f.ret()
        cls._compute_entry(
            module,
            "tableLookup",
            f.function,
            uniforms,
            [cls._buffer("values", 1, IRGpuAccess.READ_WRITE, t.F32)],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # A vertex and pixel pair: per-vertex and per-instance vertex buffers, a
    # `@flat` varying, a sampled texture, and a second pixel entry with two
    # color targets and a discard.
    # ------------------------------------------------------------------
    @classmethod
    def _render(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        vertex = layout.struct("Vertex", [("position", t.F32X2), ("uv", t.F32X2)])
        instance = layout.struct("Instance", [("offset", t.F32X2)])
        corner = layout.struct("Corner", [("position", t.F32X4), ("uv", t.F32X2), ("tint", t.I32)])
        targets = layout.struct("Targets", [("color", t.F32X4), ("ids", t.U32X4)])
        place_uniforms = layout.struct(
            "placeCorner_GpuUniforms",
            [("transform", t.F32X4X4), ("depth", t.F32)],
            c_name="placeCorner__gpu__GpuUniforms",
            round_to=16,
        )
        color_uniforms = layout.struct(
            "colorCorner_GpuUniforms",
            [("tints", t.array(t.F32X4, 2))],
            c_name="colorCorner__gpu__GpuUniforms",
            round_to=16,
        )
        module = IRGpuModule(structs=[vertex, instance, corner, targets, place_uniforms, color_uniforms])
        varyings = [
            ("position", t.F32X4, IRGpuInterfaceRole.POSITION, 0, 0),
            ("uv", t.F32X2, IRGpuInterfaceRole.VARYING, 0, 1),
            ("tint", t.I32, IRGpuInterfaceRole.FLAT, 1, 2),
        ]

        place = GpuFunctionBuilder(
            "placeCorner", t.struct("Corner"), [("vertex", t.struct("Vertex")), ("instance", t.struct("Instance"))]
        )
        input_vertex = place.param(0)
        input_instance = place.param(1)
        scale = place.op(IRGpuOp.CONSTRUCT, t.F32X2, place.float("0x1p-1"), place.float("0x1p+0"))
        scaled = place.op(IRGpuOp.MUL, t.F32X2, place.extract(t.F32X2, input_vertex, 0), scale)
        moved = place.op(IRGpuOp.ADD, t.F32X2, scaled, place.extract(t.F32X2, input_instance, 0))
        depth = place.load(t.F32, place.uniform_ref(1, t.F32))
        local = place.op(
            IRGpuOp.CONSTRUCT,
            t.F32X4,
            place.extract(t.F32, moved, 0),
            place.extract(t.F32, moved, 1),
            depth,
            place.float("0x1p+0"),
        )
        transform = place.load(t.F32X4X4, place.uniform_ref(0, t.F32X4X4))
        clip = place.op(IRGpuOp.MAT_MUL, t.F32X4, transform, local)
        tint = place.op(IRGpuOp.CONVERT, t.I32, place.input("instance_index"))
        place.ret(place.op(IRGpuOp.CONSTRUCT, t.struct("Corner"), clip, place.extract(t.F32X2, input_vertex, 1), tint))
        module.functions.append(place.function)
        module.entries.append(
            IRGpuEntry(
                name="placeCorner",
                c_name="placeCorner__gpu",
                symbol="btrc_placeCorner",
                stage=IRGpuStage.VERTEX,
                function_index=0,
                functions=[0],
                structs=[0, 1, 2, 4],
                uniform_struct=place_uniforms.name,
                resources=[
                    IRGpuResource(
                        name="uniforms",
                        slot=0,
                        kind=IRGpuResourceKind.UNIFORM_BLOCK,
                        access=IRGpuAccess.READ,
                        element=t.struct(place_uniforms.name),
                    )
                ],
                inputs=[
                    IRGpuInterfaceField("position", t.F32X2, IRGpuInterfaceRole.ATTRIBUTE, 0, 0, 0, 0),
                    IRGpuInterfaceField("uv", t.F32X2, IRGpuInterfaceRole.ATTRIBUTE, 1, 1, 0, 8),
                    IRGpuInterfaceField("offset", t.F32X2, IRGpuInterfaceRole.ATTRIBUTE, 2, 0, 1, 0),
                ],
                outputs=[
                    IRGpuInterfaceField(name, type, role, location, index)
                    for name, type, role, location, index in varyings
                ],
                vertex_buffers=[IRGpuVertexBuffer("Vertex", 16, False), IRGpuVertexBuffer("Instance", 8, True)],
                interface_hash=0x3C0FFEE5,
            )
        )

        shade = GpuFunctionBuilder("keepLeft", t.F32X2, [("uv", t.F32X2)])
        uv = shade.param(0)
        shade.if_(shade.op(IRGpuOp.GT, t.BOOL, shade.extract(t.F32, uv, 0), shade.float("0x1.8p-1")))
        shade.run(IRGpuOp.DISCARD)
        shade.end_if()
        shade.ret(uv)
        module.functions.append(shade.function)

        color = GpuFunctionBuilder("colorCorner", t.F32X4, [("corner", t.struct("Corner"))])
        input_corner = color.param(0)
        sampled = color.value(
            IRGpuOp.TEXTURE_SAMPLE, t.F32X4, color.extract(t.F32X2, input_corner, 1), index=1, text="2"
        )
        tints = color.uniform_ref(0, t.array(t.F32X4, 2))
        chosen = color.load(t.F32X4, color.index_ref(t.F32X4, tints, color.extract(t.I32, input_corner, 2)))
        color.ret(color.op(IRGpuOp.MUL, t.F32X4, sampled, chosen))
        module.functions.append(color.function)
        image = cls._texture("image", 1, IRGpuResourceKind.SAMPLED_TEXTURE)
        module.entries.append(
            IRGpuEntry(
                name="colorCorner",
                c_name="colorCorner__gpu",
                symbol="btrc_colorCorner",
                stage=IRGpuStage.PIXEL,
                function_index=2,
                functions=[2],
                structs=[2, 5],
                uniform_struct=color_uniforms.name,
                resources=[
                    IRGpuResource(
                        name="uniforms",
                        slot=0,
                        kind=IRGpuResourceKind.UNIFORM_BLOCK,
                        access=IRGpuAccess.READ,
                        element=t.struct(color_uniforms.name),
                    ),
                    image,
                ],
                inputs=[
                    IRGpuInterfaceField(name, type, role, location, index)
                    for name, type, role, location, index in varyings
                ],
                outputs=[IRGpuInterfaceField("color", t.F32X4, IRGpuInterfaceRole.COLOR, 0, 0)],
                interface_hash=0x3C0FFEE5,
            )
        )

        split = GpuFunctionBuilder("splitTargets", t.struct("Targets"), [("corner", t.struct("Corner"))])
        input_corner = split.param(0)
        kept = split.call(1, t.F32X2, split.extract(t.F32X2, input_corner, 1))
        shaded = split.op(
            IRGpuOp.CONSTRUCT,
            t.F32X4,
            split.extract(t.F32, kept, 0),
            split.extract(t.F32, kept, 1),
            split.float("0x0p+0"),
            split.float("0x1p+0"),
        )
        pixel = split.extract(t.F32X4, input_corner, 0)
        ids = split.op(
            IRGpuOp.CONSTRUCT,
            t.U32X4,
            split.op(IRGpuOp.CONVERT, t.U32, split.extract(t.F32, pixel, 0)),
            split.op(IRGpuOp.CONVERT, t.U32, split.extract(t.F32, pixel, 1)),
            split.op(IRGpuOp.CONVERT, t.U32, split.extract(t.I32, input_corner, 2)),
            split.uint(9),
        )
        split.ret(split.op(IRGpuOp.CONSTRUCT, t.struct("Targets"), shaded, ids))
        module.functions.append(split.function)
        module.entries.append(
            IRGpuEntry(
                name="splitTargets",
                c_name="splitTargets__gpu",
                symbol="btrc_splitTargets",
                stage=IRGpuStage.PIXEL,
                function_index=3,
                functions=[1, 3],
                structs=[2, 3],
                inputs=[
                    IRGpuInterfaceField(name, type, role, location, index)
                    for name, type, role, location, index in varyings
                ],
                outputs=[
                    IRGpuInterfaceField("color", t.F32X4, IRGpuInterfaceRole.COLOR, 0, 0),
                    IRGpuInterfaceField("ids", t.U32X4, IRGpuInterfaceRole.COLOR, 1, 1),
                ],
                interface_hash=0x3C0FFEE5,
            )
        )
        return module

    # ------------------------------------------------------------------
    # Struct layout: a kernel writes a marker into every field of two buffer
    # elements, and the host finds each marker at its IRGpuStruct offset.
    # ------------------------------------------------------------------
    @classmethod
    def _layout(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        inner = layout.struct("Inner", [("anchor", t.F32X3), ("tag", t.U8)])
        record = layout.struct(
            "Record",
            [
                ("flag", t.BOOL),
                ("byte", t.U8),
                ("narrow", t.F16),
                ("count", t.I32),
                ("direction", t.F32X3),
                ("weight", t.F32),
                ("point", t.F32X2),
                ("big", t.I64),
                ("basis", t.F32X3X3),
                ("samples", t.array(t.F32, 3)),
                ("inner", t.struct("Inner")),
                ("mask", t.U32X4),
                ("brain", t.BF16),
                ("camera", t.F32X4X4),
                ("cell", t.I32X2),
            ],
        )
        uniforms = layout.struct(
            "markRecords_GpuUniforms", [cls.DISPATCH], c_name="markRecords__gpu__GpuUniforms", round_to=16
        )
        module = IRGpuModule(structs=[inner, record, uniforms])
        f = GpuFunctionBuilder("markRecords")
        element = f.element_guard()
        target = f.buffer_ref(1, t.struct("Record"), element)
        base = f.op(IRGpuOp.CONVERT, t.F32, f.op(IRGpuOp.MUL, t.U32, element, f.uint(100)))

        def marker(offset: int) -> int:
            return f.op(IRGpuOp.ADD, t.F32, base, f.float(t.hex_float(offset)))

        f.store(f.field_ref(t.BOOL, target, 0), f.const(t.BOOL, "true"))
        f.store(f.field_ref(t.U8, target, 1), f.op(IRGpuOp.CONVERT, t.U8, marker(2)))
        f.store(f.field_ref(t.F16, target, 2), f.op(IRGpuOp.CONVERT, t.F16, marker(3)))
        f.store(f.field_ref(t.I32, target, 3), f.op(IRGpuOp.CONVERT, t.I32, marker(4)))
        f.store(f.field_ref(t.F32X3, target, 4), f.op(IRGpuOp.CONSTRUCT, t.F32X3, marker(5), marker(6), marker(7)))
        f.store(f.field_ref(t.F32, target, 5), marker(8))
        f.store(f.field_ref(t.F32X2, target, 6), f.op(IRGpuOp.CONSTRUCT, t.F32X2, marker(9), marker(10)))
        f.store(f.field_ref(t.I64, target, 7), f.op(IRGpuOp.CONVERT, t.I64, marker(11)))
        basis = f.field_ref(t.F32X3X3, target, 8)
        for column in range(3):
            f.store(
                f.index_ref(t.F32X3, basis, f.int(column)),
                f.op(IRGpuOp.SPLAT, t.F32X3, marker(12 + column)),
            )
        samples = f.field_ref(t.array(t.F32, 3), target, 9)
        f.store(samples, f.op(IRGpuOp.CONSTRUCT, t.array(t.F32, 3), marker(15), marker(16), marker(17)))
        inner_ref = f.field_ref(t.struct("Inner"), target, 10)
        f.store(f.field_ref(t.F32X3, inner_ref, 0), f.op(IRGpuOp.SPLAT, t.F32X3, marker(18)))
        f.store(f.field_ref(t.U8, inner_ref, 1), f.op(IRGpuOp.CONVERT, t.U8, marker(19)))
        f.store(
            f.field_ref(t.U32X4, target, 11),
            f.op(IRGpuOp.SPLAT, t.U32X4, f.op(IRGpuOp.CONVERT, t.U32, marker(20))),
        )
        f.store(f.field_ref(t.BF16, target, 12), f.op(IRGpuOp.CONVERT, t.BF16, marker(21)))
        camera = f.field_ref(t.F32X4X4, target, 13)
        for column in range(4):
            f.store(
                f.index_ref(t.F32X4, camera, f.int(column)),
                f.op(IRGpuOp.SPLAT, t.F32X4, marker(22 + column)),
            )
        f.store(
            f.field_ref(t.I32X2, target, 14),
            f.op(IRGpuOp.SPLAT, t.I32X2, f.op(IRGpuOp.CONVERT, t.I32, marker(26))),
        )
        f.ret()
        cls._compute_entry(
            module,
            "markRecords",
            f.function,
            uniforms,
            [cls._buffer("records", 1, IRGpuAccess.READ_WRITE, t.struct("Record"))],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
            FEATURE_FLOAT16 | FEATURE_BFLOAT16 | FEATURE_INT64 | FEATURE_STORAGE_8BIT | FEATURE_STORAGE_16BIT,
        )
        return module

    # ------------------------------------------------------------------
    # Coverage: every opcode and built-in the other fixtures leave out. It is
    # compiled, not run.
    # ------------------------------------------------------------------
    @classmethod
    def _coverage(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        pair = layout.struct("Pair", [("weights", t.array(t.F32, 2)), ("on", t.BOOL), ("code", t.U8)])
        uniforms = layout.struct(
            "everything_GpuUniforms",
            [cls.DISPATCH, ("btrc_length_values", t.U32), ("camera", t.F32X4X4)],
            c_name="everything__gpu__GpuUniforms",
            round_to=16,
        )
        module = IRGpuModule(structs=[pair, uniforms])

        bump = GpuFunctionBuilder("bump", t.VOID, [("amount", t.F32)])
        bump.param(0)
        bump.ret()
        module.functions.append(bump.function)

        f = GpuFunctionBuilder("everything")
        grid = f.local("grid", t.array(t.F32, 2))
        packed = f.local("packed", t.struct("Pair"))
        position = f.input("global_id")
        f.input("group_id")
        element = f.extract(t.U32, position, 0)
        signed = f.op(IRGpuOp.CONVERT, t.I32, element)
        scalar = f.op(IRGpuOp.CONVERT, t.F32, element)
        vector = f.op(IRGpuOp.SPLAT, t.F32X3, scalar)
        integers = f.op(IRGpuOp.SPLAT, t.I32X3, signed)

        # Literals.
        f.const(t.BOOL, "false")
        f.const(t.U8, "200u")
        f.int(-2147483648)
        f.const(t.I64, "-9223372036854775808")
        wide = f.const(t.I64, "5000000000")
        f.const(t.U64, "18446744073709551615u")
        f.float("inf")
        f.float("-inf")
        f.float("nan")
        f.float("-0x0p+0")
        f.const(t.F16, "0x1.8p+0")
        f.const(t.BF16, "0x1p-2")

        # Operators.
        f.op(IRGpuOp.NEG, t.F32, scalar)
        f.op(IRGpuOp.NEG, t.I32, signed)
        f.op(IRGpuOp.NEG, t.I32X3, integers)
        truth = f.op(IRGpuOp.NOT, t.BOOL, f.const(t.BOOL, "true"))
        f.op(IRGpuOp.BIT_NOT, t.U32, element)
        f.op(IRGpuOp.SUB, t.I32, signed, f.int(7))
        f.op(IRGpuOp.ADD, t.I32X3, integers, integers)
        f.op(IRGpuOp.MUL, t.I64, wide, wide)
        f.op(IRGpuOp.DIV, t.F32, scalar, f.float("0x1p+1"))
        f.op(IRGpuOp.REM, t.F32, scalar, f.float("0x1.8p+1"))
        f.op(IRGpuOp.REM, t.I32, signed, f.int(3))
        f.op(IRGpuOp.BIT_OR, t.U32, element, f.uint(1))
        f.op(IRGpuOp.BIT_XOR, t.U32, element, f.uint(1))
        f.op(IRGpuOp.SHL, t.U32, element, f.uint(3))
        f.op(IRGpuOp.SHR, t.I32, signed, f.int(1))
        f.op(IRGpuOp.LOGICAL_AND, t.BOOL, truth, truth)
        f.op(IRGpuOp.EQ, t.BOOL, vector, vector)
        f.op(IRGpuOp.NE, t.BOOL, integers, integers)
        f.op(IRGpuOp.NE, t.BOOL, scalar, scalar)
        f.op(IRGpuOp.LT, t.BOOL, scalar, scalar)
        f.op(IRGpuOp.GT, t.BOOL, signed, signed)
        f.op(IRGpuOp.SELECT, t.F32X3, truth, vector, vector)
        bits = f.op(IRGpuOp.BITCAST, t.U32, scalar)
        f.op(IRGpuOp.BITCAST, t.F32, bits)
        f.op(IRGpuOp.CONVERT, t.BOOL, element)
        f.op(IRGpuOp.CONVERT, t.I32X3, vector)
        f.op(IRGpuOp.CONVERT, t.U64, element)

        # Matrices.
        camera = f.load(t.F32X4X4, f.uniform_ref(2, t.F32X4X4))
        small = f.op(IRGpuOp.CONVERT, t.F32X3X3, camera)
        f.op(IRGpuOp.MAT_MUL, t.F32X3X3, small, small)
        f.op(IRGpuOp.MAT_MUL, t.F32X3, small, vector)
        f.op(IRGpuOp.MAT_MUL, t.F32X3, vector, small)
        f.op(IRGpuOp.ADD, t.F32X3X3, small, small)
        f.op(IRGpuOp.CONSTRUCT, t.F32X3X3, vector, vector, vector)
        f.extract(t.F32X3, small, 1)
        f.builtin("transpose", t.F32X3X3, small)
        f.builtin("determinant", t.F32, small)

        # Aggregates.
        weights = f.op(IRGpuOp.CONSTRUCT, t.array(t.F32, 2), scalar, scalar)
        f.store(f.local_ref(grid), weights)
        f.load(t.array(t.F32, 2), f.local_ref(grid))
        f.extract(t.F32, weights, 1)
        built = f.op(IRGpuOp.CONSTRUCT, t.struct("Pair"), weights, truth, f.const(t.U8, "3u"))
        f.store(f.local_ref(packed), built)
        f.extract(t.array(t.F32, 2), built, 0)
        f.extract(t.BOOL, built, 1)
        f.value(IRGpuOp.SWIZZLE, t.F32X2, vector, text="zx")
        f.value(IRGpuOp.SWIZZLE, t.F32X4, vector, text="xxzz")
        f.load(t.F32, f.index_ref(t.F32, f.local_ref(grid), f.int(1)))
        f.load(t.F32, f.index_ref(t.F32, f.field_ref(t.array(t.F32, 2), f.local_ref(packed), 0), signed))
        f.store(f.buffer_ref(1, t.struct("Pair"), element), built)

        # Calls and built-ins.
        f.run(IRGpuOp.CALL, scalar, index=0)
        for name in ("abs", "sign", "floor", "ceil", "round", "trunc", "fract", "sqrt", "inverseSqrt", "exp", "exp2"):
            f.builtin(name, t.F32, scalar)
        for name in ("log", "log2", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "saturate"):
            f.builtin(name, t.F32X3, vector)
        for name in ("pow", "atan2", "step", "min", "max", "distance", "dot"):
            f.builtin(name, t.F32, scalar, scalar)
        f.builtin("reflect", t.F32, scalar, scalar)
        f.builtin("length", t.F32, scalar)
        f.builtin("normalize", t.F32, scalar)
        f.builtin("clamp", t.F32, scalar, scalar, scalar)
        f.builtin("mix", t.F32X3, vector, vector, vector)
        f.builtin("mix", t.F32X3, vector, vector, scalar)
        f.builtin("smoothstep", t.F32X3, vector, vector, vector)
        f.builtin("fma", t.F32X3, vector, vector, vector)
        f.builtin("dot", t.F32, vector, vector)
        f.builtin("cross", t.F32X3, vector, vector)
        f.builtin("length", t.F32, vector)
        f.builtin("distance", t.F32, vector, vector)
        f.builtin("normalize", t.F32X3, vector)
        f.builtin("reflect", t.F32X3, vector, vector)
        f.builtin("isNan", t.BOOL, scalar)
        f.builtin("isInf", t.BOOL, scalar)
        f.builtin("countOneBits", t.U32, element)
        f.builtin("reverseBits", t.U32, element)
        f.builtin("abs", t.I32, signed)
        f.builtin("sign", t.I32, signed)
        f.builtin("sign", t.I32X3, integers)
        f.builtin("min", t.I32X3, integers, integers)
        f.builtin("clamp", t.U32, element, element, element)

        # Textures.
        f.value(IRGpuOp.TEXTURE_SIZE, t.I32X3, index=2)
        f.value(IRGpuOp.TEXTURE_SIZE, t.I32X3, index=4)
        f.value(IRGpuOp.TEXTURE_LOAD, t.F32X4, signed, signed, signed, index=2)
        f.value(IRGpuOp.TEXTURE_LOAD, t.F32X4, signed, signed, signed, index=4)
        uv = f.op(IRGpuOp.SPLAT, t.F32X2, scalar)
        f.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uv, signed, scalar, index=2, text="3")
        f.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, vector, scalar, index=4, text="5")
        f.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uv, scalar, index=6, text="7")
        f.value(IRGpuOp.TEXTURE_LOAD, t.U32X4, signed, signed, index=8)
        f.value(IRGpuOp.TEXTURE_LOAD, t.vector(t.I32, 4), signed, signed, index=10)

        # Atomics, in a buffer and in workgroup memory.
        counter = f.shared_ref(0, t.atomic(t.I32), element)
        f.run(IRGpuOp.ATOMIC_STORE, counter, signed)
        f.value(IRGpuOp.ATOMIC_LOAD, t.I32, counter)
        cell = f.buffer_ref(9, t.atomic(t.U32), element)
        for update in ("add", "sub", "and", "or", "xor", "min", "max", "exchange"):
            f.value(IRGpuOp.ATOMIC_UPDATE, t.U32, cell, element, text=update)
        f.run(IRGpuOp.BARRIER)

        # A switch with only a default, and one whose last case returns.
        f.switch(signed)
        f.default()
        f.store(f.index_ref(t.F32, f.local_ref(grid), f.int(0)), scalar)
        f.end_switch()
        f.switch(element)
        f.case("4u")
        f.ret()
        f.default()
        f.switch_break()
        f.end_switch()
        f.ret()

        entry = cls._compute_entry(
            module,
            "everything",
            f.function,
            uniforms,
            [
                cls._buffer("values", 1, IRGpuAccess.READ_WRITE, t.struct("Pair"), indexed=False),
                cls._texture("layers", 2, IRGpuResourceKind.SAMPLED_TEXTURE, dimension=2),
                cls._texture("volume", 4, IRGpuResourceKind.SAMPLED_TEXTURE, dimension=3),
                cls._texture("plain", 6, IRGpuResourceKind.TEXTURE),
                IRGpuResource(name="nearest", slot=7, kind=IRGpuResourceKind.SAMPLER),
                cls._texture(
                    "counts", 8, IRGpuResourceKind.STORAGE_TEXTURE, IRGpuAccess.READ_WRITE, sample=IRGpuScalar.UINT
                ),
                cls._buffer("cells", 9, IRGpuAccess.READ_WRITE, t.atomic(t.U32), indexed=False),
                cls._texture("labels", 10, IRGpuResourceKind.TEXTURE, sample=IRGpuScalar.INT),
            ],
            IRGpuDispatchShape.GROUPS,
            (4, 4, 4),
            FEATURE_FLOAT16 | FEATURE_BFLOAT16 | FEATURE_INT64 | FEATURE_STORAGE_8BIT,
            helpers=(0,),
        )
        entry.shared.append(IRGpuSharedMemory(name="counters", element=t.atomic(t.I32), length=64))
        return module


class MetalPayloadHeader:
    """Renders fixtures as the C a compiled program would embed (section 4.3).

    One MSL payload, the binding and vertex records and the shader descriptor
    per entry, plus the byte offsets of each uniform block's fields, so a C
    driver test fills a block image without restating a layout.
    """

    _STAGES: ClassVar[dict[IRGpuStage, int]] = {IRGpuStage.COMPUTE: 1, IRGpuStage.VERTEX: 2, IRGpuStage.PIXEL: 4}
    _SAMPLE_TYPES: ClassVar[dict[IRGpuScalar, int]] = {IRGpuScalar.FLOAT: 1, IRGpuScalar.INT: 2, IRGpuScalar.UINT: 3}
    _VERTEX_BASES: ClassVar[dict[IRGpuScalar, int]] = {IRGpuScalar.FLOAT: 1, IRGpuScalar.INT: 5, IRGpuScalar.UINT: 9}
    _NO_LENGTH = "BTRC_GPU_NO_LENGTH"

    @classmethod
    def render(cls, modules: dict[str, IRGpuModule]) -> str:
        lines = [
            "/* Generated from tests/unit/python/msl_module_fixtures.py; not committed. */",
            '#include "btrc_gpu_driver.h"',
            "",
        ]
        for name, module in modules.items():
            for entry in module.entries:
                lines.extend(cls._entry(module, entry))
            for struct in module.structs:
                lines.extend(cls.layout_table(struct, name + "_" + struct.name))
            lines.append("")
        return "\n".join(lines) + "\n"

    @classmethod
    def _bytes(cls, text: str) -> list[str]:
        values = [str(byte) for byte in text.encode("utf-8")] + ["0"]
        return ["    " + ", ".join(values[start : start + 16]) + "," for start in range(0, len(values), 16)]

    @classmethod
    def _struct(cls, module: IRGpuModule, name: str) -> IRGpuStruct | None:
        for struct in module.structs:
            if struct.name == name:
                return struct
        return None

    @classmethod
    def _element_size(cls, module: IRGpuModule, type: IRGpuType | None) -> int:
        if type is None:
            return 0
        layout = GpuLayout()
        layout.structs = {struct.name: struct for struct in module.structs}
        return layout.size_align(type)[0]

    @classmethod
    def _binding(cls, module: IRGpuModule, uniforms: IRGpuStruct | None, resource: IRGpuResource) -> str:
        flags = 1 if resource.element_indexed else 0
        if resource.element is not None and resource.element.kind is IRGpuTypeKind.ATOMIC:
            flags |= 2
        length = cls._NO_LENGTH
        if uniforms is not None and resource.kind is IRGpuResourceKind.BUFFER:
            for field in uniforms.fields:
                if field.name == "btrc_length_" + resource.name:
                    length = f"{field.offset}u"
        sample = cls._SAMPLE_TYPES.get(resource.sample_type, 0) if resource.dimension else 0
        values = [
            f'"{resource.name}"',
            f"{resource.slot}u",
            f"{resource.kind.value}u",
            f"{resource.access.value}u",
            f"{flags}u",
            f"{resource.dimension}u",
            f"{sample}u",
            f"{resource.format}u",
            length,
            f"{cls._element_size(module, resource.element)}u",
        ]
        return "    {" + ", ".join(values) + "},"

    @classmethod
    def _entry(cls, module: IRGpuModule, entry: IRGpuEntry) -> list[str]:
        name = entry.c_name
        uniforms = cls._struct(module, entry.uniform_struct)
        lines = [f"static const char {name}__msl[] = {{", *cls._bytes(MslEmitter.emit(module, entry)), "};"]
        lines.append(f"static const BtrcGpuShaderPayload {name}__payloads[] = {{")
        lines.append(f'    {{BTRC_GPU_PAYLOAD_MSL_SOURCE, 0u, {name}__msl, sizeof {name}__msl, "{entry.symbol}"}},')
        lines.append("};")
        if entry.resources:
            lines.append(f"static const BtrcGpuBindingDescriptor {name}__bindings[] = {{")
            lines.extend(cls._binding(module, uniforms, resource) for resource in entry.resources)
            lines.append("};")
        attributes = [field for field in entry.inputs if field.role is IRGpuInterfaceRole.ATTRIBUTE]
        if attributes:
            lines.append(f"static const BtrcGpuVertexAttribute {name}__attributes[] = {{")
            for field in attributes:
                width = field.type.rows if field.type.kind is IRGpuTypeKind.VECTOR else 1
                format = cls._VERTEX_BASES[field.type.scalar] + width - 1
                lines.append(f'    {{"{field.name}", {field.location}u, {format}u, {field.offset}u, {field.buffer}u}},')
            lines.append("};")
        if entry.vertex_buffers:
            lines.append(f"static const BtrcGpuVertexBufferLayout {name}__vertexBuffers[] = {{")
            for buffer in entry.vertex_buffers:
                lines.append(f"    {{{buffer.stride}u, {2 if buffer.per_instance else 1}u}},")
            lines.append("};")
        shape = 0 if entry.dispatch_shape is None else entry.dispatch_shape.value
        workgroup = entry.workgroup_size if entry.stage is IRGpuStage.COMPUTE else (0, 0, 0)
        colors = len([field for field in entry.outputs if field.role is IRGpuInterfaceRole.COLOR])
        lines.extend(
            [
                f"static const BtrcGpuShaderDescriptor {name} = {{",
                "    .abi = BTRC_GPU_DRIVER_ABI,",
                f"    .stage = {cls._STAGES[entry.stage]}u,",
                f'    .name = "{entry.name}",',
                f"    .payloads = {name}__payloads,",
                "    .payloadCount = 1u,",
                f"    .requiredFeatures = {entry.required_features}u,",
                f"    .bindings = {name + '__bindings' if entry.resources else 'NULL'},",
                f"    .bindingCount = {len(entry.resources)}u,",
                f"    .uniformSize = {0 if uniforms is None else uniforms.size}u,",
                f"    .dispatchShape = {shape}u,",
                f"    .workgroupSize = {{{workgroup[0]}u, {workgroup[1]}u, {workgroup[2]}u}},",
                f"    .attributes = {name + '__attributes' if attributes else 'NULL'},",
                f"    .attributeCount = {len(attributes)}u,",
                f"    .vertexBufferCount = {len(entry.vertex_buffers)}u,",
                f"    .vertexBuffers = {name + '__vertexBuffers' if entry.vertex_buffers else 'NULL'},",
                f"    .interfaceHash = {entry.interface_hash}u,",
                f"    .colorTargetCount = {colors}u,",
                "    .reserved = 0u,",
                "};",
            ]
        )
        if uniforms is not None:
            lines.append("enum {")
            lines.append(f"    {name}__uniformSize = {uniforms.size},")
            lines.extend(f"    {name}__offset_{field.name} = {field.offset}," for field in uniforms.fields)
            lines.append("};")
        lines.append("")
        return lines

    @classmethod
    def layout_table(cls, struct: IRGpuStruct, prefix: str) -> list[str]:
        """C constants for a struct's size and field offsets, as IRGpuStruct states them."""
        lines = ["enum {", f"    {prefix}__size = {struct.size},", f"    {prefix}__align = {struct.align},"]
        lines.extend(f"    {prefix}__offset_{field.name} = {field.offset}," for field in struct.fields)
        lines.append("};")
        return lines


class GpuModuleText:
    """Writes fixtures as the records tests/unit/btrc/fixtures/MslEmitterDriver.btrc reads.

    One record per line, words separated by one space, enumerations as the
    integers of ``src/compiler/btrc/ir/Model.btrc`` and an empty string as
    ``-``. The self-hosted emitter is then run on the same modules the Python
    emitter printed.
    """

    @classmethod
    def render(cls, modules: dict[str, IRGpuModule]) -> str:
        lines: list[str] = []
        for name, module in modules.items():
            lines.append(f"module {name}")
            for struct in module.structs:
                lines.append(f"struct {struct.name} {struct.size} {struct.align} {cls._word(struct.c_name)}")
                for field in struct.fields:
                    lines.append(
                        f"field {field.name} {field.offset} {field.size} {field.align} {cls._type(field.type)}"
                    )
            for function in module.functions:
                counts = f"{function.value_count} {function.label_count}"
                lines.append(f"function {function.name} {counts} {cls._type(function.return_type)}")
                lines.extend(f"param {slot.name} {cls._type(slot.type)}" for slot in function.params)
                lines.extend(f"local {slot.name} {cls._type(slot.type)}" for slot in function.locals)
                lines.extend(cls._instruction(instruction) for instruction in function.instructions)
            for entry in module.entries:
                lines.extend(cls._entry(entry))
            lines.append("end")
        return "\n".join(lines) + "\n"

    @classmethod
    def _word(cls, text: str) -> str:
        return text if text else "-"

    @classmethod
    def _numbers(cls, values: list[int]) -> str:
        return " ".join(str(value) for value in [len(values), *values])

    @classmethod
    def _scalar(cls, scalar: IRGpuScalar | None) -> int:
        return 0 if scalar is None else list(IRGpuScalar).index(scalar) + 1

    @classmethod
    def _type(cls, type: IRGpuType | None) -> str:
        if type is None:
            type = GpuTypes.VOID
        kind = list(IRGpuTypeKind).index(type.kind)
        words = [kind, cls._scalar(type.scalar), type.rows, type.columns, type.length, cls._word(type.struct_name)]
        text = " ".join(str(word) for word in words)
        if type.kind is IRGpuTypeKind.ARRAY:
            text += " " + cls._type(type.element)
        return text

    @classmethod
    def _instruction(cls, instruction: IRGpuInstruction) -> str:
        words = [
            "inst",
            str(list(IRGpuOp).index(instruction.op)),
            str(instruction.result),
            str(instruction.index),
            str(instruction.line),
            cls._word(instruction.text),
            cls._numbers(instruction.operands),
            cls._numbers(instruction.labels),
        ]
        if instruction.type is None:
            words.append("0")
        else:
            words.extend(["1", cls._type(instruction.type)])
        return " ".join(words)

    @classmethod
    def _interface(cls, record: str, field: IRGpuInterfaceField) -> str:
        role = list(IRGpuInterfaceRole).index(field.role)
        placement = f"{role} {field.location} {field.field_index} {field.buffer} {field.offset}"
        return f"{record} {field.name} {placement} {cls._type(field.type)}"

    @classmethod
    def _entry(cls, entry: IRGpuEntry) -> list[str]:
        shape = 0 if entry.dispatch_shape is None else entry.dispatch_shape.value
        workgroup = " ".join(str(extent) for extent in entry.workgroup_size)
        head = f"entry {entry.name} {entry.c_name} {entry.symbol} {list(IRGpuStage).index(entry.stage)}"
        tail = f"{entry.function_index} {cls._word(entry.uniform_struct)} {shape} {workgroup} {entry.required_features}"
        lines = [
            head + " " + tail,
            "functions " + cls._numbers(entry.functions),
            "structs " + cls._numbers(entry.structs),
        ]
        for resource in entry.resources:
            words = [
                "resource",
                resource.name,
                str(resource.slot),
                str(resource.kind.value),
                str(resource.access.value),
                str(resource.dimension),
                str(cls._scalar(resource.sample_type)),
                str(resource.format),
                "1" if resource.element_indexed else "0",
            ]
            if resource.element is None:
                words.append("0")
            else:
                words.extend(["1", cls._type(resource.element)])
            lines.append(" ".join(words))
        lines.extend(f"shared {shared.name} {shared.length} {cls._type(shared.element)}" for shared in entry.shared)
        lines.extend(cls._interface("input", field) for field in entry.inputs)
        lines.extend(cls._interface("output", field) for field in entry.outputs)
        lines.extend(
            f"vertexbuffer {buffer.struct_name} {buffer.stride} {1 if buffer.per_instance else 0}"
            for buffer in entry.vertex_buffers
        )
        return lines


class CTwinSource:
    """A C11 unit that asserts a fixture struct's IR layout against its C twin.

    The twins of the built-in value types are the definitions of section 2.3.
    Building the unit proves the layout the fixtures state by hand is the C
    layout, which the Metal case `struct_layout` then finds in MSL.
    """

    _PRELUDE = """#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef struct btrc_Float2 { _Alignas(8) float x; float y; } btrc_Float2;
typedef struct btrc_Float3 { _Alignas(16) float x; float y; float z; } btrc_Float3;
typedef struct btrc_Float4 { _Alignas(16) float x; float y; float z; float w; } btrc_Float4;
typedef struct btrc_Int2 { _Alignas(8) int32_t x; int32_t y; } btrc_Int2;
typedef struct btrc_Int3 { _Alignas(16) int32_t x; int32_t y; int32_t z; } btrc_Int3;
typedef struct btrc_Int4 { _Alignas(16) int32_t x; int32_t y; int32_t z; int32_t w; } btrc_Int4;
typedef struct btrc_UInt2 { _Alignas(8) uint32_t x; uint32_t y; } btrc_UInt2;
typedef struct btrc_UInt3 { _Alignas(16) uint32_t x; uint32_t y; uint32_t z; } btrc_UInt3;
typedef struct btrc_UInt4 { _Alignas(16) uint32_t x; uint32_t y; uint32_t z; uint32_t w; } btrc_UInt4;
typedef struct btrc_Matrix3x3 { btrc_Float3 columns[3]; } btrc_Matrix3x3;
typedef struct btrc_Matrix4x4 { btrc_Float4 columns[4]; } btrc_Matrix4x4;
typedef struct btrc_Float16 { uint16_t bits; } btrc_Float16;
typedef struct btrc_BFloat16 { uint16_t bits; } btrc_BFloat16;
"""

    _SCALARS: ClassVar[dict[IRGpuScalar, str]] = {
        IRGpuScalar.BOOL: "bool",
        IRGpuScalar.UINT8: "unsigned char",
        IRGpuScalar.INT: "int",
        IRGpuScalar.UINT: "unsigned int",
        IRGpuScalar.INT64: "int64_t",
        IRGpuScalar.UINT64: "uint64_t",
        IRGpuScalar.FLOAT: "float",
        IRGpuScalar.FLOAT16: "btrc_Float16",
        IRGpuScalar.BFLOAT16: "btrc_BFloat16",
    }
    _VECTORS: ClassVar[dict[IRGpuScalar, str]] = {
        IRGpuScalar.FLOAT: "btrc_Float",
        IRGpuScalar.INT: "btrc_Int",
        IRGpuScalar.UINT: "btrc_UInt",
    }

    @classmethod
    def _type(cls, type: IRGpuType) -> str:
        if type.kind is IRGpuTypeKind.VECTOR:
            return cls._VECTORS[type.scalar] + str(type.rows)
        if type.kind is IRGpuTypeKind.MATRIX:
            return f"btrc_Matrix{type.columns}x{type.rows}"
        if type.kind is IRGpuTypeKind.STRUCT:
            return type.struct_name
        return cls._SCALARS[type.scalar]

    @classmethod
    def render(cls, module: IRGpuModule) -> str:
        lines = [cls._PRELUDE]
        for struct in module.structs:
            lines.append(f"typedef struct {struct.name} {{")
            for field in struct.fields:
                if field.type.kind is IRGpuTypeKind.ARRAY:
                    lines.append(f"    {cls._type(field.type.element)} {field.name}[{field.type.length}];")
                else:
                    lines.append(f"    {cls._type(field.type)} {field.name};")
            lines.append(f"}} {struct.name};")
            # A uniform block's size is rounded up to 16 after its C layout.
            rounded = (struct.size + 15) // 16 * 16
            size = (
                f"(sizeof({struct.name}) + 15) / 16 * 16 == {rounded}" if struct.name.endswith("_GpuUniforms") else None
            )
            lines.append(f'_Static_assert({size or f"sizeof({struct.name}) == {struct.size}"}, "{struct.name} size");')
            lines.append(f'_Static_assert(_Alignof({struct.name}) == {struct.align}, "{struct.name} alignment");')
            for field in struct.fields:
                check = f"offsetof({struct.name}, {field.name}) == {field.offset}"
                lines.append(f'_Static_assert({check}, "{struct.name}.{field.name} offset");')
                check = f"sizeof((({struct.name}*)0)->{field.name}) == {field.size}"
                lines.append(f'_Static_assert({check}, "{struct.name}.{field.name} size");')
        lines.append("int main(void) { return 0; }")
        return "\n".join(lines) + "\n"


if __name__ == "__main__":
    MslFixtures.write_goldens()
