"""Runs compute entries on Metal and on Vulkan and compares their outputs.

``tests/native/gpu/vulkan/KernelRunner.c`` runs every kernel a generated
``RunnerKernels.h`` lists on one backend's driver table, with inputs that
depend only on the kernel, slot and element, and prints each output's
bytes. This module writes that header, builds the runner with both
backends, and compares the two runs by the IR element types with the
tolerances of docs/design/gpu-native.md, section 9.4 (and 11.4): 1 ULP for a
kernel built from ``+ - * /``, ``sqrt``, ``fma``, comparisons, conversions
and the built-ins that do not round, 4 ULP otherwise, and 1/255 per channel
for an 8-bit texture.

A kernel comes either from a hand-built ``IRGpuModule`` (its descriptor is
written by ``ShaderHeader``, with MSL from ``MslEmitter``), or from a
corpus program: its descriptors are taken from the C the reference compiler
writes with ``--gpu-target msl,spirv`` (section 4.3) and its IR from
``--emit-gpu-ir`` (section 3.4), which ``GpuIrDump`` reads back.
"""

from __future__ import annotations

import platform
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuDispatchShape,
    IRGpuEntry,
    IRGpuField,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuOp,
    IRGpuResource,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuSharedMemory,
    IRGpuStage,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)
from tests.harness.c_toolchains import configured_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT
from tests.unit.python.gpu_vulkan_harness import DRIVER, DRIVER_HEADER_DIRECTORY, PROBES, STRICT_C11

REPO = Path(__file__).resolve().parents[3]
METAL_DRIVER = REPO / "src" / "stdlib" / "GPU" / "Metal" / "MetalDriver.m"
RUNNER = PROBES / "KernelRunner.c"
RUN_TIMEOUT = 300
UNAVAILABLE = 3

# Built-ins whose result is the correctly rounded (or exact) value on both
# backends; any other built-in puts its kernel in the 4 ULP class.
EXACT_BUILTINS = frozenset(
    {
        "abs", "ceil", "clamp", "countOneBits", "floor", "fma", "fract", "isInf", "isNan", "max", "min",
        "reverseBits", "round", "saturate", "sign", "sqrt", "step", "transpose", "trunc",
    }
)  # fmt: skip
EXACT_ULP = 1
TRANSCENDENTAL_ULP = 4
COMMUTATIVE_ATOMICS = frozenset({"add", "sub", "and", "or", "xor", "min", "max"})
ELEMENTS = 256
SIDE = 16

_SCALARS = {
    IRGpuScalar.FLOAT: ("RUNNER_F32", 4),
    IRGpuScalar.FLOAT16: ("RUNNER_F16", 2),
    IRGpuScalar.BFLOAT16: ("RUNNER_BF16", 2),
    IRGpuScalar.INT: ("RUNNER_I32", 4),
    IRGpuScalar.UINT: ("RUNNER_U32", 4),
    IRGpuScalar.INT64: ("RUNNER_I64", 8),
    IRGpuScalar.UINT64: ("RUNNER_U64", 8),
    IRGpuScalar.UINT8: ("RUNNER_U8", 1),
    IRGpuScalar.BOOL: ("RUNNER_BOOL", 1),
}
# BtrcGpuFormat values (btrc_gpu_driver.h) and how their texels compare:
# bytes per texel, then the channel kind.
_FORMATS = {
    1: (1, "unorm8"),
    2: (2, "unorm8"),
    3: (4, "unorm8"),
    4: (4, "unorm8"),
    5: (4, "unorm8"),
    6: (4, "unorm8"),
    7: (4, "rgb10a2"),
    8: (2, "u16"),
    9: (2, "f16"),
    10: (4, "f16"),
    11: (8, "f16"),
    12: (4, "u32"),
    13: (4, "u32"),
    14: (4, "f32"),
    15: (8, "f32"),
    16: (16, "f32"),
}
FORMAT_RGBA8_UNORM = 3
FORMAT_R32_UINT = 12
FORMAT_R32_SINT = 13


# ---------------------------------------------------------------------------
# Reading the canonical dump back
# ---------------------------------------------------------------------------


class GpuIrDump:
    """Reads the ``--emit-gpu-ir`` text of section 3.4 back into an
    ``IRGpuModule``: structs, function instructions and entries with their
    resources and shared memory. Interface fields, vertex buffers and the
    hash are not needed for compute runs and are skipped."""

    _KINDS: ClassVar[dict[str, IRGpuResourceKind]] = {
        "uniform": IRGpuResourceKind.UNIFORM_BLOCK,
        "buffer": IRGpuResourceKind.BUFFER,
        "texture": IRGpuResourceKind.TEXTURE,
        "storage": IRGpuResourceKind.STORAGE_TEXTURE,
        "sampled": IRGpuResourceKind.SAMPLED_TEXTURE,
        "sampler": IRGpuResourceKind.SAMPLER,
    }
    _ACCESS: ClassVar[dict[str, IRGpuAccess]] = {
        "read": IRGpuAccess.READ,
        "write": IRGpuAccess.WRITE,
        "readwrite": IRGpuAccess.READ_WRITE,
    }
    _SHAPES: ClassVar[dict[str, IRGpuDispatchShape]] = {
        "elements": IRGpuDispatchShape.ELEMENTS,
        "pixels": IRGpuDispatchShape.PIXELS,
        "groups": IRGpuDispatchShape.GROUPS,
    }
    _INSTRUCTION = re.compile(r"^(?:%(?P<result>\d+) = )?(?P<op>[a-z.]+)(?P<rest>.*)$")
    _TOKENS = re.compile(r'"[^"]*"|\S+')

    @classmethod
    def type(cls, text: str) -> IRGpuType:
        if text == "void":
            return IRGpuType()
        if text.startswith("["):
            element, length = text[1:-1].rsplit(";", 1)
            return IRGpuType(kind=IRGpuTypeKind.ARRAY, element=cls.type(element), length=int(length))
        if text.startswith("struct."):
            return IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=text[len("struct.") :])
        if text.startswith("atomic."):
            return IRGpuType(kind=IRGpuTypeKind.ATOMIC, scalar=IRGpuScalar(text[len("atomic.") :]))
        parts = text.split("x")
        scalar = IRGpuScalar(parts[0])
        if len(parts) == 1:
            return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=scalar)
        if len(parts) == 2:
            return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=scalar, rows=int(parts[1]))
        return IRGpuType(kind=IRGpuTypeKind.MATRIX, scalar=scalar, columns=int(parts[1]), rows=int(parts[2]))

    @classmethod
    def _attributes(cls, words: list[str]) -> dict[str, str]:
        return dict(word.split("=", 1) for word in words if "=" in word)

    @classmethod
    def _instruction(cls, text: str) -> IRGpuInstruction:
        matched = cls._INSTRUCTION.match(text.strip())
        assert matched is not None, f"not an instruction: {text!r}"
        instruction = IRGpuInstruction(op=IRGpuOp(matched.group("op")))
        if matched.group("result"):
            instruction.result = int(matched.group("result"))
        for token in cls._TOKENS.findall(matched.group("rest")):
            if token.startswith("%"):
                instruction.operands.append(int(token[1:]))
            elif token.startswith("#"):
                instruction.index = int(token[1:])
            elif token.startswith('"'):
                instruction.text = token[1:-1]
            elif token.startswith("^"):
                instruction.labels = [int(label) for label in token[1:].split(",")]
            elif token.startswith("@"):
                instruction.line = int(token[1:])
            else:
                instruction.type = cls.type(token)
        return instruction

    @classmethod
    def parse(cls, text: str) -> IRGpuModule:
        module = IRGpuModule()
        lines = text.splitlines()
        assert lines and lines[0] == "gpu-module", "not a canonical GPU IR dump"
        struct: IRGpuStruct | None = None
        function: IRGpuFunction | None = None
        entry: IRGpuEntry | None = None
        for line in lines[1:]:
            words = line.split()
            if not words:
                continue
            if not line.startswith(" "):
                struct = function = entry = None
                if words[0] == "struct":
                    attributes = cls._attributes(words[2:])
                    struct = IRGpuStruct(
                        name=words[1],
                        size=int(attributes["size"]),
                        align=int(attributes["align"]),
                        c_name=attributes.get("c", ""),
                    )
                    module.structs.append(struct)
                elif words[0] == "function":
                    name = line.split(" ", 2)[2].split("(", 1)[0]
                    function = IRGpuFunction(name=name, return_type=cls.type(line.rsplit("-> ", 1)[1].split()[0]))
                    module.functions.append(function)
                elif words[0] == "entry":
                    attributes = cls._attributes(words[4:])
                    entry = IRGpuEntry(
                        name=words[3],
                        c_name=attributes.get("c", ""),
                        symbol=attributes["symbol"],
                        stage=IRGpuStage(words[2]),
                        function_index=int(attributes["function"]),
                        required_features=int(attributes["features"], 16),
                    )
                    module.entries.append(entry)
                continue
            if struct is not None and words[0] == "field":
                attributes = cls._attributes(words[3:])
                struct.fields.append(
                    IRGpuField(
                        name=words[1],
                        type=cls.type(words[2]),
                        offset=int(attributes["offset"]),
                        size=int(attributes["size"]),
                        align=int(attributes["align"]),
                    )
                )
            elif function is not None:
                if words[0] != "local":
                    function.instructions.append(cls._instruction(line))
            elif entry is not None:
                cls._entry_line(entry, words)
        return module

    @classmethod
    def _entry_line(cls, entry: IRGpuEntry, words: list[str]) -> None:
        head = words[0]
        if head == "functions":
            entry.functions = [int(word) for word in words[1:]]
        elif head == "structs":
            entry.structs = [int(word) for word in words[1:]]
        elif head == "uniform":
            entry.uniform_struct = words[1]
        elif head == "workgroup":
            entry.workgroup_size = (int(words[1]), int(words[2]), int(words[3]))
            entry.dispatch_shape = cls._SHAPES[cls._attributes(words[4:])["shape"]]
        elif head == "resource":
            attributes = cls._attributes(words[5:])
            element = attributes.get("element", "-")
            sample = attributes.get("sample", "-")
            entry.resources.append(
                IRGpuResource(
                    name=words[2],
                    slot=int(words[1]),
                    kind=cls._KINDS[words[3]],
                    access=cls._ACCESS[words[4]],
                    element=None if element == "-" else cls.type(element),
                    dimension=int(attributes.get("dimension", "0")),
                    sample_type=None if sample == "-" else IRGpuScalar(sample),
                    format=int(attributes.get("format", "0")),
                    element_indexed=attributes.get("indexed", "0") == "1",
                )
            )
        elif head == "shared":
            entry.shared.append(
                IRGpuSharedMemory(
                    name=words[2],
                    element=cls.type(words[3]),
                    length=int(cls._attributes(words[4:])["length"]),
                )
            )


# ---------------------------------------------------------------------------
# Descriptors from emitted C
# ---------------------------------------------------------------------------


class EmittedDescriptors:
    """The data declarations of section 4.3 for named descriptors, taken from
    one emitted C unit and made static: payload arrays, the payload table,
    binding rows, the vertex layout and the descriptor itself."""

    _START = re.compile(r"^(?:static\s+)?const\s+\w+\s+(\w+)(\[\])?\s*=\s*\{", re.MULTILINE)

    @classmethod
    def extract(cls, c_source: str, names: list[str]) -> str:
        wanted = set(names)
        parts: list[str] = []
        for match in cls._START.finditer(c_source):
            identifier = match.group(1)
            if identifier not in wanted and not any(identifier.startswith(name + "__") for name in wanted):
                continue
            depth = 0
            position = match.end() - 1
            while True:
                character = c_source[position]
                if character == "{":
                    depth += 1
                elif character == "}":
                    depth -= 1
                    if depth == 0:
                        break
                position += 1
            end = c_source.index(";", position) + 1
            declaration = c_source[match.start() : end]
            if not declaration.startswith("static"):
                declaration = "static " + declaration
            parts.append(declaration)
        found = {match.group(1) for match in cls._START.finditer("\n".join(parts))}
        missing = wanted - found
        assert not missing, f"no descriptor definition for {sorted(missing)} in the emitted C"
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# What the runner runs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Leaf:
    offset: int
    scalar: IRGpuScalar
    count: int


@dataclass
class Binding:
    resource: IRGpuResource
    output: bool
    element_size: int = 0
    count: int = 0
    leaves: list[Leaf] = field(default_factory=list)
    format: int = 0
    layers: int = 1


@dataclass
class Kernel:
    """One compute entry as the runner runs it and the comparison reads it."""

    module: IRGpuModule
    entry: IRGpuEntry
    extent: tuple[int, int, int]
    uniforms: list[Leaf]
    bindings: list[Binding]
    tolerance: int

    @classmethod
    def size(cls, module: IRGpuModule, type: IRGpuType) -> int:
        if type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.ATOMIC):
            return _SCALARS[type.scalar][1]
        if type.kind == IRGpuTypeKind.VECTOR:
            return _SCALARS[type.scalar][1] * (2 if type.rows == 2 else 4)
        if type.kind == IRGpuTypeKind.MATRIX:
            return type.columns * 16
        if type.kind == IRGpuTypeKind.ARRAY:
            return cls.size(module, type.element) * type.length
        return next(struct.size for struct in module.structs if struct.name == type.struct_name)

    @classmethod
    def leaves(
        cls, module: IRGpuModule, type: IRGpuType, offset: int = 0, skip_compiler_fields: bool = False
    ) -> list[Leaf]:
        """The scalars of a value of `type` at `offset`, as its layout places them."""
        if type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.ATOMIC):
            return [Leaf(offset, type.scalar, 1)]
        if type.kind == IRGpuTypeKind.VECTOR:
            return [Leaf(offset, type.scalar, type.rows)]
        if type.kind == IRGpuTypeKind.MATRIX:
            return [Leaf(offset + column * 16, type.scalar, type.rows) for column in range(type.columns)]
        if type.kind == IRGpuTypeKind.ARRAY:
            stride = cls.size(module, type.element)
            return [
                leaf
                for index in range(type.length)
                for leaf in cls.leaves(module, type.element, offset + index * stride)
            ]
        struct = next(struct for struct in module.structs if struct.name == type.struct_name)
        found: list[Leaf] = []
        for member in struct.fields:
            if skip_compiler_fields and (member.name == "btrc_dispatch" or member.name.startswith("btrc_length_")):
                continue
            found.extend(cls.leaves(module, member.type, offset + member.offset))
        return found

    @classmethod
    def _reached(cls, module: IRGpuModule, entry: IRGpuEntry) -> list[IRGpuInstruction]:
        indices = entry.functions or [entry.function_index]
        return [instruction for index in indices for instruction in module.functions[index].instructions]

    @classmethod
    def _buffer_slot(cls, definitions: dict[int, IRGpuInstruction], reference: int) -> int | None:
        """The resource slot a reference points into, or None for other storage."""
        current = definitions.get(reference)
        while current is not None and current.op != IRGpuOp.REF_BUFFER:
            if current.op not in (IRGpuOp.REF_INDEX, IRGpuOp.REF_FIELD, IRGpuOp.REF_COMPONENT):
                return None
            current = definitions.get(current.operands[0])
        return current.index if current is not None else None

    @classmethod
    def _comparable_atomics(cls, module: IRGpuModule, entry: IRGpuEntry) -> set[int]:
        """Slots of atomic buffers whose final contents do not depend on the
        order invocations ran in: only commutative updates whose previous
        value nothing reads, no atomic store."""
        slots: set[int] = set()
        refused: set[int] = set()
        for index in entry.functions or [entry.function_index]:
            instructions = module.functions[index].instructions
            definitions = {instruction.result: instruction for instruction in instructions if instruction.result}
            used = {operand for instruction in instructions for operand in instruction.operands}

            for instruction in instructions:
                if instruction.op not in (IRGpuOp.ATOMIC_UPDATE, IRGpuOp.ATOMIC_STORE):
                    continue
                slot = cls._buffer_slot(definitions, instruction.operands[0])
                if slot is None:
                    continue
                order_free = (
                    instruction.op == IRGpuOp.ATOMIC_UPDATE
                    and instruction.text in COMMUTATIVE_ATOMICS
                    and instruction.result not in used
                )
                (slots if order_free else refused).add(slot)
        return slots - refused

    @classmethod
    def of(cls, module: IRGpuModule, entry: IRGpuEntry) -> Kernel:
        assert entry.stage == IRGpuStage.COMPUTE
        builtins = {
            instruction.text for instruction in cls._reached(module, entry) if instruction.op == IRGpuOp.BUILTIN
        }
        tolerance = EXACT_ULP if builtins <= EXACT_BUILTINS else TRANSCENDENTAL_ULP
        shape = entry.dispatch_shape
        extent = (ELEMENTS, 1, 1)
        if shape == IRGpuDispatchShape.PIXELS:
            extent = (SIDE, SIDE, 1)
        elif shape == IRGpuDispatchShape.GROUPS:
            extent = (2, 1, 1)
        block = next((struct for struct in module.structs if struct.name == entry.uniform_struct), None)
        uniforms = []
        if block is not None:
            uniforms = cls.leaves(module, IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=block.name), 0, True)
        atomics = cls._comparable_atomics(module, entry)
        bindings = []
        for resource in sorted(entry.resources, key=lambda resource: resource.slot):
            if resource.kind == IRGpuResourceKind.UNIFORM_BLOCK:
                continue
            writes = resource.access != IRGpuAccess.READ
            if resource.kind == IRGpuResourceKind.BUFFER:
                atomic = resource.element is not None and resource.element.kind == IRGpuTypeKind.ATOMIC
                binding = Binding(
                    resource,
                    output=writes and (not atomic or resource.slot in atomics),
                    element_size=cls.size(module, resource.element),
                    count=ELEMENTS,
                    leaves=cls.leaves(module, resource.element),
                )
            elif resource.kind == IRGpuResourceKind.SAMPLER:
                binding = Binding(resource, output=False)
            else:
                format = resource.format
                if resource.kind != IRGpuResourceKind.STORAGE_TEXTURE or format == 0:
                    format = {IRGpuScalar.INT: FORMAT_R32_SINT, IRGpuScalar.UINT: FORMAT_R32_UINT}.get(
                        resource.sample_type, FORMAT_RGBA8_UNORM
                    )
                layers = {2: 2, 3: 4}.get(resource.dimension, 1)
                binding = Binding(
                    resource, output=resource.kind == IRGpuResourceKind.STORAGE_TEXTURE, format=format, layers=layers
                )
            bindings.append(binding)
        return cls(module, entry, extent, uniforms, bindings, tolerance)


class RunnerHeader:
    """``RunnerKernels.h``: the descriptors, then one RunnerKernel per kernel."""

    def __init__(self, descriptors: str) -> None:
        self._descriptors = descriptors
        self._kernels: list[Kernel] = []

    def add(self, kernel: Kernel) -> RunnerHeader:
        self._kernels.append(kernel)
        return self

    @classmethod
    def _leaves(cls, name: str, leaves: list[Leaf]) -> list[str]:
        if not leaves:
            return []
        rows = ", ".join(f"{{{leaf.offset}u, {_SCALARS[leaf.scalar][0]}, {leaf.count}u}}" for leaf in leaves)
        return [f"static const RunnerLeaf {name}[] = {{{rows}}};"]

    def text(self) -> str:
        lines = [
            "/* Generated by tests/unit/python/gpu_backend_parity.py. */",
            "#include <stddef.h>",
            "#include <stdint.h>",
            "",
            self._descriptors,
            "",
        ]
        tables = []
        for number, kernel in enumerate(self._kernels):
            prefix = f"runner_{number}"
            lines.extend(self._leaves(f"{prefix}_uniforms", kernel.uniforms))
            rows = []
            for binding in kernel.bindings:
                leaves = f"{prefix}_slot{binding.resource.slot}"
                lines.extend(self._leaves(leaves, binding.leaves))
                rows.append(
                    f"    {{{binding.resource.slot}u, {binding.resource.kind.value}u, {str(binding.output).lower()}, "
                    f"{binding.element_size}u, {binding.count}u, {leaves if binding.leaves else 'NULL'}, "
                    f"{len(binding.leaves)}u, {binding.resource.dimension or 1}u, {binding.format}u, "
                    f"{SIDE}u, {SIDE}u, {binding.layers}u}},"
                )
            if rows:
                lines.append(f"static const RunnerBinding {prefix}_bindings[] = {{")
                lines.extend(rows)
                lines.append("};")
            uniforms = f"{prefix}_uniforms" if kernel.uniforms else "NULL"
            bindings = f"{prefix}_bindings" if rows else "NULL"
            extent = ", ".join(f"{value}u" for value in kernel.extent)
            tables.append(
                f'    {{"{kernel.entry.c_name}", &{kernel.entry.c_name}, {{{extent}}}, {uniforms}, '
                f"{len(kernel.uniforms)}u, {bindings}, {len(rows)}u}},"
            )
        lines.append("static const RunnerKernel runner_kernels[] = {")
        lines.extend(tables)
        lines.append("};")
        lines.append("")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Building, running, comparing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KernelRunner:
    binary: Path

    @classmethod
    def available(cls) -> bool:
        """Whether this tree and host can build a runner with both backends."""
        return platform.system() == "Darwin" and METAL_DRIVER.is_file()

    @classmethod
    def build(cls, header: RunnerHeader, directory: Path) -> KernelRunner:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "RunnerKernels.h").write_text(header.text())
        objects = []
        for source, language in ((RUNNER, "c"), (DRIVER, "c"), (METAL_DRIVER, "objective-c")):
            output = directory / f"{source.stem}.o"
            # The Objective-C flags of src/runtime/link_plan/native_plan.py.
            flags = [*STRICT_C11] if language == "c" else ["-x", "objective-c", "-fobjc-arc", "-fblocks", "-Wall"]
            compiled = subprocess.run(
                [
                    *configured_c_compiler(),
                    *flags,
                    f"-I{directory}",
                    f"-I{DRIVER_HEADER_DIRECTORY}",
                    "-c",
                    str(source),
                    "-o",
                    str(output),
                ],
                capture_output=True,
                text=True,
                timeout=C_COMPILE_TIMEOUT,
                check=False,
            )
            assert compiled.returncode == 0, compiled.stderr
            objects.append(str(output))
        binary = directory / "KernelRunner"
        frameworks = ["-framework", "Metal", "-framework", "Foundation", "-framework", "QuartzCore"]
        linked = subprocess.run(
            [*configured_c_compiler(), *objects, "-o", str(binary), *frameworks, "-lobjc"],
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
            check=False,
        )
        assert linked.returncode == 0, linked.stderr
        return cls(binary)

    def run(self, backend: str, environment: dict[str, str]) -> dict[str, dict[int, bytes]] | None:
        """Every kernel's outputs by slot, or None when the backend opens no
        device. A kernel the device lacks features for has no entry."""
        ran = subprocess.run(
            [str(self.binary), backend],
            capture_output=True,
            text=True,
            env=environment,
            timeout=RUN_TIMEOUT,
            check=False,
        )
        if ran.returncode == UNAVAILABLE:
            return None
        assert ran.returncode == 0 and ran.stdout.rstrip().endswith("DONE"), ran.stdout[-4000:] + ran.stderr[-4000:]
        outputs: dict[str, dict[int, bytes]] = {}
        name = ""
        for line in ran.stdout.splitlines():
            if line.startswith("KERNEL "):
                name = line.split(" ", 1)[1]
                outputs[name] = {}
            elif line.startswith("SKIPPED"):
                outputs.pop(name, None)
            elif line.startswith("OUT "):
                _, slot, data = line.split(" ", 2)
                outputs[name][int(slot)] = bytes.fromhex(data)
        return outputs


class Ulp:
    """Distances between floating-point values in units in the last place."""

    @classmethod
    def ordered(cls, bits: int, width: int) -> int:
        sign = 1 << (width - 1)
        return -(bits & (sign - 1)) if bits & sign else bits

    # A NaN against a number is farther apart than any tolerance.
    APART = 1 << 62

    @classmethod
    def _nan(cls, bits: int, exponent_bits: int, mantissa_bits: int) -> bool:
        maximum = (1 << exponent_bits) - 1
        return (bits >> mantissa_bits) & maximum == maximum and bits & ((1 << mantissa_bits) - 1) != 0

    @classmethod
    def distance(cls, first: int, second: int, width: int, exponent_bits: int) -> int:
        """`width`-bit floats with `exponent_bits` of exponent: 32/8 binary32,
        16/5 binary16, 16/8 BFloat16. Both zeros are the same value, and two
        NaNs agree."""
        mantissa_bits = width - 1 - exponent_bits
        first_nan = cls._nan(first, exponent_bits, mantissa_bits)
        second_nan = cls._nan(second, exponent_bits, mantissa_bits)
        if first_nan or second_nan:
            return 0 if first_nan and second_nan else cls.APART
        return abs(cls.ordered(first, width) - cls.ordered(second, width))


class BackendComparison:
    """The differences between two backends' outputs of one kernel, by the
    element types of its IR."""

    @classmethod
    def _scalar(cls, data: bytes, at: int, scalar: IRGpuScalar) -> int:
        size = _SCALARS[scalar][1]
        return int.from_bytes(data[at : at + size], "little")

    @classmethod
    def _close(cls, first: int, second: int, scalar: IRGpuScalar, tolerance: int) -> bool:
        if scalar == IRGpuScalar.FLOAT:
            return Ulp.distance(first, second, 32, 8) <= tolerance
        if scalar == IRGpuScalar.FLOAT16:
            return Ulp.distance(first, second, 16, 5) <= tolerance
        if scalar == IRGpuScalar.BFLOAT16:
            return Ulp.distance(first, second, 16, 8) <= tolerance
        if scalar == IRGpuScalar.BOOL:
            return (first != 0) == (second != 0)
        return first == second

    @classmethod
    def _texels(cls, binding: Binding, first: bytes, second: bytes, tolerance: int) -> list[str]:
        size, kind = _FORMATS.get(binding.format, (4, "u32"))
        problems = []
        for at in range(0, min(len(first), len(second)), size):
            a, b = first[at : at + size], second[at : at + size]
            if kind == "unorm8":
                close = all(abs(x - y) <= 1 for x, y in zip(a, b, strict=True))
            elif kind == "rgb10a2":
                x, y = int.from_bytes(a, "little"), int.from_bytes(b, "little")
                close = all(
                    abs(((x >> shift) & mask) - ((y >> shift) & mask)) <= 1
                    for shift, mask in ((0, 1023), (10, 1023), (20, 1023), (30, 3))
                )
            elif kind in ("f32", "f16"):
                width, exponent = (32, 8) if kind == "f32" else (16, 5)
                step = width // 8
                close = all(
                    Ulp.distance(
                        int.from_bytes(a[i : i + step], "little"),
                        int.from_bytes(b[i : i + step], "little"),
                        width,
                        exponent,
                    )
                    <= tolerance
                    for i in range(0, size, step)
                )
            else:
                close = a == b
            if not close:
                problems.append(f"texel {at // size}: {a.hex()} against {b.hex()}")
        return problems

    @classmethod
    def problems(cls, kernel: Kernel, metal: dict[int, bytes], vulkan: dict[int, bytes]) -> list[str]:
        found: list[str] = []
        for binding in kernel.bindings:
            if not binding.output:
                continue
            slot = binding.resource.slot
            assert slot in metal and slot in vulkan, f"{kernel.entry.name}: no output for slot {slot}"
            first, second = metal[slot], vulkan[slot]
            assert len(first) == len(second), f"{kernel.entry.name}: slot {slot} sizes differ"
            if binding.resource.kind == IRGpuResourceKind.STORAGE_TEXTURE:
                found.extend(
                    f"{kernel.entry.name} {binding.resource.name}: {problem}"
                    for problem in cls._texels(binding, first, second, kernel.tolerance)
                )
                continue
            for element in range(binding.count):
                base = element * binding.element_size
                for leaf in binding.leaves:
                    step = _SCALARS[leaf.scalar][1]
                    for component in range(leaf.count):
                        at = base + leaf.offset + component * step
                        a = cls._scalar(first, at, leaf.scalar)
                        b = cls._scalar(second, at, leaf.scalar)
                        if not cls._close(a, b, leaf.scalar, kernel.tolerance):
                            found.append(
                                f"{kernel.entry.name} {binding.resource.name}[{element}] at byte {leaf.offset + component * step}: "
                                f"Metal 0x{a:x}, Vulkan 0x{b:x} ({leaf.scalar.value}, tolerance {kernel.tolerance} ULP)"
                            )
        return found
