"""Library.GPU declares the public surface of docs/design/gpu-native.md, section 6.3.

The stdlib is analyzed by the reference compiler (a program imports every
module of the package) and each class must declare each member of 6.3 with
that access, return type and parameter types; default values are not part of
the comparison. Where the document writes an opaque driver handle as a value
(`BtrcGpuDevice driverDevice()`), the header's handle is a pointer to an
incomplete struct, so the method returns `BtrcGpuDevice*`. The three methods
the compiler calls to pack a typed GPU call (2.10) are checked on every class
a binding argument may have. Blas and Collective are slice 3E's and are
checked once their modules exist.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions

ROOT = Path(__file__).resolve().parents[3]
GPU = ROOT / "src" / "stdlib" / "GPU"

# The modules section 6.1 exports, in its order.
MODULES = (
    "Blas",
    "Collective",
    "GPUBuffer",
    "GPUCommandBatch",
    "GPUDevice",
    "GPUFence",
    "GPUReadback",
    "GPURenderPass",
    "GPURenderPipeline",
    "GPUSampler",
    "GPUSurfaceRenderer",
    "GPUTexture",
)

ULL = "unsigned long long"

# class -> [(access, return type, name, parameter types)], from section 6.3.
SURFACE: dict[str, list[tuple[str, str, str, tuple[str, ...]]]] = {
    "GPUDevice": [
        ("class", "bool", "isAvailable", ()),
        ("class", "GPUDevice", "open", ("bool",)),
        ("class", "GPUDevice", "openHeadless", ()),
        ("class", "GPUDevice", "headless", ()),
        ("class", "GPUDevice", "openForCompute", ()),
        ("class", "GPUDevice", "openWithBackend", ("GPUBackend",)),
        ("class", "GPUDevice", "openForSurface", ("BtrcGpuSurfaceSource", "bool")),
        ("public", "GPUBackend", "backend", ()),
        ("public", "string", "name", ()),
        ("public", "bool", "supports", ("GPUFeature",)),
        ("public", "GPUDeviceState", "state", ()),
        ("public", "GPUDeviceState", "poll", ()),
        ("public", "string", "error", ()),
        ("public", "void", "pumpEvents", ()),
        ("public", "int", "maxTextureDimension2D", ()),
        ("public", "int", "maxTextureDimension3D", ()),
        ("public", "int", "maxTextureArrayLayers", ()),
        ("public", ULL, "maxBufferSize", ()),
        ("public", ULL, "maxStorageBufferBindingSize", ()),
        ("public", ULL, "totalMemory", ()),
        ("public", "void", "prepare", ("GPUComputeShader",)),
        ("public", "void", "waitIdle", ("long",)),
        ("public", "CallbackCancellation", "close", ()),
        ("public", "BtrcGpuDevice*", "driverDevice", ()),
    ],
    "GPUBuffer": [
        ("public", "void", "write", ("Array<T>", "int", "int", "int")),
        ("public", "void", "writeBytes", ("Bytes", "long", "long", "long")),
        ("public", "void", "read", ("Array<T>", "int", "int", "int", "long")),
        ("public", "Array<T>", "toArray", ("int", "int", "long")),
        ("public", "Bytes", "toBytes", ("long", "long", "long")),
        ("public", "void", "clearZero", ()),
        ("public", "T", "get", ("int",)),
        ("public", "void", "set", ("int", "T")),
        ("public", "GPUDevice", "device", ()),
        ("public", "bool", "isOpen", ()),
        ("public", ULL, "byteCount", ()),
        ("public", "int", "elementSize", ()),
        ("public", "int", "elementCount", ()),
        ("public", "GPUBufferStorage", "storage", ()),
        ("public", "BtrcGpuBuffer*", "driverBuffer", ()),
        ("public", "void", "close", ()),
    ],
    "GPUMappedBuffer": [
        ("class", "GPUMappedBuffer", "open", ("GPUDevice", "string", ULL, ULL, "int")),
        ("public", "bool", "isZeroCopy", ()),
        ("public", "GPUDevice", "device", ()),
        ("public", "bool", "isOpen", ()),
        ("public", ULL, "byteCount", ()),
        ("public", "int", "elementSize", ()),
        ("public", "int", "elementCount", ()),
        ("public", "GPUBufferStorage", "storage", ()),
        ("public", "BtrcGpuBuffer*", "driverBuffer", ()),
        ("public", "void", "close", ()),
    ],
    "GPUTextureFormats": [
        ("class", "int", "bytesPerPixel", ("GPUTextureFormat",)),
        ("class", "bool", "isFilterable", ("GPUTextureFormat",)),
        ("class", "float", "halfToFloat", ("unsigned short",)),
    ],
    "GPUTexture2D": [
        (
            "class",
            "GPUTexture2D",
            "create",
            ("GPUDevice", "int", "int", "GPUTextureFormat", "int", "bool", "int", "int"),
        ),
        ("class", "GPUTexture2D", "fromImage", ("GPUDevice", "Image", "bool")),
        ("public", "GPUDevice", "device", ()),
        ("public", "bool", "isOpen", ()),
        ("public", "int", "width", ()),
        ("public", "int", "height", ()),
        ("public", "int", "mipLevels", ()),
        ("public", "int", "sampleCount", ()),
        ("public", "GPUTextureFormat", "format", ()),
        ("public", "void", "uploadBytes", ("Array<unsigned char>", "int")),
        ("public", "void", "uploadRegionBytes", ("Array<unsigned char>", "int", "int", "int", "int", "int")),
        ("public", "void", "uploadImage", ("Image",)),
        ("public", "void", "uploadImageRegion", ("Image", "int", "int")),
        ("public", "void", "uploadFloats", ("Array<float>",)),
        ("public", "void", "generateMipmaps", ("GPUCommandBatch",)),
        ("public", "Array<unsigned char>", "readbackBytes", ("long",)),
        ("public", "Array<float>", "readbackFloats", ("long",)),
        ("public", "Image", "readbackImage", ("long",)),
        ("public", "BtrcGpuTexture*", "driverTexture", ()),
        ("public", "BtrcGpuSampler*", "driverSampler", ()),
        ("public", "void", "close", ()),
    ],
    "GPUTexture2DArray": [
        (
            "class",
            "GPUTexture2DArray",
            "create",
            ("GPUDevice", "int", "int", "int", "GPUTextureFormat", "int", "bool"),
        ),
        ("public", "int", "layers", ()),
        ("public", "int", "width", ()),
        ("public", "int", "height", ()),
        ("public", "GPUTextureFormat", "format", ()),
        ("public", "void", "uploadBytes", ("Array<unsigned char>", "int", "int")),
        ("public", "void", "uploadRegionBytes", ("Array<unsigned char>", "int", "int", "int", "int", "int", "int")),
        ("public", "void", "uploadImage", ("Image", "int")),
        ("public", "void", "uploadImageRegion", ("Image", "int", "int", "int")),
        ("public", "void", "uploadFloats", ("Array<float>", "int")),
        ("public", "Array<unsigned char>", "readbackBytes", ("long", "int")),
        ("public", "Array<float>", "readbackFloats", ("long", "int")),
        ("public", "Image", "readbackImage", ("long", "int")),
        ("public", "BtrcGpuTexture*", "driverTexture", ()),
        ("public", "BtrcGpuSampler*", "driverSampler", ()),
        ("public", "void", "close", ()),
    ],
    "GPUTexture3D": [
        (
            "class",
            "GPUTexture3D",
            "create",
            ("GPUDevice", "int", "int", "int", "GPUTextureFormat", "int", "bool"),
        ),
        ("public", "int", "depth", ()),
        ("public", "int", "width", ()),
        ("public", "int", "height", ()),
        ("public", "GPUTextureFormat", "format", ()),
        ("public", "void", "uploadBytes", ("Array<unsigned char>", "int")),
        ("public", "void", "uploadFloats", ("Array<float>",)),
        ("public", "Array<unsigned char>", "readbackBytes", ("long",)),
        ("public", "Array<float>", "readbackFloats", ("long",)),
        ("public", "BtrcGpuTexture*", "driverTexture", ()),
        ("public", "BtrcGpuSampler*", "driverSampler", ()),
        ("public", "void", "close", ()),
    ],
    "GPUSampler": [
        ("class", "GPUSampler", "create", ("GPUDevice", "GPUFilter", "GPUAddressMode", "GPUFilter", "int")),
        ("public", "BtrcGpuSampler*", "driverSampler", ()),
        ("public", "void", "close", ()),
    ],
    "GPUFence": [
        ("public", "GPUFenceState", "state", ()),
        ("public", "GPUFenceState", "wait", ("long",)),
        ("public", "string", "error", ()),
        ("public", "void", "close", ()),
    ],
    "GPUCommandBatch": [
        ("class", "GPUCommandBatch", "begin", ("GPUDevice",)),
        ("public", "void", "dispatch", ("GPUComputeShader", "int", "GPUArguments")),
        ("public", "void", "dispatch2D", ("GPUComputeShader", "int", "int", "GPUArguments")),
        ("public", "void", "dispatchGroups", ("GPUComputeShader", "int", "int", "int", "GPUArguments")),
        ("public", "void", "dispatchIndirect", ("GPUComputeShader", "IGPUBuffer", "long", "GPUArguments")),
        ("public", "void", "copyBufferToBuffer", ("IGPUBuffer", "long", "IGPUBuffer", "long", "long")),
        (
            "public",
            "void",
            "copyTextureToTexture",
            ("GPUTexture2D", "int", "int", "GPUTexture2D", "int", "int", "int", "int"),
        ),
        ("public", "void", "copyTextureLayer", ("GPUTexture2DArray", "int", "GPUTexture2DArray", "int")),
        ("public", "GPURenderPass", "beginRenderPass", ("GPURenderTargets",)),
        ("public", "GPUFence", "submit", ()),
        ("public", "void", "submitAndWait", ("long",)),
        ("public", "void", "close", ()),
        ("public", "void", "computeBarrier", ()),
        ("public", "void", "endComputePass", ()),
        ("public", "BtrcGpuBatch*", "driverBatch", ()),
    ],
    "GPURenderTargets": [
        (
            "public",
            "GPURenderTargets",
            "color",
            ("GPUTexture2D", "GPULoadAction", "double", "double", "double", "double"),
        ),
        (
            "public",
            "GPURenderTargets",
            "colorLayer",
            ("GPUTexture2DArray", "int", "GPULoadAction", "double", "double", "double", "double"),
        ),
        ("public", "GPURenderTargets", "resolveInto", ("GPUTexture2D",)),
        ("public", "GPURenderTargets", "depthStencil", ("GPUTexture2D", "GPULoadAction", "double", "int")),
    ],
    "GPURenderPass": [
        ("public", "void", "setViewport", ("double", "double", "double", "double", "double", "double")),
        ("public", "void", "setScissor", ("int", "int", "int", "int")),
        ("public", "void", "setStencilReference", ("int",)),
        ("public", "void", "setVertexBuffer", ("int", "IGPUBuffer", "long")),
        ("public", "void", "setIndexBuffer", ("IGPUBuffer", "GPUIndexFormat", "long")),
        ("public", "void", "draw", ("GPURenderPipeline", "int", "int", "GPUArguments")),
        ("public", "void", "drawIndexed", ("GPURenderPipeline", "int", "int", "int", "int", "GPUArguments")),
        ("public", "void", "drawIndirect", ("GPURenderPipeline", "IGPUBuffer", "long", "int", "GPUArguments")),
        (
            "public",
            "void",
            "drawIndexedIndirect",
            ("GPURenderPipeline", "IGPUBuffer", "long", "int", "GPUArguments"),
        ),
        ("public", "void", "end", ()),
    ],
    "GPURenderState": [
        ("public", "GPURenderState", "colorTarget", ("GPUTextureFormat", "GPUBlend")),
        ("public", "GPURenderState", "depth", ("GPUTextureFormat", "GPUCompare", "bool")),
        ("public", "GPURenderState", "topology", ("GPUTopology",)),
        ("public", "GPURenderState", "cull", ("GPUCullMode", "bool")),
        ("public", "GPURenderState", "samples", ("int",)),
    ],
    "GPURenderPipeline": [
        ("class", "GPURenderPipeline", "create", ("GPUDevice", "GPUVertexShader", "GPUPixelShader", "GPURenderState")),
        ("public", "GPUDevice", "device", ()),
        ("public", "BtrcGpuPipeline*", "driverPipeline", ()),
        ("public", "void", "close", ()),
    ],
    "GPUSurfaceRenderer": [
        ("class", "GPUSurfaceRenderer", "forSurface", ("GPUDevice", "BtrcGpuSurfaceSource", "bool", "bool")),
        ("class", "GPUSurfaceRenderer", "offscreen", ("GPUDevice", "GPUTexture2D", "bool")),
        ("public", "bool", "isOpen", ()),
        ("public", "bool", "isHDR", ()),
        ("public", "bool", "captureEnabled", ()),
        ("public", "void", "requestCapture", ()),
        ("public", "int", "width", ()),
        ("public", "int", "height", ()),
        ("public", "GPUTextureFormat", "format", ()),
        ("public", "string", "error", ()),
        ("public", "GPUDevice", "device", ()),
        ("public", ULL, "frameNumber", ()),
        ("public", "bool", "frameActive", (ULL,)),
        ("public", "void", "resize", ("int", "int")),
        ("public", "GPUFrameAvailability", "beginFrame", ("double", "double", "double", "double")),
        ("public", "GPURenderPass", "pass", ()),
        ("public", "GPUCommandBatch", "batch", ()),
        ("public", "GPUTexture2D", "frameTexture", ()),
        ("public", "void", "finishDrawing", ()),
        ("public", "bool", "present", ()),
        ("public", ULL, "presentedCount", ()),
        ("public", "void", "discardFrame", ()),
        ("public", "void", "close", ()),
    ],
    "GPUReadback": [
        ("class", "GPUReadback", "create", ("GPUSurfaceRenderer", "int", "CallbackScope?")),
        ("class", "GPUReadback", "ofBuffer", ("GPUCommandBatch", "IGPUBuffer", "long", "long", "CallbackScope?")),
        ("class", "GPUReadback", "ofTexture", ("GPUCommandBatch", "GPUTexture2D", "CallbackScope?")),
        ("public", "bool", "submit", ()),
        ("public", "GPUReadbackState", "state", ()),
        ("public", "GPUReadbackState", "poll", ()),
        ("public", "GPUReadbackState", "wait", ("long",)),
        ("public", "bool", "isOpen", ()),
        ("public", "string", "error", ()),
        ("public", "Image", "takeImage", ()),
        ("public", "Bytes", "takeBytes", ()),
        ("public", "CallbackCancellation", "cancel", ()),
        ("public", "CallbackCancellation", "pollCompletion", ()),
        ("public", "CallbackCancellation", "close", ()),
    ],
    "Blas": [
        (
            "class",
            "void",
            "gemm",
            ("GPUCommandBatch", "BlasType", "BlasMatrix", "BlasMatrix", "BlasMatrix", "float", "float"),
        ),
        (
            "class",
            "void",
            "gemmBatched",
            (
                "GPUCommandBatch",
                "BlasType",
                "int",
                "BlasMatrix",
                "long",
                "BlasMatrix",
                "long",
                "BlasMatrix",
                "long",
                "float",
                "float",
            ),
        ),
        ("class", "bool", "usesVendorKernel", ("GPUDevice",)),
    ],
    "Collective": [
        ("class", "Collective?", "open", ("Vector<GPUDevice>",)),
        ("public", "int", "deviceCount", ()),
        ("public", "void", "allReduceSum", ("Vector<IGPUBuffer>", "BlasType", "long")),
        ("public", "void", "broadcast", ("Vector<IGPUBuffer>", "BlasType", "long", "int")),
        ("public", "void", "close", ()),
    ],
}

# Class -> the module that defines it, for the classes slice 3E adds.
SLICE_3E = {"Blas": "Blas", "Collective": "Collective"}

# The constructor of GPUBuffer<T>, built with `new` (6.2), and of the builders.
CONSTRUCTORS = {
    "GPUBuffer": ("GPUDevice", "int", "GPUBufferStorage", "int"),
    "GPURenderTargets": (),
    "GPURenderState": (),
}

# The methods a typed GPU call reads its handles from (2.10), per binding argument class.
COMPILER_CALLS = {
    "GPUBuffer": "driverBuffer",
    "GPUMappedBuffer": "driverBuffer",
    "GPUTexture2D": "driverTexture",
    "GPUTexture2DArray": "driverTexture",
    "GPUTexture3D": "driverTexture",
    "GPUSampler": "driverSampler",
}

ENUMS = {
    "GPUBackend": [
        "GPU_BACKEND_METAL",
        "GPU_BACKEND_VULKAN",
        "GPU_BACKEND_CUDA",
        "GPU_BACKEND_WEBGPU",
        "GPU_BACKEND_D3D12",
    ],
    "GPUDeviceState": [
        "GPU_DEVICE_REQUESTING_ADAPTER",
        "GPU_DEVICE_REQUESTING_DEVICE",
        "GPU_DEVICE_READY",
        "GPU_DEVICE_FAILED",
        "GPU_DEVICE_CLOSING",
        "GPU_DEVICE_CLOSED",
    ],
    "GPUFrameAvailability": [
        "GPU_SURFACE_FRAME_READY",
        "GPU_SURFACE_FRAME_EMPTY",
        "GPU_SURFACE_FRAME_RETRY",
        "GPU_SURFACE_FRAME_UNAVAILABLE",
    ],
    "GPUReadbackState": [
        "GPU_READBACK_ENCODED",
        "GPU_READBACK_MAPPING",
        "GPU_READBACK_READY",
        "GPU_READBACK_FAILED",
        "GPU_READBACK_CLOSING",
        "GPU_READBACK_CLOSED",
    ],
    "GPUFenceState": ["GPU_FENCE_PENDING", "GPU_FENCE_SIGNALED", "GPU_FENCE_FAILED"],
}


def _type_text(analyzed, type_expr) -> str:
    """A type as source spells it: analysis carries a class or interface value as one pointer level."""
    if type_expr is None:
        return "void"
    text = type_expr.base
    if type_expr.generic_args:
        text += "<" + ", ".join(_type_text(analyzed, argument) for argument in type_expr.generic_args) + ">"
    managed = type_expr.base in analyzed.class_table or type_expr.base in analyzed.interface_table
    text += "*" * max(0, type_expr.pointer_depth - (1 if managed else 0))
    return text + ("?" if type_expr.is_nullable else "")


@pytest.fixture(scope="module")
def analyzed():
    present = [name for name in MODULES if (GPU / f"{name}.btrc").is_file()]
    source = "".join(f"import Library.GPU.{name};\n" for name in present) + "int main() { return 0; }\n"
    frontend = Compiler().compile_frontend(
        source, str(ROOT / "GPUStdlibApi.btrc"), CompilerOptions(), filename="GPUStdlibApi.btrc"
    )
    assert frontend.analyzed.errors == []
    return frontend.analyzed


def _members(analyzed, owner: str) -> dict[str, object]:
    assert owner in analyzed.class_table, f"Library.GPU declares no class {owner}"
    return analyzed.class_table[owner].methods


@pytest.mark.parametrize("owner", sorted(SURFACE))
def test_class_declares_its_section_6_3_members(analyzed, owner: str) -> None:
    if owner in SLICE_3E and not (GPU / f"{SLICE_3E[owner]}.btrc").is_file():
        pytest.skip(f"{owner} is slice 3E's module")
    methods = _members(analyzed, owner)
    for access, returns, name, parameters in SURFACE[owner]:
        assert name in methods, f"{owner}.{name} is missing"
        method = methods[name]
        assert method.access == access, f"{owner}.{name} is {method.access}, not {access}"
        assert _type_text(analyzed, method.return_type) == returns, (
            f"{owner}.{name} returns {_type_text(analyzed, method.return_type)}"
        )
        assert tuple(_type_text(analyzed, parameter.type) for parameter in method.params) == parameters, (
            f"{owner}.{name}"
        )


@pytest.mark.parametrize("owner", sorted(CONSTRUCTORS))
def test_builders_and_generic_buffers_are_constructed(analyzed, owner: str) -> None:
    constructor = analyzed.class_table[owner].constructor
    assert constructor is not None and constructor.access == "public", owner
    assert tuple(_type_text(analyzed, parameter.type) for parameter in constructor.params) == CONSTRUCTORS[owner]


@pytest.mark.parametrize("owner", sorted(COMPILER_CALLS))
def test_every_driver_method_the_compiler_calls_exists(analyzed, owner: str) -> None:
    name = COMPILER_CALLS[owner]
    methods = _members(analyzed, owner)
    assert name in methods and methods[name].access == "public" and not methods[name].params, f"{owner}.{name}"
    assert _type_text(analyzed, methods[name].return_type).startswith("BtrcGpu"), f"{owner}.{name}"


def test_erased_buffers_offer_the_interface(analyzed) -> None:
    for owner in ("GPUBuffer", "GPUMappedBuffer"):
        assert "IGPUBuffer" in analyzed.class_table[owner].interfaces, owner
    assert "ICallbackRegistration" in analyzed.class_table["GPUReadback"].interfaces


def test_kept_enums_keep_their_values_in_order() -> None:
    """The source-compatible enums of 6.4 and the new ones of 6.3, read from the package's sources."""
    text = "\n".join(path.read_text(encoding="utf-8") for path in sorted(GPU.glob("*.btrc")))
    for name, values in ENUMS.items():
        start = text.index(f"enum {name} ")
        body = text[text.index("{", start) + 1 : text.index("}", start)]
        declared = [entry.strip() for entry in body.replace("\n", " ").split(",") if entry.strip()]
        assert declared == values, name


def test_half_to_float_is_bit_exact_for_all_binary16_values(tmp_path: Path) -> None:
    """GPUTextureFormats.halfToFloat matches IEEE-754 binary16->binary32 bit-for-bit across all 65,536 inputs."""
    import subprocess

    from src.compiler.build import HostCCompiler

    source = """
import Library.GPU.GPUTexture;
import Library.Core.Bytes;

uint32_t referenceHalfToFloatBits(unsigned short halfBits) {
	uint32_t half = (uint32_t)halfBits;
	uint32_t sign = (half & 0x8000u) << 16u;
	uint32_t exponent = (half >> 10u) & 0x1Fu;
	uint32_t fraction = half & 0x3FFu;
	if (exponent == 0u) {
		if (fraction == 0u) { return sign; }
		uint32_t scaled = 113u;
		while ((fraction & 0x400u) == 0u) {
			fraction <<= 1u;
			scaled--;
		}
		fraction &= 0x3FFu;
		return sign | (scaled << 23u) | (fraction << 13u);
	}
	if (exponent == 31u) { return sign | 0x7F800000u | (fraction << 13u); }
	return sign | ((exponent + 112u) << 23u) | (fraction << 13u);
}

int main() {
	for (int value = 0; value < 65536; value++) {
		unsigned short h = (unsigned short)value;
		float got = GPUTextureFormats.halfToFloat(h);
		uint32_t gotBits = 0u;
		memcpy(&gotBits, &got, sizeof(float));
		uint32_t expectedBits = referenceHalfToFloatBits(h);
		if (gotBits != expectedBits) {
			printf("mismatch for 0x%04x: got=0x%08x expected=0x%08x\\n", value, gotBits, expectedBits);
			return 1;
		}
	}
	return 0;
}
"""
    program = tmp_path / "half_check.btrc"
    program.write_text(source, encoding="utf-8")
    result = Compiler().compile(
        source,
        str(program),
        CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    c_file = tmp_path / "half_check.c"
    exe = tmp_path / "half_check"
    c_file.write_text(result.c_source, encoding="utf-8")
    compile_cmd = [HostCCompiler.default(), "-std=c11", "-O2", str(c_file), "-o", str(exe), "-lm"]
    compiled = subprocess.run(compile_cmd, capture_output=True, text=True, timeout=60)
    assert compiled.returncode == 0, compiled.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stdout + ran.stderr
