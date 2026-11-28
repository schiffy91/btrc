"""Stage 6 WGSL: ``WgslEmitter`` prints hand-built and source-built ``IRGpuModule`` values, and naga accepts them.

The hand-built modules of ``WgslFixtures`` cover every opcode, every built-in
of ``gpu.toml`` with each of its WGSL spellings, and every WGSL row of the
duty table (docs/design/gpu-native.md, section 4.4). Their text is pinned in
``tests/fixtures/gpu/wgsl``; regenerate it with
``python3 -m tests.unit.python.test_wgsl_emitter`` after an intended change.
``WgslSources`` are small programs the reference compiler lowers through
``GpuModuleBuilder``, so the emitter also meets what Stage 4 really builds.
The parity test runs the self-hosted emitter on the same modules.

Diagnostic D33 belongs to the registry, ``GpuShaderEmitters``: an entry that
needs a feature WGSL lacks never reaches the emitter.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import pytest

from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.backend.gpu_shaders import (
    GpuEmissionError,
    GpuShaderEmitters,
    GpuTargetError,
)
from src.compiler.python.backend.wgsl_emitter import WgslEmitter
from src.compiler.python.gpu.catalog import GpuCatalog, GpuType
from src.compiler.python.gpu.generated import GPU_FUNCTION_ROWS, GPU_VALUE_TYPE_ROWS
from src.compiler.python.ir.lowering.gpu import GpuModuleBuilder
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
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from tests.harness.corpus_files import language_test_files

ROOT = Path(__file__).resolve().parents[3]
REQUIRES_NAGA = "requires naga"

FEATURE_FLOAT16 = 1 << 0
FEATURE_BFLOAT16 = 1 << 1
FEATURE_INT64 = 1 << 2
FEATURE_STORAGE_8BIT = 1 << 3
FEATURE_STORAGE_16BIT = 1 << 4
FEATURE_FORMATLESS_STORAGE = 1 << 5

FORMAT_RGBA8_UNORM = 3
FORMAT_R32_UINT = 12
FORMAT_R32_FLOAT = 14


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
    F32X2 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.FLOAT, rows=2)
    F32X3 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.FLOAT, rows=3)
    F32X4 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.FLOAT, rows=4)
    I32X2 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.INT, rows=2)
    I32X3 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.INT, rows=3)
    I32X4 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.INT, rows=4)
    U32X2 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.UINT, rows=2)
    U32X3 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.UINT, rows=3)
    U32X4 = IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=IRGpuScalar.UINT, rows=4)
    F32X3X3 = IRGpuType(
        kind=IRGpuTypeKind.MATRIX, scalar=IRGpuScalar.FLOAT, rows=3, columns=3
    )
    F32X4X4 = IRGpuType(
        kind=IRGpuTypeKind.MATRIX, scalar=IRGpuScalar.FLOAT, rows=4, columns=4
    )

    @classmethod
    def array(cls, element: IRGpuType, length: int) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.ARRAY, element=element, length=length)

    @classmethod
    def struct(cls, name: str) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=name)

    @classmethod
    def atomic(cls, scalar: IRGpuType) -> IRGpuType:
        return IRGpuType(kind=IRGpuTypeKind.ATOMIC, scalar=scalar.scalar)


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
        self,
        name: str,
        fields: list[tuple[str, IRGpuType]],
        c_name: str = "",
        round_to: int = 1,
    ) -> IRGpuStruct:
        offset = 0
        largest = 1
        laid_out = []
        for field_name, field_type in fields:
            size, align = self.size_align(field_type)
            offset = (offset + align - 1) // align * align
            laid_out.append(
                IRGpuField(
                    name=field_name,
                    type=field_type,
                    offset=offset,
                    size=size,
                    align=align,
                )
            )
            offset += size
            largest = max(largest, align)
        size = (offset + largest - 1) // largest * largest
        size = (size + round_to - 1) // round_to * round_to
        struct = IRGpuStruct(
            name=name, fields=laid_out, size=size, align=largest, c_name=c_name or name
        )
        self.structs[name] = struct
        return struct

    def uniforms(self, entry: str, fields: list[tuple[str, IRGpuType]]) -> IRGpuStruct:
        """An entry's uniform block, laid out by 2.6 and rounded up to 16 (section 2.8)."""
        return self.struct(
            entry + "_GpuUniforms",
            fields,
            c_name=entry + "__gpu__GpuUniforms",
            round_to=16,
        )


class GpuFunctionBuilder:
    """Appends instructions to one function, numbering values and labels."""

    def __init__(
        self, name: str, return_type: IRGpuType = GpuTypes.VOID, params=()
    ) -> None:
        self.function = IRGpuFunction(
            name=name,
            return_type=return_type,
            params=[IRGpuSlot(name=n, type=t) for n, t in params],
        )
        self._open_ifs: list[IRGpuInstruction] = []

    def local(self, name: str, type: IRGpuType) -> int:
        self.function.locals.append(IRGpuSlot(name=name, type=type))
        return len(self.function.locals) - 1

    def value(
        self,
        op: IRGpuOp,
        type: IRGpuType,
        *operands: int,
        index: int = -1,
        text: str = "",
    ) -> int:
        self.function.value_count += 1
        self.function.instructions.append(
            IRGpuInstruction(
                op=op,
                result=self.function.value_count,
                type=type,
                operands=list(operands),
                index=index,
                text=text,
            )
        )
        return self.function.value_count

    def run(
        self,
        op: IRGpuOp,
        *operands: int,
        index: int = -1,
        text: str = "",
        labels: int = 0,
    ) -> IRGpuInstruction:
        owned = []
        for _ in range(labels):
            self.function.label_count += 1
            owned.append(self.function.label_count)
        instruction = IRGpuInstruction(
            op=op, operands=list(operands), index=index, text=text, labels=owned
        )
        self.function.instructions.append(instruction)
        return instruction

    def const(self, type: IRGpuType, text: str) -> int:
        return self.value(IRGpuOp.CONST, type, text=text)

    def uint(self, number: int) -> int:
        return self.const(GpuTypes.U32, f"{number}u")

    def int(self, number: int) -> int:
        return self.const(GpuTypes.I32, str(number))

    def float(self, value: float | str) -> int:
        """A float constant: its canonical text, or a value spelled in C99 hexadecimal."""
        if isinstance(value, str):
            return self.const(GpuTypes.F32, value)
        mantissa, exponent = float(value).hex().split("p")
        if "." in mantissa:
            mantissa = mantissa.rstrip("0").rstrip(".")
        return self.const(GpuTypes.F32, mantissa + "p" + exponent)

    def param(self, index: int) -> int:
        return self.value(IRGpuOp.PARAM, self.function.params[index].type, index=index)

    def input(self, name: str) -> int:
        type = (
            GpuTypes.U32
            if name in ("vertex_index", "instance_index")
            else GpuTypes.U32X3
        )
        return self.value(IRGpuOp.INPUT, type, text=name)

    def op(self, op: IRGpuOp, type: IRGpuType, *operands: int) -> int:
        return self.value(op, type, *operands)

    def extract(self, type: IRGpuType, aggregate: int, index: int) -> int:
        return self.value(IRGpuOp.EXTRACT, type, aggregate, index=index)

    def builtin(self, name: str, type: IRGpuType, *operands: int) -> int:
        return self.value(IRGpuOp.BUILTIN, type, *operands, text=name)

    def call(self, function: int, type: IRGpuType, *operands: int) -> int:
        return self.value(IRGpuOp.CALL, type, *operands, index=function)

    def local_ref(self, index: int) -> int:
        return self.value(
            IRGpuOp.REF_LOCAL, self.function.locals[index].type, index=index
        )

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

    def element_guard(self, header: int = 0) -> int:
        """The guard Stage 4 lowers for an ElementIndex kernel: an invocation past the extent returns at once."""
        element = self.extract(GpuTypes.U32, self.input("global_id"), 0)
        dispatch = self.uniform_ref(header, GpuTypes.array(GpuTypes.U32, 4))
        count = self.load(
            GpuTypes.U32, self.index_ref(GpuTypes.U32, dispatch, self.int(0))
        )
        self.if_(self.op(IRGpuOp.GE, GpuTypes.BOOL, element, count))
        self.ret()
        self.end_if()
        return element


class WgslFixtures:
    """The hand-built modules, by name. Each call builds fresh records."""

    DISPATCH = ("btrc_dispatch", GpuTypes.array(GpuTypes.U32, 4))

    # The committed WGSL of every fixture entry, `<module>.<entry>.wgsl`.
    GOLDEN_DIRECTORY = ROOT / "tests/fixtures/gpu/wgsl"

    @classmethod
    def names(cls) -> list[str]:
        return [
            "saxpy",
            "textures",
            "layers",
            "shared",
            "histogram",
            "control",
            "helpers",
            "render",
            "coverage",
            "names",
        ]

    @classmethod
    def module(cls, name: str) -> IRGpuModule:
        return getattr(cls, "_" + name)()

    @classmethod
    def all(cls) -> dict[str, IRGpuModule]:
        return {name: cls.module(name) for name in cls.names()}

    @classmethod
    def golden(cls, key: str) -> str:
        return (cls.GOLDEN_DIRECTORY / f"{key}.wgsl").read_text(encoding="utf-8")

    @classmethod
    def entries(cls) -> list[str]:
        """Every `module.entry` key, in fixture order."""
        return [
            name + "." + entry.name
            for name, module in cls.all().items()
            for entry in module.entries
        ]

    @classmethod
    def emitted(cls) -> dict[str, str]:
        """The WGSL of every entry of every fixture, keyed by `module.entry`."""
        return {
            name + "." + entry.name: WgslEmitter.emit(module, entry)
            for name, module in cls.all().items()
            for entry in module.entries
        }

    @classmethod
    def write_goldens(cls) -> None:
        """Regenerate the committed WGSL after an intended change to the emitter or a fixture."""
        cls.GOLDEN_DIRECTORY.mkdir(parents=True, exist_ok=True)
        for stale in cls.GOLDEN_DIRECTORY.glob("*.wgsl"):
            stale.unlink()
        for key, text in cls.emitted().items():
            (cls.GOLDEN_DIRECTORY / f"{key}.wgsl").write_text(text, encoding="utf-8")

    @classmethod
    def compute_entry(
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
            bound.insert(0, cls.uniform_block(uniforms))
        entry = IRGpuEntry(
            name=name,
            c_name=name + "__gpu",
            symbol="btrc_" + name,
            stage=IRGpuStage.COMPUTE,
            function_index=index,
            functions=list(helpers),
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
    def uniform_block(cls, uniforms: IRGpuStruct) -> IRGpuResource:
        return IRGpuResource(
            name="uniforms",
            slot=0,
            kind=IRGpuResourceKind.UNIFORM_BLOCK,
            access=IRGpuAccess.READ,
            element=GpuTypes.struct(uniforms.name),
        )

    @classmethod
    def buffer(
        cls,
        name: str,
        slot: int,
        access: IRGpuAccess,
        element: IRGpuType,
        indexed: bool = True,
    ) -> IRGpuResource:
        return IRGpuResource(
            name=name,
            slot=slot,
            kind=IRGpuResourceKind.BUFFER,
            access=access,
            element=element,
            element_indexed=indexed,
        )

    @classmethod
    def texture(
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
            name=name,
            slot=slot,
            kind=kind,
            access=access,
            dimension=dimension,
            sample_type=sample,
            format=format,
        )

    # ------------------------------------------------------------------
    # Element-wise compute with a uniform struct holding a Float3:
    # y[i] = scale.factor * x[i] + y[i] + scale.offset.z.
    # ------------------------------------------------------------------
    @classmethod
    def _saxpy(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        scale = layout.struct(
            "Scale", [("factor", t.F32), ("offset", t.F32X3), ("bias", t.F32)]
        )
        uniforms = layout.uniforms(
            "saxpy",
            [cls.DISPATCH, ("btrc_length_y", t.U32), ("scale", t.struct("Scale"))],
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
        offset = f.load(
            t.F32, f.component_ref(t.F32, f.field_ref(t.F32X3, block, 1), 2)
        )
        f.store(target, f.op(IRGpuOp.ADD, t.F32, summed, offset))
        f.ret()
        cls.compute_entry(
            module,
            "saxpy",
            f.function,
            uniforms,
            [
                cls.buffer("x", 1, IRGpuAccess.READ, t.F32),
                cls.buffer("y", 2, IRGpuAccess.READ_WRITE, t.F32),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # 2D textures: target = (1 - source.rgb) * gain with the alpha of a
    # sampled texture, and a texel count stored into an R32UInt texture.
    # ------------------------------------------------------------------
    @classmethod
    def _textures(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.uniforms("invert", [cls.DISPATCH, ("gain", t.F32)])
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
        texel = f.value(
            IRGpuOp.TEXTURE_LOAD, t.F32X4, signed_column, signed_row, index=1
        )
        size = f.value(IRGpuOp.TEXTURE_SIZE, t.I32X2, index=1)
        half = f.float(0.5)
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
        sampled = f.value(
            IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uv, f.float(0.0), index=3, text="4"
        )
        ones = f.op(IRGpuOp.SPLAT, t.F32X4, f.float(1.0))
        inverted = f.op(IRGpuOp.SUB, t.F32X4, ones, texel)
        gain = f.load(t.F32, f.uniform_ref(1, t.F32))
        scaled = f.op(
            IRGpuOp.MUL, t.F32X4, inverted, f.op(IRGpuOp.SPLAT, t.F32X4, gain)
        )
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
        counts = f.op(IRGpuOp.SPLAT, t.U32X4, f.op(IRGpuOp.ADD, t.U32, column, row))
        f.run(IRGpuOp.TEXTURE_STORE, signed_column, signed_row, counts, index=5)
        f.ret()
        cls.compute_entry(
            module,
            "invert",
            f.function,
            uniforms,
            [
                cls.texture("source", 1, IRGpuResourceKind.TEXTURE),
                cls.texture(
                    "canvas",
                    2,
                    IRGpuResourceKind.STORAGE_TEXTURE,
                    IRGpuAccess.WRITE,
                    format=FORMAT_RGBA8_UNORM,
                ),
                cls.texture("overlay", 3, IRGpuResourceKind.SAMPLED_TEXTURE),
                cls.texture(
                    "counts",
                    5,
                    IRGpuResourceKind.STORAGE_TEXTURE,
                    IRGpuAccess.WRITE,
                    sample=IRGpuScalar.UINT,
                    format=FORMAT_R32_UINT,
                ),
            ],
            IRGpuDispatchShape.PIXELS,
            (8, 8, 1),
        )
        return module

    # ------------------------------------------------------------------
    # Texture arrays, 3D textures, a separate sampler and integer texels in
    # a WorkgroupPosition kernel.
    # ------------------------------------------------------------------
    @classmethod
    def _layers(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.uniforms("gather", [cls.DISPATCH, ("level", t.F32)])
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("gather")
        global_id = f.input("global_id")
        local_id = f.input("local_id")
        group_id = f.input("group_id")
        column = f.op(IRGpuOp.CONVERT, t.I32, f.extract(t.U32, global_id, 0))
        row = f.op(IRGpuOp.CONVERT, t.I32, f.extract(t.U32, local_id, 1))
        layer = f.op(IRGpuOp.CONVERT, t.I32, f.extract(t.U32, group_id, 2))
        level = f.load(t.F32, f.uniform_ref(1, t.F32))
        layers_size = f.value(IRGpuOp.TEXTURE_SIZE, t.I32X3, index=1)
        volume_size = f.value(IRGpuOp.TEXTURE_SIZE, t.I32X3, index=3)
        extent = f.op(IRGpuOp.ADD, t.I32X3, layers_size, volume_size)
        texel = f.value(IRGpuOp.TEXTURE_LOAD, t.F32X4, column, row, layer, index=1)
        voxel = f.value(IRGpuOp.TEXTURE_LOAD, t.F32X4, column, row, layer, index=3)
        uv = f.op(IRGpuOp.SPLAT, t.F32X2, level)
        uvw = f.op(IRGpuOp.SPLAT, t.F32X3, level)
        layered = f.value(
            IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uv, layer, level, index=1, text="2"
        )
        volumetric = f.value(
            IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uvw, level, index=3, text="4"
        )
        plain = f.value(
            IRGpuOp.TEXTURE_SAMPLE_LEVEL, t.F32X4, uv, level, index=5, text="6"
        )
        labels = f.value(IRGpuOp.TEXTURE_LOAD, t.I32X4, column, row, index=7)
        masks = f.value(IRGpuOp.TEXTURE_LOAD, t.U32X4, column, row, index=8)
        total = f.op(
            IRGpuOp.ADD, t.F32X4, f.op(IRGpuOp.ADD, t.F32X4, texel, voxel), layered
        )
        total = f.op(
            IRGpuOp.ADD, t.F32X4, f.op(IRGpuOp.ADD, t.F32X4, total, volumetric), plain
        )
        counted = f.op(
            IRGpuOp.ADD,
            t.I32,
            f.extract(t.I32, labels, 0),
            f.op(IRGpuOp.BITCAST, t.I32, f.extract(t.U32, masks, 1)),
        )
        weight = f.op(
            IRGpuOp.CONVERT,
            t.F32,
            f.op(IRGpuOp.ADD, t.I32, counted, f.extract(t.I32, extent, 2)),
        )
        index = f.extract(t.U32, global_id, 0)
        f.store(
            f.buffer_ref(9, t.F32X4, index),
            f.op(IRGpuOp.MUL, t.F32X4, total, f.op(IRGpuOp.SPLAT, t.F32X4, weight)),
        )
        f.ret()
        cls.compute_entry(
            module,
            "gather",
            f.function,
            uniforms,
            [
                cls.texture(
                    "layers", 1, IRGpuResourceKind.SAMPLED_TEXTURE, dimension=2
                ),
                cls.texture(
                    "volume", 3, IRGpuResourceKind.SAMPLED_TEXTURE, dimension=3
                ),
                cls.texture("plain", 5, IRGpuResourceKind.TEXTURE),
                IRGpuResource(name="nearest", slot=6, kind=IRGpuResourceKind.SAMPLER),
                cls.texture(
                    "labels", 7, IRGpuResourceKind.TEXTURE, sample=IRGpuScalar.INT
                ),
                cls.texture(
                    "masks", 8, IRGpuResourceKind.TEXTURE, sample=IRGpuScalar.UINT
                ),
                cls.buffer(
                    "results", 9, IRGpuAccess.READ_WRITE, t.F32X4, indexed=False
                ),
            ],
            IRGpuDispatchShape.GROUPS,
            (4, 4, 4),
        )
        return module

    # ------------------------------------------------------------------
    # SharedMemory with a workgroup barrier: every workgroup of 64 reverses
    # its slice through the shared tile and counts its live invocations in
    # a shared Atomic<int>.
    # ------------------------------------------------------------------
    @classmethod
    def _shared(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.uniforms(
            "reverseTiles", [cls.DISPATCH, ("btrc_length_values", t.U32)]
        )
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("reverseTiles")
        element = f.extract(t.U32, f.input("global_id"), 0)
        local = f.extract(t.U32, f.input("local_id"), 0)
        length = f.load(t.U32, f.uniform_ref(1, t.U32))
        inside = f.op(IRGpuOp.LT, t.BOOL, element, length)
        first = f.op(IRGpuOp.EQ, t.BOOL, local, f.uint(0))
        f.if_(first)
        f.run(
            IRGpuOp.ATOMIC_STORE, f.shared_ref(1, t.atomic(t.I32), f.uint(0)), f.int(0)
        )
        f.end_if()
        f.if_(inside)
        f.store(
            f.shared_ref(0, t.F32, local),
            f.load(t.F32, f.buffer_ref(1, t.F32, element)),
        )
        f.value(
            IRGpuOp.ATOMIC_UPDATE,
            t.I32,
            f.shared_ref(1, t.atomic(t.I32), f.uint(0)),
            f.int(1),
            text="add",
        )
        f.else_()
        f.store(f.shared_ref(0, t.F32, local), f.float(0.0))
        f.end_if()
        f.run(IRGpuOp.BARRIER)
        live = f.value(
            IRGpuOp.ATOMIC_LOAD, t.I32, f.shared_ref(1, t.atomic(t.I32), f.uint(0))
        )
        mirrored = f.op(IRGpuOp.SUB, t.U32, f.uint(63), local)
        value = f.load(t.F32, f.shared_ref(0, t.F32, mirrored))
        f.if_(inside)
        f.store(
            f.buffer_ref(1, t.F32, element),
            f.op(IRGpuOp.ADD, t.F32, value, f.op(IRGpuOp.CONVERT, t.F32, live)),
        )
        f.end_if()
        f.ret()
        entry = cls.compute_entry(
            module,
            "reverseTiles",
            f.function,
            uniforms,
            [cls.buffer("values", 1, IRGpuAccess.READ_WRITE, t.F32, indexed=False)],
            IRGpuDispatchShape.GROUPS,
            (64, 1, 1),
        )
        entry.shared.append(IRGpuSharedMemory(name="tile", element=t.F32, length=64))
        entry.shared.append(
            IRGpuSharedMemory(name="live", element=t.atomic(t.I32), length=1)
        )
        return module

    # ------------------------------------------------------------------
    # An Atomic<uint> histogram, with every atomic update the IR names.
    # ------------------------------------------------------------------
    @classmethod
    def _histogram(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.uniforms(
            "histogram", [cls.DISPATCH, ("btrc_length_bins", t.U32)]
        )
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("histogram")
        element = f.element_guard()
        sample = f.load(t.U32, f.buffer_ref(1, t.U32, element))
        count = f.load(t.U32, f.uniform_ref(1, t.U32))
        zero = f.uint(0)
        empty = f.op(IRGpuOp.EQ, t.BOOL, count, zero)
        divisor = f.op(IRGpuOp.SELECT, t.U32, empty, f.uint(1), count)
        bucket = f.op(
            IRGpuOp.SELECT,
            t.U32,
            empty,
            zero,
            f.op(IRGpuOp.REM, t.U32, sample, divisor),
        )
        f.if_(f.op(IRGpuOp.LT, t.BOOL, bucket, count))
        cell = f.buffer_ref(2, t.atomic(t.U32), bucket)
        previous = f.value(IRGpuOp.ATOMIC_UPDATE, t.U32, cell, f.uint(1), text="add")
        for update in ("sub", "and", "or", "xor", "min", "max", "exchange"):
            f.value(
                IRGpuOp.ATOMIC_UPDATE,
                t.U32,
                f.buffer_ref(2, t.atomic(t.U32), bucket),
                previous,
                text=update,
            )
        f.end_if()
        f.ret()
        cls.compute_entry(
            module,
            "histogram",
            f.function,
            uniforms,
            [
                cls.buffer("samples", 1, IRGpuAccess.READ, t.U32),
                cls.buffer(
                    "bins", 2, IRGpuAccess.READ_WRITE, t.atomic(t.U32), indexed=False
                ),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # Structured if, loop and switch: Collatz step counts, then a bonus by
    # the element's index modulo four, with a continue out of a switch.
    # ------------------------------------------------------------------
    @classmethod
    def _control(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.uniforms("collatz", [cls.DISPATCH])
        module = IRGpuModule(structs=[uniforms])
        f = GpuFunctionBuilder("collatz")
        number = f.local("number", t.U32)
        steps = f.local("steps", t.U32)
        rounds = f.local("rounds", t.I32)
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
        even = f.op(
            IRGpuOp.EQ,
            t.BOOL,
            f.op(IRGpuOp.BIT_AND, t.U32, current, f.uint(1)),
            f.uint(0),
        )
        f.if_(even)
        f.store_local(number, f.op(IRGpuOp.SHR, t.U32, current, f.uint(1)))
        f.continue_()
        f.end_if()
        tripled = f.op(IRGpuOp.MUL, t.U32, current, f.uint(3))
        f.store_local(number, f.op(IRGpuOp.ADD, t.U32, tripled, f.uint(1)))
        f.end_loop()
        f.switch(f.op(IRGpuOp.REM, t.U32, element, f.uint(4)))
        f.case("0u")
        f.switch_break()
        f.case("1u,2u")
        f.store_local(steps, f.op(IRGpuOp.ADD, t.U32, f.load_local(steps), f.uint(100)))
        f.case("3u")
        f.if_(f.op(IRGpuOp.GT, t.BOOL, f.load_local(steps), f.uint(50)))
        f.store_local(steps, f.uint(7))
        f.else_()
        f.store_local(
            steps, f.op(IRGpuOp.ADD, t.U32, f.load_local(steps), f.uint(1000))
        )
        f.end_if()
        f.default()
        f.end_switch()
        # A loop whose switch continues it: rounds counts up to three.
        f.store_local(rounds, f.int(0))
        f.loop()
        counted = f.load_local(rounds)
        f.if_(f.op(IRGpuOp.GE, t.BOOL, counted, f.int(3)))
        f.break_()
        f.end_if()
        f.store_local(rounds, f.op(IRGpuOp.ADD, t.I32, counted, f.int(1)))
        f.switch(counted)
        f.case("-1")
        f.switch_break()
        f.default()
        f.continue_()
        f.end_switch()
        f.end_loop()
        bonus = f.op(
            IRGpuOp.SELECT,
            t.U32,
            f.op(IRGpuOp.GT, t.BOOL, f.load_local(rounds), f.int(2)),
            f.uint(1),
            f.uint(0),
        )
        f.store(
            f.buffer_ref(1, t.U32, element),
            f.op(IRGpuOp.ADD, t.U32, f.load_local(steps), bonus),
        )
        f.ret()
        cls.compute_entry(
            module,
            "collatz",
            f.function,
            uniforms,
            [cls.buffer("values", 1, IRGpuAccess.READ_WRITE, t.U32)],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        return module

    # ------------------------------------------------------------------
    # Helper functions, callees first: values[i] = poly(values[i], i), where
    # poly squares through a helper and hashes with wrapping signed
    # arithmetic. A helper parameter is named like a WGSL access mode.
    # ------------------------------------------------------------------
    @classmethod
    def _helpers(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        uniforms = layout.uniforms("applyPoly", [cls.DISPATCH])
        module = IRGpuModule(structs=[uniforms])

        square = GpuFunctionBuilder("square", t.F32, [("x", t.F32)])
        x = square.param(0)
        square.ret(square.op(IRGpuOp.MUL, t.F32, x, x))
        module.functions.append(square.function)

        note = GpuFunctionBuilder("note", t.VOID, [("read", t.F32)])
        note.param(0)
        note.ret()
        module.functions.append(note.function)

        poly = GpuFunctionBuilder("poly", t.F32, [("x", t.F32), ("seed", t.I32)])
        mixed = poly.local("mixed", t.I32)
        seed = poly.param(1)
        scaled = poly.op(IRGpuOp.MUL, t.I32, seed, poly.int(1664525))
        poly.store_local(
            mixed, poly.op(IRGpuOp.ADD, t.I32, scaled, poly.int(1013904223))
        )
        low = poly.op(IRGpuOp.BIT_AND, t.I32, poly.load_local(mixed), poly.int(255))
        squared = poly.call(0, t.F32, poly.param(0))
        poly.run(IRGpuOp.CALL, squared, index=1)
        poly.ret(
            poly.op(IRGpuOp.ADD, t.F32, squared, poly.op(IRGpuOp.CONVERT, t.F32, low))
        )
        module.functions.append(poly.function)

        f = GpuFunctionBuilder("applyPoly")
        element = f.element_guard()
        target = f.buffer_ref(1, t.F32, element)
        f.store(
            target,
            f.call(
                2, t.F32, f.load(t.F32, target), f.op(IRGpuOp.CONVERT, t.I32, element)
            ),
        )
        f.ret()
        cls.compute_entry(
            module,
            "applyPoly",
            f.function,
            uniforms,
            [cls.buffer("values", 1, IRGpuAccess.READ_WRITE, t.F32)],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
            helpers=(0, 1, 2),
        )
        return module

    # ------------------------------------------------------------------
    # A vertex and pixel pair: per-vertex and per-instance vertex buffers, a
    # `@flat` varying, a sampled texture, a pixel entry with two color
    # targets whose helper discards, and one that discards itself.
    # ------------------------------------------------------------------
    @classmethod
    def _render(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        vertex = layout.struct("Vertex", [("position", t.F32X3), ("uv", t.F32X2)])
        instance = layout.struct("Instance", [("offset", t.F32X2)])
        corner = layout.struct(
            "Corner", [("position", t.F32X4), ("uv", t.F32X2), ("tint", t.I32)]
        )
        targets = layout.struct("Targets", [("color", t.F32X4), ("ids", t.U32X4)])
        place_uniforms = layout.uniforms(
            "placeCorner", [("transform", t.F32X4X4), ("depth", t.F32)]
        )
        color_uniforms = layout.uniforms(
            "colorCorner", [("tints", t.array(t.F32X4, 2))]
        )
        module = IRGpuModule(
            structs=[vertex, instance, corner, targets, place_uniforms, color_uniforms]
        )
        varyings = [
            ("position", t.F32X4, IRGpuInterfaceRole.POSITION, 0, 0),
            ("uv", t.F32X2, IRGpuInterfaceRole.VARYING, 0, 1),
            ("tint", t.I32, IRGpuInterfaceRole.FLAT, 1, 2),
        ]

        place = GpuFunctionBuilder(
            "placeCorner",
            t.struct("Corner"),
            [("point", t.struct("Vertex")), ("instance", t.struct("Instance"))],
        )
        input_vertex = place.param(0)
        input_instance = place.param(1)
        corner_position = place.extract(t.F32X3, input_vertex, 0)
        flat = place.value(IRGpuOp.SWIZZLE, t.F32X2, corner_position, text="xy")
        moved = place.op(
            IRGpuOp.ADD, t.F32X2, flat, place.extract(t.F32X2, input_instance, 0)
        )
        depth = place.load(t.F32, place.uniform_ref(1, t.F32))
        local = place.op(
            IRGpuOp.CONSTRUCT,
            t.F32X4,
            place.extract(t.F32, moved, 0),
            place.extract(t.F32, moved, 1),
            depth,
            place.float(1.0),
        )
        transform = place.load(t.F32X4X4, place.uniform_ref(0, t.F32X4X4))
        clip = place.op(IRGpuOp.MAT_MUL, t.F32X4, transform, local)
        tint = place.op(
            IRGpuOp.CONVERT,
            t.I32,
            place.op(
                IRGpuOp.ADD,
                t.U32,
                place.input("instance_index"),
                place.input("vertex_index"),
            ),
        )
        place.ret(
            place.op(
                IRGpuOp.CONSTRUCT,
                t.struct("Corner"),
                clip,
                place.extract(t.F32X2, input_vertex, 1),
                tint,
            )
        )
        module.functions.append(place.function)
        module.entries.append(
            IRGpuEntry(
                name="placeCorner",
                c_name="placeCorner__gpu",
                symbol="btrc_placeCorner",
                stage=IRGpuStage.VERTEX,
                function_index=0,
                structs=[0, 1, 2, 4],
                uniform_struct=place_uniforms.name,
                resources=[cls.uniform_block(place_uniforms)],
                inputs=[
                    IRGpuInterfaceField(
                        "position", t.F32X3, IRGpuInterfaceRole.ATTRIBUTE, 0, 0, 0, 0
                    ),
                    IRGpuInterfaceField(
                        "uv", t.F32X2, IRGpuInterfaceRole.ATTRIBUTE, 1, 1, 0, 16
                    ),
                    IRGpuInterfaceField(
                        "offset", t.F32X2, IRGpuInterfaceRole.ATTRIBUTE, 2, 0, 1, 0
                    ),
                ],
                outputs=[IRGpuInterfaceField(*varying) for varying in varyings],
                vertex_buffers=[
                    IRGpuVertexBuffer("Vertex", 32, False),
                    IRGpuVertexBuffer("Instance", 8, True),
                ],
                interface_hash=0x3C0FFEE5,
            )
        )

        keep = GpuFunctionBuilder("keepLeft", t.F32X2, [("uv", t.F32X2)])
        uv = keep.param(0)
        keep.if_(
            keep.op(IRGpuOp.GT, t.BOOL, keep.extract(t.F32, uv, 0), keep.float(0.75))
        )
        keep.run(IRGpuOp.DISCARD)
        keep.end_if()
        keep.ret(uv)
        module.functions.append(keep.function)

        color = GpuFunctionBuilder(
            "colorCorner", t.F32X4, [("corner", t.struct("Corner"))]
        )
        input_corner = color.param(0)
        sampled = color.value(
            IRGpuOp.TEXTURE_SAMPLE,
            t.F32X4,
            color.extract(t.F32X2, input_corner, 1),
            index=1,
            text="2",
        )
        tints = color.uniform_ref(0, t.array(t.F32X4, 2))
        chosen = color.load(
            t.F32X4,
            color.index_ref(t.F32X4, tints, color.extract(t.I32, input_corner, 2)),
        )
        color.ret(color.op(IRGpuOp.MUL, t.F32X4, sampled, chosen))
        module.functions.append(color.function)
        module.entries.append(
            IRGpuEntry(
                name="colorCorner",
                c_name="colorCorner__gpu",
                symbol="btrc_colorCorner",
                stage=IRGpuStage.PIXEL,
                function_index=2,
                structs=[2, 5],
                uniform_struct=color_uniforms.name,
                resources=[
                    cls.uniform_block(color_uniforms),
                    cls.texture("image", 1, IRGpuResourceKind.SAMPLED_TEXTURE),
                ],
                inputs=[IRGpuInterfaceField(*varying) for varying in varyings],
                outputs=[
                    IRGpuInterfaceField(
                        "color", t.F32X4, IRGpuInterfaceRole.COLOR, 0, 0
                    )
                ],
                interface_hash=0x3C0FFEE5,
            )
        )

        split = GpuFunctionBuilder(
            "splitTargets", t.struct("Targets"), [("corner", t.struct("Corner"))]
        )
        input_corner = split.param(0)
        kept = split.call(1, t.F32X2, split.extract(t.F32X2, input_corner, 1))
        shaded = split.op(
            IRGpuOp.CONSTRUCT,
            t.F32X4,
            split.extract(t.F32, kept, 0),
            split.extract(t.F32, kept, 1),
            split.float(0.0),
            split.float(1.0),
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
                functions=[1],
                structs=[2, 3],
                inputs=[IRGpuInterfaceField(*varying) for varying in varyings],
                outputs=[
                    IRGpuInterfaceField(
                        "color", t.F32X4, IRGpuInterfaceRole.COLOR, 0, 0
                    ),
                    IRGpuInterfaceField("ids", t.U32X4, IRGpuInterfaceRole.COLOR, 1, 1),
                ],
                interface_hash=0x3C0FFEE5,
            )
        )

        cut = GpuFunctionBuilder("cutAway", t.F32X4, [("corner", t.struct("Corner"))])
        input_corner = cut.param(0)
        cut.if_(
            cut.op(IRGpuOp.LT, t.BOOL, cut.extract(t.I32, input_corner, 2), cut.int(0))
        )
        cut.run(IRGpuOp.DISCARD)
        cut.end_if()
        cut.ret(cut.extract(t.F32X4, input_corner, 0))
        module.functions.append(cut.function)
        module.entries.append(
            IRGpuEntry(
                name="cutAway",
                c_name="cutAway__gpu",
                symbol="btrc_cutAway",
                stage=IRGpuStage.PIXEL,
                function_index=4,
                structs=[2],
                inputs=[IRGpuInterfaceField(*varying) for varying in varyings],
                outputs=[
                    IRGpuInterfaceField(
                        "color", t.F32X4, IRGpuInterfaceRole.COLOR, 0, 0
                    )
                ],
                interface_hash=0x3C0FFEE5,
            )
        )
        return module

    # ------------------------------------------------------------------
    # Coverage: every opcode and built-in spelling the other fixtures leave
    # out. It is validated, not run.
    # ------------------------------------------------------------------
    @classmethod
    def _coverage(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        pair = layout.struct(
            "Pair", [("weights", t.array(t.F32, 2)), ("code", t.U32), ("axis", t.F32X3)]
        )
        uniforms = layout.uniforms("everything", [cls.DISPATCH, ("camera", t.F32X4X4)])
        module = IRGpuModule(structs=[pair, uniforms])

        bump = GpuFunctionBuilder("bump", t.VOID, [("amount", t.F32)])
        bump.param(0)
        bump.ret()
        module.functions.append(bump.function)

        f = GpuFunctionBuilder("everything")
        grid = f.local("grid", t.array(t.F32, 2))
        packed = f.local("packed", t.struct("Pair"))
        basis = f.local("basis", t.F32X3X3)
        direction = f.local("direction", t.F32X3)
        position = f.input("global_id")
        element = f.extract(t.U32, position, 0)
        signed = f.op(IRGpuOp.CONVERT, t.I32, element)
        scalar = f.op(IRGpuOp.CONVERT, t.F32, element)
        vector = f.op(IRGpuOp.SPLAT, t.F32X3, scalar)
        integers = f.op(IRGpuOp.SPLAT, t.I32X3, signed)
        unsigned = f.op(IRGpuOp.SPLAT, t.U32X3, element)

        # Literals.
        f.const(t.BOOL, "false")
        f.int(-2147483648)
        f.const(t.U32, "4294967295u")
        f.float("inf")
        f.float("-inf")
        f.float("nan")
        f.float("-0x0p+0")
        f.float("0x1.8p+1")
        f.float("0x1p-149")
        f.float("0x1.fffffep+127")

        # Operators.
        f.op(IRGpuOp.NEG, t.F32, scalar)
        f.op(IRGpuOp.NEG, t.I32, signed)
        f.op(IRGpuOp.NEG, t.I32X3, integers)
        truth = f.op(IRGpuOp.NOT, t.BOOL, f.const(t.BOOL, "true"))
        f.op(IRGpuOp.BIT_NOT, t.U32, element)
        f.op(IRGpuOp.BIT_NOT, t.I32X3, integers)
        f.op(IRGpuOp.SUB, t.I32, signed, f.int(7))
        f.op(IRGpuOp.ADD, t.I32X3, integers, integers)
        f.op(IRGpuOp.MUL, t.I32, signed, signed)
        f.op(IRGpuOp.DIV, t.F32, scalar, f.float(2.0))
        f.op(IRGpuOp.REM, t.F32, scalar, f.float(3.0))
        f.op(IRGpuOp.REM, t.I32, signed, f.int(3))
        f.op(IRGpuOp.BIT_OR, t.U32, element, f.uint(1))
        f.op(IRGpuOp.BIT_XOR, t.U32, element, f.uint(1))
        f.op(IRGpuOp.SHL, t.U32, element, f.uint(3))
        f.op(
            IRGpuOp.SHL, t.I32, signed, f.op(IRGpuOp.BIT_AND, t.I32, signed, f.int(31))
        )
        f.op(
            IRGpuOp.SHR,
            t.I32X3,
            integers,
            f.op(
                IRGpuOp.BIT_AND,
                t.I32X3,
                integers,
                f.op(IRGpuOp.SPLAT, t.I32X3, f.int(31)),
            ),
        )
        f.op(IRGpuOp.SHR, t.U32X3, unsigned, unsigned)
        f.op(IRGpuOp.LOGICAL_AND, t.BOOL, truth, truth)
        f.op(IRGpuOp.LOGICAL_OR, t.BOOL, truth, truth)
        f.op(IRGpuOp.EQ, t.BOOL, vector, vector)
        f.op(IRGpuOp.NE, t.BOOL, integers, integers)
        f.op(IRGpuOp.EQ, t.BOOL, truth, truth)
        f.op(IRGpuOp.NE, t.BOOL, scalar, scalar)
        f.op(IRGpuOp.LT, t.BOOL, scalar, scalar)
        f.op(IRGpuOp.LE, t.BOOL, element, element)
        f.op(IRGpuOp.GT, t.BOOL, signed, signed)
        f.op(IRGpuOp.GE, t.BOOL, scalar, scalar)
        f.op(IRGpuOp.SELECT, t.F32X3, truth, vector, vector)
        bits = f.op(IRGpuOp.BITCAST, t.U32, scalar)
        f.op(IRGpuOp.BITCAST, t.F32, bits)
        f.op(IRGpuOp.BITCAST, t.U32X3, vector)
        f.op(IRGpuOp.CONVERT, t.BOOL, element)
        f.op(IRGpuOp.CONVERT, t.U32, truth)
        f.op(IRGpuOp.CONVERT, t.I32X3, vector)
        f.op(IRGpuOp.CONVERT, t.F32X3, unsigned)

        # Matrices.
        camera = f.load(t.F32X4X4, f.uniform_ref(1, t.F32X4X4))
        small = f.op(IRGpuOp.CONVERT, t.F32X3X3, camera)
        f.op(IRGpuOp.MAT_MUL, t.F32X3X3, small, small)
        f.op(IRGpuOp.MAT_MUL, t.F32X3, small, vector)
        f.op(IRGpuOp.MAT_MUL, t.F32X3, vector, small)
        f.op(IRGpuOp.ADD, t.F32X3X3, small, small)
        f.op(IRGpuOp.MAT_MUL, t.F32X4X4, camera, camera)
        built_matrix = f.op(IRGpuOp.CONSTRUCT, t.F32X3X3, vector, vector, vector)
        f.extract(t.F32X3, small, 1)
        f.op(IRGpuOp.SELECT, t.F32X3X3, truth, small, built_matrix)
        f.store_local(basis, small)
        f.store(f.index_ref(t.F32X3, f.local_ref(basis), signed), vector)
        f.load(
            t.F32,
            f.index_ref(
                t.F32, f.index_ref(t.F32X3, f.local_ref(basis), f.int(2)), signed
            ),
        )
        f.store_local(direction, vector)
        f.store(f.component_ref(t.F32, f.local_ref(direction), 1), scalar)
        f.store(f.index_ref(t.F32, f.local_ref(direction), signed), scalar)

        # Aggregates.
        weights = f.op(IRGpuOp.CONSTRUCT, t.array(t.F32, 2), scalar, scalar)
        f.store(f.local_ref(grid), weights)
        f.load(t.array(t.F32, 2), f.local_ref(grid))
        f.extract(t.F32, weights, 1)
        built = f.op(IRGpuOp.CONSTRUCT, t.struct("Pair"), weights, element, vector)
        other = f.load(t.struct("Pair"), f.local_ref(packed))
        f.op(IRGpuOp.SELECT, t.struct("Pair"), truth, built, other)
        f.op(IRGpuOp.SELECT, t.array(t.F32, 2), truth, weights, weights)
        f.store(f.local_ref(packed), built)
        f.extract(t.array(t.F32, 2), built, 0)
        f.extract(t.U32, built, 1)
        f.value(IRGpuOp.SWIZZLE, t.F32X2, vector, text="zx")
        f.value(IRGpuOp.SWIZZLE, t.F32X4, vector, text="xxzz")
        f.load(t.F32, f.index_ref(t.F32, f.local_ref(grid), f.int(1)))
        f.load(
            t.F32,
            f.index_ref(
                t.F32, f.field_ref(t.array(t.F32, 2), f.local_ref(packed), 0), signed
            ),
        )
        f.store(f.field_ref(t.F32X3, f.local_ref(packed), 2), vector)
        f.store(f.buffer_ref(1, t.struct("Pair"), element), built)
        f.store(
            f.field_ref(t.U32, f.buffer_ref(1, t.struct("Pair"), element), 1), element
        )

        # Calls and built-ins, through every spelling form of gpu.toml.
        f.run(IRGpuOp.CALL, scalar, index=0)
        for name in (
            "abs",
            "sign",
            "floor",
            "ceil",
            "round",
            "trunc",
            "fract",
            "sqrt",
            "inverseSqrt",
            "exp",
            "exp2",
        ):
            f.builtin(name, t.F32, scalar)
        for name in (
            "log",
            "log2",
            "sin",
            "cos",
            "tan",
            "asin",
            "acos",
            "atan",
            "sinh",
            "cosh",
            "tanh",
            "saturate",
        ):
            f.builtin(name, t.F32X3, vector)
        for name in (
            "pow",
            "atan2",
            "step",
            "min",
            "max",
            "distance",
            "dot",
            "reflect",
        ):
            f.builtin(name, t.F32, scalar, scalar)
        f.builtin("length", t.F32, scalar)
        f.builtin("normalize", t.F32, scalar)
        f.builtin("clamp", t.F32, scalar, scalar, scalar)
        f.builtin("mix", t.F32X3, vector, vector, vector)
        f.builtin("mix", t.F32, scalar, scalar, scalar)
        f.builtin("smoothstep", t.F32X3, vector, vector, vector)
        f.builtin("fma", t.F32X3, vector, vector, vector)
        f.builtin("dot", t.F32, vector, vector)
        f.builtin("cross", t.F32X3, vector, vector)
        f.builtin("length", t.F32, vector)
        f.builtin("distance", t.F32, vector, vector)
        f.builtin("normalize", t.F32X3, vector)
        f.builtin("reflect", t.F32X3, vector, vector)
        f.builtin("round", t.F32X3, vector)
        f.builtin("isNan", t.BOOL, scalar)
        f.builtin("isInf", t.BOOL, scalar)
        f.builtin("countOneBits", t.U32, element)
        f.builtin("reverseBits", t.I32X3, integers)
        f.builtin("abs", t.I32, signed)
        f.builtin("abs", t.U32X3, unsigned)
        f.builtin("sign", t.I32, signed)
        f.builtin("sign", t.I32X3, integers)
        f.builtin("min", t.I32X3, integers, integers)
        f.builtin("max", t.U32, element, element)
        f.builtin("clamp", t.U32, element, element, element)
        f.builtin("transpose", t.F32X3X3, small)
        f.builtin("determinant", t.F32, small)
        f.builtin("determinant", t.F32, camera)
        f.ret()

        cls.compute_entry(
            module,
            "everything",
            f.function,
            uniforms,
            [
                cls.buffer(
                    "values", 1, IRGpuAccess.READ_WRITE, t.struct("Pair"), indexed=False
                )
            ],
            IRGpuDispatchShape.GROUPS,
            (4, 4, 4),
            helpers=(0,),
        )
        return module

    # ------------------------------------------------------------------
    # Names: source names that would shadow a WGSL access mode, address
    # space or texel format, a sampler name another declaration holds, and
    # locals named like the emitter's own names.
    # ------------------------------------------------------------------
    @classmethod
    def _names(cls) -> IRGpuModule:
        t = GpuTypes
        layout = GpuLayout()
        sampler_struct = layout.struct("image_sampler", [("weight", t.F32)])
        corner = layout.struct("Corner", [("position", t.F32X4), ("uv", t.F32X2)])
        uniforms = layout.uniforms(
            "copyNames", [cls.DISPATCH, ("btrc_length_read", t.U32)]
        )
        module = IRGpuModule(structs=[sampler_struct, corner, uniforms])

        copy = GpuFunctionBuilder("copyNames")
        v1 = copy.local("v2", t.U32)
        own = copy.local("global_id", t.U32)
        element = copy.element_guard(header=0)
        copy.store_local(v1, copy.load(t.U32, copy.buffer_ref(1, t.U32, element)))
        copy.store_local(own, copy.load_local(v1))
        copy.store(copy.buffer_ref(2, t.U32, element), copy.load_local(own))
        copy.run(
            IRGpuOp.TEXTURE_STORE,
            copy.int(0),
            copy.int(0),
            copy.op(IRGpuOp.SPLAT, t.F32X4, copy.float(1.0)),
            index=3,
        )
        copy.ret()
        entry = cls.compute_entry(
            module,
            "copyNames",
            copy.function,
            uniforms,
            [
                cls.buffer("read", 1, IRGpuAccess.READ, t.U32),
                cls.buffer("storage", 2, IRGpuAccess.READ_WRITE, t.U32),
                cls.texture(
                    "r32float",
                    3,
                    IRGpuResourceKind.STORAGE_TEXTURE,
                    IRGpuAccess.WRITE,
                    format=FORMAT_R32_FLOAT,
                ),
            ],
            IRGpuDispatchShape.ELEMENTS,
            (64, 1, 1),
        )
        entry.structs = [2]

        shade = GpuFunctionBuilder(
            "shadeNames", t.F32X4, [("corner", t.struct("Corner"))]
        )
        stage_in = shade.local("stage_in", t.F32X2)
        input_corner = shade.param(0)
        shade.store_local(stage_in, shade.extract(t.F32X2, input_corner, 1))
        sampled = shade.value(
            IRGpuOp.TEXTURE_SAMPLE,
            t.F32X4,
            shade.load_local(stage_in),
            index=0,
            text="1",
        )
        weight = shade.load(t.F32, shade.uniform_ref(0, t.F32))
        shade.ret(
            shade.op(
                IRGpuOp.MUL, t.F32X4, sampled, shade.op(IRGpuOp.SPLAT, t.F32X4, weight)
            )
        )
        module.functions.append(shade.function)
        pixel_uniforms = layout.uniforms("shadeNames", [("workgroup", t.F32)])
        module.structs.append(pixel_uniforms)
        module.entries.append(
            IRGpuEntry(
                name="shadeNames",
                c_name="shadeNames__gpu",
                symbol="btrc_shadeNames",
                stage=IRGpuStage.PIXEL,
                function_index=1,
                structs=[0, 1, 3],
                uniform_struct=pixel_uniforms.name,
                resources=[
                    cls.texture("image", 0, IRGpuResourceKind.SAMPLED_TEXTURE),
                    IRGpuResource(
                        name="StageOut",
                        slot=2,
                        kind=IRGpuResourceKind.UNIFORM_BLOCK,
                        access=IRGpuAccess.READ,
                        element=GpuTypes.struct(pixel_uniforms.name),
                    ),
                ],
                inputs=[
                    IRGpuInterfaceField(
                        "position", t.F32X4, IRGpuInterfaceRole.POSITION, 0, 0
                    ),
                    IRGpuInterfaceField(
                        "uv", t.F32X2, IRGpuInterfaceRole.VARYING, 0, 1
                    ),
                ],
                outputs=[
                    IRGpuInterfaceField(
                        "color", t.F32X4, IRGpuInterfaceRole.COLOR, 0, 0
                    )
                ],
                interface_hash=0x5EED,
            )
        )
        return module


class WgslRejections:
    """Entries the registry refuses for WGSL (D33): `{key: (module, reason)}`, in the order D33 names features."""

    @classmethod
    def all(cls) -> dict[str, tuple[IRGpuModule, str]]:
        t = GpuTypes
        cases = {
            "formatless.paint": (
                [],
                [
                    WgslFixtures.texture(
                        "canvas",
                        1,
                        IRGpuResourceKind.STORAGE_TEXTURE,
                        IRGpuAccess.WRITE,
                    )
                ],
                [],
                FEATURE_FORMATLESS_STORAGE,
                "WriteTexture2D parameter 'canvas' of 'paint' must name its format",
            ),
            "flags.markAlive": (
                [("alive", t.BOOL), ("weight", t.F32)],
                [
                    WgslFixtures.buffer(
                        "cells", 1, IRGpuAccess.READ_WRITE, t.struct("Cell")
                    )
                ],
                [],
                FEATURE_STORAGE_8BIT,
                "'markAlive' stores the 1-byte type 'bool' in a buffer or struct",
            ),
            "bytes.copyBytes": (
                [],
                [WgslFixtures.buffer("bytes", 1, IRGpuAccess.READ_WRITE, t.U8)],
                [],
                FEATURE_STORAGE_8BIT,
                "'copyBytes' stores the 1-byte type 'unsigned char' in a buffer or struct",
            ),
            "wide.sumWide": (
                [],
                [WgslFixtures.buffer("totals", 1, IRGpuAccess.READ_WRITE, t.F32)],
                [("total", t.I64)],
                FEATURE_INT64,
                "'sumWide' uses the 64-bit type 'int64_t'",
            ),
            "wide.sumUnsigned": (
                [],
                [WgslFixtures.buffer("totals", 1, IRGpuAccess.READ_WRITE, t.U64)],
                [],
                FEATURE_INT64,
                "'sumUnsigned' uses the 64-bit type 'uint64_t'",
            ),
            "halves.packHalves": (
                [],
                [WgslFixtures.buffer("halves", 1, IRGpuAccess.READ_WRITE, t.F16)],
                [],
                FEATURE_FLOAT16 | FEATURE_STORAGE_16BIT,
                "'packHalves' uses 'Float16'",
            ),
            "halves.packBrains": (
                [],
                [WgslFixtures.buffer("brains", 1, IRGpuAccess.READ_WRITE, t.BF16)],
                [],
                FEATURE_BFLOAT16 | FEATURE_STORAGE_16BIT,
                "'packBrains' uses 'BFloat16'",
            ),
            "halves.storeHalves": (
                [],
                [WgslFixtures.buffer("halves", 1, IRGpuAccess.READ_WRITE, t.F16)],
                [],
                FEATURE_STORAGE_16BIT,
                "'storeHalves' uses 'Float16'",
            ),
        }
        rejections = {}
        for key, (fields, resources, locals, features, reason) in cases.items():
            name = key.split(".")[1]
            layout = GpuLayout()
            structs = [layout.struct("Cell", fields)] if fields else []
            structs.append(layout.uniforms(name, [WgslFixtures.DISPATCH]))
            module = IRGpuModule(structs=structs)
            f = GpuFunctionBuilder(name)
            for local_name, local_type in locals:
                f.local(local_name, local_type)
            f.element_guard()
            f.ret()
            WgslFixtures.compute_entry(
                module,
                name,
                f.function,
                structs[-1],
                resources,
                IRGpuDispatchShape.ELEMENTS,
                (64, 1, 1),
                features,
            )
            rejections[key] = (module, reason)
        return rejections


class WgslSources:
    """Programs the reference compiler lowers to `IRGpuModule`s through `GpuModuleBuilder`.

    They need nothing but the language, so Stage 3 and Stage 4 run on them
    alone; together they reach every stage, context and resource kind
    WGSL can carry.
    """

    PROGRAMS: ClassVar[dict[str, str]] = {
        "particles": """
struct Particle {
	Float3 position;
	float mass;
	Float3 velocity;
	int tags[3];
}

int smaller(int a, int b) {
	return a < b ? a : b;
}

@gpu compute
void integrate(ElementIndex element, ReadWriteBuffer<Particle> particles, ReadBuffer<float> weights, float dt, int steps) {
	Particle p = particles[element.index];
	for (int i = 0; i < steps; i++) {
		p.velocity = p.velocity + Float3(0.0, -9.8, 0.0) * dt;
		p.position += p.velocity * dt;
	}
	p.mass = weights[element.index + 1] * 2.0;
	p.tags[smaller(steps, 2)] = element.count / steps;
	particles[element.index] = p;
	particles[element.index].velocity.x = 0.0f;
}

int main() {
	return 0;
}
""",
        "stroke": """
struct StrokeSettings {
	float radius;
	Float2 startPoint;
	int erase;
}

float falloff(float distance, float radius) {
	if (distance >= radius) {
		return 0.0;
	}
	float t = 1.0 - distance / radius;
	return t * t;
}

@gpu compute
void paintStroke(PixelCoordinate pixel, StrokeSettings settings, ReadTexture2D previousMask, WriteTexture2D<R32Float> nextMask) {
	Float2 here = Float2(pixel.column, pixel.row);
	float d = length(here - settings.startPoint);
	float previous = previousMask.load(pixel.column, pixel.row).x;
	float amount = falloff(d, settings.radius);
	float next = settings.erase != 0 ? max(previous - amount, 0.0) : min(previous + amount, 1.0);
	nextMask.store(pixel.column, pixel.row, Float4(next, 0.0, 0.0, 1.0));
}

int main() {
	return 0;
}
""",
        "tiles": """
@gpu compute(workgroup = [64])
void reverseTiles(WorkgroupPosition position, ReadWriteBuffer<float> values, SharedMemory<float, 64> tile, ReadWriteBuffer<Atomic<uint>> bins) {
	int local = position.localIndex.x;
	int global = position.globalIndex.x;
	tile[local] = values[global];
	workgroupBarrier();
	float mirrored = tile[63 - local];
	switch (local % 4) {
		case 0:
			values[global] = mirrored;
			break;
		case 1:
		case 2:
			values[global] = mirrored * 2.0;
			break;
		default:
			values[global] = -mirrored;
			break;
	}
	uint previous = bins[local % 8].fetchAdd(1u);
	int steps = 0;
	while (steps < 4) {
		steps++;
		if (steps == 2) {
			continue;
		}
		values[global] += 1.0;
	}
}

int main() {
	return 0;
}
""",
        "pipeline": """
struct Vertex {
	Float3 position;
	Float2 uv;
}

struct Corner {
	@position Float4 position;
	Float2 uv;
	@flat int layer;
}

struct Targets {
	Float4 color;
	UInt4 ids;
}

@gpu vertex
Corner placeCorner(VertexContext context, @vertex_input Vertex vertex, Matrix4x4 transform) {
	Corner corner;
	corner.position = transform * Float4(vertex.position, 1.0);
	corner.uv = vertex.uv;
	corner.layer = context.instanceIndex;
	return corner;
}

@gpu pixel
Targets shadeCorner(Corner corner, SampledTexture2D image, Texture2DArray layers, float fade) {
	if (corner.uv.x < 0.0) {
		discardPixel();
	}
	Float4 color = image.sample(corner.uv) * fade + layers.sampleLevel(corner.uv, corner.layer, 0.0);
	Targets targets;
	targets.color = color;
	targets.ids = UInt4(1u, 2u, 3u, 4u);
	return targets;
}

int main() {
	return 0;
}
""",
    }

    @classmethod
    def module(cls, name: str) -> IRGpuModule:
        program = Parser(Lexer(cls.PROGRAMS[name]).tokenize()).parse()
        analyzed = SemanticAnalyzer().analyze(program)
        errors = [
            diagnostic
            for diagnostic in analyzed.diags
            if diagnostic.severity == "error"
        ]
        assert not errors, [
            f"{error.message} at {error.line}:{error.col}" for error in errors
        ]
        module = GpuModuleBuilder(analyzed.gpu_program).build()
        assert module is not None, name
        return module

    @classmethod
    def all(cls) -> dict[str, IRGpuModule]:
        return {"source_" + name: cls.module(name) for name in cls.PROGRAMS}


class Naga:
    """Runs `naga` on WGSL text, or skips when it is not on PATH."""

    @classmethod
    def require(cls) -> str:
        tool = shutil.which("naga")
        if tool is None:
            pytest.skip(REQUIRES_NAGA)
        return tool

    @classmethod
    def validate(cls, directory: Path, texts: dict[str, str]) -> dict[str, str]:
        """`{key: naga's complaint}` for every text naga rejects."""
        tool = cls.require()
        failures = {}
        for key, text in texts.items():
            path = directory / f"{key}.wgsl"
            path.write_text(text, encoding="utf-8")
            result = subprocess.run(
                [tool, str(path)], capture_output=True, text=True, timeout=120
            )
            if result.returncode != 0:
                failures[key] = result.stderr + result.stdout
        return failures


@pytest.fixture(scope="module")
def emitted() -> dict[str, str]:
    return WgslFixtures.emitted()


@pytest.fixture(scope="module")
def source_modules() -> dict[str, IRGpuModule]:
    return WgslSources.all()


def test_fixture_entries_are_the_committed_set():
    committed = {path.stem for path in WgslFixtures.GOLDEN_DIRECTORY.glob("*.wgsl")}
    assert committed == set(WgslFixtures.entries())


@pytest.mark.parametrize("key", WgslFixtures.entries())
def test_emitted_text_equals_the_committed_text(emitted, key):
    assert emitted[key] == WgslFixtures.golden(key)


@pytest.mark.parametrize("key", WgslFixtures.entries())
def test_text_is_reproducible_and_well_formed(emitted, key):
    text = emitted[key]
    assert text == WgslFixtures.emitted()[key]
    assert (
        text.endswith("}\n") and not text.endswith("\n\n") and not text.startswith("\n")
    )
    assert "\t" not in text and "\r" not in text and "__" not in text
    for line in text.splitlines():
        assert line == line.rstrip()
        assert (len(line) - len(line.lstrip(" "))) % 4 == 0


def test_every_opcode_is_emitted_by_some_fixture():
    used = set()
    for module in WgslFixtures.all().values():
        for function in module.functions:
            used.update(instruction.op for instruction in function.instructions)
    assert used == set(IRGpuOp)


def test_every_value_builtin_and_wgsl_spelling_is_emitted_by_some_fixture():
    """Each built-in row and each key of its WGSL spelling table reaches the emitter."""
    catalog = GpuCatalog.shared()
    reached: set[tuple[str, str]] = set()
    for module in WgslFixtures.all().values():
        for function in module.functions:
            types = {
                instruction.result: instruction.type
                for instruction in function.instructions
            }
            for instruction in function.instructions:
                if instruction.op is not IRGpuOp.BUILTIN:
                    continue
                row = catalog.function(instruction.text)
                operand = (
                    types[instruction.operands[0]] if instruction.operands else None
                )
                keys = [key for key, _ in row.wgsl]
                key = "default"
                if operand is not None:
                    scalar = "" if operand.scalar is None else operand.scalar.value
                    candidate = catalog.operand_class(
                        GpuType(
                            operand.kind.value, scalar, operand.rows, operand.columns
                        )
                    )
                    key = candidate if candidate in keys else "default"
                reached.add((instruction.text, key))
    expected = {
        (row.name, key)
        for row in GPU_FUNCTION_ROWS
        if row.op == "builtin"
        for key, _ in row.wgsl
    }
    assert expected <= reached


def test_vector_and_matrix_spellings_are_the_catalogs():
    """The emitter composes `vecN<T>` and `matCxR<T>`; gpu.toml's `wgsl` column states the same."""
    for row in GPU_VALUE_TYPE_ROWS:
        kind = IRGpuTypeKind.MATRIX if row.columns else IRGpuTypeKind.VECTOR
        type = IRGpuType(
            kind=kind,
            scalar=IRGpuScalar(row.scalar),
            rows=row.rows,
            columns=row.columns,
        )
        layout = GpuLayout()
        holder = layout.struct("Holder", [("value", type)])
        module = IRGpuModule(structs=[holder])
        f = GpuFunctionBuilder("probe")
        f.local("held", GpuTypes.struct("Holder"))
        f.ret()
        WgslFixtures.compute_entry(
            module, "probe", f.function, None, [], IRGpuDispatchShape.GROUPS, (1, 1, 1)
        )
        text = WgslEmitter.emit(module, module.entries[0])
        assert re.search(
            r"    (@size\(16\) )?value: " + re.escape(row.wgsl) + ",\n", text
        ), (row.name, text)


def test_duty_table_rows(emitted):
    """Section 4.4, column WGSL: one assertion per row an emitter owns."""

    saxpy = emitted["saxpy.saxpy"]
    assert (
        "@group(0) @binding(0) var<storage, read> uniforms: saxpy_GpuUniforms;" in saxpy
    )
    assert "@group(0) @binding(1) var<storage, read> x: array<f32>;" in saxpy
    assert "@group(0) @binding(2) var<storage, read_write> y: array<f32>;" in saxpy
    assert "    @size(16) offset: vec3<f32>,\n" in saxpy and "    bias: f32,\n" in saxpy
    assert "@compute @workgroup_size(64, 1, 1)\nfn btrc_saxpy(" in saxpy
    assert "@builtin(global_invocation_id) global_id: vec3<u32>" in saxpy

    textures = emitted["textures.invert"]
    assert "@group(0) @binding(1) var source: texture_2d<f32>;" in textures
    assert (
        "@group(0) @binding(2) var canvas: texture_storage_2d<rgba8unorm, write>;"
        in textures
    )
    assert "@group(0) @binding(3) var overlay: texture_2d<f32>;" in textures
    assert "@group(0) @binding(4) var overlay_sampler: sampler;" in textures
    assert (
        "@group(0) @binding(5) var counts: texture_storage_2d<r32uint, write>;"
        in textures
    )
    assert "textureSampleLevel(overlay, overlay_sampler, " in textures
    assert "@compute @workgroup_size(8, 8, 1)" in textures

    layers = emitted["layers.gather"]
    assert (
        "var layers: texture_2d_array<f32>;" in layers
        and "var volume: texture_3d<f32>;" in layers
    )
    assert (
        "var labels: texture_2d<i32>;" in layers
        and "var masks: texture_2d<u32>;" in layers
    )
    assert "@group(0) @binding(6) var nearest: sampler;" in layers
    assert "textureSampleLevel(plain, nearest, " in layers
    assert "@builtin(local_invocation_id) local_id: vec3<u32>" in layers
    assert "@builtin(workgroup_id) group_id: vec3<u32>" in layers

    shared = emitted["shared.reverseTiles"]
    assert "var<workgroup> tile: array<f32, 64>;" in shared
    assert "var<workgroup> live: array<atomic<i32>, 1>;" in shared
    assert "workgroupBarrier();" in shared

    histogram = emitted["histogram.histogram"]
    assert (
        "@group(0) @binding(2) var<storage, read_write> bins: array<atomic<u32>>;"
        in histogram
    )
    for function in (
        "atomicAdd",
        "atomicSub",
        "atomicAnd",
        "atomicOr",
        "atomicXor",
        "atomicMin",
        "atomicMax",
    ):
        assert function + "(&bins[" in histogram
    assert "atomicExchange(&bins[" in histogram

    vertex = emitted["render.placeCorner"]
    assert (
        "    @location(0) a0: vec3<f32>,\n" in vertex
        and "    @location(2) a2: vec2<f32>,\n" in vertex
    )
    assert "    @builtin(position) position: vec4<f32>,\n" in vertex
    assert "    @location(1) @interpolate(flat) v1: i32,\n" in vertex
    assert "@vertex\nfn btrc_placeCorner(stage_in: StageIn, " in vertex
    assert "@builtin(vertex_index) vertex_index: u32" in vertex
    assert "@builtin(instance_index) instance_index: u32" in vertex
    assert "@group(0) @binding(0) var<storage, read> uniforms" in vertex
    # Clip space and texture origin are WGSL's own: nothing is negated or flipped.
    assert "-v" not in vertex and "1.0f - " not in vertex

    color = emitted["render.colorCorner"]
    assert "@group(1) @binding(0) var<storage, read> uniforms" in color
    assert "@group(1) @binding(1) var image: texture_2d<f32>;" in color
    assert "@group(1) @binding(2) var image_sampler: sampler;" in color
    assert "textureSample(image, image_sampler, " in color
    assert "@fragment\nfn btrc_colorCorner(stage_in: StageIn) -> StageOut {" in color

    split = emitted["render.splitTargets"]
    assert "    @location(0) c0: vec4<f32>,\n    @location(1) c1: vec4<u32>,\n" in split
    assert "        discard;\n        return vec2<f32>();\n" in split
    assert "        discard;\n        return StageOut();\n" in emitted["render.cutAway"]


def test_names_never_shadow_what_wgsl_resolves_by_name(emitted):
    names = emitted["names.copyNames"]
    assert "var<storage, read> read_: array<u32>;" in names
    assert "var<storage, read_write> storage_: array<u32>;" in names
    assert "var r32float_: texture_storage_2d<r32float, write>;" in names
    # Source locals keep their names; the emitter's own names step aside.
    assert "    var v2: u32;\n    var global_id: u32;\n" in names
    assert "@builtin(global_invocation_id) global_id_: vec3<u32>" in names
    assert "let v2_: " in names
    shade = emitted["names.shadeNames"]
    assert "struct image_sampler {" in shade and "var image_sampler_: sampler;" in shade
    assert (
        "var<storage, read> StageOut: shadeNames_GpuUniforms;" in shade
        and "struct StageOut_ {" in shade
    )
    assert (
        "    var stage_in: vec2<f32>;\n" in shade
        and "(stage_in_: StageIn) -> StageOut_ {" in shade
    )
    assert "workgroup: f32," in shade
    helpers = emitted["helpers.applyPoly"]
    assert "fn note(read_: f32) {" in helpers


def test_literals_are_spelled_for_wgsl(emitted):
    coverage = emitted["coverage.everything"]
    for literal in (
        "= -2147483648;",
        "= 4294967295u;",
        "= bitcast<f32>(0x7f800000u);",
        "= bitcast<f32>(0xff800000u);",
        "= bitcast<f32>(0x7fc00000u);",
        "= -0x0p+0f;",
        "= 0x1.8p+1f;",
        "= 0x1p-149f;",
        "= 0x1.fffffep+127f;",
        "= false;",
    ):
        assert literal in coverage


def test_wgsl_constructs_the_ir_leaves_to_the_backend(emitted):
    coverage = emitted["coverage.everything"]
    # Shift counts are unsigned in WGSL.
    assert re.search(r"= v\d+ << bitcast<u32>\(v\d+\);", coverage)
    assert re.search(r"= v\d+ >> bitcast<vec3<u32>>\(v\d+\);", coverage)
    # Vector equality is a bool, select takes (false, true, condition).
    assert re.search(r": bool = all\(v\d+ == v\d+\);", coverage)
    assert re.search(r": bool = any\(v\d+ != v\d+\);", coverage)
    assert re.search(r": vec3<f32> = select\(v\d+, v\d+, v\d+\);", coverage)
    # WGSL's select takes no matrix, array or struct.
    for type in ("mat3x3<f32>", "Pair", r"array<f32, 2>"):
        assert re.search(
            r"    var v\d+: "
            + re.escape(type)
            + r" = v\d+;\n    if \(v\d+\) \{\n        v\d+ = v\d+;\n    \}",
            coverage,
        )
    # A smaller matrix is the upper-left block.
    assert re.search(
        r"mat3x3<f32>\(v\d+\[0\]\.xyz, v\d+\[1\]\.xyz, v\d+\[2\]\.xyz\)", coverage
    )
    # Signed arithmetic wraps natively in WGSL (gpu.toml, signed_wrapping).
    assert re.search(r": i32 = v\d+ \* v\d+;", coverage) and re.search(
        r": vec3<i32> = -v\d+;", coverage
    )
    # Built-ins through the catalog: identifiers called with their arguments, templates expanded.
    assert re.search(
        r": f32 = \(sign\(v\d+\) \* floor\(abs\(v\d+\) \+ 0\.5\)\);", coverage
    )
    assert re.search(r": f32 = abs\(v\d+\);", coverage) and re.search(
        r": f32 = sign\(v\d+\);", coverage
    )
    assert re.search(r": bool = \(v\d+ != v\d+\);", coverage)
    assert re.search(r": f32 = inverseSqrt\(v\d+\);", coverage)


def test_struct_offsets_are_checked_against_the_ir():
    module = WgslFixtures.module("saxpy")
    module.structs[0].fields[1].offset = 8
    with pytest.raises(
        GpuEmissionError,
        match=r"member 'Scale\.offset' lies at offset 16 in WGSL but at 8 in the IR",
    ):
        WgslEmitter.emit(module, module.entries[0])
    module = WgslFixtures.module("saxpy")
    module.structs[0].size = 40
    with pytest.raises(
        GpuEmissionError, match="struct 'Scale' has size 48 in WGSL but 40 in the IR"
    ):
        WgslEmitter.emit(module, module.entries[0])


def emit_broken(mutate) -> str:
    """Emit `saxpy` after `mutate` has broken an invariant of its function."""
    module = WgslFixtures.module("saxpy")
    mutate(module.functions[0])
    return WgslEmitter.emit(module, module.entries[0])


def test_a_broken_invariant_is_an_internal_error():
    t = GpuTypes

    def undefined_value(function):
        function.instructions.insert(
            0, IRGpuInstruction(op=IRGpuOp.NEG, result=1, type=t.F32, operands=[9])
        )

    def unknown_builtin(function):
        function.instructions.insert(
            0,
            IRGpuInstruction(
                op=IRGpuOp.BUILTIN, result=1, type=t.F32, text="frobnicate"
            ),
        )

    def stray_close(function):
        function.instructions.insert(0, IRGpuInstruction(op=IRGpuOp.END_LOOP))

    def unclosed(function):
        function.instructions.append(
            IRGpuInstruction(op=IRGpuOp.LOOP, labels=[1, 2, 3, 4])
        )

    def wide_local(function):
        function.locals.append(IRGpuSlot(name="wide", type=t.I64))

    def outside_call(function):
        function.value_count += 1
        function.instructions.insert(
            0,
            IRGpuInstruction(
                op=IRGpuOp.CALL, result=function.value_count, type=t.F32, index=7
            ),
        )

    for mutate, message in (
        (undefined_value, "used before it is defined"),
        (unknown_builtin, "unknown built-in 'frobnicate'"),
        (stray_close, "not the innermost open one"),
        (unclosed, "a region is still open"),
        (wide_local, "WGSL has no type for 'i64'"),
        (outside_call, "call #7 is not one of the entry's helpers"),
    ):
        with pytest.raises(GpuEmissionError, match=message):
            emit_broken(mutate)


def test_a_switchbreak_inside_a_nested_loop_is_refused():
    """A WGSL `break` in a loop leaves the loop, so it cannot leave the switch around it."""
    module = WgslFixtures.module("saxpy")
    f = GpuFunctionBuilder("nested")
    f.switch(f.int(0))
    f.default()
    f.loop()
    f.switch_break()
    f.end_loop()
    f.end_switch()
    f.ret()
    module.functions[0] = f.function
    with pytest.raises(GpuEmissionError, match="switchbreak lies inside a loop"):
        WgslEmitter.emit(module, module.entries[0])


def test_a_texel_of_another_component_type_is_refused():
    module = WgslFixtures.module("textures")
    function = module.functions[0]
    store = next(
        instruction
        for instruction in reversed(function.instructions)
        if instruction.op is IRGpuOp.TEXTURE_STORE and instruction.index == 5
    )
    store.index = 2
    with pytest.raises(
        GpuEmissionError, match="texture 'canvas' holds f32 texels but the IR moves u32"
    ):
        WgslEmitter.emit(module, module.entries[0])


def test_the_registry_reports_d33_for_each_feature_wgsl_lacks():
    registry = GpuShaderEmitters(("wgsl",), False)
    for key, (module, reason) in WgslRejections.all().items():
        assert registry.wgsl_rejection(module, module.entries[0]) == reason, key
        with pytest.raises(GpuTargetError) as raised:
            registry.payloads(module, module.entries[0])
        assert str(raised.value) == "--gpu-target wgsl: " + reason


def test_the_registry_drops_wgsl_silently_when_only_auto_added_it():
    registry = GpuShaderEmitters((), False, runtime_targets=("wgsl",))
    for module, _ in WgslRejections.all().values():
        assert registry.payloads(module, module.entries[0]) == ()
    module = WgslFixtures.module("saxpy")
    assert [
        payload.suffix for payload in registry.payloads(module, module.entries[0])
    ] == ["wgsl"]


def test_the_registry_carries_the_emitted_text():
    registry = GpuShaderEmitters(("wgsl",), False)
    for name, module in WgslFixtures.all().items():
        for entry in module.entries:
            assert registry.wgsl_rejection(module, entry) is None, name
            (payload,) = registry.payloads(module, entry)
            assert payload.suffix == "wgsl" and payload.format == 5
            assert payload.text == WgslEmitter.emit(module, entry)


def test_naga_accepts_every_fixture(emitted, tmp_path):
    assert Naga.validate(tmp_path, emitted) == {}


def test_naga_accepts_what_stage_4_builds(source_modules, tmp_path):
    registry = GpuShaderEmitters(("wgsl",), False)
    texts = {}
    for name, module in source_modules.items():
        for entry in module.entries:
            assert registry.wgsl_rejection(module, entry) is None, (name, entry.name)
            texts[name + "." + entry.name] = WgslEmitter.emit(module, entry)
    assert len(texts) == 5
    assert Naga.validate(tmp_path, texts) == {}


def corpus_payloads(source: Path, directory: Path) -> dict[str, str] | None:
    """The WGSL payloads the reference compiler embeds for one program, keyed by descriptor name.

    Section 4.3: `static const char E__wgsl[] = {..., 0};`. None when the
    program has an entry WGSL cannot carry (D33).
    """
    generated = directory / f"{source.stem}.c"
    command = [
        sys.executable,
        "-m",
        "src.compiler.python.main",
        str(source),
        "--no-cache",
        "--gpu-target",
        "wgsl",
    ]
    result = subprocess.run(
        [*command, "-o", str(generated)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if result.returncode != 0 and "--gpu-target wgsl: " in result.stderr:
        return None
    assert result.returncode == 0, result.stderr
    return WgslPayloads.read(generated.read_text(encoding="utf-8"), source.stem)


class WgslPayloads:
    """The WGSL byte arrays of an emitted C unit."""

    PATTERN: ClassVar[re.Pattern[str]] = re.compile(
        r"static const char (\w+)__wgsl\[\] = \{([^}]*)\};"
    )

    @classmethod
    def read(cls, text: str, stem: str) -> dict[str, str]:
        payloads = {}
        for match in cls.PATTERN.finditer(text):
            values = [
                int(value)
                for value in match.group(2).replace("\n", " ").split(",")
                if value.strip()
            ]
            assert values[-1] == 0
            payloads[f"{stem}.{match.group(1)}"] = bytes(values[:-1]).decode("utf-8")
        return payloads


def test_naga_accepts_every_wgsl_payload_of_the_gpu_corpus(tmp_path):
    Naga.require()
    corpus = ROOT / "tests/corpus"
    texts: dict[str, str] = {}
    for relative in sorted(language_test_files(corpus)):
        if Path(relative).parts[0] != "gpu":
            continue
        payloads = corpus_payloads(corpus / relative, tmp_path)
        if payloads is not None:
            texts.update(payloads)
    assert texts, "the GPU corpus embeds no WGSL payload"
    assert Naga.validate(tmp_path, texts) == {}


if __name__ == "__main__":
    WgslFixtures.write_goldens()
