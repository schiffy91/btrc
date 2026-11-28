"""Stage 6: Metal Shading Language for one entry point of an IRGpuModule.

Placeholder at the path and with the class and entry method of
docs/design/gpu-native.md section 4.1, so the registry's imports resolve.
Slice 3C's emitter replaces this file whole.
"""

from __future__ import annotations

from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule


class MslEmitter:
    """The MSL emitter (slice 3C)."""

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> str:
        raise NotImplementedError("MSL emitter: not implemented")
