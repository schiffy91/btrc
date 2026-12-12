"""Dual-compiler parity tests for `@dsp`, `dsp_only` manifests, and algebraic operator overloading.

Proves 100% parity between the Python reference compiler (`btrcpy`) and the
self-hosted BTRC compiler (`btrcc`, built into a temporary `build/btrcc-dsp-test-<pid>`
and deleted on teardown):

1. Extended `btrc.toml` package manifests (`[package].dsp_only` + optional
   `btrc-build` top-level tables `[workspace]`, `[defaults]`, `[bin.*]`,
   `[tests.*]`, `[checks]`, `[task.*]`).
2. Single-source dual lowering of `@dsp(elementwise)` and `@dsp(per_track)`
   into `@realtime`-safe C11 CPU functions AND companion `@gpu(compute)`
   shaders (`<name>__dsp_gpu`), validated across MSL, SPIR-V (`spirv-val`),
   PTX, and WGSL (`naga`), plus live Apple Metal CPU vs GPU parity (`<= 1e-6`).
3. Strict compile-time drift enforcement inside `@dsp`, `@dsp(elementwise)`,
   `@dsp(per_track)`, and `dsp_only = true` packages.
4. Restricted algebraic operator overloading (`+`, `-`, `*`, `/`, unary `-`),
   overload resolution by operand type, reverse scalar multiplication,
   chaining, `@dsp`/`@realtime` integration, and rejection of non-algebraic
   operators (`<<`, `>>`, `->`, `[]`, `,`, `&&`, `||`, `=`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TRANSPILE_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
# One per process: pytest-xdist workers each build their own, and one worker's
# teardown must not delete the compiler another is still running.
TEMP_BTRCC = REPO / "build" / f"btrcc-dsp-test-{os.getpid()}"

SPIRV_PAYLOAD = re.compile(r"static const (?:uint32_t|unsigned int) (\w+)__spirv\[\] = \{([0-9a-fxA-FXuU,\s]*)\};")
WGSL_PAYLOAD = re.compile(r"static const char (\w+)__wgsl\[\] = \{([0-9,\s]*)\};")
MSL_PAYLOAD = re.compile(r"static const char (\w+)__msl\[\] = \{([0-9,\s]*)\};")
PTX_PAYLOAD = re.compile(r"static const char (\w+)__ptx\[\] = \{([0-9,\s]*)\};")


def _host_cc() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang").is_file():
        return "/usr/bin/clang"
    return shutil.which("clang") or shutil.which("cc") or "cc"


def _host_cxx() -> str:
    if sys.platform == "darwin" and Path("/usr/bin/clang++").is_file():
        return "/usr/bin/clang++"
    return shutil.which("clang++") or shutil.which("c++") or "c++"


def _tool_path(name: str, nix_fallback: str | None = None) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    if nix_fallback and Path(nix_fallback).is_file():
        return nix_fallback
    return None


def _canonical_json(payload: dict) -> str:
    return (
        json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n"
    )


@dataclass(frozen=True)
class CompileOutcome:
    ok: bool
    c_source: str
    plan_json: str
    error_text: str


@pytest.fixture(scope="module")
def btrcc_dsp_binary() -> Iterator[Path]:
    """Build the modified self-hosted compiler to `build/btrcc-dsp-test-<pid>` and remove it on exit."""
    prebuilt = os.environ.get("BTRCC_DSP_TEST_BIN")
    if prebuilt and Path(prebuilt).is_file():
        yield Path(prebuilt)
        return

    TEMP_BTRCC.parent.mkdir(parents=True, exist_ok=True)
    c_out = TEMP_BTRCC.with_name(f"{TEMP_BTRCC.name}.c")
    plan_out = TEMP_BTRCC.with_name(f"{TEMP_BTRCC.name}.plan.json")
    entry = REPO / "src" / "compiler" / "btrc" / "BtrccMain.btrc"
    bootstrap = REPO / "bin" / "btrcc"
    try:
        if bootstrap.is_file():
            transpile = subprocess.run(
                [
                    str(bootstrap),
                    str(entry),
                    "--emit-c",
                    "-o",
                    str(c_out),
                    "--emit-link-plan",
                    str(plan_out),
                    "--no-cache",
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
                # The whole compiler: the host's transpile budget, since a
                # hosted macOS runner took longer than a fixed 180 s.
                timeout=TRANSPILE_TIMEOUT,
            )
            assert transpile.returncode == 0, f"btrcc transpile failed:\n{transpile.stdout}\n{transpile.stderr}"
        else:
            source = entry.read_text(encoding="utf-8")
            result = Compiler().compile(
                source,
                str(entry),
                CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False),
            )
            assert result.successful and result.c_source is not None and result.native_plan is not None, (
                f"btrcpy transpile failed: {result.failure} {result.diagnostics}"
            )
            c_out.write_text(result.c_source, encoding="utf-8")
            plan_out.write_text(_canonical_json(result.native_plan.as_dict()), encoding="utf-8")

        cc_cmd = [
            _host_cc(),
            "-std=c11",
            "-O0",
            "-DBTRC_SINGLE_THREADED=1",
            "-DBTRC_BATCH_FAST_RUNTIME=1",
            str(c_out),
            "-o",
            str(TEMP_BTRCC),
            "-lm",
            "-lpthread",
        ]
        compiled = subprocess.run(cc_cmd, cwd=REPO, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT)
        assert compiled.returncode == 0, f"clang failed building btrcc-dsp-test:\n{compiled.stdout}\n{compiled.stderr}"
        assert TEMP_BTRCC.is_file()
        yield TEMP_BTRCC
    finally:
        for artifact in (TEMP_BTRCC, c_out, plan_out):
            if artifact.exists():
                artifact.unlink()


def _compile_with(
    backend: str,
    btrcc_bin: Path,
    source: str,
    src_path: Path,
    *,
    include_stdlib: bool = True,
    strict_imports: bool = True,
    gpu_target: str | None = None,
) -> CompileOutcome:
    src_path.parent.mkdir(parents=True, exist_ok=True)
    src_path.write_text(source, encoding="utf-8")

    if backend == "btrcpy":
        opts = CompilerOptions(
            include_stdlib=include_stdlib,
            strict_imports=strict_imports,
            use_cache=False,
            use_ast_cache=False,
            gpu_target=gpu_target or "auto",
        )
        result = Compiler().compile(source, str(src_path), opts)
        errors = []
        if result.failure is not None:
            errors.append(result.failure.message)
            for diag in result.failure.diagnostics:
                errors.append(diag.message)
        for diag in result.diagnostics:
            if diag.severity == "error":
                errors.append(diag.message)
        ok = result.successful and result.c_source is not None
        plan_json = _canonical_json(result.native_plan.as_dict()) if ok and result.native_plan is not None else ""
        return CompileOutcome(
            ok=ok,
            c_source=result.c_source or "",
            plan_json=plan_json,
            error_text="\n".join(errors),
        )

    c_path = src_path.with_suffix(".btrcc.c")
    plan_path = src_path.with_suffix(".btrcc.plan.json")
    cmd = [
        str(btrcc_bin),
        str(src_path),
        "--emit-c",
        "-o",
        str(c_path),
        "--emit-link-plan",
        str(plan_path),
        "--no-cache",
    ]
    if not include_stdlib:
        cmd.append("--no-stdlib")
    if not strict_imports:
        cmd.append("--relaxed-imports")
    if gpu_target:
        cmd.extend(["--gpu-target", gpu_target])
    proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        return CompileOutcome(
            ok=False,
            c_source="",
            plan_json="",
            error_text=(proc.stderr + "\n" + proc.stdout).strip(),
        )
    return CompileOutcome(
        ok=True,
        c_source=c_path.read_text(encoding="utf-8"),
        plan_json=plan_path.read_text(encoding="utf-8"),
        error_text="",
    )


def _build_and_run_c(
    outcome: CompileOutcome,
    work_dir: Path,
    name: str,
    *,
    sanitize: bool = False,
    use_plan: bool = False,
) -> subprocess.CompletedProcess[str]:
    assert outcome.ok, outcome.error_text
    c_path = work_dir / f"{name}.c"
    c_path.write_text(outcome.c_source, encoding="utf-8")
    binary = work_dir / name
    if use_plan:
        plan_path = work_dir / f"{name}.plan.json"
        plan_path.write_text(outcome.plan_json, encoding="utf-8")
        NativePlanBuilder().build(
            plan_path=plan_path,
            generated_c=c_path,
            output=binary,
            cc=_host_cc(),
            cxx=_host_cxx(),
            optimization=2,
        )
    else:
        cmd = [_host_cc(), "-std=c11", "-O2", str(c_path), "-o", str(binary), "-lm"]
        build_env = os.environ.copy()
        if sanitize:
            cmd.extend(["-fsanitize=address,undefined", "-fno-omit-frame-pointer"])
            if sys.platform == "darwin":
                for var in (
                    "DEVELOPER_DIR",
                    "SDKROOT",
                    "NIX_CFLAGS_COMPILE",
                    "NIX_LDFLAGS",
                    "MACOSX_DEPLOYMENT_TARGET",
                ):
                    build_env.pop(var, None)
        built = subprocess.run(cmd, env=build_env, capture_output=True, text=True, timeout=60)
        assert built.returncode == 0, f"C compile failed:\n{built.stdout}\n{built.stderr}"
    run_env = os.environ.copy()
    if sanitize and sys.platform == "darwin":
        for var in (
            "DEVELOPER_DIR",
            "SDKROOT",
            "NIX_CFLAGS_COMPILE",
            "NIX_LDFLAGS",
            "MACOSX_DEPLOYMENT_TARGET",
        ):
            run_env.pop(var, None)
    run = subprocess.run([str(binary)], env=run_env, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, f"binary '{name}' exited {run.returncode}:\n{run.stdout}\n{run.stderr}"
    return run


def _validate_four_gpu_targets(c_source: str, expected_entries: set[str], work_dir: Path) -> None:
    spirv_val = _tool_path("spirv-val")
    naga = _tool_path("naga")

    for rx, label in (
        (MSL_PAYLOAD, "msl"),
        (SPIRV_PAYLOAD, "spirv"),
        (PTX_PAYLOAD, "ptx"),
        (WGSL_PAYLOAD, "wgsl"),
    ):
        matches = dict(rx.findall(c_source))
        assert expected_entries <= set(matches), f"missing {label} entries: {expected_entries - set(matches)}"
        for name in sorted(expected_entries):
            nums = [int(tok.strip().rstrip("uU"), 0) for tok in matches[name].split(",") if tok.strip()]
            assert len(nums) > 16, f"empty {label} payload for {name}"
            if label == "spirv":
                spv_path = work_dir / f"{name}.spv"
                spv_path.write_bytes(struct.pack(f"<{len(nums)}I", *nums))
                if spirv_val:
                    v = subprocess.run(
                        [spirv_val, str(spv_path)],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    assert v.returncode == 0, f"spirv-val failed for {name}:\n{v.stdout}\n{v.stderr}"
            elif label == "wgsl":
                wgsl_path = work_dir / f"{name}.wgsl"
                wgsl_path.write_bytes(bytes(nums).rstrip(b"\x00"))
                if naga:
                    v = subprocess.run(
                        [naga, str(wgsl_path)],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    assert v.returncode == 0, f"naga failed for {name}:\n{v.stdout}\n{v.stderr}"
            elif label == "msl":
                text = bytes(nums).rstrip(b"\x00").decode("utf-8")
                assert "kernel void" in text
            elif label == "ptx":
                text = bytes(nums).rstrip(b"\x00").decode("utf-8")
                assert ".entry" in text


DUAL_LOWERING_SOURCE = """
import Library.Core.Collections.Array;
import Library.GPU.GPUDevice;
import Library.GPU.GPUBuffer;
import Library.GPU.GPUCommandBatch;

@dsp(elementwise)
float softClip(float x) {
    return Math.tanh(x);
}

@dsp(elementwise)
float tubeBias(float x, float drive, float bias) {
    return softClip(x * drive + bias) - softClip(bias);
}

@dsp(elementwise)
float normalizeGain(float x, float ceiling) {
    return Math.tanh(x / ceiling);
}

@dsp(per_track)
void gainTrack(int track, ReadBuffer<float> input, WriteBuffer<float> output, int frames, float gain) {
    int base = track * frames;
    for (int f = 0; f < frames; f++) {
        output[base + f] = Math.fclamp(input[base + f] * gain, -1.0f, 1.0f);
    }
}

@realtime
float runRealtimeCpu(float x, float drive, float bias, float ceiling) {
    return normalizeGain(tubeBias(x, drive, bias), ceiling);
}

int main() {
    float rtVal = runRealtimeCpu(0.25f, 3.0f, 0.15f, 1.25f);
    if (rtVal <= 0.0f) { return 1; }

    GPUDevice dev = GPUDevice.openForCompute();
    dev.prepare(tubeBias__dsp_gpu);
    dev.prepare(normalizeGain__dsp_gpu);
    dev.prepare(gainTrack__dsp_gpu);

    int n = 256;
    Array<float> hostIn = Array(n);
    Array<float> hostOut = Array(n);
    for (int i = 0; i < n; i++) {
        hostIn[i] = ((float)i / 127.5f) - 1.0f;
    }

    var gIn = new GPUBuffer<float>(dev, n, GPU_BUFFER_SHARED);
    var gMid = new GPUBuffer<float>(dev, n, GPU_BUFFER_SHARED);
    var gOut = new GPUBuffer<float>(dev, n, GPU_BUFFER_SHARED);
    gIn.write(hostIn, 0, 0, n);

    var batch = GPUCommandBatch.begin(dev);
    batch.dispatch(tubeBias__dsp_gpu, n, gIn, gMid, 3.0f, 0.15f);
    batch.dispatch(normalizeGain__dsp_gpu, n, gMid, gOut, 1.25f);
    batch.submit();
    gOut.read(hostOut, 0, 0, n);

    float maxElemDiff = 0.0f;
    for (int i = 0; i < n; i++) {
        float expected = normalizeGain(tubeBias(hostIn[i], 3.0f, 0.15f), 1.25f);
        float diff = hostOut[i] - expected;
        if (diff < 0.0f) { diff = -diff; }
        if (diff > maxElemDiff) { maxElemDiff = diff; }
    }
    printf("device=%s\\n", dev.name());
    printf("elementwise_max_diff=%.9g\\n", (double)maxElemDiff);
    if (maxElemDiff > 1e-6f) { return 2; }

    Array<float> cpuTrackOut = Array(n);
    for (int t = 0; t < 4; t++) {
        gainTrack(t, hostIn, cpuTrackOut, 64, 1.5f);
    }
    var batch2 = GPUCommandBatch.begin(dev);
    batch2.dispatch(gainTrack__dsp_gpu, 4, gIn, gOut, 64, 1.5f);
    batch2.submit();
    gOut.read(hostOut, 0, 0, n);

    float maxTrackDiff = 0.0f;
    for (int i = 0; i < n; i++) {
        float diff = hostOut[i] - cpuTrackOut[i];
        if (diff < 0.0f) { diff = -diff; }
        if (diff > maxTrackDiff) { maxTrackDiff = diff; }
    }
    printf("per_track_max_diff=%.9g\\n", (double)maxTrackDiff);
    if (maxTrackDiff > 1e-6f) { return 3; }

    gIn.close();
    gMid.close();
    gOut.close();
    dev.close();
    return 0;
}
"""


@pytest.mark.parametrize("backend", ("btrcpy", "btrcc"))
def test_dsp_single_source_dual_lowering_four_targets_and_live_metal_parity(
    backend: str, btrcc_dsp_binary: Path, tmp_path: Path
) -> None:
    """One `@dsp(elementwise)` / `@dsp(per_track)` compiles to CPU + 4 GPU targets and matches live Metal <= 1e-6."""
    src_path = tmp_path / f"dual_{backend}.btrc"
    outcome = _compile_with(
        backend,
        btrcc_dsp_binary,
        DUAL_LOWERING_SOURCE,
        src_path,
        gpu_target="msl,spirv,ptx,wgsl",
    )
    assert outcome.ok, f"{backend} dual lowering failed:\n{outcome.error_text}"
    _validate_four_gpu_targets(
        outcome.c_source,
        {
            "tubeBias__dsp_gpu__gpu",
            "normalizeGain__dsp_gpu__gpu",
            "gainTrack__dsp_gpu__gpu",
        },
        tmp_path,
    )

    host_outcome = _compile_with(
        backend,
        btrcc_dsp_binary,
        DUAL_LOWERING_SOURCE,
        tmp_path / f"live_{backend}.btrc",
    )
    run = _build_and_run_c(host_outcome, tmp_path, f"live_{backend}", use_plan=True)
    print(f"\n[{backend} live Metal parity]\n{run.stdout.strip()}")
    assert "elementwise_max_diff=" in run.stdout
    assert "per_track_max_diff=" in run.stdout


DRIFT_REJECTIONS = [
    (
        "dsp_heap_new",
        """
        class Box { public int x; public Box(int x) { self.x = x; } }
        @dsp
        int bad() {
            Box b = new Box(1);
            return b.x;
        }
        int main() { return bad(); }
        """,
        "E_DSP_ALLOC",
    ),
    (
        "dsp_heap_ctor",
        """
        class Box { public int x; public Box(int x) { self.x = x; } }
        @dsp
        int bad() {
            Box b = Box(1);
            return b.x;
        }
        int main() { return bad(); }
        """,
        "E_DSP_ALLOC",
    ),
    (
        "dsp_console_log",
        """
        import Library.System.Terminal.Console;
        @dsp
        void bad() {
            Console.log("nope");
        }
        int main() { bad(); return 0; }
        """,
        "E_DSP_LOG",
    ),
    (
        "dsp_filesystem",
        """
        import Library.System.FileSystem;
        @dsp
        bool bad() {
            return FileSystem.exists("/tmp");
        }
        int main() { return bad() ? 0 : 1; }
        """,
        "E_DSP_PLATFORM",
    ),
    (
        "dsp_throw",
        """
        @dsp
        int bad(int x) {
            if (x < 0) { throw "invalid"; }
            return x;
        }
        int main() { return bad(1); }
        """,
        "E_DSP_THROW",
    ),
    (
        "dsp_raw_gpu_call",
        """
        @gpu(compute)
        void rawKernel(ElementIndex el, ReadWriteBuffer<float> buf) {
            buf[el.index] = 0.0f;
        }
        @dsp
        int bad() {
            var k = rawKernel;
            return k != null ? 1 : 0;
        }
        int main() { return bad(); }
        """,
        "E_DSP_RAW_GPU",
    ),
    (
        "dsp_ui_call",
        """
        @ui
        void updatePanel() {}
        @dsp
        void bad() {
            updatePanel();
        }
        int main() { bad(); return 0; }
        """,
        "E_DSP_UI",
    ),
    (
        "dsp_transitive_log",
        """
        import Library.System.Terminal.Console;
        void sneaky() { Console.log("hidden"); }
        @dsp
        void bad() { sneaky(); }
        int main() { bad(); return 0; }
        """,
        "E_DSP_LOG",
    ),
    (
        "elementwise_non_dsp_call",
        """
        float plainHelper(float x) { return x * 2.0f; }
        @dsp(elementwise)
        float bad(float x) {
            return plainHelper(x);
        }
        int main() { return bad(1.0f) > 0.0f ? 0 : 1; }
        """,
        "E_DSP_KERNEL_CALL",
    ),
    (
        "elementwise_string",
        """
        @dsp(elementwise)
        float bad(float x) {
            string s = "nope";
            return x;
        }
        int main() { return bad(1.0f) > 0.0f ? 0 : 1; }
        """,
        "E_DSP_KERNEL_",
    ),
    (
        "elementwise_while_loop",
        """
        @dsp(elementwise)
        float bad(float x) {
            float acc = x;
            while (acc > 1.0f) { acc = acc * 0.5f; }
            return acc;
        }
        int main() { return bad(1.0f) > 0.0f ? 0 : 1; }
        """,
        "E_DSP_KERNEL_LOOP",
    ),
    (
        "elementwise_raw_ptr",
        """
        @dsp(elementwise)
        float bad(float x) {
            float* p = &x;
            return *p;
        }
        int main() { return bad(1.0f) > 0.0f ? 0 : 1; }
        """,
        "E_DSP_KERNEL_",
    ),
    (
        "elementwise_recursion",
        """
        @dsp(elementwise)
        float bad(float x) {
            if (x <= 0.0f) { return 0.0f; }
            return bad(x - 1.0f);
        }
        int main() { return bad(1.0f) > 0.0f ? 0 : 1; }
        """,
        "E_DSP_RECURSION",
    ),
    (
        "per_track_bad_signature",
        """
        @dsp(per_track)
        void bad(int track, float x) {
            float y = x + (float)track;
        }
        int main() { bad(0, 1.0f); return 0; }
        """,
        "E_DSP_PER_TRACK_SIGNATURE",
    ),
]


@pytest.mark.parametrize("backend", ("btrcpy", "btrcc"))
@pytest.mark.parametrize(("case_name", "source", "expected_code"), DRIFT_REJECTIONS)
def test_dsp_compile_time_drift_enforcement(
    backend: str,
    case_name: str,
    source: str,
    expected_code: str,
    btrcc_dsp_binary: Path,
    tmp_path: Path,
) -> None:
    """Both compilers reject forbidden operations inside `@dsp` and `@dsp(elementwise)`/`@dsp(per_track)`."""
    outcome = _compile_with(backend, btrcc_dsp_binary, source, tmp_path / f"{case_name}_{backend}.btrc")
    assert not outcome.ok, f"{backend} unexpectedly accepted {case_name}"
    assert expected_code in outcome.error_text, (
        f"{backend} ({case_name}) expected '{expected_code}' in diagnostics, got:\n{outcome.error_text}"
    )


@pytest.mark.parametrize("backend", ("btrcpy", "btrcc"))
def test_dsp_only_package_and_extended_btrc_toml_manifest(backend: str, btrcc_dsp_binary: Path, tmp_path: Path) -> None:
    """Extended `btrc.toml` (`dsp_only = true` + build tables) accepts valid DSP code and rejects drift."""
    valid_pkg = tmp_path / f"valid_dsp_pkg_{backend}"
    valid_pkg.mkdir()
    (valid_pkg / "btrc.toml").write_text(
        """
manifest-version = 1

[package]
name = "tone_dsp"
dsp_only = true

[workspace]
members = ["."]

[defaults]
target = "native"

[build]
optimize = ["."]

[bin.tone_demo]
entry = "src/Main.btrc"

[tests.unit]
entries = ["src/Main.btrc"]

[checks]
format = true

[task.smoke]
run = "echo ok"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    valid_src = """
import Library.Media.DSP.IDSP;
import Library.Media.DSP.Signal;

@dsp(elementwise)
float saturate(float x, float drive) {
    return Math.tanh(x * drive);
}

@dsp
void applyDrive(IDSP dsp, SignalBuffer input, SignalBuffer output, float drive) {
    dsp.waveshapeTanhDrive(input, output, drive, 1.0f, 1.0f);
}

int main() {
    float y = saturate(0.5f, 2.0f);
    return y > 0.0f ? 0 : 1;
}
"""
    ok_res = _compile_with(backend, btrcc_dsp_binary, valid_src, valid_pkg / "src" / "Main.btrc")
    assert ok_res.ok, f"{backend} rejected valid dsp_only package with extended btrc.toml:\n{ok_res.error_text}"

    # 1. Raw @gpu(compute) shader inside dsp_only package -> E_DSP_PACKAGE_RAW_GPU
    raw_gpu_pkg = tmp_path / f"raw_gpu_pkg_{backend}"
    raw_gpu_pkg.mkdir()
    (raw_gpu_pkg / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "bad_gpu"\ndsp_only = true\n',
        encoding="utf-8",
    )
    raw_gpu_src = """
@gpu(compute)
void rawShader(ElementIndex el, ReadWriteBuffer<float> data) {
    data[el.index] = data[el.index] * 2.0f;
}
int main() { return 0; }
"""
    res_gpu = _compile_with(backend, btrcc_dsp_binary, raw_gpu_src, raw_gpu_pkg / "src" / "Bad.btrc")
    assert not res_gpu.ok and "E_DSP_PACKAGE_RAW_GPU" in res_gpu.error_text, (
        f"{backend} expected E_DSP_PACKAGE_RAW_GPU, got: {res_gpu.error_text}"
    )

    # 2. Forbidden stdlib imports inside dsp_only package -> E_DSP_PACKAGE_IMPORT
    for mod in (
        "Library.System.FileSystem",
        "Library.System.Process",
        "Library.Net.Sockets.TCPStream",
        "Library.UI.Native.App",
    ):
        imp_pkg = tmp_path / f"imp_{mod.replace('.', '_')}_{backend}"
        imp_pkg.mkdir()
        (imp_pkg / "btrc.toml").write_text(
            'manifest-version = 1\n\n[package]\nname = "bad_imp"\ndsp_only = true\n',
            encoding="utf-8",
        )
        res_imp = _compile_with(
            backend,
            btrcc_dsp_binary,
            f"import {mod};\nint main() {{ return 0; }}\n",
            imp_pkg / "src" / "Bad.btrc",
        )
        assert not res_imp.ok and "E_DSP_PACKAGE_IMPORT" in res_imp.error_text, (
            f"{backend} ({mod}) expected E_DSP_PACKAGE_IMPORT, got: {res_imp.error_text}"
        )

    # 3. [[native.sources]] shim inside dsp_only package -> E_DSP_PACKAGE_NATIVE
    native_pkg = tmp_path / f"native_pkg_{backend}"
    native_pkg.mkdir()
    (native_pkg / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "bad_native"\ndsp_only = true\n\n[[native.sources]]\npath = "shim.c"\n',
        encoding="utf-8",
    )
    (native_pkg / "shim.c").write_text("int shim_fn(void) { return 0; }\n", encoding="utf-8")
    res_native = _compile_with(
        backend,
        btrcc_dsp_binary,
        "int main() { return 0; }\n",
        native_pkg / "src" / "Bad.btrc",
    )
    assert not res_native.ok and "E_DSP_PACKAGE_NATIVE" in res_native.error_text, (
        f"{backend} expected E_DSP_PACKAGE_NATIVE, got: {res_native.error_text}"
    )

    # 4. Non-boolean dsp_only field rejected cleanly
    bad_toml_pkg = tmp_path / f"bad_toml_pkg_{backend}"
    bad_toml_pkg.mkdir()
    (bad_toml_pkg / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "bad_bool"\ndsp_only = "yes"\n',
        encoding="utf-8",
    )
    res_bool = _compile_with(
        backend,
        btrcc_dsp_binary,
        "int main() { return 0; }\n",
        bad_toml_pkg / "src" / "Bad.btrc",
    )
    assert not res_bool.ok and "dsp_only" in res_bool.error_text, (
        f"{backend} expected dsp_only boolean error, got: {res_bool.error_text}"
    )


@pytest.mark.parametrize("backend", ("btrcpy", "btrcc"))
def test_dsp_override_bridges_gpu_but_still_audits_drift(backend: str, btrcc_dsp_binary: Path, tmp_path: Path) -> None:
    """`@dsp(override)` may bridge raw `@gpu(compute)` kernels while still rejecting logging/throws."""
    allowed_src = """
@gpu(compute)
void customKernel(ElementIndex el, ReadWriteBuffer<float> data) {
    data[el.index] = data[el.index] * 0.5f;
}
@dsp(override)
bool bridgeHasKernel() {
    var k = customKernel;
    return k != null;
}
int main() { return bridgeHasKernel() ? 0 : 1; }
"""
    ok_res = _compile_with(backend, btrcc_dsp_binary, allowed_src, tmp_path / f"override_ok_{backend}.btrc")
    assert ok_res.ok, f"{backend} rejected valid @dsp(override):\n{ok_res.error_text}"

    bad_src = """
import Library.System.Terminal.Console;
@dsp(override)
void badBridge() {
    Console.log("still forbidden");
}
int main() { badBridge(); return 0; }
"""
    bad_res = _compile_with(backend, btrcc_dsp_binary, bad_src, tmp_path / f"override_bad_{backend}.btrc")
    assert not bad_res.ok and "E_DSP_LOG" in bad_res.error_text, (
        f"{backend} expected E_DSP_LOG on @dsp(override), got:\n{bad_res.error_text}"
    )


ALGEBRAIC_OPERATORS_SOURCE = """
class Signal {
    public float value;

    public Signal(float value) {
        self.value = value;
    }

    @dsp(override)
    public Signal operator+(Signal rhs) {
        return Signal(self.value + rhs.value);
    }

    @dsp(override)
    public Signal operator-(Signal rhs) {
        return Signal(self.value - rhs.value);
    }

    @dsp(override)
    public Signal operator*(Signal rhs) {
        return Signal(self.value * rhs.value);
    }

    @dsp(override)
    public Signal operator*(float gain) {
        return Signal(self.value * gain);
    }

    @dsp(override)
    public class Signal operator*(float gain, Signal rhs) {
        return Signal(gain * rhs.value);
    }

    @dsp(override)
    public Signal operator/(Signal rhs) {
        return Signal(self.value / rhs.value);
    }

    @dsp(override)
    public Signal operator/(float divisor) {
        return Signal(self.value / divisor);
    }

    @dsp(override)
    public Signal operator-() {
        return Signal(-self.value);
    }
}

class GainStage {
    public float gain;

    public GainStage(float gain) {
        self.gain = gain;
    }

    @realtime
    public float operator*(float x) {
        return self.gain * x;
    }

    @realtime
    public float operator-() {
        return -self.gain;
    }

    @realtime
    public float process(float x) {
        return (self * x) + (-self);
    }
}

@dsp
Signal mixSignals(Signal dry, Signal wet, float mix) {
    return (dry * (1.0f - mix)) + (wet * mix);
}

int main() {
    Signal dry = Signal(4.0f);
    Signal wet = Signal(10.0f);
    Signal blended = mixSignals(dry, wet, 0.25f);      // 4*0.75 + 10*0.25 = 5.5
    Signal diff = wet - dry;                            // 6.0
    Signal prod = dry * wet;                            // 40.0
    Signal scaled = 2.0f * blended;                     // 11.0
    Signal quotSig = prod / dry;                        // 10.0
    Signal quotScalar = scaled / 2.0f;                  // 5.5
    Signal neg = -dry;                                  // -4.0

    GainStage stage = GainStage(2.5f);
    float rtOut = stage.process(4.0f);                  // 2.5*4.0 + (-2.5) = 7.5

    bool ok =
        (blended.value > 5.499f && blended.value < 5.501f) &&
        (diff.value > 5.999f && diff.value < 6.001f) &&
        (prod.value > 39.999f && prod.value < 40.001f) &&
        (scaled.value > 10.999f && scaled.value < 11.001f) &&
        (quotSig.value > 9.999f && quotSig.value < 10.001f) &&
        (quotScalar.value > 5.499f && quotScalar.value < 5.501f) &&
        (neg.value > -4.001f && neg.value < -3.999f) &&
        (rtOut > 7.499f && rtOut < 7.501f);
    return ok ? 0 : 1;
}
"""


@pytest.mark.parametrize("backend", ("btrcpy", "btrcc"))
def test_algebraic_operator_overloading_and_monomorphic_lowering(
    backend: str, btrcc_dsp_binary: Path, tmp_path: Path
) -> None:
    """`+`, `-`, `*`, `/`, unary `-`, scalar overloads, reverse `*`, `@dsp`, and `@realtime` lower cleanly."""
    outcome = _compile_with(
        backend,
        btrcc_dsp_binary,
        ALGEBRAIC_OPERATORS_SOURCE,
        tmp_path / f"alg_ops_{backend}.btrc",
        include_stdlib=False,
    )
    assert outcome.ok, f"{backend} algebraic operators failed:\n{outcome.error_text}"
    for symbol in (
        "Signal_op_add(",
        "Signal_op_sub(",
        "Signal_op_mul__Signal(",
        "Signal_op_mul__float(",
        "Signal_op_div__Signal(",
        "Signal_op_div__float(",
        "Signal_op_neg(",
    ):
        assert symbol in outcome.c_source, f"{backend} missing monomorphic symbol '{symbol}'"
    _build_and_run_c(outcome, tmp_path, f"alg_ops_{backend}", sanitize=True)


FORBIDDEN_OPERATORS = [
    ("shift_left", "public Vec operator<<(int n) { return self; }"),
    ("shift_right", "public Vec operator>>(int n) { return self; }"),
    ("arrow", "public Vec operator->() { return self; }"),
    ("subscript", "public int operator[](int i) { return i; }"),
    ("comma", "public Vec operator,(Vec rhs) { return rhs; }"),
    ("logical_and", "public bool operator&&(Vec rhs) { return true; }"),
    ("logical_or", "public bool operator||(Vec rhs) { return true; }"),
    ("assign", "public Vec operator=(Vec rhs) { return rhs; }"),
    ("equals", "public bool operator==(Vec rhs) { return true; }"),
]


@pytest.mark.parametrize("backend", ("btrcpy", "btrcc"))
@pytest.mark.parametrize(("op_name", "method_decl"), FORBIDDEN_OPERATORS)
def test_non_algebraic_operator_overloading_rejected(
    backend: str,
    op_name: str,
    method_decl: str,
    btrcc_dsp_binary: Path,
    tmp_path: Path,
) -> None:
    """Both compilers reject overloading non-algebraic operators with a clear diagnostic."""
    source = f"class Vec {{\n    {method_decl}\n}}\nint main() {{ return 0; }}\n"
    outcome = _compile_with(
        backend,
        btrcc_dsp_binary,
        source,
        tmp_path / f"bad_op_{op_name}_{backend}.btrc",
        include_stdlib=False,
    )
    assert not outcome.ok, f"{backend} unexpectedly accepted non-algebraic operator '{op_name}'"
    assert "algebraic" in outcome.error_text.lower() or "operator" in outcome.error_text.lower(), outcome.error_text
