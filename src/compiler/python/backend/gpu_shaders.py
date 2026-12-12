"""Stage 6: the registry of the GPU shader emitters (docs/design/gpu-native.md, section 4.2).

``GpuShaderEmitters`` is the only caller of the five emitters. ``CEmitter``
asks it for an entry's payloads and formats what it returns; the emitters
format one entry of an ``IRGpuModule`` each and decide nothing. Which
payloads an entry gets follows from the selected targets and the entry
alone, in the order ``msl`` (or ``metallib``), ``spirv``, ``ptx``, ``wgsl``,
``dxbc``.

``GpuShaderEmitters`` in ``src/compiler/btrc/ir/gpu/Shaders.btrc`` is the
same registry; the two select the same payloads and report the same errors.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from src.compiler.python.gpu.catalog import GpuCatalog, GpuEmissionError
from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule, IRGpuResourceKind, IRGpuStage


class GpuTargetError(Exception):
    """A selected target cannot carry an entry: diagnostics D33 and D34 (section 2.12)."""


@dataclass(frozen=True)
class GpuShaderPayload:
    """One payload of one entry, as the C emitter embeds it."""

    format: int  # BtrcGpuPayloadFormat
    suffix: str  # "msl", "metallib", "spirv", "ptx", "wgsl", "dxbc"
    text: str | None = None
    words: tuple[int, ...] | None = None
    data: bytes | None = None


class GpuShaderEmitters:
    """Select an entry's payload targets and ask each emitter for its payload.

    ``targets`` are the names ``--gpu-target`` selected, already resolved
    from ``auto`` by the driver. ``runtime_targets`` are the ones ``auto``
    adds so another backend can be chosen at run time; an entry whose
    emitter for one of those is not part of this build simply has no such
    payload. ``metallib`` replaces each MSL payload by its compiled library.
    """

    # The features WGSL cannot express (section 4.2), in the order D33 names them.
    WGSL_UNSUPPORTED: ClassVar[tuple[str, ...]] = (
        "FORMATLESS_STORAGE",
        "STORAGE_8BIT",
        "INT64",
        "FLOAT16",
        "BFLOAT16",
        "STORAGE_16BIT",
    )
    METALLIB_FORMAT: ClassVar[int] = 2

    def __init__(
        self,
        targets: tuple[str, ...],
        metallib: bool,
        *,
        runtime_targets: tuple[str, ...] = (),
    ) -> None:
        self._catalog = GpuCatalog.shared()
        order = self._catalog.target_names()
        unknown = [name for name in (*targets, *runtime_targets) if name not in order]
        if unknown:
            raise GpuTargetError(f"--gpu-target: unknown target '{unknown[0]}'")
        selected = set(targets) | set(runtime_targets)
        self._targets = tuple(name for name in order if name in selected)
        self._explicit = frozenset(targets)
        self._metallib = metallib

    @property
    def targets(self) -> tuple[str, ...]:
        return self._targets

    # The --gpu-target value that selects from the compile target's platform.
    AUTO: ClassVar[str] = "auto"

    @classmethod
    def selection(cls, requested: str, platform: str | None, metallib: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The (targets, runtime targets) one ``--gpu-target`` value selects (section 4.2).

        ``requested`` is ``auto`` or a comma-separated list of target names.
        ``auto`` is the default backend's target of the compile target's
        platform plus that row's runtime targets, and nothing for a
        freestanding or unknown platform (``platform`` None). Raises
        ``GpuTargetError`` for an unknown name, and for ``--gpu-metallib``
        without the msl target.
        """
        catalog = GpuCatalog.shared()
        if requested == cls.AUTO:
            row = catalog.platform_backend(platform) if platform is not None else None
            targets, runtime = ((row.target,), row.runtime_targets) if row is not None else ((), ())
        else:
            targets = tuple(dict.fromkeys(requested.split(",")))
            runtime = ()
            unknown = [name for name in targets if name not in catalog.target_names()]
            if unknown:
                raise GpuTargetError(f"--gpu-target: unknown target '{unknown[0]}'")
        if metallib and "msl" not in targets:
            raise GpuTargetError("--gpu-metallib requires the msl target")
        return targets, tuple(runtime)

    def payloads(self, module: IRGpuModule, entry: IRGpuEntry) -> tuple[GpuShaderPayload, ...]:
        """The entry's payloads, in embedding order.

        Raises ``GpuTargetError`` for D33 and D34 and ``GpuEmissionError``
        when an emitter meets a broken invariant.
        """
        payloads = []
        for target in self._targets:
            if not self._accepts(target, module, entry):
                continue
            try:
                payloads.append(self._payload(target, module, entry))
            except NotImplementedError:
                # A runtime target whose emitter is not in this build.
                if target in self._explicit:
                    raise GpuTargetError(f"--gpu-target {target}: the emitter is not part of this compiler") from None
        return tuple(payloads)

    def _accepts(self, target: str, module: IRGpuModule, entry: IRGpuEntry) -> bool:
        """Whether the entry gets a payload for one target; raises D33 or D34 when it must."""
        if target == "ptx":
            textured = any(
                resource.kind not in (IRGpuResourceKind.UNIFORM_BLOCK, IRGpuResourceKind.BUFFER)
                for resource in entry.resources
            )
            if entry.stage in (IRGpuStage.COMPUTE, IRGpuStage.POINTWISE, IRGpuStage.ELEMENT) and not textured:
                return True
            if self._explicit == {"ptx"}:
                raise GpuTargetError(
                    f"--gpu-target ptx: '{entry.name}' is a vertex or pixel stage and CUDA runs compute only"
                )
            return False
        if target == "wgsl":
            reason = self.wgsl_rejection(module, entry)
            if reason is None:
                return True
            if target in self._explicit:
                raise GpuTargetError(f"--gpu-target wgsl: {reason}")
            return False
        if target == "dxbc":
            from src.compiler.python.backend.dxbc_emitter import DxbcEmitter

            if entry.stage in (IRGpuStage.POINTWISE, IRGpuStage.ELEMENT):
                # Fused stages run through the front's fallback on Direct3D 12.
                return False
            reason = DxbcEmitter.rejection(module, entry)
            if reason is None:
                return True
            # Beside other targets the entry runs on another backend, as with ptx.
            if self._explicit == {"dxbc"}:
                raise GpuTargetError(f"--gpu-target dxbc: {reason}")
            return False
        return True

    # The source spelling of each scalar a D33 reason names.
    SOURCE_SCALARS: ClassVar[dict[str, str]] = {
        "bool": "bool",
        "u8": "unsigned char",
        "i64": "int64_t",
        "u64": "uint64_t",
        "f16": "Float16",
        "bf16": "BFloat16",
    }

    def wgsl_rejection(self, module: IRGpuModule, entry: IRGpuEntry) -> str | None:
        """Why WGSL cannot carry an entry (the reason of D33), or None."""
        for slot in entry.specializations:
            if not self._catalog.scalar_row(slot.type.scalar.value).wgsl:
                return f"specialization parameter '{slot.name}' of '{entry.name}' uses '{self.SOURCE_SCALARS[slot.type.scalar.value]}'"
        features = entry.required_features
        for name in self.WGSL_UNSUPPORTED:
            if not features & self._catalog.feature_bit(name):
                continue
            if name == "FORMATLESS_STORAGE":
                resource = next(
                    resource
                    for resource in entry.resources
                    if resource.kind == IRGpuResourceKind.STORAGE_TEXTURE and resource.format == 0
                )
                return f"WriteTexture2D parameter '{resource.name}' of '{entry.name}' must name its format"
            if name == "STORAGE_8BIT":
                return f"'{entry.name}' stores the 1-byte type '{self._first_scalar(module, entry, ('bool', 'u8'))}' in a buffer or struct"
            if name == "INT64":
                return f"'{entry.name}' uses the 64-bit type '{self._first_scalar(module, entry, ('i64', 'u64'))}'"
            return f"'{entry.name}' uses '{self._first_scalar(module, entry, ('f16', 'bf16'))}'"
        return None

    def _first_scalar(self, module: IRGpuModule, entry: IRGpuEntry, scalars: tuple[str, ...]) -> str:
        """The source name of the first of ``scalars`` the entry uses.

        Looked for in the entry's structs, then its resources, then the
        locals and results of its functions, all in module order.
        """
        types = [member.type for index in entry.structs for member in module.structs[index].fields]
        types.extend(resource.element for resource in entry.resources if resource.element is not None)
        for index in (*entry.functions, entry.function_index):
            function = module.functions[index]
            types.extend(slot.type for slot in (*function.params, *function.locals))
            types.extend(instruction.type for instruction in function.instructions if instruction.type is not None)
        for gpu_type in types:
            while gpu_type.element is not None:
                gpu_type = gpu_type.element
            if gpu_type.scalar is not None and gpu_type.scalar.value in scalars:
                return self.SOURCE_SCALARS[gpu_type.scalar.value]
        return self.SOURCE_SCALARS[scalars[0]]

    def _payload(self, target: str, module: IRGpuModule, entry: IRGpuEntry) -> GpuShaderPayload:
        row = self._catalog.target(target)
        if target == "msl":
            from src.compiler.python.backend.msl_emitter import MslEmitter

            text = MslEmitter.emit(module, entry)
            if self._metallib:
                try:
                    library = MslEmitter.metallib(text, MslEmitter.language_version(entry))
                except NotImplementedError, GpuEmissionError:
                    raise
                except Exception as error:
                    # Xcode's tools are missing or refused the payload.
                    raise GpuTargetError(str(error)) from error
                return GpuShaderPayload(format=self.METALLIB_FORMAT, suffix="metallib", data=library)
            return GpuShaderPayload(format=row.format, suffix=target, text=text)
        if target == "spirv":
            from src.compiler.python.backend.spirv_emitter import SpirvEmitter

            return GpuShaderPayload(format=row.format, suffix=target, words=tuple(SpirvEmitter.emit(module, entry)))
        if target == "ptx":
            from src.compiler.python.backend.ptx_emitter import PtxEmitter

            return GpuShaderPayload(format=row.format, suffix=target, text=PtxEmitter.emit(module, entry))
        if target == "dxbc":
            from src.compiler.python.backend.dxbc_emitter import DxbcEmitter

            return GpuShaderPayload(format=row.format, suffix=target, words=tuple(DxbcEmitter.emit(module, entry)))
        from src.compiler.python.backend.wgsl_emitter import WgslEmitter

        return GpuShaderPayload(format=row.format, suffix=target, text=WgslEmitter.emit(module, entry))
