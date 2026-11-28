"""``btrc_gpu_driver.h`` is strict C11 and C++17, and its numbers agree with every other copy of them.

The header's enum values are ABI (docs/design/gpu-native.md, section 5). Three
other places spell the same numbers: the ``IRGpu*`` enums of both IR models,
which the compilers write into descriptors, and the ``GPU*`` enums of
``Library.GPU``, which the stdlib converts by adding one to a declaration
index. This module reads all of them from source.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuDispatchShape,
    IRGpuResourceKind,
)
from tests.harness.process_limits import C_COMPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
GPU = ROOT / "src" / "runtime" / "gpu"
HEADERS = ("btrc_gpu_driver.h", "btrc_gpu_backend_access.h")
STRICT = ["-pedantic-errors", "-Wall", "-Wextra", "-Werror"]
C_COMPILERS = [name for name in ("clang", "gcc") if shutil.which(name)] or ["cc"]
CXX_COMPILERS = [name for name in ("clang++", "g++") if shutil.which(name)] or ["c++"]

# Library.GPU enum -> (its value prefix, the driver enum, the driver's prefix,
# driver values that have no btrc spelling).
LIBRARY_ENUMS = {
    "GPUBufferStorage": ("GPU_BUFFER_", "BtrcGpuStorageMode", "BTRC_GPU_STORAGE_", ()),
    "GPUFilter": ("GPU_FILTER_", "BtrcGpuFilter", "BTRC_GPU_FILTER_", ()),
    "GPUAddressMode": ("GPU_ADDRESS_", "BtrcGpuAddressMode", "BTRC_GPU_ADDRESS_", ()),
    "GPULoadAction": ("GPU_LOAD_", "BtrcGpuLoadAction", "BTRC_GPU_LOAD_", ()),
    "GPUIndexFormat": ("GPU_INDEX_", "BtrcGpuIndexFormat", "BTRC_GPU_INDEX_", ()),
    "GPUBlend": ("GPU_BLEND_", "BtrcGpuBlend", "BTRC_GPU_BLEND_", ()),
    "GPUCompare": ("GPU_COMPARE_", "BtrcGpuCompare", "BTRC_GPU_COMPARE_", ()),
    "GPUTopology": ("GPU_TOPOLOGY_", "BtrcGpuTopology", "BTRC_GPU_TOPOLOGY_", ()),
    "GPUCullMode": ("GPU_CULL_", "BtrcGpuCullMode", "BTRC_GPU_CULL_", ()),
    "GPUFenceState": ("GPU_FENCE_", "BtrcGpuFenceState", "BTRC_GPU_FENCE_", ()),
    "GPUBackend": ("GPU_BACKEND_", "BtrcGpuBackend", "BTRC_GPU_BACKEND_", ("AUTO",)),
    "GPUFeature": ("GPU_FEATURE_", "BtrcGpuFeature", "BTRC_GPU_FEATURE_", ()),
}
# Where Library.GPU and the driver name one thing differently.
LIBRARY_RENAMES = {"GPU_BACKEND_WGPU": "BTRC_GPU_BACKEND_WEBGPU"}
# Library.GPU usage constant -> the driver bit it must equal.
LIBRARY_USAGE_BITS = {
    "GPU_BUFFER_USE_STORAGE": "BTRC_GPU_BUFFER_STORAGE",
    "GPU_BUFFER_USE_VERTEX": "BTRC_GPU_BUFFER_VERTEX",
    "GPU_BUFFER_USE_INDEX": "BTRC_GPU_BUFFER_INDEX",
    "GPU_BUFFER_USE_INDIRECT": "BTRC_GPU_BUFFER_INDIRECT",
    "GPU_TEXTURE_USE_SAMPLED": "BTRC_GPU_TEXTURE_SAMPLED",
    "GPU_TEXTURE_USE_STORAGE": "BTRC_GPU_TEXTURE_STORAGE",
    "GPU_TEXTURE_USE_RENDER_TARGET": "BTRC_GPU_TEXTURE_RENDER_TARGET",
    "GPU_TEXTURE_USE_COPY_SOURCE": "BTRC_GPU_TEXTURE_COPY_SOURCE",
}


class EnumSource:
    """Reads ``enum Name { A, B = 2, C = 1u << 3 }`` declarations out of C or btrc text."""

    _COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
    _ENUM = re.compile(r"\benum\s+(?:class\s+)?(\w+)\s*\{([^}]*)\}")

    @classmethod
    def parse(cls, text: str) -> dict[str, dict[str, int]]:
        enums: dict[str, dict[str, int]] = {}
        for name, body in cls._ENUM.findall(cls._COMMENT.sub(" ", text)):
            values: dict[str, int] = {}
            following = 0
            for entry in filter(None, (part.strip() for part in body.split(","))):
                member, _, expression = (part.strip() for part in entry.partition("="))
                value = cls._evaluate(expression) if expression else following
                values[member] = value
                following = value + 1
            enums[name] = values
        return enums

    @staticmethod
    def _evaluate(expression: str) -> int:
        cleaned = re.sub(r"(?<=\d)[uU]", "", expression)
        assert re.fullmatch(r"[0-9a-fA-Fx<>|() ]+", cleaned), expression
        # Digits, parentheses, shifts and ors only: checked on the line above.
        return int(eval(cleaned, {"__builtins__": {}}, {}))


def _driver_enums() -> dict[str, dict[str, int]]:
    return EnumSource.parse((GPU / "btrc_gpu_driver.h").read_text(encoding="utf-8"))


def _library_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted((ROOT / "src" / "stdlib" / "GPU").glob("*.btrc"))
    )


def _compile(command: list[str], source: str, tmp_path: Path, suffix: str) -> subprocess.CompletedProcess[str]:
    unit = tmp_path / f"unit{suffix}"
    unit.write_text(source, encoding="utf-8")
    return subprocess.run(
        [*command, f"-I{GPU}", "-c", str(unit), "-o", str(tmp_path / "unit.o")],
        capture_output=True,
        text=True,
        check=False,
        timeout=C_COMPILE_TIMEOUT,
    )


@pytest.mark.parametrize("compiler", C_COMPILERS)
@pytest.mark.parametrize("header", HEADERS)
def test_header_is_strict_c11(compiler: str, header: str, tmp_path: Path) -> None:
    built = _compile(
        [compiler, "-std=c11", *STRICT],
        f'#include "{header}"\n#include "{header}"\n',
        tmp_path,
        ".c",
    )
    assert built.returncode == 0, built.stderr


@pytest.mark.parametrize("compiler", CXX_COMPILERS)
@pytest.mark.parametrize("header", HEADERS)
def test_header_is_cxx17(compiler: str, header: str, tmp_path: Path) -> None:
    built = _compile([compiler, "-std=c++17", *STRICT], f'#include "{header}"\n', tmp_path, ".cpp")
    assert built.returncode == 0, built.stderr


@pytest.mark.parametrize("compiler", C_COMPILERS)
def test_a_descriptor_and_an_argument_pack_compile_against_the_header(compiler: str, tmp_path: Path) -> None:
    """The shapes section 4.3 has the C emitter write: positional records, a designated descriptor, a compound pack."""
    source = """
#include "btrc_gpu_driver.h"
#include <stddef.h>
#include <stdint.h>
static const char scale__msl[] = {35, 105, 110, 10, 0};
static const BtrcGpuShaderPayload scale__payloads[] = {
    {BTRC_GPU_PAYLOAD_MSL_SOURCE, 0u, scale__msl, sizeof scale__msl, "btrc_scale"},
};
static const BtrcGpuBindingDescriptor scale__bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"values", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, BTRC_GPU_BINDING_ELEMENT_INDEXED, 0u, 0u, 0u, 16u, 4u},
};
const BtrcGpuShaderDescriptor scale__gpu = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .stage = BTRC_GPU_STAGE_COMPUTE,
    .name = "scale",
    .payloads = scale__payloads,
    .payloadCount = 1u,
    .requiredFeatures = 0u,
    .bindings = scale__bindings,
    .bindingCount = 2u,
    .uniformSize = 32u,
    .dispatchShape = BTRC_GPU_DISPATCH_ELEMENTS,
    .workgroupSize = {64u, 1u, 1u},
    .attributes = NULL,
    .attributeCount = 0u,
    .vertexBufferCount = 0u,
    .vertexBuffers = NULL,
    .interfaceHash = 0u,
    .colorTargetCount = 0u,
    .reserved = 0u,
};
struct scale__gpu__GpuUniforms {
    uint32_t btrc_dispatch[4];
    uint32_t btrc_length_values;
    float factor;
};
_Static_assert(sizeof(struct scale__gpu__GpuUniforms) == 24, "btrc GPU layout: scale__gpu__GpuUniforms size");
_Static_assert(offsetof(struct scale__gpu__GpuUniforms, factor) == 20, "btrc GPU layout: factor offset");
bool dispatch(BtrcGpuBatch* batch, BtrcGpuBuffer* values, float factor, BtrcGpuError* error);
bool dispatch(BtrcGpuBatch* batch, BtrcGpuBuffer* values, float factor, BtrcGpuError* error) {
    return btrc_gpu_batch_dispatch_elements(
        batch,
        &(BtrcGpuArguments){
            .shaders = {&scale__gpu, NULL},
            .uniforms = {&(struct scale__gpu__GpuUniforms){.factor = factor}, NULL},
            .resources = (BtrcGpuBoundResource[]){
                {.slot = 1u, .stage = BTRC_GPU_STAGE_COMPUTE, .buffer = values},
            },
            .resourceCount = 1u,
        },
        1024u,
        error);
}
"""
    built = _compile([compiler, "-std=c11", *STRICT], source, tmp_path, ".c")
    assert built.returncode == 0, built.stderr


def test_python_ir_enums_carry_the_driver_numbers() -> None:
    driver = _driver_enums()
    assert {f"BTRC_GPU_BINDING_{kind.name}": kind.value for kind in IRGpuResourceKind} == driver["BtrcGpuBindingKind"]
    assert {f"BTRC_GPU_ACCESS_{access.name}": access.value for access in IRGpuAccess} == driver["BtrcGpuAccess"]
    assert {f"BTRC_GPU_DISPATCH_{shape.name}": shape.value for shape in IRGpuDispatchShape} == driver[
        "BtrcGpuDispatchShape"
    ]


def test_btrc_ir_enums_carry_the_driver_numbers() -> None:
    driver = _driver_enums()
    model = EnumSource.parse((ROOT / "src/compiler/btrc/ir/Model.btrc").read_text(encoding="utf-8"))
    pairs = (
        (
            "IRGpuResourceKind",
            "IRGPU_RESOURCE_",
            "BtrcGpuBindingKind",
            "BTRC_GPU_BINDING_",
        ),
        ("IRGpuAccess", "IRGPU_ACCESS_", "BtrcGpuAccess", "BTRC_GPU_ACCESS_"),
        (
            "IRGpuDispatchShape",
            "IRGPU_DISPATCH_",
            "BtrcGpuDispatchShape",
            "BTRC_GPU_DISPATCH_",
        ),
    )
    for btrc_enum, btrc_prefix, driver_enum, driver_prefix in pairs:
        respelled = {driver_prefix + name.removeprefix(btrc_prefix): value for name, value in model[btrc_enum].items()}
        # The btrc model alone has a zero "no dispatch" member for vertex and pixel entries.
        respelled.pop("BTRC_GPU_DISPATCH_NONE", None)
        assert respelled == driver[driver_enum], btrc_enum


def test_driver_enums_never_repeat_a_value() -> None:
    for name, values in _driver_enums().items():
        assert len(set(values.values())) == len(values), name


@pytest.mark.parametrize("library_enum", sorted(LIBRARY_ENUMS))
def test_library_enum_lists_its_values_in_the_driver_order(library_enum: str) -> None:
    """Library.GPU converts by position, so its enum must list exactly the driver's members, in the driver's order."""
    prefix, driver_enum, driver_prefix, absent = LIBRARY_ENUMS[library_enum]
    library = EnumSource.parse(_library_text())
    assert library_enum in library, f"Library.GPU declares no enum {library_enum}"
    driver = {
        name: value
        for name, value in _driver_enums()[driver_enum].items()
        if name.removeprefix(driver_prefix) not in absent
    }
    respelled = [LIBRARY_RENAMES.get(name, driver_prefix + name.removeprefix(prefix)) for name in library[library_enum]]
    assert respelled == list(driver)
    # Declared without explicit values: zero-based, in declaration order.
    assert list(library[library_enum].values()) == list(range(len(respelled)))
    values = list(driver.values())
    if library_enum == "GPUFeature":
        assert values == [1 << index for index in range(len(values))]
    else:
        # One-based in the driver, except the fence state, which is zero-based there too.
        first = 0 if library_enum == "GPUFenceState" else 1
        assert values == list(range(first, first + len(values)))


def test_library_texture_formats_exist_in_the_driver() -> None:
    """GPUTextureFormat keeps its historical order, so it is converted by name: every value needs a driver format."""
    formats = EnumSource.parse(_library_text())["GPUTextureFormat"]
    driver = _driver_enums()["BtrcGpuFormat"]
    respelled = {"BTRC_GPU_FORMAT_" + name.removeprefix("GPU_FORMAT_") for name in formats}
    assert respelled == set(driver) - {"BTRC_GPU_FORMAT_UNDEFINED"}
    assert list(formats)[:7] == [
        "GPU_FORMAT_RGBA8_UNORM",
        "GPU_FORMAT_BGRA8_UNORM",
        "GPU_FORMAT_R8_UNORM",
        "GPU_FORMAT_R16_UINT",
        "GPU_FORMAT_RGBA16_FLOAT",
        "GPU_FORMAT_RGBA32_FLOAT",
        "GPU_FORMAT_RGB10A2_UNORM",
    ]


def test_library_usage_constants_are_the_driver_bits() -> None:
    text = _library_text()
    driver = {
        **_driver_enums()["BtrcGpuBufferUsage"],
        **_driver_enums()["BtrcGpuTextureUsage"],
    }
    for constant, bit in LIBRARY_USAGE_BITS.items():
        declared = re.search(rf"\bconst\s+int\s+{constant}\s*=\s*(\d+)\s*;", text)
        assert declared is not None, f"Library.GPU declares no constant {constant}"
        assert int(declared.group(1)) == driver[bit], constant
