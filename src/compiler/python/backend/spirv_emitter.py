"""Stage 6: SPIR-V words for one entry point of an IRGpuModule.

Placeholder at the path and with the class and entry method of
docs/design/gpu-native.md section 4.1, so the registry's imports resolve.
Slice 3D's emitter replaces this file whole.
"""

from __future__ import annotations

from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule


class SpirvEmitter:
    """The SPIR-V emitter (slice 3D)."""

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> list[int]:
        raise NotImplementedError("SPIR-V emitter: not implemented")
