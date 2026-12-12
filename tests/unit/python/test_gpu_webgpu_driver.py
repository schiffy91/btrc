"""The browser WebGPU backend of Library.GPU (src/stdlib/GPU/Web).

Three kinds of check, each with its own needs:

* Static checks of ``WebGPUDriver.c`` and its manifest records run anywhere.
* A strict C11 compile of the Web sources needs ``emcc`` with a built
  sysroot, and the WGSL of the test programs needs ``naga``.
* Live runs need ``emcc`` and Chrome. ``tests/harness/webgpu_browser.py``
  builds each program of ``tests/native/gpu/webgpu`` for ``web-wasm32``
  through the reference compiler and the link plan, serves it on 127.0.0.1
  and runs it in headless Chrome on ``navigator.gpu``. The programs check
  their own results; the tests here check what they print.

A check whose tool is missing skips. The dev shell carries ``naga``; the web
shell (``nix develop .#web``) adds Emscripten and a writable ``EM_CACHE`` for
the compile and the live runs.

``BTRC_WEBGPU_CORPUS=1`` also runs every program of ``tests/corpus/gpu`` in
the browser, one build each.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT
from tests.harness.webgpu_browser import MAIN, WebProgram, WebReport, WebToolchain, run_script
from tests.unit.python.test_media_dsp_parity import PARITY_HARNESS_BTRC

REPO = Path(__file__).resolve().parents[3]
GPU = REPO / "src/stdlib/GPU"
DRIVER = GPU / "Web/WebGPUDriver.c"
PROGRAMS = REPO / "tests/native/gpu/webgpu"
CORPUS = REPO / "tests/corpus/gpu"

# What C11 promises of one string literal, which -pedantic-errors enforces.
C11_LITERAL_LIMIT = 4095
# A block closes at the start of a line, or on the line it opens on.
JS_BLOCK = re.compile(
    r"^EM_(?:ASYNC_)?JS\([^,\n]+, (\w+), \(([^)]*)\), \{(?:\n(.*?)\n|([^\n]*))\}\)(;?)$", re.DOTALL | re.MULTILINE
)
WGSL_PAYLOAD = re.compile(r"static const char (\w+)__wgsl\[\] = \{([0-9,\s]*)\};")

# The flags the link plan compiles a first-party Web unit with.
STRICT = ("-x", "c", "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2")

# The page of the surface test: the canvas the program presents on, and the
# answer to its BTRC_WEB_PROBE lines, which is what the canvas itself reports.
CANVAS_PAGE = """<canvas id="view" width="16" height="16"></canvas>
<script>
window.btrcProbe = function () {
  var canvas = document.getElementById("view");
  var c = canvas.getContext("webgpu").getConfiguration();
  return "format=" + c.format + " colorSpace=" + c.colorSpace +
    " toneMapping=" + (c.toneMapping ? c.toneMapping.mode : "none") + " size=" + canvas.width + "x" + canvas.height;
};
</script>"""

# Corpus programs that cannot run on the Web, with the reason.
CORPUS_NOT_ON_WEB = {
    "GpuAndThreadsSameModule": "starts threads, which this Web build does not have",
    "GpuHalfTypes": "uses Float16, which the WGSL emitter rejects",
}


def _wgsl_payloads(c_source: str) -> dict[str, str]:
    payloads = {}
    for name, body in WGSL_PAYLOAD.findall(c_source):
        values = [int(value) for value in body.replace("\n", " ").split(",") if value.strip()]
        assert values and values[-1] == 0, name
        payloads[name] = bytes(values[:-1]).decode("utf-8")
    return payloads


def _naga_accepts(payloads: dict[str, str], directory: Path) -> None:
    naga = shutil.which("naga")
    assert naga is not None
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in payloads.items():
        path = directory / f"{name}.wgsl"
        path.write_text(text, encoding="utf-8")
        checked = subprocess.run([naga, str(path)], capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False)
        assert checked.returncode == 0, f"naga rejected {name}: {checked.stdout}{checked.stderr}"


def _run(tmp_path: Path, name: str, source: str | None = None, body: str = "", timeout: float = 120.0) -> WebReport:
    """Builds one program for the Web and returns what its page reported."""
    toolchain = WebToolchain.require()
    program = WebProgram(toolchain, tmp_path / name, body=body, timeout=timeout)
    text = source if source is not None else (PROGRAMS / f"{name}.btrc").read_text(encoding="utf-8")
    generated, plan = program.compile(text, name)
    if shutil.which("naga") is not None:
        _naga_accepts(_wgsl_payloads(generated.read_text(encoding="utf-8")), tmp_path / name / "wgsl")
    program.link(generated, plan, name)
    report = program.run()
    assert report.error is None, (report.error, report.output)
    if report.status == 77:
        # The browser has no WebGPU adapter; the program printed why.
        pytest.skip("; ".join(report.output))
    assert report.status == 0, report.output
    return report


def _fields(text: str) -> dict[str, str]:
    """`a 1 b 2` or `a=1 b=2` as a mapping."""
    if "=" in text:
        return dict(part.split("=", 1) for part in text.split())
    words = text.split()
    return dict(zip(words[0::2], words[1::2], strict=False))


# ---------------------------------------------------------------------------
# Static
# ---------------------------------------------------------------------------


def test_webgpu_driver_javascript_fits_c11_string_literals() -> None:
    """Each EM_JS block is one string literal, and none is followed by a semicolon."""
    source = DRIVER.read_text(encoding="utf-8")
    blocks = JS_BLOCK.findall(source)
    # Every block is measured.
    assert len(blocks) == len(re.findall(r"^EM_(?:ASYNC_)?JS\(", source, re.MULTILINE)) > 50
    for name, parameters, body, line, semicolon in blocks:
        # The preprocessor joins the parameter list, a separator and the
        # body, with each run of white space as one space.
        literal = len(parameters) + 4 + len(re.sub(r"\s+", " ", body or line))
        assert literal < C11_LITERAL_LIMIT, (name, literal)
        assert semicolon == "", f"{name}: an EM_JS block is a whole declaration; a semicolon after it is an error"


def test_webgpu_driver_fills_the_whole_table_but_the_optional_members() -> None:
    """Every member of BtrcGpuDriver is set; only the optional ones are NULL."""
    header = (REPO / "src/runtime/gpu/btrc_gpu_driver.h").read_text(encoding="utf-8")
    table = header[header.index("struct BtrcGpuDriver {") :]
    table = table[: table.index("\n} BtrcGpuDriver;")]
    members = set(re.findall(r"\(\*(\w+)\)\(", table))
    assert len(members) > 40
    source = DRIVER.read_text(encoding="utf-8")
    initializer = source[source.index("static const BtrcGpuDriver wg_driver = {") :]
    initializer = initializer[: initializer.index("\n};")]
    assigned = dict(re.findall(r"\.(\w+) = (\w+)", initializer))
    assert members - set(assigned) == set()
    assert {name for name, value in assigned.items() if value == "NULL"} == {
        "blas_gemm",
        "fused_pipeline_create",
        "texture_import_dmabuf",
    }
    # The browser API is bound here, not through Emscripten's WebGPU header or a port.
    included = set(re.findall(r'^#include [<"]([^>"]+)[>"]', source, re.MULTILINE))
    assert "../../../runtime/gpu/btrc_gpu_driver.h" in included and "emscripten.h" in included
    assert not [name for name in included if "webgpu" in name.lower() or "dawn" in name.lower()]


def test_webgpu_driver_is_a_web_only_source_of_the_driver_module() -> None:
    manifest = tomllib.loads((GPU / "btrc.toml").read_text(encoding="utf-8"))
    sources = {record["path"]: record for record in manifest["native"]["sources"]}
    assert sources["Web/WebGPUDriver.c"]["os"] == ["web"]
    assert sources["Web/WebGPUDriver.c"]["modules"] == ["Driver"]
    assert sources["Web/WebCanvasSurface.c"]["os"] == ["web"]
    assert "web" in sources["DriverFront.c"]["os"]
    bindings = {record["module"]: record for record in manifest["native"]["bindings"]}
    assert "web" in bindings["Driver"]["os"]
    assert bindings["Web.WebCanvasSurface"]["os"] == ["web"]
    assert "Web.WebCanvasSurface" in manifest["package"]["exports"]


# ---------------------------------------------------------------------------
# Tools without a browser
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "extra"),
    [
        ("src/stdlib/GPU/Web/WebGPUDriver.c", ()),
        ("src/stdlib/GPU/Web/WebCanvasSurface.c", ()),
        ("src/stdlib/GPU/DriverFront.c", ()),
        # Its EM_JS blocks end with the semicolon Emscripten documents, which
        # the link plan allows on the Web.
        ("src/stdlib/UI/Native/Web/WebDom.c", ("-Wno-extra-semi",)),
        ("src/stdlib/UI/Native/Web/WebDomMaterial.c", ("-Wno-extra-semi",)),
    ],
)
def test_web_sources_compile_as_strict_c11_with_emscripten(tmp_path: Path, source: str, extra: tuple[str, ...]) -> None:
    emcc = WebToolchain.require_emcc()
    command = [emcc, *STRICT, *extra, f"-I{REPO / 'src/runtime/gpu'}", "-D_GNU_SOURCE=1", "-c", str(REPO / source)]
    compiled = subprocess.run(
        [*command, "-o", str(tmp_path / "unit.o")],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
        check=False,
    )
    assert compiled.returncode == 0, compiled.stderr


def test_emscripten_no_longer_takes_the_webgpu_port_flag(tmp_path: Path) -> None:
    """Why the link plan passes no -sUSE_WEBGPU: Emscripten 5 refuses it."""
    emcc = WebToolchain.require_emcc()
    version = subprocess.run([emcc, "--version"], capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False)
    found = re.search(r"\b(\d+)\.\d+\.\d+\b", version.stdout)
    if found is None or int(found.group(1)) < 5:
        pytest.skip("this Emscripten predates the removal of -sUSE_WEBGPU")
    source = tmp_path / "empty.c"
    source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    linked = subprocess.run(
        [emcc, "-sUSE_WEBGPU=1", str(source), "-o", str(tmp_path / "empty.js")],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
        check=False,
    )
    assert linked.returncode != 0
    assert "USE_WEBGPU" in linked.stderr


@pytest.mark.parametrize("name", ["WebgpuCompute", "WebgpuRender", "WebgpuFailure"])
def test_webgpu_test_programs_emit_wgsl_that_naga_accepts(tmp_path: Path, name: str) -> None:
    if shutil.which("naga") is None:
        pytest.skip("naga is not on PATH")
    path = tmp_path / f"{name}.btrc"
    text = (PROGRAMS / f"{name}.btrc").read_text(encoding="utf-8") + MAIN
    path.write_text(text, encoding="utf-8")
    compiled = Compiler().compile(
        text, str(path), CompilerOptions(gpu_target="wgsl", strict_imports=True, use_cache=False, use_ast_cache=False)
    )
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    payloads = _wgsl_payloads(compiled.c_source or "")
    assert payloads
    _naga_accepts(payloads, tmp_path / "wgsl")


# ---------------------------------------------------------------------------
# Live runs in headless Chrome
# ---------------------------------------------------------------------------


def test_webgpu_compute_kernel_fence_and_readback_in_a_browser(tmp_path: Path) -> None:
    report = _run(tmp_path, "WebgpuCompute")
    assert report.line("backend webgpu:") == "true"
    # Pending at submit and at a zero wait, signaled by a wait that suspends.
    assert report.line("fence:") == "pending pending signaled"
    assert report.line("shared buffers:") == "true"
    assert report.line("device buffers and copy:") == "true"
    assert report.line("wait idle:") == "signaled true"
    assert "PASS: WebgpuCompute" in report.output


def test_webgpu_render_depth_multisampling_and_mipmaps_in_a_browser(tmp_path: Path) -> None:
    report = _run(tmp_path, "WebgpuRender")
    assert report.line("vertex and pixel pipeline:") == "true"
    depth = report.line("depth and 4x:").split()
    assert depth[:9] == ["near", "0", "255", "far", "255", "0", "edge", depth[7], depth[8]]
    # The resolved pixel on the diagonal holds some samples of each color.
    assert 0 < int(depth[7]) < 255 and 0 < int(depth[8]) < 255
    gray = [int(value) for value in report.line("mipmaps: smallest level").split()]
    assert gray[0] == gray[1] == gray[2] and 126 <= gray[0] <= 129
    assert "PASS: WebgpuRender" in report.output


def test_webgpu_validation_error_fails_the_fence_in_a_browser(tmp_path: Path) -> None:
    report = _run(tmp_path, "WebgpuFailure")
    assert report.line("rejected batch:") == "failed true"
    message = report.line("message:")
    assert message.startswith("WebGPU: the batch failed:")
    # The browser's own words follow the prefix.
    assert len(message) > len("WebGPU: the batch failed:") + 20
    assert report.line("next batch:") == "true"
    assert "PASS: WebgpuFailure" in report.output


def test_webgpu_refused_shader_and_lost_device_in_a_browser(tmp_path: Path) -> None:
    """A C probe on the driver table, for the two failures a btrc program cannot cause."""
    toolchain = WebToolchain.require()
    command = [
        toolchain.emcc,
        *STRICT[2:],
        f"-I{REPO / 'src/runtime/gpu'}",
        "-D_GNU_SOURCE=1",
        str(PROGRAMS / "webgpu_failure_probe.c"),
        str(DRIVER),
        "-sASYNCIFY",
        "-sASYNCIFY_STACK_SIZE=262144",
        "-sALLOW_MEMORY_GROWTH=1",
        "-o",
        str(tmp_path / "probe.js"),
    ]
    built = subprocess.run(command, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT, check=False)
    assert built.returncode == 0, built.stderr
    report = run_script(toolchain, tmp_path, "probe.js")
    assert report.error is None, (report.error, report.output)
    if report.status == 77:
        pytest.skip("; ".join(report.output))
    assert report.status == 0, report.output
    # BTRC_GPU_SHADER_REJECTED, with the line the browser's compiler objects to.
    assert report.line("broken shader:") == "pipeline none status 5"
    assert "missing" in report.line("message:")
    assert report.line("valid shader:").startswith("pipeline made status 0")
    # BTRC_GPU_DEVICE_LOST once the browser reports the loss.
    assert report.line("lost device:") == "batch none status 6"
    assert report.line("loss:").startswith("WebGPU: the device was lost:")
    assert "PASS: webgpu_failure_probe" in report.output


def test_webgpu_canvas_surface_color_spaces_in_a_browser(tmp_path: Path) -> None:
    """Each configuration presents, and the canvas reports the mode the renderer says is active."""
    report = _run(tmp_path, "WebgpuSurface", body=CANVAS_PAGE)
    supports = _fields(report.line("supports:"))
    assert supports["srgb"] == "true"
    assert supports["rec2020"] == "false"

    def expected(space: str) -> str:
        """The renderer's fallback: extended range, then Display P3, then sRGB."""
        if space == "rec2020" and supports["display-p3"] == "true":
            return "display-p3"
        return space if supports.get(space) == "true" else "srgb"

    requested = {
        "default": ("srgb", "1", "64x64"),
        "srgb-depth-4x": ("srgb", "4", "64x64"),
        "display-p3": ("display-p3", "1", "64x64"),
        "extended-linear-float16": ("extended-linear-float16", "4", "64x64"),
        "rec2020": ("rec2020", "1", "64x64"),
        "resized": ("srgb", "1", "32x24"),
    }
    for tag, (space, samples, size) in requested.items():
        frame = _fields(report.line(f"frame {tag}:"))
        canvas = _fields(report.line(f"probe {tag}:"))
        assert frame["space"] == expected(space), (tag, frame)
        assert frame["samples"] == samples, (tag, frame)
        assert frame["size"] == size and canvas["size"] == size, (tag, frame, canvas)
        assert frame["format"] == canvas["format"], (tag, frame, canvas)
        if frame["space"] == "extended-linear-float16":
            assert (canvas["format"], canvas["colorSpace"], canvas["toneMapping"]) == (
                "rgba16float",
                "srgb-linear",
                "extended",
            )
            assert frame["hdr"] == "true"
        else:
            assert canvas["colorSpace"] == frame["space"], (tag, frame, canvas)
            assert canvas["format"] in {"bgra8unorm", "rgba8unorm"}, (tag, canvas)
            assert canvas["toneMapping"] in {"standard", "none"}, (tag, canvas)
            assert frame["hdr"] == "false"
    assert report.line("missing canvas:").startswith("WebGPU: no canvas matches the selector")
    assert "PASS: WebgpuSurface" in report.output


def test_gpudsp_matches_cpudsp_on_webgpu_in_a_browser(tmp_path: Path) -> None:
    """The tree's CPU against GPU parity program, with GPUDSP on the browser's device."""
    assert PARITY_HARNESS_BTRC.count("int main() {") == 1
    source = PARITY_HARNESS_BTRC.replace("int main() {", "int webMain() {")
    # The saw and square voices step at each phase wrap, and the correction
    # divides the wrapped phase by the phase step (about 1/218 at 220 Hz), so
    # one unit in the last place of the phase moves a sample near a wrap by
    # up to 3e-4. A browser's shader compiler may contract or reorder that
    # arithmetic. Measured in Chrome 159 on Apple Metal: sine 1.0e-5, saw
    # 2.8e-4, square 3.0e-4, triangle 2e-6, with 25 and 59 of 4096 frames of
    # the two stepped voices above 1e-5. The native tolerance stays 1e-5.
    native = 'reportCheck("renderPolyBlepBatch_4wave", maxDiffSignals(oscCpu, oscGpu), tol,'
    assert source.count(native) == 1
    source = source.replace(native, native.replace(" tol,", " 1.0e-3f,"))
    report = _run(tmp_path, "WebgpuDspParity", source=source, timeout=240.0)
    assert report.line("BACKEND").endswith("WebGPU) hw=true"), report.output[:2]
    checks = [line for line in report.output if line.startswith(("PASS ", "FAIL "))]
    assert not [line for line in checks if line.startswith("FAIL ")], checks
    for name in (
        "aggregate_SUM",
        "applyGainPanRamp",
        "crossfade_equal_power",
        "filterTptSvfBatch_16t_6band",
        "fftMagnitudeSpectrum",
        "fftConvolveBatch_upola",
        "renderPolyBlepBatch_4wave",
        "resampleHermiteBatch_loop",
        "signal_graph_pdc",
    ):
        assert any(line.startswith(f"PASS {name}") for line in checks), (name, checks)
    assert len(checks) >= 40, checks


@pytest.mark.parametrize("name", sorted(path.stem for path in CORPUS.glob("*.btrc")))
def test_gpu_corpus_program_in_a_browser(tmp_path: Path, name: str) -> None:
    # Without the tools this skips as every live run does; the switch only
    # matters where a browser run is possible.
    WebToolchain.require()
    if os.environ.get("BTRC_WEBGPU_CORPUS", "").strip() != "1":
        pytest.skip("set BTRC_WEBGPU_CORPUS=1 to run the GPU corpus in a browser")
    if name in CORPUS_NOT_ON_WEB:
        pytest.skip(CORPUS_NOT_ON_WEB[name])
    source = (CORPUS / f"{name}.btrc").read_text(encoding="utf-8")
    assert source.count("int main() {") == 1, name
    report = _run(tmp_path, name, source=source.replace("int main() {", "int webMain() {"), body=CANVAS_PAGE)
    assert any(line.startswith("PASS") for line in report.output), report.output
