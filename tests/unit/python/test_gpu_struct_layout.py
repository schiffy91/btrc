"""The C compiler measures each field in the host struct the shader consumes."""

import subprocess
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
FIELDS = (
    ("bool", "enabled"),
    ("byte", "byteValue"),
    ("int", "count"),
    ("uint", "mask"),
    ("float", "gain"),
    ("int64_t", "signedWide"),
    ("uint64_t", "unsignedWide"),
    ("Float16", "halfValue"),
    ("BFloat16", "brainValue"),
    *((f"{kind}{width}", f"{kind.lower()}{width}Value") for kind in ("Float", "Int", "UInt") for width in (2, 3, 4)),
    ("Matrix3x3", "basis"),
    ("Matrix4x4", "transform"),
)
SOURCE = (
    "struct ScalarsAndVectors {\n"
    + "".join(f"    {type_name} {name};\n" for type_name, name in FIELDS)
    + "}\nstruct GPURecord { ScalarsAndVectors nested[2]; int tail; }\n"
    + "@gpu compute void inspect(ElementIndex e, ReadBuffer<GPURecord> records, ReadWriteBuffer<int> output) {"
    + " output[e.index] = records[e.index].tail; }\nint main() { return 0; }\n"
)


def check_layout(c_source, compiler, tmp_path):
    for record, names in (("ScalarsAndVectors", [name for _, name in FIELDS]), ("GPURecord", ["nested", "tail"])):
        assert f'"btrc GPU layout: {record} size"' in c_source
        assert f'"btrc GPU layout: {record} alignment"' in c_source
        for name in names:
            assert f'"btrc GPU layout: {record}.{name} offset"' in c_source
    path = tmp_path / "layout.c"
    path.write_text(c_source)
    compiled = subprocess.run(
        [compiler, "-std=c11", "-pedantic-errors", "-I", str(ROOT / "src/runtime/gpu"), "-fsyntax-only", str(path)],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert compiled.returncode == 0, compiled.stderr


@requires_host_c_compiler
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
def test_struct_layout(compiler, tmp_path):
    result = Compiler().compile(SOURCE, "Layout.btrc", CompilerOptions(dce=False, use_cache=False, gpu_target="msl"))
    assert result.successful, result.diagnostics
    check_layout(result.c_source, compiler, tmp_path)
