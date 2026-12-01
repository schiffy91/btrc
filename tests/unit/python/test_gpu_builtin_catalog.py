"""Every built-in in the language specification has a strategy for each GPU backend."""

from pathlib import Path

from src.compiler.codegen.gpu import GpuCatalogGenerator, GpuManifest
from src.compiler.python.gpu.generated import GPU_FUNCTION_ROWS


def test_gpu_builtin_catalog():
    expected = set(
        [
            "abs",
            "min",
            "max",
            "clamp",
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
            "log",
            "log2",
            "pow",
            "sin",
            "cos",
            "tan",
            "asin",
            "acos",
            "atan",
            "atan2",
            "sinh",
            "cosh",
            "tanh",
            "saturate",
            "mix",
            "step",
            "smoothstep",
            "fma",
            "dot",
            "cross",
            "length",
            "distance",
            "normalize",
            "reflect",
            "isNan",
            "isInf",
            "countOneBits",
            "reverseBits",
            "uintBitsToFloat",
            "floatBitsToUint",
            "pack4x8unorm",
            "unpack4x8unorm",
            "transpose",
            "determinant",
            "workgroupBarrier",
            "discardPixel",
        ]
    )
    assert {row.name for row in GPU_FUNCTION_ROWS} == expected
    for row in GPU_FUNCTION_ROWS:
        assert row.signatures
        for target in ("msl", "spirv", "ptx", "wgsl"):
            strategies = getattr(row, target)
            if row.name == "discardPixel" and target == "ptx":
                assert not any(text for _, text in strategies)
            else:
                assert strategies and all(text for _, text in strategies), (row.name, target)


def test_generated_gpu_tables_are_current():
    root = Path(__file__).resolve().parents[3]
    manifest = GpuManifest.load(root / "src/language/gpu.toml")
    for artifact in GpuCatalogGenerator(manifest).artifacts():
        assert artifact.content == (root / artifact.path).read_bytes()
