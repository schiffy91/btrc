"""Stage 6: PTX for one compute entry point of an IRGpuModule.

Placeholder at the path and with the class and entry method of
docs/design/gpu-native.md section 4.1, so the registry's imports resolve.
Slice 3E's emitter replaces this file whole.
"""

from __future__ import annotations

from src.compiler.python.ir.nodes import IRGpuEntry, IRGpuModule


class PtxEmitter:
    """The PTX emitter (slice 3E)."""

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> str:
        raise NotImplementedError("PTX emitter: not implemented")
