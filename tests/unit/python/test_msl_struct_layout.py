"""Struct layout on Metal: MSL's native layout of every GPU value type is the layout ``IRGpuStruct`` states.

Three statements must agree (docs/design/gpu-native.md, sections 2.6 and
4.4): the offsets in the IR, the C11 layout of the struct's C twin, and where
a Metal kernel actually writes each field. The first two are compared by
building a unit of ``_Static_assert`` lines; the third by the native case
``struct_layout``, in which a kernel stores a marker into every field of two
buffer elements and the host finds each marker at its IR offset.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.harness.c_toolchains import HOST_C_COMPILERS, requires_host_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT
from tests.unit.python.metal_native_fixtures import STRICT
from tests.unit.python.metal_native_fixtures import metal_build as metal_build
from tests.unit.python.msl_module_fixtures import CTwinSource, MslFixtures

LAYOUT_FIELDS = (
    ("flag", "bool"),
    ("byte", "uchar"),
    ("narrow", "half"),
    ("count", "int"),
    ("direction", "float3"),
    ("weight", "float"),
    ("point", "float2"),
    ("big", "long"),
    ("basis", "float3x3"),
    ("samples", "float"),
    ("inner", "Inner"),
    ("mask", "uint4"),
    ("brain", "bfloat"),
    ("camera", "float4x4"),
    ("cell", "int2"),
)


def test_the_layout_fixture_holds_every_value_type():
    record = next(struct for struct in MslFixtures.module("layout").structs if struct.name == "Record")
    assert tuple(field.name for field in record.fields) == tuple(name for name, _ in LAYOUT_FIELDS)
    text = MslFixtures.emitted()["layout.markRecords"]
    for name, type_name in LAYOUT_FIELDS:
        suffix = "[3]" if name == "samples" else ""
        assert f"    {type_name} {name}{suffix};\n" in text
    # Three-component vectors occupy sixteen bytes and nothing is packed into the fourth word.
    offsets = {field.name: field.offset for field in record.fields}
    assert offsets["weight"] - offsets["direction"] == 16
    assert (record.size, record.align) == (272, 16)


@requires_host_c_compiler
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
@pytest.mark.parametrize("name", MslFixtures.names())
def test_fixture_layouts_are_the_c11_layout_of_their_twins(tmp_path, c_compiler, name):
    source = tmp_path / f"{name}.c"
    source.write_text(CTwinSource.render(MslFixtures.module(name)), encoding="utf-8")
    command = [c_compiler, *STRICT, str(source), "-o", str(tmp_path / name)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT)
    assert result.returncode == 0, result.stderr


def test_a_metal_kernel_writes_each_field_at_its_ir_offset(metal_build):
    assert "ok struct_layout" in metal_build.run_case("MetalComputeCases", "struct_layout")
